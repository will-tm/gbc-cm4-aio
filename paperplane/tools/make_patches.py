#!/usr/bin/env python3
"""Write the changes to PaperPlane and its menu v0.2.0 as patches/CPU/, one per subsystem.

patches/common/ has what the mainboards share; the other directories have what
only the one with that CPU uses. Every file that paperplane-src and
paperplane-menu change, add or delete belongs to exactly one group below, so
no two patches touch the same file and they apply in any order. Groups named
menu-* are paperplane-menu's, the others paperplane-src's; what the clones'
.gitignore names is left out.

The script replaces patches/*/*.patch with one NN-NAME.patch per group that
has changes. It writes nothing if a changed file belongs to no group (add it
to one), or if a file of the present series is unchanged in the clones, as it
is in a clone without the patches: --drop leaves such files out.

    python3 -I tools/make_patches.py [--drop]
"""

import argparse
import glob
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCHES = os.path.join(ROOT, "patches")
BASE = "v0.2.0"

# Per directory, (name, message, prefixes): a group has the files whose path
# starts with one of its prefixes, and the longest prefix that matches
# decides. The message, a subject line and a description, starts the patch.
GROUPS = {
    "common": [
        ("image", """\
image: the GBC AIO mainboards' family

cm4-extlinux is the family of the mainboards' chips. An image has the chip's
kernel and device tree in the system partition's /boot, where U-Boot finds
them by an extlinux.conf. In front of it the loader is raw sectors, where the
boot ROMs of the RK3566 and the RK3506 look, or files on BOOT, where the
BCM2711's does.

A chip can be a 32-bit one: its data names the architecture, which decides the
library folder, glibc's loader and the programs the builder takes.

A device can say that its power key is a slide switch, pressed while it is
off: the menus then shut down at once. The ID of an SDIO Wi-Fi chip can name
the vendor alone, as Broadcom gives one chip several device IDs. A Wi-Fi chip
on USB can have Bluetooth, on the modules that Wi-Fi loads for it.
""",
         ["image/", "schema/", "manifest/", "locks/"]),
        ("mesa", """\
mesa: V3D beside Panfrost

One Mesa build serves both modules: Panfrost for the RK3566's Mali-G52, V3D
for the BCM2711's VideoCore VI, and vc4, the driver of the BCM2711's display
device, which hands a program that opens that device to V3D.
""",
         ["packages/mesa/", "locks/packages/mesa/", "tools/build_mesa.sh"]),
        ("packages", """\
packages: RetroArch, the cores and PPSSPP for the mainboards

PaperPlane builds them once per chip, with its CPU's flags: the RK3566 has
the Cortex-A55, the BCM2711 the Cortex-A72. For the mainboards, ParaLLEl N64
has a patch that puts the C buttons on the shoulder buttons, as there is no
right stick.

The RK3506's Cortex-A7 is 32-bit. A chip's packages.json can give its packages
another SDK and environment, so the same recipes build them. It has no GPU:
RetroArch gets the video driver ppkms, which scales the games on the CPU as
PaperPlane's shader does on the other chips, and shows them through KMS.
ParaLLEl N64 gets a renderer that draws with NEON on a processor core of its
own. As the chip has 128 MB of memory, the cartridge stays in its file, and
RetroArch keeps no copies of a save state to undo one.

gpSP, on every chip, runs code in video memory as the CPU's pipeline fetched
it. The Classic NES Series games check that before they start. PPSSPP, on
every chip, takes a button's release in its menus too, so the hotkey button
that opened one is not held any more after it, and shows no mouse cursor as
it quits, which vc4 would go on showing over the menu.
""",
         ["packages/", "locks/packages/", "tools/pkg.py", "sdk/"]),
        ("system", """\
system: a power switch, a system on flash, Bluetooth on USB

Switched off, the mainboard's power switch shuts down, so no screen of the text
menu uses the power key as a button.

The system can be on the mainboard's SPI NAND, a UBIFS volume that is only
read. GAMES is the volume beside it, mounted before the frontend starts, and
the card in the slot is the games card.

The Bluetooth of a USB chip runs on the modules that Wi-Fi loads: ppbt has
ppwifi load them, and a Wi-Fi that is switched off leaves them until Bluetooth
is off too. The shell reads input events of a 32-bit kernel.
""",
         ["system/"]),
        ("tools", """\
tools: the mainboards' builds and locks

The full build and the tests' inputs have the chips' kernels and loaders. The
RK3566's kernel patches are numbered from 3001, the BCM2711's from 4001, the
RK3506's from 5001. lock_cm4.py writes the hashes that the image builder
expects of a chip's kernel, loader and packages. The kernel's build, the
package builds and the library checks know 32-bit ARM.
""",
         ["tools/"]),
        ("tests", """\
tests: the mainboards' devices

The tests name every device, chip, patch series and package build. They have
the flash's GAMES and the USB chip's Bluetooth too. boot.sh and common.sh, on
the way to the first frame, are larger by what a system on flash needs.
""",
         ["tests/"]),
        ("docs", """\
docs: the mainboards' devices

The list of third-party software has what is in their images.
""",
         ["docs/", "README.md", "CHANGELOG.md", "CONTRIBUTING.md", "THIRD_PARTY.md", "LICENSES/"]),
        ("menu-src", """\
menu: the GBC AIO mainboards

src/chip/cm4/ has what is the same on all of them: the buttons, the battery and
the sound. A chip can name what to press for X and Y, which the shell does not
have: Select held with A or B. The DAC has no volume control, so the menu makes
a mixer control that alsa-lib's softvol scales every program's sound by. The
DAC also powers down when its clocks stop, so the stream of the button sounds
runs on with silence. The power switch shuts down at once, in a game too, and
there is no sleep.

A chip can leave systems out. With less than 256 MB of memory the menu keeps
fewer covers, and none while a game runs. A display without overlay planes
shows the game switcher in the game's place. The carousel's NEON loops are for
32-bit ARM too.
""",
         ["src/", "Makefile"]),
        ("menu-frontend", """\
frontend: the mainboards' chips

The build takes rk3566, bcm2711 and rk3506 as platforms and packs a folder for
each. The mainboards' settings are the same, so bcm2711.json and rk3506.json
take them from rk3566.json: Menu, the navigation switch's click, is the hotkey,
and its other combinations are on the D-pad, the face buttons and Select, as
the shoulder buttons need Select held.

The RK3506's programs are 32-bit, from PaperPlane's armhf SDK. Its RetroArch
does not draw with GL, so its folder has no shaders and none of RetroArch's
assets. A template's line can be for the chips with one system only.
""",
         ["frontend/", "scripts/", "themes/", "fonts/", "lang/", "third_party/"]),
        ("menu-tests", """\
tests: the mainboards' chips

The tests run for the three chips too, the unit tests and the drawing loops also
as 32-bit programs.
""",
         ["tests/", "bench/"]),
        ("menu-docs", """\
docs: the mainboards' chips

The lists of chips and platforms have the three.
""",
         ["docs/", "README.md", "CHANGELOG.md", "THIRD_PARTY.md"]),
    ],
    "bcm2711": [
        ("kernel", """\
bcm2711: the kernel

Linux 7.2 with the mainboard's device tree, which includes Linux's own for
the CM4. The patches add the JDI LT031MDZ4000 panel and, in vc4, the part of
it that the shell's lens shows; the MAX17048's charge status; for gpio-keys, a
button that gives the others a second code while it is held, and the D-pad as
the left stick; and brcmfmac's vendor code in the module itself, as there is no
/sbin/modprobe for the kernel to load it with. Six more are for vc4: a 32-bit
framebuffer device, which the menus draw on, and five from Raspberry Pi's
kernel, four for the DSI host and one for fewer clock requests to the
firmware.
""",
         ["chips/bcm2711/kernel/", "locks/chips/bcm2711/kernel/"]),
        ("loader", """\
bcm2711: the boot loader

The Raspberry Pi firmware and the U-Boot it loads, both files on the BOOT
partition. U-Boot starts the system partition that the boot control record
names. It has no USB, so it leaves the controller's power off, as Linux
expects it.
""",
         ["chips/bcm2711/loader/", "locks/chips/bcm2711/loader/", "tools/build_loader_bcm2711.sh",
          "packages/raspberrypi-firmware/"]),
        ("firmware", """\
bcm2711: the Wi-Fi firmware

The files of the Raspberry Pi CM4's CYW43455, from linux-firmware.
""",
         ["manifest/bcm2711-firmware.json", "packages/linux-firmware/"]),
        ("device", """\
bcm2711: the gbc-rpi-cm4-aio device

The chip's data, its locks and the device: the mainboard with a Raspberry Pi
CM4.
""",
         ["chips/bcm2711/", "locks/chips/bcm2711/", "devices/gbc-rpi-cm4-aio/", "manifest/gbc-rpi-cm4-aio",
          "locks/manifest/gbc-rpi-cm4-aio"]),
        ("menu-chip", """\
bcm2711: the menu's data for the chip

The names Linux has for its display (vc4), its GPU (V3D) and its I2S
controller.
""",
         ["src/chip/bcm2711/", "frontend/chips/bcm2711.json", "frontend/bcm2711/"]),
    ],
    "rk3506": [
        ("sdk", """\
rk3506: the 32-bit SDK and libraries

Debian's cross compilers for armhf, in one image per use, as sdk/glibc has
them for arm64, and the Debian libraries of the games, of Bluetooth and of its
sound.
""",
         ["sdk/armhf/", "packages/debian-sets/games-libs-armhf.json", "packages/debian-sets/bt-libs-armhf.json",
          "packages/debian-sets/btaudio-libs-armhf.json"]),
        ("kernel", """\
rk3506: the kernel

Linux 7.2 with device trees for the RK3506G2 and the mainboard v2.0. The
patches add what 7.2 lacks of the SoC, the pin matrix, the USB PHY, the PWM,
the temperature sensor, the fuses and the CPU's clock, and the AIC8800 driver
for the Wi-Fi module. The panel, its visible part, the MAX17048's charge status
and the gpio-keys driver's Select layer are the other mainboard's.
""",
         ["chips/rk3506/kernel/", "locks/chips/rk3506/kernel/"]),
        ("loader", """\
rk3506: the boot loader

Rockchip's memory setup, SPL and OP-TEE, then mainline U-Boot. The same build
starts a card and the mainboard's SPI NAND: U-Boot starts the system partition
that the card's boot control record names, or else the flash's UBIFS volume.
""",
         ["chips/rk3506/loader/", "locks/chips/rk3506/loader/", "tools/build_loader_rk3506.sh",
          "tools/rk3506_loader.py"]),
        ("firmware", """\
rk3506: the Wi-Fi and Bluetooth firmware

The files of the FCU760KAAMD module's AIC8800D80, from a repository of AICSemi's
driver.
""",
         ["manifest/rk3506-firmware.json", "packages/aic8800-firmware/"]),
        ("flash", """\
rk3506: the package for the SPI NAND

make_flash_rk3506.py writes the files that Rockchip's USB flash tools take from
a card image: the loader, the partitions and a UBI image with the system and
GAMES.
""",
         ["tools/make_flash_rk3506.py", "tests/unit/test_flash_rk3506.py"]),
        ("device", """\
rk3506: the gbc-rk3506-aio device

The chip's data, its locks and the device: the mainboard v2.0, with the
RK3506G2 in place of a Compute Module.
""",
         ["chips/rk3506/", "locks/chips/rk3506/", "devices/gbc-rk3506-aio/", "manifest/gbc-rk3506-aio",
          "locks/manifest/gbc-rk3506-aio"]),
        ("menu-chip", """\
rk3506: the menu's data for the chip

The names Linux has for its display (rockchip) and its sound card, and what a
chip without a GPU and with 128 MB of memory runs.
""",
         ["src/chip/rk3506/", "frontend/chips/rk3506.json", "frontend/rk3506/"]),
    ],
    "rk3566": [
        ("kernel", """\
rk3566: the kernel

Linux 7.2 with device trees for the module and the mainboard. The patches add
the JDI LT031MDZ4000 panel and, in the DSI host and the VOP2, the part of it
that the shell's lens shows; the MAX17048's charge status; for gpio-keys, a
button that gives the others a second code while it is held, and the D-pad as
the left stick; and brcmfmac's vendor code in the module itself, as there is no
/sbin/modprobe for the kernel to load it with.
""",
         ["chips/rk3566/kernel/", "locks/chips/rk3566/kernel/"]),
        ("loader", """\
rk3566: the boot loader

U-Boot's generic RK3568 build with Rockchip's memory setup and secure monitor.
It starts the system partition that the boot control record names, and gives
Linux a Bluetooth address made from the SoC's serial number: the module's chip
has the same default one on every board.
""",
         ["chips/rk3566/loader/", "locks/chips/rk3566/loader/", "tools/build_loader_rk3566.sh"]),
        ("firmware", """\
rk3566: the Wi-Fi firmware

The files of the Orange Pi CM4's AP6256, from Radxa's firmware package.
""",
         ["manifest/rk3566-firmware.json", "packages/radxa-firmware/"]),
        ("device", """\
rk3566: the gbc-opi-cm4-aio device

The chip's data, its locks and the device: the mainboard with an Orange Pi
CM4.
""",
         ["chips/rk3566/", "locks/chips/rk3566/", "devices/gbc-opi-cm4-aio/", "manifest/gbc-opi-cm4-aio",
          "locks/manifest/gbc-opi-cm4-aio"]),
        ("menu-chip", """\
rk3566: the menu's data for the chip

The names Linux has for its display (rockchip), its GPU (Panfrost) and its I2S
controller.
""",
         ["src/chip/rk3566/", "frontend/rk3566/"]),
    ],
}


