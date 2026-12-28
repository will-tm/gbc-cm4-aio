#!/usr/bin/env python3
"""Write qemu-src's changes to QEMU v11.0.0 as patches/CPU/, one per subsystem.

patches/common/ has what more than one machine uses, and the build files they
add lines to; the other directories have what only the machine with that CPU
uses. Every file qemu-src changes or adds belongs to exactly one group below,
so no two patches touch the same file and they apply in any order. The script
replaces patches/*/*.patch with one NN-NAME.patch per group that has changes,
and stops if a changed file belongs to no group: add it to one. Run
checkpatch on the result.

    python3 -I tools/make_patches.py
"""

import filecmp
import glob
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "qemu-src")
PATCHES = os.path.join(ROOT, "patches")
BASE = "98b060d"
SKIP_DIRS = {".git", "build", ".cache", "__pycache__", "subprojects"}

# Per directory, (name, subject, prefixes): a group has the files whose path,
# without a leading include/, starts with one of its prefixes. The longest
# prefix that matches decides.
GROUPS = {
    "common": [
        ("target-arm", "target/arm: the BCM2711 54 MHz timer, lock-free counter reads, Cortex-A55 registers, saved EL2 timers and secure registers",
         ["target/arm/"]),
        ("util", "util: microsecond main loop waits on hosts without ppoll",
         ["util/"]),
        ("hw-block", "hw/block: W25Q128 flash, W25X40 fast read dummy byte",
         ["hw/block/m25p80.c"]),
        ("hw-char", "hw/char: Rockchip's DesignWare UART",
         ["hw/char/dw_", "hw/char/meson.build"]),
        ("hw-i2c", "hw/i2c: Rockchip I2C controllers",
         ["hw/i2c/rockchip_", "hw/i2c/meson.build"]),
        ("hw-ssi", "hw/ssi: Rockchip serial flash controller",
         ["hw/ssi/rockchip_", "hw/ssi/meson.build"]),
        ("hw-gpio", "hw/gpio: Rockchip GPIO",
         ["hw/gpio/rockchip_"]),
        ("hw-dma", "hw/dma: PL330 peripheral acknowledge",
         ["hw/dma/pl330.c"]),
        ("hw-sd", "hw/sd: SDIO cards, image read-ahead, SDHCI auto CMD23, Rockchip's DesignWare controller",
         ["hw/sd/core.c", "hw/sd/sd.", "hw/sd/sdhci", "hw/sd/dw_"]),
        ("hw-net", "hw/net: simulated access points, the CYW43455 Wi-Fi and Bluetooth, a Bluetooth gamepad",
         ["hw/net/wifi_ap", "hw/net/cyw43455", "hw/net/bt_gamepad",
          "hw/net/trace-events"]),
        ("hw-sensor", "hw/sensor: MAX17048 fuel gauge",
         ["hw/sensor/"]),
        ("hw-misc", "hw/misc: the mainboard's battery and charger, a catch-all register block, Rockchip register banks",
         ["hw/misc/gbc_power", "hw/misc/bcm2711_stub",
          "hw/misc/rockchip_syscon", "hw/misc/trace-events"]),
        ("hw-display", "hw/display: Rockchip's DesignWare DSI host and the LT031MDZ4000 panel",
         ["hw/display/dw_", "hw/display/lt031mdz4000"]),
        ("hw-audio", "hw/audio: Rockchip I2S/TDM and SAI",
         ["hw/audio/rockchip_"]),
        ("build", "hw: build the devices of the machines",
         ["hw/arm/Kconfig", "hw/arm/meson.build", "hw/audio/meson.build",
          "hw/display/meson.build", "hw/gpio/meson.build",
          "hw/misc/meson.build", "hw/net/Kconfig", "hw/net/meson.build",
          "hw/sd/meson.build"]),
        ("system", "system: a device's writes drop the code translated there",
         ["system/memory.c"]),
    ],
    "bcm2711": [
        ("hw-intc", "hw/intc: GIC accesses without a current CPU",
         ["hw/intc/arm_gic.c"]),
        ("hw-char", "hw/char: BCM2835 mini UART",
         ["hw/char/bcm2835_"]),
        ("hw-timer", "hw/timer: BCM2835 system timer compares",
         ["hw/timer/bcm2835_"]),
        ("hw-i2c", "hw/i2c: BCM2835 I2C controllers",
         ["hw/i2c/bcm2835_", "hw/i2c/trace-events"]),
        ("hw-ssi", "hw/ssi: BCM2835 SPI controllers",
         ["hw/ssi/bcm2835_"]),
        ("hw-gpio", "hw/gpio: BCM2711 GPIO and the FXL6408 expander",
         ["hw/gpio/bcm2711_", "hw/gpio/fxl6408"]),
        ("hw-dma", "hw/dma: BCM2711 DMA controller",
         ["hw/dma/bcm2711_", "hw/dma/meson.build"]),
        ("hw-sd", "hw/sd: BCM2711 EMMC2",
         ["hw/sd/bcm2711_"]),
        ("hw-pci-host", "hw/pci-host: BCM2711 PCIe root complex",
         ["hw/pci-host/bcm2711_", "hw/pci-host/meson.build"]),
        ("hw-net", "hw/net: GENET and its PHY",
         ["hw/net/bcm2711_", "hw/net/bcm54210pe"]),
        ("hw-audio", "hw/audio: BCM2711 PCM/I2S",
         ["hw/audio/bcm2711_", "hw/audio/trace-events"]),
        ("hw-misc", "hw/misc: BCM2711 system blocks and the MXL7704 PMIC",
         ["hw/misc/bcm2711_", "hw/misc/mxl7704"]),
        ("hw-display", "hw/display: BCM2711 HVS, DSI and HDMI",
         ["hw/display/bcm2711_"]),
        ("hw-videocore", "hw/videocore: the VPU and the V3D GPU",
         ["hw/videocore/", "hw/Kconfig", "hw/meson.build", "meson.build"]),
        ("hw-arm", "hw/arm: the BCM2711 SoC and the gbc-rpi-cm4-aio board",
         ["hw/arm/bcm2711", "hw/arm/gbc-rpi-cm4-aio"]),
    ],
    "rk3506": [
        ("hw-block", "hw/block: W25N02KV serial NAND flash",
         ["hw/block/w25n02kv", "hw/block/Kconfig", "hw/block/meson.build"]),
        ("hw-net", "hw/net: the AIC8800D80 USB Wi-Fi",
         ["hw/net/aic8800d80"]),
        ("hw-usb", "hw/usb: DWC2 soft reset, a second controller, devices that leave the bus",
         ["hw/usb/hcd-dwc2.c"]),
        ("hw-misc", "hw/misc: RK3506 system blocks and Rockchip's hash engine",
         ["hw/misc/rk3506_", "hw/misc/rockchip_crypto"]),
        ("hw-display", "hw/display: RK3506 VOP",
         ["hw/display/rk3506_"]),
        ("hw-arm", "hw/arm: the RK3506 SoC and the gbc-rk3506-aio board",
         ["hw/arm/rk3506", "hw/arm/gbc-rk3506-aio"]),
    ],
    "rk3566": [
        ("hw-timer", "hw/timer: Rockchip timers",
         ["hw/timer/rockchip_", "hw/timer/meson.build"]),
        ("hw-sd", "hw/sd: the RK3566's eMMC controller",
         ["hw/sd/rockchip_"]),
        ("hw-misc", "hw/misc: RK3566 system blocks, IOMMU and the RK809 PMIC",
         ["hw/misc/rk3566_", "hw/misc/rk809", "hw/misc/rockchip_iommu"]),
        ("hw-display", "hw/display: RK3566 VOP2",
         ["hw/display/rk3566_"]),
        ("mali-g52", "hw/display: the Mali-G52 GPU",
         ["hw/display/mali", "hw/display/Kconfig"]),
        ("hw-arm", "hw/arm: the RK3566 SoC and the gbc-opi-cm4-aio board",
         ["hw/arm/rk3566", "hw/arm/gbc-opi-cm4-aio"]),
    ],
}


