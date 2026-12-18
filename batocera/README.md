# Batocera for the GBC CM4 AIO

A patch series on [Batocera](https://github.com/batocera-linux/batocera.linux)
`batocera-44` that adds a `gbc-aio-cm4` target: a BCM2711 image for the GBC
CM4 AIO mainboard. `batocera-src/` is a gitignored clone; `patches/` is the
source of truth.

```sh
./setup.sh      # clone batocera-44 into batocera-src/ and apply patches/
./build.sh      # make gbc-aio-cm4-build in Batocera's Docker image
```

The image is copied to `images/`. `build.sh` runs Batocera's build
container privileged and builds on an ext4 file system that
`container-build.sh` loop-mounts from `build.ext4`, a sparse file: a macOS
bind mount cannot hold a Buildroot tree (case, permissions, tar's delayed
symlinks), and the build never touches the Docker VM's own disk. A full
build needs about 180 GB of `build.ext4` and several hours; the source
downloads alone (`dl/`) are about 35 GB.

## Changing the series

Work on the `gbc-aio-cm4` branch in `batocera-src/`, commit there, then
regenerate the patches:

```sh
rm patches/*.patch
git -C batocera-src format-patch batocera-44..HEAD -o ../patches
```

## What the target adds

The target builds on `bcm2711`: the same kernel, defconfig, package
patches and root overlay, plus `board/batocera/broadcom/gbc-aio-cm4/`:

- `linux_patches/`: the JDI LT031MDZ4000 DSI panel driver and its overlay,
  the `gbc-aio-buttons` overlay, which makes the D-pad, A, B, X, Y, Start
  and Select one gpio-keys gamepad, the MAX17048 fuel gauge overlay, and a
  max17040 driver fix that leaves out the battery temperature when there
  is no thermistor channel.
- `boot/config.txt`: the panel, the PCM5102A DAC over I2S, the SW1 power
  switch (GPIO5, shutdown as soon as it opens) and power latch (GPIO11),
  the navigation switch as Volume Up/Down and Escape keys, and no boot
  delay, display or camera probes.
- An `es_input.cfg` entry for the gamepad: B confirms, Select is the
  hotkey, Select+Start quits a game.
- The lens: the shell shows 640 × 576 of the 720 × 720 panel, 37 pixels
  from its left and 54 from its top. The board's sysconfig
  `batocera.conf` sets `display.margin.DSI-1` there; labwc keeps every
  window inside it, fullscreen ones included (emulators keep their aspect
  ratio, centered), and EmulationStation draws a 640 × 576 window.

Outside the board directory the series adds two general features:
`display.margin.<output>` in `batocera-labwc-config` with labwc keeping
fullscreen windows inside `<margin>`, and the serial getty using
`BR2_TARGET_GENERIC_GETTY_TERM` (the board sets `xterm-256color`).
