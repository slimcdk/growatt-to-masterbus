# Validation report contract

Produce JSON-compatible data with this shape. Extra fields are allowed; do not rename the core fields without versioning the contract.

```json
{
  "schema_version": "0.1",
  "report_type": "freecad-model-validation",
  "subject": {"document": "LampV5", "path": null},
  "evidence_level": "geometry",
  "status": "fail",
  "summary": {"pass": 8, "fail": 1, "warning": 2, "not_tested": 3},
  "objects": [],
  "checks": [
    {
      "id": "holder.bbox.x",
      "status": "pass",
      "expected": {"value": 80.0, "tolerance": 0.1, "unit": "mm"},
      "actual": {"value": 80.0, "unit": "mm"},
      "method": "Shape.BoundBox.XLength",
      "message": "within tolerance"
    }
  ],
  "assumptions": [],
  "untested_risks": [],
  "artifacts": []
}
```

## Status semantics

- `pass` — the stated method produced evidence inside an explicit acceptance criterion.
- `fail` — evidence violates an explicit criterion.
- `warning` — evidence is ambiguous, approximate, or risky but not a criterion failure.
- `not_tested` — no applicable evidence was collected.

Overall status is `fail` if any required check fails, otherwise `warning` if warnings or required `not_tested` checks remain, otherwise `pass`.

An empty check set is never a validation pass. Inventory-only runs without an
explicit printable-object scope return `not_tested`. Reconcile separate gates
with `scripts/reconcile_evidence.py`; a relevant physical `not_retained` result
overrides lower-level positive evidence while preserving it as history.

## Evidence levels

Use one of: `metadata`, `geometry`, `analytic-screening`, `kinematic-sweep`, `fem-validated`, `coupon`, `physical-test`. State the highest level actually reached, not the level intended.
