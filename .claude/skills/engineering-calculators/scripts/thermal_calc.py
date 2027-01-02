#!/usr/bin/env python3
"""Thermal calculator: junction temperature, heatsink sizing, part dissipation, derating.

Subcommands and the formulas they use:

  tj         Tj = Ta + P x theta, with theta = theta_JA, or the chain
             theta_JC + theta_CS + theta_SA (TI SLVA462). From a measured case or board
             temperature: Tj = Tcase + P x psi_JT, Tj = Tboard + P x psi_JB (TI SPRA953D).
             With --tj-max: margin and the largest power at this ambient.
  heatsink   required heatsink theta_SA = (Tj_limit - Ta) / P - theta_JC - theta_CS
             (TI SLVA462; the same budget as Eq. 10-12 of the TI LM317 datasheet).
  resistor   P = I^2 x R or V^2 / R, checked against the datasheet derating line: full
             rated power up to the knee temperature, falling linearly to zero at the
             zero-power temperature (Vishay D/CRCW e3 rates P70 at 70 C with a 155 C
             film temperature limit; take both numbers from your resistor's datasheet).
  ldo        P = (Vin - Vout) x Iout + Vin x Ignd (TI LM317 datasheet Eq. 9), then Tj.
  conduction MOSFET conduction loss P = I_rms^2 x RDS(on) x factor x duty (ROHM
             AEK59-D1-0065-2); factor = the datasheet's normalised RDS(on) at the hot
             junction temperature (read it from the RDS(on)-versus-Tj curve).
  derate     largest power P = (Tj_max - Ta) / theta_JA at one or more ambients and the
             linear derating factor 1 / theta_JA in W/C (TI SLVA462).
  copper     theta_JA versus copper area from points that a maker publishes (a preset
             from Richtek AN044 for SOT-223, or --table with your datasheet's figure);
             between points the value is interpolated linearly in log(area) (computed).
             It never extrapolates outside the table.

Every theta value comes from a datasheet or a measurement and is required; theta_JA in
a datasheet is measured on a JEDEC JESD51 test board and changes with your copper,
layer count and airflow (TI SPRA953D), so treat Tj from theta_JA as an estimate.

Examples:
    thermal_calc.py tj --power 1.2 --ta 50 --theta-ja 45 --tj-max 125
    thermal_calc.py tj --power 8 --ta 40 --theta-jc 1.5 --theta-cs 0.5 --theta-sa 6
    thermal_calc.py tj --power 0.9 --tcase 78 --psi-jt 1.2
    thermal_calc.py heatsink --power 8 --ta 50 --tj-limit 110 --theta-jc 1.5 --theta-cs 0.5
    thermal_calc.py resistor --r 0.05 --i 3 --rated-power 0.25 --ta 85 --knee 70 --t-zero 155
    thermal_calc.py ldo --vin 5 --vout 3.3 --iout 0.3 --ignd 50u --ta 60 --theta-ja 100.8
    thermal_calc.py conduction --i 4 --rdson 12m --rdson-factor 1.5 --ta 60 --theta-ja 50
    thermal_calc.py derate --tj-max 125 --theta-ja 44.5 --ta 25 --ta 85
    thermal_calc.py copper --preset richtek-an044-sot223 --area 400 --power 0.6 --ta 50
    thermal_calc.py copper --table 16:135,100:107,2500:50 --theta-target 80

Values accept SI prefixes and an optional unit: 12m (ohm), 50uA, 1.2W, 500kHz, 22uF.

Configuration precedence: command-line flag > [thermal_calc.<subcommand>] table >
[thermal_calc] section of boulder.toml (current directory or a parent; tomllib on
Python 3.11+, else a small built-in parser) > built-in default. Keys are the long option
names with underscores (theta_ja, tj_max, ...). No environment variables are read.

Exit codes: 0 ok or warn, 1 a check failed (Tj above the limit, no heatsink possible,
resistor over its derated power), 2 usage or runtime error.

This file also holds the small helpers (value parsing, boulder.toml loading, report and
JSON output) that power_stage.py, mosfet_calc.py and battery_life.py import.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

ACTION = "thermal_calc"

# =============================================================================
# Shared helpers (imported by power_stage.py, mosfet_calc.py, battery_life.py)
# =============================================================================


class UsageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Parser(argparse.ArgumentParser):
    """ArgumentParser that raises UsageError instead of printing usage and exiting, so
    that --json still gets one JSON object on bad input."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise UsageError("USAGE", message)


_PREFIX = {"": 1.0, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6,
           "G": 1e9}
_UNIT_ALIASES = {
    "ohm": ("ohms", "ohm", "Ohm", "Ω", "Ω"),
    "C/W": ("°C/W", "C/W", "K/W"),
    "degC": ("°C", "degC", "C"),
    "Ah": ("Ah",),
}
_NUMBER = re.compile(r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)([pnumkMG]?)")
_TIME_WORDS = (("min", 60.0), ("h", 3600.0), ("d", 86400.0), ("y", 365.25 * 86400.0))


