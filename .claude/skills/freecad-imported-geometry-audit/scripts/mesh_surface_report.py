#!/usr/bin/env python3
"""Report bbox and near-horizontal surface levels from a FreeCAD mesh.

The analysis is intentionally facet-first and dependency-free. Import this
module inside FreeCAD and pass an object's ``Mesh`` property to ``report_mesh``.
"""

from __future__ import annotations

import json
import math
from typing import Any, Callable, Iterable, Sequence


Point = tuple[float, float, float]


def normalize_point(value: Any) -> Point:
    """Accept FreeCAD vectors and tuple/list-like facet points."""
    if all(hasattr(value, name) for name in ("x", "y", "z")):
        return float(value.x), float(value.y), float(value.z)
    try:
        return float(value[0]), float(value[1]), float(value[2])
    except (TypeError, IndexError, KeyError, ValueError) as error:
        raise ValueError(f"point must expose x/y/z or three indexed values: {value!r}") from error


def _subtract(left: Point, right: Point) -> Point:
    return left[0] - right[0], left[1] - right[1], left[2] - right[2]


def _cross(left: Point, right: Point) -> Point:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _length(vector: Point) -> float:
    return math.sqrt(sum(value * value for value in vector))


def triangle_metrics(points: Sequence[Any]) -> dict[str, Any]:
    if len(points) != 3:
        raise ValueError(f"triangle requires exactly three points, got {len(points)}")
    normalized = [normalize_point(point) for point in points]
    ab = _subtract(normalized[1], normalized[0])
    ac = _subtract(normalized[2], normalized[0])
    cross = _cross(ab, ac)
    double_area = _length(cross)
    normal = (0.0, 0.0, 0.0) if double_area == 0 else tuple(value / double_area for value in cross)
    return {
        "points": normalized,
        "area_mm2": double_area / 2.0,
        "normal": normal,
        "mean_z_mm": sum(point[2] for point in normalized) / 3.0,
    }


def _facets(mesh: Any) -> Iterable[Any]:
    facets = getattr(mesh, "Facets", None)
    if facets is None:
        raise ValueError("mesh has no Facets collection")
    return facets


def _cluster_by_z(items: list[dict[str, Any]], tolerance: float) -> list[list[dict[str, Any]]]:
    clusters: list[list[dict[str, Any]]] = []
    centers: list[float] = []
    for item in sorted(items, key=lambda entry: entry["mean_z_mm"]):
        z_value = item["mean_z_mm"]
        if not clusters or abs(z_value - centers[-1]) > tolerance:
            clusters.append([item])
            centers.append(z_value)
        else:
            clusters[-1].append(item)
            centers[-1] = sum(entry["mean_z_mm"] for entry in clusters[-1]) / len(clusters[-1])
    return clusters


def _bounds(points: Iterable[Point]) -> dict[str, float] | None:
    values = list(points)
    if not values:
        return None
    xs, ys, zs = zip(*values)
    return {
        "xmin": min(xs),
        "xmax": max(xs),
        "ymin": min(ys),
        "ymax": max(ys),
        "zmin": min(zs),
        "zmax": max(zs),
        "x_length": max(xs) - min(xs),
        "y_length": max(ys) - min(ys),
        "z_length": max(zs) - min(zs),
    }


def _component_groups(items: list[dict[str, Any]], tolerance: float) -> list[list[dict[str, Any]]]:
    """Group coplanar mesh triangles connected by a shared quantized edge."""

    def vertex_key(point: Point) -> tuple[int, int, int]:
        return tuple(round(value / tolerance) for value in point)  # type: ignore[return-value]

    keys = [{vertex_key(point) for point in item["points"]} for item in items]
    remaining = set(range(len(items)))
    groups: list[list[dict[str, Any]]] = []
    while remaining:
        seed = remaining.pop()
        stack = [seed]
        members = [seed]
        while stack:
            current = stack.pop()
            neighbors = [index for index in remaining if len(keys[current] & keys[index]) >= 2]
            for index in neighbors:
                remaining.remove(index)
                stack.append(index)
                members.append(index)
        groups.append([items[index] for index in members])
    return groups


