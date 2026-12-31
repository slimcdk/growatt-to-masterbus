# Native parametric FreeCAD workflow

Use this contract when the deliverable is an editable `.FCStd` engineering
model rather than only an exported mesh or a short-lived geometric experiment.

## Model tree

1. Create a requirement ledger before geometry: interfaces, measured values,
   tolerances, loads, manufacturing process, evidence source, and unknowns.
2. Put user-controlled values in a `Spreadsheet::Sheet`. Give each value a
   physical unit, stable alias, human label, and description. Keep measured
   dimensions separate from clearances, interference, and process allowances.
3. Create semantically named `Sketcher::SketchObject` objects inside a
   `PartDesign::Body`. Constrain geometry by intent and require zero remaining
   DoF unless an explicitly documented motion is intentional.
4. Drive constraints and feature properties with Spreadsheet expressions.
   Do not repeat a controlling dimension as unrelated numeric literals.
5. Build with native PartDesign features. Use datum planes, axes, points, or
   named reference geometry instead of links to generated edge/face numbers
   when topology can change.
6. Keep physical parts in separate Bodies or documents until their interfaces,
   insertion/removal paths, and relative degrees of freedom are checked.

## Validation loop

- Recompute and scan every object for `Error` or `Invalid` state.
- Check every intended printable result for non-null shape, validity, closure,
  solid count, positive volume, and controlled dimensions.
- Change a principal user parameter, recompute, verify the expected numerical
  change and all dependent states, then restore the original value and verify
  again. Merely displaying a property is not evidence of parametric behavior.
- Capture visual evidence after substantial changes, restore saved visibility
  and camera state, and do not save temporary inspection state over the model.
- Reopen exported STEP/STL in a scratch document and repeat applicable geometry
  checks.

## Explained exceptions

Direct `Part` BRep/CSG or `Part::Feature` is appropriate when preserving and
repairing foreign STL/STEP geometry, constructing lightweight reference
envelopes, doing temporary analysis, or when a native feature history is less
robust than a deterministic generator. Record why the exception is needed, its
source parameters, how a human should modify it, and which validations replace
native sketch/feature checks.

## Raw Python execution

Each arbitrary-code call must be self-contained: reacquire documents and
objects by stable Name, validate the target, and avoid relying on Python
variables left by an earlier call. Take a baseline of pre-existing document
errors so a new operation is not blamed for old imported-geometry damage.
Prefer one named undo transaction per logical mutation; abort or roll back on
exception or failed recompute.

Workflow inspiration: `ghbalf/freecad-ai` tag `v0.21.1-alpha`, commit
`2fc448f6bf991774125ff6b87361e605a7fb4cc9`. Only general workflow ideas were
used; no FreeCAD AI code, UI, assets, or skill text is included.
