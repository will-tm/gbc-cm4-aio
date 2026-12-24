#!/bin/bash
# Build TARGET (gbc-rpi-cm4-aio or gbc-opi-cm4-aio) on Ubuntu 22.04 with
# packages.sh's packages, and keep the last five SD card images in
# CACHE/images/TARGET. Run as root: the build itself runs as uid 1000.
#
#   recalbox/ci.sh TARGET [CACHE]
#
# CACHE, /cache/recalbox by default, is a native Linux file system:
#   dl/      downloads
#   ccache/  compiler cache of both targets
#   output/  one Buildroot tree per target; remove it to build from scratch
#   logs/    the last full download and build logs of each target
# The paths of CACHE and of this checkout are compiled into the trees: keep
# both the same from one build to the next.
set -euo pipefail

target=${1:?usage: ci.sh TARGET [CACHE]}
cache=${2:-/cache/recalbox}
recalbox=$(cd "$(dirname "$0")" && pwd)
src=$recalbox/recalbox-src
out=$cache/output/$target

if [ "$(id -u)" = 0 ]; then
    mkdir -p "$cache"
    chown 1000:1000 "$cache"
    chown -R 1000:1000 "$recalbox"
    # One build of a target at a time: the next waits here for the last.
    # Without CI, which makes pygame's build fail on compiler warnings.
    exec flock --close --verbose "$cache/$target.lock" \
        gosu 1000:1000 env -u CI HOME=/tmp LC_ALL=en_US.UTF-8 "$0" "$target" "$cache"
fi

case $target in
    gbc-rpi-cm4-aio) other=gbc-opi-cm4-aio ;;
    gbc-opi-cm4-aio) other=gbc-rpi-cm4-aio ;;
    *) echo "unknown target $target" >&2; exit 1 ;;
esac

export GIT_COMMITTER_NAME=ci GIT_COMMITTER_EMAIL=ci@localhost
[ -e "$src" ] || "$recalbox/setup.sh"
# custom/ holds Recalbox's changes to Buildroot
make -C "$src" merge > /dev/null
mkdir -p "$cache"/{dl,ccache,logs} "$cache/output"

# Buildroot never rebuilds a package because its inputs changed. The tree is
# kept as long as everything but these files is the same:
#   kernel    rebuilds linux and the packages that depend on it
#   frontend  rebuilds EmulationStation
#   late      is read at the end of every build
b=board/recalbox
kernel=("$b/gbc-aio/kernel_patches" "$b/$target/"{kernel_patches,dts,kernel-fragment.config})
frontend=(projects/frontend package/recalbox-emulationstation2)
late=("$b/"{fsoverlay,copy-recalbox-archives.sh,recalbox-patch-target.sh}
    "$b/gbc-aio/"{fsoverlay,post-build.sh}
    "$b/$target/"{fsoverlay,cmdline.txt,config.txt,extlinux.conf,genimage.cfg})
base_key=$({ cat "$recalbox/packages.sh"
    git -C "$src" ls-files -s -- . "${kernel[@]/#/:!}" "${frontend[@]/#/:!}" "${late[@]/#/:!}" \
        ":!$b/$other" ":!configs/recalbox-$other"_defconfig
} | sha256sum)
kernel_key=$(git -C "$src" ls-files -s -- "${kernel[@]}" | sha256sum)
frontend_key=$(git -C "$src" ls-files -s -- "${frontend[@]}" | sha256sum)

if [ "$(cat "$out/.base_key" 2>/dev/null)" != "$base_key" ]; then
    rm -rf "$out"
    mkdir -p "$out"
    echo "$base_key" > "$out/.base_key"
fi

# Both targets build at the same time: half the threads each, for the packages
# built at once and for the jobs of each, keeps them within the memory.
jobs=$((($(nproc) + 1) / 2))

# BR2_CCACHE_USE_BASEDIR lets the two trees share the host tools' objects.
buildroot() {
    make -C "$src/buildroot" O="$out" BR2_EXTERNAL="$src" \
        BR2_DL_DIR="$cache/dl" BR2_JLEVEL="$jobs" BR2_CCACHE=y \
        BR2_CCACHE_DIR="$cache/ccache" BR2_CCACHE_INITIAL_SETUP=--max-size=50G \
        BR2_CCACHE_USE_BASEDIR=y "$@"
}
buildroot "recalbox-${target}_defconfig"

if [ -e "$out/.kernel_key" ]; then
    # Packages that a build left unfinished
    redo=$(buildroot -s show-info | python3 -c '
import json, os, sys
for name, p in json.load(sys.stdin).items():
    d = os.path.join(sys.argv[1], p.get("stamp_dir", "-"))
    if os.path.isdir(d) and not os.path.exists(d + "/.stamp_installed"):
        print(name)' "$out")
    if [ "$(cat "$out/.kernel_key")" != "$kernel_key" ]; then
        redo+=" linux $(buildroot -s linux-show-recursive-rdepends)"
    fi
    if [ "$(cat "$out/.frontend_key")" != "$frontend_key" ]; then
        redo+=" recalbox-emulationstation2"
    fi
    echo ">>> $target: rebuilding" $redo
    [ -z "${redo// /}" ] || buildroot -s $(printf '%s-dirclean ' $redo)
    # The build assembles target/ again from the packages' own directories.
    rm -rf "$out/target"
    # The keys track the kernel's configuration, not the checkout's dates.
    find "$src/$b" -name '*.config' -exec touch -d @0 {} +
fi
echo "$kernel_key" > "$out/.kernel_key"
echo "$frontend_key" > "$out/.frontend_key"

# A package's only host may be down or rate-limiting for a while. Fetch every
# source first; the build reports what is still missing.
log=$cache/logs/$target.log
for try in 1 2 3; do
    echo ">>> $target: fetching sources, try $try"
    if buildroot -k -j"$(nproc)" source > "$cache/logs/$target-source.log" 2>&1; then break; fi
    grep -E '\*\*\* \[' "$cache/logs/$target-source.log" || true
    sleep 60
done

# -k: one failed package does not hold back those that do without it.
if ! buildroot -k -j"$jobs" -l"$(nproc)" 2>&1 | tee "$log" |
    { grep --line-buffered '>>>' || true; }; then
    grep -nE '\*\*\*|error:|Killed' "$log" | tail -40 || true
    tail -50 "$log"
    exit 1
fi

# Hard links: the next build removes the tree's images, not these.
images=$cache/images/$target
sha=${CIRCLE_SHA1:-local}
new=$images/$(date +%Y%m%d-%H%M%S)-${sha:0:7}
mkdir -p "$new"
ln "$out/images/recalbox/recalbox-$target".img.xz* "$new/"
ls -d "$images"/*/ | sort -r | tail -n +6 | xargs -r rm -rf
ls -l "$new"
