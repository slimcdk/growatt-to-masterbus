# Provenance

The validation protocol was distilled from the local case study at:

`diy_smart_ambient_lighting_s2mini_8led_v2_assembly/FREECAD_WORK_NOTES.md`

Important observed failures included silent coercion of negative coordinates in unsuitable FreeCAD property types, an electronics envelope that fit geometrically while blocking its wire path, dense STL booleans timing out, and geometry that passed topology/export checks but later failed physical retention.

Conceptual inspiration also came from `ghbalf/freecad-ai` tag `v0.21.1-alpha`
at commit `2fc448f6bf991774125ff6b87361e605a7fb4cc9`, especially its decision to
score geometry properties rather than agent completion. No LGPL implementation
code, UI, assets, skill text, or product-specific validation parser is copied.

Primary API references:

- <https://wiki.freecad.org/FreeCAD_Scripting_Basics>
- <https://wiki.freecad.org/Part_API>
- <https://wiki.freecad.org/Mesh_API>
