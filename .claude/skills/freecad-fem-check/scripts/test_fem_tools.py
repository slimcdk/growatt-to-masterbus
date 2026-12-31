#!/usr/bin/env python3

import importlib.util
import unittest
from pathlib import Path


def load(name: str):
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DOCTOR = load("fem_doctor")
AUDITOR = load("audit_fem_results")


class FemToolTests(unittest.TestCase):
    def test_doctor_distinguishes_adapter_and_executable(self):
        importable = set(DOCTOR.MODULES)

        def importer(name):
            if name in importable:
                return object()
            raise ImportError(name)

        def finder(name):
            return f"/test/{name}" if name in {"ccx", "gmsh"} else None

        report = DOCTOR.probe_environment(finder, importer)
        self.assertTrue(report["capabilities"]["linear_static_beta_ready"])
        self.assertTrue(report["capabilities"]["elmer_adapter"])
        self.assertFalse(report["capabilities"]["elmer_solver_executable"])

    def test_converged_cantilever_result(self):
        report = AUDITOR.audit_results(
            {
                "applied_force_n": [0, -10, 0],
                "reaction_force_n": [0, 10, 0],
                "force_balance_tolerance_relative": 0.01,
                "analytic_baseline": {
                    "quantity": "tip_displacement_mm",
                    "expected": 2.0,
                    "tolerance_relative": 0.05,
                },
                "mesh_change_tolerance_relative": 0.03,
                "mesh_runs": [
                    {"characteristic_size_mm": 4, "tip_displacement_mm": 1.90},
                    {"characteristic_size_mm": 2, "tip_displacement_mm": 1.98},
                    {"characteristic_size_mm": 1, "tip_displacement_mm": 2.00},
                ],
            }
        )
        self.assertEqual(report["status"], "fem_converged")

    def test_imbalance_prevents_converged_label(self):
        report = AUDITOR.audit_results(
            {
                "applied_force_n": [0, -10, 0],
                "reaction_force_n": [0, 8, 0],
                "analytic_baseline": {"quantity": "tip_displacement_mm", "expected": 2.0},
                "mesh_runs": [
                    {"characteristic_size_mm": 2, "tip_displacement_mm": 1.99},
                    {"characteristic_size_mm": 1, "tip_displacement_mm": 2.00},
                ],
            }
        )
        self.assertEqual(report["status"], "fem_preliminary")
        self.assertTrue(any("balance" in warning for warning in report["warnings"]))

    def test_raw_peak_stress_is_flagged(self):
        report = AUDITOR.audit_results(
            {
                "applied_force_n": [0, -10, 0],
                "reaction_force_n": [0, 10, 0],
                "analytic_baseline": {"quantity": "max_stress_mpa", "expected": 6.0},
                "mesh_runs": [
                    {"characteristic_size_mm": 2, "max_stress_mpa": 5.9},
                    {"characteristic_size_mm": 1, "max_stress_mpa": 6.0},
                ],
            }
        )
        self.assertEqual(report["status"], "fem_preliminary")
        self.assertTrue(any("singular" in warning for warning in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
