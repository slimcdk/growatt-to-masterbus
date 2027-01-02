#!/usr/bin/env python3
"""Crystal load capacitors, Pierce oscillator gain margin and drive level.

Follows ST AN2867 Rev 24 (February 2026), "Guidelines for oscillator design on
STM8AF/AL/S and STM32 MCUs/MPUs"; the method is the same for any Pierce oscillator.

Load capacitors (AN2867 3.3)
  CL = C1 x C2 / (C1 + C2) + Cs, so with C1 = C2 = C:  C = 2 x (CL - Cs).
  CL is the crystal's specified load capacitance (crystal datasheet), Cs the stray
  capacitance: oscillator pins plus PCB. Give --cstray when you know it (measured, or
  the MCU pin capacitance plus layout estimate). Without it the tool uses the
  3-7 pF range that IQD (crystal maker) gives as typical for a Pierce circuit and
  marks the result as a warning. AN2867's own example uses 5 pF (CL 15 pF ->
  20 pF each).
  The tool offers the nearest equal pair and the best pair of neighbouring values
  (IQD: keep the two capacitors equal or close).

Gain margin (AN2867 3.4 and 4.2)
  gmcrit = 4 x (ESR + Rext) x (2 pi F)^2 x (C0 + CL)^2   (assumes C1 = C2)
  gain margin = gm / gmcrit, must be > 5 (--min-margin). Newer STM32 datasheets give
  Gm_crit_max instead (= gm / 5): the check is then gmcrit <= Gm_crit_max.
  AN2867 example: 8 MHz, ESR 80 Ohm, C0 7 pF, CL 10 pF -> gmcrit 0.23 mA/V; with
  gm 25 mA/V the margin is about 107.

Drive level (AN2867 3.5)
  DL = ESR x Irms^2. From a voltage measurement at OSC_IN (--vpp, probe capacitance
  --cprobe, AN2867 asks for 1 pF or less):
  Irms = 2 pi F x (Vpp / (2 sqrt 2)) x Ctot with Ctot = C1 + Cs/2 + Cprobe, so
  DL = ESR x (pi F Ctot Vpp)^2 / 2. Limits: Irms,max = sqrt(DLmax / ESR),
  Ipp,max = 2 sqrt(2 DLmax / ESR). Too much drive: add Rext = 1 / (2 pi F C2) as a
  starting value, then recheck the gain margin with ESR + Rext.

Pulling (AN2867 3.7)
  Fp = Fs x (1 + Cm / (2 (C0 + CL))); pullability = Cm / (2 (C0 + CL)^2) in ppm/pF
  (x 1e6). A load error dCL moves the frequency by about -pullability x dCL (more load,
  lower frequency). Give --cm (motional capacitance) or --pullability.

Values accept SI prefixes and units: 12.5p, 12.5pF, 8MHz, 32.768k, 25m (A/V), 100u (W).
A bare number is in farads, so write 18p (or 18pF), never 18; the tool refuses
capacitances of 1 uF and above as typos.

Examples
  crystal_caps.py --cl 12.5p --cstray 3p
  crystal_caps.py --cl 15p --cstray 5p --c-series E24
  crystal_caps.py --cl 10p --cstray 5p --freq 8M --esr 80 --c0 7p --gm 25m
  crystal_caps.py --cl 10p --cstray 5p --freq 8M --esr 80 --c0 7p --gm-crit-max 1.5m
  crystal_caps.py --cl 10p --c1 <C1> --c2 <C2> --cstray <Cs> --freq 8M --esr 80 --c0 7p \\
      --gm 25m --vpp <measured at OSC_IN> --cprobe <probe C> --dl-max <crystal limit>
  (the 8 MHz, 80 Ohm, 7 pF, 10 pF and 25 mA/V numbers are the AN2867 3.4 example)

Configuration precedence: command-line flag > [crystal_caps] section of boulder.toml
(current directory or a parent) > built-in default. Keys are the long option names with
underscores (c_series, min_margin, cstray, ...). Built-in defaults: E12 capacitors,
minimum gain margin 5 (AN2867). CL, ESR, C0, gm and the drive limit are never assumed.

Exit codes: 0 ok or warn, 1 a check failed (margin, drive level, impossible load),
2 usage error.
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

ACTION = "crystal_caps"
TWO_PI = 2 * math.pi
STRAY_TYPICAL = (3e-12, 7e-12)       # IQD: typical Pierce stray 3-7 pF
DEFAULTS: Dict[str, Any] = {"c_series": "E12", "min_margin": 5.0}


class UsageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ------------------------------------------------------------------ values and config

_UNIT = re.compile(r"(?:Hz|hz|ohms?|Ohms?|Ω|F|V|A|W|s|S|A/V)$")


def num(value: Any, what: str = "value") -> float:
    if isinstance(value, bool):
        raise UsageError("BAD_VALUE", f"{what}: not a number: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "").replace("A/V", "")
    text = _UNIT.sub("", text)
    try:
        if re.match(r"^[-+]?[\d.]+f$", text):
            return float(text[:-1]) * 1e-15
        return float(eseries.parse_value(text))
    except (eseries.UsageError, ValueError):
        raise UsageError("BAD_VALUE", f"{what}: cannot read {value!r}") from None


def cap(value: Any, what: str) -> float:
    """A capacitance; refuses bare numbers >= 1e-6 that are almost surely pF typos."""
    v = num(value, what)
    if v <= 0:
        raise UsageError("BAD_VALUE", f"{what} must be positive")
    if v >= 1e-6:
        raise UsageError("BAD_VALUE", f"{what} = {value!r} is {v:g} F; write pF values with a "
                         "suffix, e.g. 18p")
    return v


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


def series_load(c1: float, c2: float, cs: float) -> float:
    return c1 * c2 / (c1 + c2) + cs


def equal_cap(cl: float, cs: float) -> float:
    return 2.0 * (cl - cs)


def gm_crit(esr: float, freq: float, c0: float, cl: float, rext: float = 0.0) -> float:
    return 4.0 * (esr + rext) * (TWO_PI * freq) ** 2 * (c0 + cl) ** 2


def drive_level(esr: float, freq: float, vpp: float, c1: float, cs: float, cprobe: float) -> Dict[str, float]:
    ctot = c1 + cs / 2.0 + cprobe
    irms = TWO_PI * freq * (vpp / (2 * math.sqrt(2))) * ctot
    return {"ctot": ctot, "irms": irms, "dl": esr * irms ** 2}


def rext_start(freq: float, c2: float) -> float:
    return 1.0 / (TWO_PI * freq * c2)


def pullability_ppm_per_pf(cm: float, c0: float, cl: float) -> float:
    """AN2867: Cm / (2 (C0 + CL)^2) x 1e6, with capacitances in pF -> ppm/pF."""
    return (cm * 1e12) / (2 * ((c0 + cl) * 1e12) ** 2) * 1e6


def shift_ppm(cm: float, c0: float, cl_spec: float, cl_actual: float) -> float:
    """Frequency change from the Fp formula when the load is cl_actual instead of cl_spec
    (computed from AN2867 3.7)."""
    fp = lambda cl: 1 + cm / (2 * (c0 + cl))  # noqa: E731
    return (fp(cl_actual) / fp(cl_spec) - 1) * 1e6


def pick_caps(cl: float, cs: float, series: str) -> Dict[str, Any]:
    ideal = equal_cap(cl, cs)
    if ideal <= 0:
        return {"ideal": ideal, "equal": None, "pairs": []}
    lo, hi = eseries.neighbours(ideal, series)
    cands = []
    for v in sorted({lo, hi}):
        cands.append({"c1": v, "c2": v, "cl": series_load(v, v, cs)})
    vals = eseries.values_in_range(ideal / 2, ideal * 2, series)
    for a, b in zip(vals, vals[1:]):
        cands.append({"c1": a, "c2": b, "cl": series_load(a, b, cs)})
    for c in cands:
        c["error_pf"] = (c["cl"] - cl) * 1e12
    equal = min((c for c in cands if c["c1"] == c["c2"]), key=lambda c: abs(c["error_pf"]))
    pairs = sorted(cands, key=lambda c: (abs(round(c["error_pf"], 6)), c["c1"] != c["c2"]))
    return {"ideal": ideal, "equal": equal, "pairs": pairs[:4]}


def pf(x: float) -> str:
    return f"{x * 1e12:.3g} pF"


# ------------------------------------------------------------------ main logic


KEYS = ["cl", "cstray", "c1", "c2", "c_series", "freq", "esr", "c0", "gm", "gm_crit_max",
        "min_margin", "rext", "vpp", "cprobe", "dl_max", "cm", "pullability"]


def evaluate(o: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any], List[str]]:
    if o.get("cl") is None:
        raise UsageError("MISSING_PARAMETER", "give --cl, the crystal's load capacitance from its "
                         "datasheet (for example 12.5p)")
    cl = cap(o["cl"], "--cl")
    series = str(o["c_series"]).upper()
    if series not in eseries.SERIES:
        raise UsageError("BAD_VALUE", f"unknown series {series!r}")
    checks: List[Dict[str, str]] = []
    lines: List[str] = []
    details: Dict[str, Any] = {"cl": cl, "series": series}

    if o.get("cstray") is not None:
        cs = num(o["cstray"], "--cstray")
        if cs < 0 or cs >= 1e-6:
            raise UsageError("BAD_VALUE", "--cstray must be a small capacitance, e.g. 4p")
        stray_cases = {"given": cs}
    else:
        cs = sum(STRAY_TYPICAL) / 2
        stray_cases = {"low": STRAY_TYPICAL[0], "mid": cs, "high": STRAY_TYPICAL[1]}
        checks.append({"name": "stray", "status": "warn",
                       "message": "stray capacitance not given: using the 3-7 pF typical range "
                                  "(IQD); measure the frequency on the first boards"})
    details["cstray"] = stray_cases

    # ---- capacitors
    user_caps = o.get("c1") is not None or o.get("c2") is not None
    if user_caps:
        if o.get("c1") is None or o.get("c2") is None:
            raise UsageError("MISSING_PARAMETER", "give both --c1 and --c2 to check a chosen pair")
        c1, c2 = cap(o["c1"], "--c1"), cap(o["c2"], "--c2")
        res = {k: series_load(c1, c2, v) for k, v in stray_cases.items()}
        details["chosen"] = {"c1": c1, "c2": c2, "cl_effective": res}
        lines.append(f"C1 {pf(c1)}, C2 {pf(c2)}: effective load " +
                     ", ".join(f"{pf(v)} (stray {pf(stray_cases[k])})" for k, v in res.items()) +
                     f" vs crystal CL {pf(cl)}")
        cl_eff = res.get("given", res.get("mid"))
    else:
        picks = {}
        for k, v in stray_cases.items():
            p = pick_caps(cl, v, series)
            picks[k] = p
            if p["equal"] is None:
                checks.append({"name": "load", "status": "fail",
                               "message": f"stray {pf(v)} already exceeds CL {pf(cl)}: choose a "
                                          "crystal with a higher CL or reduce the stray"})
                continue
            e = p["equal"]
            lines.append(f"stray {pf(v)}: ideal C1 = C2 = {pf(p['ideal'])}; {series} pick "
                         f"{pf(e['c1'])} each -> CL {pf(e['cl'])} ({e['error_pf']:+.2f} pF)")
            best = p["pairs"][0]
            if best["c1"] != best["c2"]:
                lines.append(f"    closer with a near-equal pair {pf(best['c1'])} + {pf(best['c2'])}"
                             f" -> CL {pf(best['cl'])} ({best['error_pf']:+.2f} pF)")
        details["picks"] = picks
        main = picks.get("given") or picks.get("mid")
        if main and main["equal"]:
            c1 = c2 = main["equal"]["c1"]
            cl_eff = main["equal"]["cl"]
        else:
            c1 = c2 = None
            cl_eff = None

    # ---- pulling
    if cl_eff is not None and (o.get("cm") is not None or o.get("pullability") is not None):
        if o.get("cm") is not None:
            if o.get("c0") is None:
                raise UsageError("MISSING_PARAMETER", "--cm needs --c0 (shunt capacitance)")
            cm, c0 = cap(o["cm"], "--cm"), cap(o["c0"], "--c0")
            s = pullability_ppm_per_pf(cm, c0, cl)
            dppm = shift_ppm(cm, c0, cl, cl_eff)
        else:
            s = float(o["pullability"])
            dppm = -s * (cl_eff - cl) * 1e12
        spread = None
        if "low" in stray_cases:
            spread = (s * (STRAY_TYPICAL[1] - STRAY_TYPICAL[0]) * 1e12)
        details["pulling"] = {"ppm_per_pf": s, "offset_ppm": dppm, "stray_range_spread_ppm": spread}
        lines.append(f"pullability {s:.3g} ppm/pF: the load error moves the frequency by about "
                     f"{dppm:+.2f} ppm" + (f"; the 3-7 pF stray range alone spans {spread:.3g} ppm"
                                           if spread else ""))

    # ---- gain margin
    have = [k for k in ("freq", "esr", "c0") if o.get(k) is not None]
    rext = num(o["rext"], "--rext") if o.get("rext") is not None else 0.0
    wants_margin = any(o.get(k) is not None for k in ("freq", "esr", "gm", "gm_crit_max", "vpp"))
    if wants_margin and len(have) < 3:
        raise UsageError("MISSING_PARAMETER", "the gain-margin check needs --freq, --esr (crystal "
                         "max ESR) and --c0 (shunt capacitance)")
    gmc = None
    if len(have) == 3:
        freq, esr, c0 = pos(o["freq"], "--freq"), pos(o["esr"], "--esr"), cap(o["c0"], "--c0")
        gmc = gm_crit(esr, freq, c0, cl, rext)
        details["gm_crit"] = gmc
        details.update({"freq": freq, "esr": esr, "c0": c0, "rext": rext})
        txt = f"gmcrit {gmc * 1e3:.4g} mA/V" if gmc >= 1e-4 else f"gmcrit {gmc * 1e6:.4g} uA/V"
        min_margin = float(o["min_margin"])
        if o.get("gm") is not None:
            gm = pos(o["gm"], "--gm")
            margin = gm / gmc
            details["gain_margin"] = margin
            st = "ok" if margin > min_margin else "fail"
            checks.append({"name": "gain_margin", "status": st,
                           "message": f"{txt}; gm {gm * 1e3:.4g} mA/V -> margin {margin:.3g} "
                                      f"(needs > {min_margin:g}, AN2867)"})
        elif o.get("gm_crit_max") is not None:
            gmax = pos(o["gm_crit_max"], "--gm-crit-max")
            details["gm_crit_max"] = gmax
            st = "ok" if gmc <= gmax else "fail"
            checks.append({"name": "gain_margin", "status": st,
                           "message": f"{txt} vs Gm_crit_max {gmax * 1e3:.4g} mA/V "
                                      f"({'within' if st == 'ok' else 'above'} the datasheet limit)"})
        else:
            checks.append({"name": "gain_margin", "status": "warn",
                           "message": f"{txt}; give --gm or --gm-crit-max from the MCU datasheet "
                                      "to check the margin"})

        # ---- drive level
        if o.get("vpp") is not None:
            if o.get("cprobe") is None:
                raise UsageError("MISSING_PARAMETER", "--vpp needs --cprobe (probe input "
                                 "capacitance, from the probe datasheet; AN2867 asks for <= 1 pF)")
            if c1 is None:
                raise UsageError("MISSING_PARAMETER", "the drive-level estimate needs the capacitors "
                                 "(--c1 --c2 or a valid pick)")
            vpp = pos(o["vpp"], "--vpp")
            cprobe = num(o["cprobe"], "--cprobe")
            d = drive_level(esr, freq, vpp, c1, cs, cprobe)
            details["drive"] = d
            msg = f"drive level {d['dl'] * 1e6:.3g} uW (Irms {d['irms'] * 1e3:.3g} mA)"
            if o.get("dl_max") is not None:
                dlmax = pos(o["dl_max"], "--dl-max")
                irms_max = math.sqrt(dlmax / esr)
                d.update({"dl_max": dlmax, "irms_max": irms_max,
                          "ipp_max": 2 * math.sqrt(2 * dlmax / esr)})
                if d["dl"] <= dlmax:
                    checks.append({"name": "drive_level", "status": "ok",
                                   "message": msg + f" <= {dlmax * 1e6:g} uW"})
                else:
                    rx = rext_start(freq, c2)
                    gmc2 = gm_crit(esr, freq, c0, cl, rx)
                    d["rext_suggested"] = rx
                    d["gm_crit_with_rext"] = gmc2
                    extra = ""
                    if o.get("gm") is not None:
                        extra = f"; margin with it {pos(o['gm'], '--gm') / gmc2:.3g}"
                    checks.append({"name": "drive_level", "status": "fail",
                                   "message": msg + f" > {dlmax * 1e6:g} uW: add Rext, start at "
                                              f"1/(2 pi F C2) = {eseries.fmt(rx)} Ohm{extra}"})
            else:
                checks.append({"name": "drive_level", "status": "warn",
                               "message": msg + "; give --dl-max (crystal datasheet) to check"})

    details["checks"] = checks
    for c in checks:
        lines.append(f"{c['status'].upper():>4} {c['name']}: {c['message']}")
    status = ("fail" if any(c["status"] == "fail" for c in checks) else
              "warn" if any(c["status"] == "warn" for c in checks) else "ok")
    if user_caps:
        summary = f"C1 {pf(c1)} / C2 {pf(c2)} give CL {pf(cl_eff)} for a {pf(cl)} crystal"
    elif c1 is not None:
        summary = f"use {pf(c1)} each (CL {pf(cl_eff)} for a {pf(cl)} crystal)"
    else:
        summary = "no capacitor value can reach this CL"
    bad = [c["name"] for c in checks if c["status"] == "fail"]
    if bad:
        summary += "; failed: " + ", ".join(bad)
    return status, summary, details, lines


def build_parser() -> argparse.ArgumentParser:
    doc = __doc__ or ""
    p = argparse.ArgumentParser(description=doc.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=doc.split("\n\n", 1)[1])
    p.add_argument("--cl", help="crystal load capacitance from its datasheet, e.g. 12.5p")
    p.add_argument("--cstray", help="stray capacitance (pins + PCB); default: 3-7 pF range (IQD)")
    p.add_argument("--c1", help="check this capacitor (OSC_IN side) instead of designing")
    p.add_argument("--c2", help="check this capacitor (OSC_OUT side)")
    p.add_argument("--c-series", help="capacitor E-series for the pick (default E12)")
    p.add_argument("--freq", help="crystal frequency")
    p.add_argument("--esr", help="crystal maximum ESR")
    p.add_argument("--c0", help="crystal shunt capacitance C0")
    p.add_argument("--gm", help="oscillator transconductance from the MCU datasheet (A/V)")
    p.add_argument("--gm-crit-max", help="Gm_crit_max from the MCU datasheet (A/V)")
    p.add_argument("--min-margin", type=float, help="minimum gm/gmcrit (default 5, AN2867)")
    p.add_argument("--rext", help="series resistor at OSC_OUT (adds to ESR in gmcrit)")
    p.add_argument("--vpp", help="measured peak-to-peak swing at OSC_IN")
    p.add_argument("--cprobe", help="probe input capacitance used for --vpp")
    p.add_argument("--dl-max", help="crystal maximum drive level (W), e.g. 100u")
    p.add_argument("--cm", help="motional capacitance Cm, e.g. 27f or 0.027p")
    p.add_argument("--pullability", type=float, help="pullability in ppm/pF (instead of --cm)")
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
        status, summary, details, lines = evaluate(opts)
        details["notes"] = [f"from {path} [{ACTION}]: {', '.join(used)}"] if used else []
        emit(args.json, status, summary, details,
             lines=lines + [f"note: {n}" for n in details["notes"]])
        return 1 if status == "fail" else 0
    except UsageError as exc:
        emit(args.json, "error", exc.message, {}, {"code": exc.code, "message": exc.message})
        return 2
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        emit(args.json, "error", str(exc), {}, {"code": "RUNTIME_ERROR", "message": str(exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
