#!/usr/bin/env python3
"""Voltage-divider calculator: forward analysis, E-series design and ADC input check.

Modes
  forward  R1 (top), R2 (bottom) and Vin -> Vout, divider current, resistor power,
           Thevenin (source) resistance, loading by an optional load resistor and the
           Vout corners for a resistor tolerance.
  design   target Vout (or ratio R2/(R1+R2)) from Vin -> the best E-series pairs,
           optionally with R1 + R2 inside a range, each with its worst-case Vout over
           resistor (and optional Vin) tolerance.
  adc      scale an input range into an ADC input range, then check the network's
           source resistance against the ADC sampling model that YOU supply
           (sampling capacitor, switch resistance, sample time, resolution). Inputs
           that go below 0 V get a three-resistor network with a bias reference
           (--vref). With --cext the charge-sharing method is checked instead.

Formulas
  Vout = Vin x R2 / (R1 + R2); Rth = R1 x R2 / (R1 + R2) (Ohm's law). Worst case puts
  R1 and R2 at opposite tolerance corners. Three-resistor network (R1 from the input,
  R3 from Vref, R2 to ground): Vout = (Vin/R1 + Vref/R3) / (1/R1 + 1/R2 + 1/R3).

  Sample-time rule (ST AN2834 Rev 10, 3.2.7 and 4.4.3): the sampling capacitor Csh
  charges through Rsrc + Rsw, so settling to within e LSB of an N-bit full scale needs
      ts >= (Rsrc + Rsw) x Csh x ln(2^N / e)
  e = 0.5 LSB gives AN2834's ln(2^(N+1)); e = 0.25 LSB gives the ln(2^(N+2)) form of
  many STM32 datasheets. Hence Rsrc,max = ts / (Csh x ln(2^N / e)) - Rsw.

  Charge sharing (AN2834 4.4.3): a pin capacitor Cext >= Csh x Umax / Ulsb
  (Umax = 2^N - 1 LSB, Ulsb = e) keeps the step caused by one sample below e LSB.
  ST suggests about 1.58 x that value (the wait then equals one time constant).
  Between conversions on that channel wait
      tC = -Rsrc x Cext x ln(1 - Csh x Umax / (Cext x Ulsb)).
  AN2834 example: Csh 16 pF, 12 bits, 0.5 LSB -> Cext >= 131 nF (150 nF used);
  1.58 x -> 207 nF (220 nF used); with Rsrc 150 kOhm, tC = 29.9 ms.

  Fault input (--vfault): the pin clamp diode holds the pin near --vclamp, so the
  injected current is (Vth_fault - Vclamp) / Rth, compared with --iinj-max from the
  MCU datasheet.

Values accept SI prefixes and optional units: 4.7k, 4k7, 100n, 16pF, 1u, 10ms, 3.3V,
1M (mega) and 1m (milli).

Examples
  divider_calc.py forward --r1 100k --r2 22k --vin 12 --tol 1
  divider_calc.py design --vin 12 --vout 2.5 --series E96 --rtotal 10k:200k
  divider_calc.py adc --vin-min 0 --vin-max 16 --adc-min 0 --adc-max 3.0 \\
      --bits 12 --csh 16p --rsw 0 --ts 1u
  divider_calc.py adc --vin-min 0 --vin-max 16 --adc-max 3.0 --bits 12 --csh 16p \\
      --rsw 0 --ts 1u --cext 220n --rate 10
  divider_calc.py adc --vin-min -10 --vin-max 10 --adc-max 3.3 --vref 3.3 --series E96
  (16 pF is the AN2834 example; take Csh, Rsw and ts from your MCU datasheet; --rsw 0
  matches AN2834's own formula, which has no separate switch resistance)

Configuration precedence: command-line flag > [divider_calc] section of boulder.toml
(current directory or a parent) > built-in default. Keys are the long option names
with underscores (series, tol, r_range, rtotal, bits, csh, rsw, ts, ...). Built-in
defaults exist only for the E-series (E96), the search range (1k:1M), the settling
error (0.5 LSB, AN2834), the extra headroom (0 %) and the result count; the ADC model,
the voltages and the limits are never assumed.

Exit codes: 0 ok or warn, 1 a check failed, 2 usage or runtime error.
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

ACTION = "divider_calc"
DEFAULTS: Dict[str, Any] = {"series": "E96", "r_range": "1k:1M", "settle_lsb": 0.5,
                            "top": 5, "headroom": 0.0}


class UsageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ------------------------------------------------------------------ values and config

_UNIT = re.compile(r"(?:Hz|hz|ohms?|Ohms?|Ω|F|V|A|W|s)$")


def num(value: Any, what: str = "value") -> float:
    """'4.7k', '100n', '16pF', '1u', '3.3V', 2.5 -> float in SI units."""
    if isinstance(value, bool):
        raise UsageError("BAD_VALUE", f"{what}: not a number: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    text = _UNIT.sub("", str(value).strip().replace(" ", ""))
    try:
        if text.endswith("f") and re.match(r"^[-+]?[\d.]+f$", text):
            return float(text[:-1]) * 1e-15
        return float(eseries.parse_value(text))
    except (eseries.UsageError, ValueError):
        raise UsageError("BAD_VALUE", f"{what}: cannot read {value!r}") from None


def num_range(text: Any, what: str) -> Tuple[float, float]:
    if isinstance(text, (list, tuple)) and len(text) == 2:
        a, b = num(text[0], what), num(text[1], what)
    else:
        if ":" not in str(text):
            raise UsageError("BAD_VALUE", f"{what}: use MIN:MAX, e.g. 10k:200k")
        x, y = str(text).split(":", 1)
        a, b = num(x, what), num(y, what)
    if a <= 0 or b <= 0:
        raise UsageError("BAD_VALUE", f"{what}: limits must be positive")
    return min(a, b), max(a, b)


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


def merge(args: argparse.Namespace, keys: List[str]) -> Tuple[Dict[str, Any], List[str]]:
    file_vals, path = load_section(ACTION)
    notes: List[str] = []
    used = []
    opts: Dict[str, Any] = {}
    for key in keys:
        cli = getattr(args, key, None)
        if cli is not None:
            opts[key] = cli
        elif key in file_vals:
            opts[key] = file_vals[key]
            used.append(key)
        else:
            opts[key] = DEFAULTS.get(key)
    if used:
        notes.append(f"from {path} [{ACTION}]: {', '.join(used)}")
    return opts, notes


# ------------------------------------------------------------------ core formulas


def par(*rs: float) -> float:
    """Parallel combination; math.inf entries are ignored."""
    g = sum(0.0 if math.isinf(r) else 1.0 / r for r in rs)
    return math.inf if g == 0 else 1.0 / g


def divider(r1: float, r2: float, vin: float, rload: float = math.inf) -> Dict[str, float]:
    if r1 <= 0 or r2 <= 0:
        raise UsageError("BAD_VALUE", "R1 and R2 must be positive")
    r2e = par(r2, rload)
    vout = vin * r2e / (r1 + r2e)
    i_in = vin / (r1 + r2e)
    return {"vout": vout, "ratio": r2e / (r1 + r2e), "current": i_in,
            "p_r1": i_in ** 2 * r1, "p_r2": vout ** 2 / r2, "rth": par(r1, r2),
            "vout_unloaded": vin * r2 / (r1 + r2)}


def divider_corners(r1: float, r2: float, vin: float, tol_pct: float,
                    vin_tol_pct: float = 0.0, rload: float = math.inf) -> Tuple[float, float]:
    t, tv = tol_pct / 100.0, vin_tol_pct / 100.0
    lo = divider(r1 * (1 + t), r2 * (1 - t), vin * (1 - tv), rload)["vout"]
    hi = divider(r1 * (1 - t), r2 * (1 + t), vin * (1 + tv), rload)["vout"]
    return (min(lo, hi), max(lo, hi))


def settle_factor(bits: int, settle_lsb: float) -> float:
    """ln(2^N / e): number of time constants to settle within e LSB (AN2834)."""
    if bits < 1 or bits > 24:
        raise UsageError("BAD_VALUE", "--bits must be 1..24")
    if settle_lsb <= 0:
        raise UsageError("BAD_VALUE", "--settle-lsb must be positive")
    return math.log(2 ** bits / settle_lsb)


def sample_time_check(rsrc: float, rsw: float, csh: float, ts: float, bits: int,
                      settle_lsb: float = 0.5) -> Dict[str, float]:
    k = settle_factor(bits, settle_lsb)
    ts_needed = (rsrc + rsw) * csh * k
    rmax = ts / (csh * k) - rsw
    return {"time_constants": k, "ts_needed": ts_needed, "ts": ts,
            "rsrc_max": rmax, "rsrc": rsrc, "ok": ts >= ts_needed * (1 - 1e-12)}


def cext_check(rsrc: float, csh: float, cext: float, bits: int, settle_lsb: float = 0.5,
               rate: Optional[float] = None) -> Dict[str, Any]:
    umax = 2 ** bits - 1
    cmin = csh * umax / settle_lsb
    copt = cmin / (1.0 - math.exp(-1.0))       # ST's ~1.58 x
    out: Dict[str, Any] = {"cext": cext, "cext_min": cmin, "cext_suggested": copt,
                           "umax_lsb": umax, "ulsb": settle_lsb,
                           "tau": rsrc * cext, "f_3db": 1 / (2 * math.pi * rsrc * cext)}
    if cext <= cmin:
        out.update({"ok": False, "t_wait": None, "max_rate": None})
        return out
    arg = 1.0 - csh * umax / (cext * settle_lsb)
    t_wait = -rsrc * cext * math.log(arg)
    out.update({"t_wait": t_wait, "max_rate": 1.0 / t_wait, "ok": True})
    if rate is not None:
        out["rate"] = rate
        out["rate_ok"] = 1.0 / rate >= t_wait
        out["ok"] = out["rate_ok"]
    return out


# ------------------------------------------------------------------ designers


def design_pairs(target: float, series: str, rmin: float, rmax: float,
                 rtotal: Optional[Tuple[float, float]], tol_pct: Optional[float],
                 top: int) -> List[Dict[str, Any]]:
    try:
        return eseries.ratio_search(target, "divider", series, rmin, rmax, rtotal, top, tol_pct)
    except eseries.UsageError as exc:
        raise UsageError("BAD_VALUE", str(exc)) from None


def network(r1: float, r2: float, r3: float, vin: float, vref: float) -> float:
    g1, g2, g3 = 1 / r1, 1 / r2, 1 / r3
    return (vin * g1 + vref * g3) / (g1 + g2 + g3)


def network_corners(r1: float, r2: float, r3: float, vin: float, vref: float, t: float,
                    tv: float) -> Tuple[float, float]:
    vals = []
    for a in (1 - t, 1 + t):
        for b in (1 - t, 1 + t):
            for c in (1 - t, 1 + t):
                for d in (1 - tv, 1 + tv):
                    vals.append(network(r1 * a, r2 * b, r3 * c, vin, vref * d))
    return min(vals), max(vals)


def design_network(a: float, b: float, vref: float, series: str, rmin: float, rmax: float,
                   top: int) -> List[Dict[str, Any]]:
    """Vout = a x Vin + b with R1 (input), R2 (ground), R3 (to vref)."""
    if not 0 < a < 1 or b <= 0 or a + b / vref >= 1:
        raise UsageError("NO_SOLUTION", "this mapping needs gain or a negative bias: a passive "
                         "three-resistor network cannot do it (use an op-amp stage)")
    res = []
    for r1 in eseries.values_in_range(rmin, rmax, series):
        gt = (1 / r1) / a
        g3 = gt * b / vref
        g2 = gt - 1 / r1 - g3
        for r2 in set(eseries.neighbours(1 / g2, series)):
            for r3 in set(eseries.neighbours(1 / g3, series)):
                if not (rmin <= r2 <= rmax and rmin <= r3 <= rmax):
                    continue
                g = 1 / r1 + 1 / r2 + 1 / r3
                aa, bb = (1 / r1) / g, vref * (1 / r3) / g
                err = max(abs(aa - a) / a, abs(bb - b) / b)
                res.append({"r1": r1, "r2": r2, "r3": r3, "a": aa, "b": bb,
                            "rth": 1 / g, "error_pct": err * 100})
    res.sort(key=lambda r: (round(r["error_pct"], 4), r["rth"]))
    return res[:top]


# ------------------------------------------------------------------ modes


def mode_forward(o: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any], List[str]]:
    for k in ("r1", "r2", "vin"):
        if o.get(k) is None:
            raise UsageError("MISSING_PARAMETER", "forward needs --r1, --r2 and --vin")
    r1, r2, vin = num(o["r1"], "--r1"), num(o["r2"], "--r2"), num(o["vin"], "--vin")
    rl = num(o["load"], "--load") if o.get("load") is not None else math.inf
    d = divider(r1, r2, vin, rl)
    lines = [f"Vout {d['vout']:.5g} V (ratio {d['ratio']:.6g}), divider current "
             f"{d['current'] * 1e6:.4g} uA, P(R1) {d['p_r1'] * 1e3:.4g} mW, "
             f"P(R2) {d['p_r2'] * 1e3:.4g} mW",
             f"Thevenin source resistance R1||R2 = {eseries.fmt(d['rth'])} Ohm"]
    status, warn = "ok", []
    details: Dict[str, Any] = {"mode": "forward", "r1": r1, "r2": r2, "vin": vin, **d}
    if not math.isinf(rl):
        err = (d["vout"] - d["vout_unloaded"]) / d["vout_unloaded"] * 100
        details["load"] = rl
        details["loading_error_pct"] = err
        lines.append(f"Load {eseries.fmt(rl)} Ohm pulls Vout from {d['vout_unloaded']:.5g} V to "
                     f"{d['vout']:.5g} V ({err:+.2f} %, about -Rth/Rload)")
    if o.get("tol") is not None:
        tol = float(o["tol"])
        lo, hi = divider_corners(r1, r2, vin, tol, float(o.get("vin_tol") or 0), rl)
        details["vout_min"], details["vout_max"] = lo, hi
        lines.append(f"Resistor tolerance {tol:g} %: Vout {lo:.5g}..{hi:.5g} V")
    for name, key in (("R1", "p_r1"), ("R2", "p_r2")):
        if o.get("p_rating") is not None and d[key] > num(o["p_rating"], "--p-rating") * 0.5:
            warn.append(f"{name} dissipates {d[key] * 1e3:.3g} mW, more than half the "
                        f"{num(o['p_rating']) * 1e3:g} mW rating (derate, see passives reference)")
    if warn:
        status = "warn"
    summary = f"Vout {d['vout']:.5g} V from {vin:g} V, Rth {eseries.fmt(d['rth'])} Ohm"
    return status, summary, details, lines + [f"warning: {w}" for w in warn]


def mode_design(o: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any], List[str]]:
    if o.get("vin") is None or (o.get("vout") is None and o.get("ratio") is None):
        raise UsageError("MISSING_PARAMETER", "design needs --vin and --vout (or --ratio)")
    vin = num(o["vin"], "--vin")
    target = float(o["ratio"]) if o.get("ratio") is not None else num(o["vout"], "--vout") / vin
    if not 0 < target < 1:
        raise UsageError("BAD_VALUE", "need 0 < Vout < Vin (ratio between 0 and 1)")
    series = str(o["series"]).upper()
    rmin, rmax = num_range(o["r_range"], "--r-range")
    rtotal = num_range(o["rtotal"], "--rtotal") if o.get("rtotal") else None
    tol = float(o["tol"]) if o.get("tol") is not None else None
    pairs = design_pairs(target, series, rmin, rmax, rtotal, tol, int(o["top"]))
    vtol = float(o.get("vin_tol") or 0)
    t_used = tol if tol is not None else eseries.TOLERANCE_PCT.get(series, 1.0)
    for p in pairs:
        p["vout"] = vin * p["ratio"]
        p["vout_min"], p["vout_max"] = divider_corners(p["r1"], p["r2"], vin, t_used, vtol)
        p["current"] = vin / p["total"]
        p["rth"] = par(p["r1"], p["r2"])
    details = {"mode": "design", "vin": vin, "target_ratio": target, "series": series,
               "tolerance_pct": t_used, "vin_tolerance_pct": vtol, "pairs": pairs}
    lines = [f"Target ratio {target:.6g} ({series}, tolerance {t_used:g} %"
             f"{' + Vin ' + format(vtol, 'g') + ' %' if vtol else ''})"]
    for p in pairs:
        lines.append(f"  R1 {eseries.fmt(p['r1']):>6}  R2 {eseries.fmt(p['r2']):>6}  Vout "
                     f"{p['vout']:.5g} V ({p['error_pct']:+.3f} %), worst case "
                     f"{p['vout_min']:.5g}..{p['vout_max']:.5g} V, Rth {eseries.fmt(p['rth'])}, "
                     f"{p['current'] * 1e6:.3g} uA")
    if not pairs:
        return "fail", "no pair found in the given range", details, lines
    b = pairs[0]
    return ("ok", f"R1 {eseries.fmt(b['r1'])} / R2 {eseries.fmt(b['r2'])}: Vout {b['vout']:.5g} V "
            f"({b['error_pct']:+.3f} %)", details, lines)


def mode_adc(o: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any], List[str]]:
    for k in ("vin_min", "vin_max", "adc_max"):
        if o.get(k) is None:
            raise UsageError("MISSING_PARAMETER", "adc needs --vin-min, --vin-max and --adc-max "
                             "(and --adc-min when the ADC range does not start at 0 V)")
    vmin, vmax = num(o["vin_min"], "--vin-min"), num(o["vin_max"], "--vin-max")
    amin = num(o["adc_min"], "--adc-min") if o.get("adc_min") is not None else 0.0
    amax = num(o["adc_max"], "--adc-max")
    if not vmax > vmin or not amax > amin:
        raise UsageError("BAD_VALUE", "need vin-max > vin-min and adc-max > adc-min")
    series = str(o["series"]).upper()
    rmin, rmax = num_range(o["r_range"], "--r-range")
    t_pct = float(o["tol"]) if o.get("tol") is not None else eseries.TOLERANCE_PCT[series]
    t = t_pct / 100.0
    head = float(o.get("headroom") or 0) / 100.0 * (amax - amin)
    lo_lim, hi_lim = amin + head, amax - head
    rseries = num(o["r_series"], "--r-series") if o.get("r_series") is not None else 0.0
    top = int(o["top"])

    # ADC model: all or nothing
    model_keys = ["bits", "csh", "rsw"]
    have = [k for k in model_keys if o.get(k) is not None]
    has_ts = o.get("ts") is not None or (o.get("ts_cycles") is not None and o.get("fadc") is not None)
    if have and (len(have) < 3 or not has_ts):
        missing = [f"--{k}" for k in model_keys if o.get(k) is None]
        if not has_ts:
            missing.append("--ts (or --ts-cycles with --fadc)")
        raise UsageError("MISSING_PARAMETER", "incomplete ADC model, also give " + ", ".join(missing))
    model = None
    if len(have) == 3:
        ts = num(o["ts"], "--ts") if o.get("ts") is not None else \
            float(o["ts_cycles"]) / num(o["fadc"], "--fadc")
        model = {"bits": int(o["bits"]), "csh": num(o["csh"], "--csh"),
                 "rsw": num(o["rsw"], "--rsw"), "ts": ts, "settle_lsb": float(o["settle_lsb"])}
    cext = num(o["cext"], "--cext") if o.get("cext") is not None else None
    if cext is not None and model is None:
        raise UsageError("MISSING_PARAMETER", "--cext needs the ADC model (--bits --csh --rsw --ts)")
    rate = num(o["rate"], "--rate") if o.get("rate") is not None else None
    rsrc_cap = None
    if model and cext is None:
        rsrc_cap = sample_time_check(0, model["rsw"], model["csh"], model["ts"], model["bits"],
                                     model["settle_lsb"])["rsrc_max"] - rseries

    lines: List[str] = []
    checks: List[Dict[str, str]] = []
    details: Dict[str, Any] = {"mode": "adc", "input": [vmin, vmax], "adc_range": [amin, amax],
                               "series": series, "tolerance_pct": t_pct}
    shrink_lo = shrink_hi = 0.0
    chosen = None
    for _ in range(10):
        a_lo, a_hi = lo_lim + shrink_lo, hi_lim - shrink_hi
        if vmin >= 0:
            k = a_hi / vmax
            if not 0 < k < 1:
                raise UsageError("NO_SOLUTION", "the input already fits the ADC range or needs gain; "
                                 "a divider only attenuates")
            cands = design_pairs(k, series, rmin, rmax, None, t_pct, max(top, 40))
            for c in cands:
                c["rth"] = par(c["r1"], c["r2"])
                c["wc"] = (c["worst_case_min"] * vmax, c["worst_case_max"] * vmax)
                c["wc_low"] = (c["worst_case_min"] * vmin, c["worst_case_max"] * vmin)
            kind = "divider"
        else:
            if o.get("vref") is None:
                raise UsageError("MISSING_PARAMETER", "inputs below 0 V need a bias reference: "
                                 "give --vref (the clean reference or rail the network pulls to)")
            vref = num(o["vref"], "--vref")
            a = (a_hi - a_lo) / (vmax - vmin)
            b = a_lo - a * vmin
            cands = design_network(a, b, vref, series, rmin, rmax, max(top, 40))
            vt = float(o.get("vref_tol") or 0) / 100.0
            for c in cands:
                c["wc"] = network_corners(c["r1"], c["r2"], c["r3"], vmax, vref, t, vt)
                c["wc_low"] = network_corners(c["r1"], c["r2"], c["r3"], vmin, vref, t, vt)
            kind = "network"
        fits = [c for c in cands if c["wc"][1] <= amax - head + 1e-12
                and (kind == "divider" or c["wc_low"][0] >= amin + head - 1e-12)]
        if rsrc_cap is not None:
            fast = [c for c in fits if c["rth"] <= rsrc_cap]
            fits = fast or fits
        if fits:
            chosen, cands = fits[0], fits
            break
        best = cands[0] if cands else None
        if best is None:
            break
        shrink_hi += max(0.0, best["wc"][1] - (amax - head)) * 1.05 + 1e-6
        if kind == "network":
            shrink_lo += max(0.0, (amin + head) - best["wc_low"][0]) * 1.05
    if chosen is None:
        raise UsageError("NO_SOLUTION", "no resistor set found in --r-range; widen it or use another "
                         "series")
    details["kind"] = kind
    details["candidates"] = cands[:top]
    details["chosen"] = chosen
    rth = chosen["rth"] + rseries
    if kind == "divider":
        lines.append(f"Divider R1 {eseries.fmt(chosen['r1'])} / R2 {eseries.fmt(chosen['r2'])} "
                     f"({series}): ratio {chosen['ratio']:.5g}")
        v_at = [vmin * chosen["ratio"], vmax * chosen["ratio"]]
    else:
        lines.append(f"Network R1 {eseries.fmt(chosen['r1'])} (input), R2 "
                     f"{eseries.fmt(chosen['r2'])} (ground), R3 {eseries.fmt(chosen['r3'])} "
                     f"(to Vref): Vout = {chosen['a']:.5g} x Vin + {chosen['b']:.5g} V")
        v_at = [chosen["a"] * vmin + chosen["b"], chosen["a"] * vmax + chosen["b"]]
    rin = (chosen["r1"] + chosen["r2"] if kind == "divider"
           else chosen["r1"] + par(chosen["r2"], chosen["r3"]))
    details["input_resistance"] = rin
    details["vout_nominal"] = v_at
    details["vout_worst"] = [chosen["wc_low"][0], chosen["wc"][1]]
    details["rsrc"] = rth
    used = (v_at[1] - v_at[0]) / (amax - amin) * 100
    details["adc_span_used_pct"] = used
    lines.append(f"  {vmin:g} V -> {v_at[0]:.4g} V, {vmax:g} V -> {v_at[1]:.4g} V nominal; "
                 f"worst case {chosen['wc_low'][0]:.4g}..{chosen['wc'][1]:.4g} V; "
                 f"{used:.1f} % of the ADC span")
    lines.append(f"  source resistance seen by the pin {eseries.fmt(rth)} Ohm"
                 f"{' (incl. ' + eseries.fmt(rseries) + ' series)' if rseries else ''}; "
                 f"input resistance {eseries.fmt(rin)} Ohm (narrow --r-range to change the level)")

    if chosen["wc_low"][0] < amin - 1e-12:
        v_lost = amin / (chosen["ratio"] if kind == "divider" else 1.0)
        checks.append({"name": "low_end", "status": "warn",
                       "message": f"inputs below about {v_lost:.3g} V map under the usable ADC "
                                  f"minimum {amin:g} V and read as the minimum"})
    if model is None:
        checks.append({"name": "sampling", "status": "warn",
                       "message": "ADC sampling not checked: give --bits, --csh, --rsw and --ts from "
                                  "the MCU datasheet"})
    elif cext is None:
        s = sample_time_check(rth, model["rsw"], model["csh"], model["ts"], model["bits"],
                              model["settle_lsb"])
        details["sampling"] = s
        msg = (f"needs ts >= {s['ts_needed'] * 1e6:.3g} us ({s['time_constants']:.2f} time "
               f"constants), have {model['ts'] * 1e6:.3g} us; max source "
               f"{eseries.fmt(max(s['rsrc_max'], 0))} Ohm")
        if s["ok"]:
            checks.append({"name": "sampling", "status": "ok", "message": msg})
        else:
            checks.append({"name": "sampling", "status": "fail", "message": msg + ". Fix: longer "
                           "sample time, lower resistor values, an op-amp buffer, or a pin capacitor "
                           "(--cext)"})
    else:
        c = cext_check(rth, model["csh"], cext, model["bits"], model["settle_lsb"], rate)
        details["charge_sharing"] = c
        if c["cext"] <= c["cext_min"]:
            checks.append({"name": "charge_sharing", "status": "fail",
                           "message": f"Cext {eseries.fmt(cext)}F is below Csh x Umax/Ulsb = "
                                      f"{eseries.fmt(c['cext_min'])}F; ST suggests about "
                                      f"{eseries.fmt(c['cext_suggested'])}F"})
        else:
            msg = (f"Cext {eseries.fmt(cext)}F >= {eseries.fmt(c['cext_min'])}F; wait "
                   f"{c['t_wait'] * 1e3:.3g} ms between conversions on this pin (max "
                   f"{c['max_rate']:.3g} /s); input corner {c['f_3db']:.3g} Hz")
            if rate is not None and not c.get("rate_ok", True):
                checks.append({"name": "charge_sharing", "status": "fail",
                               "message": msg + f"; requested {rate:g} /s is too fast"})
            else:
                checks.append({"name": "charge_sharing", "status": "ok", "message": msg})
        sw = sample_time_check(0.0, model["rsw"], model["csh"], model["ts"], model["bits"],
                               model["settle_lsb"])
        if not sw["ok"]:
            checks.append({"name": "switch", "status": "warn",
                           "message": f"even from Cext the switch needs ts >= "
                                      f"{sw['ts_needed'] * 1e9:.3g} ns"})

    if o.get("vfault") is not None:
        if o.get("vclamp") is None or o.get("iinj_max") is None:
            raise UsageError("MISSING_PARAMETER", "--vfault needs --vclamp (pin clamp voltage, "
                             "about VDD + diode drop) and --iinj-max (datasheet injected-current limit)")
        vf, vcl, imax = num(o["vfault"]), num(o["vclamp"]), num(o["iinj_max"])
        vth = (vf * chosen["ratio"] if kind == "divider" else
               network(chosen["r1"], chosen["r2"], chosen["r3"], vf, num(o["vref"])))
        inj = max(0.0, (vth - vcl) / rth)
        details["fault"] = {"vfault": vf, "open_circuit_pin_v": vth, "injected_a": inj}
        st = "ok" if inj <= imax else "fail"
        checks.append({"name": "fault", "status": st,
                       "message": f"{vf:g} V at the input: {vth:.3g} V open circuit, "
                                  f"{inj * 1e3:.3g} mA into the clamp (limit {imax * 1e3:g} mA)"})
    details["checks"] = checks
    for c in checks:
        lines.append(f"{c['status'].upper():>4} {c['name']}: {c['message']}")
    status = ("fail" if any(c["status"] == "fail" for c in checks) else
              "warn" if any(c["status"] == "warn" for c in checks) else "ok")
    names = (f"R1 {eseries.fmt(chosen['r1'])} / R2 {eseries.fmt(chosen['r2'])}" if kind == "divider"
             else f"R1 {eseries.fmt(chosen['r1'])}, R2 {eseries.fmt(chosen['r2'])}, "
                  f"R3 {eseries.fmt(chosen['r3'])}")
    summary = f"{names}, Rsrc {eseries.fmt(rth)} Ohm: " + (
        "fits the ADC" if status == "ok" else "; ".join(c["name"] for c in checks
                                                         if c["status"] != "ok") + " " + status)
    return status, summary, details, lines


# ------------------------------------------------------------------ CLI

KEYS = {
    "forward": ["r1", "r2", "vin", "load", "tol", "vin_tol", "p_rating"],
    "design": ["vin", "vout", "ratio", "series", "r_range", "rtotal", "tol", "vin_tol", "top"],
    "adc": ["vin_min", "vin_max", "adc_min", "adc_max", "vref", "vref_tol", "series", "r_range",
            "tol", "headroom", "top", "bits", "csh", "rsw", "ts", "ts_cycles", "fadc",
            "settle_lsb", "cext", "rate", "r_series", "vfault", "vclamp", "iinj_max"],
}


def build_parser() -> argparse.ArgumentParser:
    doc = __doc__ or ""
    p = argparse.ArgumentParser(description=doc.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=doc.split("\n\n", 1)[1])
    p.add_argument("--json", action="store_true", help="print one JSON object")
    sub = p.add_subparsers(dest="mode", required=True)
    f = sub.add_parser("forward", help="R1, R2, Vin -> Vout, current, Rth")
    f.add_argument("--r1", help="top resistor (input to output)")
    f.add_argument("--r2", help="bottom resistor (output to ground)")
    f.add_argument("--vin", help="input voltage")
    f.add_argument("--load", help="load resistance on the output (optional)")
    f.add_argument("--tol", type=float, help="resistor tolerance in %% for Vout corners")
    f.add_argument("--vin-tol", type=float, help="input tolerance in %%")
    f.add_argument("--p-rating", help="resistor power rating, warns above half of it")
    d = sub.add_parser("design", help="target Vout or ratio -> E-series pairs")
    d.add_argument("--vin")
    d.add_argument("--vout")
    d.add_argument("--ratio", type=float, help="R2/(R1+R2) instead of --vout")
    a = sub.add_parser("adc", help="scale a range into an ADC and check sampling")
    a.add_argument("--vin-min", help="lowest input voltage to measure")
    a.add_argument("--vin-max", help="highest input voltage to measure")
    a.add_argument("--adc-min", help="lowest usable ADC input (default 0 V)")
    a.add_argument("--adc-max", help="highest usable ADC input (full scale or the "
                   "attenuation range limit)")
    a.add_argument("--vref", help="bias reference for inputs below 0 V")
    a.add_argument("--vref-tol", type=float, help="bias reference tolerance in %%")
    a.add_argument("--headroom", type=float, help="extra margin at both ends, %% of ADC span")
    a.add_argument("--bits", type=int, help="ADC resolution N")
    a.add_argument("--csh", help="sampling capacitor (datasheet CADC / Csh)")
    a.add_argument("--rsw", help="sampling switch resistance (datasheet RADC; 0 if none given)")
    a.add_argument("--ts", help="sampling time in seconds, e.g. 1u")
    a.add_argument("--ts-cycles", type=float, help="sampling time in ADC clock cycles")
    a.add_argument("--fadc", help="ADC clock for --ts-cycles")
    a.add_argument("--settle-lsb", type=float, help="allowed settling error in LSB (default 0.5, AN2834)")
    a.add_argument("--cext", help="capacitor at the ADC pin (charge-sharing check)")
    a.add_argument("--rate", help="conversions per second on this pin (with --cext)")
    a.add_argument("--r-series", help="resistor between the network and the pin")
    a.add_argument("--vfault", help="fault voltage at the input for the clamp-current check")
    a.add_argument("--vclamp", help="voltage where the pin clamp conducts")
    a.add_argument("--iinj-max", help="injected-current limit of the pin")
    for sp in (d, a):
        sp.add_argument("--series", help="resistor E-series (default E96)")
        sp.add_argument("--r-range", help="each resistor MIN:MAX (default 1k:1M)")
        sp.add_argument("--tol", type=float, help="resistor tolerance %% (default: series tolerance)")
        sp.add_argument("--top", type=int, help="number of results (default 5)")
    d.add_argument("--rtotal", help="allowed R1 + R2, MIN:MAX")
    d.add_argument("--vin-tol", type=float, help="input tolerance in %% for the worst case")
    for sp in sub.choices.values():
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help=argparse.SUPPRESS)
    return p


def emit(as_json: bool, status: str, summary: str, details: Dict[str, Any],
         error: Optional[Dict[str, str]] = None, lines: Optional[List[str]] = None) -> None:
    if as_json:
        print(json.dumps({"status": status, "action": ACTION, "summary": summary,
                          "details": details, "error": error}, indent=2, default=str))
        return
    for line in lines or []:
        print(line)
    print(("ERROR: " if status == "error" else f"[{status.upper()}] ") + summary)


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        opts, notes = merge(args, KEYS[args.mode])
        if opts.get("series") and str(opts["series"]).upper() not in eseries.SERIES:
            raise UsageError("BAD_VALUE", f"unknown series {opts['series']!r}")
        fn = {"forward": mode_forward, "design": mode_design, "adc": mode_adc}[args.mode]
        status, summary, details, lines = fn(opts)
        details["notes"] = notes
        emit(args.json, status, summary, details, lines=lines + [f"note: {n}" for n in notes])
        return 1 if status == "fail" else 0
    except UsageError as exc:
        emit(args.json, "error", exc.message, {}, {"code": exc.code, "message": exc.message})
        return 2
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        emit(args.json, "error", str(exc), {}, {"code": "RUNTIME_ERROR", "message": str(exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
