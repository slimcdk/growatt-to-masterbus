# Provenance

This skill is original engineering workflow guidance informed by:

- the local `FREECAD_WORK_NOTES.md` case study;
- general rigid-body mechanics and unilateral contact reasoning;
- FreeCAD assembly and geometry scripting capabilities;
- the research note `Найди ai agents skills для вот этих операций, если.md`.

The local lamp assembly is a regression case: topology and export validation succeeded, yet physical testing later found an unblocked `+Y` movement. The skill therefore requires explicit failure motions and keeps physical retention claims separate from CAD validity.

Starting references:

- <https://en.wikipedia.org/wiki/Degrees_of_freedom_(mechanics)>
- <https://wiki.freecad.org/Assembly_Workbench>
- <https://wiki.freecad.org/FEM_Workbench>

Treat FEM and closure claims as engineering analyses requiring validated assumptions, not as labels inferred from a FreeCAD object type.
