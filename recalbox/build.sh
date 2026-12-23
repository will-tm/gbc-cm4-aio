#!/bin/sh
# Build an image in an Ubuntu 22.04 container. The Buildroot tree lives on
# build.ext4, a sparse file loop-mounted in the container
# (container-build.sh); the finished image is copied to images/.
#
#   ./build.sh                     # gbc-rpi-cm4-aio
#   ./build.sh gbc-opi-cm4-aio
set -eu

here=$(cd "$(dirname "$0")" && pwd)

exec docker run --rm -t --privileged \
    -v "$here:/gbc" -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
    ubuntu:22.04 /bin/bash /gbc/container-build.sh "${1:-gbc-rpi-cm4-aio}"
