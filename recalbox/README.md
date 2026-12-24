# Recalbox for the GBC CM4 AIO

A patch series on [Recalbox](https://gitlab.com/recalbox/recalbox) `10.1.2`
that adds a target for each compute module the GBC CM4 AIO mainboard takes:
`gbc-rpi-cm4-aio` for the Raspberry Pi CM4 (BCM2711) and `gbc-opi-cm4-aio`
for the Orange Pi CM4 (RK3566). `recalbox-src/` is a gitignored clone;
`patches/` is the source of truth.

```sh
./setup.sh      # clone Recalbox 10.1.2 into recalbox-src/ and apply patches/
./build.sh      # build gbc-rpi-cm4-aio in an Ubuntu 22.04 container
./build.sh gbc-opi-cm4-aio
```

The image is copied to `images/`. `build.sh` runs the container privileged
and builds on an ext4 file system that `container-build.sh` loop-mounts from
`build.ext4`, a sparse file: a macOS bind mount cannot hold a Buildroot tree.
CI builds both targets with the same `ci.sh`.

Recalbox's license allows neither selling it nor using it commercially: that
goes for these images too.

## Changing the series

Work on the `gbc-cm4-aio` branch in `recalbox-src/`, amend the commit that
owns what changes, then regenerate the patches. No two commits touch the same
file.

```sh
rm patches/*.patch
git -C recalbox-src format-patch -N --zero-commit 10.1.2..HEAD -o ../patches
```

## What the targets share

`BR2_PACKAGE_RECALBOX_GBC_AIO` goes on top of the Recalbox target of the
compute module, Raspberry Pi 4 (`rpi4_64`) or Anbernic RG353 (`rg353x`), and
leaves out what that one has for other hardware. `board/recalbox/gbc-aio/`
holds what the mainboard needs with either module:

- `kernel_patches/`: the JDI LT031MDZ4000 DSI panel driver, and a max17040
  driver patch that leaves out the battery temperature when there is no
  thermistor channel and tells charging from discharging.
- `fsoverlay/`: triggerhappy shuts down when the SW1 power switch (GPIO5)
  opens; the kernel then releases the power latch (GPIO11).
- `post-build.sh`: no update check, as Recalbox's servers only have images
  for other boards, the theme for small screens, and the serial console.

The shell's lens shows 640 × 576 of the 720 × 720 panel. As in the
[Batocera images](../batocera/README.md#what-the-targets-share), the panel's
`visible-area` in the device tree and a patch to each module's display driver
make every program draw a 640 × 576 screen at that place.

The D-pad, A, B, X, Y, Start and Select are one gpio-keys gamepad with an
`es_input.cfg` entry: Select is the hotkey, Select+Start quits a game. The
navigation switch is Volume Up/Down and Escape keys. EmulationStation reads
the battery level and charging from the MAX17048 fuel gauge
(`GbcAioBoard.h`).

## What the images hold

| System | Default | Second |
| --- | --- | --- |
| NES | Nestopia | FCEUmm |
| Super Nintendo | Snes9x | |
| Mega Drive | PicoDrive | Genesis Plus GX |
| Game Boy, Game Boy Color | Gambatte | |
| Game Boy Advance | mGBA | |
| Nintendo 64 | Mupen64Plus (Glide64mk2) | Mupen64Plus-Next |

Wi-Fi, Bluetooth, SSH and SFTP, the SMB share and the web manager are in.
Recalbox's other emulators, Kodi, X11 and XWayland, and what drives external
gamepads, arcade and CRT displays, remotes and Raspberry Pi cases are not.

## `gbc-rpi-cm4-aio`

`board/recalbox/gbc-rpi-cm4-aio/`:

- `kernel_patches/`: the panel, `gbc-aio-buttons` gamepad and MAX17048 fuel
  gauge overlays, and the `visible-area` patch for vc4.
- `config.txt`: the overlays for the panel, the PCM5102A DAC over I2S, the
  power switch and latch and the navigation switch.

## `gbc-opi-cm4-aio`

`board/recalbox/gbc-opi-cm4-aio/`:

- `dts/`: the module (`rk3566-orangepi-cm4.dtsi`) and the mainboard, pin by
  pin (`hardware/board-map.md`).
- `kernel_patches/`: the `visible-area` patch for the Rockchip DSI host and
  VOP2, and the Makefile line that has kbuild compile the device tree.
- `fsoverlay/etc/init.d/S07usbgadget`: USB-C as a serial console, a network
  port and a read-only drive with the boot partition.
- `patches/uboot/` and `uboot-fragment.config`: U-Boot gives Linux a Bluetooth
  address made from the SoC's serial number. The controller only has its
  default one, which Linux does not use.
- `extlinux.conf` and `genimage.cfg`: an SD card image with U-Boot's generic
  RK3568 build.

`package/orangepi-cm4-firmware` has the module's Wi-Fi and Bluetooth
firmware. The serial console on the GPIO14/15 test points runs at 1500000
baud. Over USB-C the computer gets an address by DHCP, the module is at
`root@10.77.0.1`, and its serial console logs in as root without a password.

The RK3566 boot ROM tries the module's SPI flash and eMMC before the card,
so a bootloader on either runs instead of the card's.
