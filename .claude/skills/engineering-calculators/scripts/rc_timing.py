#!/usr/bin/env python3
"""RC timing: charge / discharge to a threshold, reset delay, switch debounce, NE555.

Modes
  charge     capacitor charging from --v0 (default 0 V) towards --vs through R:
             time to a threshold, voltage after a time, or the R (or C) for a target
             time, with an E-series pick.
  discharge  capacitor discharging from --v0 towards --vfinal (default 0 V): same.
  reset      RC delay on a reset / enable pin: delay range over the threshold window
             and the R and C tolerances, check against the minimum delay the chip
             needs, optional supply ramp (--ramp), or the R / C for a delay.
  debounce   switch to ground, pull-up R1 to VDD, optional R2 from the switch node to
             the capacitor, Schmitt-trigger input on the capacitor. Checks that neither
             edge can cross a threshold within the bounce time, or sizes R1 and R2.
  astable    NE555 astable: tH, tL, f and duty from RA, RB, C, or RA and RB for a
             frequency and duty cycle.
  mono       NE555 monostable: pulse width from RA and C, or RA for a pulse width.

Formulas
  V(t) = Vf + (V0 - Vf) x exp(-t / RC); time to a threshold Vth between V0 and Vf:
  t = RC x ln((V0 - Vf) / (Vth - Vf)). Charging from 0 V to Vth on a supply VDD:
  t = RC x ln(VDD / (VDD - Vth)); discharging from VDD to Vth: t = RC x ln(VDD / Vth).
  Reset with a supply ramp: the rail rises linearly from 0 V to VDD in --ramp seconds;
  the capacitor voltage is integrated exactly and the delay is counted from the moment
  the rail is fully up (computed).
  Debounce (common practice): with the worst-case thresholds and tolerances,
    release / bounce-open: (R1 + R2) C ln(VDD / (VDD - VT+min)) >= t_bounce
    press / bounce-close:  R2 C ln(VDD / VT-max)               >= t_bounce
  With R2 = 0 the closing edge is not filtered (the switch shorts the capacitor).
  NE555 (TI SLFS022K, 6.3.1 and 6.3.2): monostable tw = 1.1 RA C; astable
  tH = 0.693 (RA + RB) C, tL = 0.693 RB C, f = 1.44 / ((RA + 2 RB) C), output-high
  duty tH/T = (RA + RB) / (RA + 2 RB). Checks: NE555 supply 4.5-16 V, RA + RB at most
  about 3.4 MOhm at 5 V and 10 MOhm at 15 V, astable up to 100 kHz, pulses shorter
  than about 10 us are not reliable. CMOS 555 parts have other limits: read their
  datasheet.

Thresholds (Schmitt VT+ / VT-, reset VIH), bounce time, minimum reset delay and supply
are never assumed: read them from the datasheets (TI SN74LVC1G17 at 3 V, for example,
gives VT+ 1.48-1.92 V and VT- 0.89-1.20 V).

Values accept SI prefixes and units: 10k, 1u, 100nF, 10ms, 3.3V, 1kHz.

Examples
  rc_timing.py charge --r 10k --c 1u --vs 3.3 --vth 2.31
  rc_timing.py charge --c 100n --vs 3.3 --vth 1.65 --t 1m --series E24
  rc_timing.py discharge --r 100k --c 10u --v0 12 --vth 1
  rc_timing.py reset --vdd 3.0 --vth-min 1.48 --vth-max 1.92 --r 10k --c 1u --tol-r 1 \\
      --tol-c 10 --t-min 50u
  rc_timing.py debounce --vdd 3.0 --vt-plus-min 1.48 --vt-plus-max 1.92 --vt-minus-min 0.89 \\
      --vt-minus-max 1.20 --bounce 5m --c 100n --tol-r 1 --tol-c 10
  rc_timing.py astable --ra 1k --rb 10k --c 10n --vcc 5
  rc_timing.py astable --f 1k --duty 0.6 --c 100n --vcc 12
  rc_timing.py mono --tw 1 --c 10u --vcc 5

Configuration precedence: command-line flag > [rc_timing] section of boulder.toml
(current directory or a parent) > built-in default. Keys are the long option names with
underscores (series, c_series, tol_r, tol_c, ...). Built-in defaults: resistors E24,
capacitors E12, tolerances 0 % (the report says so).

Exit codes: 0 ok or warn, 1 a check failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "circuit-simulation", "scripts"))
import eseries  # noqa: E402

ACTION = "rc_timing"
DEFAULTS: Dict[str, Any] = {"series": "E24", "c_series": "E12"}

# TI NE555 datasheet SLFS022K
NE555_K_MONO = 1.1
NE555_K_ASTABLE = 0.693
NE555_K_FREQ = 1.44
NE555_VCC = (4.5, 16.0)
NE555_RMAX = ((5.0, 3.4e6), (15.0, 10e6))
NE555_FMAX = 100e3
NE555_TW_MIN = 10e-6


class UsageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ------------------------------------------------------------------ values and config

_UNIT = re.compile(r"(?:Hz|hz|ohms?|Ohms?|Ω|F|V|A|W|s)$")


def num(value: Any, what: str = "value") -> float:
    if isinstance(value, bool):
        raise UsageError("BAD_VALUE", f"{what}: not a number: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    text = _UNIT.sub("", str(value).strip().replace(" ", ""))
    try:
        return float(eseries.parse_value(text))
    except (eseries.UsageError, ValueError):
        raise UsageError("BAD_VALUE", f"{what}: cannot read {value!r}") from None


def pos(value: Any, what: str) -> float:
    v = num(value, what)
    if v <= 0:
        raise UsageError("BAD_VALUE", f"{what} must be positive")
    return v


def find_project_file(start: Optional[str] = None) -> Optional[str]:
    path = os.path.abspath(start or os.getcwd())
    while True:
        cand = os.path.join(path, "boulder.toml")
        if os.path.isfile(cand):
            return cand
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def _strip_comment(line: str) -> str:
    out, quoted = [], False
    for ch in line:
        if ch == '"':
            quoted = not quoted
        elif ch == "#" and not quoted:
            break
        out.append(ch)
    return "".join(out).strip()


def _tiny_toml(text: str) -> Dict[str, Any]:
    """Fallback for Python < 3.11: [section] tables with scalar key = value lines."""
    data: Dict[str, Any] = {}
    table = data
    for raw in text.splitlines():
        line = _strip_comment(raw)
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            table = data.setdefault(line[1:-1].strip(), {})
            continue
        if "=" not in line:
            raise ValueError(f"cannot parse line: {raw!r}")
        key, val = (part.strip() for part in line.split("=", 1))
        if val.startswith('"') and val.endswith('"') and len(val) >= 2:
            table[key] = val[1:-1]
        elif val in ("true", "false"):
            table[key] = val == "true"
        else:
            table[key] = float(val) if any(c in val for c in ".eE") else int(val)
    return data


def load_section(section: str) -> Tuple[Dict[str, Any], Optional[str]]:
    path = find_project_file()
    if not path:
        return {}, None
    try:
        try:
            import tomllib  # type: ignore[import-not-found]
            with open(path, "rb") as fh:
                data = tomllib.load(fh)
        except ModuleNotFoundError:
            with open(path, encoding="utf-8") as fh:
                data = _tiny_toml(fh.read())
    except (OSError, ValueError) as exc:
        raise UsageError("CONFIG_ERROR", f"cannot read {path}: {exc}") from None
    values = data.get(section, {})
    if not isinstance(values, dict):
        raise UsageError("CONFIG_ERROR", f"[{section}] in {path} is not a table")
    return values, path


# ------------------------------------------------------------------ formulas


def t_cross(tau: float, v0: float, vf: float, vth: float) -> float:
    """Time for an RC node to go from v0 to vth while heading for vf."""
    frac = (vth - vf) / (v0 - vf) if v0 != vf else -1.0
    if not 0 < frac < 1:
        raise UsageError("BAD_VALUE", f"threshold {vth:g} V is not between the start {v0:g} V and "
                         f"the final value {vf:g} V (never reached)")
    return tau * math.log(1 / frac)


def v_at(tau: float, v0: float, vf: float, t: float) -> float:
    return vf + (v0 - vf) * math.exp(-t / tau)


def ramp_cross(r: float, c: float, vdd: float, ramp: float, vth: float) -> float:
    """Time from the start of a linear supply ramp (0 -> vdd in `ramp` s) until the RC
    node reaches vth (exact solution of the first-order ODE)."""
    tau = r * c
    if vth >= vdd:
        raise UsageError("BAD_VALUE", "threshold must be below VDD")
    k = vdd / ramp

    def vc(t: float) -> float:
        if t <= ramp:
            return k * (t - tau * (1 - math.exp(-t / tau)))
        v_r = k * (ramp - tau * (1 - math.exp(-ramp / tau)))
        return vdd - (vdd - v_r) * math.exp(-(t - ramp) / tau)

    lo, hi = 0.0, ramp + 50 * tau
    for _ in range(200):
        mid = (lo + hi) / 2
        if vc(mid) < vth:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def tol_pair(o: Dict[str, Any]) -> Tuple[float, float, List[str]]:
    notes = []
    tr = float(o.get("tol_r") or 0) / 100
    tc = float(o.get("tol_c") or 0) / 100
    if o.get("tol_r") is None:
        notes.append("resistor tolerance 0 % assumed (give --tol-r)")
    if o.get("tol_c") is None:
        notes.append("capacitor tolerance 0 % assumed (give --tol-c; MLCCs also lose capacitance "
                     "with DC bias)")
    return tr, tc, notes


def window(o: Dict[str, Any], base: str, label: str) -> Tuple[float, float]:
    single = o.get(base)
    lo, hi = o.get(base + "_min"), o.get(base + "_max")
    if single is not None and (lo is None and hi is None):
        v = num(single, label)
        return v, v
    if lo is None or hi is None:
        raise UsageError("MISSING_PARAMETER", f"give {label} (or both {label}-min and {label}-max) "
                         "from the datasheet")
    a, b = num(lo, label + "-min"), num(hi, label + "-max")
    return min(a, b), max(a, b)


def pick(value: float, series: str, up: bool = True) -> float:
    lo, hi = eseries.neighbours(value, series)
    return hi if up else lo


# ------------------------------------------------------------------ modes


def mode_rc(o: Dict[str, Any], charging: bool):
    if charging:
        if o.get("vs") is None:
            raise UsageError("MISSING_PARAMETER", "charge needs --vs (the voltage the RC charges to)")
        vf = num(o["vs"], "--vs")
        v0 = num(o["v0"], "--v0") if o.get("v0") is not None else 0.0
    else:
        if o.get("v0") is None:
            raise UsageError("MISSING_PARAMETER", "discharge needs --v0 (start voltage)")
        v0 = num(o["v0"], "--v0")
        vf = num(o["vfinal"], "--vfinal") if o.get("vfinal") is not None else 0.0
    r = pos(o["r"], "--r") if o.get("r") is not None else None
    c = pos(o["c"], "--c") if o.get("c") is not None else None
    vth = num(o["vth"], "--vth") if o.get("vth") is not None else None
    t = pos(o["t"], "--t") if o.get("t") is not None else None
    tr, tc, notes = tol_pair(o)
    lines: List[str] = []
    details: Dict[str, Any] = {"mode": "charge" if charging else "discharge", "v0": v0, "vfinal": vf}
    if r and c and vth is not None and t is None:
        tau = r * c
        tt = t_cross(tau, v0, vf, vth)
        k = tt / tau
        details.update({"r": r, "c": c, "tau": tau, "vth": vth, "t": tt, "time_constants": k,
                        "t_min": k * tau * (1 - tr) * (1 - tc), "t_max": k * tau * (1 + tr) * (1 + tc)})
        lines.append(f"tau {eseries.fmt(tau)}s; reaches {vth:g} V after {eseries.fmt(tt)}s "
                     f"({k:.3g} tau); with tolerances {eseries.fmt(details['t_min'])}s.."
                     f"{eseries.fmt(details['t_max'])}s")
        summary = f"{eseries.fmt(tt)}s to {vth:g} V"
    elif r and c and t is not None and vth is None:
        tau = r * c
        v = v_at(tau, v0, vf, t)
        details.update({"r": r, "c": c, "tau": tau, "t": t, "v": v})
        lines.append(f"tau {eseries.fmt(tau)}s; after {eseries.fmt(t)}s the node is at {v:.4g} V")
        summary = f"{v:.4g} V after {eseries.fmt(t)}s"
    elif vth is not None and t is not None and (r is None) != (c is None):
        k = t_cross(1.0, v0, vf, vth)
        tau = t / k
        if r is None:
            ser = str(o["series"]).upper()
            ideal = tau / c
            chosen = eseries.nearest(ideal, ser)["nearest"]
            r, what = chosen, "R"
        else:
            ser = str(o["c_series"]).upper()
            ideal = tau / r
            chosen = eseries.nearest(ideal, ser)["nearest"]
            c, what = chosen, "C"
        t_real = k * r * c
        details.update({"r": r, "c": c, "solved": what, "ideal": ideal, "series": ser, "t": t_real,
                        "t_error_pct": (t_real - t) / t * 100, "time_constants": k})
        unit = "" if what == "R" else "F"
        lines.append(f"{what} ideal {eseries.fmt(ideal)}{unit} -> {ser} {eseries.fmt(chosen)}{unit}: "
                     f"{eseries.fmt(t_real)}s to {vth:g} V ({details['t_error_pct']:+.1f} %)")
        summary = f"{what} = {eseries.fmt(chosen)}{unit} gives {eseries.fmt(t_real)}s"
    else:
        raise UsageError("MISSING_PARAMETER", "give --r --c --vth (time), --r --c --t (voltage), or "
                         "--vth --t with one of --r / --c (solve the other)")
    details["notes"] = notes
    return "ok", summary, details, lines + [f"note: {n}" for n in notes]


def mode_reset(o: Dict[str, Any]):
    if o.get("vdd") is None:
        raise UsageError("MISSING_PARAMETER", "reset needs --vdd")
    vdd = pos(o["vdd"], "--vdd")
    vlo, vhi = window(o, "vth", "--vth")
    if not 0 < vlo <= vhi < vdd:
        raise UsageError("BAD_VALUE", "need 0 < threshold < VDD")
    tr, tc, notes = tol_pair(o)
    t_need = pos(o["t_min"], "--t-min") if o.get("t_min") is not None else None
    r = pos(o["r"], "--r") if o.get("r") is not None else None
    c = pos(o["c"], "--c") if o.get("c") is not None else None
    k_lo = math.log(vdd / (vdd - vlo))
    k_hi = math.log(vdd / (vdd - vhi))
    lines: List[str] = []
    details: Dict[str, Any] = {"mode": "reset", "vdd": vdd, "vth": [vlo, vhi]}
    if (r is None) != (c is None):
        if t_need is None:
            raise UsageError("MISSING_PARAMETER", "to size R or C give --t-min (required delay)")
        if r is None:
            ideal = t_need / (c * (1 - tc) * k_lo * (1 - tr))
            r = pick(ideal, str(o["series"]).upper())
            details["solved"] = {"what": "R", "ideal": ideal}
        else:
            ideal = t_need / (r * (1 - tr) * k_lo * (1 - tc))
            c = pick(ideal, str(o["c_series"]).upper())
            details["solved"] = {"what": "C", "ideal": ideal}
    elif r is None:
        raise UsageError("MISSING_PARAMETER", "reset needs --r and --c (or one of them with --t-min)")
    tmin = r * (1 - tr) * c * (1 - tc) * k_lo
    tmax = r * (1 + tr) * c * (1 + tc) * k_hi
    details.update({"r": r, "c": c, "delay_min": tmin, "delay_max": tmax,
                    "delay_nominal": r * c * (k_lo + k_hi) / 2})
    lines.append(f"R {eseries.fmt(r)} Ohm, C {eseries.fmt(c)}F (tau {eseries.fmt(r * c)}s): release "
                 f"after {eseries.fmt(tmin)}s..{eseries.fmt(tmax)}s (threshold window and tolerances)")
    checks: List[Dict[str, str]] = []
    if o.get("ramp") is not None:
        ramp = pos(o["ramp"], "--ramp")
        t1 = ramp_cross(r * (1 - tr), c * (1 - tc), vdd, ramp, vlo) - ramp
        details["ramp"] = {"ramp": ramp, "delay_after_rail_up_min": t1}
        if t1 <= 0:
            checks.append({"name": "ramp", "status": "fail",
                           "message": f"with a {eseries.fmt(ramp)}s supply ramp the pin crosses the "
                                      "threshold before the rail is up: use a supervisor (reset IC)"})
        else:
            lines.append(f"with a {eseries.fmt(ramp)}s ramp: release {eseries.fmt(t1)}s after the rail "
                         "is up (worst case, computed)")
            tmin = min(tmin, t1)
    if t_need is not None:
        st = "ok" if tmin >= t_need else "fail"
        checks.append({"name": "delay", "status": st,
                       "message": f"shortest delay {eseries.fmt(tmin)}s vs required "
                                  f"{eseries.fmt(t_need)}s"})
    details["checks"] = checks
    details["notes"] = notes
    for ch in checks:
        lines.append(f"{ch['status'].upper():>4} {ch['name']}: {ch['message']}")
    status = "fail" if any(ch["status"] == "fail" for ch in checks) else "ok"
    summary = (f"reset delay {eseries.fmt(tmin)}s..{eseries.fmt(tmax)}s with R {eseries.fmt(r)} "
               f"Ohm, C {eseries.fmt(c)}F")
    return status, summary, details, lines + [f"note: {n}" for n in notes]


def mode_debounce(o: Dict[str, Any]):
    if o.get("vdd") is None or o.get("bounce") is None:
        raise UsageError("MISSING_PARAMETER", "debounce needs --vdd and --bounce (switch bounce "
                         "time, from the switch datasheet or a measurement)")
    vdd = pos(o["vdd"], "--vdd")
    tb = pos(o["bounce"], "--bounce")
    p_lo, p_hi = window(o, "vt_plus", "--vt-plus")
    m_lo, m_hi = window(o, "vt_minus", "--vt-minus")
    if not 0 < m_lo <= m_hi < vdd and 0 < p_lo <= p_hi < vdd:
        raise UsageError("BAD_VALUE", "thresholds must lie between 0 V and VDD")
    if o.get("c") is None:
        raise UsageError("MISSING_PARAMETER", "debounce needs --c (choose the capacitor first)")
    c = pos(o["c"], "--c")
    tr, tc, notes = tol_pair(o)
    r2 = num(o["r_series"], "--r-series") if o.get("r_series") is not None else 0.0
    k_up = math.log(vdd / (vdd - p_lo))          # earliest crossing of VT+
    k_dn = math.log(vdd / m_hi)                   # earliest crossing of VT-
    details: Dict[str, Any] = {"mode": "debounce", "vdd": vdd, "bounce": tb,
                               "vt_plus": [p_lo, p_hi], "vt_minus": [m_lo, m_hi], "c": c}
    lines: List[str] = []
    ser = str(o["series"]).upper()
    if o.get("r_pullup") is None:
        r_total = tb / ((1 - tr) * c * (1 - tc) * k_up)
        if o.get("r_series") is None:
            r2_ideal = tb / ((1 - tr) * c * (1 - tc) * k_dn)
            r2 = pick(r2_ideal, ser)
            details["r2_ideal"] = r2_ideal
        r1 = pick(max(r_total - r2, 1e-3), ser) if r_total > r2 else pick(r2 / 10, ser)
        details["designed"] = True
    else:
        r1 = pos(o["r_pullup"], "--r-pullup")
        details["designed"] = False
    t_up_min = (r1 + r2) * (1 - tr) * c * (1 - tc) * k_up
    t_up_max = (r1 + r2) * (1 + tr) * c * (1 + tc) * math.log(vdd / (vdd - p_hi))
    t_dn_min = r2 * (1 - tr) * c * (1 - tc) * k_dn
    t_dn_max = r2 * (1 + tr) * c * (1 + tc) * math.log(vdd / m_lo)
    details.update({"r1": r1, "r2": r2, "release_min": t_up_min, "release_max": t_up_max,
                    "press_min": t_dn_min, "press_max": t_dn_max,
                    "pressed_current": vdd / r1})
    lines.append(f"R1 {eseries.fmt(r1)} Ohm (pull-up), R2 {eseries.fmt(r2) if r2 else '0'} Ohm, "
                 f"C {eseries.fmt(c)}F")
    lines.append(f"release: input crosses VT+ after {eseries.fmt(t_up_min)}s..{eseries.fmt(t_up_max)}s")
    if r2 > 0:
        lines.append(f"press: input crosses VT- after {eseries.fmt(t_dn_min)}s..{eseries.fmt(t_dn_max)}s")
    lines.append(f"current while pressed {vdd / r1 * 1e6:.3g} uA")
    checks: List[Dict[str, str]] = []
    checks.append({"name": "release", "status": "ok" if t_up_min >= tb else "fail",
                   "message": f"shortest charge to VT+ {eseries.fmt(t_up_min)}s vs bounce "
                              f"{eseries.fmt(tb)}s"})
    if r2 > 0:
        checks.append({"name": "press", "status": "ok" if t_dn_min >= tb else "fail",
                       "message": f"shortest discharge to VT- {eseries.fmt(t_dn_min)}s vs bounce "
                                  f"{eseries.fmt(tb)}s"})
    else:
        checks.append({"name": "press", "status": "warn",
                       "message": "R2 = 0: the switch discharges C at once, so the closing edge is "
                                  "not filtered and the contact carries the capacitor's discharge "
                                  "current; add --r-series"})
    details["checks"] = checks
    details["notes"] = notes
    for ch in checks:
        lines.append(f"{ch['status'].upper():>4} {ch['name']}: {ch['message']}")
    status = ("fail" if any(ch["status"] == "fail" for ch in checks) else
              "warn" if any(ch["status"] == "warn" for ch in checks) else "ok")
    summary = (f"R1 {eseries.fmt(r1)} / R2 {eseries.fmt(r2) if r2 else '0'} / C {eseries.fmt(c)}F: release "
               f"{eseries.fmt(t_up_min)}s min" + (f", press {eseries.fmt(t_dn_min)}s min" if r2 else ""))
    return status, summary, details, lines + [f"note: {n}" for n in notes]


def ne555_checks(o: Dict[str, Any], rtotal: float, f: Optional[float] = None,
                 tw: Optional[float] = None) -> List[Dict[str, str]]:
    checks: List[Dict[str, str]] = []
    if o.get("vcc") is not None:
        vcc = pos(o["vcc"], "--vcc")
        if not NE555_VCC[0] <= vcc <= NE555_VCC[1]:
            checks.append({"name": "vcc", "status": "fail",
                           "message": f"VCC {vcc:g} V is outside the NE555 range 4.5-16 V"})
        if vcc >= NE555_RMAX[1][0]:
            limit = NE555_RMAX[1][1]
        elif vcc <= NE555_RMAX[0][0]:
            limit = NE555_RMAX[0][1]
        else:
            limit = None
        if limit is not None and rtotal > limit:
            checks.append({"name": "r_max", "status": "fail",
                           "message": f"timing resistance {eseries.fmt(rtotal)} Ohm above about "
                                      f"{eseries.fmt(limit)} Ohm (NE555 at {vcc:g} V)"})
        elif limit is None and rtotal > NE555_RMAX[0][1]:
            checks.append({"name": "r_max", "status": "warn",
                           "message": f"timing resistance {eseries.fmt(rtotal)} Ohm: TI gives about "
                                      "3.4 MOhm at 5 V and 10 MOhm at 15 V; check at your VCC"})
    else:
        checks.append({"name": "vcc", "status": "warn",
                       "message": "give --vcc to check the NE555 supply range and resistor limit"})
    if f is not None and f > NE555_FMAX:
        checks.append({"name": "frequency", "status": "warn",
                       "message": f"{eseries.fmt(f)}Hz is above the 100 kHz TI recommends"})
    if tw is not None and tw < NE555_TW_MIN:
        checks.append({"name": "pulse", "status": "warn",
                       "message": "pulses below about 10 us are limited by comparator storage time"})
    return checks


def mode_astable(o: Dict[str, Any]):
    tr, tc, notes = tol_pair(o)
    ser = str(o["series"]).upper()
    details: Dict[str, Any] = {"mode": "astable"}
    if o.get("ra") is not None and o.get("rb") is not None and o.get("c") is not None:
        ra, rb, c = pos(o["ra"], "--ra"), pos(o["rb"], "--rb"), pos(o["c"], "--c")
    elif o.get("f") is not None and o.get("duty") is not None and o.get("c") is not None:
        f, d, c = pos(o["f"], "--f"), float(o["duty"]), pos(o["c"], "--c")
        if not 0.5 < d < 1:
            raise UsageError("BAD_VALUE", "--duty is the output-high fraction tH/T and must be above "
                             "0.5 for this circuit (RA > 0)")
        th, tl = d / f, (1 - d) / f
        rb_i = tl / (NE555_K_ASTABLE * c)
        ra_i = th / (NE555_K_ASTABLE * c) - rb_i
        ra = eseries.nearest(ra_i, ser)["nearest"]
        rb = eseries.nearest(rb_i, ser)["nearest"]
        details.update({"target_f": f, "target_duty": d, "ra_ideal": ra_i, "rb_ideal": rb_i})
    else:
        raise UsageError("MISSING_PARAMETER", "astable needs --ra --rb --c, or --f --duty --c")
    th = NE555_K_ASTABLE * (ra + rb) * c
    tl = NE555_K_ASTABLE * rb * c
    f = NE555_K_FREQ / ((ra + 2 * rb) * c)
    duty = (ra + rb) / (ra + 2 * rb)
    f_lo = NE555_K_FREQ / ((ra + 2 * rb) * (1 + tr) * c * (1 + tc))
    f_hi = NE555_K_FREQ / ((ra + 2 * rb) * (1 - tr) * c * (1 - tc))
    details.update({"ra": ra, "rb": rb, "c": c, "t_high": th, "t_low": tl, "frequency": f,
                    "duty_high": duty, "low_fraction": rb / (ra + 2 * rb),
                    "frequency_min": f_lo, "frequency_max": f_hi})
    lines = [f"RA {eseries.fmt(ra)} Ohm, RB {eseries.fmt(rb)} Ohm, C {eseries.fmt(c)}F: "
             f"tH {eseries.fmt(th)}s, tL {eseries.fmt(tl)}s, f {eseries.fmt(f)}Hz "
             f"({eseries.fmt(f_lo)}..{eseries.fmt(f_hi)}Hz with tolerances), duty {duty * 100:.1f} %"]
    checks = ne555_checks(o, ra + rb, f=f)
    details["checks"] = checks
    details["notes"] = notes
    for ch in checks:
        lines.append(f"{ch['status'].upper():>4} {ch['name']}: {ch['message']}")
    status = ("fail" if any(ch["status"] == "fail" for ch in checks) else
              "warn" if any(ch["status"] == "warn" for ch in checks) else "ok")
    return status, f"NE555 astable {eseries.fmt(f)}Hz, duty {duty * 100:.1f} %", details, \
        lines + [f"note: {n}" for n in notes]


def mode_mono(o: Dict[str, Any]):
    tr, tc, notes = tol_pair(o)
    ser = str(o["series"]).upper()
    details: Dict[str, Any] = {"mode": "mono"}
    if o.get("ra") is not None and o.get("c") is not None:
        ra, c = pos(o["ra"], "--ra"), pos(o["c"], "--c")
    elif o.get("tw") is not None and o.get("c") is not None:
        tw_t, c = pos(o["tw"], "--tw"), pos(o["c"], "--c")
        ra_i = tw_t / (NE555_K_MONO * c)
        ra = eseries.nearest(ra_i, ser)["nearest"]
        details.update({"target_tw": tw_t, "ra_ideal": ra_i})
    else:
        raise UsageError("MISSING_PARAMETER", "mono needs --ra --c, or --tw --c")
    tw = NE555_K_MONO * ra * c
    details.update({"ra": ra, "c": c, "tw": tw, "tw_min": tw * (1 - tr) * (1 - tc),
                    "tw_max": tw * (1 + tr) * (1 + tc)})
    lines = [f"RA {eseries.fmt(ra)} Ohm, C {eseries.fmt(c)}F: pulse {eseries.fmt(tw)}s "
             f"({eseries.fmt(details['tw_min'])}..{eseries.fmt(details['tw_max'])}s with tolerances)"]
    checks = ne555_checks(o, ra, tw=tw)
    details["checks"] = checks
    details["notes"] = notes
    for ch in checks:
        lines.append(f"{ch['status'].upper():>4} {ch['name']}: {ch['message']}")
    status = ("fail" if any(ch["status"] == "fail" for ch in checks) else
              "warn" if any(ch["status"] == "warn" for ch in checks) else "ok")
    return status, f"NE555 monostable pulse {eseries.fmt(tw)}s", details, \
        lines + [f"note: {n}" for n in notes]


# ------------------------------------------------------------------ CLI

COMMON = ["series", "c_series", "tol_r", "tol_c"]
KEYS = {
    "charge": ["r", "c", "vs", "v0", "vth", "t"] + COMMON,
    "discharge": ["r", "c", "v0", "vfinal", "vth", "t"] + COMMON,
    "reset": ["vdd", "vth", "vth_min", "vth_max", "r", "c", "t_min", "ramp"] + COMMON,
    "debounce": ["vdd", "vt_plus", "vt_plus_min", "vt_plus_max", "vt_minus", "vt_minus_min",
                 "vt_minus_max", "bounce", "c", "r_pullup", "r_series"] + COMMON,
    "astable": ["ra", "rb", "c", "f", "duty", "vcc"] + COMMON,
    "mono": ["ra", "c", "tw", "vcc"] + COMMON,
}


def build_parser() -> argparse.ArgumentParser:
    doc = __doc__ or ""
    p = argparse.ArgumentParser(description=doc.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=doc.split("\n\n", 1)[1])
    p.add_argument("--json", action="store_true", help="print one JSON object")
    sub = p.add_subparsers(dest="mode", required=True)
    ch = sub.add_parser("charge", help="RC charging to a threshold")
    ch.add_argument("--vs", help="voltage the capacitor charges towards")
    ch.add_argument("--v0", help="start voltage (default 0)")
    dis = sub.add_parser("discharge", help="RC discharging to a threshold")
    dis.add_argument("--v0", help="start voltage")
    dis.add_argument("--vfinal", help="voltage it discharges towards (default 0)")
    for sp in (ch, dis):
        sp.add_argument("--r")
        sp.add_argument("--c")
        sp.add_argument("--vth", help="threshold voltage")
        sp.add_argument("--t", help="time: evaluate V(t), or the target when solving R or C")
    rs = sub.add_parser("reset", help="RC reset / enable delay")
    rs.add_argument("--vdd")
    rs.add_argument("--vth", help="input threshold (single value)")
    rs.add_argument("--vth-min", help="threshold minimum (datasheet)")
    rs.add_argument("--vth-max", help="threshold maximum (datasheet)")
    rs.add_argument("--r")
    rs.add_argument("--c")
    rs.add_argument("--t-min", help="minimum delay the chip needs after the rail is up")
    rs.add_argument("--ramp", help="supply rise time 0 -> VDD (linear)")
    db = sub.add_parser("debounce", help="RC debounce into a Schmitt-trigger input")
    db.add_argument("--vdd")
    for name in ("vt-plus", "vt-minus"):
        db.add_argument(f"--{name}", help=f"{name.upper()} threshold (single value)")
        db.add_argument(f"--{name}-min", help="datasheet minimum")
        db.add_argument(f"--{name}-max", help="datasheet maximum")
    db.add_argument("--bounce", help="longest bounce time of the switch")
    db.add_argument("--c", help="debounce capacitor")
    db.add_argument("--r-pullup", help="R1 from VDD to the switch node (omit to size it)")
    db.add_argument("--r-series", help="R2 from the switch node to the capacitor (omit to size it)")
    ast = sub.add_parser("astable", help="NE555 astable")
    ast.add_argument("--ra")
    ast.add_argument("--rb")
    ast.add_argument("--f", help="target frequency (design)")
    ast.add_argument("--duty", type=float, help="target output-high fraction tH/T, 0.5..1")
    mono = sub.add_parser("mono", help="NE555 monostable")
    mono.add_argument("--ra")
    mono.add_argument("--tw", help="target pulse width (design)")
    for sp in (ast, mono):
        sp.add_argument("--c")
        sp.add_argument("--vcc", help="supply voltage for the NE555 checks")
    for sp in sub.choices.values():
        sp.add_argument("--series", help="resistor E-series (default E24)")
        sp.add_argument("--c-series", help="capacitor E-series (default E12)")
        sp.add_argument("--tol-r", type=float, help="resistor tolerance %%")
        sp.add_argument("--tol-c", type=float, help="capacitor tolerance %%")
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help=argparse.SUPPRESS)
    return p


def emit(as_json: bool, status: str, summary: str, details: Dict[str, Any],
         error: Optional[Dict[str, str]] = None, lines: Optional[List[str]] = None) -> None:
    if as_json:
        print(json.dumps({"status": status, "action": ACTION, "summary": summary,
                          "details": details, "error": error}, indent=2))
        return
    for line in lines or []:
        print(line)
    print(("ERROR: " if status == "error" else f"[{status.upper()}] ") + summary)


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        file_vals, path = load_section(ACTION)
        opts: Dict[str, Any] = {}
        used = []
        for key in KEYS[args.mode]:
            cli = getattr(args, key, None)
            if cli is not None:
                opts[key] = cli
            elif key in file_vals:
                opts[key] = file_vals[key]
                used.append(key)
            else:
                opts[key] = DEFAULTS.get(key)
        for key in ("series", "c_series"):
            if str(opts[key]).upper() not in eseries.SERIES:
                raise UsageError("BAD_VALUE", f"unknown series {opts[key]!r}")
        fn = {"charge": lambda x: mode_rc(x, True), "discharge": lambda x: mode_rc(x, False),
              "reset": mode_reset, "debounce": mode_debounce, "astable": mode_astable,
              "mono": mode_mono}[args.mode]
        status, summary, details, lines = fn(opts)
        if used:
            details.setdefault("notes", []).append(f"from {path} [{ACTION}]: {', '.join(used)}")
            lines.append(f"note: from {path} [{ACTION}]: {', '.join(used)}")
        emit(args.json, status, summary, details, lines=lines)
        return 1 if status == "fail" else 0
    except UsageError as exc:
        emit(args.json, "error", exc.message, {}, {"code": exc.code, "message": exc.message})
        return 2
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        emit(args.json, "error", str(exc), {}, {"code": "RUNTIME_ERROR", "message": str(exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
