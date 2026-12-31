# Validation playbook

## Evidence ladder

1. **Document state** — recompute result, object errors, units, paths, placements, saved properties.
2. **Topology** — non-null shape, `isValid()`, `isClosed()`, expected solid count, positive volume.
3. **Dimensions** — bbox and controlled feature dimensions with explicit tolerance.
4. **Fit** — mating datums, clearances, support levels, reference-envelope intersections.
5. **Assembly** — unintended intersections, insertion/removal path, fastener access, wiring and connector access.
6. **Export round-trip** — export to a new path, reopen in a scratch document, repeat topology/dimension checks.
7. **Use and maintenance** — assembly order, disassembly, finger/tool access, strain relief, replaceable components.
8. **Physical evidence** — calibration coupon or full prototype under stated process/material conditions.

## Dense imported meshes

Use this order:

1. facet/bbox analysis;
2. horizontal level and connected-region analysis;
3. lightweight reference envelopes;
4. one cached mesh-to-BRep conversion;
5. selected booleans only.

Do not spend an interactive MCP timeout budget on a global faceted `common()` when a simple level, section, or envelope check answers the question.

## GUI and persistence

Treat visibility and camera as inspection state. Capture screenshots after numerical validation, restore the intended view, and avoid `doc.save()` after temporary diagnostic changes.

## Parametric claims

An object with custom properties is not parametric merely because values appear in the property editor. Change one parameter, recompute, and verify that geometry and persisted values update. `FeaturePython` needs a serializable proxy with `execute()` or equivalent dependency/expression logic.

## Export round-trip

- Export only intended printable objects.
- Reopen the generated file in a new document.
- Recompute if the format imports parametric geometry.
- Compare bbox, solid count, validity, volume, and object count against the pre-export report.
- Close the scratch import and preserve both reports.
