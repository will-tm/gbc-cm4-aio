<div align="center">

<img src="assets/hero.png" alt="A clear Game Boy Color with the GBC CM4 AIO mainboard inside, running EmulationStation" height="200">

# GBC CM4 AIO

**A Raspberry Pi or Orange Pi Compute Module 4 inside a Game Boy Color: a drop-in mainboard for the original shell,
Batocera, Recalbox and PaperPlane images for it, and QEMU machines that emulate the whole board.**

[![KiCad](https://img.shields.io/badge/KiCad-10-314cb0?logo=kicad&logoColor=white)](hardware/mainboard/gbc-cm4-aio.kicad_pro)
[![QEMU](https://img.shields.io/badge/QEMU-v11.0.0-ff6600)](qemu/)
[![Batocera](https://img.shields.io/badge/Batocera-44-3f8ad8)](batocera/)
[![Recalbox](https://img.shields.io/badge/Recalbox-10.1.2-3f8ad8)](recalbox/)
[![PaperPlane](https://img.shields.io/badge/PaperPlane-0.2.0-3f8ad8)](paperplane/)

**[Hardware](#hardware) · [Software](#software) · [Emulator](#emulator) · [Controls](#controls)**

</div>

## New insides, same shell

- **Drop-in:** the board fits an unmodified Game Boy Color shell, with its buttons, lens, speaker grille and battery
  bay.
- **CM4:** a Raspberry Pi CM4 Lite (BCM2711, four Cortex-A72 cores, VideoCore VI) or an Orange Pi CM4 (RK3566, four
  Cortex-A55 cores, Mali-G52) with Wi-Fi and Bluetooth, booting from microSD.
- **Display:** the 3.1" 720 × 720 IPS panel used in GBC kits, over DSI. The image is cropped to the 640 × 576 area
  the lens shows.
- **Sound:** a PCM5102A I2S DAC into a PAM8302A speaker amplifier and a headphone jack.
- **Power:** an 1800 mAh cell with an MCP73871 charger on USB-C, a MAX17048 fuel gauge, and a latching power switch
  that shuts Linux down cleanly.
- **Software:** Batocera, Recalbox or PaperPlane, with the board's display, buttons, audio and power switch
  configured.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/overview-dark.svg">
    <img alt="A Raspberry Pi Compute Module 4 Lite boots Batocera from microSD and runs EmulationStation, RetroArch and the emulators. It reads the GPIO gamepad and volume switch, drives the JDI display over two DSI lanes and controls the backlight by PWM. The lens shows 640 × 576 of the 720 × 720 panel. An I2S DAC feeds the headphone jack and speaker amplifier. USB-C carries USB 2.0 and charges the 1800 mAh cell. A boost converter supplies 5 V, a fuel gauge monitors the cell and a latch keeps power on while Linux shuts down. A browser or phone connects over Wi-Fi and controllers connect over Bluetooth." src="assets/overview-light.svg">
  </picture>
</p>

The diagram shows the Raspberry Pi CM4; the Orange Pi CM4 takes its place on the same connectors.

## Hardware

<p align="center">
  <img src="https://will-tm.github.io/gbc-cm4-aio/pcb-3d.png" alt="3D render of the back of mainboard v1.2, with the CM4, display connector, USB-C and audio parts" width="49%">
  <img src="https://will-tm.github.io/gbc-cm4-aio/pcb-3d-rk3506.png" alt="3D render of the back of mainboard v2.0, with the RK3506G2, Wi-Fi module and antenna, display connector, USB-C and audio parts" width="49%">
</p>

There are two mainboards. v1.2, on the left, takes a Compute Module. v2.0 carries its own SoC, memory and radio instead,
and has a PaperPlane image.

| Part    | v1.2                                                                    | v2.0                                                                   |
| ------- | ----------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| Compute | Raspberry Pi CM4 Lite, 4 GB, wireless (rev 1.1), or Orange Pi CM4, 4 GB | Rockchip RK3506G2: three Cortex-A7 cores, 128 MB DDR3L in the package  |
| Storage | microSD (J4)                                                            | 256 MB SPI NAND flash (U13), microSD (J4)                              |
| Radio   | The CM4's Wi-Fi and Bluetooth                                           | FCU760K module (U20, AIC8800D80): Wi-Fi 6, Bluetooth 5.4, chip antenna |
| USB     | USB-C (P1): charging and the CM4's USB 2.0                              | USB-C (P1): charging and the SoC's USB 2.0                             |

Both have:

| Part    | Detail                                                                                   |
| ------- | ---------------------------------------------------------------------------------------- |
| Display | JDI LT031MDZ4000, 720 × 720 IPS, DSI1, on its adapter board                              |
| Input   | D-pad, A, B, Start, Select, a three-way navigation switch (SW3), extra X/Y contacts (J6) |
| Sound   | PCM5102A or, on v2.0, PCM5100A DAC (U5), PAM8302A amplifier, speaker, headphone jack     |
| Power   | MCP73871 charger (U9), TPS61022 boost, MAX17048G fuel gauge (U4), GPIO power latch (Q3)  |

Each Compute Module has its own image and its own QEMU machine:

|                 | Raspberry Pi CM4 Lite | Orange Pi CM4                     |
| --------------- | --------------------- | --------------------------------- |
| SoC             | BCM2711               | RK3566                            |
| CPU             | 4 × Cortex-A72        | 4 × Cortex-A55                    |
| GPU             | VideoCore VI          | Mali-G52                          |
| Boots from      | microSD               | SPI flash, eMMC, microSD in order |
| Image target    | `gbc-rpi-cm4-aio`     | `gbc-opi-cm4-aio`                 |
| QEMU machine    | `gbc-rpi-cm4-aio`     | `gbc-opi-cm4-aio`                 |

On the Orange Pi CM4, a bootloader in the module's SPI flash or eMMC runs instead of the card's.

Mainboard v2.0's image target and QEMU machine are both `gbc-rk3506-aio`. It boots from its NAND flash or microSD.

The KiCad projects are in [`hardware/`](hardware/), the mainboards in KiCad 10 and the adapters in KiCad 8:

- [`mainboard`](hardware/mainboard/gbc-cm4-aio.kicad_pro): the GBC mainboard, v1.2. Its schematic is a block
  diagram over five sheets: power, compute module, display, audio and controls.
- [`mainboard-rk3506`](hardware/mainboard-rk3506/gbc-cm4-aio.kicad_pro): the mainboard with an RK3506G2, v2.0. Its
  eight sheets are power, SoC, the SoC's supplies, storage, wireless, display, audio and controls.
- [`lt031mdz4000-adapter`](hardware/lt031mdz4000-adapter/gbc-cm4-aio-flex.kicad_pro): the DSI adapter for the
  LT031MDZ4000 panel.
- [`ls029b3sx02-adapter`](hardware/ls029b3sx02-adapter/gbc-cm4-aio-flex.kicad_pro): an evaluation adapter for the Sharp
  LS029B3SX02, on v1.2 only: the panel takes four DSI lanes and the RK3506G2 has two.

Which GPIO drives what is in the [board map](hardware/board-map.md).

## Software

[`batocera/`](batocera/) is a patch series on Batocera 44, [`recalbox/`](recalbox/) one on Recalbox 10.1.2 and
[`paperplane/`](paperplane/) one on PaperPlane 0.2.0, each with a target for each module; PaperPlane has one for
mainboard v2.0 too. Each configures the LT031MDZ4000 panel, the I2S DAC, the gamepad, the fuel gauge, and the power
switch and latch.

```sh
cd batocera
./setup.sh                         # clone Batocera 44, apply the patch series
./build.sh gbc-rpi-cm4-aio-build   # Raspberry Pi CM4
./build.sh gbc-opi-cm4-aio-build   # Orange Pi CM4
```

```sh
cd recalbox
./setup.sh                         # clone Recalbox 10.1.2, apply the patch series
./build.sh gbc-rpi-cm4-aio         # Raspberry Pi CM4
./build.sh gbc-opi-cm4-aio         # Orange Pi CM4
```

```sh
cd paperplane
./setup.sh                         # clone PaperPlane 0.2.0 and its menu, apply the patch series
./build.sh gbc-rpi-cm4-aio         # Raspberry Pi CM4
./build.sh gbc-opi-cm4-aio         # Orange Pi CM4
./build.sh gbc-rk3506-aio          # Mainboard v2.0
```

PaperPlane builds on an arm64 Mac or Ubuntu 24.04. Its Orange Pi CM4 image goes on the module's eMMC, mainboard v2.0's on
a microSD card or the board's flash ([installing](paperplane/README.md#installing)).

## Emulator

[`qemu/`](qemu/) is a patch series on QEMU v11.0.0 with a machine for each module and one for mainboard v2.0, which has
an RK3506G2 instead of a module. They run unmodified images and model the board's parts: the panel over DSI, the GPU,
audio, the buttons, the battery and charger, Wi-Fi and Bluetooth.

- **Raspberry Pi CM4:** the VideoCore VPU runs the module's EEPROM bootloader and `start4.elf`, which load Linux on
  the A72 cores. The V3D GPU is drawn on the host GPU.
- **Orange Pi CM4:** the boot ROM loads U-Boot from SPI flash, eMMC or the card, which loads Linux on the A55 cores.
  The Mali-G52 GPU runs on the host CPU.
- **Mainboard v2.0:** `gbc-rk3506-aio`. The boot ROM loads U-Boot from the NAND flash or the card, which loads Linux on
  the A7 cores. It boots PaperPlane's and Luckfox's Lyra images.

```sh
cd qemu
./setup.sh                         # clone QEMU v11.0.0, apply the patch series, build
./run.sh --ui --sd IMAGE           # Raspberry Pi CM4; the board UI opens at http://127.0.0.1:8079
./run.sh --opi --ui --sd IMAGE     # Orange Pi CM4
./run.sh --rk3506 --ui --sd IMAGE  # Mainboard v2.0
./run.sh --rk3506 --ui --flash DIR # its flash instead, DIR an unpacked SPI NAND firmware package
```

The UI draws the board in a clear Game Boy Color shell with the console beside it, and takes the buttons from the
mouse or keyboard. [`qemu/AGENTS.md`](qemu/AGENTS.md) covers the layout and conventions.

## Controls

| Input                     | Action                         |
| ------------------------- | ------------------------------ |
| SELECT + START            | Quit the game to the menu      |
| Navigation switch up/down | Volume up/down                 |
| Navigation switch click   | Escape                         |
| Power switch              | Power on; off shuts Linux down |

The D-pad and face buttons form one gamepad, so the usual hotkeys of Batocera and Recalbox apply, with SELECT as the
hotkey. On PaperPlane the navigation switch's click is the Menu button and the hotkey: Menu + START quits the game.

## Development

- [`AGENTS.md`](AGENTS.md): the repository layout, and what to regenerate after a change.
- [`qemu/AGENTS.md`](qemu/AGENTS.md): the emulator's patch series and device models.

CircleCI renders the mainboards in 3D on board changes and, on `main`, publishes the pictures above. A `v*` tag on
`main` builds every image, exports every board's Gerbers and drill files, and publishes them as the tag's GitHub
release.

## Disclaimers

GBC CM4 AIO is provided **as is, without any warranty**: you modify your device at your own risk.

- It is an independent hardware and software project, not affiliated with or endorsed by Nintendo, Raspberry Pi or
  Orange Pi. Nintendo and Game Boy Color are trademarks of Nintendo.
- No games are included.
