#!/usr/bin/env python3
"""PCB copper sizing: trace width for a current, current for a width, DC resistance with
voltage drop and power loss, and plated-via current, resistance and thermal resistance.

Sub-commands and formulas:

  width       minimum trace width for a current and temperature rise (IPC-2221 chart fit):
                  A = (I / (k * dT^0.44))^(1/0.725)      A in mil^2, I in A, dT in degC
                  W = A / (copper thickness in mil)       1 oz = 1.378 mil (about 35 um)
              k = 0.048 external, 0.024 internal (Sierra Circuits' IPC-2221 article; the same
              formula and constants as pcb-design/references/power-and-thermal.md, section 2.1).
  current     allowed current for a width: I = k * dT^0.44 * A^0.725.
  resistance  R = rho20 * (1 + alpha20 * (T - 20)) * L / (W * t), plus drop I*R and loss I^2*R.
              rho20 = 1.7241e-8 ohm*m and alpha20 = 0.00393 /degC: International Annealed
              Copper Standard, NBS Handbook 100 "Copper Wire Tables" (1966), linear to 200 degC.
  via         plated barrel as a copper annulus of plating thickness tp:
                  drilled hole d (copper grows inward):   A = pi * tp * (d - tp)  (TI AN-2020)
                  finished hole d (copper outside it):    A = pi * tp * (d + tp)  (NextPCB)
              current per via: IPC-2221 formula on A with k = 0.048 (through via, surface
              exposed) or 0.024 (buried), as on NextPCB's via calculator page;
              resistance rho * L / A; thermal resistance theta = L / (k_cu * A) with
              k_cu = 4 W/(cm*degC) = 400 W/(m*K) (TI AN-2020, SNVA419C table 1); N vias in
              parallel divide R and theta by N. Default plating 18 um: "Average Hole Plating
              Thickness 18um" on https://jlcpcb.com/capabilities/pcb-capabilities (read
              11 Oct 2026). Current does not share evenly between paralleled vias (NextPCB):
              the total is an upper bound.

IPC-2152 (the current standard, sold by IPC, charts rather than one formula) gives different
widths: about equal for external and internal layers, and wider than the IPC-2221 external
value above a few amps on boards without a nearby plane (power-and-thermal.md section 2.2-2.6;
at 10 A, 1 oz, 10 degC the no-plane IPC-2152 width is about 2.6 x the IPC-2221 external width,
computed from Tables A and B there). This script does not implement the IPC-2152 charts. It
reports a conservative width as well: the IPC-2221 internal-layer width (k = 0.024) used on any
layer, which is at or above every IPC-2152 no-plane value in power-and-thermal.md Table B
(1-10 A, 10 and 20 degC rise, 1 and 2 oz; computed). Above 10 A, use Table B or a thermal model.

Examples:
    trace_calc.py width --current 3 --temp-rise 10 --copper 1oz --layer external
    trace_calc.py current --width 0.5 --temp-rise 20 --copper 35um --layer internal --load 1.5
    trace_calc.py resistance --length 120 --width 0.4 --copper 1oz --temperature 60 --current 2
    trace_calc.py via --drill 0.3 --board-thickness 1.6 --temp-rise 20 --count 6 --current 5
    trace_calc.py via --finished-hole 0.3 --plating 25um --board-thickness 1.6 --json

Lengths in mm unless suffixed (12mil, 35um, 0.2mm); copper as 0.5oz, 1oz, 2oz or a thickness.

Configuration precedence: command-line flag > [trace_calc] section of boulder.toml (current
directory or a parent; tomllib on 3.11+, tomli if installed, else a small built-in reader) >
built-in default. Keys: copper, layer, temp_rise, temperature, plating, board_thickness,
via_type. Current, copper, layer, temperature rise and board thickness have no default.
Defaults: temperature 20 degC (resistance reference), plating 18 um, via_type through, count 1.
No environment variables are read.

Exit codes: 0 ok or warn, 1 check failed (--load above the allowed current, or via current per
via above its capacity), 2 usage or runtime error.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

ACTION = "trace_calc"

K_EXTERNAL = 0.048              # IPC-2221, external layers (A in mil^2)
K_INTERNAL = 0.024              # IPC-2221, internal layers
EXP_DT = 0.44
EXP_AREA = 0.725
MIL_PER_OZ = 1.378              # copper thickness per ounce
MM_PER_MIL = 0.0254
RHO20_OHM_MM = 1.7241e-5        # ohm*mm (1.7241 microhm*cm), IACS, NBS Handbook 100
ALPHA20 = 0.00393               # 1/degC at 20 degC, constant mass, NBS Handbook 100
K_CU_W_PER_MM_K = 0.4           # 400 W/(m*K) = 4 W/(cm*degC), TI AN-2020
JLC_PLATING_UM = 18.0           # JLCPCB capabilities page, average hole plating
IPC2152_RATIO_10A = 2.6         # Table B / Table A, 1 oz, 10 degC, 10 A (computed in the doc)
CONSERVATIVE_CHECKED_MAX_A = 10.0

SOURCES = {
    "ipc2221": "https://protoexpress.com/blog/ipc-2221-circuit-board-design",
    "via": "https://www.nextpcb.com/pcb-via-current-calculator",
    "copper": "https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook100.pdf",
    "thermal": "https://www.ti.com/lit/pdf/snva419",
    "plating": "https://jlcpcb.com/capabilities/pcb-capabilities (read 2026-10-11)",
    "ipc2152_tables": "pcb-design/references/power-and-thermal.md (sections 2.1-2.6)",
}

MM_PER = {"mm": 1.0, "um": 1e-3, "µm": 1e-3, "mil": MM_PER_MIL, "in": 25.4, "cm": 10.0,
          "m": 1000.0}
_NUM_UNIT = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-Zµ]*)\s*$")


class UsageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ------------------------------------------------------------------ parsing


def parse_length(value: Any, name: str) -> float:
    """mm by default; suffix mm, um, mil, in, cm, m."""
    if isinstance(value, bool):
        raise UsageError("BAD_VALUE", f"{name}: expected a length, got {value!r}")
    if isinstance(value, (int, float)):
        v = float(value)
    else:
        m = _NUM_UNIT.match(str(value))
        if not m:
            raise UsageError("BAD_VALUE", f"{name}: cannot read {value!r} (e.g. 0.3, 12mil, 25um)")
        unit = m.group(2).lower() or "mm"
        if unit not in MM_PER:
            raise UsageError("BAD_VALUE", f"{name}: unknown unit {m.group(2)!r}")
        v = float(m.group(1)) * MM_PER[unit]
    if not math.isfinite(v) or v <= 0:
        raise UsageError("BAD_VALUE", f"{name} must be a finite length > 0")
    return v


def parse_copper(value: Any) -> Tuple[float, str]:
    """Copper weight (0.5oz, 1oz, 2oz) or thickness (35um, 0.035mm, 1.4mil) -> (um, label).
    A bare number is read as ounces only when it carries 'oz'; otherwise as mm."""
    if isinstance(value, bool) or value is None:
        raise UsageError("BAD_VALUE", f"copper: cannot read {value!r}")
    text = str(value).strip()
    m = _NUM_UNIT.match(text)
    if not m:
        raise UsageError("BAD_VALUE", f"copper: cannot read {value!r} (e.g. 1oz, 35um)")
    num, unit = float(m.group(1)), m.group(2).lower()
    if unit == "oz":
        um = num * MIL_PER_OZ * MM_PER_MIL * 1000.0
        label = f"{num:g} oz ({um:.1f} um)"
    else:
        um = parse_length(text, "copper") * 1000.0
        label = f"{um:.1f} um"
    if not math.isfinite(um) or um <= 0:
        raise UsageError("BAD_VALUE", "copper thickness must be > 0")
    if um > 500:
        raise UsageError("BAD_VALUE", f"copper thickness {um:.0f} um looks wrong (> 500 um); "
                                      "give 1oz or 35um")
    return um, label


def parse_number(value: Any, name: str, positive: bool = True) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError
        v = float(value)
    except (TypeError, ValueError):
        raise UsageError("BAD_VALUE", f"{name}: expected a number, got {value!r}") from None
    if not math.isfinite(v) or (positive and v <= 0):
        raise UsageError("BAD_VALUE", f"{name} must be a finite number" + (" > 0" if positive
                                                                            else ""))
    return v


# ------------------------------------------------------------------ formulas


def k_for(layer: str) -> float:
    if layer == "external":
        return K_EXTERNAL
    if layer == "internal":
        return K_INTERNAL
    raise UsageError("BAD_VALUE", "layer must be 'external' or 'internal'")


def ipc2221_area_mil2(current_a: float, dt_c: float, k: float) -> float:
    return (current_a / (k * dt_c ** EXP_DT)) ** (1.0 / EXP_AREA)


def ipc2221_current_a(area_mil2: float, dt_c: float, k: float) -> float:
    return k * dt_c ** EXP_DT * area_mil2 ** EXP_AREA


def resistivity_ohm_mm(temp_c: float) -> float:
    return RHO20_OHM_MM * (1.0 + ALPHA20 * (temp_c - 20.0))


def trace_resistance_ohm(length_mm: float, width_mm: float, copper_um: float,
                         temp_c: float) -> float:
    return resistivity_ohm_mm(temp_c) * length_mm / (width_mm * copper_um / 1000.0)


def via_area_mm2(hole_mm: float, plating_mm: float, hole_kind: str) -> float:
    if hole_kind == "drilled":
        if plating_mm >= hole_mm / 2.0:
            raise UsageError("BAD_GEOMETRY", "plating thickness must be less than half the drill")
        return math.pi * plating_mm * (hole_mm - plating_mm)
    if hole_kind == "finished":
        return math.pi * plating_mm * (hole_mm + plating_mm)
    raise UsageError("BAD_VALUE", "hole kind must be drilled or finished")


# ------------------------------------------------------------------ config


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


def mini_toml_section(text: str, section: str) -> Dict[str, Any]:
    """Tiny reader for `key = value` lines of one [section] (numbers, strings, booleans)."""
    out: Dict[str, Any] = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            continue
        if current != section or "=" not in line:
            continue
        key, val = (p.strip() for p in line.split("=", 1))
        if val[:1] in ("'", '"'):
            end = val.find(val[0], 1)
            out[key] = val[1:end] if end > 0 else val[1:]
            continue
        val = val.split("#", 1)[0].strip()
        if val.lower() in ("true", "false"):
            out[key] = val.lower() == "true"
            continue
        try:
            out[key] = int(val)
        except ValueError:
            try:
                out[key] = float(val)
            except ValueError:
                out[key] = val
    return out


def load_project_section(section: str) -> Tuple[Dict[str, Any], Optional[str]]:
    path = find_project_file()
    if not path:
        return {}, None
    try:
        import tomllib  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        try:
            import tomli as tomllib  # type: ignore[import-not-found,no-redef]
        except ModuleNotFoundError:
            tomllib = None  # type: ignore[assignment]
    try:
        if tomllib is None:
            with open(path, "r", encoding="utf-8") as fh:
                return mini_toml_section(fh.read(), section), path
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, ValueError) as exc:
        raise UsageError("CONFIG_ERROR", f"cannot read {path}: {exc}") from None
    values = data.get(section, {})
    if not isinstance(values, dict):
        raise UsageError("CONFIG_ERROR", f"[{section}] in {path} is not a table")
    return values, path


FILE_KEYS = ("copper", "layer", "temp_rise", "temperature", "plating", "board_thickness",
             "via_type")
DEFAULTS: Dict[str, Any] = {"temperature": 20.0, "plating": f"{JLC_PLATING_UM:g}um",
                            "via_type": "through", "count": 1}


def merged(args: argparse.Namespace, keys: Tuple[str, ...]
           ) -> Tuple[Dict[str, Any], Dict[str, str], List[str]]:
    file_vals, file_path = load_project_section(ACTION)
    notes: List[str] = []
    unknown = sorted(set(file_vals) - set(FILE_KEYS))
    if unknown:
        notes.append(f"ignored unknown keys in boulder.toml: {', '.join(unknown)}")
    vals: Dict[str, Any] = {}
    src: Dict[str, str] = {}
    for key in keys:
        cli = getattr(args, key, None)
        if cli is not None:
            vals[key], src[key] = cli, "command line"
        elif key in FILE_KEYS and key in file_vals:
            vals[key], src[key] = file_vals[key], f"boulder.toml [{ACTION}]"
        elif key in DEFAULTS:
            vals[key], src[key] = DEFAULTS[key], "default"
    if file_path and any(v.startswith("boulder.toml") for v in src.values()):
        notes.append(f"values from {file_path}")
    return vals, src, notes


def require(vals: Dict[str, Any], keys: List[str]) -> None:
    missing = [k for k in keys if vals.get(k) is None]
    if missing:
        raise UsageError("MISSING_PARAMETER", "missing " + ", ".join(
            "--" + k.replace("_", "-") for k in missing) + " (no default: these set the "
            "result and are never guessed)")


# ------------------------------------------------------------------ sub-commands


def ipc2152_notes(layer: str, current: float, warnings: List[str], notes: List[str]) -> None:
    if layer == "external" and current >= 2.0:
        warnings.append("IPC-2221 overrates external traces at higher currents: IPC-2152 "
                        "no-plane widths are wider (up to about 2.6 x at 10 A, 1 oz, 10 degC, "
                        "computed from power-and-thermal.md Tables A and B); use the "
                        "conservative width or Table B")
    if current > CONSERVATIVE_CHECKED_MAX_A:
        warnings.append("above 10 A the conservative width was not checked against the "
                        "IPC-2152 tables: model the copper thermally or use the IPC-2152 charts")
    notes.append("IPC-2221 charts include no derating; small boards (< 76 x 76 mm), vacuum or "
                 "high altitude run hotter (power-and-thermal.md section 2.5)")


def cmd_width(args: argparse.Namespace) -> Tuple[str, str, Dict[str, Any]]:
    vals, src, notes = merged(args, ("current", "temp_rise", "copper", "layer"))
    require(vals, ["current", "temp_rise", "copper", "layer"])
    current = parse_number(vals["current"], "current")
    dt = parse_number(vals["temp_rise"], "temp-rise")
    cu_um, cu_label = parse_copper(vals["copper"])
    layer = str(vals["layer"]).lower()
    k = k_for(layer)
    t_mil = cu_um / 1000.0 / MM_PER_MIL
    area = ipc2221_area_mil2(current, dt, k)
    width_mil = area / t_mil
    cons_area = ipc2221_area_mil2(current, dt, K_INTERNAL)
    cons_mil = cons_area / t_mil
    warnings: List[str] = []
    ipc2152_notes(layer, current, warnings, notes)
    width_mm = width_mil * MM_PER_MIL
    res = {
        "area_mil2": area, "area_mm2": area * MM_PER_MIL ** 2,
        "width_mil": width_mil, "width_mm": width_mm,
        "conservative_width_mm": cons_mil * MM_PER_MIL,
        "conservative_width_mil": cons_mil,
        "resistance_mohm_per_mm_20c": 1000.0 * trace_resistance_ohm(1.0, width_mm, cu_um, 20.0),
        "k": k,
    }
    details = {"mode": "width", "inputs": {"current_a": current, "temp_rise_c": dt,
                                          "copper": cu_label, "copper_um": cu_um,
                                          "layer": layer},
               "sources_of_inputs": src, "result": res,
               "method": "IPC-2221 chart fit I = k dT^0.44 A^0.725",
               "warnings": warnings, "notes": notes,
               "sources": [SOURCES["ipc2221"], SOURCES["ipc2152_tables"]]}
    summary = (f"{current:g} A, {dt:g} degC rise, {cu_label}, {layer}: IPC-2221 width "
               f"{width_mm:.3f} mm ({width_mil:.1f} mil); conservative "
               f"{res['conservative_width_mm']:.3f} mm")
    return ("warn" if warnings else "ok"), summary, details


def cmd_current(args: argparse.Namespace) -> Tuple[str, str, Dict[str, Any]]:
    vals, src, notes = merged(args, ("width", "temp_rise", "copper", "layer", "load"))
    require(vals, ["width", "temp_rise", "copper", "layer"])
    width_mm = parse_length(vals["width"], "width")
    dt = parse_number(vals["temp_rise"], "temp-rise")
    cu_um, cu_label = parse_copper(vals["copper"])
    layer = str(vals["layer"]).lower()
    k = k_for(layer)
    area = (width_mm / MM_PER_MIL) * (cu_um / 1000.0 / MM_PER_MIL)
    amps = ipc2221_current_a(area, dt, k)
    cons = ipc2221_current_a(area, dt, K_INTERNAL)
    warnings: List[str] = []
    ipc2152_notes(layer, amps, warnings, notes)
    res: Dict[str, Any] = {"area_mil2": area, "current_a": amps, "conservative_current_a": cons,
                           "k": k}
    status = "ok"
    load = None
    if vals.get("load") is not None:
        load = parse_number(vals["load"], "load")
        res["load_a"] = load
        res["load_pass"] = load <= amps
        if load > amps:
            status = "fail"
        elif load > cons:
            warnings.append(f"load {load:g} A is above the conservative current {cons:.2f} A")
    details = {"mode": "current", "inputs": {"width_mm": width_mm, "temp_rise_c": dt,
                                            "copper": cu_label, "copper_um": cu_um,
                                            "layer": layer},
               "sources_of_inputs": src, "result": res,
               "method": "IPC-2221 chart fit I = k dT^0.44 A^0.725",
               "warnings": warnings, "notes": notes,
               "sources": [SOURCES["ipc2221"], SOURCES["ipc2152_tables"]]}
    summary = (f"{width_mm:g} mm, {cu_label}, {layer}, {dt:g} degC rise: IPC-2221 allows "
               f"{amps:.2f} A (conservative {cons:.2f} A)")
    if load is not None:
        summary += f"; load {load:g} A " + ("fits" if load <= amps else "is too high")
    if status == "ok" and warnings:
        status = "warn"
    return status, summary, details


def temp_checks(temp: float, warnings: List[str]) -> None:
    if not 0.0 <= temp <= 200.0:
        warnings.append("NBS Handbook 100 states the linear temperature law for 0-200 degC")


def cmd_resistance(args: argparse.Namespace) -> Tuple[str, str, Dict[str, Any]]:
    vals, src, notes = merged(args, ("length", "width", "copper", "temperature", "current"))
    require(vals, ["length", "width", "copper"])
    length = parse_length(vals["length"], "length")
    width = parse_length(vals["width"], "width")
    cu_um, cu_label = parse_copper(vals["copper"])
    temp = parse_number(vals["temperature"], "temperature", positive=False)
    if temp <= -234.5:
        raise UsageError("BAD_VALUE", "temperature must be above -234.5 degC")
    warnings: List[str] = []
    temp_checks(temp, warnings)
    r = trace_resistance_ohm(length, width, cu_um, temp)
    res: Dict[str, Any] = {
        "resistance_ohm": r, "resistance_mohm": r * 1000.0,
        "resistance_20c_mohm": 1000.0 * trace_resistance_ohm(length, width, cu_um, 20.0),
        "sheet_resistance_mohm_per_square": 1000.0 * resistivity_ohm_mm(temp) / (cu_um / 1000.0),
        "squares": length / width, "resistivity_ohm_m": resistivity_ohm_mm(temp) / 1000.0,
    }
    if vals.get("current") is not None:
        i = parse_number(vals["current"], "current")
        res.update({"current_a": i, "voltage_drop_v": i * r, "voltage_drop_mv": 1000.0 * i * r,
                    "power_w": i * i * r})
    notes.append("DC value; at high frequency skin effect raises the resistance. Annealed-copper "
                 "resistivity: plated PCB copper can be slightly higher")
    details = {"mode": "resistance", "inputs": {"length_mm": length, "width_mm": width,
                                               "copper": cu_label, "copper_um": cu_um,
                                               "temperature_c": temp},
               "sources_of_inputs": src, "result": res,
               "method": "R = rho20 (1 + 0.00393 (T - 20)) L / (W t), rho20 = 1.7241e-8 ohm m",
               "warnings": warnings, "notes": notes, "sources": [SOURCES["copper"]]}
    summary = (f"{length:g} mm x {width:g} mm, {cu_label} at {temp:g} degC: "
               f"{res['resistance_mohm']:.2f} mOhm")
    if "voltage_drop_mv" in res:
        summary += f"; {res['current_a']:g} A drops {res['voltage_drop_mv']:.1f} mV, " \
                   f"{res['power_w'] * 1000:.1f} mW"
    return ("warn" if warnings else "ok"), summary, details


def cmd_via(args: argparse.Namespace) -> Tuple[str, str, Dict[str, Any]]:
    vals, src, notes = merged(args, ("drill", "finished_hole", "plating", "board_thickness",
                                     "temp_rise", "count", "via_type", "current", "temperature"))
    if (vals.get("drill") is None) == (vals.get("finished_hole") is None):
        raise UsageError("MISSING_PARAMETER", "give exactly one of --drill (drilled diameter, "
                                              "copper inside) or --finished-hole (after plating)")
    require(vals, ["board_thickness"])
    kind = "drilled" if vals.get("drill") is not None else "finished"
    hole = parse_length(vals["drill"] if kind == "drilled" else vals["finished_hole"], kind)
    plating_mm = parse_length(vals["plating"], "plating")
    length = parse_length(vals["board_thickness"], "board-thickness")
    count_raw = parse_number(vals["count"], "count")
    if count_raw != int(count_raw) or count_raw < 1:
        raise UsageError("BAD_VALUE", "--count must be a whole number >= 1")
    count = int(count_raw)
    via_type = str(vals["via_type"]).lower()
    if via_type not in ("through", "buried"):
        raise UsageError("BAD_VALUE", "--via-type must be through or buried")
    temp = parse_number(vals["temperature"], "temperature", positive=False)
    if temp <= -234.5:
        raise UsageError("BAD_VALUE", "temperature must be above -234.5 degC")
    warnings: List[str] = []
    temp_checks(temp, warnings)
    area = via_area_mm2(hole, plating_mm, kind)
    area_mil2 = area / MM_PER_MIL ** 2
    r1 = resistivity_ohm_mm(temp) * length / area
    theta1 = length / (K_CU_W_PER_MM_K * area)
    k = K_EXTERNAL if via_type == "through" else K_INTERNAL
    res: Dict[str, Any] = {
        "hole": kind, "barrel_area_mm2": area, "barrel_area_mil2": area_mil2,
        "resistance_per_via_mohm": r1 * 1000.0, "resistance_total_mohm": r1 * 1000.0 / count,
        "thermal_resistance_per_via_c_per_w": theta1,
        "thermal_resistance_total_c_per_w": theta1 / count, "count": count, "k": k,
    }
    status = "ok"
    if vals.get("temp_rise") is not None:
        dt = parse_number(vals["temp_rise"], "temp-rise")
        cap = ipc2221_current_a(area_mil2, dt, k)
        res.update({"temp_rise_c": dt, "current_capacity_per_via_a": cap,
                    "current_capacity_total_a": cap * count})
    else:
        notes.append("give --temp-rise for the current capacity")
    if vals.get("current") is not None:
        i = parse_number(vals["current"], "current")
        per = i / count
        res.update({"current_a": i, "current_per_via_a": per,
                    "voltage_drop_mv": 1000.0 * i * r1 / count,
                    "power_total_w": i * i * r1 / count})
        if "current_capacity_per_via_a" in res:
            if per > res["current_capacity_per_via_a"]:
                status = "fail"
        else:
            raise UsageError("MISSING_PARAMETER", "--current needs --temp-rise to check capacity")
        if count < math.ceil(0.8 * i - 1e-9):
            warnings.append(f"{count} via(s) for {i:g} A: the plugin's rule of thumb is about "
                            f"1 via per amp, 8-10 vias of 0.3 mm for 10 A (TI SLYT614 / "
                            f"SLVA773, power-and-thermal.md 3.2)")
    if src.get("plating") == "default":
        notes.append(f"plating {JLC_PLATING_UM:g} um = JLCPCB average hole plating "
                     f"({SOURCES['plating']}); other fabs differ")
    if kind == "finished":
        notes.append("finished-hole geometry (copper outside the hole): if the value is really "
                     "the drill size, use --drill for the smaller, conservative area")
    notes.append("current does not share evenly between paralleled vias; place them at the "
                 "pad or plane, not strung along a trace (NextPCB)")
    details = {"mode": "via", "inputs": {"hole_mm": hole, "hole_kind": kind,
                                        "plating_mm": plating_mm, "length_mm": length,
                                        "via_type": via_type, "temperature_c": temp},
               "sources_of_inputs": src, "result": res,
               "method": "copper annulus; IPC-2221 on the barrel area; rho L/A; L/(k_cu A)",
               "warnings": warnings, "notes": notes,
               "sources": [SOURCES["via"], SOURCES["thermal"], SOURCES["copper"],
                           SOURCES["plating"]]}
    summary = (f"{count} x via, {kind} hole {hole:g} mm, plating {plating_mm * 1000:g} um, "
               f"{length:g} mm: {res['resistance_total_mohm']:.3f} mOhm, "
               f"{res['thermal_resistance_total_c_per_w']:.1f} degC/W")
    if "current_capacity_per_via_a" in res:
        summary += (f", {res['current_capacity_per_via_a']:.2f} A per via at "
                    f"{res['temp_rise_c']:g} degC rise")
    if "current_per_via_a" in res:
        summary += f"; {res['current_per_via_a']:.2f} A per via " + \
                   ("exceeds" if status == "fail" else "within") + " capacity"
    if status == "ok" and warnings:
        status = "warn"
    return status, summary, details


# ------------------------------------------------------------------ CLI


class _Parser(argparse.ArgumentParser):
    """argparse that prints the JSON error object (exit 2) when --json is on the command line."""

    argv: List[str] = []

    def error(self, message: str) -> None:  # type: ignore[override]
        if "--json" in _Parser.argv:
            print(json.dumps({"status": "error", "action": ACTION,
                              "summary": f"usage error: {message}", "details": {},
                              "error": {"code": "USAGE", "message": message}}, indent=2))
            sys.exit(2)
        super().error(message)


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(description="PCB copper: IPC-2221 trace width / current, DC resistance with "
                            "drop and loss, plated-via current, resistance and thermal "
                            "resistance.",
                formatter_class=argparse.RawDescriptionHelpFormatter,
                epilog="Lengths in mm unless suffixed (12mil, 35um). IPC-2152 gives other "
                       "widths: see the module docstring and power-and-thermal.md.")
    p.add_argument("--json", action="store_true", help="print one JSON result object")
    sub = p.add_subparsers(dest="mode", metavar="command")

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="print one JSON result object")

    w = sub.add_parser("width", help="minimum width for a current (IPC-2221)")
    common(w)
    w.add_argument("--current", help="continuous current in A")
    w.add_argument("--temp-rise", dest="temp_rise", help="allowed rise above ambient, degC")
    w.add_argument("--copper", help="copper weight or thickness: 0.5oz, 1oz, 2oz, 35um")
    w.add_argument("--layer", choices=("external", "internal"), help="layer type")

    c = sub.add_parser("current", help="allowed current for a width (IPC-2221)")
    common(c)
    c.add_argument("--width", help="trace width")
    c.add_argument("--temp-rise", dest="temp_rise", help="allowed rise above ambient, degC")
    c.add_argument("--copper", help="copper weight or thickness")
    c.add_argument("--layer", choices=("external", "internal"), help="layer type")
    c.add_argument("--load", help="actual current in A to check against the result")

    r = sub.add_parser("resistance", help="DC resistance, drop and loss of a trace")
    common(r)
    r.add_argument("--length", help="trace length")
    r.add_argument("--width", help="trace width")
    r.add_argument("--copper", help="copper weight or thickness")
    r.add_argument("--temperature", help="copper temperature in degC (default 20)")
    r.add_argument("--current", help="current in A for drop and loss")

    v = sub.add_parser("via", help="plated via: current, resistance, thermal resistance")
    common(v)
    v.add_argument("--drill", help="drilled hole diameter (plating grows inward)")
    v.add_argument("--finished-hole", dest="finished_hole",
                   help="hole diameter after plating (copper outside it)")
    v.add_argument("--plating", help="barrel plating thickness (default 18um, JLCPCB average)")
    v.add_argument("--board-thickness", dest="board_thickness",
                   help="barrel length: board thickness, or the layer span of a blind via")
    v.add_argument("--temp-rise", dest="temp_rise", help="allowed rise, degC (for capacity)")
    v.add_argument("--count", help="number of vias in parallel (default 1)")
    v.add_argument("--via-type", dest="via_type", choices=("through", "buried"),
                   help="through (k 0.048, default) or buried (k 0.024)")
    v.add_argument("--current", help="total current in A through the via group")
    v.add_argument("--temperature", help="copper temperature for R in degC (default 20)")
    return p


def human_report(details: Dict[str, Any]) -> str:
    lines = []
    for key, val in details["result"].items():
        if isinstance(val, float):
            lines.append(f"  {key}: {val:.4g}")
        else:
            lines.append(f"  {key}: {val}")
    for wmsg in details.get("warnings", []):
        lines.append(f"warning: {wmsg}")
    for n in details.get("notes", []):
        lines.append(f"note: {n}")
    return "\n".join(lines)


def emit(as_json: bool, status: str, summary: str, details: Dict[str, Any],
         error: Optional[Dict[str, str]] = None, text: str = "") -> None:
    if as_json:
        print(json.dumps({"status": status, "action": ACTION, "summary": summary,
                          "details": details, "error": error}, indent=2))
    else:
        if text:
            print(text)
        print(("ERROR: " if status == "error" else f"[{status.upper()}] ") + summary)


COMMANDS = {"width": cmd_width, "current": cmd_current, "resistance": cmd_resistance,
            "via": cmd_via}


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _Parser.argv = argv
    args = build_parser().parse_args(argv)
    as_json = bool(getattr(args, "json", False))
    try:
        if not args.mode:
            raise UsageError("MISSING_PARAMETER", "give a command: width, current, resistance "
                                                  "or via")
        status, summary, details = COMMANDS[args.mode](args)
        emit(as_json, status, summary, details, text=human_report(details))
        return 1 if status == "fail" else 0
    except UsageError as exc:
        emit(as_json, "error", exc.message, {}, {"code": exc.code, "message": exc.message})
        return 2


if __name__ == "__main__":
    sys.exit(main())
