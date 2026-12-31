# Regression cases behind version 0.1

## Ambient light v5 — negative retention baseline

The three-snap contact scenario must report `not_retained` with unblocked
`+Ty`, `+Rz`, and `-Rz`. Force closure remains `inconclusive`. This reproduces
the later physical side-slip instead of merely accepting valid solids and zero
nominal intersections.

## Ambient light v6 — bounded improvement

The five-snap idealized engaged-contact scenario blocks the tested signed basis
motions and may report only `candidate`. Force closure remains `inconclusive`.
The scenario must state contact clearance explicitly; unknown clearance is an
error. A finite translation sweep found a nominal barrier near 0.20 mm in
`+/-X` and `+/-Y`, but diagonal/compliant paths and print behavior remain
untested.

## Retainer v7.1 — physical evidence wins

Geometry/export passed and an invalid aggregate PCB+frame contact model had
reported candidate retention. The PETG prototype was later `not_retained`:
the U-frame lacked lateral/torsional stiffness, had only 0.25 mm lip
engagement, floated relative to Base, and could fall below the PCB. The final
verdict must be physical `not_retained`; PCB and frame cannot be one moving
rigid body until their internal interface is separately verified.

The new retainer was generator-only CSG stored as `Part::Feature` with a null
Proxy. It is `script-parametric`, not native-parametric. A print-angle check is
only an overhang-screening candidate, not proof that slicer support is
unnecessary.

## Laptop stand v4 — native positive fixture

The golden model contains a Spreadsheet, one PartDesign Body, three semantic
Sketches, three Pads, and Tip `OuterBlendPad`; all three Sketches are fully
constrained and expression-driven. Perturbing `DeviceClearance` 2 -> 3 -> 2 mm
must change total width 155 -> 158 -> 155 mm and slot widths
25/17/8 -> 26/18/9 -> 25/17/8 mm, with no Error/Invalid state and one valid
closed solid at every stage. Save/reopen must preserve the baseline.

Static reference envelopes in the original generator are a known red fixture:
changing source Spreadsheet values can leave them stale. Future models must
derive validation envelopes from the same inputs or regenerate them explicitly.
