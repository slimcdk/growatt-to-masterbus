# MasterBus to inverter

A small unit that lets an inverter use a Mastervolt lithium battery bank. It reads the bank over
MasterBus and presents it to the inverter as a Pylontech low-voltage battery over CAN. It was built
for a Growatt inverter.

This repository holds the circuit board, the 3D-printed enclosure and the ESPHome configuration.

The [project's web page](https://slimcdk.github.io/masterbus-to-inverter/) shows the board in 3D, with its layout and
schematic: [explore the design](https://slimcdk.github.io/masterbus-to-inverter/explore.html).

![The unit on a wooden panel with two MasterBus cables, the inverter cable and a USB-C cable plugged in](docs/images/connected.jpg)

> **Status: prototype design.** The board has not been manufactured, and the enclosure has not been
> printed. The open points are listed in [docs/requirements.md](docs/requirements.md#open).

## What it does

- Reads state of charge, voltage, current and temperature from the battery bank's cluster master.
- Sends them to the inverter with the charge and discharge limits you configure.
- Sends the inverter nothing when battery data is missing, instead of repeating old values.
- Reports to Home Assistant over WiFi.
- Reads the indicator LEDs of up to three battery contactors through phototransistors.

It never changes a setting on the battery bank. It does send read requests on MasterBus.

## Hardware

![The circuit board](docs/images/pcb.jpg)

| | |
|---|---|
| Controller | ESP32-C6-WROOM-1-N8, with the antenna over a notch in the board |
| MasterBus | Two RJ45 ports connected pin to pin, so the bus continues through the unit. Not terminated in the unit |
| Inverter | One RJ45 port, galvanically isolated, with 120 ohm termination. Wire jumpers on solder pads choose which pins carry CAN |
| USB-C | Isolated serial port for programming and logs, and a second power source |
| Power | 12 V from the MasterBus cable, or USB. The firmware reports the MasterBus voltage |
| Sensors | Pluggable terminal for three phototransistors, and three spare IO pins inside |
| Indicators | Power, status, MasterBus link and inverter link |
| Service | Reset and boot buttons and eight test points, inside the enclosure |
| Board | 100 x 72 mm, four layers, all parts on the top side |

The full schematic is in [docs/schematic.pdf](docs/schematic.pdf).

If the unit is the last device on the bus, put a MasterBus terminator in the free port.

All three RJ45 ports look alike. The lid names each port, and a teal field marks the two MasterBus
ports, which carry the bus's 12 V. Plug the inverter's cable in first, into the port named INVERTER,
and keep a terminator or a blank plug in a free MasterBus port: an inverter cable in one MasterBus port
while the bus is connected to the other puts the bus's 12 V on the inverter's CAN lines.

![The unit without cables, with the name of each port on the lid, a teal field around MASTERBUS and ESPHome's logo](docs/images/enclosure.jpg)

### Parts to buy and solder

JLCPCB assembles the surface-mount parts. The through-hole parts are not in its parts list, so buy
them and solder them yourself:

| Part | Type | LCSC | Per board |
|---|---|---|---|
| J1, J5, J6 | RJ45 jack KH-RJ45-56-8P8C-D | C2828082 | 3 |
| J2 | Sensor header DB2ERC-3.81-9P-GN | C395718 | 1 |
| U7 | Isolated converter B0505S-2WR3, for USB power | C7465195 | 1 |
| U10 | Isolated converter B0305S-1WR3, for the inverter port | C7418874 | 1 |

- Seat each jack flat on the board before soldering it.
- U10 fits its holes both ways round. The outline on the board shows which way its body lies, and
  pin 1 has a square pad and a triangle.
- J2 takes a nine-pole plug with screw terminals and 3.81 mm pitch, such as DB2EK-3.81-9P-GN-S
  (C395717), the same maker's plug. It has not been tried in the header.
- Each sensor you use needs its pull-down resistor, R10, R16 or R22, in 0805. Its value follows from
  the brightness of the LED it reads: the schematic review works through 47 kohm and 10 kohm.
- The inverter port needs its two wires, see below.
- The spare channels need a five-pin 2.54 mm header or wires in J3.

### Pins of the inverter port

The inverter port suits other inverters than Growatt as far as the hardware goes. Eleven solder pads
behind it, JP5, decide which pins carry the bus: one pad for each of the eight pins, numbered on the
board, and one each for CAN_H, CAN_L and the port's isolated ground, marked H, L and INVGND. A short
wire soldered from one of them to a pin pad makes the connection, and pins without a wire stay
unconnected.
Use thin insulated wire: the holes are 1.0 mm, and a wire to an even pin passes between two other
pads. A new board has no wires, so the port does nothing until two are fitted.

| Use | CAN_H | CAN_L | Ground |
|---|---|---|---|
| Growatt with the Pylontech protocol | 4 | 5 | none |

Take the pins for other equipment from its manual, and wire only the pins the bus needs.
The firmware in this repository speaks the Pylontech protocol that Growatt expects.

## Enclosure

![Exploded view of the enclosure](docs/images/exploded.jpg)

The enclosure is two printed parts, a base and a lid, 106 x 92.4 x 33.4 mm without the ears. The raised
bay keeps the walls away from the antenna. The labels on the lid, the field around the name MASTERBUS
and ESPHome's logo are recesses, 0.6 mm deep.

1. Print `enclosure/base.stl` and `enclosure/lid.stl`. Both are already oriented for the print bed.
2. Screw the base to a wooden panel with four 4 mm countersunk wood screws, connectors pointing down.
3. Put in the board and fasten the lid with four M3 x 25 mm socket head cap screws. They pass through
   the lid and the board and cut their own thread in 2.5 mm pilot holes in the posts of the base.

A printer with several colours can print the labels in a second colour, the MasterBus field in a third
and the house of ESPHome's logo in a fourth. Load `enclosure/lid.stl`, `enclosure/lid_text.stl`,
`enclosure/lid_mark.stl` and `enclosure/lid_logo.stl` together as one object with four parts, and give
the last three their own filaments: black for the text, which includes the logo's name, a teal like the
MasterBus cables for the mark, and the logo's light blue, `#18BCF2`, for its house. They fill their
recesses exactly, in the first three layers of 0.2 mm, so they fit only when they are loaded with the
lid. The narrowest lines, inside the house, are 0.6 mm wide. With fewer colours, give the mark or the
house the text's filament, or leave it out.

Do not mount it on metal: that would weaken the WiFi signal.

## Firmware

The ESPHome configuration is in two files:

- [esphome/masterbus-to-inverter.yaml](esphome/masterbus-to-inverter.yaml) is the base. It describes the
  board and reads the battery bank from MasterBus. It says nothing to an inverter, and it has no network
  and no secrets.
- [esphome/growatt-to-masterbus.yaml](esphome/growatt-to-masterbus.yaml) is a complete configuration for
  a Growatt inverter. It imports the base, and adds WiFi, the API, OTA and the Pylontech protocol.

A configuration for another inverter imports the base the same way, and ESPHome fetches it from GitHub:

```yaml
packages:
  board: github://slimcdk/masterbus-to-inverter/esphome/masterbus-to-inverter.yaml@main
```

It overrides the base's substitutions by giving them again: `name`, `friendly_name`, `battery_address`,
`inverter_bit_rate` and `contactor_led_threshold`. The head of the base file lists the ids it can use.

The `masterbus` and `bms_emulator` components are fetched from
[slimcdk/esphome](https://github.com/slimcdk/esphome). They are not part of ESPHome itself.

```bash
cd esphome
cp secrets.yaml.example secrets.yaml   # then fill it in
esphome run growatt-to-masterbus.yaml
```

Before you connect the inverter:

1. Press **MasterBus scan** in Home Assistant, find the battery's address in the log and set
   `battery_address`.
2. Set the voltages and current limits from the battery's own specification. **The inverter trusts these
   numbers.** Both current limits are 0 A until you change them.

## Repository

| Path | Contents |
|---|---|
| `docs/requirements.md` | What the board must do, and what is still open |
| `docs/schematic.pdf` | The schematic, exported from KiCad |
| `docs/schematic-review.md` | Review of the schematic against the datasheets and the firmware |
| `sim/` | SPICE simulations of the power input, auto-program circuit, CAN levels, sensor channel and USB plug-in |
| `docs/index.html` | The project's web page |
| `docs/explore.html` | The board in 3D, its layout and its schematic, for the web page. `.github/scripts/build_site.sh` builds the site with the files it needs |
| `kicad/` | KiCad 10 project and design rules |
| `kicad/libs/` | Symbols, footprints and 3D models specific to this board |
| `enclosure/` | FreeCAD model, STEP and STL files, the scripts that build and render them, and ESPHome's logo as esphome.io publishes it |
| `esphome/` | ESPHome base configuration for the board, and the configuration for a Growatt inverter that imports it |
| `production/` | Empty. The fabrication files of a revision are in its [release](https://github.com/slimcdk/masterbus-to-inverter/releases) |
| `.github/`, `.kibot/` | GitHub Actions, and what they produce |
| `.claude/skills/` | Third-party agent skills, sources in `.claude/skill-licenses/SOURCES.md` |

KiCad's own libraries come first, then `kicad/libs/slimcdk`, a submodule of
[kicad-libraries](https://github.com/slimcdk/kicad-libraries). Parts found in neither go into
`kicad/libs/mb_bridge.*`.

After cloning, fetch the submodule and the one nested library the project uses. A recursive clone
would also fetch about 2 GB of libraries this board does not need.

```bash
git submodule update --init kicad/libs/slimcdk
git -C kicad/libs/slimcdk submodule update --init --depth 1 espressif-kicad-libraries
```

Checks:

```bash
kicad-cli sch erc --exit-code-violations kicad/masterbus-to-inverter.kicad_sch
kicad-cli pcb drc --exit-code-violations --schematic-parity kicad/masterbus-to-inverter.kicad_pcb
```

DRC reports two known `lib_footprint_mismatch` warnings, for U1 and J4.

The pictures in `docs/images/` are renderings by Blender. Make them again after changing the board or
the enclosure. The script needs Blender as a Python module, `pip install bpy`, and the board as a 3D
model:

```bash
kicad-cli pcb export glb -f --subst-models --no-dnp --include-tracks --include-pads --include-zones \
    --include-silkscreen --include-soldermask \
    -D "VERSION=$(git log -1 --abbrev=7 --format='%h %cs' -- kicad/masterbus-to-inverter.kicad_pcb)" \
    -o board.glb kicad/masterbus-to-inverter.kicad_pcb
python enclosure/render_images.py board.glb docs/images
```

The version on the board in the pictures is the commit that last changed the board file.

### GitHub Actions

| Workflow | Runs | Does |
|---|---|---|
| Check board | when `kicad/` changes | ERC and DRC, failing on anything but the two known warnings |
| Build firmware | when `esphome/` changes, and monthly | Checks the base configuration and compiles the Growatt configuration against it, with placeholder secrets |
| Production files | on a tag such as `rev-a`, or by hand | Makes Gerbers, parts list, placement file, schematic, assembly guide and STEP file. A tag also publishes them as a release, with the enclosure's STL files. A run by hand leaves them on the run's page |
| Publish site | when `docs/` or `kicad/` changes | Builds the web page with the board in 3D and publishes it on GitHub Pages |

The parts list and placement file are in JLCPCB's format and hold only the SMD parts: see
[Parts to buy and solder](#parts-to-buy-and-solder). The angles that JLCPCB needs for C7, U4, U5, U11
and J4 are fields on their symbols. Check the polarised parts and the two buttons in JLCPCB's preview
before you order.

The board's silkscreen carries its version: the Git commit and its date, for example
`VER ba8bd9a 2026-12-31`. The Production files workflow fills it in. Gerbers made any other way say
`VER dev`.

Mastervolt, MasterBus, Growatt and Pylontech are trademarks of their owners. This project is not
affiliated with them. ESPHome and its logo are trademarks of the Open Home Foundation. The logo on the
lid says which firmware the unit runs: the project is not part of the Made for ESPHome programme, and
the foundation neither made nor endorsed it.
