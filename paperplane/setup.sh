#!/bin/sh
# Clone PaperPlane and its menu at the pinned release tag into paperplane-src/
# and paperplane-menu/, side by side as PaperPlane's build expects, and apply
# patches/. A patch whose name has -menu- applies to the menu, the others to
# PaperPlane. Patches apply only to fresh clones:
#
#   rm -rf paperplane-src paperplane-menu && ./setup.sh
set -eu

TAG=v0.2.0
here=$(cd "$(dirname "$0")" && pwd)
src=$here/paperplane-src
menu=$here/paperplane-menu

for d in "$src" "$menu"; do
    if [ -e "$d" ]; then
        echo "$d exists; remove it to start again" >&2
        exit 1
    fi
done
git clone -q --depth 1 --branch "$TAG" https://github.com/PaperPlaneOS/paperplane.git "$src"
git clone -q --depth 1 --branch "$TAG" https://github.com/PaperPlaneOS/paperplane-menu.git "$menu"
for p in "$here"/patches/*/*.patch; do
    case $p in
        */[0-9][0-9]-menu-*) clone=$menu ;;
        *) clone=$src ;;
    esac
    # Some of the files are patches themselves: their blank ends of line stay.
    git -C "$clone" apply --whitespace=nowarn "$p"
    echo "applied ${p#"$here"/}"
done
