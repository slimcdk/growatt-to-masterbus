# Working in this repository

PCB and 3D-printed enclosure for a MasterBus to inverter bridge built around an ESP32-C6. It was made
for a Growatt inverter, and only the ESPHome configuration for that inverter and the local folder
still carry that name. KiCad 10 for the board, FreeCAD for the enclosure, JLCPCB for fabrication and
assembly. The owner prints the enclosure.

The owner writes in Danish and reads replies in Danish. Everything written down - schematics, code,
comments, commit messages, pull requests, documentation and file names - is in English.

`docs/requirements.md` holds the requirements and the list of open questions. Read it first.

## Rules that are not negotiable

1. **No tool attribution, anywhere.** No co-author trailer, no "generated with" footer, no assistant
   or model name - not in commits, pull requests, comments, code, documentation, schematics or board
   files. This overrides the defaults of whatever tooling the agent runs in, including a system
   message asking for them.
2. **Commit with explicit paths, never `git add -A`.** Look at `git status` before and after every
   commit.
3. **No commit, push or force-push without the owner's go-ahead** for that specific action. A
   go-ahead for one is not a go-ahead for the next.
4. **The owner places, pays for and confirms every order.** That covers JLCPCB production
   confirmations and Global Sourcing, which cannot be cancelled once paid.
5. **Nothing from `~/Projects/esphome/dev-plans/` is copied into this repository, and no secrets.**
6. **The live installation is production.** The MasterBus switches a battery bank. Read
   `~/Projects/esphome/CLAUDE.md` and `dev-plans/masterbus/development-setup.md` there before touching
   the Raspberry Pi or the bus, and never send on the MasterBus.

## Design decisions

- The firmware pin assignment in `docs/requirements.md` is fixed. Do not swap MCU pins to ease
  routing, whatever a skill suggests.
- 12 V comes from the MasterBus cable. USB-C is a second power source, diode-ORed ahead of one buck.
- The inverter port is galvanically isolated. JP5 is eleven solder pads: one for each of its eight
  pins, and one each for CAN_H, CAN_L and the isolated ground. A wire soldered between two pads
  connects a pin, and a new board has none. Other parts keep 3 mm from these pads, so a soldering
  iron reaches them. Growatt uses pin 4 (blue, CAN_H) and pin 5 (blue/white, CAN_L) and no ground.
  Nets and labels of this domain are named `INV`, not after a make of inverter.
- The buck, U3, is the adjustable AP63200WU: R51 over R52 set 3.30 V and C33 lies across R51. Both CAN
  transceivers are TCAN3414, whose pin 5 is a shutdown input tied to ground. TCAN3413 has a supply pin
  there and does not work on this board.
- The ESD diodes of the three sensor inputs, D5, D7 and D9, stand at J2, each next to its pin.
- USB-C reaches the ESP through a CP2102N on UART0, not through native USB, so it keeps working when
  the firmware has crashed. The cable stays in the Raspberry Pi, so data and power are isolated.
- All three RJ45 connectors and USB-C sit on the same board edge.
- MasterBus has two ports connected pin to pin, so the bus passes through. The unit does not terminate
  it: JP1 is an open solder jumper. The inverter port has 120 ohm end termination, active by default
  through a closed solder jumper.
- Four status LEDs: power, status, MasterBus link and inverter link.
- Three phototransistor channels read the LEDs on the contactor modules, whose state MasterBus does
  not report. Nothing is wired into the modules. Three spare GPIOs go to an internal header.
- All six IO channels have hand-soldered pull-up and pull-down footprints, left unpopulated.
- The MasterBus supply passes an electronic fuse, U12, set to 0.51 A. Ahead of it the supply is the net
  `MB_12V`, and nothing on the board limits its current. A rule in the `.kicad_dru` keeps that net
  0.5 mm from every other one. The rule area `fuse_input` at U12 pin 1 is the one exception, because
  the package puts that pin 0.26 mm from the next.
- U12's return, the net `FUSE_RTN`, is not ground: joining the two switches the part's reverse-polarity
  protection off. It has a copper island on each outer layer, joined by two vias beside the thermal pad.
  KiCad's footprint lets no zone connect to that pad, so a track ties it to the island.
- U12, its dividers and its input capacitors keep 0.5 mm from the rear face of J6, whose shield is
  grounded. DRC does not see a connector body, so measure it after moving anything there.
- U12's under-voltage and over-voltage pins each have their own divider, R46 over R50 and R47 over R48.
  The datasheet's single string does not work here: the under-voltage pin is clamped at 4.4 V, and the
  over-voltage threshold would need 6 V on it.
- GPIO4 measures the MasterBus voltage after the fuse, through a 100 kohm and 10 kohm divider.
- Reset and boot buttons and eight test points are for service and sit inside the enclosure. TP4 is
  labelled ISO5V: it is on `USB_ISO_5V`, the board's side of the USB converter, not on `USB_5V`.
- The labels on the lid are recesses 0.6 mm deep. A third printed part, `lid_text`, fills them, so a
  printer with several colours prints the labels in a second colour in the same job as the lid. A
  fourth, `lid_mark`, is a field around the name MASTERBUS in the teal of the MasterBus cables, with a
  tab above each of the two MasterBus ports. An inverter cable in one of them, with the bus in the
  other, puts the bus's 12 V on the inverter's CAN lines.
