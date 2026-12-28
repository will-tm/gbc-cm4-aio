# PaperPlane for the GBC CM4 AIO

A patch series on [PaperPlane](https://github.com/PaperPlaneOS/paperplane)
and its [menu](https://github.com/PaperPlaneOS/paperplane-menu), both
`v0.2.0`, that adds three devices: `gbc-rpi-cm4-aio` and `gbc-opi-cm4-aio`,
the mainboard with a Raspberry Pi CM4 (BCM2711) or an Orange Pi CM4 (RK3566),
and `gbc-rk3506-aio`, the mainboard v2.0 with its own RK3506G2.
`paperplane-src/` and `paperplane-menu/` are gitignored clones; `patches/` is
the source of truth.

```sh
./setup.sh      # clone PaperPlane and its menu and apply patches/
./build.sh      # build the gbc-rpi-cm4-aio image
./build.sh gbc-opi-cm4-aio
./build.sh gbc-rk3506-aio
```

The image goes to `images/`, with its SHA-256 and a manifest. For
`gbc-rk3506-aio`, a folder `*-flash` beside it has the same system for the
mainboard's flash.

The build needs an arm64 computer with Docker and Python 3.12 or later: a Mac
with the Xcode command line tools and
`brew install e2fsprogs mtools lz4 ffmpeg freetype librsvg`, or Ubuntu 24.04
with what `packages.sh` installs, where both scripts run as root.

`build.sh` runs the steps of PaperPlane's `tools/clean_build.sh` that the
device needs, then `tools/make_image.sh`. Compilers run in containers without
a network. Downloads and built packages are kept in `~/.cache/paperplane`,
the kernel, the loader, Mesa and the libraries in `paperplane-src/work/`: what
is there is not built again.

## Installing

Writing an image erases what it is written to. The image holds the system
only: the first start makes the `GAMES` partition over the rest of the
storage. Games go in its `Roms/`, a folder for each system, and BIOS files in
`Bios/`. A downloaded image is unpacked first: `xz -d FILE.img.xz`.
PaperPlane's updates have no files for these devices: a new version is a new
image.

On the Raspberry Pi CM4 Lite, write the image to a microSD card.

On the Orange Pi CM4 the image goes on the module's eMMC: PaperPlane starts
from the first MMC device, `/dev/mmcblk0`, and the card is the second. A card
with the [Batocera image](../batocera/) starts a module that has no bootloader
in its SPI flash or eMMC, and can write the eMMC over its USB-C network:

```sh
ssh root@10.77.0.1 'dd of=/dev/mmcblk0 bs=4M conv=fsync' < images/IMAGE.img
```

From then on the module starts from the eMMC, whatever card is in the socket.
MaskROM, the boot ROM's USB mode, writes it whatever it holds: power off, set
the boot mode switch (SW4), connect USB-C and power on. When
`rkdeveloptool ld` lists the module, set the switch back and write the image:

```sh
rkdeveloptool db rk356x_spl_loader_*.bin
rkdeveloptool wl 0 images/IMAGE.img
rkdeveloptool rd
```

The loader is packed in [rkbin](https://github.com/rockchip-linux/rkbin) by
`tools/boot_merger RKBOOT/RK3566MINIALL.ini`, an x86-64 Linux program.

A card can hold the games instead of the eMMC, as FAT32 or exFAT.

### Mainboard v2.0

The image starts from a microSD card, or the system goes on the mainboard's
flash and the card holds games only.

A card with the image starts when the flash is blank or holds PaperPlane, whose
loader prefers a card with a system. If the flash holds something else, press
BOOT (SW4) while powering on.

The flash is written over USB-C. Power on with BOOT pressed and no card in the
socket; when `rkdeveloptool ld` lists a device in `Maskrom` mode, run this in
the unpacked `*-flash` folder:

```sh
rkdeveloptool db MiniLoaderAll.bin
rkdeveloptool gpt parameter.txt
rkdeveloptool ul MiniLoaderAll.bin
rkdeveloptool wlx uboot uboot.img
rkdeveloptool wlx system system.img
rkdeveloptool rd
```

This erases the games and saves on the flash. What the system leaves of the
256 MB is `GAMES`; games also come from a card, as FAT32 or exFAT.

## Changing the series

Edit the files in the clones, then write the patches again:

```sh
python3 -I tools/make_patches.py
```

Each file belongs to one patch, by the table in that script. `patches/common/`
has what more than one device uses, `patches/bcm2711/`, `patches/rk3566/` and
`patches/rk3506/` what only one of them uses; the patches named `NN-menu-*`
are the menu's.

PaperPlane takes a kernel or loader only with the hash in its `locks/`. After
a change to one, run its `tools/build_*.sh` in `paperplane-src/`, then
`python3 -I tools/lock_cm4.py rk3566` (or `bcm2711`, `rk3506`), and review
what changed in `locks/`.

## What the devices share

The three chips are of one family, `cm4-extlinux` (`image/boot/cm4.py`):
U-Boot reads which of the two system partitions to start and boots Linux 7.2
from its `/boot`. RetroArch, its cores and PPSSPP are built for each chip's
CPU. One Mesa build has the drivers of both Compute Modules' GPUs, Panfrost and
V3D with vc4.

The shell's lens shows 640 × 576 of the 720 × 720 panel, 37 pixels from its
left and 54 from its top. The panel's `visible-area` in the device tree
makes it report that part as its mode, and a patch to each chip's display
driver (vc4, Rockchip) drives the whole panel and places every plane at that
offset over black: the console, the menu and the games all draw a 640 × 576
screen.

The D-pad, A, B, Start, Select and the navigation switch's click are one
gpio-keys gamepad. The click is PaperPlane's Menu button, the hotkey:
Menu+Start quits a game, Menu+Up and Menu+Down save and load its state. The
switch's other two ways are Volume Up/Down, and opening the SW1 power switch
shuts down, in a game too, then releases the power latch.

The shell covers the board's X and Y switches and has no shoulder buttons.
Select held turns the others into these, in the menu and in every game:

| Hold Select and press | Button | Game Boy Advance | Nintendo 64 |
| --- | --- | --- | --- |
| A | X | R | R |
| B | Y | L | Z |
| Left, Right | L, R | | C-left, C-right |
| Down, Up | L2, R2 | | C-down, C-up |

A button stays what it was pressed as until it is let go, whether Select is
still held or not. Select itself is sent when it is let go without another
button, so a game sees a short press; with Start it is sent at once. The menu's
hints say `Sel+A` and `Sel+B`.

There are no sticks: on the Nintendo 64 the D-pad is the stick, and Menu+A
switches between the two in every game. The Nintendo 64's L is Select.

The DAC has no volume control: the menu makes one, which alsa-lib's softvol
applies to every program's sound.

Two more kernel patches are in all three series. The max17040 driver leaves
out the battery temperature when there is no thermistor channel and tells
charging from discharging. The gpio-keys driver has the Select layer, from a
second code for each button in the device tree, and lets the D-pad act as the
left stick. On the Compute Modules brcmfmac has its vendor code in the module
itself, as there is no `/sbin/modprobe` for the kernel to load it with.

## What the images hold

The menu has these systems, `gbc-rk3506-aio` without Dreamcast and PSP, as the
RK3506 has no GPU:

| System | Emulator |
| --- | --- |
| Game Boy, Game Boy Color | Gambatte |
| Game Boy Advance | gpSP |
| Super Game Boy | mGBA |
| NES | FCEUmm |
| Super Nintendo | Snes9x |
| Nintendo 64 | ParaLLEl N64 with Glide64, on `gbc-rk3506-aio` with a renderer for the CPU |
| Mega Drive, Mega-CD, 32X, Master System, Game Gear, SG-1000 | PicoDrive |
| Dreamcast | Flycast |
| PlayStation | PCSX ReARMed |
| PSP | PPSSPP |
| PC Engine | Beetle PCE Fast |
| Arcade, Neo Geo | FinalBurn Neo |

Neo Geo Pocket, WonderSwan, Supervision, Atari 2600, Lynx, Pokémon Mini and
PICO-8 are there too. Wi-Fi, SSH and SFTP are in, off until switched on in
Settings. The Compute Modules' images also have PortMaster's ports, Tailscale
and Syncthing, `gbc-rk3506-aio` has Bluetooth.

`PP_NONCOMMERCIAL=0 ./build.sh` leaves out what may not be used commercially:
Snes9x, PicoDrive, FinalBurn Neo, ParaLLEl N64 and two themes.

## `gbc-rpi-cm4-aio`

- `chips/bcm2711/kernel/`: the kernel's configuration, the mainboard's device
  tree on top of Linux's own for the CM4, and the patches: the panel, the
  `visible-area` for vc4, the three above, a 32-bit framebuffer for the menus,
  and five of Raspberry Pi's for vc4 (the DSI host, and fewer clock requests
  to the firmware).
- `chips/bcm2711/loader/`: U-Boot, a file on the `BOOT` partition beside the
  Raspberry Pi firmware that loads it.

## `gbc-opi-cm4-aio`

- `chips/rk3566/kernel/`: the kernel's configuration, a device tree for the
  module (`rk3566-orangepi-cm4.dtsi`) and one for the mainboard, pin by pin
  (`hardware/board-map.md`), and the patches: the panel, the `visible-area`
  for the Rockchip DSI host and VOP2 and the three above.
- `chips/rk3566/loader/`: U-Boot's generic RK3568 build at sector 64, with
  Rockchip's memory setup and secure monitor.
- `packages/radxa-firmware/`: the firmware of the module's AP6256 Wi-Fi chip.

The serial console on the GPIO14/15 test points runs at 1500000 baud.

Both device trees have the fuel gauge on both I2C buses it can be on, one for
the mainboard v1.1 and one for v1.2.

## `gbc-rk3506-aio`

The RK3506G2 has three Cortex-A7 cores, 128 MB of memory and no GPU: its
programs are 32-bit, built with the compilers of `sdk/armhf/`, and the menu and
RetroArch draw with the CPU. A game has about 90 MB of the memory: a larger one,
as some of the Neo Geo's are, stops with an error in the menu.

- `chips/rk3506/kernel/`: the kernel's configuration, the mainboard's device
  tree, pin by pin (`hardware/board-map.md`), and the patches: the panel, the
  `visible-area` for the Rockchip DSI host and VOP, the two above, what
  Linux 7.2 lacks of the chip (pin matrix, USB PHY, PWM, temperature sensor,
  fuses, the CPU's clock from the PLLs) and the driver of the AIC8800D80
  Wi-Fi and Bluetooth chip.
- `chips/rk3506/loader/`: U-Boot, OP-TEE and Rockchip's memory setup and SPL,
  one build for the card and the flash.
- `packages/aic8800-firmware/`: the firmware of the Wi-Fi and Bluetooth chip.
- `packages/retroarch/`: its video driver `ppkms`, which scales and
  shows the games without a GPU.
- `packages/libretro-parallel-n64/`: the Nintendo 64's renderer, which draws
  with NEON on one core while the game runs on another. It leaves out pictures
  when it falls behind. A game stays in its file, so 64 MB ones run too; one in
  a `.zip` may have 16 MB.
- `tools/make_flash_rk3506.py`: the files for the flash, from the card image.
  The flash holds one UBI partition with two volumes, the read-only system and
  `GAMES`.

The serial console on the test points RX1 and TX1 runs at 1500000 baud.
