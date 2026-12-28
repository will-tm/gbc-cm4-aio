#!/bin/sh
# Build the image of one device into images/, with PaperPlane's own tools: the
# steps of its tools/clean_build.sh that these devices need, then the menu and
# the image. Clones PaperPlane first if setup.sh has not run.
#
#   ./build.sh                        # gbc-rpi-cm4-aio
#   ./build.sh gbc-opi-cm4-aio
#   ./build.sh gbc-rk3506-aio         # with the files for its flash
#   ./build.sh gbc-opi-cm4-aio base   # stop before the menu and the image
#
# A step is skipped when its output is in paperplane-src/work/: remove the
# output to run the step again. The image is built every time; packages come
# from PaperPlane's build cache while their recipes are unchanged.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
src=$here/paperplane-src
device=${1:-gbc-rpi-cm4-aio}

case $device in
    gbc-rpi-cm4-aio) chip=bcm2711 kernel=rpi ;;
    gbc-opi-cm4-aio) chip=rk3566 kernel=opi ;;
    gbc-rk3506-aio) chip=rk3506 kernel=aio ;;
    *) echo "unknown device $device" >&2; exit 1 ;;
esac

[ -e "$src" ] || "$here/setup.sh"
cd "$src"

# The package builds mount their temporary folders into containers, and Colima
# shares only the home folder with them.
export TMPDIR="$src/work/tmp"
mkdir -p "$TMPDIR"

# step OUTPUT COMMAND...: run COMMAND unless OUTPUT, the last thing it writes,
# is there.
step() {
    output=$1
    shift
    if [ -e "$output" ]; then
        echo ">>> $output is there"
    else
        echo ">>> $*"
        "$@"
    fi
}

# debs LIST FOLDER: the Debian packages of LIST, unpacked into FOLDER.
debs() {
    step "$2/run/manifest.json" \
        env LIBS_MANIFEST="$src/$1" OUT_ROOT="$src/$2" tools/fetch_debian_set.sh
}

step "work/kernel-build/$chip/$kernel/pins.json" tools/build_kernel.sh "$chip" "$kernel"
step "work/loader-build/$chip/pins.json" "tools/build_loader_$chip.sh"
if [ "$chip" = rk3506 ]; then    # 32-bit and without a GPU
    debs packages/debian-sets/games-libs-armhf.json work/armhf-libs
    debs packages/debian-sets/bt-libs-armhf.json work/armhf-bt-libs
    debs packages/debian-sets/btaudio-libs-armhf.json work/armhf-btaudio-libs
    step work/ppbt-agent/armhf/ppbt-agent tools/build_ppbt_agent.sh armhf
else
    debs packages/debian-sets/games-libs.json work/h700-libs
    debs packages/debian-sets/games-glvnd.json work/h700-glvnd
    debs packages/debian-sets/ports-libs.json work/h700-ports-libs
    debs packages/mesa/build-debs.json work/mesa-build-debs
    debs packages/debian-sets/gl-build-debs.json work/gl-build-debs
    step work/mesa-build/h700/mesa-install.tar.gz tools/build_mesa.sh
    step work/portlibs-build/h700/install tools/build_portlibs.sh
    step work/ports-build/aarch64/install tools/build_ports.sh
fi

[ "${2:-}" != base ] || exit 0
echo ">>> the menu and the $device image"
tools/make_image.sh --device "$device" paperplane --rebuild full --out "$here/images"
if [ "$chip" = rk3506 ]; then
    image=$(ls -t "$here"/images/gbcrk3506-*.img | head -n 1)
    python3 -I tools/make_flash_rk3506.py "$image" "${image%.img}-flash"
fi
