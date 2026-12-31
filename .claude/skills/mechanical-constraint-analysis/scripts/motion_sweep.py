#!/usr/bin/env python3
"""Sample translational collision/clearance along a path using shape copies.

Import this module inside FreeCAD. The function never changes the document or
the supplied shapes; every sample operates on a copied moving shape.
"""

from __future__ import annotations

import json
import math
from typing import Any, Iterable, Sequence


def _direction(value: Sequence[Any]) -> tuple[float, float, float]:
    if len(value) != 3:
        raise ValueError("direction must contain exactly three numbers")
    vector = tuple(float(item) for item in value)
    length = math.sqrt(sum(item * item for item in vector))
    if length == 0:
        raise ValueError("direction must be non-zero")
    return tuple(item / length for item in vector)  # type: ignore[return-value]


def _shape(value: Any) -> Any:
    shape = getattr(value, "Shape", value)
    if shape is None:
        raise ValueError("shape is missing")
    return shape


def _distance(left: Any, right: Any) -> dict[str, Any]:
    method = getattr(left, "distToShape", None)
    if method is None:
        return {"status": "unsupported", "value_mm": None, "error": "distToShape unavailable"}
    try:
        result = method(right)
        return {"status": "ok", "value_mm": float(result[0] if isinstance(result, tuple) else result)}
    except Exception as error:
        return {"status": "error", "value_mm": None, "error": f"{type(error).__name__}: {error}"}


def _intersection_volume(left: Any, right: Any) -> dict[str, Any]:
    try:
        return {"status": "ok", "value_mm3": float(left.common(right).Volume)}
    except Exception as error:
        return {"status": "error", "value_mm3": None, "error": f"{type(error).__name__}: {error}"}


def sweep_translation(
    moving: Any,
    obstacles: Iterable[Any],
    direction: Sequence[Any],
    start_mm: float,
    stop_mm: float,
    steps: int,
    collision_volume_tolerance_mm3: float = 1e-6,
    contact_distance_tolerance_mm: float = 1e-4,
) -> dict[str, Any]:
    if steps < 1:
        raise ValueError("steps must be at least 1")
    if collision_volume_tolerance_mm3 < 0:
        raise ValueError("collision volume tolerance must be non-negative")
    if contact_distance_tolerance_mm < 0:
        raise ValueError("contact distance tolerance must be non-negative")

    try:
        import FreeCAD as App  # type: ignore
    except ImportError as error:
        raise RuntimeError("run motion_sweep.py inside FreeCAD") from error

    unit = _direction(direction)
    source_shape = _shape(moving)
    obstacle_shapes = [_shape(obstacle) for obstacle in obstacles]
    distances = [start_mm + (stop_mm - start_mm) * index / steps for index in range(steps + 1)]
    samples: list[dict[str, Any]] = []

    for distance_mm in distances:
        candidate = source_shape.copy()
        candidate.translate(App.Vector(*(distance_mm * component for component in unit)))
        volumes = [_intersection_volume(candidate, obstacle) for obstacle in obstacle_shapes]
        clearances = [_distance(candidate, obstacle) for obstacle in obstacle_shapes]
        known_volumes = [item["value_mm3"] for item in volumes if item["status"] == "ok"]
        known_clearances = [item["value_mm"] for item in clearances if item["status"] == "ok"]
        total_intersection = sum(known_volumes) if known_volumes else None
        volume_complete = all(item["status"] == "ok" for item in volumes)
        clearance_complete = all(item["status"] == "ok" for item in clearances)
        positive_collision = any(value > collision_volume_tolerance_mm3 for value in known_volumes)
        collision: bool | None = True if positive_collision else False if volume_complete else None
        minimum_clearance = min(known_clearances) if known_clearances else None
        samples.append(
            {
                "distance_mm": distance_mm,
                "collision": collision,
                "intersection_volume_mm3": total_intersection,
                "minimum_clearance_mm": minimum_clearance,
                "contact": minimum_clearance is not None and minimum_clearance <= contact_distance_tolerance_mm,
                "complete": volume_complete and clearance_complete,
                "obstacles": [
                    {"index": index, "intersection": volume, "distance": clearance}
                    for index, (volume, clearance) in enumerate(zip(volumes, clearances))
                ],
            }
        )

    colliding = [sample for sample in samples if sample["collision"] is True]
    complete = all(sample["complete"] for sample in samples)
    if colliding:
        conclusion = "collision_observed"
    elif complete:
        conclusion = "no_collision_on_sampled_path"
    else:
        conclusion = "inconclusive"
    return {
        "schema_version": "0.1",
        "report_type": "freecad-translation-sweep",
        "evidence_level": "kinematic-sweep",
        "direction": unit,
        "start_mm": start_mm,
        "stop_mm": stop_mm,
        "steps": steps,
        "step_mm": abs(stop_mm - start_mm) / steps,
        "collision_volume_tolerance_mm3": collision_volume_tolerance_mm3,
        "contact_distance_tolerance_mm": contact_distance_tolerance_mm,
        "complete": complete,
        "conclusion": conclusion,
        "baseline_collision": samples[0]["collision"],
        "first_collision": colliding[0] if colliding else None,
        "minimum_clearance_mm": min(
            (sample["minimum_clearance_mm"] for sample in samples if sample["minimum_clearance_mm"] is not None),
            default=None,
        ),
        "samples": samples,
        "limitations": [
            "Only the sampled straight translation path was checked.",
            "A collision between samples can be missed; refine around the transition.",
            "Any unknown boolean or distance result makes the sweep incomplete; it is never treated as clear.",
            "Contact distance is reported separately from positive intersection volume.",
            "Rigid nominal geometry ignores tolerance and deformation.",
        ],
    }


def print_report(report: dict[str, Any]) -> str:
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    return rendered


if __name__ == "__main__":
    raise SystemExit("Import this script inside FreeCAD and call sweep_translation().")
