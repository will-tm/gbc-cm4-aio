# Batocera for the GBC CM4 AIO

A patch series on [Batocera](https://github.com/batocera-linux/batocera.linux)
`batocera-44` that adds a target for each compute module the GBC CM4 AIO
mainboard takes: `gbc-rpi-cm4-aio` for the Raspberry Pi CM4 (BCM2711) and
`gbc-opi-cm4-aio` for the Orange Pi CM4 (RK3566). `batocera-src/` is a
gitignored clone; `patches/` is the source of truth.

```sh
./setup.sh      # clone batocera-44 into batocera-src/ and apply patches/
./build.sh      # make gbc-rpi-cm4-aio-build in Batocera's Docker image
./build.sh gbc-opi-cm4-aio-build
```

The image is copied to `images/`. `build.sh` runs Batocera's build
container privileged and builds on an ext4 file system that
`container-build.sh` loop-mounts from `build.ext4`, a sparse file: a macOS
bind mount cannot hold a Buildroot tree (case, permissions, tar's delayed
symlinks), and the build never touches the Docker VM's own disk. A full
build of one target needs about 80 GB of `build.ext4` and several hours; the
source downloads alone (`dl/`) are about 10 GB.

## Changing the series

Work on the `gbc-cm4-aio` branch in `batocera-src/`, amend the commit that
owns what changes, then regenerate the patches. No two commits touch the same
file.

```sh
rm patches/*.patch
git -C batocera-src format-patch batocera-44..HEAD -o ../patches
```

## What the targets share

`board/batocera/gbc-aio/` holds what the mainboard needs with either module:

- `linux_patches/`: the JDI LT031MDZ4000 DSI panel driver, and a max17040
  driver patch that leaves out the battery temperature when there is no
  thermistor channel and tells charging from discharging.

The shell's lens shows 640 × 576 of the 720 × 720 panel, 37 pixels from its
left and 54 from its top. The panel's `visible-area` in the device tree
makes it report that part as its mode, and a patch to each module's display
driver (vc4, Rockchip) drives the whole panel and places every plane at that
offset over black: the console, the splash, labwc, EmulationStation and the
emulators all draw a 640 × 576 screen.

Both present the D-pad, A, B, X, Y, Start and Select as one gpio-keys
gamepad with an `es_input.cfg` entry: B confirms, Select is the hotkey,
Select+Start quits a game. The navigation switch is Volume Up/Down and
Escape keys, and opening the SW1 power switch (GPIO5) shuts down, then
releases the power latch (GPIO11).

Outside the board directories the series adds the serial getty using
`BR2_TARGET_GENERIC_GETTY_TERM` (`gbc-rpi-cm4-aio` sets `xterm-256color`)
and a RetroArch patch without which Game Boy games in mGBA do not quit.

## What the images hold

`configs/batocera-board.common` lists the emulators:

| System | Default | Second |
| --- | --- | --- |
| NES | FCEUmm | Nestopia |
| Super Nintendo | Snes9x | |
| Mega Drive | Genesis Plus GX | PicoDrive |
| Game Boy, Game Boy Color | Gambatte | |
| Game Boy Advance | mGBA | |
| Nintendo 64 | Mupen64Plus | Mupen64Plus-Next |

Wi-Fi, Bluetooth, SSH and SFTP, the SMB share and EmulationStation's web
interface are in. Batocera's other emulators, Kodi, X11 and XWayland, the VPN
clients, Syncthing, pacman, the updates over BitTorrent, and what drives
external gamepads, light guns, wheels, arcade displays and Raspberry Pi cases
and HATs are not.

## `gbc-rpi-cm4-aio`

The target builds on `bcm2711`: the same kernel, defconfig, package
patches and root overlay, plus `board/batocera/broadcom/gbc-rpi-cm4-aio/`:

- `linux_patches/`: the panel, `gbc-aio-buttons` gamepad and MAX17048 fuel
  gauge overlays, and the `visible-area` patch for vc4.
- `boot/config.txt`: the overlays for the panel, the PCM5102A DAC over
  I2S, the power switch and latch and the navigation switch, and no boot
  delay, display or camera probes.

## `gbc-opi-cm4-aio`

The target builds on `rk3568`: the same kernel, defconfig and patches, plus
`board/batocera/rockchip/rk3568/gbc-opi-cm4-aio/`:

- `dts/rockchip/rk3566-orangepi-cm4.dtsi`: the module, with its PMIC, eMMC,
  SPI flash, Wi-Fi and Bluetooth.
- `dts/rockchip/rk3566-gbc-opi-cm4-aio.dts`: the mainboard, pin by pin
  (`hardware/board-map.md`).
- `linux_patches/`: the `visible-area` patch for the Rockchip DSI host and
  VOP2.
- `patches/uboot-rk356x/`: U-Boot gives Linux a Bluetooth address made from
  the SoC's serial number, as the module's chip has none of its own.
- `fsoverlay/etc/init.d/S07usbgadget`: USB-C as a serial console, a network
  port and a read-only drive with the boot partition.
- `post-build.sh`: no update check, as updates.batocera.org has no builds for
  this board.
- `boot/extlinux.conf` and `genimage.cfg`: an SD card image with U-Boot's
  generic RK3568 build.

The serial console on the GPIO14/15 test points runs at 1500000 baud. Over
USB-C the computer gets an address by DHCP, the module is at `root@10.77.0.1`
and `BATOCERA.local`, and its serial console logs in as root without a
password.

The device tree has the fuel gauge on both I2C buses it can be on: pins 80/82
on the mainboard v1.1, GPIO2/3 on v1.2.

The RK3566 boot ROM tries the module's SPI flash and eMMC before the card,
so a bootloader on either runs instead of the card's.
