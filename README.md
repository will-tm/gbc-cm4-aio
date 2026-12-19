<div align="center">

<img src="assets/hero.png" alt="A clear Game Boy Color with the GBC CM4 AIO mainboard inside, running EmulationStation" height="200">

# GBC CM4 AIO

**A Raspberry Pi Compute Module 4 inside a Game Boy Color: a drop-in mainboard for the original shell, a Batocera
image for it, and a QEMU machine that emulates the whole board.**

[![KiCad](https://img.shields.io/badge/KiCad-8-314cb0?logo=kicad&logoColor=white)](hardware/mainboard/gbc-cm4-aio.kicad_pro)
[![QEMU](https://img.shields.io/badge/QEMU-v11.0.0-ff6600)](qemu/)
[![Batocera](https://img.shields.io/badge/Batocera-40-3f8ad8)](qemu/image-patches/)

**[Hardware](#hardware) · [Software](#software) · [Emulator](#emulator) · [Controls](#controls)**

</div>

## New insides, same shell

- **Drop-in:** the board fits an unmodified Game Boy Color shell, with its buttons, lens, speaker grille and battery
  bay.
- **CM4:** a Compute Module 4 Lite (BCM2711, four Cortex-A72 cores, VideoCore VI) with Wi-Fi and Bluetooth, booting
  from microSD.
- **Display:** the 3.1" 720 × 720 IPS panel used in GBC kits, over DSI. The image is cropped to the 640 × 576 area
  the lens shows.
- **Sound:** a PCM5102A I2S DAC into a PAM8302A speaker amplifier and a headphone jack.
- **Power:** an 1800 mAh cell with an MCP73871 charger on USB-C, a MAX17048 fuel gauge, and a latching power switch
  that shuts Linux down cleanly.
- **Software:** Batocera, with the board's display, buttons, audio and power switch configured.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/overview-dark.svg">
    <img alt="A Raspberry Pi Compute Module 4 Lite boots Batocera from microSD and runs EmulationStation, RetroArch and the emulators. It reads the GPIO gamepad and volume switch, drives the JDI display over two DSI lanes and controls the backlight by PWM. The lens shows 640 × 576 of the 720 × 720 panel. An I2S DAC feeds the headphone jack and speaker amplifier. USB-C carries USB 2.0 and charges the 1800 mAh cell. A boost converter supplies 5 V, a fuel gauge monitors the cell and a latch keeps power on while Linux shuts down. A browser or phone connects over Wi-Fi and controllers connect over Bluetooth." src="assets/overview-light.svg">
  </picture>
</p>

## Hardware

<p align="center"><img src="hardware/mainboard/pcb-3d.png" alt="3D render of the GBC CM4 AIO mainboard's back, with the CM4, display connector, USB-C and audio parts" width="80%"></p>

| Part    | Detail                                                                                   |
| ------- | ---------------------------------------------------------------------------------------- |
| Module  | Raspberry Pi CM4 Lite, 4 GB, wireless (rev 1.1)                                          |
| Storage | microSD (J4)                                                                             |
| Display | JDI LT031MDZ4000, 720 × 720 IPS, DSI1, on its adapter board                              |
| Input   | D-pad, A, B, Start, Select, a three-way navigation switch (SW3), extra X/Y contacts (J6) |
| Sound   | PCM5102A DAC (U5), PAM8302A amplifier, speaker and headphone jack (J2)                   |
| Power   | MCP73871 charger (U9), TPS61022 boost, MAX17048G fuel gauge (U4), GPIO power latch (Q3)  |
| USB     | USB-C (P1): charging and the CM4's USB 2.0                                               |
| Radio   | The CM4's Wi-Fi and Bluetooth                                                            |

The KiCad 8 projects are in [`hardware/`](hardware/):

- [`mainboard`](hardware/mainboard/gbc-cm4-aio.kicad_pro): the GBC mainboard, v1.2.
- [`lt031mdz4000-adapter`](hardware/lt031mdz4000-adapter/gbc-cm4-aio-flex.kicad_pro): the DSI adapter for the
  LT031MDZ4000 panel.
- [`ls029b3sx02-adapter`](hardware/ls029b3sx02-adapter/gbc-cm4-aio-flex.kicad_pro): an evaluation adapter for the Sharp
  LS029B3SX02.

Which GPIO drives what is in the [board map](hardware/board-map.md).

## Software

The image is Batocera 40 for the BCM2711, with a `gbc-aio-cm4` board target: its `config.txt` loads the
LT031MDZ4000 panel overlay, the I2S DAC, the power switch and latch, and the button overlays. Changes to that tree
are kept as patches in [`qemu/image-patches/`](qemu/image-patches/), with notes on what to rebuild for each.

## Emulator

[`qemu/`](qemu/) is a QEMU v11.0.0 machine, `-M gbc-cm4-aio`, that runs the unmodified image: the VideoCore VPU runs
the CM4's EEPROM bootloader and `start4.elf`, which load Linux on the A72 cores. It models the board's parts: the
panel over DSI, the V3D GPU (drawn on the host GPU), audio, the buttons, the battery and charger, Wi-Fi and
Bluetooth. `./run.sh --opi` runs `-M gbc-aio-opi-cm4`, the board with an Orange Pi CM4, and runs its
Mali-G52 GPU on the CPU.

```sh
cd qemu
./setup.sh   # clone QEMU v11.0.0, apply the patch series, build
./run.sh     # boot the image; the board UI opens at http://127.0.0.1:8079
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

The D-pad and face buttons form one gamepad, so Batocera's usual hotkeys apply, with SELECT as the hotkey.

## Development

- [`AGENTS.md`](AGENTS.md): the repository layout, and what to regenerate after a change.
- [`qemu/AGENTS.md`](qemu/AGENTS.md): the emulator's patch series and device models.

CircleCI renders the mainboard in 3D on board changes and commits the picture above on `main`. A `v*` tag exports
every board's Gerbers and drill files and publishes them as the tag's GitHub release.

## Disclaimers

GBC CM4 AIO is provided **as is, without any warranty**: you modify your device at your own risk.

- It is an independent hardware and software project, not affiliated with or endorsed by Nintendo or Raspberry Pi.
  Nintendo and Game Boy Color are trademarks of Nintendo.
- No games are included.
