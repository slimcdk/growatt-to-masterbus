# Scenario schema

Input to `scripts/analyze_contacts.py`:

```json
{
  "schema_version": "0.2",
  "body": "Holder",
  "frame": "Base local coordinates",
  "components": [
    {"id": "holder", "role": "moving"},
    {"id": "base", "role": "fixed"}
  ],
  "moving_components": ["holder"],
  "internal_interfaces": [],
  "reference_point": [0, 0, 0],
  "activation_tolerance_mm": 0.001,
  "velocity_tolerance": 1e-9,
  "contacts": [
    {
      "id": "floor",
      "point": [0, 0, 0],
      "normal": [0, 0, 1],
      "clearance_mm": 0.0,
      "source": "measured support plane",
      "friction_coefficient": null,
      "preload_n": null
    }
  ],
  "motions": [
    {"id": "pull-wire", "translation": [0, 1, 0], "rotation": [0, 0, 0]}
  ]
}
```

Run:

```bash
python scripts/analyze_contacts.py --input scenario.json --pretty
```

The output contains normalized contacts, results for `+Tx` through `-Rz`, optional motions, unblocked directions, a screening conclusion, assumptions, and limitations.

Normals must be non-zero. `clearance_mm` is mandatory: an unknown gap is not
zero contact. Points and vectors use the declared frame and consistent units;
only direction matters for normalized normals, while contact points must match
the reference-point length unit.

When `moving_components` contains more than one physical part, every pair must
have a matching `internal_interfaces` item with `status: verified` and explicit
`evidence`. Otherwise the analyzer rejects the aggregate instead of assuming
the parts form one rigid body.
