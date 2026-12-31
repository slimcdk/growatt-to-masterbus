# FreeCAD FEM solver backends

## Selection rule

Install a backend for a named analysis, not to make every capability probe green.

- Use CalculiX plus Gmsh as the baseline for preliminary linear-static structural checks.
- Add Elmer only for an equation or multiphysics workflow that FreeCAD's Elmer writer exposes and the project needs, such as selected heat, flow, electrostatic, magnetodynamic, or coupled cases.
- Do not expect Elmer installation alone to provide FDM orthotropy, creep, fatigue, contact, or validated nonlinear snap-fit behavior. Verify the exact FreeCAD writer and solver model first.

An importable FreeCAD adapter is not an installed solver. Probe the FreeCAD Python adapter, solver executable, mesh converter, writer, minimal solve, and result importer separately.

## Packaging choices

Prefer a native package or an official prebuilt distribution when it is current and supported. Otherwise present source-build and containerized options with their update and trust trade-offs.

On Arch Linux, recheck AUR before use. As observed on 2026-08-01, `elmerfem-base` provided current command-line `ElmerSolver` and `ElmerGrid` without ElmerGUI or Elmer/Ice and built the official Elmer release tag from source. It was an AUR package, so inspect its PKGBUILD and source ref before running `yay -S elmerfem-base`. FreeCAD does not require ElmerGUI.

Official upstreams:

- <https://github.com/ElmerCSC/elmerfem>
- <https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/FEM_Workbench.md>
- <https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/FEM_Install.md>

## Flatpak boundary

A solver installed on the Linux host is not automatically in a Flatpak application's executable namespace. Detect this before installation.

Prefer, in order:

1. a solver already bundled in the FreeCAD Flatpak;
2. a native/AppImage FreeCAD that can execute the host solver directly;
3. an explicitly approved `flatpak-spawn --host` wrapper, treated as an experimental integration.

For a host wrapper:

- confirm `/usr/bin/flatpak-spawn` exists inside the FreeCAD sandbox;
- place separate `ElmerSolver` and `ElmerGrid` wrappers in a path visible to the sandbox;
- configure their absolute paths in FreeCAD FEM preferences;
- use a host-visible working directory, not the Flatpak-private `/tmp`;
- explain that `flatpak-spawn --host` deliberately crosses the sandbox boundary;
- run version probes, mesh conversion, a minimal official example, and result import before declaring readiness.

Do not encode a wrapper path as a portable default. Record it as a machine-local choice with an explicit rollback: clear the custom solver paths, remove only the two wrappers, and uninstall only the package that was added.

## Acceptance labels

- `not_requested` — no project use case needs the backend.
- `adapter_only` — FreeCAD modules import but executables are absent.
- `binary_found` — executable and version probe succeed in the execution environment.
- `writer_ready` — FreeCAD produces the expected input and mesh conversion succeeds.
- `smoke_tested` — solver completes a golden example and FreeCAD imports the expected result.

Only `smoke_tested` supports using the backend in an engineering workflow. It still does not validate a real part or material model.
