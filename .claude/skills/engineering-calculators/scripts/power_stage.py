#!/usr/bin/env python3
"""Power-stage calculator: buck, boost, LDO, feedback divider, EN-pin UVLO, input-source check.

Subcommands, formulas and sources (equation numbers are the source's own):

  buck   TI SLVA477B "Basic calculation of a buck converter's power stage":
           D = Vout / (Vin x eta)                         (Eq. 1; eta = 1 unless --efficiency)
           L = Vout x (Vin - Vout) / (dIL x Vin x fsw)    (Eq. 5; evaluated at Vin max, where
                                                           the ripple is largest, as the TI
                                                           TPS54202 / TPS54560 datasheets do)
           dIL = (Vin - Vout) x D / (fsw x L)             (Eq. 2), dIL target = K x Iout (Eq. 6)
           I_peak = Iout + dIL / 2                        (Eq. 4)
           I_out(max, IC) = I_LIM(min) - dIL / 2          (Eq. 3)
           C_out >= dIL / (8 x fsw x dVout)               (Eq. 12), ESR ripple = ESR x dIL (Eq. 13)
           C_out >= L x dIstep^2 / (2 x Vout x Vos)       (Eq. 14, load-step overshoot)
           diode (asynchronous): I_F = Iout, P = I_F x V_F x (1 - D)   (Eq. 7, 8)
         TI TPS54560 datasheet SLVSBN0C:
           I_L(rms) = sqrt(Iout^2 + dIL^2 / 12)           (Eq. 30)
           I_Cin(rms) = Iout x sqrt(D x (1 - D)), D = Vout / Vin     (Eq. 38; worst at D = 0.5)
           dVin = Iout x 0.25 / (Cin x fsw)               (Eq. 39, worst case D = 0.5)
           Vin(min) = (Vout + V_F + Iout x R_dc) / D_max + Iout x R_DS(on) - V_F   (Eq. 1)
         Minimum on-time: t_on = Vout / (Vin_max x fsw) (computed, ideal duty, the shortest
         case) against the part's t_on(min); D_max = 1 - t_off(min) x fsw (computed).
  boost  TI SLVA372D "Basic calculation of a boost converter's power stage":
           D = 1 - Vin_min x eta / Vout                   (Eq. 1)
           dIL = Vin_min x D / (fsw x L)                  (Eq. 2)
           I_out(max, IC) = (I_LIM(min) - dIL / 2) x (1 - D)          (Eq. 3)
           I_SW(max) = Iout / (1 - D) + dIL / 2           (Eq. 4)
           L = Vin x (Vout - Vin) / (dIL x fsw x Vout)    (Eq. 5, Vin typical)
           dIL target = K x Iout x Vout / Vin             (Eq. 6)
           I_F = Iout, P_D = I_F x V_F                    (Eq. 7, 8)
           C_out >= Iout x D / (fsw x dVout)              (Eq. 12)
           ESR ripple = ESR x (Iout / (1 - D) + dIL / 2)  (Eq. 13)
  ldo    P = (Vin - Vout) x Iout + Vin x Ignd (TI LM317 datasheet Eq. 9), Tj = Ta + P x theta_JA,
         dropout margin = Vin_min - Vout - V_dropout, largest Iout for a Tj limit (computed).
  divider  Vout = Vref x (1 + R1 / R2) (SLVA477B Eq. 10), R2 <= Vref / (100 x I_FB) (Eq. 9, 11);
         E-series pairs from circuit-simulation/scripts/eseries.py; worst case from the
         resistor tolerance corners, the Vref limits and +/- I_FB x R1 (computed).
  uvlo   EN-pin divider for start / stop voltages, TI TPS54202 datasheet SLVSD26C Eq. 1-2:
           R_top = (Vstart x VENf / VENr - Vstop) / (Ip x (1 - VENf / VENr) + Ih)
           R_bot = R_top x VENf / (Vstop - VENf + (Ip + Ih) x R_top)
         Ip = EN pull-up current while disabled, Ih = extra hysteresis current once enabled
         (both flowing out of the EN pin). With VENf = VENr it reduces to the TPS54560 form
         R_top = (Vstart - Vstop) / Ih. Values snap to an E-series; the start / stop window is
         then recomputed over all tolerance corners.
  source-check  input source minimum minus series drops versus the regulator's VIN min,
         UVLO rising maximum and (optionally) Vout + dropout. USB 2.0 port presets:
         high-power 4.75-5.25 V, low-power 4.40-5.25 V at the port connector (Maxim / ADI
         application note 3607, Table 1, quoting the USB 2.0 specification).

Every number that sets a limit (Vref, thresholds, currents, t_on(min), current limit,
dropout, theta) comes from the part's datasheet and is required where it is used.

Examples:
    power_stage.py buck --vin-min 8 --vin-max 28 --vout 5 --iout 2 --fsw 500k \\
        --ripple-ratio 0.3 --inductance 15u --vripple 30m --ton-min 110n
    power_stage.py boost --vin-min 3.0 --vin-max 4.2 --vout 5 --iout 0.5 --fsw 1M \\
        --efficiency 0.85 --vripple 50m --ilim-min 3.7
    power_stage.py ldo --vin-min 4.75 --vin-max 5.25 --vout 3.3 --iout 0.3 --dropout 238m \\
        --ignd 40u --ta 60 --theta-ja 100.8 --tj-max 125
    power_stage.py divider --vref 0.596 --vref-min 0.581 --vref-max 0.611 --vout 5 --series E96
    power_stage.py uvlo --vstart 6.5 --vstop 5 --en-rising 1.1:1.2:1.3 --ip 1.2u --ih 3.4u
    power_stage.py source-check --source usb2-high-power --drop schottky:0.4 \\
        --reg-vin-min 4.5 --uvlo-rising-max 4.5

Values accept SI prefixes and units (500k, 15uH, 30mV, 110ns, 2A).

Configuration precedence: command-line flag > [power_stage.<subcommand>] table >
[power_stage] section of boulder.toml (current directory or a parent) > built-in default.
Keys are the long option names with underscores (vin_min, fsw, ton_min, ...). No
environment variables are read.

Exit codes: 0 ok or warn, 1 a design check failed, 2 usage or runtime error.
"""

from __future__ import annotations

import argparse
import itertools
import math
import os
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "circuit-simulation", "scripts"))

import eseries  # noqa: E402
from thermal_calc import (Parser, Report, UsageError, add_json_flag, junction_temp,  # noqa: E402
                          ldo_max_current, ldo_power, need, opt, parse_fraction,
                          parse_quantity, parse_range, positive, run, si)

ACTION = "power_stage"

SRC_SLVA477 = "TI SLVA477B Basic calculation of a buck converter's power stage"
SRC_SLVA372 = "TI SLVA372D Basic calculation of a boost converter's power stage"
SRC_TPS54560 = "TI TPS54560 datasheet SLVSBN0C (Eq. 1, 30, 38, 39)"
SRC_TPS54202 = "TI TPS54202 datasheet SLVSD26C (EN / UVLO Eq. 1-2)"
SRC_LM317 = "TI LM317 datasheet SLVS044Z Eq. 9"
SRC_AN3607 = "Maxim (ADI) application note 3607 Charging batteries from USB, Table 1"

