#!/usr/bin/env python3
"""Machine-check the FDM-bracket and normalized FEM-cantilever evaluations."""

from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parent.parent
SKILLS_ROOT = SKILL.parent
FIXTURES = SKILL / "tests" / "fixtures"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mechanics = load("mechanics_check", SKILLS_ROOT / "mechanical-strength-review" / "scripts" / "mechanics_check.py")
material = load("validate_material_profile", SKILLS_ROOT / "fdm-structural-review" / "scripts" / "validate_material_profile.py")
fem = load("audit_fem_results", SKILLS_ROOT / "freecad-fem-check" / "scripts" / "audit_fem_results.py")


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class EvaluationTaskTests(unittest.TestCase):
    def test_fdm_bracket_stops_at_coupon_required(self):
        screening = mechanics.calculate(fixture("fdm-bracket-mechanics.json"))
        readiness = material.validate_profile(fixture("fdm-bracket-profile.json"))
        self.assertAlmostEqual(screening["results"]["root_stress_mpa"], 10.0)
        self.assertAlmostEqual(screening["results"]["tip_deflection_mm"], 4.0)
        self.assertNotIn("factor_against_named_allowable", screening["results"])
        self.assertEqual(readiness["readiness"], "COUPON_REQUIRED")

    def test_normalized_fem_cantilever_meets_audit_contract(self):
        report = fem.audit_results(fixture("fem-cantilever-normalized.json"))
        self.assertEqual(report["status"], "fem_converged")
        self.assertEqual(report["warnings"], [])


if __name__ == "__main__":
    unittest.main()
