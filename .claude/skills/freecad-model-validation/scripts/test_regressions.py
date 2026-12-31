#!/usr/bin/env python3
"""Pure-Python failure-boundary and evidence-precedence regressions."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parent / "tests" / "fixtures"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validator = load_module("validate_document", HERE / "validate_document.py")
evidence = load_module("reconcile_evidence", HERE / "reconcile_evidence.py")


class _Shape:
    ShapeType = "Shell"
    Solids = []
    Volume = 10.0

    def isNull(self):
        return False

    def isValid(self):
        return True

    def isClosed(self):
        return False


class _Object:
    Name = "OpenShell"
    Label = "Open shell"
    TypeId = "Part::Feature"
    State = []
    Shape = _Shape()


class _Document:
    Name = "Fixture"
    Label = "Fixture"
    FileName = ""

    def __init__(self, objects):
        self.Objects = objects

    def recompute(self):
        return None


class ValidationBoundaryTests(unittest.TestCase):
    def test_empty_document_is_not_a_pass(self):
        report = validator.validate_document(_Document([]))
        self.assertEqual(report["status"], "warning")
        scope = next(check for check in report["checks"] if check["id"] == "document.validation_scope")
        self.assertEqual(scope["status"], "not_tested")

    def test_open_shell_fails_explicit_printable_scope(self):
        report = validator.validate_document(_Document([_Object()]), object_names=["OpenShell"])
        self.assertEqual(report["status"], "fail")
        by_id = {check["id"]: check for check in report["checks"]}
        self.assertEqual(by_id["OpenShell.closed"]["status"], "fail")
        self.assertEqual(by_id["OpenShell.solid_count"]["status"], "fail")

    def test_report_writer_refuses_unrequested_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output = Path(temporary_directory) / "report.json"
            output.write_text("existing\n", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                validator.print_report({"status": "pass"}, output=output)
            validator.print_report({"status": "pass"}, output=output, force=True)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), {"status": "pass"})


class EvidencePrecedenceTests(unittest.TestCase):
    def load(self, name: str):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    def test_physical_failure_overrides_geometry_and_candidate(self):
        report = evidence.reconcile_reports(
            [
                self.load("v7-1-geometry-result.json"),
                self.load("v7-1-analytic-result.json"),
                self.load("v7-1-physical-result.json"),
            ],
            scope="v7.1 PCB retention",
        )
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["verdict"], "not_retained")
        self.assertEqual(report["authoritative_gate"], 2)
        self.assertTrue(report["gates"][0]["historical"])
        self.assertTrue(report["gates"][1]["historical"])
        self.assertFalse(report["gates"][2]["historical"])


if __name__ == "__main__":
    unittest.main()
