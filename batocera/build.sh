#!/bin/sh
# Build the gbc-aio-cm4 image with Batocera's Docker build environment.
# Buildroot needs a case-sensitive file system: on macOS the output,
# downloads and ccache live in a case-sensitive sparse disk image,
# build.sparseimage, mounted on build/.
#
#   ./build.sh                 # make gbc-aio-cm4-build
#   ./build.sh gbc-aio-cm4-shell
set -eu

here=$(cd "$(dirname "$0")" && pwd)
work=$here/build

if [ "$(uname)" = Darwin ] && ! mount | grep -q " on $work "; then
    [ -e "$here/build.sparseimage" ] ||
        hdiutil create -quiet -size 400g -type SPARSE -fs "Case-sensitive APFS" \
            -volname gbc-batocera "$here/build"
    mkdir -p "$work"
    hdiutil attach -quiet -nobrowse -mountpoint "$work" "$here/build.sparseimage"
fi
mkdir -p "$work/output" "$work/dl" "$work/ccache"

# Batocera needs GNU Make 4.3 or later; macOS ships 3.81 (brew install make)
make=$(command -v gmake || echo make)
exec "$make" -C "$here/batocera-src" BATCH_MODE=1 \
    OUTPUT_DIR="$work/output" DL_DIR="$work/dl" CCACHE_DIR="$work/ccache" \
    "${@:-gbc-aio-cm4-build}"
