#!/usr/bin/env python3
"""Regression tests for frame handling and coplanar connectivity."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("mesh_surface_report", HERE / "mesh_surface_report.py")
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("cannot load mesh_surface_report.py")
reporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reporter)


class _Facet:
    def __init__(self, *points):
        self.Points = points


class _Mesh:
    Facets = [
        _Facet((0, 0, 0), (1, 0, 0), (1, 1, 0)),
        _Facet((0, 0, 0), (1, 1, 0), (0, 1, 0)),
        _Facet((10, 0, 0), (11, 0, 0), (11, 1, 0)),
        _Facet((10, 0, 0), (11, 1, 0), (10, 1, 0)),
    ]


class _Placement:
    def multVec(self, point):
        return point[0] + 2, point[1] - 3, point[2] + 5

    def __str__(self):
        return "translation(2,-3,5)"


class _Object:
    Name = "ImportedMesh"
    Label = "Imported mesh"
    Mesh = _Mesh()
    Placement = _Placement()


class MeshReportTests(unittest.TestCase):
    def test_document_frame_and_disconnected_components(self):
        local = reporter.report_object(_Object(), frame="local")
        world = reporter.report_object(_Object(), frame="document")
        self.assertAlmostEqual(local["horizontal_levels"][0]["z_mm"], 0.0)
        self.assertAlmostEqual(world["horizontal_levels"][0]["z_mm"], 5.0)
        self.assertEqual(world["horizontal_levels"][0]["component_count"], 2)
        self.assertEqual(world["frame"], "document")
        self.assertEqual(world["object"]["placement"], "translation(2,-3,5)")


if __name__ == "__main__":
    unittest.main()
