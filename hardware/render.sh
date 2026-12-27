#!/bin/sh
# Render each mainboard's component side in 3D to pcb-3d.png in its folder, to
# look at after changing a board. CI renders them on main and publishes the
# pictures the README shows.
#
#   hardware/render.sh            # kicad-cli from PATH, or KiCad.app on macOS
#   KICAD_CLI=/path/kicad-cli hardware/render.sh
set -eu

here=$(cd "$(dirname "$0")" && pwd)
cli=${KICAD_CLI:-$(command -v kicad-cli || echo /Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli)}

for board in mainboard mainboard-rk3506; do
    "$cli" pcb render --output "$here/$board/pcb-3d.png" \
        --side bottom --rotate '-25,0,-20' --width 1600 --height 1200 \
        --quality high --floor --zoom 0.9 \
        "$here/$board/gbc-cm4-aio.kicad_pcb"
done
