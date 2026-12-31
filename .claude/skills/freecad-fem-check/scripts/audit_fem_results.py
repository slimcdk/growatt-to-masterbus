#!/usr/bin/env python3
"""Audit equilibrium, analytical agreement, and mesh sensitivity from normalized FEM results."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Sequence


def _vector(value: Sequence[Any], name: str) -> tuple[float, float, float]:
    if len(value) != 3:
        raise ValueError(f"{name} must have three components")
    result = tuple(float(component) for component in value)
    if not all(math.isfinite(component) for component in result):
        raise ValueError(f"{name} must contain finite numbers")
    return result  # type: ignore[return-value]


def _norm(value: Sequence[float]) -> float:
    return math.sqrt(sum(component * component for component in value))


def _relative_error(actual: float, expected: float) -> float:
    denominator = max(abs(expected), 1e-12)
    return abs(actual - expected) / denominator


def audit_results(document: dict[str, Any]) -> dict[str, Any]:
    applied = _vector(document.get("applied_force_n", ()), "applied_force_n")
    reaction = _vector(document.get("reaction_force_n", ()), "reaction_force_n")
    residual = tuple(applied[index] + reaction[index] for index in range(3))
    force_scale = max(_norm(applied), _norm(reaction), 1e-12)
    force_balance_relative = _norm(residual) / force_scale
    force_tolerance = float(document.get("force_balance_tolerance_relative", 0.01))

    baseline = document.get("analytic_baseline")
    if not isinstance(baseline, dict):
        raise ValueError("analytic_baseline must be an object")
    quantity = str(baseline.get("quantity", "")).strip()
    if not quantity:
        raise ValueError("analytic_baseline.quantity is required")
    expected = float(baseline["expected"])
    analytic_tolerance = float(baseline.get("tolerance_relative", 0.05))

    mesh_runs = document.get("mesh_runs", [])
    if not isinstance(mesh_runs, list):
        raise ValueError("mesh_runs must be a list")
    warnings: list[str] = []
    if len(mesh_runs) < 2:
        status = "not_tested"
        final_value = None
        analytic_error = None
        mesh_change = None
        warnings.append("at least two mesh runs are required")
    else:
        sizes = [float(run["characteristic_size_mm"]) for run in mesh_runs]
        values = [float(run[quantity]) for run in mesh_runs]
        if any(next_size >= size for size, next_size in zip(sizes, sizes[1:])):
            warnings.append("mesh_runs must be ordered from coarser to finer characteristic size")
        final_value = values[-1]
        analytic_error = _relative_error(final_value, expected)
        mesh_change = _relative_error(values[-1], values[-2])
        mesh_tolerance = float(document.get("mesh_change_tolerance_relative", 0.05))
        if force_balance_relative > force_tolerance:
            warnings.append("reaction force does not balance the applied force within tolerance")
        if analytic_error > analytic_tolerance:
            warnings.append("finest-mesh quantity does not match the analytical baseline within tolerance")
        if mesh_change > mesh_tolerance:
            warnings.append("selected quantity has not stabilized across the last two meshes")
        lowered = quantity.lower()
        if "max" in lowered or "peak" in lowered:
            warnings.append("raw maximum/peak quantities may be singular; define a physical hotspot method")
        status = "fem_preliminary" if warnings else "fem_converged"

    return {
        "schema_version": "0.1",
        "report_type": "freecad-fem-result-audit",
        "claim_scope": "preliminary_design_check",
        "status": status,
        "evidence_level": status,
        "quantity": quantity,
        "force_balance_relative": force_balance_relative,
        "force_balance_tolerance_relative": force_tolerance,
        "analytic_expected": expected,
        "finest_mesh_value": final_value,
        "analytic_relative_error": analytic_error,
        "last_mesh_relative_change": mesh_change,
        "warnings": warnings,
        "claim_limit": "The audit verifies supplied normalized results; it does not validate material, loads, contacts, or manufactured-part safety.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="normalized result JSON; read stdin when omitted")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    content = args.input.read_text(encoding="utf-8") if args.input else sys.stdin.read()
    try:
        report = audit_results(json.loads(content))
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2 if args.pretty else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
