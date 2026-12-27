#!/bin/sh
#
# Power up the GBC CM4 AIO in QEMU.
#
# Usage: ./run.sh [--opi | --rk3506] [--ui] [--review] [--no-host-gpu]
#                 [--flash FIRMWARE] [--sd IMAGE] [-- extra QEMU arguments]
#
# The machine boots like the board: the BCM2711 boot ROM reads the CM4's
# EEPROM bootloader, which runs on the VPU and loads start4.elf from the
# microSD card. The EEPROM is Raspberry Pi's CM4 bootloader, fetched once
# into .state/pieeprom.bin and checked against a pinned hash; the bootloader
# keeps its writes there. The card is .state/sd.img, a working copy seeded
# from IMAGE (a Batocera .img or .img.gz) on the first run or with
# SD_FRESH=1; IMAGE itself is only read.
#
#   default  UART0 (the TX/RX test points) on this terminal; Ctrl-A X quits
#   --ui     the board in a browser at http://127.0.0.1:8079 (UI_PORT), with
#            PL011 boot output followed by the mini UART; Ctrl-C quits
#   --review enable firmware logging and ttyS0 on cloned media (mtools),
#            then boot a snapshot of the initialized card when available
#            (tools/prime_review.py), otherwise boot the fresh UART card
# The CM4's Wi-Fi is on QEMU's user network (DHCP and NAT to the host's),
# behind the chip model's access points; with e2fsprogs installed they
# include the networks the card's batocera.conf joins (tools/card_wifi.py).
#
#   --opi    the board with an Orange Pi CM4 (RK3566): its boot ROM loads
#            U-Boot from the card, .state/sd-opi.img, and UART2 is the only
#            console; --review and --no-host-gpu do not apply
#   --rk3506 mainboard v2.0 (RK3506G2) instead: its boot ROM starts from the
#            NAND flash, .state/nand.img, which tools/nand_image.py lays out
#            from FIRMWARE, an unpacked Rockchip firmware package, on the
#            first run or with SD_FRESH=1. The card, .state/sd-rk3506.img, is
#            optional, UART0 the only console; Wi-Fi is the AIC8800D80
#   --no-host-gpu  draw V3D render jobs in software; by default the host's
#            OpenGL draws them (macOS, or Linux with libepoxy), falling back
#            to software per job
#
# QEMU's log (-d unimp,guest_errors: registers nothing models yet) goes to
# .state/qemu.log.

set -e

here="$(cd "$(dirname "$0")" && pwd)"
qemu="$here/qemu-src/build/qemu-system-aarch64"
state="${GBC_STATE_DIR:-$here/.state}"
eeprom="$state/pieeprom.bin"
sd="$state/sd.img"

EEPROM_COMMIT=14bd6c6bf3cfc717a8a7172055877a01612bd951
EEPROM_FILE=firmware-2711/default/pieeprom-2026-11-17.bin
EEPROM_SHA256=6b579ecce533f07526561d88da4838f77ac6e13afca3f9e75443d66403893af5

ui=
opi=
rk3506=
review=
image=
flash=
host_gpu=on
while :; do
    case "$1" in
        --review) ui=1; review=1; shift ;;
        --ui) ui=1; shift ;;
        --opi) opi=1; sd="$state/sd-opi.img"; shift ;;
        --rk3506) rk3506=1; sd="$state/sd-rk3506.img"; shift ;;
        --flash) flash="$2"; shift 2 ;;
        --sd) image="$2"; shift 2 ;;
        --no-host-gpu) host_gpu=off; shift ;;
        --) shift; break ;;
        *) break ;;
    esac
done

[ -x "$qemu" ] || { echo "run ./setup.sh first" >&2; exit 1; }
mkdir -p "$state"

if [ -n "$opi$rk3506" ] && [ -n "$review" ]; then
    echo "--review is for the Raspberry Pi CM4" >&2
    exit 1
fi

if [ -z "$opi$rk3506" ] && [ ! -f "$eeprom" ]; then
    echo "--- Fetching the CM4 EEPROM bootloader ---"
    curl -fsSL -o "$eeprom.tmp" \
        "https://raw.githubusercontent.com/raspberrypi/rpi-eeprom/$EEPROM_COMMIT/$EEPROM_FILE"
    echo "$EEPROM_SHA256  $eeprom.tmp" | shasum -a 256 -c - >/dev/null
    mv "$eeprom.tmp" "$eeprom"
fi

if [ -n "$image" ] && { [ ! -f "$sd" ] || [ -n "$SD_FRESH" ]; }; then
    echo "--- Seeding $sd from $image ---"
    case "$image" in
        *.gz) gzip -dc "$image" > "$sd.tmp" ;;
        *) cp "$image" "$sd.tmp" ;;
    esac
    # A 32 GB card, sparse: QEMU's SD card model takes power-of-two sizes,
    # and Batocera grows its userdata partition over the rest of the card.
    truncate -s "${SD_SIZE:-32G}" "$sd.tmp"
    mv "$sd.tmp" "$sd"
fi

nand="$state/nand.img"
if [ -n "$flash" ] && { [ ! -f "$nand" ] || [ -n "$SD_FRESH" ]; }; then
    echo "--- Laying $flash out as $nand ---"
    python3 -I "$here/tools/nand_image.py" "$flash" "$nand.tmp"
    mv "$nand.tmp" "$nand"
fi

# Diagnostic copies have BOOT_UART, second-stage UART and Linux earlycon.
if [ -n "$review" ]; then
    if [ ! -f "$state/diagnostic.bin" ] || [ ! -f "$state/aux.img" ] ||
       [ "$sd" -nt "$state/aux.img" ] || [ "$eeprom" -nt "$state/diagnostic.bin" ]; then
        python3 -I "$here/tools/review_media.py"
    fi
    eeprom="$state/diagnostic.bin"
    sd="$state/aux.img"
    if [ "$state/initialized.img" -nt "$sd" ] &&
       [ "$state/initialized.img" -nt "$eeprom" ]; then
        sd="$state/initialized.img"
    fi
    set -- -snapshot "$@"
fi

if [ -z "$rk3506" ] && [ -f "$sd" ]; then
    aps=$(python3 -I "$here/tools/card_wifi.py" "$sd" 2>/dev/null || true)
    # -global values escape a comma by doubling it
    [ -n "$aps" ] && set -- -global "cyw43455.aps=$(printf '%s' "$aps" |
                                                     sed 's/,/,,/g')" "$@"
fi
wifi=cyw43455
if [ -n "$opi" ]; then
    set -- -M gbc-opi-cm4-aio "$@"
elif [ -n "$rk3506" ]; then
    wifi=aic8800d80
    [ -f "$nand" ] && set -- -drive if=mtd,format=raw,file="$nand" "$@"
    set -- -M gbc-rk3506-aio "$@"
else
    set -- -M gbc-rpi-cm4-aio \
        -global bcm2711-v3d.host-gpu=$host_gpu \
        -drive if=mtd,format=raw,file="$eeprom" "$@"
fi
set -- -nic user,model=$wifi \
    -d unimp,guest_errors -D "$state/qemu.log" "$@"
if [ -f "$sd" ]; then
    set -- -drive if=sd,format=raw,file="$sd" "$@"
fi

if [ -z "$ui" ]; then
    exec "$qemu" -nographic -serial mon:stdio "$@"
fi

# The UI owns the child so bind failure cannot leave QEMU waiting on UART.
exec python3 -I "$here/ui/server.py" --port "${UI_PORT:-8079}" --launch "$qemu" "$@"