SOURCES = {
    "usb2-high-power": (4.75, 5.25, "USB 2.0 high-power port at the connector", SRC_AN3607),
    "usb2-low-power": (4.40, 5.25, "USB 2.0 low-power port at the connector", SRC_AN3607),
}
DEFAULT_RIPPLE_RATIO = 0.3   # middle of the 0.2-0.4 range in SLVA477B Eq. 6 / SLVA372D Eq. 6
TON_MARGIN = 1.2             # warn when t_on is within 20 % of t_on(min) (common practice)


# =============================================================================
# Formulas
# =============================================================================


def buck_duty(vin: float, vout: float, eta: float = 1.0) -> float:
    return vout / (vin * eta)


def buck_inductance(vin: float, vout: float, ripple: float, fsw: float) -> float:
    """SLVA477B Eq. 5."""
    return vout * (vin - vout) / (ripple * vin * fsw)


def buck_ripple(vin: float, vout: float, l: float, fsw: float, eta: float = 1.0) -> float:
    """SLVA477B Eq. 2 with D from Eq. 1."""
    return (vin - vout) * buck_duty(vin, vout, eta) / (fsw * l)


def inductor_rms(i_dc: float, ripple: float) -> float:
    """TPS54560 Eq. 30: DC plus a triangle of peak-to-peak ripple."""
    return math.sqrt(i_dc ** 2 + ripple ** 2 / 12.0)


def buck_cin_rms(iout: float, vin_min: float, vin_max: float, vout: float) -> float:
    """TPS54560 Eq. 38, worst case over the input range (largest at D = 0.5)."""
    d_hi, d_lo = vout / vin_min, vout / vin_max
    if d_lo <= 0.5 <= d_hi:
        return iout / 2.0
    return max(iout * math.sqrt(d * (1 - d)) for d in (d_lo, min(d_hi, 1.0)))


def cout_for_ripple(ripple_a: float, fsw: float, dv: float, esr: float = 0.0) -> Optional[float]:
    """SLVA477B Eq. 12 with the ESR part (Eq. 13) taken out of the budget first (computed).
    None when the ESR alone uses the whole budget."""
    left = dv - esr * ripple_a
    if left <= 0:
        return None
    return ripple_a / (8.0 * fsw * left)


def buck_vin_min_for_dmax(vout: float, iout: float, dmax: float, rdc: float = 0.0,
                          rds_hs: float = 0.0, vf: float = 0.0) -> float:
    """TPS54560 Eq. 1 solved for Vin(min)."""
    return (vout + vf + iout * rdc) / dmax + iout * rds_hs - vf


def boost_duty(vin: float, vout: float, eta: float) -> float:
    """SLVA372D Eq. 1."""
    return 1.0 - vin * eta / vout


def boost_inductance(vin: float, vout: float, ripple: float, fsw: float) -> float:
    """SLVA372D Eq. 5."""
    return vin * (vout - vin) / (ripple * fsw * vout)


def uvlo_resistors(vstart: float, vstop: float, ven_r: float, ven_f: float, ip: float,
                   ih: float) -> Tuple[float, float]:
    """TPS54202 Eq. 1-2 (R4 = top, R5 = bottom)."""
    k = ven_f / ven_r
    den = ip * (1.0 - k) + ih
    num = vstart * k - vstop
    if den <= 0 or num <= 0:
        raise UsageError("NO_SOLUTION",
                         "no divider gives this window: need Vstart x VENf/VENr > Vstop and a "
                         "positive hysteresis (Ih > 0 or VENf < VENr); widen the window or check "
                         "the datasheet values")
    r_top = num / den
    den2 = vstop - ven_f + (ip + ih) * r_top
    if den2 <= 0:
        raise UsageError("NO_SOLUTION", "Vstop is too close to the EN threshold for this part")
    return r_top, r_top * ven_f / den2


def uvlo_window(r_top: float, r_bot: float, ven_r: float, ven_f: float, ip: float,
                ih: float) -> Tuple[float, float]:
    """Start and stop voltages of a given divider (EN node current balance; the same model
    as TPS54202 Eq. 1-2)."""
    start = ven_r + r_top * (ven_r / r_bot - ip)
    stop = ven_f + r_top * (ven_f / r_bot - ip - ih)
    return start, stop


# =============================================================================
# Helpers
# =============================================================================


def inductor_checks(rep: Report, opts: Dict[str, Any], i_peak: float, i_rms: float) -> None:
    isat = opt(opts, "isat", "A")
    irms_rating = opt(opts, "irms_rating", "A")
    ilim_max = opt(opts, "ilim_max", "A")
    if isat is not None:
        rep.check("inductor saturation", isat >= i_peak,
                  f"Isat {si(isat, 'A')} vs peak {si(i_peak, 'A')}")
        if ilim_max is not None:
            rep.check("Isat vs current limit", isat >= ilim_max,
                      f"Isat {si(isat, 'A')} vs switch current limit max {si(ilim_max, 'A')}: in "
                      "overload the inductor sees the limit (common practice: Isat above it)",
                      warn_only=True)
    if irms_rating is not None:
        rep.check("inductor RMS rating", irms_rating >= i_rms,
                  f"Irms rating {si(irms_rating, 'A')} vs {si(i_rms, 'A')} (the rating is a "
                  "temperature rise, not saturation)")
    if isat is None and irms_rating is None:
        rep.notes.append("give --isat and --irms-rating of the chosen inductor to check it; "
                         "saturation and RMS ratings are separate limits (Coilcraft Doc 361)")


def pick_inductance(rep: Report, opts: Dict[str, Any], l_calc: float) -> float:
    l_user = opt(opts, "inductance", "H")
    if l_user is not None:
        positive(l_user, "--inductance")
        rep.inputs["inductance_h"] = l_user
        return l_user
    pick = eseries.nearest(l_calc, "E12")["nearest"]
    rep.notes.append(f"using L = {si(pick, 'H')} (nearest E12 value to {si(l_calc, 'H')}, "
                     "common practice); pass --inductance for the part you buy")
    return pick


def ripple_ratio(opts: Dict[str, Any], rep: Report) -> float:
    if opts.get("ripple_ratio") is None:
        rep.notes.append(f"ripple ratio {DEFAULT_RIPPLE_RATIO} (default, middle of the 0.2-0.4 "
                         "range in TI SLVA477B / SLVA372D)")
        return DEFAULT_RIPPLE_RATIO
    k = parse_fraction(opts["ripple_ratio"], "--ripple-ratio")
    if not 0 < k <= 1:
        raise UsageError("BAD_VALUE", "--ripple-ratio must be in (0, 1]")
    if not 0.2 <= k <= 0.4:
        rep.warnings.append(f"ripple ratio {k:g} is outside the 0.2-0.4 range of TI SLVA477B")
    return k


