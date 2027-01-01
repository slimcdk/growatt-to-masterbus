#!/bin/sh
# Builds the web site: the pages in docs/, the KiCad files for the viewers and the board as a 3D model.
#
# Usage: build_site.sh [directory]    The default directory is _site.
# Set KICAD_CLI to run kicad-cli another way, such as through a container.
set -eu
out=${1:-_site}
mkdir -p "$out/design"
cp docs/index.html docs/explore.html docs/schematic.pdf "$out/"
cp -r docs/images "$out/"
cp kicad/masterbus-to-inverter.kicad_sch kicad/masterbus-to-inverter.kicad_pcb "$out/design/"
${KICAD_CLI:-kicad-cli} pcb export glb -f --subst-models --no-dnp --include-pads --include-silkscreen \
    --include-soldermask -o "$out/design/board.glb" kicad/masterbus-to-inverter.kicad_pcb
ls -l "$out" "$out/design"
