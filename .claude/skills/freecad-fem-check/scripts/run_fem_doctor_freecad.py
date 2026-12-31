#!/usr/bin/env python3
"""FreeCADCmd entry point for the FEM capability probe.

FreeCADCmd imports a Python file as a module instead of assigning
``__name__ == "__main__"``. Keep that runtime quirk in this tiny wrapper so
``fem_doctor.py`` remains safe to import from tests and other tools.
"""

from __future__ import annotations

import json

from fem_doctor import probe_environment


report = probe_environment()
summary = {
    "schema_version": report["schema_version"],
    "report_type": report["report_type"],
    "capabilities": report["capabilities"],
    "executables": report["executables"],
    "claim_limit": report["claim_limit"],
}
print(json.dumps(summary, indent=2, sort_keys=True))