# =============================================================================
# Handlers
# =============================================================================


def do_buck(opts: Dict[str, Any]) -> Report:
    rep = Report("buck")
    vmin = positive(need(opts, "vin_min", "V"), "--vin-min")
    vmax = positive(need(opts, "vin_max", "V"), "--vin-max")
    vout = positive(need(opts, "vout", "V"), "--vout")
    iout = positive(need(opts, "iout", "A", "maximum load current"), "--iout")
    fsw = positive(need(opts, "fsw", "Hz", "switching frequency (datasheet minimum if it "
                                       "varies)"), "--fsw")
    if vmin > vmax:
        raise UsageError("BAD_VALUE", "--vin-min is above --vin-max")
    eta = (parse_fraction(opts["efficiency"], "--efficiency") if opts.get("efficiency") is not None
           else 1.0)
    if eta <= 0:
        raise UsageError("BAD_VALUE", "--efficiency must be > 0")
    rep.inputs.update({"vin_min_v": vmin, "vin_max_v": vmax, "vout_v": vout, "iout_a": iout,
                       "fsw_hz": fsw, "efficiency": eta})
    rep.sources += [SRC_SLVA477, SRC_TPS54560]
    if vout >= vmin:
        rep.check("step-down", False, f"Vout {vout:g} V is not below Vin min {vmin:g} V: a buck "
                                      "cannot regulate there")
    d_lo, d_hi = buck_duty(vmax, vout, 1.0), buck_duty(vmin, vout, eta)
    rep.results.update({"duty_min_ideal": d_lo, "duty_max": d_hi})
    rep.line(f"duty {d_lo:.3f} (Vin {vmax:g} V, ideal) to {d_hi:.3f} (Vin {vmin:g} V, "
             f"eta {eta:g})")
    if opts.get("efficiency") is None:
        rep.notes.append("no --efficiency: duty uses eta = 1; a real converter runs a little "
                         "higher (SLVA477B Eq. 1)")
    k = ripple_ratio(opts, rep)
    l_calc = buck_inductance(vmax, vout, k * iout, fsw) if vout < vmax else math.nan
    rep.results["inductance_for_ratio_h"] = l_calc
    rep.line(f"L for ripple ratio {k:g} at Vin {vmax:g} V: {si(l_calc, 'H')}")
    if not math.isfinite(l_calc):
        rep.summary = "Vout must be below Vin"
        return rep
    l = pick_inductance(rep, opts, l_calc)
    rip_max = buck_ripple(vmax, vout, l, fsw, eta)
    rip_min = buck_ripple(vmin, vout, l, fsw, eta) if vmin > vout else 0.0
    i_peak = iout + rip_max / 2.0
    i_rms = inductor_rms(iout, rip_max)
    rep.results.update({"inductance_h": l, "ripple_a_at_vin_max": rip_max,
                        "ripple_a_at_vin_min": rip_min, "ripple_ratio_actual": rip_max / iout,
                        "inductor_peak_a": i_peak, "inductor_rms_a": i_rms})
    rep.line(f"L = {si(l, 'H')}: ripple {si(rip_max, 'A')} p-p at {vmax:g} V "
             f"({100 * rip_max / iout:.0f} % of Iout), {si(rip_min, 'A')} at {vmin:g} V")
    rep.line(f"inductor peak {si(i_peak, 'A')}, RMS {si(i_rms, 'A')}")
    inductor_checks(rep, opts, i_peak, i_rms)

    ilim = opt(opts, "ilim_min", "A")
    if ilim is not None:
        imax_ic = ilim - rip_max / 2.0
        rep.results["iout_max_ic_a"] = imax_ic
        rep.check("switch current limit", imax_ic >= iout,
                  f"I_LIM(min) - dIL/2 = {si(imax_ic, 'A')} vs Iout {si(iout, 'A')} (SLVA477B "
                  "Eq. 3)")

    # output capacitor
    esr = positive(opt(opts, "esr", "ohm", 0.0) or 0.0, "--esr", True)
    dv = opt(opts, "vripple", "V")
    if dv is not None:
        positive(dv, "--vripple")
        c_min = cout_for_ripple(rip_max, fsw, dv, esr)
        rep.results["cout_min_ripple_f"] = c_min
        rep.results["esr_max_ohm"] = dv / rip_max
        if c_min is None:
            rep.check("output ripple", False, f"ESR {si(esr, 'ohm')} x {si(rip_max, 'A')} alone "
                                              f"exceeds {si(dv, 'V')}")
        else:
            rep.line(f"C_out >= {si(c_min, 'F')} effective for {si(dv, 'V')} p-p "
                     f"(ESR {si(esr, 'ohm')}); ESR must stay below {si(dv / rip_max, 'ohm')}")
    cout = opt(opts, "cout", "F")
    if cout is not None:
        positive(cout, "--cout")
        v_c = rip_max / (8.0 * fsw * cout)
        v_esr = esr * rip_max
        rep.results.update({"vripple_cap_v": v_c, "vripple_esr_v": v_esr,
                            "vripple_bound_v": v_c + v_esr})
        rep.line(f"with C_out {si(cout, 'F')}: {si(v_c, 'V')} (C) + {si(v_esr, 'V')} (ESR) <= "
                 f"{si(v_c + v_esr, 'V')} p-p (sum is an upper bound)")
        if dv is not None:
            rep.check("output ripple", v_c + v_esr <= dv,
                      f"{si(v_c + v_esr, 'V')} vs target {si(dv, 'V')}")
        rep.notes.append("--cout is the effective capacitance at Vout: ceramic X5R/X7R lose "
                         "capacitance under DC bias (Murata FAQ); read the bias curve")
    step, vos = opt(opts, "istep", "A"), opt(opts, "vovershoot", "V")
    if (step is None) != (vos is None):
        raise UsageError("MISSING_PARAMETER", "--istep and --vovershoot go together")
    if step is not None and vos is not None:
        c_os = l * step ** 2 / (2.0 * vout * positive(vos, "--vovershoot"))
        rep.results["cout_min_overshoot_f"] = c_os
        rep.line(f"C_out >= {si(c_os, 'F')} for a {si(step, 'A')} load release with "
                 f"{si(vos, 'V')} overshoot (SLVA477B Eq. 14)")

    # input capacitor
    icin = buck_cin_rms(iout, vmin, vmax, vout)
    d_at_min = min(vout / vmin, 1.0)
    icin_vmin = iout * math.sqrt(d_at_min * (1.0 - d_at_min))
    rep.results["cin_rms_a"] = icin
    rep.results["cin_rms_a_at_vin_min"] = icin_vmin
    rep.line(f"input capacitor RMS current up to {si(icin, 'A')} over the input range "
             f"({si(icin_vmin, 'A')} at Vin min; TPS54560 Eq. 38, largest at D = 0.5)")
    dvin = opt(opts, "vin_ripple", "V")
    if dvin is not None:
        cin = iout * 0.25 / (fsw * positive(dvin, "--vin-ripple"))
        rep.results["cin_min_f"] = cin
        rep.line(f"C_in >= {si(cin, 'F')} effective for {si(dvin, 'V')} input ripple "
                 "(TPS54560 Eq. 39, D = 0.5 worst case)")

    # minimum on-time
    t_on = vout / (vmax * fsw)
    rep.results["t_on_min_actual_s"] = t_on
    ton_min = opt(opts, "ton_min", "s")
    if ton_min is not None:
        positive(ton_min, "--ton-min")
        rep.results["fsw_max_for_ton_hz"] = vout / (vmax * ton_min)
        ok = rep.check("minimum on-time", t_on >= ton_min,
                       f"t_on {si(t_on, 's')} at Vin {vmax:g} V vs t_on(min) {si(ton_min, 's')}; "
                       f"fsw must stay below {si(vout / (vmax * ton_min), 'Hz')}")
        if ok:
            close = t_on < TON_MARGIN * ton_min
            rep.check("on-time margin", not close,
                      (f"t_on is within 20 % of t_on(min) (common practice: keep margin for "
                       "frequency and t_on(min) spread)") if close else
                      f"t_on is {t_on / ton_min:.2f} x t_on(min)", warn_only=True)
    else:
        rep.notes.append(f"shortest on-time {si(t_on, 's')}; give --ton-min from the datasheet "
                         "to check pulse skipping at high Vin")

    # maximum duty / dropout
    dmax_opt, toff = opts.get("dmax"), opt(opts, "toff_min", "s")
    if dmax_opt is not None and toff is not None:
        raise UsageError("BAD_VALUE", "give --dmax or --toff-min, not both")
    dmax = parse_fraction(dmax_opt, "--dmax") if dmax_opt is not None else (
        1.0 - toff * fsw if toff is not None else None)
    vf = opt(opts, "vf", "V")
    if dmax is not None:
        if not 0 < dmax <= 1:
            raise UsageError("BAD_VALUE", "maximum duty must be in (0, 1]")
        rdc = opt(opts, "rdc", "ohm", 0.0) or 0.0
        rds = opt(opts, "rdson_hs", "ohm", 0.0) or 0.0
        vin_need = buck_vin_min_for_dmax(vout, iout, dmax, rdc, rds, vf or 0.0)
        rep.results.update({"duty_limit": dmax, "vin_min_required_v": vin_need})
        rep.check("maximum duty / dropout", vmin >= vin_need,
                  f"Vin min {vmin:g} V vs {vin_need:.3f} V needed at D_max {dmax:.3f} "
                  "(TPS54560 Eq. 1)")
        if opts.get("rdc") is None or opts.get("rdson_hs") is None:
            rep.notes.append("dropout check without --rdc and/or --rdson-hs ignores those drops "
                             "(optimistic)")
    if vf is not None:
        p_d = iout * vf * (1.0 - d_lo)
        rep.results.update({"diode_avg_a": iout, "diode_power_w": p_d})
        rep.line(f"catch diode: I_F = {si(iout, 'A')}, P = {si(p_d, 'W')} at Vin {vmax:g} V "
                 "(SLVA477B Eq. 7-8)")
    rep.summary = (f"buck {vmin:g}-{vmax:g} V -> {vout:g} V / {si(iout, 'A')} at {si(fsw, 'Hz')}: "
                   f"L {si(l, 'H')}, ripple {si(rip_max, 'A')}, peak {si(i_peak, 'A')}")
    return rep


