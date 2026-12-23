#!/bin/bash
# Runs inside Ubuntu 22.04, started by build.sh: builds with ci.sh on an ext4
# file system loop-mounted from build.ext4 (a host bind mount cannot hold a
# Buildroot tree on macOS), then copies the image out to images/.
set -euo pipefail

target=$1
gbc=/gbc
img=$gbc/build.ext4
"$gbc/packages.sh"
if [ ! -e "$img" ]; then
    truncate -s 400G "$img"
    mkfs.ext4 -q -m 0 "$img"
fi
mkdir -p /work
mount -o loop "$img" /work
trap 'umount /work' EXIT

# Recalbox's packages build from the source tree: it goes on /work too.
mkdir -p /work/recalbox
rsync -a --delete --exclude=/build.ext4 --exclude=/images "$gbc/" /work/recalbox/
/work/recalbox/ci.sh "$target" /work/cache

mkdir -p "$gbc/images"
cp "$(ls -d /work/cache/images/"$target"/*/ | tail -1)"* "$gbc/images/"
chown -R "$HOST_UID:$HOST_GID" "$gbc/images"