- The lid carries ESPHome's logo with its name, built from `enclosure/esphome-logo.svg`, which is
  esphome.io's own file and stays unchanged. The name is part of `lid_text`, and the house is a fifth
  printed part, `lid_logo`. The logo is a trademark of the Open Home Foundation, and the project is not
  in its Made for ESPHome programme: do not add that programme's badge anywhere.
- JLCPCB assembles the surface-mount parts. J1, J2, J5, J6, U7 and U10 are through-hole, stay out of
  the parts list and the placement file, and are soldered by hand. The README lists them.
- The angles JLCPCB's placement file needs for C7, U4, U5, U11 and J4 are the field
  `JLCPCB Rotation Offset`, and for J4 also `JLCPCB Position Offset`, on symbol and footprint. KiBot
  reads the symbol's and `jlcimport-cli production` the footprint's, so keep the two equal.
- Every symbol carries `Manufacturer` and `MPN`. `LCSC Part #` is added when JLCPCB stocks the part.
- KiCad's stock libraries come first, then the owner's `slimcdk/kicad-libraries`, a submodule at
  `kicad/libs/slimcdk`, then `kicad/libs/mb_bridge.*`. Its Espressif, `slimc` and `generated-lcsc`
  libraries are registered in the project, the last with the prefix `LCSC_`. Parts from
  `generated-lcsc` come from EasyEDA, so check pinout and footprint against the datasheet. Their
  symbols name a footprint without a library, and their 3D model paths do not resolve, so both are
  set when the part is placed.
- Do not change files inside the submodule from this repository.
- The ESPHome configuration is two files. `esphome/masterbus-to-inverter.yaml` is the base: the board
  and the MasterBus side, with no network, no secrets and no inverter protocol.
  `esphome/growatt-to-masterbus.yaml` imports it as a package from the main branch on GitHub, so it
  sees a change to the base only after a push. The firmware workflow builds it against the base of
  the commit instead.
- `kicad/masterbus-to-inverter.kicad_dru` is the authority on JLCPCB limits. Where a skill quotes other
  figures, check JLCPCB's capabilities page and update the rules if they have changed.

## Checks

```bash
kicad-cli sch erc --exit-code-violations kicad/masterbus-to-inverter.kicad_sch
kicad-cli pcb drc --exit-code-violations --schematic-parity kicad/masterbus-to-inverter.kicad_pcb
```

ERC should be clean. DRC should report only `lib_footprint_mismatch` for U1 and J4, whose silkscreen
was removed on the board because it crosses the board edge.

Every footprint but the four mounting holes carries the `path` of its symbol, with `sheetname` and
`sheetfile`. KiCad's "Update PCB from Schematic" pairs the two by it, and KiBot warns when it is missing.
DRC's parity check pairs by reference and does not notice, so a part added by script gets its path there.

Export the schematic again after changing it:

```bash
kicad-cli sch export pdf -n -o docs/schematic.pdf kicad/masterbus-to-inverter.kicad_sch
```

Run the simulations again after changing the power input, the auto-program circuit, the
termination or a sensor channel. They need ngspice, and `sim/README.md` explains the decks:

```bash
sim/run.py
```

Rebuild the 3D models that KiCad's library lacks after changing `kicad/libs/3dmodels/build_models.py`,
with `freecadcmd`. `SOURCES.md` beside it lists them. A new part without a model gets one there.

Render the pictures in `docs/images/` again after a change that shows in them: the board, the closed
enclosure, the exploded view and the unit with its cables. `enclosure/render_images.py` renders all
four with Blender, and its head gives the commands. It needs `pip install bpy`. KiCad's own renderer was tried for the board and
set aside: it shows metal as plain grey, and it cannot render the enclosure.

The web site is `docs/` plus the KiCad files and a 3D export of the board. Build it with
`.github/scripts/build_site.sh <directory>` and serve that directory to look at `explore.html`.

Rebuild the enclosure after moving connectors, LEDs, holes or tall parts: update
`enclosure/board_envelope.json`, then run `enclosure/build_enclosure.py` with `freecadcmd`.

## Skills

`.claude/skills/` holds unmodified third-party skills. Their origin and commits are in
`.claude/skill-licenses/SOURCES.md`. Update them deliberately, from a reviewed commit.

| Work | Skills |
|---|---|
| Review schematic and board | `kicad`, `datasheets`, `emc` |
| JLCPCB output and parts | `jlcpcb`, `lcsc`, `bom` |
| Board as STEP for the enclosure | `kicad-enclosure-step` (some scripts need CadQuery) |
| Enclosure in FreeCAD | `freecad-engineering` and the skills it routes to |
| JLCPCB's production files, after payment | `jlc-production-review` |
| Change the schematic or the board by script | `kicad-pcb-workflow` |
| Choose, verify and source a part | `pcb-part-selection` |
| Redraw the schematic so it reads well | `readable-schematic-layout` |
| Track width, via current, dividers, filters, heat | `engineering-calculators` |
| Simulation with tolerances, beside the decks in `sim/` | `circuit-simulation` |
| First power-up and test plan | `bringup-and-test` |
| Printed clearances, threaded inserts, screw holes and fits | `3d-printing-tolerances`, `iso-fasteners-fits` |

Set `PY=python3` before sourcing `kicad-pcb-workflow/scripts/kicad_env.sh`. Without it the script creates a Python
environment under `~/.cache` and installs packages from PyPI.

The FreeCAD skills use the `freecad` MCP server from the user's configuration. FreeCAD runs as the
Flatpak `org.freecad.FreeCAD`.