def do_boost(opts: Dict[str, Any]) -> Report:
    rep = Report("boost")
    vmin = positive(need(opts, "vin_min", "V"), "--vin-min")
    vmax = positive(need(opts, "vin_max", "V"), "--vin-max")
    vout = positive(need(opts, "vout", "V"), "--vout")
    iout = positive(need(opts, "iout", "A"), "--iout")
    fsw = positive(need(opts, "fsw", "Hz"), "--fsw")
    if opts.get("efficiency") is None:
        raise UsageError("MISSING_PARAMETER", "--efficiency is required for a boost (the "
                         "datasheet efficiency curve at Vin min and full load; TI SLVA372D)")
    eta = parse_fraction(opts["efficiency"], "--efficiency")
    if not 0 < eta <= 1:
        raise UsageError("BAD_VALUE", "--efficiency must be in (0, 1]")
    if vmin > vmax:
        raise UsageError("BAD_VALUE", "--vin-min is above --vin-max")
    vtyp = opt(opts, "vin_typ", "V")
    rep.inputs.update({"vin_min_v": vmin, "vin_max_v": vmax, "vout_v": vout, "iout_a": iout,
                       "fsw_hz": fsw, "efficiency": eta})
    rep.sources.append(SRC_SLVA372)
    if vmax >= vout:
        rep.check("step-up", False, f"Vin max {vmax:g} V is not below Vout {vout:g} V: a boost "
                                    "cannot regulate down (the input passes through the diode)")
    d = boost_duty(vmin, vout, eta)
    if d <= 0:
        rep.summary = "Vout must be above Vin"
        return rep
    d_lo = max(1.0 - vmax / vout, 0.0)
    rep.results.update({"duty_max": d, "duty_min_ideal": d_lo})
    rep.line(f"duty {d:.3f} at Vin {vmin:g} V (eta {eta:g}); {d_lo:.3f} at {vmax:g} V (ideal)")
    k = ripple_ratio(opts, rep)
    if vtyp is None:
        vtyp = vmin
        rep.notes.append("--vin-typ not given: the inductor estimate uses Vin min")
    rip_target = k * iout * vout / vtyp
    l_calc = boost_inductance(vtyp, vout, rip_target, fsw)
    rep.results["inductance_for_ratio_h"] = l_calc
    l = pick_inductance(rep, opts, l_calc)
    rip = vmin * d / (fsw * l)
    i_in = iout / (1.0 - d)
    i_sw = i_in + rip / 2.0
    i_rms = inductor_rms(i_in, rip)
    rep.results.update({"inductance_h": l, "ripple_a": rip, "input_current_avg_a": i_in,
                        "switch_peak_a": i_sw, "inductor_rms_a": i_rms})
    rep.line(f"L = {si(l, 'H')} (estimate {si(l_calc, 'H')}): ripple {si(rip, 'A')} p-p at "
             f"Vin {vmin:g} V")
    rep.line(f"input current {si(i_in, 'A')}, switch / inductor peak {si(i_sw, 'A')}, inductor "
             f"RMS {si(i_rms, 'A')} (computed)")
    inductor_checks(rep, opts, i_sw, i_rms)
    ilim = opt(opts, "ilim_min", "A")
    if ilim is not None:
        imax_ic = (ilim - rip / 2.0) * (1.0 - d)
        rep.results["iout_max_ic_a"] = imax_ic
        rep.check("switch current limit", imax_ic >= iout,
                  f"(I_LIM(min) - dIL/2) x (1 - D) = {si(imax_ic, 'A')} vs Iout {si(iout, 'A')} "
                  "(SLVA372D Eq. 3)")
    esr = positive(opt(opts, "esr", "ohm", 0.0) or 0.0, "--esr", True)
    v_esr = esr * (i_in + rip / 2.0)
    dv = opt(opts, "vripple", "V")
    if dv is not None:
        left = positive(dv, "--vripple") - v_esr
        if left <= 0:
            rep.check("output ripple", False, f"ESR ripple {si(v_esr, 'V')} alone exceeds "
                                              f"{si(dv, 'V')}")
        else:
            c_min = iout * d / (fsw * left)
            rep.results["cout_min_ripple_f"] = c_min
            rep.line(f"C_out >= {si(c_min, 'F')} effective for {si(dv, 'V')} p-p (ESR part "
                     f"{si(v_esr, 'V')}, SLVA372D Eq. 12-13)")
    cout = opt(opts, "cout", "F")
    if cout is not None:
        v_c = iout * d / (fsw * positive(cout, "--cout"))
        rep.results.update({"vripple_cap_v": v_c, "vripple_esr_v": v_esr,
                            "vripple_bound_v": v_c + v_esr})
        rep.line(f"with C_out {si(cout, 'F')}: {si(v_c, 'V')} + {si(v_esr, 'V')} (ESR) p-p")
        if dv is not None:
            rep.check("output ripple", v_c + v_esr <= dv, f"{si(v_c + v_esr, 'V')} vs {si(dv, 'V')}")
    vf = opt(opts, "vf", "V")
    if vf is not None:
        rep.results.update({"diode_avg_a": iout, "diode_peak_a": i_sw, "diode_power_w": iout * vf})
        rep.line(f"diode: I_F = {si(iout, 'A')} average, {si(i_sw, 'A')} peak, P = "
                 f"{si(iout * vf, 'W')} (SLVA372D Eq. 7-8)")
    dmax = opts.get("dmax")
    if dmax is not None:
        dm = parse_fraction(dmax, "--dmax")
        rep.check("maximum duty", d <= dm, f"D {d:.3f} vs D_max {dm:.3f}")
    ton_min = opt(opts, "ton_min", "s")
    if ton_min is not None and d_lo > 0:
        t_on = d_lo / fsw
        rep.results["t_on_min_actual_s"] = t_on
        rep.check("minimum on-time", t_on >= ton_min,
                  f"t_on {si(t_on, 's')} at Vin {vmax:g} V vs t_on(min) {si(ton_min, 's')} "
                  "(computed; below it the part skips pulses)")
    rep.summary = (f"boost {vmin:g}-{vmax:g} V -> {vout:g} V / {si(iout, 'A')}: D {d:.2f}, "
                   f"L {si(l, 'H')}, switch peak {si(i_sw, 'A')}")
    return rep


