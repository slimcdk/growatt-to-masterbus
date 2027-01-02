# Skill sources

The folders in `.claude/skills/` are unmodified copies, taken on the date shown.

| Package | Commit | Taken | License | Skills |
|---|---|---|---|---|
| https://github.com/aklofas/kicad-happy | `84dd153ff6bb4f9489d8d2d1876bdc94b338bda1` (v3.0.3) | 2026-12-31 | MIT | bom, datasheets, digikey, element14, emc, jlcpcb, kicad, lcsc, mouser, pcbway, spice |
| https://github.com/John-owo/pcb-agent-workflow | `051d50308bc1b08399198341378248db72293d9a` | 2026-11-18, readable-schematic-layout 2027-01-02 | MIT | jlc-production-review, kicad-enclosure-step, readable-schematic-layout |
| https://github.com/V0v1kkk/freecad-engineering | `6d4836236cc857353afa419d148028c71677eefd` | 2026-11-18 | MIT | fdm-structural-review, freecad-engineering, freecad-engineering-bootstrap, freecad-fem-check, freecad-imported-geometry-audit, freecad-model-validation, freecad-scripts, mechanical-constraint-analysis, mechanical-strength-review |
| https://github.com/jvanderberg/kicad-skills | `7837f97c91f2444a5dc067e3811e9762ac91b7db` | 2026-12-31, kicad-pcb-workflow and pcb-part-selection 2027-01-02 | MIT | kicad-board-review, kicad-pcb-workflow, pcb-part-selection, pcb-power-supply |
| https://github.com/gkochievi/boulder-hardware-skills | `f668966ecf29b53c5305883023ab47d79b18fda8` | 2027-01-02 | MIT | bringup-and-test, circuit-simulation, engineering-calculators |
| https://github.com/zeropartcad/cad-agent-skills | `87737fbac3340ca9b06aec806ef6393601c605be` | 2027-01-02 | MIT | 3d-printing-tolerances, iso-fasteners-fits |

## What the scripts do outside the project

Read before the skills were taken in, at the commits above:

- `pcb-part-selection` and `kicad-pcb-workflow` ask ti.com for the status of a part and fetch a datasheet from the
  address they are given. They run `kicad-cli`, `pdftotext`, `ps` and `lsof`, and remove KiCad lock files that their
  own runs leave behind.
- `kicad-pcb-workflow/scripts/kicad_env.sh` creates a Python environment in `~/.cache/kicad-skills/venv` and installs
  packages from PyPI when `PY` is not set. Set `PY=python3` before sourcing it.
- `bringup-and-test/scripts/factory_test.py` runs the commands of the test sequence it is given through the shell, and
  `scpi.py` talks to bench instruments over the network, USB or a serial port.
- `circuit-simulation` runs ngspice in a temporary folder. `engineering-calculators` only calculates, and uses
  `circuit-simulation/scripts/eseries.py`, so the two stay together.
- `readable-schematic-layout`, `3d-printing-tolerances` and `iso-fasteners-fits` touch nothing outside the files they
  are pointed at. The last two are text only.