def git(*args, cwd, **kw):
    return subprocess.run(["git", *args], cwd=cwd, check=True, **kw)


def changed_files(tree):
    """Files under qemu-src that differ from, or are missing in, tree."""
    for dirpath, dirnames, filenames in os.walk(SRC):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name == ".DS_Store":
                continue
            src = os.path.join(dirpath, name)
            rel = os.path.relpath(src, SRC)
            dst = os.path.join(tree, rel)
            if not os.path.exists(dst) or not filecmp.cmp(src, dst, shallow=False):
                yield rel


def group_of(rel):
    """The (directory, group name) the file belongs to, or None."""
    path = rel.removeprefix("include/")
    found = [(len(p), cpu, name) for cpu, groups in GROUPS.items()
             for name, _, prefixes in groups
             for p in prefixes if path.startswith(p)]
    return max(found)[1:] if found else None


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tree = os.path.join(tmp, "tree")
        git("worktree", "add", "-q", "--detach", tree, BASE, cwd=SRC)
        try:
            files = sorted(changed_files(tree))
            orphans = [rel for rel in files if not group_of(rel)]
            if orphans:
                sys.exit("no group for:\n  " + "\n  ".join(orphans))
            for rel in files:
                dst = os.path.join(tree, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(os.path.join(SRC, rel), "rb") as f, open(dst, "wb") as g:
                    g.write(f.read())
            git("add", "-A", cwd=tree)
            out = []
            for cpu, groups in GROUPS.items():
                n = 0
                for name, subject, _ in groups:
                    mine = [rel for rel in files
                            if group_of(rel) == (cpu, name)]
                    if not mine:
                        continue
                    diff = git("diff", "--cached", "--", *mine, cwd=tree,
                               capture_output=True).stdout
                    n += 1
                    out.append((f"{cpu}/{n:02d}-{name}.patch", subject, diff))
        finally:
            git("worktree", "remove", "--force", tree, cwd=SRC)
    for p in glob.glob(os.path.join(PATCHES, "*", "*.patch")):
        os.remove(p)
    for name, subject, diff in out:
        path = os.path.join(PATCHES, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(f"{subject}\n\n".encode() + diff)
        print(path)


if __name__ == "__main__":
    main()
