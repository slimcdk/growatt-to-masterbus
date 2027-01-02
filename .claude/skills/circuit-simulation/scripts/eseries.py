#!/usr/bin/env python3
"""E-series (IEC 60063) preferred values: nearest value, ranges, divider ratios.

Examples:
  eseries.py nearest 4.95k --series E96
  eseries.py list E24
  eseries.py range 1k 10k --series E12
  eseries.py ratio 0.3 --kind divider --series E24          # R2/(R1+R2) = 0.3
  eseries.py ratio 3.125 --kind ratio --series E96          # R1/R2 = 3.125
  eseries.py divider --vin 12 --vout 2.5 --series E96 --rtotal 10k:200k
  eseries.py ldo --vref 0.8 --vout 3.3 --series E96         # Vout = Vref*(1+R1/R2)
  eseries.py nearest 3.3k --json

Values: E6, E12 and E24 are the historical two-digit lists; E48, E96 and E192 are
round(10^(i/n), 3 significant digits) with one exception, 9.20 in E192 (the
formula gives 9.19). Usual tolerances: E6 20 %, E12 10 %, E24 5 % (and 2 %),
E48 2 %, E96 1 %, E192 0.5 % and tighter.

Configuration, highest priority first: --series; [eseries] series = "E24" in
boulder.toml in the current or a parent directory; environment variable
BOULDER_ESERIES; default E96.

Exit codes: 0 ok, 2 usage error.
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import sys

ACTION = "eseries"

E12_LIST = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]
E24_LIST = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
            3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]


def _computed(n: int) -> list[float]:
    vals = [round(10 ** (i / n) * 100) / 100 for i in range(n)]
    if n == 192:
        vals = [9.20 if abs(v - 9.19) < 1e-9 else v for v in vals]
    return vals


SERIES: dict[str, list[float]] = {
    "E6": E12_LIST[::2],
    "E12": E12_LIST,
    "E24": E24_LIST,
    "E48": _computed(48),
    "E96": _computed(96),
    "E192": _computed(192),
}
TOLERANCE_PCT = {"E6": 20.0, "E12": 10.0, "E24": 5.0, "E48": 2.0, "E96": 1.0, "E192": 0.5}


class UsageError(Exception):
    pass


# ----------------------------------------------------------------------------
# value parsing (shared rules with spice_run.py, kept local so this file stands alone)
# ----------------------------------------------------------------------------
_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "r": 1.0,
           "k": 1e3, "meg": 1e6, "g": 1e9}


def parse_value(text: str) -> float:
    """'4.7k', '4k7', '4R7', '1meg', '2.2M' (mega here: resistor convention), '100'."""
    import re
    s = str(text).strip().replace("Ω", "").replace("ohm", "").replace("Ohm", "")
    m = re.match(r"^([-+]?\d*)([rkmgpnuµ])(\d+)$", s, re.IGNORECASE)
    if m and (m.group(1) + m.group(3)):
        letter = m.group(2)
        scale = 1e6 if letter == "M" else _PREFIX[letter.lower()]
        return float(f"{m.group(1) or '0'}.{m.group(3)}") * scale
    m = re.match(r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(meg|[pnuµmrkKMgG])?$", s)
    if not m:
        raise UsageError(f"not a value: {text!r}")
    v = float(m.group(1))
    p = m.group(2)
    if p:
        if p == "M":
            v *= 1e6  # resistor convention; use 'm' for milli
        else:
            v *= _PREFIX[p.lower()]
    return v


def fmt(value: float, unit: str = "") -> str:
    """Resistor-style text: 4700 -> '4.7k', 1e6 -> '1M', 0.47 -> '0.47'."""
    if value == 0 or not math.isfinite(value):
        return f"{value}{unit}"
    for scale, prefix in ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"),
                          (1e-6, "u"), (1e-9, "n"), (1e-12, "p")):
        if abs(value) >= scale * 0.9999999:
            text = f"{value / scale:.4g}"
            return f"{text}{prefix}{unit}"
    return f"{value:.4g}{unit}"


# ----------------------------------------------------------------------------
# core functions
# ----------------------------------------------------------------------------
def series_values(name: str) -> list[float]:
    key = name.upper()
    if key not in SERIES:
        raise UsageError(f"unknown series {name!r}; use one of {', '.join(SERIES)}")
    return SERIES[key]


def default_series() -> str:
    try:
        from spice_run import load_project_config  # same folder
        cfg = load_project_config("eseries")
    except Exception:  # pragma: no cover - standalone copy without spice_run
        cfg = {}
    return (cfg.get("series") or os.environ.get("BOULDER_ESERIES") or "E96").upper()


def values_in_range(lo: float, hi: float, series: str) -> list[float]:
    """All series values in [lo, hi] (inclusive, relative tolerance 1e-9)."""
    if lo <= 0 or hi <= 0:
        raise UsageError("range limits must be positive")
    lo, hi = min(lo, hi), max(lo, hi)
    base = series_values(series)
    out = []
    for dec in range(math.floor(math.log10(lo)) - 1, math.floor(math.log10(hi)) + 2):
        for b in base:
            v = float(f"{b * 10 ** dec:.6g}")
            if lo * (1 - 1e-9) <= v <= hi * (1 + 1e-9):
                out.append(v)
    return sorted(set(out))


def neighbours(value: float, series: str) -> tuple[float, float]:
    """The series values just below and just above value (both equal to value when
    value is itself a series value)."""
    if value <= 0:
        raise UsageError("value must be positive")
    dec = math.floor(math.log10(value))
    cands = values_in_range(10 ** (dec - 1), 10 ** (dec + 2), series)
    i = bisect.bisect_left(cands, value)
    for j in (i - 1, i):
        if 0 <= j < len(cands) and math.isclose(cands[j], value, rel_tol=1e-9):
            return cands[j], cands[j]
    return cands[i - 1], cands[i]


def nearest(value: float, series: str) -> dict:
    """Nearest series value (on a log scale) and the error in percent."""
    lower, upper = neighbours(value, series)
    best = lower if abs(math.log(value / lower)) <= abs(math.log(upper / value)) else upper
    return {"value": value, "series": series.upper(), "nearest": best,
            "error_pct": (best - value) / value * 100.0, "lower": lower, "upper": upper,
            "tolerance_pct": TOLERANCE_PCT[series.upper()]}


def snap(value: float, series: str | None) -> float:
    """Nearest series value, or value unchanged when series is None."""
    return value if not series else nearest(value, series)["nearest"]


def ratio_search(target: float, kind: str = "divider", series: str = "E96",
                 rmin: float = 1e3, rmax: float = 1e6, rtotal: tuple[float, float] | None = None,
                 top: int = 5, tol_pct: float | None = None) -> list[dict]:
    """Find R1, R2 pairs for a target.

    kind 'divider': target = R2 / (R1 + R2)  (Vout/Vin of a divider, R2 at the bottom)
    kind 'ratio'  : target = R1 / R2
    Each result has the actual ratio, its error in percent and the worst-case
    spread of the ratio for resistor tolerance tol_pct (default: the series
    tolerance), computed at the extreme corners R1 +/- t, R2 -/+ t.
    """
    if kind not in ("divider", "ratio"):
        raise UsageError("kind must be 'divider' or 'ratio'")
    if kind == "divider" and not 0 < target < 1:
        raise UsageError("a divider ratio must be between 0 and 1")
    if target <= 0:
        raise UsageError("target must be positive")
    t = (tol_pct if tol_pct is not None else TOLERANCE_PCT[series.upper()]) / 100.0
    r1_over_r2 = (1 - target) / target if kind == "divider" else target
    results = []
    for r2 in values_in_range(rmin, rmax, series):
        ideal_r1 = r2 * r1_over_r2
        if ideal_r1 <= 0:
            continue
        for r1 in set(neighbours(ideal_r1, series)):
            if not rmin <= r1 <= rmax:
                continue
            total = r1 + r2
            if rtotal and not rtotal[0] <= total <= rtotal[1]:
                continue
            actual = r2 / total if kind == "divider" else r1 / r2
            if kind == "divider":
                lo = r2 * (1 - t) / (r2 * (1 - t) + r1 * (1 + t))
                hi = r2 * (1 + t) / (r2 * (1 + t) + r1 * (1 - t))
            else:
                lo = r1 * (1 - t) / (r2 * (1 + t))
                hi = r1 * (1 + t) / (r2 * (1 - t))
            results.append({"r1": r1, "r2": r2, "ratio": actual,
                            "error_pct": (actual - target) / target * 100.0,
                            "worst_case_min": lo, "worst_case_max": hi,
                            "worst_case_pct": max(hi - actual, actual - lo) / actual * 100.0,
                            "total": total})
    results.sort(key=lambda r: (round(abs(r["error_pct"]), 6), r["total"]))
    unique, seen = [], set()
    for r in results:
        key = (r["r1"], r["r2"])
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique[:top]


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
def _range(text: str | None) -> tuple[float, float] | None:
    if not text:
        return None
    if ":" not in text:
        raise UsageError("ranges are MIN:MAX, e.g. 10k:200k")
    a, b = text.split(":", 1)
    lo, hi = parse_value(a), parse_value(b)
    return (min(lo, hi), max(lo, hi))


def _print_pairs(pairs: list[dict], what: str) -> None:
    if not pairs:
        print("  no pair found in the given range")
    for p in pairs:
        print(f"  R1 = {fmt(p['r1']):>6}  R2 = {fmt(p['r2']):>6}  {what} = {p['ratio']:.6g}"
              f"  error {p['error_pct']:+.3f} %  worst case +/-{p['worst_case_pct']:.2f} %")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("--json", action="store_true", help="print one JSON object")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("nearest", help="nearest series value")
    p.add_argument("value")
    p.add_argument("--series")
    p = sub.add_parser("list", help="the base values of a series (one decade)")
    p.add_argument("series")
    p = sub.add_parser("range", help="series values between two limits")
    p.add_argument("lo")
    p.add_argument("hi")
    p.add_argument("--series")
    for name, help_text in (("ratio", "R1/R2 pair for a ratio"),
                            ("divider", "divider for Vin -> Vout"),
                            ("ldo", "feedback divider for Vout = Vref*(1 + R1/R2)")):
        p = sub.add_parser(name, help=help_text)
        if name == "ratio":
            p.add_argument("target", type=float)
            p.add_argument("--kind", choices=["divider", "ratio"], default="divider")
        elif name == "divider":
            p.add_argument("--vin", type=float, required=True)
            p.add_argument("--vout", type=float, required=True)
        else:
            p.add_argument("--vref", type=float, required=True)
            p.add_argument("--vout", type=float, required=True)
        p.add_argument("--series")
        p.add_argument("--rmin", default="1k", help="smallest resistor (default 1k)")
        p.add_argument("--rmax", default="1M", help="largest resistor (default 1M)")
        p.add_argument("--rtotal", help="allowed R1+R2 range, MIN:MAX")
        p.add_argument("--tol", type=float, help="resistor tolerance in %% for the worst case "
                                                 "(default: the series tolerance)")
        p.add_argument("--top", type=int, default=5)
    for global_flag in ("--json",):
        for sp in sub.choices.values():
            sp.add_argument(global_flag, action="store_true", default=argparse.SUPPRESS,
                            help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        series = (getattr(args, "series", None) or default_series()).upper()
        if args.cmd == "list":
            series = args.series.upper()
            vals = series_values(series)
            details = {"series": series, "values": vals, "tolerance_pct": TOLERANCE_PCT[series]}
            summary = f"{series}: {len(vals)} values per decade, usual tolerance {TOLERANCE_PCT[series]:g} %"
            text = "  " + ", ".join(f"{v:g}" for v in vals)
        elif args.cmd == "nearest":
            series_values(series)
            r = nearest(parse_value(args.value), series)
            details = r
            summary = (f"{fmt(r['value'])} -> {fmt(r['nearest'])} in {series} "
                       f"({r['error_pct']:+.2f} %)")
            text = f"  neighbours {fmt(r['lower'])} / {fmt(r['upper'])}"
        elif args.cmd == "range":
            vals = values_in_range(parse_value(args.lo), parse_value(args.hi), series)
            details = {"series": series, "values": vals}
            summary = f"{len(vals)} {series} values from {fmt(min(vals)) if vals else '-'} to {fmt(max(vals)) if vals else '-'}"
            text = "  " + ", ".join(fmt(v) for v in vals)
        else:
            rmin, rmax = parse_value(args.rmin), parse_value(args.rmax)
            rtotal = _range(args.rtotal)
            if args.cmd == "ratio":
                target, kind = args.target, args.kind
            elif args.cmd == "divider":
                if not 0 < args.vout < args.vin:
                    raise UsageError("need 0 < vout < vin")
                target, kind = args.vout / args.vin, "divider"
            else:
                if not 0 < args.vref < args.vout:
                    raise UsageError("need 0 < vref < vout")
                target, kind = args.vout / args.vref - 1.0, "ratio"
            pairs = ratio_search(target, kind, series, rmin, rmax, rtotal, args.top, args.tol)
            details = {"series": series, "kind": kind, "target": target, "pairs": pairs}
            if args.cmd == "divider":
                for pr in pairs:
                    pr["vout"] = args.vin * pr["ratio"]
                    pr["vout_min"] = args.vin * pr["worst_case_min"]
                    pr["vout_max"] = args.vin * pr["worst_case_max"]
            if args.cmd == "ldo":
                for pr in pairs:
                    pr["vout"] = args.vref * (1 + pr["ratio"])
                    pr["vout_min"] = args.vref * (1 + pr["worst_case_min"])
                    pr["vout_max"] = args.vref * (1 + pr["worst_case_max"])
            best = pairs[0] if pairs else None
            summary = (f"best {series} pair R1={fmt(best['r1'])} R2={fmt(best['r2'])}, "
                       f"error {best['error_pct']:+.3f} %" if best else "no pair found")
            text = None
        if args.json:
            print(json.dumps({"status": "ok", "action": f"{ACTION} {args.cmd}", "summary": summary,
                              "details": details, "error": None}, indent=2))
        else:
            print(summary)
            if text:
                print(text)
            elif args.cmd in ("ratio", "divider", "ldo"):
                _print_pairs(details["pairs"], "ratio" if kind == "ratio" else "R2/(R1+R2)")
                for pr in details["pairs"][:1]:
                    if "vout" in pr:
                        print(f"  Vout with the best pair: {pr['vout']:.5g} V, resistor worst case "
                              f"{pr['vout_min']:.5g} to {pr['vout_max']:.5g} V "
                              "(add the reference / input tolerance on top)")
        return 0
    except UsageError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"status": "error", "action": f"{ACTION} {args.cmd}",
                              "summary": str(exc), "details": {},
                              "error": {"code": "USAGE", "message": str(exc)}}, indent=2))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
