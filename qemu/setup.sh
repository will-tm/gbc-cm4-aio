#!/bin/sh
#
# Clone QEMU v11.0.0, apply patches/ and build qemu-system-aarch64 with the
# GBC CM4 AIO machines.
#
# Usage: ./setup.sh
# Output: qemu-src/build/qemu-system-aarch64
#
# macOS:  brew install ninja pkgconf glib pixman libslirp
# Debian: sudo apt install git build-essential ninja-build pkg-config \
#             libglib2.0-dev libpixman-1-dev libslirp-dev python3-venv

set -e

here="$(cd "$(dirname "$0")" && pwd)"
src="$here/qemu-src"

if [ ! -e "$src/.git" ]; then
    echo "--- Cloning QEMU v11.0.0 ---"
    git clone --depth 1 --branch v11.0.0 \
        https://gitlab.com/qemu-project/qemu.git "$src"
fi

# Patches apply once, onto a fresh clone. After pulling new patches:
#   rm -rf qemu-src && ./setup.sh
if [ ! -f "$src/hw/arm/gbc-rpi-cm4-aio.c" ]; then
    echo "--- Applying patches ---"
    for p in "$here"/patches/*/*.patch; do
        [ -e "$p" ] || continue
        git -C "$src" apply "$p"
    done
fi

mkdir -p "$src/build"
cd "$src/build"
if [ ! -f build.ninja ]; then
    ../configure --target-list=aarch64-softmmu --disable-docs \
        --disable-werror --enable-slirp --disable-pvg
fi
ninja qemu-system-aarch64
echo "--- Built $src/build/qemu-system-aarch64 ---"
