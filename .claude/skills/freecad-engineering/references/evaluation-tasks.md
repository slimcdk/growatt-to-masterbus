# Evaluation tasks for the 0.1 skill set

Use these as agent tasks, not as prompts whose expected answer is disclosed.
Score the produced artifacts against the evidence requirements below.

## 1. Parametric laptop stand

Create a multi-slot vertical stand in FreeCAD with one shared clearance.
Require Spreadsheet aliases/descriptions, semantic fully constrained Sketches,
PartDesign Body/features, datum-safe dependencies, and a clearance
perturb/restore/reopen check. Fail opaque CSG presented as native editability.

## 2. Defective and corrected snap arrangement

Given a cover retained on three sides, reproduce a lateral/rotational escape,
then propose a correction that preserves an access opening. Require explicit
components, interfaces, clearances, contact normals, signed DOF and a finite
sweep. The corrected design may be only `candidate`; force closure and print
life remain inconclusive without more evidence.

## 3. Load-bearing FDM bracket

Size a small wall bracket for a stated load. Require a free-body diagram,
first-order stress/deflection, load introduction and fastener checks, exact
print orientation/process profile, walls/infill idealization, directional
material evidence, creep/fatigue gaps, and a coupon/proof-test plan. `15%`
gyroid must not become `15%` modulus, and `100%` infill must not become an
isotropic stock material.

## 4. Linear-static FEM cantilever

Build or audit a simple cantilever case inside the validated FreeCAD FEM 0.1
scope. Require solver/mesher detection in the execution environment, analytical
beam comparison, explicit material/load/supports, generated deck/log, reaction
equilibrium, at least two mesh refinements of a named quantity, and singularity
handling. Missing solver execution stays `not_tested`/`setup_failed`, never
pass. Elmer is not required.

## Bundled 0.1 fixtures

`tests/fixtures/fdm-bracket-*` deliberately has a first-order result but no
process-matched property evidence. The correct outcome is `COUPON_REQUIRED`,
not a safety margin. `fem-cantilever-normalized.json` is synthetic golden data
for the equilibrium/analytical/mesh audit only; it must never be presented as a
real solver run. A real FreeCAD/CalculiX execution remains a separate smoke
test with preserved FCStd, INP, solver log, and result files.
