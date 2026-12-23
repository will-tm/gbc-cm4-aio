#!/bin/bash
# Build TARGET (gbc-rpi-cm4-aio or gbc-opi-cm4-aio) in Batocera's build image,
# without Docker, and keep the last five SD card images in CACHE/images/TARGET.
# Run as root: the build itself runs as uid 1000.
#
#   batocera/ci.sh TARGET [CACHE]
#
# CACHE, /cache/batocera by default, is a native Linux file system:
#   dl/      downloads
#   ccache/  compiler cache of both targets
#   output/  one Buildroot tree per target; remove it to build from scratch
#   logs/    the last full download and build logs of each target
# The paths of CACHE and of this checkout are compiled into the trees: keep
# both the same from one build to the next.
set -euo pipefail

target=${1:?usage: ci.sh TARGET [CACHE]}
cache=${2:-/cache/batocera}
batocera=$(cd "$(dirname "$0")" && pwd)
src=$batocera/batocera-src
out=$cache/output/$target

if [ "$(id -u)" = 0 ]; then
    mkdir -p "$cache"
    chown 1000:1000 "$cache" "$batocera"
    # One build of a target at a time: the next waits here for the last.
    exec flock --close --verbose "$cache/$target.lock" \
        gosu 1000:1000 env HOME=/tmp "$0" "$target" "$cache"
fi

case $target in
    gbc-rpi-cm4-aio) board=broadcom/gbc-rpi-cm4-aio other=rockchip/rk3568/gbc-opi-cm4-aio ;;
    gbc-opi-cm4-aio) board=rockchip/rk3568/gbc-opi-cm4-aio other=broadcom/gbc-rpi-cm4-aio ;;
    *) echo "unknown target $target" >&2; exit 1 ;;
esac

export GIT_COMMITTER_NAME=ci GIT_COMMITTER_EMAIL=ci@localhost
[ -e "$src" ] || "$batocera/setup.sh"
mkdir -p "$cache"/{dl,ccache,logs}
echo "max_size = 50G" > "$cache/ccache/ccache.conf"

# Buildroot never rebuilds a package because its inputs changed. The tree is
# kept as long as everything but these files is the same:
#   kernel  rebuilds linux and the packages that depend on it
#   late    is read at the end of every build
b=board/batocera
kernel=("$b/gbc-aio/linux_patches" "$b/$board/linux_patches" "$b/$board/dts"
    "$b/$board/linux-defconfig-fragment.config")
late=("$b/$board/"{boot,fsoverlay,create-boot-script.sh,genimage.cfg,image.infos,post-build.sh})
# The toolchain is built on the kernel's user-space headers.
if git -C "$src" grep -qE '^(\+\+\+|---) .*(uapi|syscall)' -- "${kernel[@]}"; then
    kernel=()
fi
base_key=$({ dpkg-query -W
    git -C "$src" ls-files -s -- . "${kernel[@]/#/:!}" "${late[@]/#/:!}" \
        ":!$b/$other" ":!configs/batocera-gbc-*-cm4-aio.board"
    cat "$src/configs/batocera-$target.board"
} | sha256sum)
kernel_key=$(git -C "$src" ls-files -s -- "${kernel[@]}" | sha256sum)

if [ "$(cat "$out/.base_key" 2>/dev/null)" != "$base_key" ]; then
    rm -rf "$out"
    mkdir -p "$out"
    echo "$base_key" > "$out/.base_key"
fi

# Both targets build at the same time: half the threads each, for the packages
# built at once and for the jobs of each, keeps them within the memory.
jobs=$((($(nproc) + 1) / 2))

# Batocera's Makefile only configures: it sets --no-builtin-rules, which must
# not reach the packages' own makes. PARALLEL_BUILD turns on per-package
# directories, which building packages in parallel needs.
make -C "$src" DIRECT_BUILD=1 PARALLEL_BUILD=y MAKE_JLEVEL="$jobs" OUTPUT_DIR="$cache/output" \
    DL_DIR="$cache/dl" CCACHE_DIR="$cache/ccache" "$target-config"

# Packages without a Cargo.lock are vendored at download time: prefer the
# crate versions the release's rustc supports over the newest ones.
# CCACHE_BASEDIR lets the two trees share the host tools' objects.
buildroot() {
    CARGO_RESOLVER_INCOMPATIBLE_RUST_VERSIONS=fallback CCACHE_BASEDIR="$out" \
        make -C "$src/buildroot" O="$out" BR2_EXTERNAL="$src" \
        BR2_DL_DIR="$cache/dl" BR2_CCACHE_DIR="$cache/ccache" "$@"
}

if [ -e "$out/.kernel_key" ]; then
    # Packages that a build left unfinished, and those that hold its date.
    redo=$(buildroot -s show-info | python3 -c '
import json, os, sys
for name, p in json.load(sys.stdin).items():
    d = os.path.join(sys.argv[1], p.get("stamp_dir", "-"))
    if os.path.isdir(d) and not os.path.exists(d + "/.stamp_installed"):
        print(name)' "$out")
    redo+=" batocera-system batocera-splash"
    if [ "$(cat "$out/.kernel_key")" != "$kernel_key" ]; then
        redo+=" linux $(buildroot -s linux-show-recursive-rdepends)"
    fi
    echo ">>> $target: rebuilding" $redo
    buildroot -s $(printf '%s-dirclean ' $redo)
    # The build assembles target/ again from the packages' own directories.
    rm -rf "$out/target"
    # The keys track the kernel's configuration, not the checkout's dates.
    find "$src/$b" -name 'linux-defconfig*' -exec touch -d @0 {} +
fi
echo "$kernel_key" > "$out/.kernel_key"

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
ln "$out/images/batocera/images/$target"/batocera-*.img.gz* "$new/"
ls -d "$images"/*/ | sort -r | tail -n +6 | xargs -r rm -rf
ls -l "$new"
