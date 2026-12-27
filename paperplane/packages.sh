#!/bin/sh
# Install what build.sh needs on Ubuntu 24.04 for arm64, besides Docker. Run
# as root.
set -eu

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    build-essential ca-certificates curl git libarchive-tools librsvg2-bin \
    lz4 python3 xz-utils > /dev/null

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# unpack ARCHIVE SHA256 URL: fetch ARCHIVE from URL and go into its folder.
unpack() {
    cd "$tmp"
    curl -fsSLO --retry 3 "$3/$1"
    echo "$2  $1" | sha256sum -c -
    tar xf "$1"
    cd "${1%.tar.*}"
}

# These three write the image's system partition, its BOOT partition and the
# menu's Chinese glyphs, and other versions than these write other bytes:
# PaperPlane refuses another mke2fs and other glyphs.
unpack e2fsprogs-1.47.4.tar.xz \
    fd5bf388cbdbe006a3d3b318d983b2948382440acc85a87f1e7d108653e8db0b \
    https://mirrors.edge.kernel.org/pub/linux/kernel/people/tytso/e2fsprogs/v1.47.4
./configure --quiet > /dev/null
make -s -j"$(nproc)" libs > /dev/null
make -s -C misc mke2fs > /dev/null
install misc/mke2fs /usr/local/sbin/

unpack mtools-4.0.50.tar.gz \
    7f078accae7551c6b3a316ccd8296357329f7bbbc09583dcd1a2bbaeb081a7a4 \
    https://ftp.gnu.org/gnu/mtools
./configure --quiet --disable-floppyd > /dev/null
make -s > /dev/null
make -s install > /dev/null

# The menu's scripts take FreeType from Homebrew's folder on a Mac.
unpack freetype-2.14.3.tar.xz \
    36bc4f1cc413335368ee656c42afca65c5a3987e8768cc28cf11ba775e785a5f \
    https://download.savannah.gnu.org/releases/freetype
./configure --quiet --prefix=/opt/homebrew/opt/freetype --disable-shared \
    --with-brotli=no --with-bzip2=no --with-harfbuzz=no --with-png=no \
    --with-zlib=no > /dev/null
make -s -j"$(nproc)" > /dev/null
make -s install > /dev/null
