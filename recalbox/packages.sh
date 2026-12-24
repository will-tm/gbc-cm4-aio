#!/bin/sh
# Install what a build needs on Ubuntu 22.04, the release Recalbox builds on.
# Run as root. A change here makes ci.sh build from scratch.
set -eu

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    autoconf automake autopoint bc bison bsdmainutils build-essential \
    ca-certificates cabextract cpio dos2unix dosfstools file flex gettext git \
    gosu gsfonts imagemagick libc6-dev-i386 libelf-dev libncurses-dev libssl-dev \
    libtool libxml2-utils locales mtools p7zip-full pkg-config python3 re2c \
    rsync texinfo unzip wget xsltproc xz-utils zip > /dev/null
echo "en_US.UTF-8 UTF-8" > /etc/locale.gen
locale-gen > /dev/null
