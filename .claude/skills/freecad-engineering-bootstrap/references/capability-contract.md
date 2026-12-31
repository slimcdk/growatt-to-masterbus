# Provider-neutral capability contract

Use the smallest applicable test sequence. Stop after a failed read-only check and diagnose it before attempting mutations.

## Level 0 — host inventory

- Identify OS and CPU architecture.
- Discover FreeCAD/FreeCADCmd, Python/uv/uvx, Git, and the selected agent host.
- Resolve the actual FreeCAD user-data and add-on directory.
- Record selected bridge command, version/ref, transport, host config path, and expected endpoint/port.

## Level 1 — process and protocol

- The bridge process starts without fetching unexpected dependencies after installation.
- MCP initialization succeeds and returns a tool list.
- The bridge connects only to the intended local FreeCAD instance.
- A clean shutdown leaves no unexpected listener or orphaned process.

## Level 2 — read-only FreeCAD

- List documents.
- Identify the active document.
- List or inspect objects in a scratch or already-approved document.
- Read bbox or another harmless geometric property.
- Capture a viewport image only if the provider supports it and a GUI session exists.

## Level 3 — reversible scratch mutation

Create a new scratch document, add a 10 mm cube, recompute, and validate:

- one intended shape object exists;
- the shape is valid, closed, and contains one solid;
- bbox is 10 x 10 x 10 mm within numerical tolerance;
- volume is 1000 mm³ within numerical tolerance.

Undo or close the scratch document without saving.

## Level 3N — native parametric editability

In a scratch document, create a Spreadsheet with a unit-bearing aliased
parameter, a semantically named fully constrained Sketch inside a
`PartDesign::Body`, and a native Pad driven by an expression. Verify the Body
Tip, zero sketch DoF, expression linkage, and a valid closed one-solid result.
Perturb the parameter, recompute and verify the expected dimension change, then
restore it and verify the baseline again. Raw `Part::Feature` geometry does not
pass this level.

## Level 4 — engineering loop

- Execute one saved generator script.
- Read back properties after recompute.
- Run `$freecad-model-validation`.
- Export to a new path, reopen in a scratch document, and validate again.
- Restore normal visibility/camera state.

Passing a lower level does not imply passing a higher one. Report each untested level as `not_tested`.
