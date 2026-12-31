#!/bin/sh
# Fetches the KiCad libraries the board uses, and not the other nested libraries (about 2 GB).
set -eu
# The nested library is registered with an SSH address, which needs a key.
git config --global url."https://github.com/".insteadOf "git@github.com:"
git submodule update --init --depth 1 kicad/libs/slimcdk
git -C kicad/libs/slimcdk submodule update --init --depth 1 espressif-kicad-libraries
