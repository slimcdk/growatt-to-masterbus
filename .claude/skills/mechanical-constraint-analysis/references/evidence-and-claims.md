# Evidence and claims

## Allowed conclusions

### `not_retained`

Use when a specific plausible motion is unblocked by the stated contact model or succeeds in a geometry sweep. Name the direction/path and assumptions.

### `candidate`

Use when the finite set of tested directions is blocked and no tested sweep escapes. State that this is a screening candidate, not proof of form or force closure.

### `inconclusive`

Use when contact geometry, clearances, friction, preload, deformation, path limits, or manufacturing tolerances are missing or contradictory.

## Evidence ladder

| Level | Supports | Does not establish |
|---|---|---|
| Contact-direction screening | Candidate blocked/unblocked infinitesimal motions | Finite escape paths, strength, frictional closure |
| Collision sweep | Tested path and first collision/clearance | Untested paths, deformation, loads |
| Validated FEM | Response under stated model and convergence | Unmodeled material/process/contact behavior |
| Printed coupon | Local fit/compliance for one process | Full-system assembly and long-term behavior |
| Physical prototype | Observed behavior under stated test | All environments, fatigue, creep, production variation |

## Force closure checklist

Do not claim force closure without:

- enumerated contacts and normals;
- friction model and coefficients or explicit preload/actuation;
- feasible contact-force directions and magnitudes;
- external load cases;
- material/compliance assumptions;
- uncertainty or safety factor.

If these are absent, the force-closure result is `inconclusive` even when geometry appears captive.
