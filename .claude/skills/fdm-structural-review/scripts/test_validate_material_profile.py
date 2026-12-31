#!/usr/bin/env python3

import copy
import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("validate_material_profile.py")
SPEC = importlib.util.spec_from_file_location("validate_material_profile", SCRIPT)
assert SPEC and SPEC.loader
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)


BASE_PROFILE = {
    "material": {"manufacturer": "Example", "product": "PETG-X", "polymer_family": "PETG"},
    "machine": {"model": "Example Printer"},
    "process": {
        "nozzle_diameter_mm": 0.4,
        "layer_height_mm": 0.2,
        "line_width_mm": 0.45,
        "wall_count": 4,
        "build_orientation": "part Z equals build Z",
        "infill": {"pattern": "gyroid", "nominal_percent": 15},
    },
    "service": {
        "load_cases": ["static bending"],
        "temperature_c": "20..35",
        "duration": "short-term",
        "cycles": 1,
    },
    "property_evidence": [],
}


class MaterialProfileTests(unittest.TestCase):
    def test_empty_profile_is_insufficient(self):
        report = VALIDATOR.validate_profile({})
        self.assertEqual(report["readiness"], "INSUFFICIENT_PROFILE")
        self.assertIn("material.product", report["missing_fields"])

    def test_complete_profile_without_properties_requires_coupon(self):
        report = VALIDATOR.validate_profile(copy.deepcopy(BASE_PROFILE))
        self.assertEqual(report["readiness"], "COUPON_REQUIRED")
        self.assertTrue(any("sparse infill" in warning for warning in report["warnings"]))

    def test_datasheet_only_is_preliminary(self):
        profile = copy.deepcopy(BASE_PROFILE)
        profile["property_evidence"] = [
            {
                "evidence_type": "datasheet",
                "source": "https://example.invalid/datasheet",
                "property": "elastic_modulus",
                "value": 2000,
                "units": "MPa",
                "specimen_orientation": "unknown",
                "process_match": False,
            }
        ]
        report = VALIDATOR.validate_profile(profile)
        self.assertEqual(report["readiness"], "PRELIMINARY_ONLY")

    def test_process_matched_coupon_enables_screening_not_safety(self):
        profile = copy.deepcopy(BASE_PROFILE)
        profile["property_evidence"] = [
            {
                "evidence_type": "coupon",
                "source": "lab://batch-7/x-direction",
                "property": "elastic_modulus_x",
                "value": 950,
                "units": "MPa",
                "specimen_orientation": "same as part",
                "process_match": True,
                "test_method": "documented compression coupon",
            }
        ]
        report = VALIDATOR.validate_profile(profile)
        self.assertEqual(report["readiness"], "SCREENING_READY")
        self.assertIn("not a structural safety verdict", report["claim_limit"])


if __name__ == "__main__":
    unittest.main()
