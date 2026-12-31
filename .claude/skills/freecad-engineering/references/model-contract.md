# FreeCAD model contract

## Object classification

Record these fields for every modeled object:

| Field | Values |
|---|---|
| `model_mode` | `native-parametric`, `featurepython-parametric`, `script-parametric`, `imported-reference`, `derived-export` |
| `source_of_truth` | Spreadsheet/feature tree, serializable Proxy, generator path, imported artifact, or parent model |
| `human_editable` | yes/no plus the intended edit surface |
| `generated` | yes/no and regeneration command |
| `physical_role` | printable part, purchased part, reference envelope, datum, analysis-only geometry |

New designed parts default to `native-parametric`. An opaque `Part::Feature`
snapshot is not native-parametric even if a separate Python script can rebuild
it. An `App::FeaturePython` object is parametric only when its serializable
Proxy recomputes Shape from properties.

## Parameter ledger

Every user or engineering parameter records:

- stable alias and human label;
- physical unit and correct FreeCAD property type;
- source: `measured`, `specified`, `derived`, or `assumed`;
- description of the surfaces/points and physical purpose;
- tolerance or uncertainty and valid range;
- dependent geometry and validation envelopes.

Use `PropertyAngle` for angles, `PropertyDistance` for signed coordinates or
offsets, and `PropertyLength` for non-negative sizes. Keep a measured device
thickness separate from the chosen manufacturing clearance.

## Native feature history

- Spreadsheet aliases drive Sketch constraints and feature properties through
  expressions.
- Constraint intent matters as well as zero DoF: prefer Coincident,
  Horizontal/Vertical, Equal, Tangent, Symmetric, dimensions, and construction
  geometry that explain the design. A forest of absolute coordinate locks needs
  justification.
- Use one Body per physical part and record its Tip.
- Avoid generated `EdgeN`/`FaceN` references for topology-changing parameters;
  use datum planes/axes/points or stable reference geometry.
- Validation/reference envelopes must use the same controlled inputs. A static
  envelope that becomes stale after a Spreadsheet edit invalidates fit checks.

## Mandatory editability proof

For one principal parameter:

1. record baseline values and object states;
2. perturb within its valid range;
3. recompute and verify all intended dependent dimensions/interfaces;
4. verify every dependent feature has no Error/Invalid state;
5. verify Sketch DoF, Body Tip, expressions, shape validity/closure/solids;
6. restore and verify exact baseline;
7. save to a new path, reopen, and repeat the baseline checks.

Changing one bbox without checking dependent states is insufficient.
