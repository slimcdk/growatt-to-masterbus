# Provenance

This skill is original workflow guidance distilled from the local FreeCAD MCP case study:

`diy_smart_ambient_lighting_s2mini_8led_v2_assembly/FREECAD_WORK_NOTES.md`

Observed facts that shaped the workflow:

- arbitrary STL local origins made simultaneous visibility look like an assembly when it was not;
- dense mesh/BRep intersections exceeded an interactive MCP timeout;
- facet-level Z grouping revealed useful support surfaces cheaply;
- a simplified PCB/ring envelope answered a fit question faster than intersecting imported meshes;
- tuple-like facet points broke code that assumed `.z` vector attributes;
- assembled and exploded views were safest as explicit copies/links with placements.

Related FreeCAD documentation:

- <https://wiki.freecad.org/Mesh_Scripting>
- <https://wiki.freecad.org/Part_ShapeFromMesh>
- <https://wiki.freecad.org/Placement>
