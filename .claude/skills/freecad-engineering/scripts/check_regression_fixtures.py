#!/usr/bin/env python3
"""Run the portable pure-Python regressions owned by the engineering bundle."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


SKILLS_ROOT = Path(__file__).resolve().parents[2]
TESTS = [
    SKILLS_ROOT / "freecad-engineering" / "scripts" / "test_evaluation_tasks.py",
    SKILLS_ROOT / "mechanical-constraint-analysis" / "scripts" / "test_regressions.py",
    SKILLS_ROOT / "freecad-model-validation" / "scripts" / "test_regressions.py",
    SKILLS_ROOT / "freecad-imported-geometry-audit" / "scripts" / "test_mesh_surface_report.py",
    SKILLS_ROOT / "mechanical-strength-review" / "scripts" / "test_mechanics_check.py",
    SKILLS_ROOT / "fdm-structural-review" / "scripts" / "test_validate_material_profile.py",
    SKILLS_ROOT / "freecad-fem-check" / "scripts" / "test_fem_tools.py",
]


def main() -> int:
    missing = [str(path) for path in TESTS if not path.is_file()]
    if missing:
        print("Missing regression scripts:", *missing, sep="\n  ", file=sys.stderr)
        return 2
    for path in TESTS:
        print(f"==> {path.parent.parent.name}: {path.name}")
        completed = subprocess.run([sys.executable, str(path)], check=False)
        if completed.returncode:
            return completed.returncode
    print(f"All {len(TESTS)} regression suites passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
