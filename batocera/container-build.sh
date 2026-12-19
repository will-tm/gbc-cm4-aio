#!/bin/bash
# Runs inside Batocera's build image, started by build.sh: builds on an ext4
# file system loop-mounted from build.ext4 (a host bind mount cannot hold a
# Buildroot tree on macOS), as the host user, then copies the image out to
# images/.
set -euo pipefail

gbc=/gbc
img=$gbc/build.ext4
if [ ! -e "$img" ]; then
    truncate -s 400G "$img"
    mkfs.ext4 -q -m 0 "$img"
fi
mkdir -p /work
mount -o loop "$img" /work
trap 'umount /work' EXIT

groupadd -o -g "$HOST_GID" batocera 2>/dev/null || true
useradd -o -u "$HOST_UID" -g "$HOST_GID" -d /home/batocera -M -s /bin/bash batocera 2>/dev/null || true
mkdir -p /home/batocera /work/output /work/dl /work/ccache /work/tmp
chown batocera: /home/batocera /work /work/output /work/dl /work/ccache /work/tmp

# The container's own disk may be full: temporary files go to /work too.
# Packages without a Cargo.lock are vendored at download time: prefer the
# crate versions the release's rustc supports over the newest ones.
as_user() {
    gosu batocera env HOME=/home/batocera TMPDIR=/work/tmp \
        CARGO_RESOLVER_INCOMPATIBLE_RUST_VERSIONS=fallback "$@"
}
batocera_make() {
    as_user make -C "$gbc/batocera-src" DIRECT_BUILD=1 BATCH_MODE=1 \
        OUTPUT_DIR=/work/output DL_DIR=/work/dl CCACHE_DIR=/work/ccache "$@"
}

target=${1%-*}
if [ "$*" = "$target-build" ]; then
    # Batocera's Makefile sets --no-builtin-rules, which a direct build
    # passes down to every package's make. Configure through it, then run
    # Buildroot in a make of its own, as the Docker build does.
    batocera_make "$target-config"
    as_user env -u MAKEFLAGS -u MAKELEVEL -u MFLAGS make \
        O="/work/output/$target" BR2_EXTERNAL="$gbc/batocera-src" \
        BR2_DL_DIR=/work/dl BR2_CCACHE_DIR=/work/ccache \
        BATOCERA_GIT_COMMIT="$(git -C "$gbc/batocera-src" rev-parse --short HEAD)" \
        -C "$gbc/batocera-src/buildroot"
else
    batocera_make "$@"
fi

out=/work/output/$target/images/batocera/images
if [ -d "$out" ]; then
    mkdir -p "$gbc/images"
    cp -r "$out/." "$gbc/images/"
fi