def do_ldo(opts: Dict[str, Any]) -> Report:
    rep = Report("ldo")
    vmin = positive(need(opts, "vin_min", "V", "lowest input (flat battery, sagging USB)"),
                    "--vin-min")
    vmax = positive(need(opts, "vin_max", "V", "highest input"), "--vin-max")
    vout = positive(need(opts, "vout", "V"), "--vout")
    iout = positive(need(opts, "iout", "A", "peak load current"), "--iout", True)
    vdo = positive(need(opts, "dropout", "V", "datasheet maximum dropout at this current over "
                                             "temperature"), "--dropout", True)
    ignd = opt(opts, "ignd", "A")
    if ignd is None:
        ignd = 0.0
        rep.notes.append("--ignd (ground current at the load) not given: Vin x Ignd left out")
    if vmin > vmax:
        raise UsageError("BAD_VALUE", "--vin-min is above --vin-max")
    rep.inputs.update({"vin_min_v": vmin, "vin_max_v": vmax, "vout_v": vout, "iout_a": iout,
                       "dropout_v": vdo, "ignd_a": ignd})
    rep.sources.append(SRC_LM317)
    margin = vmin - vout - vdo
    rep.results["dropout_margin_v"] = margin
    rep.check("dropout", margin >= 0, f"Vin min {vmin:g} V - Vout {vout:g} V - dropout "
                                      f"{si(vdo, 'V')} = {margin:+.3f} V")
    p = ldo_power(vmax, vout, iout, ignd)
    rep.results["power_w"] = p
    rep.line(f"P = ({vmax:g} - {vout:g}) x {si(iout, 'A')} + {vmax:g} x {si(ignd, 'A')} = "
             f"{si(p, 'W')} at Vin max")
    ta, theta = opt(opts, "ta", "degC"), opt(opts, "theta_ja", "C/W")
    if (ta is None) != (theta is None):
        raise UsageError("MISSING_PARAMETER", "--ta and --theta-ja go together")
    if ta is not None and theta is not None:
        positive(theta, "--theta-ja")
        tj = junction_temp(p, ta, theta)
        rep.inputs.update({"ta_c": ta, "theta_ja_c_per_w": theta})
        rep.results["tj_c"] = tj
        rep.line(f"Tj = {ta:g} + {si(p, 'W')} x {theta:g} C/W = {tj:.1f} C")
        rep.notes.append("theta_JA from the datasheet is a JEDEC-board figure; the TI TLV755P "
                         "datasheet lists 231.1 C/W (JEDEC) and 100.8 C/W (its EVM) for the same "
                         "SOT-23-5")
        tj_max = opt(opts, "tj_max", "degC")
        if tj_max is not None:
            imax = ldo_max_current(vmax, vout, ignd, ta, tj_max, theta)
            rep.results["iout_max_for_tj_a"] = imax
            rep.check("junction temperature", tj <= tj_max,
                      f"Tj {tj:.1f} C vs {tj_max:g} C; largest Iout for this limit "
                      f"{si(max(imax, 0.0), 'A')}")
    rep.summary = (f"LDO {vmin:g}-{vmax:g} V -> {vout:g} V at {si(iout, 'A')}: dropout margin "
                   f"{margin:+.3f} V, {si(p, 'W')}")
    if "tj_c" in rep.results:
        rep.summary += f", Tj {rep.results['tj_c']:.1f} C"
    return rep


def vref_limits(opts: Dict[str, Any], vref: float) -> Tuple[float, float]:
    lo, hi = opt(opts, "vref_min", "V"), opt(opts, "vref_max", "V")
    tol = opts.get("vref_tol")
    if tol is not None and (lo is not None or hi is not None):
        raise UsageError("BAD_VALUE", "give --vref-tol or --vref-min/--vref-max, not both")
    if tol is not None:
        t = parse_quantity(str(tol).rstrip("%"), "", "--vref-tol") / 100.0
        return vref * (1 - t), vref * (1 + t)
    if lo is None or hi is None:
        raise UsageError("MISSING_PARAMETER",
                         "give the reference limits from the datasheet: --vref-min and "
                         "--vref-max, or --vref-tol in %")
    if not lo <= vref <= hi:
        raise UsageError("BAD_VALUE", "need --vref-min <= --vref <= --vref-max")
    return lo, hi


