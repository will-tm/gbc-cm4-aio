#!/bin/sh
# Export each board's Gerbers (with the plot settings saved in the board)
# and Excellon drill files, zipped per board into OUT_DIR.
#
#   utils/ci/gerbers.sh OUT_DIR
set -eu

out=${1:?usage: gerbers.sh OUT_DIR}
cli=${KICAD_CLI:-kicad-cli}
tag=${CIRCLE_TAG:-$(git describe --tags --always)}
mkdir -p "$out"
out=$(cd "$out" && pwd)

for pcb in hardware/*/*.kicad_pcb; do
    board=$(basename "$(dirname "$pcb")")
    dir=$(mktemp -d)
    "$cli" pcb export gerbers --board-plot-params --output "$dir/" "$pcb"
    "$cli" pcb export drill --format excellon --excellon-separate-th --output "$dir/" "$pcb"
    (cd "$dir" && python3 -m zipfile -c "$out/$board-$tag.zip" *)
    rm -rf "$dir"
    echo "$out/$board-$tag.zip"
done
