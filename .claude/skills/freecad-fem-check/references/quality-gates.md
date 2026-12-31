# FEM quality gates

## Before solve

- Confirm geometry validity and intended units.
- Confirm the simplified model preserves the load path and stiffness relevant to each quantity of interest.
- Confirm material values and axes have traceable evidence.
- Confirm constraints remove only intended rigid motion.
- Confirm applied force and moment resultants match the load case.
- Confirm the mesh resolves thickness, radii, holes, and load introduction.

## After solve

1. Review solver exit status, warnings, distorted elements, and unconnected regions.
2. Inspect deformation shape before reading color maxima.
3. Balance applied and reaction force; add a moment balance when eccentricity matters.
4. Compare a displacement, reaction, or section resultant with an analytical baseline.
5. Refine the mesh and track named quantities of interest.
6. Check whether a stress hotspot is geometric and bounded or singular.
7. Record result units, averaging/extrapolation settings, and element order.

Do not use a universal “5% means converged” rule. Set tolerances from the decision sensitivity and record them before seeing the answer. The bundled auditor applies only the tolerances supplied in its input.

## Suitable convergence quantities

- displacement away from a singularity;
- total reaction force or moment;
- section-averaged stress or resultant;
- strain energy;
- hotspot stress defined at a fixed physical distance or by a documented method.

Do not claim convergence from raw maximum stress at a point load, sharp re-entrant corner, ideal fixed boundary edge, or contact edge.

## Evidence labels

- `not_tested` — required result or quality check absent.
- `setup_failed` — environment, mesh, input writer, or model setup failed.
- `solver_failed` — solver did not complete acceptably.
- `fem_preliminary` — numerical result exists but one or more quality gates remain open.
- `fem_converged` — stated equilibrium, analytical, and selected-QoI criteria pass for the declared model.

`fem_converged` verifies the numerical model. Validation of an FDM part still requires process-matched evidence and usually a coupon or physical test.
