#!/usr/bin/env python3
"""Probe the laptop-stand native FreeCAD regression on a disposable FCStd copy."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any


def quantity_value(value: Any) -> float:
    return float(value.Value if hasattr(value, "Value") else value)


def bad_states(doc: Any) -> list[dict[str, Any]]:
    result = []
    for obj in doc.Objects:
        states = [str(state) for state in (getattr(obj, "State", []) or [])]
        bad = [state for state in states if "Error" in state or "Invalid" in state]
        if bad:
            result.append({"object": obj.Name, "states": bad})
    return result


def check_state(doc: Any, expected_width: float, expected_slots: list[float]) -> dict[str, Any]:
    sheet = doc.getObject("Parameters")
    body = doc.getObject("StandBody")
    tip = doc.getObject("OuterBlendPad")
    sketches = [doc.getObject(name) for name in ("BaseSketch", "WallProfileSketch", "OuterBlendSketch")]
    pads = [doc.getObject(name) for name in ("BasePad", "WallPad", "OuterBlendPad")]
    required = [sheet, body, tip, *sketches, *pads]
    if any(item is None for item in required):
        return {"pass": False, "reason": "required native objects are missing"}

    slot_aliases = ["DellSlotWidth", "MacSlotWidth", "KeyboardSlotWidth"]
    slot_values = [quantity_value(sheet.get(sheet.getCellFromAlias(alias))) for alias in slot_aliases]
    shape = tip.Shape
    checks = {
        "spreadsheet_type": sheet.TypeId == "Spreadsheet::Sheet",
        "body_type": body.TypeId == "PartDesign::Body",
        "tip": getattr(body.Tip, "Name", None) == "OuterBlendPad",
        "sketch_types": all(sketch.TypeId == "Sketcher::SketchObject" for sketch in sketches),
        "sketch_fully_constrained": all(bool(getattr(sketch, "FullyConstrained", False)) for sketch in sketches),
        "sketch_expressions": all(len(getattr(sketch, "ExpressionEngine", [])) > 0 for sketch in sketches),
        "pad_types": all(pad.TypeId == "PartDesign::Pad" for pad in pads),
        "object_states": not bad_states(doc),
        "shape_non_null": not shape.isNull(),
        "shape_valid": shape.isValid(),
        "shape_closed": shape.isClosed(),
        "solid_count": len(shape.Solids) == 1,
        "bbox_width": abs(shape.BoundBox.YLength - expected_width) <= 1e-5,
        "slot_widths": all(abs(actual - expected) <= 1e-5 for actual, expected in zip(slot_values, expected_slots)),
    }
    return {
        "pass": all(checks.values()),
        "checks": checks,
        "observed": {"bbox_y_mm": shape.BoundBox.YLength, "slot_widths_mm": slot_values},
        "errors": bad_states(doc),
    }


def main() -> int:
    model_arguments = [Path(value) for value in sys.argv[1:] if value.lower().endswith(".fcstd")]
    if len(model_arguments) != 1:
        print(
            "usage: FreeCADCmd freecad_native_model_probe.py --pass /path/to/laptop_stand_v4.FCStd "
            f"(argv={sys.argv!r})",
            file=sys.stderr,
        )
        return 2
    source = model_arguments[0].expanduser().resolve()
    if not source.is_file():
        print(f"FCStd not found: {source}", file=sys.stderr)
        return 2

    try:
        import FreeCAD as App  # type: ignore
    except ImportError as error:
        print(f"Run inside FreeCADCmd: {error}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="freecad-native-regression-") as temp_dir:
        copy_path = Path(temp_dir) / source.name
        shutil.copy2(source, copy_path)
        doc = App.openDocument(str(copy_path))
        try:
            doc.recompute()
            baseline = check_state(doc, 155.0, [25.0, 17.0, 8.0])
            sheet = doc.getObject("Parameters")
            cell = sheet.getCellFromAlias("DeviceClearance")
            original = str(sheet.get(cell))
            sheet.set(cell, "3 mm")
            doc.recompute()
            perturbed = check_state(doc, 158.0, [26.0, 18.0, 9.0])
            sheet.set(cell, original)
            doc.recompute()
            restored = check_state(doc, 155.0, [25.0, 17.0, 8.0])
            doc.save()
        finally:
            App.closeDocument(doc.Name)

        reopened = App.openDocument(str(copy_path))
        try:
            reopened.recompute()
            roundtrip = check_state(reopened, 155.0, [25.0, 17.0, 8.0])
        finally:
            App.closeDocument(reopened.Name)

    report = {
        "schema_version": "0.1",
        "report_type": "freecad-native-model-regression",
        "source": str(source),
        "status": "pass" if all(item["pass"] for item in (baseline, perturbed, restored, roundtrip)) else "fail",
        "baseline": baseline,
        "perturbed_2_to_3_mm": perturbed,
        "restored": restored,
        "save_reopen": roundtrip,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
else:
    # FreeCADCmd imports a Python file as a module. This file is an entry point,
    # not a library, so execute explicitly under that runtime convention.
    _return_code = main()
    if _return_code:
        raise RuntimeError(f"native model probe failed with exit code {_return_code}")
