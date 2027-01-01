# 3D model sources

Every part with a body has a model. Most come from KiCad's own library, and the ESP32-C6 module
comes from the Espressif library in the submodule. The models here are the ones those libraries lack.

## Drawn for this project

`build_models.py` draws these from the outline drawing in each part's datasheet and writes them to
`mb_bridge.3dshapes/`. Run it with `freecadcmd kicad/libs/3dmodels/build_models.py` after changing it.

| File | Part | Used by | Height above the board |
|---|---|---|---|
| `KH-RJ45-56-8P8C-D.step` | Kinghelm KH-RJ45-56-8P8C-D, shielded RJ45 jack with two LEDs | J1, J5, J6 | 13.2 mm |
| `DB2ERC-3.81-9P.step` | Dorabo DB2ERC-3.81-9P, header for a pluggable terminal, without the plug | J2 | 7.3 mm |
| `BxxxxS-1WR3.step` | B0305S-1WR3, isolated 1 W converter | U10 | 10.5 mm |
| `BxxxxS-2WR3.step` | B0505S-2WR3, isolated 2 W converter | U7 | 10.7 mm |
| `TS-1187A.step` | XKB TS-1187A-B-A-B, tactile switch | SW1, SW2 | 1.5 mm |
| `NRS5040.step` | Taiyo Yuden NRS5040T4R7NMGKV, inductor | L1 | 4.0 mm |

The outer sizes, pin positions and heights follow the datasheets. What lies inside the outline is
simplified: the contacts of the jack and the header, the inside of the switch and the winding of the
inductor are not modelled. Measure the real part before relying on a detail, such as the opening of
the jack.

The footprint of the RJ45 jack puts its rear face 0.35 mm further forward than the drawing does. The
model follows the drawing, and no part stands within that distance.

## Taken from elsewhere

| File | Part | Taken from | Licence |
|---|---|---|---|
| `mb_bridge.3dshapes/HRO_TYPE-C-31-M-12.step` | Korean Hroparts TYPE-C-31-M-12 | [joric/nrfmicro](https://github.com/joric/nrfmicro), `hardware/nrfmicro.pretty/3d/`, identical to the file in [ai03-2725/Type-C.pretty](https://github.com/ai03-2725/Type-C.pretty) | nrfmicro is released under the Unlicense; Type-C.pretty states no licence |

Solder jumpers, test points and mounting holes have no body and no model.