def parse_quantity(value: Any, unit: str = "", name: str = "value") -> float:
    """Read 4.7u, 4.7uH, 500k, 500kHz, 300mA, 235mAh, 12m, 59.5s, 5min, 2y as a float in
    base units. M is mega and m is milli. Numbers pass through unchanged."""
    if isinstance(value, bool):
        raise UsageError("BAD_VALUE", f"{name}: expected a number, got {value!r}")
    if isinstance(value, (int, float)):
        out = float(value)
    else:
        s = str(value).strip().replace("µ", "u").replace("μ", "u").replace(" ", "")
        mult = 1.0
        if unit == "s":
            for word, scale in _TIME_WORDS:
                if s.endswith(word) and _NUMBER.fullmatch(s[:-len(word)]):
                    s, mult = s[:-len(word)], scale
                    break
        for alias in _UNIT_ALIASES.get(unit, (unit,) if unit else ()):
            if alias and s.endswith(alias) and len(s) > len(alias):
                s = s[:-len(alias)]
                break
        m = _NUMBER.fullmatch(s)
        if not m:
            want = f" (unit {unit})" if unit else ""
            raise UsageError("BAD_VALUE", f"{name}: cannot read {value!r} as a number with an "
                                          f"optional SI prefix{want}")
        out = float(m.group(1)) * _PREFIX[m.group(2)] * mult
    if not math.isfinite(out):
        raise UsageError("BAD_VALUE", f"{name}: {value!r} is not finite")
    return out


def parse_fraction(value: Any, name: str = "value") -> float:
    """0.9 or 90% -> 0.9. A bare number above 1 is refused (ambiguous)."""
    if isinstance(value, str) and value.strip().endswith("%"):
        return parse_quantity(value.strip()[:-1], "", name) / 100.0
    v = parse_quantity(value, "", name)
    if v > 1.0:
        raise UsageError("BAD_VALUE", f"{name}: {value!r} is above 1; write 0.9 or 90%")
    return v


def parse_range(value: Any, unit: str = "", name: str = "value") -> Tuple[float, float, float]:
    """'1.21' -> (1.21, 1.21, 1.21); '1.1:1.3' -> min, mid, max; '1.1:1.2:1.3' -> min, typ, max."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        v = float(value)
        return v, v, v
    parts = [p for p in str(value).split(":")]
    vals = [parse_quantity(p, unit, name) for p in parts]
    if len(vals) == 1:
        return vals[0], vals[0], vals[0]
    if len(vals) == 2:
        lo, hi = min(vals), max(vals)
        return lo, (lo + hi) / 2.0, hi
    if len(vals) == 3:
        lo, typ, hi = vals
        if not lo <= typ <= hi:
            raise UsageError("BAD_VALUE", f"{name}: write MIN:TYP:MAX in that order")
        return lo, typ, hi
    raise UsageError("BAD_VALUE", f"{name}: use VALUE, MIN:MAX or MIN:TYP:MAX")


def si(value: Optional[float], unit: str = "", digits: int = 4) -> str:
    """4.56e-6, 'F' -> '4.56 uF' (ASCII 'u' for micro)."""
    if value is None:
        return "n/a"
    if value == 0 or not math.isfinite(value):
        return f"{value:g} {unit}".rstrip()
    for scale, p in ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "u"),
                     (1e-9, "n"), (1e-12, "p")):
        if abs(value) >= scale * 0.9995:
            return f"{value / scale:.{digits}g} {p}{unit}".rstrip()
    return f"{value:.{digits}g} {unit}".rstrip()


# ----------------------------------------------------------------- boulder.toml


def find_project_file(start: Optional[str] = None) -> Optional[str]:
    path = os.path.abspath(start or os.getcwd())
    while True:
        candidate = os.path.join(path, "boulder.toml")
        if os.path.isfile(candidate):
            return candidate
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def _mini_value(text: str) -> Any:
    t = text.strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        return t[1:-1]
    if t in ("true", "false"):
        return t == "true"
    if t.startswith("[") and t.endswith("]"):
        inner = t[1:-1].strip()
        return [_mini_value(x) for x in inner.split(",") if x.strip()] if inner else []
    try:
        return int(t.replace("_", ""))
    except ValueError:
        pass
    try:
        return float(t.replace("_", ""))
    except ValueError:
        raise ValueError(f"unsupported value {text!r}") from None


def mini_toml(text: str) -> Dict[str, Any]:
    """Tiny TOML subset for Python < 3.11: [table] / [a.b] headers, key = number, string,
    boolean or a one-line array. Comments start with # outside quotes."""
    data: Dict[str, Any] = {}
    cur = data
    for lineno, raw in enumerate(text.splitlines(), 1):
        line, quote = "", None
        for ch in raw:
            if quote:
                quote = None if ch == quote else quote
            elif ch in "\"'":
                quote = ch
            elif ch == "#":
                break
            line += ch
        line = line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = data
            for part in line[1:-1].strip().split("."):
                nxt = cur.setdefault(part.strip().strip("\"'"), {})
                if not isinstance(nxt, dict):
                    raise ValueError(f"line {lineno}: {part!r} is not a table")
                cur = nxt
            continue
        if "=" not in line:
            raise ValueError(f"line {lineno}: expected key = value")
        key, val = line.split("=", 1)
        try:
            cur[key.strip().strip("\"'")] = _mini_value(val)
        except ValueError as exc:
            raise ValueError(f"line {lineno}: {exc}") from None
    return data


