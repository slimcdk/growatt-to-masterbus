# Linear-static FreeCAD workflow

## Capability contract

Check these layers independently:

1. FreeCAD runtime imports `FreeCAD`, `Fem`, and `ObjectsFem`.
2. The chosen FreeCAD solver adapter imports.
3. The `ccx` executable exists and reports a version.
4. Gmsh or another chosen mesher exists and can generate a minimal mesh.
5. FreeCAD writes the expected `*STATIC`, material, load, and boundary-condition records.
6. The solver completes without ignored warnings.
7. The result parser returns the expected fields and units.

An Elmer adapter import does not prove that `ElmerSolver` or `ElmerGrid` is installed. CalculiX engine features do not automatically imply FreeCAD material objects and writers expose those features.

Missing Elmer executables do not block the CalculiX/Gmsh linear-static beta. Add Elmer only for a named equation or multiphysics case that FreeCAD's Elmer writer actually supports, then validate the writer, mesh conversion, solver launch, and result import with a golden example.

## Case manifest

Record before creating FEM objects:

```json
{
  "schema_version": "0.1",
  "analysis_type": "linear_static",
  "claim_scope": "preliminary_design_check",
  "geometry": { "source": "...", "simplifications": [] },
  "versions": { "freecad": "...", "calculix": "...", "gmsh": "..." },
  "units": "N-mm-MPa",
  "material": { "model": "isotropic_linear_elastic", "source": "..." },
  "elements": { "type": "solid", "order": 2 },
  "loads": [],
  "constraints": [],
  "mesh_plan_mm": [],
  "analytical_baseline": {},
  "quantities_of_interest": [],
  "acceptance_criteria": []
}
```

## Automation pattern

Use `freecad-scripts` for version-bound API syntax. Prefer the established CcxTools path while the newer refactored CalculiX adapter lacks result parity for the needed case. Pin the exercised FreeCAD branch in generated automation and smoke-test factory/property names instead of letting an agent improvise them.

Create in this order:

1. scratch document and geometry;
2. analysis object;
3. solver object;
4. traced material object;
5. constraints and loads selected by stable geometric criteria;
6. mesh object and first mesh;
7. solver input and inspected deck;
8. solve and normalized results;
9. repeated mesh cases without overwriting the source artifact.

Use distributed face loads for canonical tests. A single-node force creates a local singularity and is a poor stress-convergence benchmark.

## Golden cases

- axial bar: stress `F/A`, elongation `FL/(EA)`, reaction balance;
- rectangular cantilever: tip displacement and root section stress against beam theory;
- modal beam and Euler buckling column only after the linear-static beta is stable;
- thermal bar only after a separate thermal contract is added.

Keep contact, plasticity, large deformation, and FDM orthotropy outside beta even when a solver can express them.