def do_divider(opts: Dict[str, Any]) -> Report:
    rep = Report("divider")
    vref = positive(need(opts, "vref", "V", "the datasheet feedback reference (typical)"),
                    "--vref")
    vout = positive(need(opts, "vout", "V"), "--vout")
    if vout <= vref:
        raise UsageError("BAD_VALUE", "--vout must be above --vref")
    vlo, vhi = vref_limits(opts, vref)
    series = str(opts.get("series") or "E96").upper()
    if series not in eseries.SERIES:
        raise UsageError("BAD_VALUE", f"--series must be one of {', '.join(eseries.SERIES)}")
    tol = (parse_quantity(str(opts["tol"]).rstrip("%"), "", "--tol") if opts.get("tol") is not None
           else eseries.TOLERANCE_PCT[series])
    if opts.get("tol") is None:
        rep.notes.append(f"resistor tolerance {tol:g} % (usual for {series}); pass --tol for "
                         "the parts on the BOM")
    rmin = opt(opts, "rmin", "ohm", 1e3)
    rmax = opt(opts, "rmax", "ohm", 1e6)
    ifb = opt(opts, "ifb", "A")
    r2_max = None
    if ifb is not None and ifb > 0:
        r2_max = vref / (100.0 * ifb)
        rep.results["r2_max_ohm"] = r2_max
        rep.line(f"R2 <= Vref / (100 x I_FB) = {eseries.fmt(r2_max)} (SLVA477B Eq. 9, 11)")
    top = int(opts.get("top") or 3)
    rep.inputs.update({"vref_v": vref, "vref_min_v": vlo, "vref_max_v": vhi, "vout_v": vout,
                       "series": series, "tol_pct": tol, "ifb_a": ifb})
    rep.sources.append(SRC_SLVA477)
    try:
        pairs = eseries.ratio_search(vout / vref - 1.0, "ratio", series, rmin, rmax,  # type: ignore[arg-type]
                                     None, 400, tol)
    except eseries.UsageError as exc:
        raise UsageError("BAD_VALUE", str(exc)) from None
    if r2_max is not None:
        pairs = [p for p in pairs if p["r2"] <= r2_max * (1 + 1e-9)]
    if not pairs:
        raise UsageError("NO_SOLUTION", "no E-series pair in the allowed range; widen --rmin/"
                                        "--rmax or check --ifb")
    t = tol / 100.0
    out = []
    for p in pairs[:top]:
        r1, r2 = p["r1"], p["r2"]
        ratios = [r1 * a / (r2 * b) for a in (1 - t, 1 + t) for b in (1 - t, 1 + t)]
        ib = abs(ifb or 0.0)
        v_nom = vref * (1 + r1 / r2)
        v_lo = vlo * (1 + min(ratios)) - ib * r1 * (1 + t)
        v_hi = vhi * (1 + max(ratios)) + ib * r1 * (1 + t)
        out.append({"r1_ohm": r1, "r2_ohm": r2, "vout_nominal_v": v_nom,
                    "vout_error_pct": (v_nom - vout) / vout * 100.0,
                    "vout_min_v": v_lo, "vout_max_v": v_hi,
                    "worst_case_pct": max(v_hi - vout, vout - v_lo) / vout * 100.0,
                    "divider_current_a": vref / r2})
    rep.results["pairs"] = out
    for o in out:
        rep.line(f"R1 {eseries.fmt(o['r1_ohm']):>6}  R2 {eseries.fmt(o['r2_ohm']):>6}  Vout "
                 f"{o['vout_nominal_v']:.4f} V ({o['vout_error_pct']:+.2f} %), worst case "
                 f"{o['vout_min_v']:.4f}-{o['vout_max_v']:.4f} V (+/-{o['worst_case_pct']:.2f} %)")
    best = out[0]
    vtol = opts.get("vout_tol")
    if vtol is not None:
        limit = parse_quantity(str(vtol).rstrip("%"), "", "--vout-tol")
        rep.check("output tolerance", best["worst_case_pct"] <= limit,
                  f"worst case +/-{best['worst_case_pct']:.2f} % vs +/-{limit:g} %")
    rep.notes.append("R1 is Vout to FB, R2 is FB to ground; the worst case adds the resistor "
                     "corners, the Vref limits and +/- I_FB x R1 (computed)")
    rep.summary = (f"R1 {eseries.fmt(best['r1_ohm'])}, R2 {eseries.fmt(best['r2_ohm'])} ({series}): "
                   f"{best['vout_nominal_v']:.4f} V nominal, {best['vout_min_v']:.3f}-"
                   f"{best['vout_max_v']:.3f} V worst case")
    return rep