def clone_of(name):
    """The clone a group or a patch file belongs to."""
    return "paperplane-menu" if re.match(r"(\d\d-)?menu-", name) else "paperplane-src"


def git(clone, tmp, *args):
    """git's output in the clone, with the index and new objects in tmp: nothing is written to the clone."""
    cwd = os.path.join(ROOT, clone)
    env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, clone), GIT_OBJECT_DIRECTORY=tmp,
               GIT_ALTERNATE_OBJECT_DIRECTORIES=os.path.join(cwd, ".git", "objects"))
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, stdout=subprocess.PIPE).stdout


def diff(clone, tmp, *args):
    return git(clone, tmp, "diff-index", "--cached", "--no-renames", *args)


def group_of(clone, rel):
    """The (directory, group name) the clone's file belongs to, or None."""
    found = [(len(p), cpu, name) for cpu, groups in GROUPS.items()
             for name, _, prefixes in groups if clone_of(name) == clone
             for p in prefixes if rel.startswith(p)]
    return max(found)[1:] if found else None


def series():
    """The (clone, file) pairs of the patches in patches/."""
    for path in glob.glob(os.path.join(PATCHES, "*", "*.patch")):
        with open(path, "rb") as f:
            for rel in re.findall(rb"^diff --git a/(.*) b/\1$", f.read(), re.M):
                yield clone_of(os.path.basename(path)), rel.decode()


