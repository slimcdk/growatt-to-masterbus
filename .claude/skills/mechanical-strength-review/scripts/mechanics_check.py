#!/usr/bin/env python3
"""Run first-order mechanics screening cases in coherent N-mm-MPa units."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Callable


def _number(case: dict[str, Any], key: str, *, positive: bool = True) -> float:
    if key not in case:
        raise ValueError(f"missing required field: {key}")
    value = float(case[key])
    if not math.isfinite(value):
        raise ValueError(f"{key} must be finite")
    if positive and value <= 0:
        raise ValueError(f"{key} must be greater than zero")
    return value


def _axial(case: dict[str, Any]) -> tuple[dict[str, float], list[str], str]:
    force = _number(case, "force_n", positive=False)
    area = _number(case, "area_mm2")
    length = _number(case, "length_mm")
    elastic_modulus = _number(case, "elastic_modulus_mpa")
    stress = force / area
    strain = stress / elastic_modulus
    return (
        {
            "stress_mpa": stress,
            "strain": strain,
            "elongation_mm": strain * length,
        },
        [],
        "stress_mpa",
    )


def _rectangular_cantilever_force(
    case: dict[str, Any],
) -> tuple[dict[str, float], list[str], str]:
    length = _number(case, "length_mm")
    width = _number(case, "width_mm")
    thickness = _number(case, "thickness_mm")
    force = _number(case, "force_n", positive=False)
    elastic_modulus = _number(case, "elastic_modulus_mpa")
    inertia = width * thickness**3 / 12.0
    stress = 6.0 * force * length / (width * thickness**2)
    deflection = force * length**3 / (3.0 * elastic_modulus * inertia)
    slenderness = length / thickness
    warnings: list[str] = []
    if slenderness < 10.0:
        warnings.append("L/h is below 10; short-beam and root effects may dominate")
    if abs(deflection) / length > 0.1:
        warnings.append("deflection exceeds 10% of length; geometric nonlinearity may matter")
    return (
        {
            "second_moment_mm4": inertia,
            "root_stress_mpa": stress,
            "tip_deflection_mm": deflection,
            "slenderness_l_over_h": slenderness,
        },
        warnings,
        "root_stress_mpa",
    )


def _rectangular_cantilever_deflection(
    case: dict[str, Any],
) -> tuple[dict[str, float], list[str], str]:
    length = _number(case, "length_mm")
    width = _number(case, "width_mm")
    thickness = _number(case, "thickness_mm")
    deflection = _number(case, "deflection_mm")
    elastic_modulus = _number(case, "elastic_modulus_mpa")
    inertia = width * thickness**3 / 12.0
    force = 3.0 * elastic_modulus * inertia * deflection / length**3
    root_strain = 1.5 * thickness * deflection / length**2
    slenderness = length / thickness
    warnings: list[str] = []
    if slenderness < 10.0:
        warnings.append("L/h is below 10; the cantilever strain formula is only a warning-level screen")
    if deflection / length > 0.1:
        warnings.append("deflection exceeds 10% of length; geometric nonlinearity may matter")
    return (
        {
            "second_moment_mm4": inertia,
            "reaction_force_n": force,
            "screening_root_strain": root_strain,
            "linear_root_stress_mpa": elastic_modulus * root_strain,
            "slenderness_l_over_h": slenderness,
        },
        warnings,
        "linear_root_stress_mpa",
    )


def _circular_torsion(case: dict[str, Any]) -> tuple[dict[str, float], list[str], str]:
    diameter = _number(case, "diameter_mm")
    length = _number(case, "length_mm")
    torque = _number(case, "torque_nmm", positive=False)
    shear_modulus = _number(case, "shear_modulus_mpa")
    polar_inertia = math.pi * diameter**4 / 32.0
    return (
        {
            "polar_second_moment_mm4": polar_inertia,
            "surface_shear_stress_mpa": 16.0 * torque / (math.pi * diameter**3),
            "twist_rad": torque * length / (shear_modulus * polar_inertia),
        },
        ["valid only for a circular shaft"],
        "surface_shear_stress_mpa",
    )


def _euler_buckling(case: dict[str, Any]) -> tuple[dict[str, float], list[str], str]:
    elastic_modulus = _number(case, "elastic_modulus_mpa")
    inertia = _number(case, "second_moment_mm4")
    length = _number(case, "length_mm")
    effective_length_factor = _number(case, "effective_length_factor")
    critical_load = math.pi**2 * elastic_modulus * inertia / (
        effective_length_factor * length
    ) ** 2
    return (
        {"ideal_critical_load_n": critical_load},
        ["Euler load is an ideal eigenvalue screen; imperfections and local buckling are excluded"],
        "ideal_critical_load_n",
    )


def _thermal_bar(case: dict[str, Any]) -> tuple[dict[str, float], list[str], str]:
    length = _number(case, "length_mm")
    alpha = _number(case, "alpha_per_k")
    delta_temperature = _number(case, "delta_temperature_k", positive=False)
    results = {"free_expansion_mm": alpha * length * delta_temperature}
    warnings: list[str] = []
    if bool(case.get("fully_restrained", False)):
        elastic_modulus = _number(case, "elastic_modulus_mpa")
        results["fully_restrained_stress_mpa"] = -elastic_modulus * alpha * delta_temperature
        primary = "fully_restrained_stress_mpa"
        warnings.append("perfect restraint and no relaxation are idealizations")
    else:
        primary = "free_expansion_mm"
    return results, warnings, primary


MODELS: dict[str, Callable[[dict[str, Any]], tuple[dict[str, float], list[str], str]]] = {
    "axial": _axial,
    "rectangular_cantilever_force": _rectangular_cantilever_force,
    "rectangular_cantilever_deflection": _rectangular_cantilever_deflection,
    "circular_torsion": _circular_torsion,
    "euler_buckling": _euler_buckling,
    "thermal_bar": _thermal_bar,
}


def calculate(case: dict[str, Any]) -> dict[str, Any]:
    model = str(case.get("model", ""))
    if model not in MODELS:
        raise ValueError(f"unsupported model: {model or '<missing>'}")
    results, warnings, primary = MODELS[model](case)
    allowable = case.get("allowable_mpa")
    allowable_source = str(case.get("allowable_source", "")).strip()
    if allowable is not None:
        if not allowable_source:
            warnings.append("allowable_mpa was ignored because allowable_source is missing")
        elif primary.endswith("_mpa"):
            allowable_value = float(allowable)
            stress_value = abs(results[primary])
            results["factor_against_named_allowable"] = (
                math.inf if stress_value == 0 else allowable_value / stress_value
            )
        else:
            warnings.append("allowable_mpa does not apply to the primary non-stress result")
    return {
        "schema_version": "0.1",
        "report_type": "mechanical-analytic-screening",
        "claim_scope": "preliminary_design_check",
        "status": "warning" if warnings else "calculated",
        "evidence_level": "analytic-screening",
        "model": model,
        "units": {"force": "N", "length": "mm", "stress": "MPa", "angle": "rad"},
        "results": results,
        "warnings": warnings,
        "allowable_source": allowable_source or None,
        "claim_limit": "The result applies only to the stated idealization and is not a whole-part safety verdict.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="input JSON; read stdin when omitted")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    content = args.input.read_text(encoding="utf-8") if args.input else sys.stdin.read()
    try:
        report = calculate(json.loads(content))
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2 if args.pretty else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
