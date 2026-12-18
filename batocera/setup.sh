#!/bin/sh
# Clone Batocera at the pinned release tag into batocera-src/ and apply
# patches/ on a gbc-aio-cm4 branch. Patches apply only to a fresh clone:
#
#   rm -rf batocera-src && ./setup.sh
set -eu

TAG=batocera-44
here=$(cd "$(dirname "$0")" && pwd)
src=$here/batocera-src

if [ -e "$src" ]; then
    echo "$src exists; remove it to start again" >&2
    exit 1
fi
git clone --depth 1 --branch "$TAG" https://github.com/batocera-linux/batocera.linux.git "$src"
git -C "$src" submodule update --init --depth 1 buildroot
git -C "$src" checkout -q -b gbc-aio-cm4
git -C "$src" am -q "$here"/patches/*.patch
git -C "$src" log --oneline "$TAG"..HEAD
