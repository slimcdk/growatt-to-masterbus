#!/usr/bin/env python3
"""Report whether an FDM process/material profile is ready for structural screening."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


REQUIRED_PATHS = (
    "material.manufacturer",
    "material.product",
    "material.polymer_family",
    "machine.model",
    "process.nozzle_diameter_mm",
    "process.layer_height_mm",
    "process.line_width_mm",
    "process.wall_count",
    "process.build_orientation",
    "process.infill.pattern",
    "process.infill.nominal_percent",
    "service.load_cases",
    "service.temperature_c",
    "service.duration",
    "service.cycles",
)


def _get(document: dict[str, Any], path: str) -> Any:
    value: Any = document
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _missing(value: Any) -> bool:
    return value is None or value == "" or value == []


def validate_profile(profile: dict[str, Any]) -> dict[str, Any]:
    missing = [path for path in REQUIRED_PATHS if _missing(_get(profile, path))]
    evidence = profile.get("property_evidence", [])
    if not isinstance(evidence, list):
        raise ValueError("property_evidence must be a list")

    usable_evidence: list[dict[str, Any]] = []
    matched_test_evidence: list[dict[str, Any]] = []
    evidence_gaps: list[str] = []
    for index, item in enumerate(evidence):
        if not isinstance(item, dict):
            evidence_gaps.append(f"property_evidence[{index}] must be an object")
            continue
        required = ("evidence_type", "source", "property", "value", "units", "specimen_orientation")
        absent = [field for field in required if _missing(item.get(field))]
        if absent:
            evidence_gaps.append(f"property_evidence[{index}] missing: {', '.join(absent)}")
            continue
        usable_evidence.append(item)
        if bool(item.get("process_match")) and item.get("evidence_type") in {"coupon", "part-test"}:
            matched_test_evidence.append(item)

    warnings: list[str] = []
    infill_percent = _get(profile, "process.infill.nominal_percent")
    if infill_percent is not None:
        infill = float(infill_percent)
        if not 0 <= infill <= 100:
            raise ValueError("process.infill.nominal_percent must be between 0 and 100")
        if infill < 100:
            warnings.append(
                "sparse infill requires explicit walls, calibrated effective properties, homogenization, or explicit lattice geometry"
            )
        else:
            warnings.append("100% infill remains process-dependent and anisotropic")

    cycles = _get(profile, "service.cycles")
    if cycles is not None and float(cycles) > 1:
        if not any("fatigue" in str(item.get("property", "")).lower() for item in usable_evidence):
            warnings.append("cyclic service is declared but no fatigue or cycle-test evidence is present")

    duration = str(_get(profile, "service.duration") or "").lower()
    if duration and duration not in {"instantaneous", "short", "short-term"}:
        if not any("creep" in str(item.get("property", "")).lower() for item in usable_evidence):
            warnings.append("sustained service is declared but no creep or dwell-test evidence is present")

    if missing:
        readiness = "INSUFFICIENT_PROFILE"
    elif not usable_evidence:
        readiness = "COUPON_REQUIRED"
    elif matched_test_evidence:
        readiness = "SCREENING_READY"
    else:
        readiness = "PRELIMINARY_ONLY"

    return {
        "schema_version": "0.1",
        "report_type": "fdm-material-evidence-readiness",
        "readiness": readiness,
        "missing_fields": missing,
        "evidence_gaps": evidence_gaps,
        "usable_evidence_count": len(usable_evidence),
        "process_matched_test_evidence_count": len(matched_test_evidence),
        "warnings": warnings,
        "claim_limit": "Readiness describes available evidence; it is not a structural safety verdict.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="profile JSON; read stdin when omitted")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    content = args.input.read_text(encoding="utf-8") if args.input else sys.stdin.read()
    try:
        report = validate_profile(json.loads(content))
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2 if args.pretty else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
