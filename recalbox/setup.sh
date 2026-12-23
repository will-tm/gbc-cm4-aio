#!/bin/sh
# Clone Recalbox at the pinned release tag into recalbox-src/ and apply
# patches/ on a gbc-cm4-aio branch. Patches apply only to a fresh clone:
#
#   rm -rf recalbox-src && ./setup.sh
set -eu

TAG=10.1.2
here=$(cd "$(dirname "$0")" && pwd)
src=$here/recalbox-src

if [ -e "$src" ]; then
    echo "$src exists; remove it to start again" >&2
    exit 1
fi
git clone --depth 1 --branch "$TAG" https://gitlab.com/recalbox/recalbox.git "$src"
git -C "$src" submodule update --init --depth 1 buildroot
git -C "$src" checkout -q -b gbc-cm4-aio
git -C "$src" am -q "$here"/patches/*.patch
# The version the system shows (gitignored there)
printf %s "$TAG" > "$src/board/recalbox/fsoverlay/recalbox/recalbox.version"
git -C "$src" log --oneline "$TAG"..HEAD
