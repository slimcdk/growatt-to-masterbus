# Interface ledger

Maintain one row per mechanical relationship.

| Field | Meaning |
|---|---|
| `id` | Stable local identifier |
| `part_a`, `part_b` | Participating bodies |
| `feature_a`, `feature_b` | Named faces/regions or measured descriptions |
| `datum` | Point, plane, axis, or reference coordinate system |
| `normal` | Contact reaction direction on the moving body when applicable |
| `relationship` | support, locating, clearance, press fit, snap, fastener, adhesive, wire envelope |
| `nominal_gap_mm` | Positive clearance, zero nominal contact, or negative interference |
| `tolerance_mm` | Model/manufacturing uncertainty used in the check |
| `assembly_motion` | Required insertion/removal direction or path |
| `evidence` | mesh facets, BRep face, physical measurement, drawing, assumption |
| `confidence` | measured, inferred, provisional |
| `notes` | Material, printer, access, wear, or unresolved concerns |

Example:

```json
{
  "id": "holder-on-base-z",
  "part_a": "Holder",
  "part_b": "Base",
  "feature_a": "three lower support pads",
  "feature_b": "top support level",
  "datum": {"type": "plane", "z_mm": 14.885},
  "normal": [0, 0, 1],
  "relationship": "support",
  "nominal_gap_mm": 0.0,
  "tolerance_mm": 0.05,
  "assembly_motion": "translate -Z",
  "evidence": "horizontal mesh facet clusters",
  "confidence": "inferred",
  "notes": "Support does not retain +Z motion."
}
```
