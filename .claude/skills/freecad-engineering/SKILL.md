---
name: freecad-engineering
description: Orchestrate editable, evidence-backed FreeCAD parts and small mechanical systems from requirements through native parametric modeling, interface and retention analysis, preliminary strength/FDM/FEM review, artifact validation, and physical-test feedback. Use when designing or revising functional FreeCAD models, enclosures, brackets, fixtures, snap fits, printed mechanisms, or small assemblies that a human must be able to inspect and modify.
license: MIT
metadata:
  dev.v-san.skills: |-
    origin: original (personal skill)
    version: '0.1'
    changeDate: '2026-08-12'
    authors:
      - Vladimir Rogozhin
    dependsOnSkills:
      - freecad-engineering-bootstrap
      - freecad-scripts
      - freecad-model-validation
      - freecad-imported-geometry-audit
      - mechanical-constraint-analysis
      - mechanical-strength-review
      - fdm-structural-review
      - freecad-fem-check
      - cad
      - cad-viewer
      - step-parts
      - gcode
    requires:
      dependencies:
        - FreeCAD 1.0+ (FreeCAD 1.1+ recommended)
    sources:
      - https://github.com/ghbalf/freecad-ai/tree/2fc448f6bf991774125ff6b87361e605a7fb4cc9
---

# FreeCAD Engineering

Create engineering models as a collaboration with the human who will open the
`.FCStd` file next. The deliverable is not merely a plausible solid: it is an
editable model, an explicit set of interfaces and assumptions, and evidence
whose limits remain visible.

## Workflow

### 1. Establish scope and evidence needs

Write a requirement ledger before geometry: function, parts, interfaces,
measured and specified dimensions, tolerances, manufacturing process, loads,
environment, assembly sequence, consequence of failure, acceptance criteria,
and unknowns. Assign one `model_mode` per object using
[model-contract.md](references/model-contract.md).

Use `freecad-engineering-bootstrap` only for environment setup or capability
diagnosis. Elmer is optional; do not install it unless a named multiphysics
equation requires it. CalculiX and a supported mesher cover the validated 0.1
linear-static FEM scope.

### 2. Lock FreeCAD context and plan

Identify the GUI-active and App-active document, file path, active Body/Sketch,
selection, feature tree, solver state, and pre-existing Error/Invalid objects.
Stop if the mutation target is ambiguous. In a read-only Plan phase, describe
the intended Spreadsheet, Bodies, Sketches, features, datums, interfaces,
checkpoints, and validations.

Prefer query tools, then narrow structured operations, then reviewed
self-contained Python from `freecad-scripts`. Do not execute truncated code.
Use a named undo transaction or recovery copy for risky steps and a scratch
document for experiments.

### 3. Build for human editability

For a new part, the default contract is:

1. Requirement ledger plus `Spreadsheet::Sheet` values with units, aliases,
   human labels, descriptions, source, tolerance, and valid range.
2. Semantically named Sketches with constraints that communicate design intent
   and zero remaining DoF unless motion is intentional.
3. One `PartDesign::Body` per physical part and named native features.
4. Expressions instead of duplicated magic numbers.
5. Datum/reference geometry instead of fragile generated edge or face names.
6. Separate physical parts until every contact/interface is analyzed.

Raw BRep, `Part::Feature`, direct CSG, or generator-only parameterization is an
explained exception for imported geometry, reference envelopes, scratch work,
or a demonstrably more robust generator. It must never be described as a
native editable feature history.

### 4. Execute, inspect, and repair

Execute one coherent step, recompute, then inspect the tree, expressions,
constraint DoF, object states, non-null/valid/closed shapes, solid counts,
controlled dimensions, and interfaces. Capture a fitted isometric view and
only relevant orthographic views after material changes. A viewport is visual
evidence, not proof of fit, retention, strength, or printability.

Repair narrowly or roll back. Stop after three failed execute-inspect-repair
attempts and return the discrepancy to the user rather than stacking patches on
an unknown state.

### 5. Apply the engineering gates

Use:

- `freecad-imported-geometry-audit` for foreign STL/STEP datums, Placement,
  local/document frames, and connected surface candidates;
- `mechanical-constraint-analysis` for component/interface graphs, signed DOF,
  finite escape motions, and evidence-limited retention claims;
- `mechanical-strength-review` for first-order load paths and mechanics;
- `fdm-structural-review` for orientation, walls/infill, anisotropy, creep,
  coupons, and process-specific evidence;
- `freecad-fem-check` only inside its validated beta scope;
- `freecad-model-validation` for geometry, artifact, evidence reconciliation,
  and final scoped status.

Use `step-parts` for traceable off-the-shelf reference geometry, `cad` for its
STEP inspection/export capabilities where appropriate, `cad-viewer` for visual
handoff, and `gcode` only after the model and slicing inputs are ready.

Read [evidence-matrix.md](references/evidence-matrix.md) before calling a model
ready. The overall readiness cannot exceed the weakest required gate. Missing
checks remain `not_tested`. A relevant physical failure overrides earlier
geometry/FEM/analytic success without erasing those historical reports.

### 6. Prove parameterization and preserve artifacts

Perform baseline -> perturb a principal user parameter -> recompute -> verify
expected dependent changes -> restore -> recompute -> save a copy -> reopen.
At every state inspect expressions, feature State, sketch DoF, Body Tip,
validity, closure, solid count, dimensions, and key interfaces. Reopen STEP/STL
exports in a scratch document and repeat applicable checks.

Return the editable FCStd, source/generator when applicable, exports, report
matrix, assumptions, unresolved risks, and next physical test. Read
[regression-cases.md](references/regression-cases.md) for the evidence behind
these rules and [evaluation-tasks.md](references/evaluation-tasks.md) when
testing a new agent or a change to this skill set.

## Stop conditions

- Do not claim force closure without friction/preload, feasible contact forces,
  external loads, compliance/material assumptions, and uncertainty.
- Do not claim snap-fit life, FDM strength, creep, fatigue, or support-free
  printability from geometry alone.
- Do not turn solver availability, a successful tool call, or a screenshot into
  an engineering pass.
- Escalate serious safety, regulated use, lifting people/loads over people,
  pressure, high stored energy, and unsupported material models to a qualified
  engineer.

Run `python scripts/check_regression_fixtures.py` after changing this skill set.
Run `freecad_native_model_probe.py` through `FreeCADCmd` for the laptop-stand
golden model or an equivalent native fixture. Put model arguments after the
FreeCAD `--pass` separator so they are not opened as extra startup documents.