def report_mesh(
    mesh: Any,
    z_tolerance_mm: float = 0.05,
    horizontal_angle_deg: float = 2.0,
    *,
    frame: str = "local",
    point_transform: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    if z_tolerance_mm <= 0:
        raise ValueError("z_tolerance_mm must be positive")
    if not 0 <= horizontal_angle_deg < 90:
        raise ValueError("horizontal_angle_deg must be in [0, 90)")

    all_triangles: list[dict[str, Any]] = []
    horizontal: list[dict[str, Any]] = []
    min_abs_normal_z = math.cos(math.radians(horizontal_angle_deg))

    for index, facet in enumerate(_facets(mesh)):
        raw_points = getattr(facet, "Points", facet)
        transformed = [point_transform(point) for point in raw_points] if point_transform else raw_points
        metrics = triangle_metrics(transformed)
        metrics["facet_index"] = index
        all_triangles.append(metrics)
        if abs(metrics["normal"][2]) >= min_abs_normal_z and metrics["area_mm2"] > 0:
            horizontal.append(metrics)

    levels: list[dict[str, Any]] = []
    for cluster in _cluster_by_z(horizontal, z_tolerance_mm):
        points = [point for entry in cluster for point in entry["points"]]
        total_area = sum(entry["area_mm2"] for entry in cluster)
        up_area = sum(entry["area_mm2"] for entry in cluster if entry["normal"][2] > 0)
        down_area = total_area - up_area
        component_groups = _component_groups(cluster, z_tolerance_mm)
        levels.append(
            {
                "z_mm": sum(entry["mean_z_mm"] * entry["area_mm2"] for entry in cluster) / total_area,
                "facet_count": len(cluster),
                "area_mm2": total_area,
                "upward_area_mm2": up_area,
                "downward_area_mm2": down_area,
                "bounds_mm": _bounds(points),
                "facet_indices": [entry["facet_index"] for entry in cluster],
                "component_count": len(component_groups),
                "components": [
                    {
                        "facet_indices": [entry["facet_index"] for entry in component],
                        "area_mm2": sum(entry["area_mm2"] for entry in component),
                        "bounds_mm": _bounds(point for entry in component for point in entry["points"]),
                    }
                    for component in component_groups
                ],
            }
        )

    levels.sort(key=lambda level: (level["z_mm"], -level["area_mm2"]))
    all_points = [point for triangle in all_triangles for point in triangle["points"]]
    return {
        "schema_version": "0.1",
        "report_type": "freecad-imported-mesh-surface-report",
        "frame": frame,
        "facet_count": len(all_triangles),
        "degenerate_facet_count": sum(entry["area_mm2"] == 0 for entry in all_triangles),
        "bounds_mm": _bounds(all_points),
        "horizontal_filter": {
            "angle_tolerance_deg": horizontal_angle_deg,
            "z_cluster_tolerance_mm": z_tolerance_mm,
        },
        "horizontal_facet_count": len(horizontal),
        "horizontal_levels": levels,
        "limitations": [
            "Facet winding determines upward versus downward normal.",
            "Candidate levels require comparison with the mating part and assembly intent.",
        ],
    }


def report_object(obj: Any, *, frame: str = "document", **kwargs: Any) -> dict[str, Any]:
    mesh = getattr(obj, "Mesh", None)
    if mesh is None:
        raise ValueError("object has no Mesh property")
    if frame not in {"local", "document"}:
        raise ValueError("frame must be 'local' or 'document'")
    placement = getattr(obj, "Placement", None)

    def transform(point: Any) -> Any:
        if frame == "local":
            return point
        if placement is None or not hasattr(placement, "multVec"):
            raise ValueError("document-frame report requires Object.Placement.multVec")
        try:
            return placement.multVec(point)
        except (TypeError, AttributeError):
            try:
                import FreeCAD as App  # type: ignore
            except ImportError as error:
                raise ValueError("tuple facet points require FreeCAD.Vector for placement transform") from error
            return placement.multVec(App.Vector(*normalize_point(point)))

    report = report_mesh(
        mesh,
        frame=frame,
        point_transform=transform if frame == "document" else None,
        **kwargs,
    )
    report["object"] = {
        "name": str(getattr(obj, "Name", "")),
        "label": str(getattr(obj, "Label", getattr(obj, "Name", ""))),
        "placement": str(placement) if placement is not None else None,
    }
    return report


def print_report(report: dict[str, Any]) -> str:
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    return rendered


if __name__ == "__main__":
    raise SystemExit("Import this script inside FreeCAD and call report_object() or report_mesh().")