def load_project_section(section: str) -> Tuple[Dict[str, Any], Optional[str]]:
    path = find_project_file()
    if not path:
        return {}, None
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        raise UsageError("CONFIG_ERROR", f"cannot read {path}: {exc}") from None
    try:
        try:
            import tomllib  # type: ignore[import-not-found]
            data = tomllib.loads(raw.decode("utf-8"))
        except ModuleNotFoundError:
            data = mini_toml(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise UsageError("CONFIG_ERROR", f"cannot parse {path}: {exc}") from None
    values = data.get(section, {})
    if not isinstance(values, dict):
        raise UsageError("CONFIG_ERROR", f"[{section}] in {path} is not a table")
    return values, path


def merge_options(args: argparse.Namespace, sub_parser: argparse.ArgumentParser, section: str,
                  sub: Optional[str]) -> Tuple[Dict[str, Any], List[str]]:
    """Command line > [section.sub] > [section] > None (the handler applies defaults)."""
    file_vals, path = load_project_section(section)
    base = {k: v for k, v in file_vals.items() if not isinstance(v, dict)}
    sub_vals = file_vals.get(sub, {}) if sub and isinstance(file_vals.get(sub), dict) else {}
    merged = dict(base)
    merged.update(sub_vals)
    dests = [a.dest for a in sub_parser._actions
             if a.dest not in ("help", "json", "cmd") and a.dest != argparse.SUPPRESS]
    opts: Dict[str, Any] = {}
    used = []
    for d in dests:
        v = getattr(args, d, None)
        if v is None and d in merged:
            v = merged[d]
            used.append(d)
        opts[d] = v
    notes: List[str] = []
    if used:
        notes.append(f"from {path}: {', '.join(sorted(used))}")
    unknown = sorted(set(sub_vals) - set(dests))
    if unknown:
        notes.append(f"ignored unknown keys in [{section}.{sub}]: {', '.join(unknown)}")
    return opts, notes


# ----------------------------------------------------------------- report


class Report:
    """Collects inputs, results, checks and messages for one run."""

    def __init__(self, sub: Optional[str]):
        self.sub = sub
        self.inputs: Dict[str, Any] = {}
        self.results: Dict[str, Any] = {}
        self.checks: List[Dict[str, Any]] = []
        self.warnings: List[str] = []
        self.notes: List[str] = []
        self.sources: List[str] = []
        self.lines: List[str] = []
        self.summary = ""

    def check(self, name: str, passed: bool, message: str, warn_only: bool = False) -> bool:
        status = "pass" if passed else ("warn" if warn_only else "fail")
        self.checks.append({"name": name, "status": status, "message": message})
        return passed

    def line(self, text: str) -> None:
        self.lines.append(text)

    def status(self) -> str:
        if any(c["status"] == "fail" for c in self.checks):
            return "fail"
        if self.warnings or any(c["status"] == "warn" for c in self.checks):
            return "warn"
        return "ok"

    def details(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {}
        if self.sub:
            d["subcommand"] = self.sub
        d.update({"input": self.inputs, "results": self.results, "checks": self.checks,
                  "warnings": self.warnings, "notes": self.notes,
                  "sources": list(dict.fromkeys(self.sources))})
        return d

    def text(self) -> str:
        out = list(self.lines)
        for c in self.checks:
            out.append(f"{c['status'].upper():4}  {c['name']}: {c['message']}")
        out += [f"warning: {w}" for w in self.warnings]
        out += [f"note: {n}" for n in self.notes]
        if self.sources:
            out.append("sources: " + "; ".join(dict.fromkeys(self.sources)))
        return "\n".join(out)


def emit(action: str, as_json: bool, status: str, summary: str, details: Dict[str, Any],
         error: Optional[Dict[str, str]] = None, text: str = "") -> None:
    if as_json:
        print(json.dumps({"status": status, "action": action, "summary": summary,
                          "details": details, "error": error}, indent=2))
    else:
        if text:
            print(text)
        print(("ERROR: " if status == "error" else f"[{status.upper()}] ") + summary)


def run(action: str, build: Callable[[], Tuple[argparse.ArgumentParser,
                                              Optional[Dict[str, argparse.ArgumentParser]]]],
        handlers: Dict[Optional[str], Callable[[Dict[str, Any]], Report]],
        argv: Optional[Sequence[str]] = None) -> int:
    """Parse, merge boulder.toml, run the handler, print, return the exit code."""
    raw = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in raw
    try:
        parser, subs = build()
        args = parser.parse_args(raw)
        as_json = bool(getattr(args, "json", False)) or as_json
        sub = getattr(args, "cmd", None) if subs else None
        sub_parser = subs[sub] if subs else parser
        opts, notes = merge_options(args, sub_parser, action, sub)
        rep = handlers[sub](opts)
        rep.notes = notes + rep.notes
        status = rep.status()
        emit(action, as_json, status, rep.summary, rep.details(), text=rep.text())
        return 1 if status == "fail" else 0
    except UsageError as exc:
        emit(action, as_json, "error", exc.message, {}, {"code": exc.code, "message": exc.message})
        return 2


def add_json_flag(p: argparse.ArgumentParser, top: bool = False) -> None:
    if top:
        p.add_argument("--json", action="store_true", help="print one JSON result object")
    else:
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                       help="print one JSON result object")


def need(opts: Dict[str, Any], key: str, unit: str = "", hint: str = "") -> float:
    """Required quantity: a clear error names the flag and where the value comes from."""
    v = opts.get(key)
    if v is None:
        flag = "--" + key.replace("_", "-")
        raise UsageError("MISSING_PARAMETER", f"{flag} is required{(': ' + hint) if hint else ''}")
    return parse_quantity(v, unit, "--" + key.replace("_", "-"))


def opt(opts: Dict[str, Any], key: str, unit: str = "", default: Optional[float] = None
        ) -> Optional[float]:
    v = opts.get(key)
    if v is None:
        return default
    return parse_quantity(v, unit, "--" + key.replace("_", "-"))


def positive(value: float, name: str, allow_zero: bool = False) -> float:
    if value < 0 or (value == 0 and not allow_zero):
        raise UsageError("BAD_VALUE", f"{name} must be {'>= 0' if allow_zero else '> 0'}")
    return value


# =============================================================================
# Thermal formulas
# =============================================================================

SRC_SLVA462 = "TI SLVA462 Understanding thermal dissipation and design of a heatsink"
SRC_SPRA953 = "TI SPRA953D Semiconductor and IC package thermal metrics"
SRC_LM317 = "TI LM317 datasheet SLVS044Z, Eq. 9-12"
SRC_ROHM = "ROHM AEK59-D1-0065-2 Calculation of power loss (synchronous)"
SRC_VISHAY_R = "Vishay D/CRCW e3 datasheet 20035 (P70 rating, 155 C film temperature)"
SRC_RICHTEK = "Richtek AN044 Understanding thermal characteristic of SOT-223 package"

COPPER_PRESETS: Dict[str, Dict[str, Any]] = {
    "richtek-an044-sot223": {
        "points": [(16.0, 135.0), (100.0, 107.0), (2500.0, 50.0)],
        "source": SRC_RICHTEK,
        "note": "SOT-223, still air, 25 C ambient; the note does not say whether the curve "
                "was measured on the 1-layer (JESD51-3) or the 4-layer (JESD51-7) board",
    },
}


def junction_temp(power: float, ta: float, theta: float) -> float:
    """Tj = Ta + P x theta (SLVA462)."""
    return ta + power * theta


def max_power(tj_max: float, ta: float, theta: float) -> float:
    """P_max = (Tj_max - Ta) / theta (SLVA462)."""
    return (tj_max - ta) / theta


def heatsink_theta_sa(power: float, ta: float, tj_limit: float, theta_jc: float,
                      theta_cs: float) -> float:
    """Required heatsink-to-ambient resistance (SLVA462, LM317 Eq. 12)."""
    return (tj_limit - ta) / power - theta_jc - theta_cs


def resistor_power(r: float, i: Optional[float] = None, v: Optional[float] = None) -> float:
    if (i is None) == (v is None):
        raise UsageError("BAD_VALUE", "give exactly one of --i or --v with --r")
    return i * i * r if i is not None else v * v / r  # type: ignore[operator]


def resistor_allowed_power(p_rated: float, ta: float, t_knee: float, t_zero: float) -> float:
    """Linear derating line from the resistor datasheet: rated power up to t_knee, zero at
    t_zero."""
    if t_zero <= t_knee:
        raise UsageError("BAD_VALUE", "--t-zero must be above --knee")
    if ta <= t_knee:
        return p_rated
    if ta >= t_zero:
        return 0.0
    return p_rated * (t_zero - ta) / (t_zero - t_knee)


def ldo_power(vin: float, vout: float, iout: float, ignd: float = 0.0) -> float:
    """P = (Vin - Vout) x Iout + Vin x Ignd (LM317 Eq. 9)."""
    return (vin - vout) * iout + vin * ignd


def ldo_max_current(vin: float, vout: float, ignd: float, ta: float, tj_limit: float,
                    theta: float) -> float:
    """Largest Iout that keeps Tj at tj_limit (LM317 Eq. 9 solved for Iout; computed)."""
    if vin <= vout:
        return math.inf
    return ((tj_limit - ta) / theta - vin * ignd) / (vin - vout)


def conduction_loss(i_rms: float, rdson: float, factor: float = 1.0, duty: float = 1.0) -> float:
    """P = I^2 x RDS(on) x factor x duty (ROHM AEK59-D1-0065-2)."""
    return i_rms * i_rms * rdson * factor * duty


def parse_table(text: Any) -> List[Tuple[float, float]]:
    """'16:135,100:107,2500:50' -> [(16, 135), ...] sorted by area."""
    if isinstance(text, list):
        items = [str(x) for x in text]
    else:
        items = [x for x in str(text).split(",") if x.strip()]
    pts = []
    for item in items:
        if ":" not in item:
            raise UsageError("BAD_VALUE", "--table entries are AREA_MM2:THETA, comma separated")
        a, t = item.split(":", 1)
        pts.append((parse_quantity(a, "", "area"), parse_quantity(t, "C/W", "theta")))
    pts.sort()
    if len(pts) < 2:
        raise UsageError("BAD_VALUE", "--table needs at least two points")
    if any(a <= 0 for a, _ in pts) or len({a for a, _ in pts}) != len(pts):
        raise UsageError("BAD_VALUE", "--table areas must be positive and distinct")
    return pts


def theta_for_area(points: List[Tuple[float, float]], area: float) -> float:
    """Piecewise-linear interpolation in log(area) (computed); no extrapolation."""
    lo, hi = points[0][0], points[-1][0]
    if not lo <= area <= hi:
        raise UsageError("OUT_OF_TABLE", f"area {area:g} mm2 is outside the table "
                                         f"({lo:g}-{hi:g} mm2); no extrapolation")
    for (a0, t0), (a1, t1) in zip(points, points[1:]):
        if a0 <= area <= a1:
            f = (math.log(area) - math.log(a0)) / (math.log(a1) - math.log(a0))
            return t0 + f * (t1 - t0)
    return points[-1][1]  # pragma: no cover


def area_for_theta(points: List[Tuple[float, float]], theta: float) -> Optional[float]:
    """Smallest area whose interpolated theta is at or below the target; None if the table
    never gets there."""
    if points[0][1] <= theta:
        return points[0][0]
    for (a0, t0), (a1, t1) in zip(points, points[1:]):
        if t1 <= theta <= t0 and t0 != t1:
            f = (t0 - theta) / (t0 - t1)
            return math.exp(math.log(a0) + f * (math.log(a1) - math.log(a0)))
    return None


# ----------------------------------------------------------------- theta helpers


def theta_from_opts(opts: Dict[str, Any], rep: Report, required: bool = True
                    ) -> Optional[float]:
    """theta_JA, or theta_JC + theta_CS + theta_SA (all three needed for the chain)."""
    ja = opt(opts, "theta_ja", "C/W")
    chain_keys = ("theta_jc", "theta_cs", "theta_sa")
    chain = {k: opt(opts, k, "C/W") for k in chain_keys if k in opts}
    given = {k: v for k, v in chain.items() if v is not None}
    if ja is not None and given:
        raise UsageError("BAD_VALUE", "give --theta-ja or the chain --theta-jc/--theta-cs/"
                                      "--theta-sa, not both")
    if ja is not None:
        positive(ja, "--theta-ja")
        rep.inputs["theta_ja_c_per_w"] = ja
        return ja
    if given:
        missing = [k for k in chain_keys if chain.get(k) is None]
        if missing:
            raise UsageError("MISSING_PARAMETER",
                             "the theta chain needs " + ", ".join("--" + m.replace("_", "-")
                                                                  for m in missing)
                             + " (theta_CS is the interface material: grease, pad; "
                               "write 0 only if there is none)")
        for k in chain_keys:
            positive(chain[k], "--" + k.replace("_", "-"), allow_zero=True)  # type: ignore[arg-type]
            rep.inputs[k + "_c_per_w"] = chain[k]
        total = sum(chain[k] for k in chain_keys)  # type: ignore[misc]
        rep.results["theta_total_c_per_w"] = total
        return total
    if required:
        raise UsageError("MISSING_PARAMETER",
                         "give --theta-ja (datasheet thermal table, or your board's measured "
                         "value) or --theta-jc, --theta-cs and --theta-sa")
    return None


def add_theta_args(p: argparse.ArgumentParser, chain: bool = True) -> None:
    p.add_argument("--theta-ja", help="junction-to-ambient C/W (datasheet table: JEDEC board)")
    if chain:
        p.add_argument("--theta-jc", help="junction-to-case C/W (datasheet)")
        p.add_argument("--theta-cs", help="case-to-sink C/W (interface pad or grease datasheet)")
        p.add_argument("--theta-sa", help="sink-to-ambient C/W (heatsink datasheet)")


def tj_block(rep: Report, power: float, opts: Dict[str, Any], label: str = "") -> Optional[float]:
    """When --ta and a theta are given, add Tj (and the --tj-max check)."""
    ta = opt(opts, "ta", "degC")
    theta = theta_from_opts(opts, rep, required=False)
    if ta is None or theta is None:
        if (ta is None) != (theta is None):
            rep.warnings.append("Tj needs both --ta and a theta value; only the power is "
                                "reported")
        return None
    tj = junction_temp(power, ta, theta)
    rep.inputs["ta_c"] = ta
    rep.results["tj_c"] = tj
    rep.line(f"Tj = {ta:g} C + {power:.4g} W x {theta:.4g} C/W = {tj:.1f} C{label}")
    tj_max = opt(opts, "tj_max", "degC")
    if tj_max is not None:
        rep.inputs["tj_max_c"] = tj_max
        rep.results["tj_margin_c"] = tj_max - tj
        rep.results["max_power_w"] = max_power(tj_max, ta, theta)
        rep.check("junction temperature", tj <= tj_max,
                  f"Tj {tj:.1f} C vs limit {tj_max:g} C (margin {tj_max - tj:.1f} C)")
    rep.sources.append(SRC_SLVA462)
    return tj


# =============================================================================
# Subcommand handlers
# =============================================================================


def do_tj(opts: Dict[str, Any]) -> Report:
    rep = Report("tj")
    power = positive(need(opts, "power", "W", "dissipation in the part"), "--power",
                     allow_zero=True)
    rep.inputs["power_w"] = power
    tcase, tboard = opt(opts, "tcase", "degC"), opt(opts, "tboard", "degC")
    if tcase is not None or tboard is not None:
        if tcase is not None and tboard is not None:
            raise UsageError("BAD_VALUE", "give --tcase or --tboard, not both")
        key, ref = ("psi_jt", tcase) if tcase is not None else ("psi_jb", tboard)
        psi = need(opts, key, "C/W", f"the datasheet's {key.upper().replace('_', '-')} value")
        tj = ref + power * psi  # type: ignore[operator]
        rep.inputs[key + "_c_per_w"] = psi
        rep.inputs["tcase_c" if tcase is not None else "tboard_c"] = ref
        rep.results["tj_c"] = tj
        rep.line(f"Tj = {ref:g} C + {power:.4g} W x {psi:g} C/W ({key.upper()}) = {tj:.1f} C")
        rep.sources.append(SRC_SPRA953)
        tj_max = opt(opts, "tj_max", "degC")
        if tj_max is not None:
            rep.results["tj_margin_c"] = tj_max - tj
            rep.check("junction temperature", tj <= tj_max,
                      f"Tj {tj:.1f} C vs limit {tj_max:g} C")
        rep.summary = f"Tj {tj:.1f} C from the measured {'case' if tcase is not None else 'board'} temperature"
        return rep
    ta = need(opts, "ta", "degC", "ambient temperature around the part (inside the enclosure)")
    theta = theta_from_opts(opts, rep)
    assert theta is not None
    tj = tj_block(rep, power, opts)
    assert tj is not None
    if "theta_ja_c_per_w" in rep.inputs:
        rep.notes.append("datasheet theta_JA is measured on a JEDEC JESD51 test board; your "
                         "board's copper, layers and airflow change it (TI SPRA953D)")
        rep.sources.append(SRC_SPRA953)
    rep.summary = f"Tj {tj:.1f} C at {power:.4g} W, Ta {ta:g} C, theta {theta:.4g} C/W"
    return rep


def do_heatsink(opts: Dict[str, Any]) -> Report:
    rep = Report("heatsink")
    power = positive(need(opts, "power", "W"), "--power")
    ta = need(opts, "ta", "degC")
    tj_limit = need(opts, "tj_limit", "degC", "design junction temperature, below Tj max")
    jc = positive(need(opts, "theta_jc", "C/W", "datasheet junction-to-case value"),
                  "--theta-jc", True)
    cs = positive(need(opts, "theta_cs", "C/W", "interface material datasheet (0 if none)"),
                  "--theta-cs", True)
    rep.inputs.update({"power_w": power, "ta_c": ta, "tj_limit_c": tj_limit,
                       "theta_jc_c_per_w": jc, "theta_cs_c_per_w": cs})
    total = (tj_limit - ta) / power
    sa = heatsink_theta_sa(power, ta, tj_limit, jc, cs)
    rep.results.update({"theta_ja_allowed_c_per_w": total, "theta_sa_required_c_per_w": sa})
    rep.line(f"allowed theta_JA = ({tj_limit:g} - {ta:g}) / {power:.4g} W = {total:.3g} C/W")
    rep.line(f"heatsink theta_SA <= {total:.3g} - {jc:g} - {cs:g} = {sa:.3g} C/W")
    rep.sources.append(SRC_SLVA462)
    rep.sources.append(SRC_LM317)
    ok = rep.check("heatsink possible", sa > 0,
                   f"theta_SA {sa:.3g} C/W" + ("" if sa > 0 else
                   ": theta_JC + theta_CS alone exceed the budget; cut the loss, lower "
                   "theta_JC (other package) or use a better interface"))
    no_sink = opt(opts, "theta_ja_no_sink", "C/W")
    if no_sink is not None:
        tj_bare = junction_temp(power, ta, no_sink)
        rep.results["tj_without_heatsink_c"] = tj_bare
        rep.line(f"without a heatsink: Tj = {tj_bare:.1f} C (theta_JA {no_sink:g} C/W)")
        if tj_bare <= tj_limit:
            rep.notes.append("the part stays under the limit without a heatsink")
    rep.summary = (f"heatsink needs theta_SA <= {sa:.3g} C/W" if ok else
                   f"no heatsink can hold Tj at {tj_limit:g} C with {power:.4g} W")
    return rep


def do_resistor(opts: Dict[str, Any]) -> Report:
    rep = Report("resistor")
    p_direct = opt(opts, "power", "W")
    if p_direct is not None:
        p = positive(p_direct, "--power", True)
    else:
        r = positive(need(opts, "r", "ohm", "resistance"), "--r")
        p = resistor_power(r, opt(opts, "i", "A"), opt(opts, "v", "V"))
        rep.inputs["r_ohm"] = r
    rep.inputs["power_w"] = p
    rep.results["power_w"] = p
    rep.line(f"dissipation {si(p, 'W')}")
    rated = opt(opts, "rated_power", "W")
    if rated is not None:
        ta = need(opts, "ta", "degC", "ambient around the resistor")
        knee = need(opts, "knee", "degC", "datasheet derating knee (e.g. 70 C for a P70 rating)")
        tzero = need(opts, "t_zero", "degC", "datasheet temperature where allowed power is zero")
        allowed = resistor_allowed_power(rated, ta, knee, tzero)
        rep.inputs.update({"rated_power_w": rated, "ta_c": ta, "knee_c": knee, "t_zero_c": tzero})
        rep.results["allowed_power_w"] = allowed
        rep.results["utilisation"] = p / allowed if allowed > 0 else math.inf
        rep.line(f"allowed at {ta:g} C: {si(allowed, 'W')} (rated {si(rated, 'W')} to {knee:g} C, "
                 f"zero at {tzero:g} C)")
        rep.check("derated power", p <= allowed,
                  f"{si(p, 'W')} vs {si(allowed, 'W')} allowed"
                  + (f" ({100 * p / allowed:.0f} %)" if allowed > 0 else ""))
        frac = opts.get("design_fraction")
        if frac is not None:
            f = parse_fraction(frac, "--design-fraction")
            rep.inputs["design_fraction"] = f
            rep.check("design margin", p <= f * allowed,
                      f"{si(p, 'W')} vs {f:g} x allowed = {si(f * allowed, 'W')}", warn_only=True)
        rep.sources.append(SRC_VISHAY_R)
    else:
        rep.notes.append("give --rated-power, --ta, --knee and --t-zero from the resistor "
                         "datasheet to check the derating line")
    rep.summary = f"resistor dissipates {si(p, 'W')}"
    if "allowed_power_w" in rep.results:
        rep.summary += f" of {si(rep.results['allowed_power_w'], 'W')} allowed"
    return rep


def do_ldo(opts: Dict[str, Any]) -> Report:
    rep = Report("ldo")
    vin = need(opts, "vin", "V", "highest input voltage")
    vout = need(opts, "vout", "V")
    iout = positive(need(opts, "iout", "A"), "--iout", True)
    ignd = positive(opt(opts, "ignd", "A", 0.0) or 0.0, "--ignd", True)
    if vin < vout:
        raise UsageError("BAD_VALUE", "--vin must be at least --vout")
    if opts.get("ignd") is None:
        rep.notes.append("ground current not given (--ignd): Vin x Ignd is left out")
    p = ldo_power(vin, vout, iout, ignd)
    rep.inputs.update({"vin_v": vin, "vout_v": vout, "iout_a": iout, "ignd_a": ignd})
    rep.results["power_w"] = p
    rep.line(f"P = ({vin:g} - {vout:g}) V x {si(iout, 'A')} + {vin:g} V x {si(ignd, 'A')} "
             f"= {si(p, 'W')}")
    rep.sources.append(SRC_LM317)
    tj = tj_block(rep, p, opts)
    rep.summary = f"LDO dissipates {si(p, 'W')}" + (f", Tj {tj:.1f} C" if tj is not None else "")
    return rep


def do_conduction(opts: Dict[str, Any]) -> Report:
    rep = Report("conduction")
    i = positive(need(opts, "i", "A", "RMS on-state drain current"), "--i", True)
    rds = positive(need(opts, "rdson", "ohm", "datasheet RDS(on) at your gate voltage, 25 C"),
                   "--rdson")
    if opts.get("rdson_factor") is None:
        raise UsageError("MISSING_PARAMETER",
                         "--rdson-factor is required: the normalised RDS(on) at the hot junction "
                         "temperature from the datasheet curve (write 1 to use the 25 C value)")
    factor = positive(parse_quantity(opts["rdson_factor"], "", "--rdson-factor"), "--rdson-factor")
    duty = parse_fraction(opts["duty"], "--duty") if opts.get("duty") is not None else 1.0
    p = conduction_loss(i, rds, factor, duty)
    rep.inputs.update({"i_rms_a": i, "rdson_ohm": rds, "rdson_factor": factor, "duty": duty})
    rep.results["power_w"] = p
    rep.line(f"P = {i:.4g}^2 A x {si(rds, 'ohm')} x {factor:g} x {duty:g} = {si(p, 'W')}")
    rep.sources.append(SRC_ROHM)
    if opts.get("duty") is None:
        rep.notes.append("--duty not given: the switch is assumed on all the time")
    tj = tj_block(rep, p, opts)
    rep.summary = f"conduction loss {si(p, 'W')}" + (f", Tj {tj:.1f} C" if tj is not None else "")
    return rep


def do_derate(opts: Dict[str, Any]) -> Report:
    rep = Report("derate")
    tj_max = need(opts, "tj_max", "degC", "datasheet maximum (or your design) junction temperature")
    theta = positive(need(opts, "theta_ja", "C/W"), "--theta-ja")
    tas = opts.get("ta")
    if tas is None:
        raise UsageError("MISSING_PARAMETER", "--ta is required (repeat it for several ambients)")
    if not isinstance(tas, list):
        tas = [tas]
    rows = []
    for t in tas:
        ta = parse_quantity(t, "degC", "--ta")
        pm = max(max_power(tj_max, ta, theta), 0.0)
        rows.append({"ta_c": ta, "max_power_w": pm})
        rep.line(f"Ta {ta:g} C: P_max = ({tj_max:g} - {ta:g}) / {theta:g} = {si(pm, 'W')}")
    rep.inputs.update({"tj_max_c": tj_max, "theta_ja_c_per_w": theta})
    rep.results["rows"] = rows
    rep.results["derating_w_per_c"] = 1.0 / theta
    rep.line(f"derating factor {1000.0 / theta:.4g} mW/C above the ambient where P_max is quoted")
    rep.sources.append(SRC_SLVA462)
    rep.notes.append("theta_JA from the datasheet is a JEDEC-board value (TI SPRA953D)")
    rep.summary = "; ".join(f"{si(r['max_power_w'], 'W')} at {r['ta_c']:g} C" for r in rows)
    return rep


def do_copper(opts: Dict[str, Any]) -> Report:
    rep = Report("copper")
    preset, table = opts.get("preset"), opts.get("table")
    if (preset is None) == (table is None):
        raise UsageError("MISSING_PARAMETER", "give --table AREA:THETA,... from your datasheet's "
                                              "figure, or --preset " + "/".join(COPPER_PRESETS))
    if preset is not None:
        if preset not in COPPER_PRESETS:
            raise UsageError("BAD_VALUE", f"unknown preset {preset!r}; use one of "
                                          + ", ".join(COPPER_PRESETS))
        pts = list(COPPER_PRESETS[preset]["points"])
        rep.sources.append(COPPER_PRESETS[preset]["source"])
        rep.notes.append(COPPER_PRESETS[preset]["note"])
    else:
        pts = parse_table(table)
        rep.notes.append("table supplied by the user; quote the datasheet figure it came from")
    rep.inputs["table_mm2_c_per_w"] = pts
    area, target = opt(opts, "area", ""), opt(opts, "theta_target", "C/W")
    if (area is None) == (target is None):
        raise UsageError("MISSING_PARAMETER", "give --area (mm2) or --theta-target (C/W)")
    rep.notes.append("between table points the value is interpolated linearly in log(area) "
                     "(computed); read the original curve when close to a limit")
    if area is not None:
        th = theta_for_area(pts, area)
        rep.inputs["area_mm2"] = area
        rep.results["theta_ja_c_per_w"] = th
        rep.line(f"theta_JA at {area:g} mm2 = {th:.1f} C/W (interpolated)")
        power = opt(opts, "power", "W")
        ta = opt(opts, "ta", "degC")
        if power is not None and ta is not None:
            tj = junction_temp(power, ta, th)
            rep.results["tj_c"] = tj
            rep.line(f"Tj = {ta:g} + {power:.4g} x {th:.1f} = {tj:.1f} C")
            tj_max = opt(opts, "tj_max", "degC")
            if tj_max is not None:
                rep.check("junction temperature", tj <= tj_max, f"Tj {tj:.1f} C vs {tj_max:g} C")
        rep.summary = f"theta_JA about {th:.1f} C/W at {area:g} mm2"
    else:
        a = area_for_theta(pts, target)  # type: ignore[arg-type]
        rep.inputs["theta_target_c_per_w"] = target
        rep.results["area_mm2"] = a
        ok = rep.check("copper area", a is not None,
                       (f"about {a:.0f} mm2 reaches {target:g} C/W" if a is not None else
                        f"the table never reaches {target:g} C/W (best {pts[-1][1]:g} C/W at "
                        f"{pts[-1][0]:g} mm2): copper alone cannot do it"))
        rep.summary = (f"about {a:.0f} mm2 of copper for {target:g} C/W" if ok
                       else f"{target:g} C/W is not reachable with copper area alone")
    return rep


# =============================================================================
# CLI
# =============================================================================


def build_parser() -> Tuple[argparse.ArgumentParser, Dict[str, argparse.ArgumentParser]]:
    p = Parser(prog="thermal_calc.py",
               description="Junction temperature, heatsink theta_SA, resistor / LDO / MOSFET "
                           "dissipation, derating and theta_JA versus copper area.",
               formatter_class=argparse.RawDescriptionHelpFormatter,
               epilog=__doc__.split("\n\n", 1)[1])
    add_json_flag(p, top=True)
    sp = p.add_subparsers(dest="cmd", required=True, parser_class=Parser)
    subs: Dict[str, argparse.ArgumentParser] = {}

    s = sp.add_parser("tj", help="junction temperature from P and theta (or psi and Tcase)")
    s.add_argument("--power", help="dissipation in W")
    s.add_argument("--ta", help="ambient temperature C")
    add_theta_args(s)
    s.add_argument("--tj-max", help="junction limit C for the margin check")
    s.add_argument("--tcase", help="measured package top temperature C (use with --psi-jt)")
    s.add_argument("--psi-jt", help="datasheet psi_JT C/W")
    s.add_argument("--tboard", help="measured board temperature next to the part C (with --psi-jb)")
    s.add_argument("--psi-jb", help="datasheet psi_JB C/W")
    subs["tj"] = s

    s = sp.add_parser("heatsink", help="required heatsink theta_SA")
    s.add_argument("--power", help="dissipation in W")
    s.add_argument("--ta", help="ambient C")
    s.add_argument("--tj-limit", help="design junction temperature C")
    s.add_argument("--theta-jc", help="junction-to-case C/W")
    s.add_argument("--theta-cs", help="case-to-sink C/W (interface)")
    s.add_argument("--theta-ja-no-sink", help="optional: theta_JA without heatsink, to see if one "
                                              "is needed")
    subs["heatsink"] = s

    s = sp.add_parser("resistor", help="resistor dissipation and derating")
    s.add_argument("--r", help="resistance (ohm)")
    s.add_argument("--i", help="current through it (A, RMS)")
    s.add_argument("--v", help="voltage across it (V, RMS)")
    s.add_argument("--power", help="or the dissipation directly (W)")
    s.add_argument("--rated-power", help="datasheet rated power (W)")
    s.add_argument("--ta", help="ambient around the resistor C")
    s.add_argument("--knee", help="datasheet temperature up to which the rated power applies C")
    s.add_argument("--t-zero", help="datasheet temperature where the allowed power reaches 0 C")
    s.add_argument("--design-fraction", help="optional design limit as a fraction of the derated "
                                             "power, e.g. 0.5 or 50%%")
    subs["resistor"] = s

    s = sp.add_parser("ldo", help="LDO dissipation (and Tj)")
    s.add_argument("--vin", help="highest input voltage V")
    s.add_argument("--vout", help="output voltage V")
    s.add_argument("--iout", help="load current A")
    s.add_argument("--ignd", help="ground current at that load A (datasheet)")
    s.add_argument("--ta", help="ambient C")
    add_theta_args(s)
    s.add_argument("--tj-max", help="junction limit C")
    subs["ldo"] = s

    s = sp.add_parser("conduction", help="MOSFET conduction loss (and Tj)")
    s.add_argument("--i", help="RMS on-state current A")
    s.add_argument("--rdson", help="RDS(on) at 25 C and your Vgs (ohm)")
    s.add_argument("--rdson-factor", help="normalised RDS(on) at the hot Tj (datasheet curve)")
    s.add_argument("--duty", help="fraction of time on (default 1)")
    s.add_argument("--ta", help="ambient C")
    add_theta_args(s)
    s.add_argument("--tj-max", help="junction limit C")
    subs["conduction"] = s

    s = sp.add_parser("derate", help="largest power versus ambient")
    s.add_argument("--tj-max", help="junction limit C")
    s.add_argument("--theta-ja", help="junction-to-ambient C/W")
    s.add_argument("--ta", action="append", help="ambient C (repeat for several)")
    subs["derate"] = s

    s = sp.add_parser("copper", help="theta_JA versus copper area from published points")
    s.add_argument("--preset", help="published table: " + ", ".join(COPPER_PRESETS))
    s.add_argument("--table", help="AREA_MM2:THETA pairs from a datasheet figure, comma separated")
    s.add_argument("--area", help="copper area mm2 -> theta_JA")
    s.add_argument("--theta-target", help="theta_JA C/W -> copper area")
    s.add_argument("--power", help="optional: W for a Tj estimate")
    s.add_argument("--ta", help="optional: ambient C")
    s.add_argument("--tj-max", help="optional: junction limit C")
    subs["copper"] = s

    for s in subs.values():
        add_json_flag(s)
    return p, subs


HANDLERS: Dict[Optional[str], Callable[[Dict[str, Any]], Report]] = {
    "tj": do_tj, "heatsink": do_heatsink, "resistor": do_resistor, "ldo": do_ldo,
    "conduction": do_conduction, "derate": do_derate, "copper": do_copper,
}


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run(ACTION, build_parser, HANDLERS, argv)


if __name__ == "__main__":
    sys.exit(main())
