#!/usr/bin/env python3
"""Read-only probe for FreeCAD FEM Python adapters and external executables."""

from __future__ import annotations

import argparse
import importlib
import json
import platform
import shutil
from typing import Any, Callable


MODULES = (
    "FreeCAD",
    "Fem",
    "ObjectsFem",
    "femtools.ccxtools",
    "femmesh.gmshtools",
    "femsolver.run",
    "femsolver.calculix",
    "femsolver.elmer",
)

EXECUTABLES = ("FreeCADCmd", "freecadcmd", "ccx", "gmsh", "ElmerSolver", "ElmerGrid")


def probe_environment(
    find_executable: Callable[[str], str | None] = shutil.which,
    import_module: Callable[[str], Any] = importlib.import_module,
) -> dict[str, Any]:
    modules: dict[str, dict[str, Any]] = {}
    for name in MODULES:
        try:
            import_module(name)
            modules[name] = {"importable": True, "error": None}
        except Exception as error:  # Import errors vary across FreeCAD packages.
            modules[name] = {"importable": False, "error": f"{type(error).__name__}: {error}"}

    executables = {
        name: {"found": (path := find_executable(name)) is not None, "path": path}
        for name in EXECUTABLES
    }
    freecad_runtime = all(modules[name]["importable"] for name in ("FreeCAD", "Fem", "ObjectsFem"))
    calculix_adapter = modules["femtools.ccxtools"]["importable"]
    gmsh_adapter = modules["femmesh.gmshtools"]["importable"]
    calculix_executable = executables["ccx"]["found"]
    gmsh_executable = executables["gmsh"]["found"]
    ready = bool(
        freecad_runtime
        and calculix_adapter
        and gmsh_adapter
        and calculix_executable
        and gmsh_executable
    )
    return {
        "schema_version": "0.1",
        "report_type": "freecad-fem-capability-probe",
        "platform": platform.platform(),
        "modules": modules,
        "executables": executables,
        "capabilities": {
            "freecad_fem_runtime": freecad_runtime,
            "calculix_adapter": calculix_adapter,
            "calculix_executable": calculix_executable,
            "gmsh_adapter": gmsh_adapter,
            "gmsh_executable": gmsh_executable,
            "linear_static_beta_ready": ready,
            "elmer_adapter": modules["femsolver.elmer"]["importable"],
            "elmer_solver_executable": executables["ElmerSolver"]["found"],
            "elmer_grid_executable": executables["ElmerGrid"]["found"],
        },
        "claim_limit": "Adapter imports and executable presence are separate checks; this probe does not solve a FEM case.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    print(json.dumps(probe_environment(), indent=2 if args.pretty else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
