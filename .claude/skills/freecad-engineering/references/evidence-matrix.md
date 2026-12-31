# Engineering evidence matrix

Keep independent gates instead of one optimistic scalar status.

| Gate | Typical evidence | Cannot establish alone |
|---|---|---|
| native editability | Spreadsheet aliases, expressions, Sketch DoF, Body/Tip, perturb/restore/reopen | physical fit or strength |
| topology | recompute, State, validity, closure, solids, volume | intended function |
| dimensions | controlled feature and bbox comparisons with tolerance | assembly path or retention |
| fit/interfaces | two-sided datums, gaps/interference, reference envelopes | force or durability |
| kinematics/retention | component graph, contact normals, DOF, finite sweeps | strength, frictional force closure |
| strength/FDM | load path, calculations, process-matched allowables/coupons | untested environments or life |
| FEM | verified case, equilibrium, mesh sensitivity, bounded quantities | missing physics/material validation |
| assembly/service | sequence, hands/tools, cables, disassembly, maintenance | long-term physical performance |
| export | scratch reopen and geometry comparison | source editability |
| physical | coupon/prototype with recorded process and load | other lots, environments, fatigue/creep unless tested |

Each gate has `pass`, `fail`, `warning`, or `not_tested`, plus method, artifact,
hash, assumptions, and scope. Overall readiness is `fail` when any required gate
fails and `warning` while any required gate is warning/not_tested. A relevant
physical failure is authoritative over lower evidence for the same scope; keep
the lower reports as historical evidence and identify what they did prove.

Use `freecad-model-validation/scripts/reconcile_evidence.py` to produce the
authoritative scoped verdict artifact.
