#!/usr/bin/env python3
"""Screen rigid-body motion directions against unilateral point contacts."""

from __future__ import annotations

import argparse
import json
import math
import sys
from itertools import combinations
from pathlib import Path
from typing import Any, Iterable, Sequence


Vector = tuple[float, float, float]


def _vector(value: Sequence[Any], field: str) -> Vector:
    if len(value) != 3:
        raise ValueError(f"{field} must contain exactly three numbers")
    try:
        return float(value[0]), float(value[1]), float(value[2])
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} must contain numbers") from error


def _length(value: Vector) -> float:
    return math.sqrt(sum(component * component for component in value))


def _normalize(value: Vector, field: str) -> Vector:
    length = _length(value)
    if length == 0:
        raise ValueError(f"{field} must be non-zero")
    return tuple(component / length for component in value)  # type: ignore[return-value]


def _subtract(left: Vector, right: Vector) -> Vector:
    return left[0] - right[0], left[1] - right[1], left[2] - right[2]


def _add(left: Vector, right: Vector) -> Vector:
    return left[0] + right[0], left[1] + right[1], left[2] + right[2]


def _cross(left: Vector, right: Vector) -> Vector:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _dot(left: Vector, right: Vector) -> float:
    return sum(a * b for a, b in zip(left, right))


def point_velocity(translation: Vector, rotation: Vector, point: Vector, reference: Vector) -> Vector:
    return _add(translation, _cross(rotation, _subtract(point, reference)))


def _basis_motions() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    zero = (0.0, 0.0, 0.0)
    for prefix, kind in (("T", "translation"), ("R", "rotation")):
        for axis_index, axis_name in enumerate(("x", "y", "z")):
            for sign, sign_name in ((1.0, "+"), (-1.0, "-")):
                vector = tuple(sign if index == axis_index else 0.0 for index in range(3))
                result.append(
                    {
                        "id": f"{sign_name}{prefix}{axis_name}",
                        "translation": vector if kind == "translation" else zero,
                        "rotation": vector if kind == "rotation" else zero,
                        "kind": kind,
                    }
                )
    return result


def _normalize_contacts(raw_contacts: Iterable[dict[str, Any]], activation_tolerance_mm: float) -> list[dict[str, Any]]:
    contacts: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_contacts):
        contact_id = str(raw.get("id", f"contact-{index + 1}"))
        point = _vector(raw.get("point", (0, 0, 0)), f"contacts[{index}].point")
        normal = _normalize(_vector(raw["normal"], f"contacts[{index}].normal"), f"contacts[{index}].normal")
        if "clearance_mm" not in raw:
            raise ValueError(
                f"contacts[{index}].clearance_mm is required; unknown clearance cannot be treated as contact"
            )
        clearance = float(raw["clearance_mm"])
        active = bool(raw.get("active", True)) and clearance <= activation_tolerance_mm
        contacts.append(
            {
                "id": contact_id,
                "point": point,
                "normal": normal,
                "clearance_mm": clearance,
                "active": active,
                "source": raw.get("source"),
                "friction_coefficient": raw.get("friction_coefficient"),
                "preload_n": raw.get("preload_n"),
            }
        )
    return contacts


def _motion_result(
    motion: dict[str, Any],
    contacts: list[dict[str, Any]],
    reference: Vector,
    velocity_tolerance: float,
) -> dict[str, Any]:
    translation = _vector(motion.get("translation", (0, 0, 0)), f"{motion['id']}.translation")
    rotation = _vector(motion.get("rotation", (0, 0, 0)), f"{motion['id']}.rotation")
    if _length(translation) == 0 and _length(rotation) == 0:
        raise ValueError(f"motion {motion['id']!r} must have non-zero translation or rotation")

    blockers: list[dict[str, Any]] = []
    for contact in contacts:
        velocity = point_velocity(translation, rotation, contact["point"], reference)
        approach_rate = _dot(contact["normal"], velocity)
        if contact["active"] and approach_rate < -velocity_tolerance:
            blockers.append({"contact_id": contact["id"], "normal_dot_velocity": approach_rate})

    return {
        "id": str(motion["id"]),
        "kind": motion.get("kind", "custom"),
        "translation": translation,
        "rotation": rotation,
        "blocked": bool(blockers),
        "blockers": blockers,
    }


