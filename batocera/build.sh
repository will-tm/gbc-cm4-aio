#!/bin/sh
# Build an image in Batocera's build container. The Buildroot tree lives on
# build.ext4, a sparse file loop-mounted in the container
# (container-build.sh); the finished image is copied to images/.
#
#   ./build.sh                     # make gbc-rpi-cm4-aio-build
#   ./build.sh gbc-opi-cm4-aio-build
#   ./build.sh gbc-rpi-cm4-aio-clean
set -eu

here=$(cd "$(dirname "$0")" && pwd)

exec docker run --rm -t --privileged \
    -v "$here:/gbc" -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
    --entrypoint /bin/bash batoceralinux/batocera.linux-build \
    /gbc/container-build.sh "${@:-gbc-rpi-cm4-aio-build}"
