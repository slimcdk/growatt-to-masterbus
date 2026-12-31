# Imported geometry playbook

## Stage 1 — preserve and inventory

- Keep the printable source object unchanged.
- Record file path, units, checksum when useful, object type, triangle/solid count, bbox, center, placement, and import options.
- Duplicate only for conversion or destructive inspection.

## Stage 2 — cheap geometric evidence

- Enumerate vertices/facets and near-horizontal triangles.
- Cluster their mean Z values with an explicit tolerance, then separate disconnected coplanar components.
- Record whether measurements are in object-local or document coordinates, apply Object.Placement for assembly claims, and rank candidate platforms by area, XY extent, and connectedness.
- Inspect the lowest and highest horizontal regions separately.
- Use sections or lightweight reference primitives before full booleans.

FreeCAD builds may expose `Mesh.Facet.Points` as vectors or `(x, y, z)` tuples. Normalize by indexed coordinates unless vector attributes are explicitly checked.

## Stage 3 — identify interfaces

For each candidate interface, record:

- datum point/plane/axis and normal;
- mating object and corresponding feature;
- contact, clearance, interference, or flexible relationship;
- measurement source and tolerance;
- required insertion/removal direction;
- confidence and unresolved ambiguity.

A pad with no corresponding pin can still be a three-point support. Examine the mating part's actual lowest connected surface before naming the feature.

## Stage 4 — explicit assembly

- Place links/copies using named transformations.
- Check support Z levels numerically.
- Check nominal interference using selected shapes or reference envelopes.
- Create assembled and exploded views from the same placement table.
- Preserve source coordinate systems for export.

## Stage 5 — use envelopes

Add separate envelopes for PCB components, solder, connector insertion, cable bend radius, strain relief, fingers, tools, and fastener heads. Mark them as reference objects and hide them in the normal saved view.

## Stage 6 — escalate carefully

Convert STL to BRep once, cache the result, and run booleans only on chosen interface candidates. If a boolean remains slow or unstable, fall back to sections, distances, or simplified envelopes and report the limitation.
