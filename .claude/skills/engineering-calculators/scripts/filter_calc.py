#!/usr/bin/env python3
"""Filter calculator: passive RC and RLC, unity-gain Sallen-Key and MFB active stages.

Each mode works in both directions: give component values to get f0, Q and gain, or
give a target (f0 and Q, or a response and order) to get E-series values and the
error that the preferred values leave.

Modes and wiring (names follow TI SLOA024 / SLOA049 so the formulas can be checked)
  rc   --type lp: R in series (after the source resistance --rs), C to ground, load
       --rl across C.  --type hp: C in series, R to ground, --rl across R.
       fc = 1 / (2 pi tau); lp tau = C x ((Rs + R) || RL); hp tau = C x (Rs + R || RL).
  rlc  low-pass: R (source, inductor DCR) and L in series, C to ground, load --rl
       across C. w0^2 = (R + RL) / (L C RL); Q = sqrt(L C RL (R + RL)) / (L + R RL C);
       with no load Q = sqrt(L/C) / R, with R = 0 Q = RL sqrt(C/L).
  sk   unity-gain Sallen-Key (output tied to the inverting input).
       --type lp: R1 from the input to node X, R2 from X to the + input, C1 from the
       + input to ground, C2 from X to the output.
         f0 = 1 / (2 pi sqrt(R1 R2 C1 C2)), Q = sqrt(R1 R2 C1 C2) / (C1 (R1 + R2))
       --type hp: C1 from the input to node X, C2 from X to the + input, R1 from the
       + input to ground, R2 from X to the output.
         f0 = 1 / (2 pi sqrt(R1 R2 C1 C2)), Q = sqrt(R1 R2 C1 C2) / (R2 (C1 + C2))
       (TI SLOA024B, sections 3 and 4, K = 1)
  mfb  multiple-feedback low-pass (inverting): R1 from the input to node X, R2 from
       X to the output, R3 from X to the inverting input, C1 from the inverting input
       to the output, C2 from X to ground, + input to the bias (ground or mid-rail).
         gain = -R2/R1, f0 = 1 / (2 pi sqrt(R2 R3 C1 C2)),
         Q = sqrt(R2 R3 C1 C2) / (C1 (R2 + R3 + R2 R3 / R1))   (TI SLOA049D, section 7)
  design  Butterworth, Bessel, 1 dB or 3 dB Chebyshev of order 2..6, low- or high-
       pass, built from the (FSF, Q) tables of TI SLOA049D Tables 9-1..9-4: each
       second-order stage gets f0 = FSF x fc (high-pass: fc / FSF, the low-pass to
       high-pass transform keeps Q) and odd orders add an RC section. The report gives
       the computed -3 dB frequency of the table itself and of the realised values;
       --normalise-3db rescales the table so the ideal -3 dB point is exactly fc (the
       4th-order Bessel row of SLOA049D puts it at 0.992 x fc, computed).
  table  print the SLOA049D (FSF, Q) values for a response and order.

Design search: capacitors from --c-series inside --c-range, resistors from --series
inside --r-range. For each capacitor pair the ideal resistors are solved
(SLOA049 ratio forms R1 = mR, C2 = nC; unity-gain Sallen-Key low-pass needs
C2/C1 >= 4 Q^2, MFB needs C2/C1 >= 4 Q^2 (1 + |gain|)), snapped to the series and the
realised f0 and Q recomputed. Results are ranked by the larger of the two errors in
0.2 % steps, then by resistors near the middle of --r-range, then by less capacitance.

Checks
  --gbw  op-amp gain-bandwidth product. ADI MT-220 asks for open-loop gain at least
         20 dB above the stage response at f0, which is |gain| x Q; with a single-pole
         op-amp that means GBW >= 10 x |gain| x Q x f0 (computed). Below it: warn.
  --tol-r / --tol-c  corner analysis of f0 and Q over the component tolerances (all
         2^n corners). Capacitor tolerance and MLCC DC-bias loss usually dominate.
  --f    gain in dB at a frequency (for example the ADC Nyquist frequency).

Values accept SI prefixes and units: 10k, 4k7, 22n, 4.7uF, 1kHz, 8MHz (M = mega,
m = milli).

Examples
  filter_calc.py rc --type lp --r 10k --c 100n
  filter_calc.py rc --type lp --fc 1k --series E24 --c-series E6
  filter_calc.py rlc --l 10u --c 22u --r 0.05 --rl 4
  filter_calc.py sk --type lp --r1 10k --r2 10k --c1 220n --c2 470n
  filter_calc.py sk --type lp --f0 1k --q 0.7071 --c-series E12 --gbw 1M
  filter_calc.py mfb --f0 1k --q 0.7071 --gain 1
  filter_calc.py design --type lp --response butterworth --order 4 --fc 1k --f 10k
  filter_calc.py design --type hp --response bessel --order 3 --fc 50 --tol-c 5
  filter_calc.py table --response cheby1 --order 4

Configuration precedence: command-line flag > [filter_calc] section of boulder.toml
(current directory or a parent) > built-in default. Keys are the long option names
with underscores (series, c_series, l_series, r_range, c_range, top, gbw, tol_r,
tol_c). Built-in defaults: resistors E96 in 1k..100k (common practice), capacitors
and inductors E12 in 10p..10u, 5 results. Targets and component values are never
assumed.

Exit codes: 0 ok or warn, 1 a check failed (no realisable values), 2 usage error.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "circuit-simulation", "scripts"))
import eseries  # noqa: E402

ACTION = "filter_calc"
TWO_PI = 2 * math.pi
DEFAULTS: Dict[str, Any] = {"series": "E96", "c_series": "E12", "l_series": "E12",
                            "r_range": "1k:100k", "c_range": "10p:10u", "top": 5}

# TI SLOA049D Tables 9-1..9-4: per stage (FSF, Q); Q None marks a first-order section.
TABLES: Dict[str, Dict[int, List[Tuple[float, Optional[float]]]]] = {
    "butterworth": {
        2: [(1.0, 0.7071)],
        3: [(1.0, 1.0), (1.0, None)],
        4: [(1.0, 0.5412), (1.0, 1.3065)],
        5: [(1.0, 0.6180), (1.0, 1.6181), (1.0, None)],
        6: [(1.0, 0.5177), (1.0, 0.7071), (1.0, 1.9320)],
    },
    "bessel": {
        2: [(1.2736, 0.5773)],
        3: [(1.4524, 0.6910), (1.3270, None)],
        4: [(1.4192, 0.5219), (1.5912, 0.8055)],
        5: [(1.5611, 0.5635), (1.7607, 0.9165), (1.5069, None)],
        6: [(1.6060, 0.5103), (1.6913, 0.6112), (1.9071, 1.0234)],
    },
    "cheby1": {
        2: [(1.0500, 0.9565)],
        3: [(0.9971, 2.0176), (0.4942, None)],
        4: [(0.5286, 0.7845), (0.9932, 3.5600)],
        5: [(0.6552, 1.3988), (0.9941, 5.5538), (0.2895, None)],
        6: [(0.3532, 0.7608), (0.7468, 2.1977), (0.9953, 8.0012)],
    },
    "cheby3": {
        2: [(0.8414, 1.3049)],
        3: [(0.9160, 3.0678), (0.2986, None)],
        4: [(0.4426, 1.0765), (0.9503, 5.5770)],
        5: [(0.6140, 2.1380), (0.9675, 8.8111), (0.1775, None)],
        6: [(0.2980, 1.0441), (0.7224, 3.4597), (0.9771, 12.7899)],
    },
}
RESPONSE_NAMES = {"butterworth": "Butterworth", "bessel": "Bessel",
                  "cheby1": "1 dB Chebyshev", "cheby3": "3 dB Chebyshev"}
MFB_Q_LIMIT = 20.0          # ADI MT-220: MFB is used for low-Q (< 20) sections


class UsageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ------------------------------------------------------------------ values and config

_UNIT = re.compile(r"(?:Hz|hz|ohms?|Ohms?|Ω|F|H|V|A|W|s)$")


def num(value: Any, what: str = "value") -> float:
    """'4.7k', '100n', '16pF', '1kHz', '10uH', 2.5 -> float in SI units."""
    if isinstance(value, bool):
        raise UsageError("BAD_VALUE", f"{what}: not a number: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    text = _UNIT.sub("", str(value).strip().replace(" ", ""))
    try:
        if re.match(r"^[-+]?[\d.]+f$", text):
            return float(text[:-1]) * 1e-15
        return float(eseries.parse_value(text))
    except (eseries.UsageError, ValueError):
        raise UsageError("BAD_VALUE", f"{what}: cannot read {value!r}") from None


def pos(value: Any, what: str) -> float:
    v = num(value, what)
    if v <= 0:
        raise UsageError("BAD_VALUE", f"{what} must be positive")
    return v


def num_range(text: Any, what: str) -> Tuple[float, float]:
    if ":" not in str(text):
        raise UsageError("BAD_VALUE", f"{what}: use MIN:MAX, e.g. 1k:100k")
    x, y = str(text).split(":", 1)
    a, b = pos(x, what), pos(y, what)
    return min(a, b), max(a, b)


def series_name(text: Any) -> str:
    s = str(text).upper()
    if s not in eseries.SERIES:
        raise UsageError("BAD_VALUE", f"unknown series {text!r}; use {', '.join(eseries.SERIES)}")
    return s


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
    opts: Dict[str, Any] = {}
    used = []
    for key in keys:
        cli = getattr(args, key, None)
        if cli is not None:
            opts[key] = cli
        elif key in file_vals:
            opts[key] = file_vals[key]
            used.append(key)
        else:
            opts[key] = DEFAULTS.get(key)
    return opts, ([f"from {path} [{ACTION}]: {', '.join(used)}"] if used else [])


# ------------------------------------------------------------------ analysis


def par(a: float, b: float) -> float:
    if math.isinf(a):
        return b
    if math.isinf(b):
        return a
    return a * b / (a + b)


def rc_analyse(kind: str, r: float, c: float, rs: float = 0.0, rl: float = math.inf) -> Dict[str, Any]:
    if kind == "lp":
        tau = c * par(rs + r, rl)
        k = 1.0 if math.isinf(rl) else rl / (rs + r + rl)
    else:
        rp = par(r, rl)
        tau = c * (rs + rp)
        k = rp / (rs + rp)
    return {"kind": kind + "1", "f0": 1.0 / (TWO_PI * tau), "tau": tau, "k": k, "q": None}


def rlc_analyse(l: float, c: float, r: float = 0.0, rl: float = math.inf) -> Dict[str, Any]:
    if math.isinf(rl):
        if r <= 0:
            raise UsageError("BAD_VALUE", "an RLC with R = 0 and no load has no damping (Q infinite)")
        w0 = 1.0 / math.sqrt(l * c)
        q = math.sqrt(l / c) / r
        k = 1.0
    else:
        w0 = math.sqrt((r + rl) / (l * c * rl))
        q = math.sqrt(l * c * rl * (r + rl)) / (l + r * rl * c)
        k = rl / (r + rl)
    return {"kind": "lp2", "f0": w0 / TWO_PI, "q": q, "k": k, "z0": math.sqrt(l / c),
            "zeta": 1 / (2 * q)}


def sk_lp(r1: float, r2: float, c1: float, c2: float) -> Dict[str, Any]:
    p = r1 * r2 * c1 * c2
    return {"kind": "lp2", "f0": 1 / (TWO_PI * math.sqrt(p)),
            "q": math.sqrt(p) / (c1 * (r1 + r2)), "k": 1.0}


def sk_hp(r1: float, r2: float, c1: float, c2: float) -> Dict[str, Any]:
    p = r1 * r2 * c1 * c2
    return {"kind": "hp2", "f0": 1 / (TWO_PI * math.sqrt(p)),
            "q": math.sqrt(p) / (r2 * (c1 + c2)), "k": 1.0}


def mfb_lp(r1: float, r2: float, r3: float, c1: float, c2: float) -> Dict[str, Any]:
    p = r2 * r3 * c1 * c2
    return {"kind": "lp2", "f0": 1 / (TWO_PI * math.sqrt(p)),
            "q": math.sqrt(p) / (c1 * (r2 + r3 + r2 * r3 / r1)), "k": -r2 / r1}


def stage_h(st: Dict[str, Any], f: float) -> complex:
    x = f / st["f0"]
    k = st.get("k", 1.0)
    if st["kind"] == "lp1":
        return k / complex(1, x)
    if st["kind"] == "hp1":
        return k * complex(0, x) / complex(1, x)
    den = complex(1 - x * x, x / st["q"])
    return k / den if st["kind"] == "lp2" else k * (-x * x) / den


def response(stages: List[Dict[str, Any]], f: float, normalise: bool = True) -> complex:
    h = complex(1, 0)
    for st in stages:
        h *= stage_h(st, f)
    if normalise:
        g = 1.0
        for st in stages:
            g *= abs(st.get("k", 1.0))
        h /= g
    return h


def db(x: complex) -> float:
    return 20 * math.log10(max(abs(x), 1e-300))


def f_minus3db(stages: List[Dict[str, Any]], highpass: bool, f_ref: float) -> Optional[float]:
    """Frequency where the normalised response first crosses -3.01 dB, scanning from
    the passband (log bisection after a coarse scan)."""
    target = -10 * math.log10(2)
    fs = [f_ref * 10 ** (i / 200) for i in range(-600, 601)]
    if highpass:
        fs = fs[::-1]
    prev = fs[0]
    for f in fs[1:]:
        if db(response(stages, f)) < target:
            lo, hi = prev, f
            for _ in range(60):
                mid = math.sqrt(lo * hi)
                if db(response(stages, mid)) < target:
                    hi = mid
                else:
                    lo = mid
            return math.sqrt(lo * hi)
        prev = f
    return None


def corners(fn, values: List[float], tols: List[float]) -> Dict[str, float]:
    f0s, qs = [], []
    for signs in itertools.product((-1, 1), repeat=len(values)):
        vals = [v * (1 + s * t) for v, s, t in zip(values, signs, tols)]
        st = fn(*vals)
        f0s.append(st["f0"])
        if st.get("q") is not None:
            qs.append(st["q"])
    out = {"f0_min": min(f0s), "f0_max": max(f0s)}
    if qs:
        out.update({"q_min": min(qs), "q_max": max(qs)})
    return out


def gbw_needed(st: Dict[str, Any]) -> float:
    """ADI MT-220 rule (open-loop gain 20 dB above |gain| x Q at f0), single-pole op-amp."""
    return 10.0 * abs(st.get("k", 1.0)) * max(st.get("q") or 0.0, 0.0) * st["f0"]


# ------------------------------------------------------------------ design search


class Ctx:
    def __init__(self, o: Dict[str, Any]):
        self.rser = series_name(o["series"])
        self.cser = series_name(o["c_series"])
        self.lser = series_name(o.get("l_series") or "E12")
        self.rmin, self.rmax = num_range(o["r_range"], "--r-range")
        self.cmin, self.cmax = num_range(o["c_range"], "--c-range")
        self.top = int(o["top"])
        self.caps = eseries.values_in_range(self.cmin, self.cmax, self.cser)
        self.rmid = math.sqrt(self.rmin * self.rmax)

    def rsnap(self, r: float) -> List[float]:
        if not (self.rmin / 1.2 <= r <= self.rmax * 1.2):
            return []
        return [v for v in set(eseries.neighbours(r, self.rser)) if self.rmin <= v <= self.rmax]


def _score(st: Dict[str, Any], f0: float, q: Optional[float]) -> Tuple[float, float, float]:
    ef = (st["f0"] - f0) / f0 * 100
    eq = 0.0 if q is None else (st["q"] - q) / q * 100
    return ef, eq, max(abs(ef), abs(eq))


def _rank(res: List[Dict[str, Any]], ctx: Ctx) -> List[Dict[str, Any]]:
    def key(r):
        rs = [v for k, v in r["values"].items() if k.startswith("r")]
        cs = [v for k, v in r["values"].items() if k.startswith("c")]
        spread = sum(abs(math.log10(v / ctx.rmid)) for v in rs)
        # errors below 0.2 % are finer than any resistor tolerance: bucket them, then
        # prefer resistors near the middle of the range and less total capacitance
        return (math.floor(r["error_pct"] / 0.2), round(spread, 2), sum(cs))
    res.sort(key=key)
    out, seen = [], set()
    for r in res:
        v = dict(r["values"])
        if r.get("symmetric_r"):          # R1 and R2 swap without changing f0 or Q
            v["r1"], v["r2"] = sorted((v["r1"], v["r2"]))
        if r.get("symmetric_c"):          # C1 and C2 swap without changing f0 or Q
            v["c1"], v["c2"] = sorted((v["c1"], v["c2"]))
        sig = tuple(sorted(v.items()))
        if sig not in seen:
            seen.add(sig)
            out.append(r)
    return out[:ctx.top]


def _result(values: Dict[str, float], st: Dict[str, Any], f0: float, q: Optional[float]) -> Dict[str, Any]:
    ef, eq, e = _score(st, f0, q)
    return {"values": values, "f0": st["f0"], "q": st.get("q"), "k": st.get("k", 1.0),
            "f0_error_pct": ef, "q_error_pct": eq, "error_pct": e, "stage": st}


def design_rc(kind: str, fc: float, ctx: Ctx, rs: float = 0.0, rl: float = math.inf) -> List[Dict[str, Any]]:
    res = []
    for c in ctx.caps:
        rp = 1 / (TWO_PI * fc * c)
        if kind == "lp":
            if not math.isinf(rl):
                if rp >= rl:
                    continue
                rp = 1 / (1 / rp - 1 / rl)
            r = rp - rs
        else:
            rx = rp - rs
            if rx <= 0:
                continue
            if not math.isinf(rl):
                if rx >= rl:
                    continue
                rx = 1 / (1 / rx - 1 / rl)
            r = rx
        if r <= 0:
            continue
        for rv in ctx.rsnap(r):
            st = rc_analyse(kind, rv, c, rs, rl)
            res.append(_result({"r": rv, "c": c}, st, fc, None))
    return _rank(res, ctx)


def design_sk_lp(f0: float, q: float, ctx: Ctx) -> List[Dict[str, Any]]:
    res = []
    q2 = q * q
    for c1 in ctx.caps:
        for c2 in ctx.caps:
            n = c2 / c1
            if n < 4 * q2 * (1 - 1e-9):
                continue
            disc = max((n - 2 * q2) ** 2 - 4 * q2 * q2, 0.0)
            for m in {((n - 2 * q2) + s * math.sqrt(disc)) / (2 * q2) for s in (1, -1)}:
                if m <= 0:
                    continue
                r = 1 / (TWO_PI * f0 * c1 * math.sqrt(m * n))
                for r1 in ctx.rsnap(m * r):
                    for r2 in ctx.rsnap(r):
                        st = sk_lp(r1, r2, c1, c2)
                        item = _result({"r1": r1, "r2": r2, "c1": c1, "c2": c2}, st, f0, q)
                        item["symmetric_r"] = True
                        res.append(item)
    return _rank(res, ctx)


def design_sk_hp(f0: float, q: float, ctx: Ctx) -> List[Dict[str, Any]]:
    res = []
    for c1 in ctx.caps:
        for c2 in ctx.caps:
            n = c2 / c1
            if not 0.1 <= n <= 10:
                continue
            m = q * q * (n + 1) ** 2 / n
            r = 1 / (TWO_PI * f0 * c1 * math.sqrt(m * n))
            for r1 in ctx.rsnap(m * r):
                for r2 in ctx.rsnap(r):
                    st = sk_hp(r1, r2, c1, c2)
                    item = _result({"r1": r1, "r2": r2, "c1": c1, "c2": c2}, st, f0, q)
                    item["symmetric_c"] = True
                    res.append(item)
    return _rank(res, ctx)


def design_mfb(f0: float, q: float, gain: float, ctx: Ctx) -> List[Dict[str, Any]]:
    res = []
    g1 = 1 + gain
    for c1 in ctx.caps:
        for c2 in ctx.caps:
            n = c2 / c1
            need = 4 * q * q * g1
            if n < need * (1 - 1e-9):
                continue
            disc = math.sqrt(max(n - need, 0.0))
            for x in {(math.sqrt(n) + s * disc) / (2 * q * g1) for s in (1, -1)}:
                if x <= 0:
                    continue
                m = x * x
                r = 1 / (TWO_PI * f0 * c1 * math.sqrt(m * n))
                for r2 in ctx.rsnap(r):
                    for r3 in ctx.rsnap(m * r):
                        for r1 in ctx.rsnap(r2 / gain):
                            st = mfb_lp(r1, r2, r3, c1, c2)
                            ef, eq, e = _score(st, f0, q)
                            eg = abs(abs(st["k"]) - gain) / gain * 100
                            item = _result({"r1": r1, "r2": r2, "r3": r3, "c1": c1, "c2": c2},
                                           st, f0, q)
                            item["gain_error_pct"] = eg
                            item["error_pct"] = max(e, eg)
                            res.append(item)
    return _rank(res, ctx)


def design_rlc(f0: float, q: float, r: float, rl: float, ctx: Ctx) -> List[Dict[str, Any]]:
    w0 = TWO_PI * f0
    if math.isinf(rl):
        if r <= 0:
            raise UsageError("MISSING_PARAMETER", "rlc design needs the damping: --r (series "
                             "resistance incl. inductor DCR) and/or --rl (load)")
        us = [q * r]
        kappa = 1.0
    else:
        s = r + rl
        disc = s * s - 4 * q * q * r * s
        if disc < 0:
            raise UsageError("NO_SOLUTION", f"Q {q:g} is not reachable with R {r:g} and RL {rl:g}: "
                             "series resistance damps too much")
        us = sorted(u for u in {(s + d * math.sqrt(disc)) / (2 * q) for d in (1, -1)} if u > 0)
        kappa = s / rl
    res = []
    lvals_all = []
    for u in us:
        l_ideal = u / w0
        lvals_all += list(set(eseries.neighbours(l_ideal, ctx.lser)))
    for l in set(lvals_all):
        c_ideal = kappa / (w0 * w0 * l)
        for c in set(eseries.neighbours(c_ideal, ctx.cser)):
            st = rlc_analyse(l, c, r, rl)
            res.append(_result({"l": l, "c": c}, st, f0, q))
    res.sort(key=lambda x: x["error_pct"])
    return res[:ctx.top]


# ------------------------------------------------------------------ reporting helpers


def fmt_values(values: Dict[str, float]) -> str:
    unit = {"r": "", "c": "F", "l": "H"}
    return "  ".join(f"{k.upper()} {eseries.fmt(v)}{unit[k[0]]}" for k, v in values.items())


def stage_checks(st: Dict[str, Any], o: Dict[str, Any], topology: str) -> List[Dict[str, str]]:
    checks = []
    if o.get("gbw") is not None and st.get("q") is not None and topology in ("sk", "mfb"):
        need = gbw_needed(st)
        gbw = pos(o["gbw"], "--gbw")
        status = "ok" if gbw >= need else "warn"
        checks.append({"name": "gbw", "status": status,
                       "message": f"GBW {eseries.fmt(gbw)}Hz vs >= {eseries.fmt(need)}Hz "
                                  f"(ADI MT-220 rule, single-pole op-amp; computed)"})
    if topology == "mfb" and st.get("q") is not None and st["q"] > MFB_Q_LIMIT:
        checks.append({"name": "q", "status": "warn",
                       "message": f"Q {st['q']:.3g} is above the low-Q range (< 20) ADI MT-220 "
                                  "gives for MFB"})
    return checks


def finish(checks: List[Dict[str, str]]) -> str:
    if any(c["status"] == "fail" for c in checks):
        return "fail"
    if any(c["status"] == "warn" for c in checks):
        return "warn"
    return "ok"


def tol_list(o: Dict[str, Any], names: List[str]) -> Optional[List[float]]:
    if o.get("tol_r") is None and o.get("tol_c") is None:
        return None
    tr = float(o.get("tol_r") or 0) / 100.0
    tc = float(o.get("tol_c") or 0) / 100.0
    return [tc if n.startswith("c") else tr for n in names]


# ------------------------------------------------------------------ modes


def mode_rc(o: Dict[str, Any]):
    kind = o.get("type")
    if kind not in ("lp", "hp"):
        raise UsageError("MISSING_PARAMETER", "rc needs --type lp or hp")
    rs = num(o["rs"], "--rs") if o.get("rs") is not None else 0.0
    rl = pos(o["rl"], "--rl") if o.get("rl") is not None else math.inf
    lines: List[str] = []
    details: Dict[str, Any] = {"mode": "rc", "type": kind, "rs": rs,
                               "rl": None if math.isinf(rl) else rl}
    if o.get("r") is not None and o.get("c") is not None:
        r, c = pos(o["r"], "--r"), pos(o["c"], "--c")
        st = rc_analyse(kind, r, c, rs, rl)
        details.update({"r": r, "c": c, **st})
        lines.append(f"fc {eseries.fmt(st['f0'])}Hz, tau {eseries.fmt(st['tau'])}s, "
                     f"{'DC' if kind == 'lp' else 'HF'} gain {st['k']:.4g} ({db(st['k']):.2f} dB)")
        tl = tol_list(o, ["r", "c"])
        if tl:
            cr = corners(lambda rr, cc: rc_analyse(kind, rr, cc, rs, rl), [r, c], tl)
            details["corners"] = cr
            lines.append(f"tolerance corners: fc {eseries.fmt(cr['f0_min'])}..{eseries.fmt(cr['f0_max'])}Hz")
        summary = f"RC {kind}: fc {eseries.fmt(st['f0'])}Hz"
        stages = [st]
    elif o.get("fc") is not None:
        fc = pos(o["fc"], "--fc")
        ctx = Ctx(o)
        res = design_rc(kind, fc, ctx, rs, rl)
        details.update({"target_fc": fc, "results": res})
        if not res:
            return "fail", "no R in --r-range fits any capacitor in --c-range", details, lines
        for x in res:
            lines.append(f"  {fmt_values(x['values'])}  fc {eseries.fmt(x['f0'])}Hz "
                         f"({x['f0_error_pct']:+.2f} %)")
        st = res[0]["stage"]
        stages = [st]
        summary = f"RC {kind} for {eseries.fmt(fc)}Hz: {fmt_values(res[0]['values'])} " \
                  f"({res[0]['f0_error_pct']:+.2f} %)"
    else:
        raise UsageError("MISSING_PARAMETER", "rc needs --r and --c, or --fc")
    if o.get("f") is not None:
        f = pos(o["f"], "--f")
        details["gain_at_f_db"] = db(response(stages, f))
        lines.append(f"at {eseries.fmt(f)}Hz: {details['gain_at_f_db']:.2f} dB (relative to passband)")
    return "ok", summary, details, lines


def mode_rlc(o: Dict[str, Any]):
    r = num(o["r"], "--r") if o.get("r") is not None else 0.0
    rl = pos(o["rl"], "--rl") if o.get("rl") is not None else math.inf
    lines: List[str] = []
    details: Dict[str, Any] = {"mode": "rlc", "r": r, "rl": None if math.isinf(rl) else rl}
    if o.get("l") is not None and o.get("c") is not None:
        l, c = pos(o["l"], "--l"), pos(o["c"], "--c")
        st = rlc_analyse(l, c, r, rl)
        details.update({"l": l, "c": c, **st})
        peak = st["q"] / math.sqrt(1 - 1 / (4 * st["q"] ** 2)) if st["q"] > 1 / math.sqrt(2) else 1.0
        details["peak_gain"] = peak
        lines.append(f"f0 {eseries.fmt(st['f0'])}Hz, Q {st['q']:.3g} (zeta {st['zeta']:.3g}), "
                     f"Z0 {eseries.fmt(st['z0'])} Ohm, DC gain {st['k']:.4g}, peak "
                     f"{db(peak):+.1f} dB relative to DC (computed)")
        status = "warn" if st["q"] > 1 / math.sqrt(2) else "ok"
        if status == "warn":
            lines.append(f"warning: Q above 0.707 peaks ({db(peak):+.1f} dB) and rings on steps; "
                         "add damping (series R near Z0 or an R-C across the capacitor)")
        stages = [st]
        summary = f"LC low-pass f0 {eseries.fmt(st['f0'])}Hz, Q {st['q']:.3g}"
    elif o.get("f0") is not None and o.get("q") is not None:
        f0, q = pos(o["f0"], "--f0"), pos(o["q"], "--q")
        ctx = Ctx(o)
        res = design_rlc(f0, q, r, rl, ctx)
        details.update({"target_f0": f0, "target_q": q, "results": res})
        for x in res:
            lines.append(f"  {fmt_values(x['values'])}  f0 {eseries.fmt(x['f0'])}Hz "
                         f"({x['f0_error_pct']:+.2f} %), Q {x['q']:.3g} ({x['q_error_pct']:+.1f} %)")
        stages = [res[0]["stage"]]
        status = "ok"
        summary = f"LC for {eseries.fmt(f0)}Hz Q {q:g}: {fmt_values(res[0]['values'])}"
    else:
        raise UsageError("MISSING_PARAMETER", "rlc needs --l and --c (with --r and/or --rl), "
                         "or --f0 and --q")
    if o.get("f") is not None:
        f = pos(o["f"], "--f")
        details["gain_at_f_db"] = db(response(stages, f))
        lines.append(f"at {eseries.fmt(f)}Hz: {details['gain_at_f_db']:.2f} dB relative to DC")
    return status, summary, details, lines


def _active(o: Dict[str, Any], topology: str):
    kind = "lp" if topology == "mfb" else o.get("type")
    if kind not in ("lp", "hp"):
        raise UsageError("MISSING_PARAMETER", "sk needs --type lp or hp")
    lines: List[str] = []
    details: Dict[str, Any] = {"mode": topology, "type": kind}
    names = ["r1", "r2", "r3", "c1", "c2"] if topology == "mfb" else ["r1", "r2", "c1", "c2"]
    if all(o.get(n) is not None for n in names):
        vals = [pos(o[n], "--" + n) for n in names]
        fn = mfb_lp if topology == "mfb" else (sk_lp if kind == "lp" else sk_hp)
        st = fn(*vals)
        details.update({"values": dict(zip(names, vals)), **st})
        lines.append(f"f0 {eseries.fmt(st['f0'])}Hz, Q {st['q']:.4g}, gain {st['k']:.4g}")
        tl = tol_list(o, names)
        if tl:
            cr = corners(fn, vals, tl)
            details["corners"] = cr
            lines.append(f"tolerance corners: f0 {eseries.fmt(cr['f0_min'])}..{eseries.fmt(cr['f0_max'])}Hz, "
                         f"Q {cr['q_min']:.3g}..{cr['q_max']:.3g}")
        summary = f"{topology.upper()} {kind}: f0 {eseries.fmt(st['f0'])}Hz, Q {st['q']:.4g}"
        status = "ok"
    elif o.get("f0") is not None and o.get("q") is not None:
        f0, q = pos(o["f0"], "--f0"), pos(o["q"], "--q")
        ctx = Ctx(o)
        if topology == "mfb":
            gain = pos(o.get("gain") or 1.0, "--gain")
            res = design_mfb(f0, q, gain, ctx)
        elif kind == "lp":
            res = design_sk_lp(f0, q, ctx)
        else:
            res = design_sk_hp(f0, q, ctx)
        details.update({"target_f0": f0, "target_q": q, "results": res})
        if not res:
            return ("fail", "no realisable values: widen --r-range / --c-range or use a finer "
                    "--c-series", details, lines)
        for x in res:
            lines.append(f"  {fmt_values(x['values'])}  f0 {eseries.fmt(x['f0'])}Hz "
                         f"({x['f0_error_pct']:+.2f} %), Q {x['q']:.4g} ({x['q_error_pct']:+.2f} %)")
        st = res[0]["stage"]
        summary = (f"{topology.upper()} {kind} f0 {eseries.fmt(f0)}Hz Q {q:g}: "
                   f"{fmt_values(res[0]['values'])} (error {res[0]['error_pct']:.2f} %)")
        status = "ok"
        tl = tol_list(o, list(res[0]["values"]))
        if tl:
            fn = mfb_lp if topology == "mfb" else (sk_lp if kind == "lp" else sk_hp)
            cr = corners(fn, list(res[0]["values"].values()), tl)
            details["corners"] = cr
            lines.append(f"tolerance corners of the best set: f0 {eseries.fmt(cr['f0_min'])}.."
                         f"{eseries.fmt(cr['f0_max'])}Hz, Q {cr['q_min']:.3g}..{cr['q_max']:.3g}")
    else:
        need = "--r1 --r2 --r3 --c1 --c2" if topology == "mfb" else "--r1 --r2 --c1 --c2"
        raise UsageError("MISSING_PARAMETER", f"{topology} needs {need}, or --f0 and --q")
    checks = stage_checks(st, o, topology)
    details["checks"] = checks
    for c in checks:
        lines.append(f"{c['status'].upper():>4} {c['name']}: {c['message']}")
    if o.get("f") is not None:
        f = pos(o["f"], "--f")
        details["gain_at_f_db"] = db(response([st], f))
        lines.append(f"at {eseries.fmt(f)}Hz: {details['gain_at_f_db']:.2f} dB relative to passband")
    return finish(checks + [{"status": status}]), summary, details, lines


def mode_sk(o):
    return _active(o, "sk")


def mode_mfb(o):
    return _active(o, "mfb")


def table_stages(response_name: str, order: int, fc: float, highpass: bool) -> List[Dict[str, Any]]:
    if response_name not in TABLES:
        raise UsageError("BAD_VALUE", f"--response: use one of {', '.join(TABLES)}")
    if order not in TABLES[response_name]:
        raise UsageError("BAD_VALUE", "--order must be 2..6 (use the rc mode for order 1)")
    out = []
    for fsf, q in TABLES[response_name][order]:
        f0 = fc / fsf if highpass else fc * fsf
        kind = ("hp" if highpass else "lp") + ("1" if q is None else "2")
        out.append({"kind": kind, "f0": f0, "q": q, "k": 1.0, "fsf": fsf})
    return out


def mode_table(o: Dict[str, Any]):
    resp = str(o.get("response") or "")
    order = int(o.get("order") or 0)
    stages = table_stages(resp, order, 1.0, False)
    lines = [f"{RESPONSE_NAMES[resp]} order {order} (TI SLOA049D Table 9-x): f0 = FSF x fc "
             f"(low-pass) or fc / FSF (high-pass)"]
    for i, st in enumerate(stages, 1):
        lines.append(f"  stage {i}: FSF {st['fsf']:.4f}  " +
                     (f"Q {st['q']:.4f}" if st["q"] is not None else "first order (RC)"))
    return "ok", f"{RESPONSE_NAMES[resp]} order {order}: {len(stages)} stages", \
        {"mode": "table", "response": resp, "order": order, "stages": stages}, lines


def mode_design(o: Dict[str, Any]):
    kind = o.get("type")
    if kind not in ("lp", "hp"):
        raise UsageError("MISSING_PARAMETER", "design needs --type lp or hp")
    for k in ("response", "order", "fc"):
        if o.get(k) is None:
            raise UsageError("MISSING_PARAMETER", "design needs --response, --order and --fc")
    topology = o.get("topology") or "sk"
    if topology == "mfb" and kind == "hp":
        raise UsageError("BAD_VALUE", "the MFB stage here is low-pass only; use --topology sk")
    fc = pos(o["fc"], "--fc")
    resp, order = str(o["response"]), int(o["order"])
    hp = kind == "hp"
    ideal = table_stages(resp, order, fc, hp)
    scale = 1.0
    if o.get("normalise_3db"):
        if resp not in ("butterworth", "bessel"):
            raise UsageError("BAD_VALUE", "--normalise-3db is for Butterworth and Bessel only "
                             "(Chebyshev fc is the ripple-band edge)")
        f3 = f_minus3db(ideal, hp, fc)
        scale = fc / f3 if f3 else 1.0
        for st in ideal:
            st["f0"] *= scale
    ctx = Ctx(o)
    gain = pos(o.get("gain") or 1.0, "--gain")
    lines = [f"{RESPONSE_NAMES[resp]} {kind}, order {order}, fc {eseries.fmt(fc)}Hz, "
             f"{topology.upper()} stages (TI SLOA049D tables)"]
    realised, stage_out, checks = [], [], []
    first2 = True
    for i, st in enumerate(ideal, 1):
        if st["q"] is None:
            res = design_rc(kind, st["f0"], ctx)
            topo = "rc"
        elif topology == "mfb":
            res = design_mfb(st["f0"], st["q"], gain if first2 else 1.0, ctx)
            topo = "mfb"
        else:
            res = design_sk_lp(st["f0"], st["q"], ctx) if not hp else design_sk_hp(st["f0"], st["q"], ctx)
            topo = "sk"
        if st["q"] is not None:
            first2 = False
        if not res:
            checks.append({"name": f"stage {i}", "status": "fail",
                           "message": "no realisable values in the ranges"})
            stage_out.append({"ideal": st, "topology": topo, "best": None})
            continue
        best = res[0]
        realised.append(best["stage"])
        item = {"ideal": st, "topology": topo, "best": best, "alternatives": res[1:]}
        tl = tol_list(o, list(best["values"]))
        if tl:
            fn = {"rc": (lambda r, c: rc_analyse(kind, r, c)), "mfb": mfb_lp,
                  "sk": sk_hp if hp else sk_lp}[topo]
            item["corners"] = corners(fn, list(best["values"].values()), tl)
        stage_out.append(item)
        qtxt = f"Q {st['q']:.4f}" if st["q"] is not None else "first order"
        lines.append(f"stage {i} ({topo}, f0 {eseries.fmt(st['f0'])}Hz, {qtxt}): "
                     f"{fmt_values(best['values'])}")
        lines.append(f"    realised f0 {eseries.fmt(best['f0'])}Hz ({best['f0_error_pct']:+.2f} %)" +
                     (f", Q {best['q']:.4f} ({best['q_error_pct']:+.2f} %)" if st["q"] else ""))
        if "corners" in item:
            cr = item["corners"]
            lines.append(f"    tolerance corners: f0 {eseries.fmt(cr['f0_min'])}..{eseries.fmt(cr['f0_max'])}Hz"
                         + (f", Q {cr['q_min']:.3g}..{cr['q_max']:.3g}" if "q_min" in cr else ""))
        for c in stage_checks(best["stage"], o, topo):
            c = dict(c, name=f"stage {i} {c['name']}")
            checks.append(c)
    details: Dict[str, Any] = {"mode": "design", "type": kind, "response": resp, "order": order,
                               "fc": fc, "topology": topology, "table_scale": scale,
                               "stages": stage_out}
    if scale != 1.0:
        lines.insert(1, f"table frequencies scaled by {scale:.5f} so the ideal -3 dB point is at fc "
                        "(computed)")
    if len(realised) == len(ideal):
        gi, gr = db(response(ideal, fc)), db(response(realised, fc))
        fi, fr = f_minus3db(ideal, hp, fc), f_minus3db(realised, hp, fc)
        details["overall"] = {"gain_at_fc_ideal_db": gi, "gain_at_fc_realised_db": gr,
                              "f3db_ideal": fi, "f3db_realised": fr}
        lines.append(f"overall at fc: ideal {gi:.2f} dB, realised {gr:.2f} dB; -3 dB at "
                     f"{eseries.fmt(fi) if fi else '-'}Hz ideal, {eseries.fmt(fr) if fr else '-'}Hz "
                     f"realised (computed)")
        if o.get("f") is not None:
            f = pos(o["f"], "--f")
            details["overall"]["gain_at_f_ideal_db"] = db(response(ideal, f))
            details["overall"]["gain_at_f_realised_db"] = db(response(realised, f))
            lines.append(f"at {eseries.fmt(f)}Hz: ideal {details['overall']['gain_at_f_ideal_db']:.2f} dB, "
                         f"realised {details['overall']['gain_at_f_realised_db']:.2f} dB")
    details["checks"] = checks
    for c in checks:
        lines.append(f"{c['status'].upper():>4} {c['name']}: {c['message']}")
    status = finish(checks)
    worst = max((s["best"]["error_pct"] for s in stage_out if s["best"]), default=None)
    summary = (f"{RESPONSE_NAMES[resp]} {kind} order {order} at {eseries.fmt(fc)}Hz: "
               f"{len(stage_out)} stages, worst stage error "
               f"{worst:.2f} %" if worst is not None else "no realisable stage")
    return status, summary, details, lines


# ------------------------------------------------------------------ CLI

COMMON = ["series", "c_series", "l_series", "r_range", "c_range", "top", "gbw", "tol_r", "tol_c", "f"]
KEYS = {
    "rc": ["type", "r", "c", "fc", "rs", "rl"] + COMMON,
    "rlc": ["l", "c", "r", "rl", "f0", "q"] + COMMON,
    "sk": ["type", "r1", "r2", "c1", "c2", "f0", "q"] + COMMON,
    "mfb": ["r1", "r2", "r3", "c1", "c2", "f0", "q", "gain"] + COMMON,
    "design": ["type", "response", "order", "fc", "topology", "gain", "normalise_3db"] + COMMON,
    "table": ["response", "order"],
}


def build_parser() -> argparse.ArgumentParser:
    doc = __doc__ or ""
    p = argparse.ArgumentParser(description=doc.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=doc.split("\n\n", 1)[1])
    p.add_argument("--json", action="store_true", help="print one JSON object")
    sub = p.add_subparsers(dest="mode", required=True)
    rc = sub.add_parser("rc", help="first-order RC low- or high-pass")
    rc.add_argument("--type", choices=["lp", "hp"])
    rc.add_argument("--r")
    rc.add_argument("--c")
    rc.add_argument("--fc", help="target corner frequency (design)")
    rc.add_argument("--rs", help="source resistance in series with the filter")
    rc.add_argument("--rl", help="load resistance")
    rlc = sub.add_parser("rlc", help="second-order LC / RLC low-pass")
    rlc.add_argument("--l")
    rlc.add_argument("--c")
    rlc.add_argument("--r", help="series resistance: source + inductor DCR")
    rlc.add_argument("--rl", help="load resistance across C")
    rlc.add_argument("--f0")
    rlc.add_argument("--q")
    sk = sub.add_parser("sk", help="unity-gain Sallen-Key low- or high-pass")
    sk.add_argument("--type", choices=["lp", "hp"])
    mfb = sub.add_parser("mfb", help="multiple-feedback low-pass")
    for sp in (sk, mfb):
        sp.add_argument("--r1")
        sp.add_argument("--r2")
        sp.add_argument("--c1")
        sp.add_argument("--c2")
        sp.add_argument("--f0", help="target natural frequency (design)")
        sp.add_argument("--q", help="target Q (design)")
    mfb.add_argument("--r3")
    mfb.add_argument("--gain", help="passband gain magnitude R2/R1 for design (default 1)")
    de = sub.add_parser("design", help="Butterworth / Bessel / Chebyshev from SLOA049 tables")
    de.add_argument("--type", choices=["lp", "hp"])
    de.add_argument("--response", choices=list(TABLES))
    de.add_argument("--order", type=int)
    de.add_argument("--fc", help="corner frequency of the whole filter")
    de.add_argument("--topology", choices=["sk", "mfb"], help="second-order stage type (default sk)")
    de.add_argument("--gain", help="MFB: gain magnitude of the first stage (default 1)")
    de.add_argument("--normalise-3db", action="store_true", default=None,
                    help="rescale the table so the ideal -3 dB point lands exactly on fc "
                         "(Butterworth, Bessel)")
    for sp in (rc, rlc, sk, mfb, de):
        sp.add_argument("--series", help="resistor series (default E96)")
        sp.add_argument("--c-series", help="capacitor series (default E12)")
        sp.add_argument("--l-series", help="inductor series (default E12)")
        sp.add_argument("--r-range", help="resistor search range MIN:MAX (default 1k:100k)")
        sp.add_argument("--c-range", help="capacitor search range MIN:MAX (default 10p:10u)")
        sp.add_argument("--top", type=int, help="number of results (default 5)")
        sp.add_argument("--gbw", help="op-amp gain-bandwidth product for the check")
        sp.add_argument("--tol-r", type=float, help="resistor tolerance %% for corners")
        sp.add_argument("--tol-c", type=float, help="capacitor tolerance %% for corners")
        sp.add_argument("--f", help="also report the gain at this frequency")
    tb = sub.add_parser("table", help="print SLOA049 FSF and Q values")
    tb.add_argument("--response", choices=list(TABLES), required=True)
    tb.add_argument("--order", type=int, required=True)
    for sp in sub.choices.values():
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help=argparse.SUPPRESS)
    return p


def emit(as_json: bool, status: str, summary: str, details: Dict[str, Any],
         error: Optional[Dict[str, str]] = None, lines: Optional[List[str]] = None) -> None:
    if as_json:
        print(json.dumps({"status": status, "action": ACTION, "summary": summary,
                          "details": details, "error": error}, indent=2,
                         default=lambda x: None if isinstance(x, float) and math.isinf(x) else str(x)))
        return
    for line in lines or []:
        print(line)
    print(("ERROR: " if status == "error" else f"[{status.upper()}] ") + summary)


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        opts, notes = merge(args, KEYS[args.mode])
        fn = {"rc": mode_rc, "rlc": mode_rlc, "sk": mode_sk, "mfb": mode_mfb,
              "design": mode_design, "table": mode_table}[args.mode]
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
