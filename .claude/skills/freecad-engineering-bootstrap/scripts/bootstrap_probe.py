#!/usr/bin/env python3
"""Read-only inventory for a portable FreeCAD + MCP setup."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, Iterable


_SOLVER_COMMANDS = ("ccx", "gmsh", "ElmerSolver", "ElmerGrid")


def _command_path(name: str) -> str | None:
    return shutil.which(name)


def _run(command: list[str], timeout: float = 5.0) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        output = (completed.stdout or completed.stderr).strip()
        return {
            "command": command,
            "returncode": completed.returncode,
            "output": output[:2000],
        }
    except (OSError, subprocess.SubprocessError) as error:
        return {"command": command, "error": str(error)}


def _flatpak_solver_paths(flatpak: str) -> dict[str, str | None]:
    names = " ".join(_SOLVER_COMMANDS)
    script = (
        f"for item in {names}; do "
        'path=$(command -v "$item" 2>/dev/null || true); '
        'printf "%s\\t%s\\n" "$item" "$path"; '
        "done"
    )
    probe = _run(
        [flatpak, "run", "--command=sh", "org.freecad.FreeCAD", "-c", script],
        timeout=10.0,
    )
    paths = {name: None for name in _SOLVER_COMMANDS}
    if probe.get("returncode") == 0:
        for line in probe.get("output", "").splitlines():
            name, separator, path = line.partition("\t")
            if separator and name in paths:
                paths[name] = path or None
    return paths


def _freecad_commands() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    for name in ("FreeCADCmd", "freecadcmd", "FreeCAD", "freecad"):
        path = _command_path(name)
        if path and path not in seen:
            seen.add(path)
            found.append({"kind": "native", "path": path, "command": [path]})

    mac_path = Path("/Applications/FreeCAD.app/Contents/MacOS/FreeCADCmd")
    if mac_path.is_file() and str(mac_path) not in seen:
        found.append({"kind": "macos-app", "path": str(mac_path), "command": [str(mac_path)]})

    flatpak = _command_path("flatpak")
    if flatpak:
        info = _run([flatpak, "info", "org.freecad.FreeCAD"], timeout=4.0)
        if info.get("returncode") == 0:
            found.append(
                {
                    "kind": "flatpak",
                    "path": flatpak,
                    "command": [flatpak, "run", "--command=FreeCADCmd", "org.freecad.FreeCAD"],
                    "runtime_solver_paths": _flatpak_solver_paths(flatpak),
                }
            )

    return found


def _probe_user_app_data(candidate: dict[str, Any]) -> dict[str, Any]:
    marker = "__FREECAD_USER_APP_DATA__="
    code = f'import FreeCAD as App; print("{marker}" + App.ConfigGet("UserAppData"))'
    probe = _run(candidate["command"] + ["-c", code], timeout=10.0)
    value = None
    for line in probe.get("output", "").splitlines():
        if line.startswith(marker):
            value = line.removeprefix(marker).strip() or None
    return {"path": value, "probe": probe, "verified": value is not None}


def _candidate_data_dirs() -> list[Path]:
    home = Path.home()
    system = platform.system()
    candidates: list[Path] = []

    if system == "Linux":
        xdg_data = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share"))
        candidates.extend(
            [
                xdg_data / "FreeCAD",
                home / ".FreeCAD",
                home / ".var" / "app" / "org.freecad.FreeCAD" / "data" / "FreeCAD",
            ]
        )
    elif system == "Darwin":
        candidates.extend(
            [
                home / "Library" / "Application Support" / "FreeCAD",
                home / "Library" / "Preferences" / "FreeCAD",
            ]
        )
    elif system == "Windows":
        appdata = os.environ.get("APPDATA")
        local = os.environ.get("LOCALAPPDATA")
        if appdata:
            candidates.append(Path(appdata) / "FreeCAD")
        if local:
            candidates.append(Path(local) / "FreeCAD")

    unique: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def _addon_matches(data_dirs: Iterable[Path]) -> list[str]:
    matches: list[str] = []
    for data_dir in data_dirs:
        roots = [data_dir / "Mod"]
        if data_dir.is_dir():
            roots.extend(path / "Mod" for path in data_dir.glob("v*-*") if path.is_dir())
        for root in roots:
            if not root.is_dir():
                continue
            for child in root.iterdir():
                if child.is_dir() and "mcp" in child.name.lower():
                    matches.append(str(child))
    return sorted(set(matches))


def collect_probe(run_versions: bool = True) -> dict[str, Any]:
    tools = {
        name: _command_path(name)
        for name in (
            "python3",
            "python",
            "uv",
            "uvx",
            "git",
            "codex",
            "claude",
            "node",
            "npm",
            "ccx",
            "gmsh",
            "ElmerSolver",
            "ElmerGrid",
        )
    }
    freecad = _freecad_commands()
    if run_versions:
        for candidate in freecad:
            candidate["version_probe"] = _run(candidate["command"] + ["--version"])

    probed_data_dirs: list[Path] = []
    for candidate in freecad:
        result = _probe_user_app_data(candidate)
        candidate["user_app_data"] = result
        if result["path"]:
            probed_data_dirs.append(Path(result["path"]))

    data_dirs: list[Path] = []
    seen_data_dirs: set[str] = set()
    for path in [*probed_data_dirs, *_candidate_data_dirs()]:
        if str(path) not in seen_data_dirs:
            seen_data_dirs.add(str(path))
            data_dirs.append(path)
    return {
        "schema_version": "0.1",
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "tools": tools,
        "host_solver_backends": {
            "calculix": {
                "binary": tools["ccx"],
                "role": "structural baseline",
                "required_for_linear_static_beta": True,
            },
            "gmsh": {
                "binary": tools["gmsh"],
                "role": "mesh generator",
                "required_for_linear_static_beta": True,
            },
            "elmer": {
                "solver_binary": tools["ElmerSolver"],
                "grid_binary": tools["ElmerGrid"],
                "role": "optional multiphysics backend",
                "required_for_linear_static_beta": False,
            },
        },
        "freecad_candidates": freecad,
        "freecad_data_candidates": [
            {"path": str(path), "exists": path.exists()} for path in data_dirs
        ],
        "mcp_addon_candidates": _addon_matches(data_dirs),
        "notes": [
            "No network requests or installations were performed.",
            "Candidate data paths must be confirmed from the installed FreeCAD before writing.",
            "A verified freecad_candidates[].user_app_data.path comes from FreeCAD ConfigGet('UserAppData').",
            "Host solver paths do not prove that a Flatpak FreeCAD sandbox can execute them.",
        ],
    }


def _human(report: dict[str, Any]) -> str:
    lines = [
        f"Platform: {report['platform']['system']} {report['platform']['release']} ({report['platform']['machine']})",
        "Tools:",
    ]
    for name, path in report["tools"].items():
        lines.append(f"  {name}: {path or 'not found'}")
    lines.append("FreeCAD candidates:")
    if report["freecad_candidates"]:
        for item in report["freecad_candidates"]:
            version = item.get("version_probe", {}).get("output", "not probed")
            lines.append(f"  {item['kind']}: {' '.join(item['command'])} [{version}]")
            runtime_solvers = item.get("runtime_solver_paths")
            if runtime_solvers:
                lines.extend(
                    f"    runtime {name}: {path or 'not found'}"
                    for name, path in runtime_solvers.items()
                )
    else:
        lines.append("  none detected")
    lines.append("Host solver backends:")
    solver_backends = report["host_solver_backends"]
    lines.append(f"  CalculiX: {solver_backends['calculix']['binary'] or 'not found'}")
    lines.append(f"  Gmsh: {solver_backends['gmsh']['binary'] or 'not found'}")
    elmer = solver_backends["elmer"]
    lines.append(f"  ElmerSolver: {elmer['solver_binary'] or 'not found'}")
    lines.append(f"  ElmerGrid: {elmer['grid_binary'] or 'not found'}")
    lines.append("FreeCAD data candidates:")
    for item in report["freecad_data_candidates"]:
        lines.append(f"  {item['path']}: {'exists' if item['exists'] else 'not found'}")
    lines.append("MCP-like add-ons:")
    if report["mcp_addon_candidates"]:
        lines.extend(f"  {path}" for path in report["mcp_addon_candidates"])
    else:
        lines.append("  none detected")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument("--skip-version-probes", action="store_true", help="do not execute --version")
    args = parser.parse_args()

    report = collect_probe(run_versions=not args.skip_version_probes)
    print(json.dumps(report, indent=2, sort_keys=True) if args.json else _human(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
