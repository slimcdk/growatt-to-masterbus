#!/usr/bin/env python3
"""MOSFET loss calculator: conduction, switching, gate drive, dead time, total and Tj.

Formulas and sources:

  conduction   P_cond = I_on^2 x RDS(on)_hot x D              (ROHM AEK59-D1-0065-2)
               RDS(on)_hot = RDS(on)_25C x factor, where factor is read from the datasheet's
               normalised RDS(on)-versus-Tj curve (--rdson-factor), or
               RDS(on)_25C x (1 + tc x (Tj - 25 C)) with the slope tc in %/C taken from that
               curve (--rdson-tc); with tc the script iterates Tj and RDS(on) together.
               TI SLUA618A gives about 0.7-1 %/C as a typical silicon MOSFET slope; use your
               part's curve, not that figure.
  switching    P_sw = 0.5 x V_DS x I_D x (t_r + t_f) x f_sw  (ROHM AEK59-D1-0065-2; TI SLUA618A
               Eq. 13-14). t_r and t_f either come from --tr / --tf (measured, or the datasheet's
               figures at a similar gate resistance), or from gate charge and gate current
               (TI SLUA618A Eq. 11-12):
                 I_G(on)  = (V_drive - V_plateau) / (R_drv_on + R_g + R_g_int)
                 I_G(off) = V_plateau / (R_drv_off + R_g + R_g_int)
                 t = (Q_gs2 + Q_gd) / I_G   (Q_gs2: charge from V_th to the plateau)
               With --vth the Q_gs2 interval uses the mean of V_th and V_plateau, as in SLUA618A.
  gate drive   P_gate = Q_g x V_drive x f_sw (TI SLUA618A Eq. 9; ROHM); average gate current
               Q_g x f_sw. Most of it heats the driver and gate resistors; the share in the
               MOSFET's internal gate resistance is R_g_int / (R_drv + R_g + R_g_int) on each
               edge (SLUA618A Eq. 10). Only that share is added to the MOSFET's loss.
  gate current I_G = (Q_gs2 + Q_gd) / t for a target switching time t (Q = I x t).
  dead time    P_dead = V_SD x I_D x t_dead x f_sw (ROHM; t_dead = both dead times per period).
  thermal      Tj = Ta + P_total x theta (thermal_calc.py: theta_JA or theta_JC + theta_CS +
               theta_SA).

Everything that sets the answer (RDS(on), its temperature factor, gate charges, plateau
voltage, driver resistance, theta) comes from the datasheet and is required where used.
Not modelled: C_oss charging loss, body-diode reverse recovery, ringing (see the reference).

Examples:
    mosfet_calc.py --id 4 --rdson 12m --rdson-factor 1.5 --ta 50 --theta-ja 40
    mosfet_calc.py --id 6 --duty 0.42 --rdson 8m --rdson-tc 0.6 --vds 24 --fsw 300k \\
        --tr 15n --tf 10n --qg 22n --vdrive 10 --ta 60 --theta-ja 35 --tj-max 150
    mosfet_calc.py --id 6 --duty 0.42 --rdson 8m --rdson-factor 1.6 --vds 24 --fsw 300k \\
        --qgd 6n --qgs2 2n --vplateau 3.2 --vdrive 10 --rdrv-on 2 --rdrv-off 1 --rg 4.7 \\
        --rg-int 1.2 --qg 22n
    mosfet_calc.py --qgd 6n --qgs2 2n --t-switch 20n          # gate current for 20 ns edges

Values accept SI prefixes and units (12m, 22nC, 300kHz, 15ns).

Configuration precedence: command-line flag > [mosfet_calc] section of boulder.toml
(current directory or a parent) > built-in default. Keys are the long option names with
underscores (rdson, rdson_factor, qgd, ...). No environment variables are read.

Exit codes: 0 ok or warn, 1 Tj above --tj-max or thermal runaway, 2 usage or runtime error.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from thermal_calc import (Parser, Report, UsageError, add_json_flag, add_theta_args,  # noqa: E402
                          conduction_loss, junction_temp, need, opt, parse_fraction,
                          parse_quantity, positive, run, si, theta_from_opts)

ACTION = "mosfet_calc"
SRC_ROHM = "ROHM AEK59-D1-0065-2 Calculation of power loss (synchronous rectification type)"
SRC_SLUA618 = "TI SLUA618A Fundamentals of MOSFET and IGBT gate driver circuits"
MAX_ITER = 100
RUNAWAY_C = 400.0


def switching_loss(vds: float, i_d: float, t_r: float, t_f: float, fsw: float) -> float:
    """0.5 x V x I x (t_r + t_f) x f (ROHM; SLUA618A Eq. 14)."""
    return 0.5 * vds * i_d * (t_r + t_f) * fsw


def gate_drive_loss(qg: float, vdrive: float, fsw: float) -> float:
    """Q_g x V_drive x f (SLUA618A Eq. 9)."""
    return qg * vdrive * fsw


def gate_times(qgd: float, qgs2: float, vdrive: float, vplateau: float, r_on: float,
               r_off: float, vth: Optional[float] = None) -> Dict[str, float]:
    """Edge times from gate charge and gate current (SLUA618A Eq. 11-12)."""
    if vplateau >= vdrive:
        raise UsageError("BAD_VALUE", "--vplateau must be below --vdrive")
    if vth is not None and vth >= vplateau:
        raise UsageError("BAD_VALUE", "--vth must be below --vplateau")
    ig3_on = (vdrive - vplateau) / r_on
    ig3_off = vplateau / r_off
    mid = vplateau if vth is None else (vplateau + vth) / 2.0
    ig2_on = (vdrive - mid) / r_on
    ig2_off = mid / r_off
    t_r = qgs2 / ig2_on + qgd / ig3_on
    t_f = qgd / ig3_off + qgs2 / ig2_off
    return {"ig_on_plateau_a": ig3_on, "ig_off_plateau_a": ig3_off, "t_r_s": t_r, "t_f_s": t_f}


def solve_tj(p_fixed: float, i_on: float, rds25: float, duty: float, ta: float, theta: float,
             tc: float) -> Tuple[float, float, int]:
    """Iterate Tj with RDS(on) = rds25 x (1 + tc x (Tj - 25)). Returns (Tj, P_cond, steps);
    raises on runaway."""
    tj = ta
    for step in range(1, MAX_ITER + 1):
        p_cond = conduction_loss(i_on, rds25, max(1.0 + tc * (tj - 25.0), 0.0), duty)
        new = junction_temp(p_fixed + p_cond, ta, theta)
        if new > RUNAWAY_C:
            raise OverflowError
        if abs(new - tj) < 1e-4:
            return new, p_cond, step
        tj = new
    raise OverflowError


def do_mosfet(opts: Dict[str, Any]) -> Report:
    rep = Report(None)
    rep.sources.append(SRC_ROHM)
    losses: Dict[str, float] = {}

    # gate current for a target edge time (stand-alone question)
    t_target = opt(opts, "t_switch", "s")
    if t_target is not None:
        qgd = positive(need(opts, "qgd", "C", "datasheet gate-drain (Miller) charge"), "--qgd")
        qgs2 = positive(opt(opts, "qgs2", "C", 0.0) or 0.0, "--qgs2", True)
        ig = (qgd + qgs2) / positive(t_target, "--t-switch")
        rep.results["gate_current_for_t_switch_a"] = ig
        rep.line(f"gate current for {si(t_target, 's')} edges: ({si(qgs2, 'C')} + {si(qgd, 'C')}) "
                 f"/ {si(t_target, 's')} = {si(ig, 'A')} at the plateau")
        rep.sources.append(SRC_SLUA618)
        if opts.get("id") is None:
            rep.summary = f"needs about {si(ig, 'A')} of gate current at the plateau"
            return rep

    i_on = positive(need(opts, "id", "A", "RMS drain current while on"), "--id", True)
    rds25 = positive(need(opts, "rdson", "ohm", "datasheet RDS(on) at your Vgs, 25 C"), "--rdson")
    duty = parse_fraction(opts["duty"], "--duty") if opts.get("duty") is not None else 1.0
    if opts.get("duty") is None:
        rep.notes.append("--duty not given: on all the time (load switch)")
    f_opt, tc_opt = opts.get("rdson_factor"), opts.get("rdson_tc")
    if (f_opt is None) == (tc_opt is None):
        raise UsageError("MISSING_PARAMETER",
                         "give --rdson-factor (normalised RDS(on) at the hot Tj, datasheet curve) "
                         "or --rdson-tc (%/C slope of that curve); write --rdson-factor 1 to use "
                         "the 25 C value on purpose")
    rep.inputs.update({"id_a": i_on, "rdson_25c_ohm": rds25, "duty": duty})

    vds, fsw = opt(opts, "vds", "V"), opt(opts, "fsw", "Hz")
    tr, tf = opt(opts, "tr", "s"), opt(opts, "tf", "s")
    qgd = opt(opts, "qgd", "C")
    wants_sw = (vds is not None or tr is not None or tf is not None
                or (qgd is not None and t_target is None))
    if wants_sw:
        if vds is None or fsw is None:
            raise UsageError("MISSING_PARAMETER", "switching loss needs --vds and --fsw")
        positive(vds, "--vds", True)
        positive(fsw, "--fsw")
        rep.inputs.update({"vds_v": vds, "fsw_hz": fsw})
        if tr is not None or tf is not None:
            if tr is None or tf is None:
                raise UsageError("MISSING_PARAMETER", "give both --tr and --tf")
            t_r, t_f = tr, tf
            rep.notes.append("t_r / t_f as given; datasheet values are at the test gate "
                             "resistance and load, measure on your board when it matters")
        elif qgd is not None:
            vdrive = need(opts, "vdrive", "V", "gate drive voltage")
            vpl = need(opts, "vplateau", "V", "Miller plateau voltage at your current (datasheet "
                                               "gate-charge curve)")
            qgs2 = positive(opt(opts, "qgs2", "C", 0.0) or 0.0, "--qgs2", True)
            if opts.get("qgs2") is None:
                rep.notes.append("--qgs2 not given: only the Miller interval is counted, the "
                                 "edge time is underestimated")
            ig_on, ig_off = opt(opts, "ig_on", "A"), opt(opts, "ig_off", "A")
            if ig_on is not None or ig_off is not None:
                if ig_on is None or ig_off is None:
                    raise UsageError("MISSING_PARAMETER", "give both --ig-on and --ig-off")
                t_r = (qgs2 + qgd) / positive(ig_on, "--ig-on")
                t_f = (qgs2 + qgd) / positive(ig_off, "--ig-off")
                gt = {"ig_on_plateau_a": ig_on, "ig_off_plateau_a": ig_off}
            else:
                rg = positive(need(opts, "rg", "ohm", "external gate resistor (0 if none)"),
                              "--rg", True)
                rgi = positive(need(opts, "rg_int", "ohm", "datasheet internal gate resistance"),
                               "--rg-int", True)
                r_on = positive(need(opts, "rdrv_on", "ohm", "driver pull-up resistance"),
                                "--rdrv-on", True) + rg + rgi
                r_off = positive(need(opts, "rdrv_off", "ohm", "driver pull-down resistance"),
                                 "--rdrv-off", True) + rg + rgi
                if r_on <= 0 or r_off <= 0:
                    raise UsageError("BAD_VALUE", "total gate path resistance must be > 0")
                gt = gate_times(qgd, qgs2, vdrive, vpl, r_on, r_off, opt(opts, "vth", "V"))
                t_r, t_f = gt["t_r_s"], gt["t_f_s"]
            rep.results.update(gt)
            rep.line(f"gate current at the plateau: {si(gt['ig_on_plateau_a'], 'A')} on, "
                     f"{si(gt['ig_off_plateau_a'], 'A')} off")
            rep.sources.append(SRC_SLUA618)
        else:
            raise UsageError("MISSING_PARAMETER", "switching loss needs --tr/--tf or the gate-"
                                                  "charge set --qgd, --vplateau, --vdrive, ...")
        losses["switching_w"] = switching_loss(vds, i_on, t_r, t_f, fsw)
        rep.results.update({"t_r_s": t_r, "t_f_s": t_f})
        rep.line(f"switching: 0.5 x {vds:g} V x {si(i_on, 'A')} x ({si(t_r, 's')} + {si(t_f, 's')}) "
                 f"x {si(fsw, 'Hz')} = {si(losses['switching_w'], 'W')}")

    qg = opt(opts, "qg", "C")
    if qg is not None:
        if fsw is None:
            raise UsageError("MISSING_PARAMETER", "gate drive loss needs --fsw")
        vdrive = need(opts, "vdrive", "V", "gate drive voltage")
        pg = gate_drive_loss(positive(qg, "--qg"), vdrive, fsw)
        rep.results.update({"gate_drive_power_w": pg, "gate_current_avg_a": qg * fsw})
        rep.line(f"gate drive: {si(qg, 'C')} x {vdrive:g} V x {si(fsw, 'Hz')} = {si(pg, 'W')} "
                 f"(average gate current {si(qg * fsw, 'A')})")
        rgi = opt(opts, "rg_int", "ohm")
        rdon, rdoff, rg = opt(opts, "rdrv_on", "ohm"), opt(opts, "rdrv_off", "ohm"), opt(opts, "rg", "ohm")
        if None not in (rgi, rdon, rdoff, rg):
            share = 0.5 * (rgi / (rdon + rg + rgi) + rgi / (rdoff + rg + rgi))  # type: ignore[operator]
            losses["gate_internal_w"] = pg * share
            rep.results["gate_power_in_mosfet_w"] = pg * share
            rep.line(f"  of which {si(pg * share, 'W')} in the MOSFET's internal gate resistance "
                     "(SLUA618A Eq. 10)")
        else:
            rep.notes.append("gate drive power is dissipated in the driver and gate resistors; "
                             "give --rdrv-on, --rdrv-off, --rg and --rg-int for the share inside "
                             "the MOSFET")
        rep.sources.append(SRC_SLUA618)

    t_dead = opt(opts, "dead_time", "s")
    if t_dead is not None:
        if fsw is None:
            raise UsageError("MISSING_PARAMETER", "dead-time loss needs --fsw")
        vsd = need(opts, "vsd", "V", "body diode forward voltage at this current")
        losses["dead_time_w"] = vsd * i_on * t_dead * fsw
        rep.line(f"dead time: {vsd:g} V x {si(i_on, 'A')} x {si(t_dead, 's')} x {si(fsw, 'Hz')} = "
                 f"{si(losses['dead_time_w'], 'W')}")

    p_fixed = sum(losses.values())
    ta = opt(opts, "ta", "degC")
    theta = theta_from_opts(opts, rep, required=False)
    if (ta is None) != (theta is None):
        raise UsageError("MISSING_PARAMETER", "Tj needs both --ta and a theta value")
    tj = None
    if tc_opt is not None:
        tc = parse_quantity(str(tc_opt).rstrip("%"), "", "--rdson-tc") / 100.0
        rep.inputs["rdson_tc_per_c"] = tc
        if ta is None:
            raise UsageError("MISSING_PARAMETER", "--rdson-tc needs --ta and a theta to find Tj")
        try:
            tj, p_cond, steps = solve_tj(p_fixed, i_on, rds25, duty, ta, theta, tc)  # type: ignore[arg-type]
        except OverflowError:
            rep.check("thermal stability", False, "Tj and RDS(on) do not converge below "
                                                  f"{RUNAWAY_C:g} C: thermal runaway")
            rep.summary = "thermal runaway: losses rise faster than the heat can leave"
            return rep
        factor = 1.0 + tc * (tj - 25.0)
        rep.notes.append(f"Tj and RDS(on) solved together in {steps} steps")
    else:
        factor = positive(parse_quantity(f_opt, "", "--rdson-factor"), "--rdson-factor")
        p_cond = conduction_loss(i_on, rds25, factor, duty)
    losses["conduction_w"] = p_cond
    rep.inputs["rdson_factor"] = factor
    rep.line(f"conduction: {i_on:.4g}^2 A x {si(rds25, 'ohm')} x {factor:.3f} x {duty:g} = "
             f"{si(p_cond, 'W')}")
    total = sum(losses.values())
    rep.results["losses_w"] = losses
    rep.results["total_w"] = total
    rep.line(f"total MOSFET loss {si(total, 'W')}")
    if ta is not None and theta is not None:
        if tj is None:
            tj = junction_temp(total, ta, theta)
        rep.inputs["ta_c"] = ta
        rep.results["tj_c"] = tj
        rep.line(f"Tj = {ta:g} + {si(total, 'W')} x {theta:.4g} C/W = {tj:.1f} C")
        ftemp = opt(opts, "factor_temp", "degC")
        if f_opt is not None and ftemp is not None and tj > ftemp + 0.5:
            rep.warnings.append(f"--rdson-factor was read at {ftemp:g} C but Tj comes out at "
                                f"{tj:.0f} C: read the curve again at that temperature")
        tj_max = opt(opts, "tj_max", "degC")
        if tj_max is not None:
            rep.results["tj_margin_c"] = tj_max - tj
            rep.check("junction temperature", tj <= tj_max, f"Tj {tj:.1f} C vs {tj_max:g} C")
    biggest = max(losses, key=lambda k: losses[k])
    rep.results["dominant_loss"] = biggest
    rep.summary = (f"MOSFET loss {si(total, 'W')} (largest: {biggest.replace('_w', '')})"
                   + (f", Tj {tj:.1f} C" if tj is not None else ""))
    return rep


def build_parser() -> Tuple[argparse.ArgumentParser, None]:
    p = Parser(prog="mosfet_calc.py",
               description="MOSFET conduction, switching, gate-drive and dead-time loss, total "
                           "and junction temperature.",
               formatter_class=argparse.RawDescriptionHelpFormatter,
               epilog=__doc__.split("\n\n", 1)[1])
    add_json_flag(p, top=True)
    g = p.add_argument_group("conduction")
    g.add_argument("--id", help="RMS drain current while on A")
    g.add_argument("--duty", help="fraction of time on (default 1)")
    g.add_argument("--rdson", help="RDS(on) at 25 C and your Vgs, ohm")
    g.add_argument("--rdson-factor", help="normalised RDS(on) at the hot Tj (datasheet curve)")
    g.add_argument("--factor-temp", help="Tj C at which --rdson-factor was read (check)")
    g.add_argument("--rdson-tc", help="or the curve's slope in %%/C (iterates Tj)")
    g = p.add_argument_group("switching")
    g.add_argument("--vds", help="off-state drain-source voltage V")
    g.add_argument("--fsw", help="switching frequency Hz")
    g.add_argument("--tr", help="rise time s (with --tf)")
    g.add_argument("--tf", help="fall time s")
    g.add_argument("--qgd", help="gate-drain charge C")
    g.add_argument("--qgs2", help="gate charge from V_th to the plateau C")
    g.add_argument("--vplateau", help="Miller plateau V")
    g.add_argument("--vth", help="gate threshold V (optional refinement)")
    g.add_argument("--vdrive", help="gate drive voltage V")
    g.add_argument("--rdrv-on", help="driver pull-up resistance ohm")
    g.add_argument("--rdrv-off", help="driver pull-down resistance ohm")
    g.add_argument("--rg", help="external gate resistor ohm")
    g.add_argument("--rg-int", help="internal gate resistance ohm (datasheet)")
    g.add_argument("--ig-on", help="or the gate current at the plateau, turn-on A")
    g.add_argument("--ig-off", help="gate current at the plateau, turn-off A")
    g.add_argument("--t-switch", help="target edge time s -> required gate current")
    g = p.add_argument_group("gate drive and dead time")
    g.add_argument("--qg", help="total gate charge at --vdrive C")
    g.add_argument("--dead-time", help="sum of both dead times per period s")
    g.add_argument("--vsd", help="body diode forward voltage V")
    g = p.add_argument_group("thermal")
    g.add_argument("--ta", help="ambient C")
    add_theta_args(g)  # type: ignore[arg-type]
    g.add_argument("--tj-max", help="junction limit C")
    return p, None


HANDLERS: Dict[Optional[str], Callable[[Dict[str, Any]], Report]] = {None: do_mosfet}


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run(ACTION, build_parser, HANDLERS, argv)  # type: ignore[arg-type]


if __name__ == "__main__":
    sys.exit(main())