def do_uvlo(opts: Dict[str, Any]) -> Report:
    rep = Report("uvlo")
    vstart = positive(need(opts, "vstart", "V", "input voltage where the converter should start"),
                      "--vstart")
    vstop = positive(need(opts, "vstop", "V", "input voltage where it should stop"), "--vstop")
    if vstop >= vstart:
        raise UsageError("BAD_VALUE", "--vstop must be below --vstart")
    if opts.get("en_rising") is None:
        raise UsageError("MISSING_PARAMETER", "--en-rising is required: the EN rising threshold "
                         "from the datasheet (VALUE or MIN:TYP:MAX)")
    for key in ("ip", "ih"):
        if opts.get(key) is None:
            raise UsageError("MISSING_PARAMETER",
                             f"--{key} is required: the EN {'pull-up' if key == 'ip' else 'hysteresis'}"
                             " current from the datasheet (write 0 if the part has none)")
    ven_r = parse_range(opts["en_rising"], "V", "--en-rising")
    if opts.get("en_falling") is None:
        ven_f = ven_r
        rep.notes.append("--en-falling not given: the falling threshold equals the rising one "
                         "(parts with one EN threshold, e.g. TPS54560)")
    else:
        ven_f = parse_range(opts["en_falling"], "V", "--en-falling")
    ip = parse_range(opts["ip"], "A", "--ip")
    ih = parse_range(opts["ih"], "A", "--ih")
    series = str(opts.get("series") or "E96").upper()
    if series not in eseries.SERIES:
        raise UsageError("BAD_VALUE", f"--series must be one of {', '.join(eseries.SERIES)}")
    tol = (parse_quantity(str(opts["tol"]).rstrip("%"), "", "--tol") if opts.get("tol") is not None
           else eseries.TOLERANCE_PCT[series]) / 100.0
    rep.inputs.update({"vstart_v": vstart, "vstop_v": vstop, "en_rising_v": ven_r,
                       "en_falling_v": ven_f, "ip_a": ip, "ih_a": ih, "series": series,
                       "tol": tol})
    rep.sources.append(SRC_TPS54202)
    r_top, r_bot = uvlo_resistors(vstart, vstop, ven_r[1], ven_f[1], ip[1], ih[1])
    rt, rb = eseries.nearest(r_top, series)["nearest"], eseries.nearest(r_bot, series)["nearest"]
    s_nom, p_nom = uvlo_window(rt, rb, ven_r[1], ven_f[1], ip[1], ih[1])
    tied = opts.get("en_falling") is None
    starts, stops, hyst = [], [], []
    for vr, vf_, i_p, i_h, ft, fb in itertools.product((ven_r[0], ven_r[2]), (ven_f[0], ven_f[2]),
                                                       (ip[0], ip[2]), (ih[0], ih[2]),
                                                       (1 - tol, 1 + tol), (1 - tol, 1 + tol)):
        if tied:
            vf_ = vr  # one comparator threshold: the same value on both edges in a given part
        s, p = uvlo_window(rt * ft, rb * fb, vr, vf_, i_p, i_h)
        starts.append(s)
        stops.append(p)
        hyst.append(s - p)
    rep.results.update({"r_top_ideal_ohm": r_top, "r_bottom_ideal_ohm": r_bot,
                        "r_top_ohm": rt, "r_bottom_ohm": rb,
                        "vstart_nominal_v": s_nom, "vstop_nominal_v": p_nom,
                        "vstart_min_v": min(starts), "vstart_max_v": max(starts),
                        "vstop_min_v": min(stops), "vstop_max_v": max(stops)})
    rep.line(f"ideal: R_top {eseries.fmt(r_top)}, R_bottom {eseries.fmt(r_bot)} (TPS54202 Eq. 1-2)")
    rep.line(f"{series}: R_top {eseries.fmt(rt)}, R_bottom {eseries.fmt(rb)} -> start "
             f"{s_nom:.3f} V, stop {p_nom:.3f} V (typical values)")
    rep.line(f"over tolerance: start {min(starts):.3f}-{max(starts):.3f} V, stop "
             f"{min(stops):.3f}-{max(stops):.3f} V")
    rep.results["hysteresis_min_v"] = min(hyst)
    rep.check("hysteresis in every corner", min(hyst) > 0,
              f"smallest start - stop over the tolerance corners {min(hyst):.3f} V")
    src_min = opt(opts, "source_min", "V")
    if src_min is not None:
        rep.check("starts on the weakest source", max(starts) <= src_min,
                  f"highest start {max(starts):.3f} V vs source minimum {src_min:g} V")
    reg_min = opt(opts, "reg_vin_min", "V")
    if reg_min is not None:
        rep.check("stops before leaving the VIN range", min(stops) >= reg_min,
                  f"lowest stop {min(stops):.3f} V vs regulator VIN min {reg_min:g} V",
                  warn_only=True)
    i_div = vstart / (rt + rb)
    rep.results["divider_current_at_start_a"] = i_div
    rep.notes.append(f"divider draws {si(i_div, 'A')} at Vstart from the input, also in sleep")
    rep.summary = (f"R_top {eseries.fmt(rt)}, R_bottom {eseries.fmt(rb)}: start {s_nom:.2f} V "
                   f"({min(starts):.2f}-{max(starts):.2f}), stop {p_nom:.2f} V "
                   f"({min(stops):.2f}-{max(stops):.2f})")
    return rep


def parse_drop(spec: str, current: Optional[float]) -> Tuple[str, float]:
    """'schottky:0.4', 'cable:0.15ohm' (needs --current), or a bare '0.4'."""
    name, _, val = str(spec).rpartition(":")
    name = name or "drop"
    v = val.strip()
    for suffix in ("ohms", "ohm", "Ω"):
        if v.endswith(suffix):
            if current is None:
                raise UsageError("MISSING_PARAMETER", f"drop {spec!r} is a resistance: give "
                                                      "--current")
            return name, parse_quantity(v[:-len(suffix)], "", spec) * current
    return name, parse_quantity(v, "V", spec)


def do_source_check(opts: Dict[str, Any]) -> Report:
    rep = Report("source-check")
    preset = opts.get("source")
    smin, smax = opt(opts, "source_min", "V"), opt(opts, "source_max", "V")
    if preset is not None:
        if preset not in SOURCES:
            raise UsageError("BAD_VALUE", f"unknown --source {preset!r}; use one of "
                                          + ", ".join(SOURCES) + " or --source-min/--source-max")
        lo, hi, what, src = SOURCES[preset]
        smin = lo if smin is None else smin
        smax = hi if smax is None else smax
        rep.notes.append(f"{preset}: {what}, {lo:g}-{hi:g} V; cable and connector drops come on "
                         "top (add them with --drop)")
        rep.sources.append(src)
    if smin is None:
        raise UsageError("MISSING_PARAMETER", "give --source PRESET or --source-min (the lowest "
                                              "voltage the source guarantees)")
    reg_min = need(opts, "reg_vin_min", "V", "the regulator's specified minimum input voltage")
    current = opt(opts, "current", "A")
    drops = [parse_drop(d, current) for d in (opts.get("drop") or [])]
    total = sum(v for _, v in drops)
    vin_low = smin - total
    reqs = [("regulator VIN min", reg_min)]
    uv = opt(opts, "uvlo_rising_max", "V")
    if uv is not None:
        reqs.append(("UVLO rising max", uv))
    else:
        rep.notes.append("no --uvlo-rising-max: a part may refuse to start below its UVLO "
                         "rising threshold even when VIN min is met")
    vout, vdo = opt(opts, "vout", "V"), opt(opts, "dropout", "V")
    if vout is not None:
        if vdo is None:
            raise UsageError("MISSING_PARAMETER", "--vout needs --dropout (datasheet maximum at "
                                                  "the load current)")
        reqs.append(("Vout + dropout", vout + vdo))
    name, req = max(reqs, key=lambda r: r[1])
    margin = vin_low - req
    rep.inputs.update({"source_min_v": smin, "source_max_v": smax,
                       "drops": [{"name": n, "v": v} for n, v in drops],
                       "requirements": [{"name": n, "v": v} for n, v in reqs]})
    rep.results.update({"total_drop_v": total, "vin_at_regulator_min_v": vin_low,
                        "binding_requirement": name, "required_v": req, "margin_v": margin})
    chain = " - ".join([f"{smin:g}"] + [f"{v:g} ({n})" for n, v in drops])
    rep.line(f"lowest input at the regulator: {chain} = {vin_low:.3f} V")
    for n, v in reqs:
        rep.line(f"  needs {v:.3f} V ({n})")
    rep.check("input headroom", margin >= 0,
              f"{vin_low:.3f} V vs {req:.3f} V ({name}): margin {margin:+.3f} V")
    reg_max = opt(opts, "reg_vin_max", "V")
    if reg_max is not None:
        if smax is None:
            raise UsageError("MISSING_PARAMETER", "--reg-vin-max needs --source-max or a preset")
        rep.check("input maximum", smax <= reg_max,
                  f"source max {smax:g} V (drops can be near zero at light load) vs regulator "
                  f"VIN max {reg_max:g} V")
    rep.summary = (f"{vin_low:.3f} V at the regulator vs {req:.3f} V needed ({name}): "
                   f"margin {margin:+.3f} V")
    return rep