def _validate_component_model(scenario: dict[str, Any]) -> dict[str, Any]:
    raw_components = scenario.get("components")
    moving = scenario.get("moving_components")
    if not isinstance(raw_components, list) or not raw_components:
        raise ValueError("components must be a non-empty list")
    components: list[dict[str, str]] = []
    ids: set[str] = set()
    for index, raw in enumerate(raw_components):
        if not isinstance(raw, dict) or not str(raw.get("id", "")).strip():
            raise ValueError(f"components[{index}].id is required")
        component_id = str(raw["id"])
        if component_id in ids:
            raise ValueError(f"duplicate component id: {component_id}")
        ids.add(component_id)
        components.append({"id": component_id, "role": str(raw.get("role", "unspecified"))})
    if not isinstance(moving, list) or not moving:
        raise ValueError("moving_components must be a non-empty list")
    moving_ids = [str(value) for value in moving]
    missing = [value for value in moving_ids if value not in ids]
    if missing:
        raise ValueError(f"moving_components reference unknown components: {missing}")

    internal = scenario.get("internal_interfaces", [])
    verified_pairs: set[frozenset[str]] = set()
    for index, item in enumerate(internal):
        if not isinstance(item, dict):
            raise ValueError(f"internal_interfaces[{index}] must be an object")
        pair = item.get("components")
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(f"internal_interfaces[{index}].components must contain two component ids")
        pair_ids = frozenset(str(value) for value in pair)
        if not pair_ids.issubset(ids):
            raise ValueError(f"internal_interfaces[{index}] references unknown components")
        if item.get("status") == "verified" and str(item.get("evidence", "")).strip():
            verified_pairs.add(pair_ids)

    unverified = [
        sorted(pair)
        for pair in (frozenset(pair) for pair in combinations(moving_ids, 2))
        if pair not in verified_pairs
    ]
    if unverified:
        raise ValueError(
            "aggregated moving components require verified internal interfaces with evidence: "
            + json.dumps(unverified)
        )
    return {"components": components, "moving_components": moving_ids, "internal_interfaces": internal}


def analyze_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    activation_tolerance_mm = float(scenario.get("activation_tolerance_mm", 1e-6))
    velocity_tolerance = float(scenario.get("velocity_tolerance", 1e-9))
    if activation_tolerance_mm < 0:
        raise ValueError("activation_tolerance_mm must be non-negative")
    if velocity_tolerance < 0:
        raise ValueError("velocity_tolerance must be non-negative")
    component_model = _validate_component_model(scenario)
    reference = _vector(scenario.get("reference_point", (0, 0, 0)), "reference_point")
    contacts = _normalize_contacts(scenario.get("contacts", []), activation_tolerance_mm)

    basis = [_motion_result(motion, contacts, reference, velocity_tolerance) for motion in _basis_motions()]
    custom: list[dict[str, Any]] = []
    for index, raw in enumerate(scenario.get("motions", [])):
        motion = dict(raw)
        motion.setdefault("id", f"custom-{index + 1}")
        custom.append(_motion_result(motion, contacts, reference, velocity_tolerance))

    unblocked_basis = [result["id"] for result in basis if not result["blocked"]]
    unblocked_custom = [result["id"] for result in custom if not result["blocked"]]
    unblocked_translations = [
        result["id"] for result in basis if result["kind"] == "translation" and not result["blocked"]
    ]
    unblocked_rotations = [
        result["id"] for result in basis if result["kind"] == "rotation" and not result["blocked"]
    ]

    if unblocked_basis or unblocked_custom:
        conclusion = "not_retained"
        reason = "one or more tested infinitesimal motions have no active blocking contact"
    elif contacts:
        conclusion = "candidate"
        reason = "all tested signed basis and custom motions have at least one active blocker"
    else:
        conclusion = "not_retained"
        reason = "no contacts were supplied"

    friction_defined = all(
        contact["friction_coefficient"] is not None for contact in contacts if contact["active"]
    )
    preload_defined = all(contact["preload_n"] is not None for contact in contacts if contact["active"])

    return {
        "schema_version": "0.2",
        "report_type": "mechanical-constraint-screening",
        "body": scenario.get("body"),
        "frame": scenario.get("frame"),
        "reference_point": reference,
        **component_model,
        "activation_tolerance_mm": activation_tolerance_mm,
        "velocity_tolerance": velocity_tolerance,
        "evidence_level": "analytic-screening",
        "contacts": contacts,
        "basis_results": basis,
        "custom_results": custom,
        "unblocked_basis": unblocked_basis,
        "unblocked_translations": unblocked_translations,
        "unblocked_rotations": unblocked_rotations,
        "unblocked_custom": unblocked_custom,
        "retention_screening": {"conclusion": conclusion, "reason": reason},
        "form_closure": {
            "conclusion": "candidate" if conclusion == "candidate" else "not_retained",
            "reason": "finite and combined escape motions were not proven absent",
        },
        "force_closure": {
            "conclusion": "inconclusive",
            "friction_defined_for_active_contacts": friction_defined,
            "preload_defined_for_active_contacts": preload_defined,
            "reason": "contact-force feasibility and external load cases are outside this screening",
        },
        "limitations": [
            "Signed basis twists are a finite first-order screen, not a closure proof.",
            "Clearance greater than activation_tolerance_mm makes a contact inactive at the analyzed pose.",
            "Deformation, strength, wear, manufacturing variation, and finite paths are not modeled.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="scenario JSON; stdin when omitted")
    parser.add_argument("--output", type=Path, help="write report to a new explicit path")
    parser.add_argument("--force", action="store_true", help="allow replacing --output")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()

    content = args.input.read_text(encoding="utf-8") if args.input else sys.stdin.read()
    scenario = json.loads(content)
    report = analyze_scenario(scenario)
    rendered = json.dumps(report, indent=2 if args.pretty else None, sort_keys=True) + "\n"

    if args.output:
        if args.output.exists() and not args.force:
            parser.error(f"output exists; pass --force to replace it: {args.output}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
