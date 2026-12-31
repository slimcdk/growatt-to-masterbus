#!/usr/bin/env python3
"""Create a machine-readable geometry report from a FreeCAD document.

The module deliberately imports no FreeCAD package at import time, so its pure
report logic can be tested with small fake objects. Run it inside FreeCAD or
load it through an approved MCP Python execution tool:

    report = validate_document(App.ActiveDocument, expectations={...})
    print_report(report)

Expectation shape:

    {"objects": {"Box": {"valid": True, "closed": True,
      "solid_count": 1, "min_volume": 1,
      "bbox": {"x": 10, "y": 10, "z": 10, "tolerance": 0.01}}}}
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable


SCHEMA_VERSION = "0.1"


def _number(value: Any) -> float:
    if hasattr(value, "Value"):
        value = value.Value
    return float(value)


def _boolean_member(value: Any, name: str) -> bool | None:
    member = getattr(value, name, None)
    if member is None:
        return None
    try:
        return bool(member() if callable(member) else member)
    except Exception:
        return None


def _bbox(shape: Any) -> dict[str, float] | None:
    box = getattr(shape, "BoundBox", None)
    if box is None:
        return None
    try:
        return {
            "x": _number(box.XLength),
            "y": _number(box.YLength),
            "z": _number(box.ZLength),
            "xmin": _number(box.XMin),
            "ymin": _number(box.YMin),
            "zmin": _number(box.ZMin),
            "xmax": _number(box.XMax),
            "ymax": _number(box.YMax),
            "zmax": _number(box.ZMax),
        }
    except (AttributeError, TypeError, ValueError):
        return None


def _check(
    check_id: str,
    status: str,
    expected: Any,
    actual: Any,
    method: str,
    message: str,
) -> dict[str, Any]:
    return {
        "id": check_id,
        "status": status,
        "expected": expected,
        "actual": actual,
        "method": method,
        "message": message,
    }


def _equal_check(check_id: str, actual: Any, expected: Any, method: str) -> dict[str, Any]:
    passed = actual == expected
    return _check(
        check_id,
        "pass" if passed else "fail",
        expected,
        actual,
        method,
        "matches expectation" if passed else "does not match expectation",
    )


def _minimum_check(check_id: str, actual: float, minimum: float, method: str) -> dict[str, Any]:
    passed = actual >= minimum
    return _check(
        check_id,
        "pass" if passed else "fail",
        {"minimum": minimum},
        actual,
        method,
        "at or above minimum" if passed else "below minimum",
    )


def _bbox_checks(prefix: str, actual: dict[str, float] | None, expected: Any) -> list[dict[str, Any]]:
    if actual is None:
        return [
            _check(
                f"{prefix}.bbox",
                "not_tested",
                expected,
                None,
                "Shape.BoundBox",
                "bounding box unavailable",
            )
        ]

    if isinstance(expected, (list, tuple)) and len(expected) == 3:
        values = {"x": expected[0], "y": expected[1], "z": expected[2]}
        tolerance = 0.0
    elif isinstance(expected, dict):
        values = {axis: expected[axis] for axis in ("x", "y", "z") if axis in expected}
        tolerance = float(expected.get("tolerance", 0.0))
    else:
        return [
            _check(
                f"{prefix}.bbox",
                "fail",
                expected,
                actual,
                "Shape.BoundBox",
                "bbox expectation must be [x,y,z] or a mapping",
            )
        ]

    checks: list[dict[str, Any]] = []
    for axis, raw_expected in values.items():
        expected_value = float(raw_expected)
        actual_value = actual[axis]
        delta = abs(actual_value - expected_value)
        passed = delta <= tolerance
        checks.append(
            _check(
                f"{prefix}.bbox.{axis}",
                "pass" if passed else "fail",
                {"value": expected_value, "tolerance": tolerance, "unit": "mm"},
                {"value": actual_value, "delta": delta, "unit": "mm"},
                f"Shape.BoundBox.{axis.upper()}Length",
                "within tolerance" if passed else "outside tolerance",
            )
        )
    return checks


def validate_object(
    obj: Any,
    expectation: dict[str, Any] | None = None,
    *,
    strict_printable: bool = False,
) -> dict[str, Any]:
    expectation = expectation or {}
    name = str(getattr(obj, "Name", "<unnamed>"))
    label = str(getattr(obj, "Label", name))
    shape = getattr(obj, "Shape", None)
    checks: list[dict[str, Any]] = []

    if shape is None:
        checks.append(_check(f"{name}.shape", "fail", "shape", None, "Object.Shape", "shape missing"))
        return {
            "name": name,
            "label": label,
            "type_id": str(getattr(obj, "TypeId", "")),
            "observed": {},
            "checks": checks,
        }

    is_null = _boolean_member(shape, "isNull")
    valid = _boolean_member(shape, "isValid")
    closed = _boolean_member(shape, "isClosed")
    solids = getattr(shape, "Solids", [])
    try:
        solid_count = len(solids)
    except TypeError:
        solid_count = 0
    try:
        volume = _number(getattr(shape, "Volume", 0.0))
    except (TypeError, ValueError):
        volume = 0.0
    bbox = _bbox(shape)

    observed = {
        "shape_type": str(getattr(shape, "ShapeType", "")),
        "is_null": is_null,
        "valid": valid,
        "closed": closed,
        "solid_count": solid_count,
        "volume_mm3": volume,
        "bbox_mm": bbox,
    }

    if is_null is not None:
        checks.append(_equal_check(f"{name}.non_null", is_null, False, "Shape.isNull()"))
    if "valid" in expectation or strict_printable:
        expected_valid = bool(expectation.get("valid", True))
        checks.append(_equal_check(f"{name}.valid", valid, expected_valid, "Shape.isValid()"))
    elif valid is False:
        checks.append(_check(f"{name}.valid", "warning", True, False, "Shape.isValid()", "shape is invalid"))
    if "closed" in expectation or strict_printable:
        expected_closed = bool(expectation.get("closed", True))
        checks.append(_equal_check(f"{name}.closed", closed, expected_closed, "Shape.isClosed()"))
    if "solid_count" in expectation or strict_printable:
        expected_solids = int(expectation.get("solid_count", 1))
        checks.append(
            _equal_check(
                f"{name}.solid_count",
                solid_count,
                expected_solids,
                "len(Shape.Solids)",
            )
        )
    if "min_volume" in expectation:
        checks.append(
            _minimum_check(
                f"{name}.volume",
                volume,
                float(expectation["min_volume"]),
                "Shape.Volume",
            )
        )
    elif strict_printable:
        checks.append(
            _check(
                f"{name}.volume",
                "pass" if volume > 0 else "fail",
                {"minimum_exclusive": 0},
                volume,
                "Shape.Volume",
                "positive volume" if volume > 0 else "non-positive volume",
            )
        )
    elif volume <= 0:
        checks.append(
            _check(f"{name}.volume", "warning", {"minimum_exclusive": 0}, volume, "Shape.Volume", "non-positive volume")
        )
    if "shape_type" in expectation:
        checks.append(
            _equal_check(
                f"{name}.shape_type",
                observed["shape_type"],
                str(expectation["shape_type"]),
                "Shape.ShapeType",
            )
        )
    if "bbox" in expectation:
        checks.extend(_bbox_checks(name, bbox, expectation["bbox"]))

    return {
        "name": name,
        "label": label,
        "type_id": str(getattr(obj, "TypeId", "")),
        "observed": observed,
        "checks": checks,
    }


def _shape_objects(document: Any) -> Iterable[Any]:
    for obj in getattr(document, "Objects", []):
        if hasattr(obj, "Shape"):
            yield obj


def validate_document(
    document: Any,
    expectations: dict[str, Any] | None = None,
    object_names: Iterable[str] | None = None,
) -> dict[str, Any]:
    if document is None:
        raise ValueError("document is required")

    expectations = expectations or {}
    object_expectations = expectations.get("objects", expectations)
    reserved_keys = {"assumptions", "untested_risks", "scope"}
    object_expectations = {
        key: value
        for key, value in object_expectations.items()
        if key not in reserved_keys and isinstance(value, dict)
    }
    selected = set(object_names or [])
    explicit_scope = bool(selected or object_expectations)
    if not selected and object_expectations:
        selected.update(object_expectations)

    document_checks: list[dict[str, Any]] = []
    recompute = getattr(document, "recompute", None)
    if callable(recompute):
        try:
            recompute()
            document_checks.append(
                _check("document.recompute", "pass", "no exception", "completed", "Document.recompute()", "")
            )
        except Exception as error:
            document_checks.append(
                _check(
                    "document.recompute",
                    "fail",
                    "no exception",
                    type(error).__name__,
                    "Document.recompute()",
                    str(error),
                )
            )

    state_errors: list[dict[str, Any]] = []
    for obj in getattr(document, "Objects", []):
        states = [str(state) for state in (getattr(obj, "State", []) or [])]
        bad = [state for state in states if "Error" in state or "Invalid" in state]
        if bad:
            state_errors.append({"object": str(getattr(obj, "Name", "")), "states": bad})
    document_checks.append(
        _check(
            "document.object_states",
            "pass" if not state_errors else "fail",
            [],
            state_errors,
            "DocumentObject.State scan",
            "" if not state_errors else "one or more objects report Error/Invalid state",
        )
    )
    if not explicit_scope:
        document_checks.append(
            _check(
                "document.validation_scope",
                "not_tested",
                "explicit printable object expectations or object_names",
                None,
                "validator input",
                "no printable validation scope was supplied",
            )
        )
    objects = list(_shape_objects(document))
    if selected:
        objects = [
            obj
            for obj in objects
            if str(getattr(obj, "Name", "")) in selected or str(getattr(obj, "Label", "")) in selected
        ]

    object_reports: list[dict[str, Any]] = []
    matched_expectations: set[str] = set()
    for obj in objects:
        name = str(getattr(obj, "Name", ""))
        label = str(getattr(obj, "Label", name))
        key = name if name in object_expectations else label if label in object_expectations else None
        if key:
            matched_expectations.add(key)
        expectation = object_expectations.get(key, {}) if key else {}
        strict_printable = explicit_scope and bool(expectation.get("printable", True))
        object_reports.append(
            validate_object(obj, expectation, strict_printable=strict_printable)
        )

    missing_checks = [
        _check(
            f"{key}.exists",
            "fail",
            True,
            False,
            "document object lookup",
            "expected object not found",
        )
        for key in object_expectations
        if key not in matched_expectations
    ]
    checks = document_checks + [check for item in object_reports for check in item["checks"]] + missing_checks
    summary = {status: sum(check["status"] == status for check in checks) for status in ("pass", "fail", "warning", "not_tested")}
    if summary["fail"]:
        status = "fail"
    elif summary["warning"] or summary["not_tested"]:
        status = "warning"
    else:
        status = "pass"

    return {
        "schema_version": SCHEMA_VERSION,
        "report_type": "freecad-model-validation",
        "subject": {
            "document": str(getattr(document, "Name", "")),
            "label": str(getattr(document, "Label", getattr(document, "Name", ""))),
            "path": str(getattr(document, "FileName", "")) or None,
        },
        "evidence_level": "geometry",
        "status": status,
        "summary": summary,
        "objects": object_reports,
        "checks": checks,
        "scope": expectations.get("scope", "explicit-printable-objects" if explicit_scope else "inventory-only"),
        "assumptions": list(expectations.get("assumptions", [])),
        "untested_risks": list(expectations.get("untested_risks", [])),
        "artifacts": [],
    }


def print_report(
    report: dict[str, Any],
    output: str | Path | None = None,
    *,
    force: bool = False,
) -> str:
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if output is not None:
        path = Path(output)
        if path.exists() and not force:
            raise FileExistsError(f"refusing to overwrite existing report: {path}")
        path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return rendered


def main(
    document: Any = None,
    expectations: dict[str, Any] | None = None,
    output: str | Path | None = None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    if document is None:
        try:
            import FreeCAD as App  # type: ignore
        except ImportError as error:
            raise RuntimeError("run this script inside FreeCAD or pass a document object") from error
        document = App.ActiveDocument
    report = validate_document(document, expectations=expectations)
    print_report(report, output=output, force=force)
    return report


if __name__ == "__main__":
    main()
