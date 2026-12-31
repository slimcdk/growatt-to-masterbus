#!/usr/bin/env python3

import importlib.util
import math
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("mechanics_check.py")
SPEC = importlib.util.spec_from_file_location("mechanics_check", SCRIPT)
assert SPEC and SPEC.loader
MECHANICS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MECHANICS)


class MechanicsCheckTests(unittest.TestCase):
    def test_rectangular_cantilever_golden_case(self):
        report = MECHANICS.calculate(
            {
                "model": "rectangular_cantilever_force",
                "length_mm": 100,
                "width_mm": 10,
                "thickness_mm": 10,
                "force_n": 10,
                "elastic_modulus_mpa": 2000,
            }
        )
        self.assertAlmostEqual(report["results"]["second_moment_mm4"], 833.333333, places=5)
        self.assertAlmostEqual(report["results"]["root_stress_mpa"], 6.0)
        self.assertAlmostEqual(report["results"]["tip_deflection_mm"], 2.0)

    def test_short_snap_arm_emits_applicability_warning(self):
        report = MECHANICS.calculate(
            {
                "model": "rectangular_cantilever_deflection",
                "length_mm": 2.55,
                "width_mm": 6,
                "thickness_mm": 1.2,
                "deflection_mm": 0.2,
                "elastic_modulus_mpa": 2000,
            }
        )
        self.assertEqual(report["status"], "warning")
        self.assertLess(report["results"]["slenderness_l_over_h"], 10)
        self.assertTrue(any("L/h" in warning for warning in report["warnings"]))

    def test_circular_torsion_golden_case(self):
        report = MECHANICS.calculate(
            {
                "model": "circular_torsion",
                "diameter_mm": 10,
                "length_mm": 100,
                "torque_nmm": 100,
                "shear_modulus_mpa": 700,
            }
        )
        self.assertAlmostEqual(report["results"]["surface_shear_stress_mpa"], 0.5092958, places=6)
        self.assertAlmostEqual(report["results"]["twist_rad"], 0.014551, places=6)

    def test_allowable_without_source_is_not_used(self):
        report = MECHANICS.calculate(
            {
                "model": "axial",
                "force_n": 100,
                "area_mm2": 20,
                "length_mm": 100,
                "elastic_modulus_mpa": 2000,
                "allowable_mpa": 30,
            }
        )
        self.assertNotIn("factor_against_named_allowable", report["results"])
        self.assertEqual(report["status"], "warning")

    def test_euler_buckling_matches_known_value(self):
        report = MECHANICS.calculate(
            {
                "model": "euler_buckling",
                "elastic_modulus_mpa": 2000,
                "second_moment_mm4": 104.167,
                "length_mm": 200,
                "effective_length_factor": 1,
            }
        )
        self.assertTrue(math.isclose(report["results"]["ideal_critical_load_n"], 51.404, rel_tol=1e-4))


if __name__ == "__main__":
    unittest.main()
