# AGENTS.md

Guidance for coding agents working in this directory.

`-M gbc-cm4-aio` is a QEMU machine for the GBC CM4 AIO mainboard (v1.2) with
a Compute Module 4 Lite (4 GB, wireless) and the LT031MDZ4000 display
adapter. The goal is an unmodified Batocera boot: the BCM2711's VideoCore VI VPU runs the CM4's EEPROM bootloader and
`start4.elf`, which release the four Cortex-A72 cores into Linux. Nothing on
the boot path is replaced by a host-side shortcut except the mask ROM, whose
hand-off state is reproduced (`bcm2711_boot_rom`). Roadmap: `TODO.md`
(local, not in git); board map: `../hardware/board-map.md`.

`-M gbc-aio-opi-cm4` is the same board with an Orange Pi Compute Module 4
(RK3566, 4 GB). Its boot ROM loads the DRAM blob and U-Boot SPL from SPI
flash, eMMC or the microSD card, in that order; they start BL31, U-Boot and
Linux.

## Commands

```sh
./setup.sh                        # clone QEMU v11.0.0 into qemu-src/, apply patches/, build
rm -rf qemu-src && ./setup.sh     # after patches/ changes: patches apply only to a fresh clone
python3 -I tests/test_firmware.py # stock EEPROM and seeded SD, snapshot mode
make -C tests/vpu test            # VPU instruction-set tests (standalone, no QEMU build)
make -C tests/vpu coverage        # decode coverage over start4.elf and the bootcode
python3 -I tests/test_opi.py      # Orange Pi CM4: buttons and power latch
# tests/mali/README.md: dEQP with Mesa's panfrost on the Mali-G52 model
./run.sh --opi --ui --sd IMAGE    # Orange Pi CM4, IMAGE with U-Boot at 32 KiB
python3 ui/server.py              # web UI on http://127.0.0.1:8079
python3 ui/tools/make_board_assets.py   # regenerate ui/assets from the KiCad board
```

## The machine is a patch series

`patches/*/*.patch` on QEMU v11.0.0 (`98b060d`) are the source of truth;
`qemu-src/` is a gitignored clone. There is one directory per CPU, and one
patch per subsystem in each:

- `patches/bcm2711/`: what only the Raspberry Pi CM4 machine uses.
- `patches/rk3566/`: what only the Orange Pi CM4 machine uses.
- `patches/common/`: what both use, and the build files both add lines to.

`setup.sh` applies all three; one binary has both machines. Edit `qemu-src/`
and regenerate with `python3 -I tools/make_patches.py`. No two patches touch
the same file: a change to a file goes into the patch that has it. A new file
outside every group stops the script: add it to a group in `GROUPS`, whose
subjects use QEMU's prefixes (`hw/arm: ...`).
Every patch must pass `perl scripts/checkpatch.pl --no-signoff -q`.

## Layout in qemu-src

- `hw/arm/bcm2711.c`, `include/hw/arm/bcm2711.h` — the SoC: CPUs, GIC-400,
  the VC peripheral window (VC bus `0x7c000000`-`0x7fffffff`), its ARM view
  at `0xfc000000`, the VPU's view (four 1 GiB SDRAM aliases plus the
  window), the VC interrupt fan-out, and the boot ROM hand-off.
- `hw/arm/gbc-cm4-aio.c` — the board: RAM, EEPROM, SD card, the parts on the
  mainboard and how they connect to CM4 pins.
- `hw/videocore/` — the VPU: `vc4-vpu*.c` is the instruction-set core
  (no QEMU dependencies, also built by `tests/vpu/`); `bcm2711-vpu.c` is the
  device: two cores, their interrupt controllers (`0x7e002000`), and the main-loop
  callback that runs bounded instruction batches.
- `hw/misc/bcm2711_stub.c` — catch-all under the whole window: reads return
  the last value written, the first access to each offset is logged with
  `-d unimp`. Its log is the list of registers still to model.

- `hw/arm/rk3566.c`, `include/hw/arm/rk3566.h` — the RK3566: CPUs, GICv3,
  PL330s, USB, the boot ROM, and where every block sits.
- `hw/arm/gbc-aio-opi-cm4.c` — the board with the Orange Pi CM4: the same
  parts on the module's pins, the RK809 PMIC, Wi-Fi and Bluetooth.
- `hw/display/mali/` — the Mali-G52: shader core, tiler, texture units and
  tile buffer, without QEMU dependencies, also built by `tests/mali/`.
  `mali-isa.c` and `mali-isa.h` are generated from Mesa's `ISA.xml` by
  `tools/mali_isa.py`. `hw/display/mali-g52.c` is the device: registers,
  MMU, job slots on their own threads, performance counters.
- `rockchip_*`, `rk3566_*`, `rk809`, `dw_*`, `lt031mdz4000` in their QEMU
  directories — the RK3566's blocks and the panel on its DSI host.

## What the RK3566 lacks

- In the Mali-G52: YUV render targets, compressed subblocks in AFBC,
  protected mode, and the instructions only Arm's own driver emits. Where no
  public source says what the GPU does, the code says `inferred`.
- The VPU, JPEG, RGA and NPU; in the VOP2, YUV and AFBC planes.
- SFDP on the SPI flash: U-Boot reads it, Linux's `spi-nor` does not probe.
- A host on the USB device port: the controller registers, nothing connects.

## Writing a BCM2711 device model

- A sysbus device whose MMIO region 0 is the block's window; interrupt
  outputs are sysbus IRQs. `bcm2711.c` maps it at its VC bus address with
  `bcm2711_map()` and connects IRQ 0 to `bcm2711_vc_irq(s, n)`, where `n` is
  the VC peripheral interrupt number (BCM2711 ARM Peripherals 6.2.4, 0-63).
  That line reaches both the VPU's controllers (vector 64 + n) and the GIC
  (SPI 64 + n, INTID 96 + n). Only the person integrating edits `bcm2711.c/.h`.
- Behaviour comes from the best source available, cited in a comment at the
  register: the BCM2711 ARM Peripherals datasheet, Linux and U-Boot drivers,
  and for VPU-only blocks the register specs of pimu
  (https://github.com/rusty-pi/pimu, MIT), whose every register carries its
  evidence (`measured`, `decompile`, `trace`, `inferred`). Keep `inferred`
  behaviour marked `/* inferred: ... */`.
- Files derived from pimu carry `Derived from pimu
  (https://github.com/rusty-pi/pimu), Copyright (c) 2026 Valtteri R, MIT
  License.` in their header, then `SPDX-License-Identifier:
  GPL-2.0-or-later`.
- Time comes from `QEMU_CLOCK_VIRTUAL`; anything the hardware takes time to
  do (PLL lock, PHY training, an SPI transfer) completes on a timer, not
  instantly, when the firmware's behaviour depends on it.
- All state in a `VMStateDescription`; reset in the `hold` phase.
- Unknown offsets: `qemu_log_mask(LOG_UNIMP, ...)`.

## Host side (Python, standard library only)

- `ui/server.py` — web UI server; `ui/index.html` draws the board in a clear
  Game Boy Color shell from `ui/assets/pcb-front.svg` and
  `ui/assets/board.json`, which `ui/tools/make_board_assets.py` generates
  from `hardware/mainboard/gbc-cm4-aio.kicad_pcb`. Shell geometry is in shell
  millimetres; the lens window (`WINDOW`) is measured off a built unit.
