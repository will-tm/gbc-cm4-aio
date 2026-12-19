#!/usr/bin/env python3
"""Write qemu-src's changes to QEMU v11.0.0 as patches/, one per file group.

Every file qemu-src changes or adds belongs to exactly one group below, so
no two patches touch the same file and they apply in any order. The script
replaces patches/*.patch with one NN-NAME.patch per group that has changes,
and stops if a changed file belongs to no group: add it to one. Run
checkpatch on the result.

    python3 -I tools/make_patches.py
"""

import filecmp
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

# (name, subject, paths): a path is a file or a directory prefix. New groups
# go at the end, so the patches before them keep their numbers.
GROUPS = [
    ("target-arm", "target/arm: the BCM2711 54 MHz timer, lock-free counter reads, Cortex-A55 registers, saved EL2 timers",
     ["target/arm/"]),
    ("hw-intc", "hw/intc: GIC accesses without a current CPU",
     ["hw/intc/"]),
    ("hw-block", "hw/block: W25X40 fast read dummy byte",
     ["hw/block/"]),
    ("hw-char", "hw/char: BCM2835 mini UART",
     ["hw/char/", "include/hw/char/"]),
    ("hw-timer", "hw/timer: BCM2835 system timer compares",
     ["hw/timer/"]),
    ("hw-i2c", "hw/i2c: BCM2835 I2C controllers",
     ["hw/i2c/", "include/hw/i2c/"]),
    ("hw-ssi", "hw/ssi: BCM2835 SPI controllers",
     ["hw/ssi/", "include/hw/ssi/"]),
    ("hw-gpio", "hw/gpio: BCM2711 GPIO and the FXL6408 expander",
     ["hw/gpio/", "include/hw/gpio/"]),
    ("hw-dma", "hw/dma: BCM2711 DMA controller, PL330 peripheral acknowledge",
     ["hw/dma/", "include/hw/dma/"]),
    ("hw-sd", "hw/sd: SDIO cards, the BCM2711 EMMC2, image read-ahead, SDHCI auto CMD23",
     ["hw/sd/", "include/hw/sd/"]),
    ("hw-pci-host", "hw/pci-host: BCM2711 PCIe root complex",
     ["hw/pci-host/", "include/hw/pci-host/"]),
    ("hw-net", "hw/net: GENET, its PHY and the CYW43455 Wi-Fi and Bluetooth",
     ["hw/net/", "include/hw/net/"]),
    ("hw-audio", "hw/audio: BCM2711 PCM/I2S",
     ["hw/audio/", "include/hw/audio/"]),
    ("hw-sensor", "hw/sensor: MAX17048 fuel gauge",
     ["hw/sensor/", "include/hw/sensor/"]),
    ("hw-misc", "hw/misc: BCM2711 system blocks and the board's power parts",
     ["hw/misc/", "include/hw/misc/"]),
    ("hw-display", "hw/display: BCM2711 HVS, DSI and HDMI",
     ["hw/display/", "include/hw/display/"]),
    ("hw-videocore", "hw/videocore: the VPU and the V3D GPU",
     ["hw/videocore/", "include/hw/videocore/", "hw/Kconfig",
      "hw/meson.build", "meson.build"]),
    ("hw-arm", "hw/arm: the BCM2711 SoC and the gbc-cm4-aio board",
     ["hw/arm/", "include/hw/arm/"]),
    ("util", "util: microsecond main loop waits on hosts without ppoll",
     ["util/"]),
    ("rk3566", "hw: the Rockchip RK3566 SoC and the gbc-aio-opi-cm4 board",
     [
      "hw/arm/gbc-aio-opi-cm4.c",
      "hw/arm/rk3566.c",
      "hw/audio/rockchip_i2s_tdm.c",
      "hw/char/dw_apb_uart.c",
      "hw/display/dw_mipi_dsi.c",
      "hw/display/lt031mdz4000.c",
      "hw/display/rk3566_vop2.c",
      "hw/gpio/rockchip_gpio.c",
      "hw/i2c/rockchip_i2c.c",
      "hw/misc/rk3566_ddr.c",
      "hw/misc/rk3566_misc.c",
      "hw/misc/rk3566_syscon.c",
      "hw/misc/rk809.c",
      "hw/misc/rockchip_iommu.c",
      "hw/sd/dw_mshc.c",
      "hw/sd/rockchip_sdhci.c",
      "hw/ssi/rockchip_sfc.c",
      "hw/timer/rockchip_timer.c",
      "include/hw/arm/rk3566.h",
      "include/hw/audio/rockchip_i2s_tdm.h",
      "include/hw/char/dw_apb_uart.h",
      "include/hw/display/dw_mipi_dsi.h",
      "include/hw/display/lt031mdz4000.h",
      "include/hw/display/rk3566_vop2.h",
      "include/hw/gpio/rockchip_gpio.h",
      "include/hw/i2c/rockchip_i2c.h",
      "include/hw/misc/rk3566_ddr.h",
      "include/hw/misc/rk3566_misc.h",
      "include/hw/misc/rk3566_syscon.h",
      "include/hw/misc/rk809.h",
      "include/hw/misc/rockchip_iommu.h",
      "include/hw/sd/dw_mshc.h",
      "include/hw/sd/rockchip_sdhci.h",
      "include/hw/ssi/rockchip_sfc.h",
      "include/hw/timer/rockchip_timer.h",
     ]),
    ("mali-g52", "hw/display: the Mali-G52 GPU",
     [
      "hw/display/mali-g52.c",
      "hw/display/mali/mali-exec.h",
      "hw/display/mali/mali-float.h",
      "hw/display/mali/mali-format.c",
      "hw/display/mali/mali-format.h",
      "hw/display/mali/mali-fragment.c",
      "hw/display/mali/mali-fragment.h",
      "hw/display/mali/mali-isa.c",
      "hw/display/mali/mali-isa.h",
      "hw/display/mali/mali-job.c",
      "hw/display/mali/mali-job.h",
      "hw/display/mali/mali-mem.c",
      "hw/display/mali/mali-message.c",
      "hw/display/mali/mali-raster.c",
      "hw/display/mali/mali-shader.c",
      "hw/display/mali/mali-state.c",
      "hw/display/mali/mali-state.h",
      "hw/display/mali/mali-texcomp.c",
      "hw/display/mali/mali-texcomp.h",
      "hw/display/mali/mali-texture.c",
      "hw/display/mali/mali-texture.h",
      "hw/display/mali/mali-tile.c",
      "hw/display/mali/mali-tiler.c",
      "hw/display/mali/mali.h",
      "include/hw/display/mali-g52.h",
     ]),
]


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
    """The group that names the file, else the one that has its directory."""
    for name, _, paths in GROUPS:
        if rel in paths:
            return name
    for name, _, paths in GROUPS:
        if any(p.endswith("/") and rel.startswith(p) for p in paths):
            return name
    return None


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
            for name, subject, _ in GROUPS:
                mine = [rel for rel in files if group_of(rel) == name]
                if not mine:
                    continue
                diff = git("diff", "--cached", "--", *mine, cwd=tree,
                           capture_output=True).stdout
                out.append((name, subject, diff))
        finally:
            git("worktree", "remove", "--force", tree, cwd=SRC)
    for p in os.listdir(PATCHES):
        if p.endswith(".patch"):
            os.remove(os.path.join(PATCHES, p))
    for i, (name, subject, diff) in enumerate(out, 1):
        path = os.path.join(PATCHES, f"{i:02d}-{name}.patch")
        with open(path, "wb") as f:
            f.write(f"{subject}\n\n".encode() + diff)
        print(path)


if __name__ == "__main__":
    main()
