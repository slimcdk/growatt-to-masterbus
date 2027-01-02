#!/usr/bin/env python3
"""LED series resistor: E-series pick, current spread, resistor power, GPIO drive check.

Formula (Ohm's law, Kirchhoff's voltage law)
  R = (Vsupply - Vdrive - n x Vf) / I
  Vdrive is the voltage lost in the driver: VDD - VOH (or VOL) of a GPIO at that
  current, or VCE(sat) / I x RDS(on) of a transistor. Take it from the datasheet's
  output-voltage table; with --v-drive left out it is 0 V, which over-estimates the
  current (safe for the pin check, optimistic for brightness).
  n is the number of LEDs in series (--count).

Current spread (computed): the highest current uses the highest supply, the lowest
forward voltage and the resistor at -tolerance; the lowest current uses the lowest
supply, the highest forward voltage and the resistor at +tolerance. LED datasheets
usually give Vf typ and max only; without --vf-min the high end uses the typical
value and says so. Vf is specified at the datasheet test current (often 20 mA): at
lower currents the real Vf is lower and the current a little higher (read the
IF-VF curve).

Power: P(R) = (headroom)^2 / R at the high-current corner. With --p-rating the tool
fails above the rating and warns above half of it (common practice derating).

Checks (all limits are yours to supply, from the datasheets)
  --pin-limit    GPIO current limit per pin (use the recommended operating value,
                 not the absolute maximum)
  --total-limit with --pins: total current of all pins driving such LEDs
  --if-max       LED maximum DC forward current

Values accept SI prefixes and units: 3.3V, 5m or 5mA, 270, 1k, 0.25W.

Examples
  led_calc.py --vsupply 3.3 --vf 1.95 --vf-max 2.5 --current 5m
  led_calc.py --vsupply 5 --vsupply-tol 5 --vf 3.3 --vf-max 4.1 --current 5m --pin-limit 8m
  led_calc.py --vsupply 12 --vf 1.95 --vf-max 2.5 --count 3 --current 10m --p-rating 0.1
  (1.95 / 2.5 V and 3.3 / 4.1 V are the Kingbright APT2012SURCK red and APT2012ZGCK
  green Vf typ / max at 20 mA; use the values of your LED)

Configuration precedence: command-line flag > [led_calc] section of boulder.toml
(current directory or a parent) > built-in default. Keys are the long option names with
underscores (series, tol, pick, pin_limit, ...). Built-in defaults: E24, the series
tolerance, pick "up" (next value at or above the ideal, so the typical current does not
exceed the target), one LED, Vdrive 0 V. Supply, Vf and current are never assumed.

Exit codes: 0 ok or warn, 1 a check failed (no headroom, pin or LED limit exceeded,
resistor overloaded), 2 usage error.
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

ACTION = "led_calc"
DEFAULTS: Dict[str, Any] = {"series": "E24", "pick": "up", "count": 1, "v_drive": 0.0}


class UsageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


_UNIT = re.compile(r"(?:ohms?|Ohms?|Ω|V|A|W)$")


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


# ------------------------------------------------------------------ calculation


def pick_resistor(r_ideal: float, series: str, mode: str) -> float:
    lo, hi = eseries.neighbours(r_ideal, series)
    if mode == "up":
        return hi
    if mode == "down":
        return lo
    return eseries.nearest(r_ideal, series)["nearest"]


def led_current(vs: float, vdrive: float, n: int, vf: float, r: float) -> float:
    return max(0.0, (vs - vdrive - n * vf) / r)


def calculate(o: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any], List[str]]:
    for k in ("vsupply", "vf", "current"):
        if o.get(k) is None:
            raise UsageError("MISSING_PARAMETER", "give --vsupply, --vf (LED forward voltage at "
                             "its test current, datasheet) and --current (target LED current)")
    vs = pos(o["vsupply"], "--vsupply")
    vf = pos(o["vf"], "--vf")
    i_t = pos(o["current"], "--current")
    n = int(o["count"])
    if n < 1:
        raise UsageError("BAD_VALUE", "--count must be 1 or more")
    vdrive = num(o["v_drive"], "--v-drive")
    if vdrive < 0:
        raise UsageError("BAD_VALUE", "--v-drive cannot be negative")
    vf_min = pos(o["vf_min"], "--vf-min") if o.get("vf_min") is not None else None
    vf_max = pos(o["vf_max"], "--vf-max") if o.get("vf_max") is not None else None
    if vf_min is not None and vf_min > vf or vf_max is not None and vf_max < vf:
        raise UsageError("BAD_VALUE", "need vf-min <= vf <= vf-max")
    if o.get("vsupply_min") is not None or o.get("vsupply_max") is not None:
        vs_min = num(o.get("vsupply_min") or vs, "--vsupply-min")
        vs_max = num(o.get("vsupply_max") or vs, "--vsupply-max")
    elif o.get("vsupply_tol") is not None:
        t = float(o["vsupply_tol"]) / 100
        vs_min, vs_max = vs * (1 - t), vs * (1 + t)
    else:
        vs_min = vs_max = vs
    series = str(o["series"]).upper()
    if series not in eseries.SERIES:
        raise UsageError("BAD_VALUE", f"unknown series {series!r}")
    tol = float(o["tol"]) if o.get("tol") is not None else eseries.TOLERANCE_PCT[series]
    mode = str(o["pick"])
    if mode not in ("up", "nearest", "down"):
        raise UsageError("BAD_VALUE", "--pick must be up, nearest or down")

    checks: List[Dict[str, str]] = []
    lines: List[str] = []
    notes: List[str] = []
    head = vs - vdrive - n * vf
    details: Dict[str, Any] = {"vsupply": [vs_min, vs, vs_max], "vf": [vf_min, vf, vf_max],
                               "count": n, "v_drive": vdrive, "target_current": i_t,
                               "series": series, "tolerance_pct": tol}
    if head <= 0:
        checks.append({"name": "headroom", "status": "fail",
                       "message": f"{n} x Vf {vf:g} V + Vdrive {vdrive:g} V >= supply {vs:g} V: no "
                                  "headroom for a resistor (fewer LEDs in series, a higher supply "
                                  "or a constant-current driver)"})
        details["checks"] = checks
        return "fail", checks[0]["message"], details, [f"FAIL headroom: {checks[0]['message']}"]

    r_ideal = head / i_t
    r = pick_resistor(r_ideal, series, mode)
    t = tol / 100
    i_typ = led_current(vs, vdrive, n, vf, r)
    hi_vf = vf_min if vf_min is not None else vf
    lo_vf = vf_max if vf_max is not None else vf
    i_max = led_current(vs_max, vdrive, n, hi_vf, r * (1 - t))
    i_min = led_current(vs_min, vdrive, n, lo_vf, r * (1 + t))
    p_r = (vs_max - vdrive - n * hi_vf) ** 2 / (r * (1 - t))
    p_led = n * vf * i_typ
    if vf_min is None:
        notes.append("no --vf-min: the high-current corner uses Vf typ, the real maximum is higher")
    if vf_max is None:
        notes.append("no --vf-max: the low-current corner uses Vf typ")
    if vdrive == 0:
        notes.append("Vdrive 0 V assumed: give --v-drive from the GPIO VOH/VOL table for a "
                     "tighter estimate")
    details.update({"r_ideal": r_ideal, "r": r, "current_typ": i_typ, "current_min": i_min,
                    "current_max": i_max, "p_resistor_max": p_r, "p_led_typ": p_led,
                    "headroom_v": head})
    lines.append(f"R ideal {eseries.fmt(r_ideal)} Ohm -> {series} {eseries.fmt(r)} Ohm (pick {mode}); "
                 f"I typ {i_typ * 1e3:.3g} mA, range {i_min * 1e3:.3g}..{i_max * 1e3:.3g} mA")
    lines.append(f"resistor power up to {p_r * 1e3:.3g} mW; LED power {p_led * 1e3:.3g} mW typ; "
                 f"headroom {head:.3g} V ({head / vs * 100:.0f} % of the supply)")

    if i_min <= 0:
        checks.append({"name": "light", "status": "warn",
                       "message": "at the lowest supply and highest Vf the LED gets no current"})
    if o.get("pin_limit") is not None:
        lim = pos(o["pin_limit"], "--pin-limit")
        st = "ok" if i_max <= lim else "fail"
        checks.append({"name": "pin", "status": st,
                       "message": f"worst-case {i_max * 1e3:.3g} mA vs pin limit {lim * 1e3:g} mA"
                                  + ("" if st == "ok" else ": raise R or drive through a transistor")})
    if o.get("total_limit") is not None:
        pins = int(o.get("pins") or 1)
        lim = pos(o["total_limit"], "--total-limit")
        tot = pins * i_max
        st = "ok" if tot <= lim else "fail"
        checks.append({"name": "total", "status": st,
                       "message": f"{pins} pins x {i_max * 1e3:.3g} mA = {tot * 1e3:.3g} mA vs total "
                                  f"limit {lim * 1e3:g} mA"})
    if o.get("if_max") is not None:
        lim = pos(o["if_max"], "--if-max")
        st = "ok" if i_max <= lim else "fail"
        checks.append({"name": "led_max", "status": st,
                       "message": f"worst-case {i_max * 1e3:.3g} mA vs LED max {lim * 1e3:g} mA"})
    if o.get("p_rating") is not None:
        pr = pos(o["p_rating"], "--p-rating")
        st = "fail" if p_r > pr else ("warn" if p_r > pr / 2 else "ok")
        checks.append({"name": "resistor_power", "status": st,
                       "message": f"{p_r * 1e3:.3g} mW in a {pr * 1e3:g} mW resistor"
                                  + (" (keep below half the rating, common practice)"
                                     if st == "warn" else "")})
    details["checks"] = checks
    details["notes"] = notes
    for c in checks:
        lines.append(f"{c['status'].upper():>4} {c['name']}: {c['message']}")
    status = ("fail" if any(c["status"] == "fail" for c in checks) else
              "warn" if any(c["status"] == "warn" for c in checks) else "ok")
    summary = (f"{eseries.fmt(r)} Ohm: {i_typ * 1e3:.3g} mA typ "
               f"({i_min * 1e3:.3g}..{i_max * 1e3:.3g} mA), resistor up to {p_r * 1e3:.3g} mW")
    bad = [c["name"] for c in checks if c["status"] == "fail"]
    if bad:
        summary += "; failed: " + ", ".join(bad)
    return status, summary, details, lines + [f"note: {x}" for x in notes]


KEYS = ["vsupply", "vsupply_tol", "vsupply_min", "vsupply_max", "vf", "vf_min", "vf_max",
        "current", "count", "v_drive", "series", "tol", "pick", "pin_limit", "pins",
        "total_limit", "if_max", "p_rating"]


def build_parser() -> argparse.ArgumentParser:
    doc = __doc__ or ""
    p = argparse.ArgumentParser(description=doc.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=doc.split("\n\n", 1)[1])
    p.add_argument("--vsupply", help="supply voltage at the top of the LED string")
    p.add_argument("--vsupply-tol", type=float, help="supply tolerance in %%")
    p.add_argument("--vsupply-min", help="lowest supply (instead of --vsupply-tol)")
    p.add_argument("--vsupply-max", help="highest supply")
    p.add_argument("--vf", help="LED forward voltage (typ) at the datasheet test current")
    p.add_argument("--vf-min", help="LED forward voltage minimum, if the datasheet gives one")
    p.add_argument("--vf-max", help="LED forward voltage maximum")
    p.add_argument("--current", help="target LED current, e.g. 5m")
    p.add_argument("--count", type=int, help="LEDs in series (default 1)")
    p.add_argument("--v-drive", help="voltage lost in the GPIO or transistor (default 0)")
    p.add_argument("--series", help="resistor E-series (default E24)")
    p.add_argument("--tol", type=float, help="resistor tolerance %% (default: series tolerance)")
    p.add_argument("--pick", choices=["up", "nearest", "down"], help="E-series rounding (default up)")
    p.add_argument("--pin-limit", help="GPIO current limit per pin, from the MCU datasheet")
    p.add_argument("--pins", type=int, help="number of pins driving LEDs like this one")
    p.add_argument("--total-limit", help="total GPIO current limit for --pins")
    p.add_argument("--if-max", help="LED maximum DC forward current")
    p.add_argument("--p-rating", help="resistor power rating, e.g. 0.1 or 100m")
    p.add_argument("--json", action="store_true", help="print one JSON object")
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
        for key in KEYS:
            cli = getattr(args, key, None)
            if cli is not None:
                opts[key] = cli
            elif key in file_vals:
                opts[key] = file_vals[key]
                used.append(key)
            else:
                opts[key] = DEFAULTS.get(key)
        status, summary, details, lines = calculate(opts)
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