# =============================================================================
# CLI
# =============================================================================


def build_parser() -> Tuple[argparse.ArgumentParser, Dict[str, argparse.ArgumentParser]]:
    p = Parser(prog="power_stage.py",
               description="Buck / boost power stage, LDO, feedback divider, EN-pin UVLO "
                           "divider and input-source headroom, with sourced formulas.",
               formatter_class=argparse.RawDescriptionHelpFormatter,
               epilog=__doc__.split("\n\n", 1)[1])
    add_json_flag(p, top=True)
    sp = p.add_subparsers(dest="cmd", required=True, parser_class=Parser)
    subs: Dict[str, argparse.ArgumentParser] = {}

    def common_sw(s: argparse.ArgumentParser) -> None:
        s.add_argument("--vin-min", help="lowest input V")
        s.add_argument("--vin-max", help="highest input V")
        s.add_argument("--vout", help="output V")
        s.add_argument("--iout", help="maximum load current A")
        s.add_argument("--fsw", help="switching frequency Hz (datasheet minimum if it varies)")
        s.add_argument("--efficiency", help="efficiency 0..1 or %% (datasheet curve)")
        s.add_argument("--ripple-ratio", help="inductor ripple / output current (default 0.3)")
        s.add_argument("--inductance", help="chosen inductor H (default: nearest E12)")
        s.add_argument("--isat", help="inductor saturation current A")
        s.add_argument("--irms-rating", help="inductor RMS (temperature-rise) rating A")
        s.add_argument("--ilim-min", help="switch current limit, datasheet minimum A")
        s.add_argument("--ilim-max", help="switch current limit, datasheet maximum A")
        s.add_argument("--vripple", help="output ripple target V p-p")
        s.add_argument("--esr", help="output capacitor ESR ohm (default 0)")
        s.add_argument("--cout", help="effective output capacitance after DC bias F")
        s.add_argument("--vf", help="diode forward voltage V (asynchronous designs)")
        s.add_argument("--dmax", help="maximum duty of the part 0..1")
        s.add_argument("--ton-min", help="minimum on-time of the part s")

    s = sp.add_parser("buck", help="buck power stage (TI SLVA477B)")
    common_sw(s)
    s.add_argument("--toff-min", help="minimum off-time s (alternative to --dmax)")
    s.add_argument("--rdc", help="inductor DCR + trace resistance ohm (dropout check)")
    s.add_argument("--rdson-hs", help="high-side switch RDS(on) ohm (dropout check)")
    s.add_argument("--istep", help="load step A (with --vovershoot)")
    s.add_argument("--vovershoot", help="allowed overshoot V")
    s.add_argument("--vin-ripple", help="input ripple target V p-p")
    subs["buck"] = s

    s = sp.add_parser("boost", help="boost power stage (TI SLVA372D)")
    common_sw(s)
    s.add_argument("--vin-typ", help="typical input V for the inductor estimate")
    subs["boost"] = s

    s = sp.add_parser("ldo", help="LDO dropout, dissipation and Tj")
    s.add_argument("--vin-min", help="lowest input V")
    s.add_argument("--vin-max", help="highest input V")
    s.add_argument("--vout", help="output V")
    s.add_argument("--iout", help="load current A")
    s.add_argument("--dropout", help="datasheet max dropout at this current V")
    s.add_argument("--ignd", help="ground current at this load A")
    s.add_argument("--ta", help="ambient C")
    s.add_argument("--theta-ja", help="junction-to-ambient C/W")
    s.add_argument("--tj-max", help="junction limit C")
    subs["ldo"] = s

    s = sp.add_parser("divider", help="feedback divider with E-series and worst case")
    s.add_argument("--vref", help="feedback reference V (typical)")
    s.add_argument("--vref-min", help="reference minimum V (datasheet)")
    s.add_argument("--vref-max", help="reference maximum V (datasheet)")
    s.add_argument("--vref-tol", help="or reference tolerance in %%")
    s.add_argument("--vout", help="target output V")
    s.add_argument("--series", help="E6..E192 (default E96)")
    s.add_argument("--tol", help="resistor tolerance %% (default: the series' usual)")
    s.add_argument("--rmin", help="smallest resistor (default 1k)")
    s.add_argument("--rmax", help="largest resistor (default 1M)")
    s.add_argument("--ifb", help="FB pin bias current A (datasheet)")
    s.add_argument("--vout-tol", help="allowed output tolerance %% (check)")
    s.add_argument("--top", help="pairs to list (default 3)")
    subs["divider"] = s

    s = sp.add_parser("uvlo", help="EN-pin UVLO divider (TI TPS54202 equations)")
    s.add_argument("--vstart", help="input V where the converter starts")
    s.add_argument("--vstop", help="input V where it stops")
    s.add_argument("--en-rising", help="EN rising threshold V, VALUE or MIN:TYP:MAX")
    s.add_argument("--en-falling", help="EN falling threshold V (default: = rising)")
    s.add_argument("--ip", help="EN pull-up current A while disabled, VALUE or MIN:TYP:MAX")
    s.add_argument("--ih", help="EN hysteresis current A once enabled, VALUE or MIN:TYP:MAX")
    s.add_argument("--series", help="E-series for the resistors (default E96)")
    s.add_argument("--tol", help="resistor tolerance %% (default: the series' usual)")
    s.add_argument("--source-min", help="optional: weakest source V (start check)")
    s.add_argument("--reg-vin-min", help="optional: regulator VIN min (stop check)")
    subs["uvlo"] = s

    s = sp.add_parser("source-check", help="source minus drops vs regulator VIN min and UVLO")
    s.add_argument("--source", help="preset: " + ", ".join(SOURCES))
    s.add_argument("--source-min", help="lowest source voltage V")
    s.add_argument("--source-max", help="highest source voltage V")
    s.add_argument("--drop", action="append", help="series drop NAME:VOLTS or NAME:OHMSohm "
                                                   "(repeat)")
    s.add_argument("--current", help="load current A for resistive drops")
    s.add_argument("--reg-vin-min", help="regulator minimum input V (datasheet)")
    s.add_argument("--uvlo-rising-max", help="regulator UVLO rising threshold, maximum V")
    s.add_argument("--vout", help="optional: output V (with --dropout) for LDO / buck dropout")
    s.add_argument("--dropout", help="optional: dropout at the load V")
    s.add_argument("--reg-vin-max", help="optional: regulator maximum input V")
    subs["source-check"] = s

    for s in subs.values():
        add_json_flag(s)
    return p, subs


HANDLERS: Dict[Optional[str], Callable[[Dict[str, Any]], Report]] = {
    "buck": do_buck, "boost": do_boost, "ldo": do_ldo, "divider": do_divider, "uvlo": do_uvlo,
    "source-check": do_source_check,
}


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run(ACTION, build_parser, HANDLERS, argv)


if __name__ == "__main__":
    sys.exit(main())
