#!/usr/bin/env python3
"""Reconcile scoped CAD/engineering reports without erasing their history."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable


LEVEL_ORDER = {
    "metadata": 0,
    "geometry": 1,
    "analytic-screening": 2,
    "kinematic-sweep": 3,
    "fem-validated": 4,
    "coupon": 5,
    "physical-test": 6,
    "physical prototype": 6,
}


def _level(report: dict[str, Any]) -> str:
    value = str(report.get("evidence_level", "metadata"))
    return "physical-test" if value == "physical prototype" else value


def _verdict(report: dict[str, Any]) -> str:
    physical = str(report.get("conclusion", ""))
    if physical:
        return physical
    screening = report.get("retention_screening")
    if isinstance(screening, dict) and screening.get("conclusion"):
        return str(screening["conclusion"])
    form_closure = report.get("form_closure")
    if isinstance(form_closure, dict) and form_closure.get("conclusion"):
        return str(form_closure["conclusion"])
    return str(report.get("status", "not_tested"))


def _subject(report: dict[str, Any]) -> str | None:
    subject = report.get("subject")
    if isinstance(subject, dict):
        return str(subject.get("id") or subject.get("document") or subject.get("path") or "") or None
    return str(report.get("revision") or report.get("body") or "") or None


def reconcile_reports(reports: Iterable[dict[str, Any]], *, scope: str) -> dict[str, Any]:
    normalized: list[dict[str, Any]] = []
    for index, report in enumerate(reports):
        level = _level(report)
        if level not in LEVEL_ORDER:
            raise ValueError(f"reports[{index}] has unsupported evidence_level: {level!r}")
        normalized.append(
            {
                "index": index,
                "report_type": report.get("report_type", "legacy-physical-result"),
                "subject": _subject(report),
                "evidence_level": level,
                "verdict": _verdict(report),
                "supersedes": report.get("supersedes"),
            }
        )

    if not normalized:
        return {
            "schema_version": "0.1",
            "report_type": "freecad-evidence-verdict",
            "scope": scope,
            "status": "not_tested",
            "verdict": "inconclusive",
            "authoritative_gate": None,
            "gates": [],
        }

    failures = [
        gate
        for gate in normalized
        if gate["verdict"] in {"fail", "not_retained", "setup_failed", "solver_failed"}
    ]
    physical_failures = [gate for gate in failures if gate["evidence_level"] == "physical-test"]
    if physical_failures:
        authoritative = physical_failures[-1]
        status = "fail"
        verdict = "not_retained"
    elif failures:
        authoritative = max(failures, key=lambda gate: LEVEL_ORDER[gate["evidence_level"]])
        status = "fail"
        verdict = authoritative["verdict"]
    else:
        authoritative = max(normalized, key=lambda gate: LEVEL_ORDER[gate["evidence_level"]])
        if any(gate["verdict"] in {"candidate", "inconclusive", "warning", "not_tested"} for gate in normalized):
            status = "warning"
            verdict = "candidate" if all(gate["verdict"] == "candidate" for gate in normalized) else "inconclusive"
        else:
            status = "pass"
            verdict = "pass"

    for gate in normalized:
        gate["historical"] = bool(
            physical_failures
            and gate["index"] != authoritative["index"]
            and LEVEL_ORDER[gate["evidence_level"]] < LEVEL_ORDER["physical-test"]
        )

    return {
        "schema_version": "0.1",
        "report_type": "freecad-evidence-verdict",
        "scope": scope,
        "status": status,
        "verdict": verdict,
        "authoritative_gate": authoritative["index"],
        "gates": normalized,
        "rule": "A relevant physical failure overrides lower-level positive or candidate evidence; historical reports are retained.",
    }


def _load(path: Path) -> tuple[dict[str, Any], str]:
    content = path.read_bytes()
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError(f"report must be a JSON object: {path}")
    return value, hashlib.sha256(content).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--scope", required=True, help="interface or readiness decision being reconciled")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--force", action="store_true")
    options = parser.parse_args()

    loaded = [_load(path) for path in options.reports]
    verdict = reconcile_reports((item[0] for item in loaded), scope=options.scope)
    for gate, path, (_, digest) in zip(verdict["gates"], options.reports, loaded):
        gate["artifact"] = str(path)
        gate["sha256"] = digest

    rendered = json.dumps(verdict, indent=2, sort_keys=True) + "\n"
    if options.output:
        if options.output.exists() and not options.force:
            parser.error(f"output exists; pass --force to replace it: {options.output}")
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
