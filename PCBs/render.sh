#!/bin/sh
# Render the mainboard's component side in 3D to PCBs/mainboard/pcb-3d.png,
# the picture the README shows. Run after changing the board; CI renders it
# again on main and commits the result.
#
#   PCBs/render.sh            # kicad-cli from PATH, or KiCad.app on macOS
#   KICAD_CLI=/path/kicad-cli PCBs/render.sh
set -eu

here=$(cd "$(dirname "$0")" && pwd)
cli=${KICAD_CLI:-$(command -v kicad-cli || echo /Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli)}

"$cli" pcb render --output "$here/mainboard/pcb-3d.png" \
    --side bottom --rotate '-25,0,-20' --width 1600 --height 1200 \
    --quality high --floor --zoom 0.9 --use-board-stackup-colors \
    "$here/mainboard/gbc-cm4-aio.kicad_pcb"
