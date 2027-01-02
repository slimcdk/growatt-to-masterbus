#!/usr/bin/env python3
"""Battery-life calculator for duty-cycled loads: average current, expected life, the
state that dominates.

Method (charge balance; computed):

  1. Each state of the load profile has a current at the regulated rail and a time per
     cycle (--state NAME:CURRENT:DURATION), or a fraction of time (--duty NAME:CURRENT:
     FRACTION). One state may use 'rest' to fill the remainder of --period.
  2. Battery current of a state:
       --regulator none      I_bat = I_load
       --regulator ldo       I_bat = I_load + I_q                 (linear: input current =
                                                                   output current + ground)
       --regulator switcher  I_bat = I_load x V_rail / (eta x V_bat) + I_q
     eta comes from the regulator's efficiency curve at that load (give a per-state value
     as a 4th field, e.g. sleep:5uA:rest:0.6, because switcher efficiency falls at
     microamp loads). I_q is added in every state (conservative).
  3. Average battery current = sum(I_bat x t) / period + always-on battery-side currents
     (--extra: protection IC, divider, charger leakage) + self-discharge expressed as a
     current: capacity x (%/year) / 8766 h (computed linearisation).
  4. Usable capacity = rated capacity x product of the derating factors (--derate
     NAME:FACTOR for temperature, cut-off voltage, ageing ...). The factors come from
     the cell maker's datasheet curves; none are assumed. Without any, the life is an
     upper bound and the result is a warning.
  5. Life = usable capacity / average current. The state with the largest share of the
     charge per cycle is reported as dominant.

Datasheet example (Energizer CR2032 datasheet, form 2032NA0618): 235 mAh to 2.0 V on a
15 kohm load at 21 C, about 1 % per year self-discharge, -30 to 60 C operating range.
Pulses of several mA lower the usable capacity and the voltage; check the cell's pulse
data before trusting a coin cell with a radio.

Example: a sensor node waking every 60 s on a CR2032 (load currents are illustrative):
    battery_life.py --period 60s --regulator none --capacity 235mAh --self-discharge 1 \\
        --state sleep:3uA:rest --state measure:1.2mA:20ms --state radio:15mA:6ms
  -> average about 5.2 uA including self-discharge; life about 5.2 years (computed, before
     any temperature or pulse derating); the sleep state dominates (about 58 % of the
     charge), the 6 ms radio burst is next (about 29 %).

More examples:
    battery_life.py --period 600s --regulator switcher --rail-voltage 3.3 \\
        --battery-voltage 3.7 --efficiency 0.9 --iq 11u --capacity 1000mAh \\
        --state sleep:15uA:rest:0.7 --state wifi:80mA:2s --extra dw01:4uA \\
        --derate temperature:0.9 --derate ageing:0.8 --target-life 1y
    battery_life.py --regulator ldo --iq 1u --capacity 2.6Ah \\
        --duty idle:50uA:99% --duty active:20mA:1% --json

Values accept SI prefixes and units: 3uA, 1.2mA, 20ms, 5min, 235mAh, 2.6Ah, 1y.

Configuration precedence: command-line flag > [battery_life] section of boulder.toml
(current directory or a parent) > built-in default. Keys are the long option names with
underscores; repeated options (state, duty, extra, derate) take a list of strings. No
environment variables are read.

Exit codes: 0 ok or warn, 1 life below --target-life or a state above --max-current,
2 usage or runtime error.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from thermal_calc import (Parser, Report, UsageError, add_json_flag, need, opt,  # noqa: E402
                          parse_fraction, parse_quantity, positive, run, si)

ACTION = "battery_life"
HOURS_PER_YEAR = 8766.0  # 365.25 days
REGULATORS = ("none", "ldo", "switcher")


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return [str(value)]


def parse_states(states: List[str], duties: List[str], period: Optional[float]
                 ) -> Tuple[List[Dict[str, Any]], float]:
    """Return ([{name, i_load, t, eff}], period). Durations in s, currents in A."""
    if states and duties:
        raise UsageError("BAD_VALUE", "use --state (durations) or --duty (fractions), not both")
    if not states and not duties:
        raise UsageError("MISSING_PARAMETER", "give the load profile: --state NAME:CURRENT:"
                                              "DURATION (repeat) or --duty NAME:CURRENT:FRACTION")
    out: List[Dict[str, Any]] = []
    rest_idx = None
    for spec in states or duties:
        parts = spec.split(":")
        if len(parts) not in (3, 4) or not parts[0]:
            raise UsageError("BAD_VALUE", f"{spec!r}: write NAME:CURRENT:"
                             f"{'DURATION' if states else 'FRACTION'}[:EFFICIENCY]")
        name, cur, amount = parts[0], parts[1], parts[2]
        i_load = parse_quantity(cur, "A", f"current of {name}")
        if i_load < 0:
            raise UsageError("BAD_VALUE", f"current of {name} must be >= 0")
        eff = parse_fraction(parts[3], f"efficiency of {name}") if len(parts) == 4 else None
        if eff is not None and eff <= 0:
            raise UsageError("BAD_VALUE", f"efficiency of {name} must be > 0")
        if amount.strip().lower() == "rest":
            if rest_idx is not None:
                raise UsageError("BAD_VALUE", "only one state may be 'rest'")
            rest_idx = len(out)
            t = 0.0
        elif states:
            t = parse_quantity(amount, "s", f"duration of {name}")
        else:
            t = parse_fraction(amount, f"fraction of {name}")
        if t < 0:
            raise UsageError("BAD_VALUE", f"duration of {name} must be >= 0")
        out.append({"name": name, "i_load": i_load, "t": t, "eff": eff})
    if len({s["name"] for s in out}) != len(out):
        raise UsageError("BAD_VALUE", "state names must be unique")
    if duties:
        total = sum(s["t"] for s in out)
        if rest_idx is not None:
            if total > 1 + 1e-9:
                raise UsageError("BAD_VALUE", f"fractions add up to {total:g} > 1")
            out[rest_idx]["t"] = 1.0 - total
        elif abs(total - 1.0) > 1e-6:
            raise UsageError("BAD_VALUE", f"fractions add up to {total:g}; they must make 1 "
                                          "(or mark one state 'rest')")
        return out, 1.0
    used = sum(s["t"] for s in out)
    if rest_idx is not None:
        if period is None:
            raise UsageError("MISSING_PARAMETER", "a 'rest' state needs --period")
        if used >= period:
            raise UsageError("BAD_VALUE", f"states take {used:g} s, not shorter than --period "
                                          f"{period:g} s")
        out[rest_idx]["t"] = period - used
        return out, period
    if period is not None and abs(used - period) > 1e-9 * max(period, 1.0):
        raise UsageError("BAD_VALUE", f"states add up to {used:g} s but --period is {period:g} s; "
                                      "mark the idle state 'rest'")
    if used <= 0:
        raise UsageError("BAD_VALUE", "the cycle has zero length")
    return out, used


def battery_current(i_load: float, regulator: str, iq: float, eff: Optional[float],
                    v_rail: Optional[float], v_bat: Optional[float]) -> float:
    if regulator == "none":
        return i_load
    if regulator == "ldo":
        return i_load + iq
    if eff is None or v_rail is None or v_bat is None:
        raise UsageError("MISSING_PARAMETER", "a switcher needs --efficiency (or a per-state "
                                              "value), --rail-voltage and --battery-voltage")
    return i_load * v_rail / (eff * v_bat) + iq


def life_hours(capacity_ah: float, i_avg: float) -> float:
    return math.inf if i_avg <= 0 else capacity_ah / i_avg


def do_battery(opts: Dict[str, Any]) -> Report:
    rep = Report(None)
    period = opt(opts, "period", "s")
    if period is not None:
        positive(period, "--period")
    states, cycle = parse_states(_as_list(opts.get("state")), _as_list(opts.get("duty")), period)
    regulator = opts.get("regulator")
    if regulator is None:
        raise UsageError("MISSING_PARAMETER", "--regulator is required: none, ldo or switcher")
    if regulator not in REGULATORS:
        raise UsageError("BAD_VALUE", f"--regulator must be one of {', '.join(REGULATORS)}")
    iq = 0.0
    if regulator != "none":
        iq = positive(need(opts, "iq", "A", "regulator quiescent current (datasheet, at your "
                                            "input voltage)"), "--iq", True)
    eff_default = (parse_fraction(opts["efficiency"], "--efficiency")
                   if opts.get("efficiency") is not None else None)
    v_rail, v_bat = opt(opts, "rail_voltage", "V"), opt(opts, "battery_voltage", "V")
    if regulator == "switcher":
        if v_rail is None or v_bat is None:
            raise UsageError("MISSING_PARAMETER", "a switcher needs --rail-voltage and "
                                                  "--battery-voltage (average over the discharge)")
        positive(v_rail, "--rail-voltage")
        positive(v_bat, "--battery-voltage")
    capacity = positive(need(opts, "capacity", "Ah", "rated capacity from the cell datasheet, "
                                                     "e.g. 235mAh"), "--capacity")
    rep.inputs.update({"regulator": regulator, "iq_a": iq, "efficiency": eff_default,
                       "rail_voltage_v": v_rail, "battery_voltage_v": v_bat,
                       "capacity_ah": capacity,
                       "cycle_s": None if opts.get("duty") else cycle})

    rows: List[Dict[str, Any]] = []
    for s in states:
        eff = s["eff"] if s["eff"] is not None else eff_default
        if regulator == "switcher" and eff is None:
            raise UsageError("MISSING_PARAMETER", f"state {s['name']}: give --efficiency or a "
                                                  "4th field with its efficiency")
        i_bat = battery_current(s["i_load"], regulator, iq, eff, v_rail, v_bat)
        rows.append({"name": s["name"], "i_load_a": s["i_load"], "i_battery_a": i_bat,
                     "time_s" if not opts.get("duty") else "fraction": s["t"],
                     "charge_per_cycle_as": i_bat * s["t"], "efficiency": eff})
    i_profile = sum(r["charge_per_cycle_as"] for r in rows) / cycle

    extras = []
    for spec in _as_list(opts.get("extra")):
        name, _, cur = spec.rpartition(":")
        if not name:
            raise UsageError("BAD_VALUE", f"--extra {spec!r}: write NAME:CURRENT")
        extras.append({"name": name, "i_battery_a": positive(parse_quantity(cur, "A", spec),
                                                             spec, True)})
    sd = opts.get("self_discharge")
    i_sd = 0.0
    if sd is not None:
        pct = positive(parse_quantity(str(sd).rstrip("%"), "", "--self-discharge"),
                       "--self-discharge", True)
        i_sd = capacity * pct / 100.0 / HOURS_PER_YEAR
        rep.inputs["self_discharge_pct_per_year"] = pct
        extras.append({"name": "self-discharge", "i_battery_a": i_sd})
    else:
        rep.notes.append("no --self-discharge: shelf loss is ignored (take %/year from the cell "
                         "datasheet; Energizer gives about 1 %/year for CR2032)")
    i_avg = i_profile + sum(e["i_battery_a"] for e in extras)

    factor = 1.0
    derates = []
    for spec in _as_list(opts.get("derate")):
        name, _, val = spec.rpartition(":")
        f = parse_fraction(val, f"--derate {spec}")
        if not 0 < f <= 1:
            raise UsageError("BAD_VALUE", f"--derate {spec}: factor must be in (0, 1]")
        derates.append({"name": name or "derate", "factor": f})
        factor *= f
    if not derates:
        rep.warnings.append("no --derate factors: the life is an upper bound (temperature, "
                            "cut-off voltage, pulse load and ageing all reduce capacity; take "
                            "the factors from the cell maker's curves)")
    usable = capacity * factor
    hours = life_hours(usable, i_avg)

    shares = [(r["name"], r["charge_per_cycle_as"] / cycle) for r in rows]
    shares += [(e["name"], e["i_battery_a"]) for e in extras]
    for r in rows:
        r["share"] = (r["charge_per_cycle_as"] / cycle) / i_avg if i_avg > 0 else 0.0
    for e in extras:
        e["share"] = e["i_battery_a"] / i_avg if i_avg > 0 else 0.0
    dominant = max(shares, key=lambda x: x[1])[0] if shares else None

    rep.results.update({"states": rows, "always_on": extras, "derating": derates,
                        "average_current_a": i_avg, "profile_current_a": i_profile,
                        "usable_capacity_ah": usable, "life_h": hours,
                        "life_days": hours / 24.0, "life_years": hours / HOURS_PER_YEAR,
                        "dominant": dominant})
    unit = "time" if not opts.get("duty") else "share of time"
    rep.line(f"{'state':<14}{'I load':>10}{'I battery':>12}{unit:>14}{'share':>8}")
    for r in rows:
        amount = (si(r['time_s'], 's') if "time_s" in r else f"{100 * r['fraction']:.3g} %")
        rep.line(f"{r['name']:<14}{si(r['i_load_a'], 'A'):>10}{si(r['i_battery_a'], 'A'):>12}"
                 f"{amount:>14}{100 * r['share']:>7.1f}%")
    for e in extras:
        rep.line(f"{e['name']:<14}{'':>10}{si(e['i_battery_a'], 'A'):>12}{'always':>14}"
                 f"{100 * e['share']:>7.1f}%")
    rep.line(f"average battery current {si(i_avg, 'A')}; usable capacity {si(usable, 'Ah')} "
             f"({factor:.3g} x {si(capacity, 'Ah')})")
    rep.line(f"life {hours:,.0f} h = {hours / 24:,.1f} days = {hours / HOURS_PER_YEAR:.2f} years")

    peak = max(r["i_battery_a"] for r in rows)
    rep.results["peak_battery_current_a"] = peak
    imax = opt(opts, "max_current", "A")
    if imax is not None:
        rep.check("peak current", peak <= imax,
                  f"largest state draws {si(peak, 'A')} vs {si(imax, 'A')} the cell supports "
                  "(datasheet)")
    target = opt(opts, "target_life", "s")
    if target is not None:
        th = target / 3600.0
        rep.check("target life", hours >= th, f"{hours / HOURS_PER_YEAR:.2f} years vs target "
                                              f"{th / HOURS_PER_YEAR:.2f} years")
    if hours > 10 * HOURS_PER_YEAR:
        rep.notes.append("more than 10 years: shelf life and self-discharge of the cell, not the "
                         "load, will end it; check the maker's shelf-life figure")
    rep.summary = (f"average {si(i_avg, 'A')}, life about {hours / HOURS_PER_YEAR:.2f} years "
                   f"({hours / 24:,.0f} days); dominant: {dominant}")
    return rep


def build_parser() -> Tuple[argparse.ArgumentParser, None]:
    p = Parser(prog="battery_life.py",
               description="Average current and battery life of a duty-cycled load.",
               formatter_class=argparse.RawDescriptionHelpFormatter,
               epilog=__doc__.split("\n\n", 1)[1])
    add_json_flag(p, top=True)
    p.add_argument("--state", action="append",
                   help="NAME:CURRENT:DURATION[:EFFICIENCY], DURATION may be 'rest' (repeat)")
    p.add_argument("--duty", action="append",
                   help="NAME:CURRENT:FRACTION[:EFFICIENCY], e.g. idle:50uA:99%% (repeat)")
    p.add_argument("--period", help="cycle length (needed with a 'rest' state), e.g. 60s")
    p.add_argument("--regulator", help="none, ldo or switcher")
    p.add_argument("--iq", help="regulator quiescent current A")
    p.add_argument("--efficiency", help="switcher efficiency 0..1 or %%")
    p.add_argument("--rail-voltage", help="regulated rail V (switcher)")
    p.add_argument("--battery-voltage", help="average battery voltage V (switcher)")
    p.add_argument("--extra", action="append", help="always-on battery-side load NAME:CURRENT")
    p.add_argument("--capacity", help="rated capacity, e.g. 235mAh")
    p.add_argument("--derate", action="append",
                   help="capacity factor NAME:FACTOR from the cell datasheet (repeat)")
    p.add_argument("--self-discharge", help="self-discharge %% of capacity per year")
    p.add_argument("--max-current", help="largest current the cell supports A (check)")
    p.add_argument("--target-life", help="required life, e.g. 2y or 500d (check)")
    return p, None


HANDLERS: Dict[Optional[str], Callable[[Dict[str, Any]], Report]] = {None: do_battery}


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run(ACTION, build_parser, HANDLERS, argv)  # type: ignore[arg-type]


if __name__ == "__main__":
    sys.exit(main())