def stop_if(files, why):
    if files:
        sys.exit(f"{why}:\n  " + "\n  ".join(sorted("/".join(f) for f in files)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--drop", action="store_true", help="leave out the series' files that are unchanged now")
    drop = parser.parse_args().drop
    with tempfile.TemporaryDirectory() as tmp:
        files, out = [], []
        for clone in ("paperplane-src", "paperplane-menu"):
            git(clone, tmp, "read-tree", BASE)
            git(clone, tmp, "add", "-A")
            files += [(clone, rel) for rel in diff(clone, tmp, "--name-only", "-z", BASE).decode().split("\0")[:-1]]
        stop_if([f for f in files if not group_of(*f)], "no group for")
        if not drop:
            stop_if(set(series()) - set(files), "in the series but unchanged now (--drop leaves them out)")
        for cpu, groups in GROUPS.items():
            n = 0
            for name, message, _ in groups:
                mine = [rel for clone, rel in files if group_of(clone, rel) == (cpu, name)]
                if not mine:
                    continue
                n += 1
                out.append((f"{cpu}/{n:02d}-{name}.patch", message.encode() + b"\n"
                            + diff(clone_of(name), tmp, "--binary", "--full-index", BASE, "--", *mine)))
    for path in glob.glob(os.path.join(PATCHES, "*", "*.patch")):
        os.remove(path)
    for name, text in out:
        path = os.path.join(PATCHES, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(text)
        print(path)


if __name__ == "__main__":
    main()
