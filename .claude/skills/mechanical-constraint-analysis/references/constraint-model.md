# Constraint model

## Frames and twists

Analyze the moving body relative to a fixed environment in a named Cartesian frame. A rigid-body infinitesimal motion is a twist:

`t = [vx, vy, vz, wx, wy, wz]`

For a contact point `p` relative to reference point `c`, point velocity is:

`u = v + w x (p - c)`

## Contact convention

For each unilateral contact, define `normal` as the reaction direction exerted by the fixed environment on the moving body. A motion tends to penetrate that contact when:

`normal dot u < 0`

Such a contact blocks the infinitesimal motion. Separation or tangential motion is not blocked by a frictionless unilateral normal.

Record contact point, normal, source geometry, mandatory clearance/interference,
friction coefficient if claimed, preload if claimed, compliant feature, and
uncertainty. Never default an unknown gap to zero.

## What the screening means

The bundled script tests twelve signed basis twists and optional user-supplied motions. Results mean:

- an unblocked signed translation is a concrete local escape candidate;
- an unblocked rotation is a local rotational failure candidate;
- all basis directions blocked means only `candidate`; diagonal/combined and finite motions may still escape;
- friction and preload are not inferred from geometry.

## CAD constraints versus contacts

Assembly joints are useful for intended kinematics and placements. A fixed joint can remove all solver DOF without any manufacturable feature. Conversely, a snap or compliant press fit can physically retain a part without a corresponding ideal assembly joint. Report both models separately.
