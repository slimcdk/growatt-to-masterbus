#!/usr/bin/env python3
"""Regression tests distilled from the ambient-light retention iterations."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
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


contacts = load_module("analyze_contacts", HERE / "analyze_contacts.py")
motion = load_module("motion_sweep", HERE / "motion_sweep.py")


class ContactRegressionTests(unittest.TestCase):
    def scenario(self, name: str):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    def test_v5_reproduces_unretained_directions(self):
        report = contacts.analyze_scenario(self.scenario("v5-snap-scenario.json"))
        self.assertEqual(report["unblocked_basis"], ["+Ty", "+Rz", "-Rz"])
        self.assertEqual(report["retention_screening"]["conclusion"], "not_retained")
        self.assertEqual(report["force_closure"]["conclusion"], "inconclusive")

    def test_v6_is_candidate_but_not_force_closure(self):
        report = contacts.analyze_scenario(self.scenario("v6-snap-scenario.json"))
        self.assertEqual(report["unblocked_basis"], [])
        self.assertEqual(report["retention_screening"]["conclusion"], "candidate")
        self.assertEqual(report["form_closure"]["conclusion"], "candidate")
        self.assertEqual(report["force_closure"]["conclusion"], "inconclusive")

    def test_missing_clearance_is_not_zero_contact(self):
        scenario = self.scenario("v5-snap-scenario.json")
        del scenario["contacts"][0]["clearance_mm"]
        with self.assertRaisesRegex(ValueError, "clearance_mm is required"):
            contacts.analyze_scenario(scenario)

    def test_v7_aggregate_requires_internal_interface(self):
        with self.assertRaisesRegex(ValueError, "verified internal interfaces"):
            contacts.analyze_scenario(self.scenario("v7-1-invalid-aggregate.json"))


class _ResultShape:
    def __init__(self, volume: float):
        self.Volume = volume


class _Obstacle:
    def __init__(self, fail: bool):
        self.fail = fail


class _Candidate:
    def translate(self, _vector):
        return None

    def common(self, obstacle):
        if obstacle.fail:
            raise RuntimeError("boolean failed")
        return _ResultShape(0.0)

    def distToShape(self, obstacle):
        if obstacle.fail:
            raise RuntimeError("distance failed")
        return (1.0, [], [])


class _Moving:
    def copy(self):
        return _Candidate()


class MotionSweepRegressionTests(unittest.TestCase):
    def test_unknown_boolean_is_inconclusive(self):
        previous = sys.modules.get("FreeCAD")
        sys.modules["FreeCAD"] = types.SimpleNamespace(Vector=lambda *values: values)
        try:
            report = motion.sweep_translation(
                _Moving(), [_Obstacle(True), _Obstacle(False)], [1, 0, 0], 0, 1, 1
            )
        finally:
            if previous is None:
                sys.modules.pop("FreeCAD", None)
            else:
                sys.modules["FreeCAD"] = previous
        self.assertFalse(report["complete"])
        self.assertEqual(report["conclusion"], "inconclusive")
        self.assertIsNone(report["samples"][0]["collision"])
        self.assertEqual(report["samples"][0]["obstacles"][0]["intersection"]["status"], "error")


if __name__ == "__main__":
    unittest.main()
