# AGENTS.md

Guidance for coding agents working in this repository. The QEMU machine
has its own guide in `qemu/AGENTS.md`.

## Layout

- `hardware/`: KiCad projects: `mainboard/` (v1.2, KiCad 10) and the two
  display adapters (KiCad 8); `board-map.md` says which CM4 GPIO drives what.
- `qemu/`: the emulator, a patch series on QEMU v11.0.0 (`qemu/AGENTS.md`).
- `batocera/`: the `gbc-rpi-cm4-aio` and `gbc-opi-cm4-aio` (Orange Pi CM4)
  images, a patch series on Batocera 44 (`batocera/README.md`).
- `assets/hero.png`: the README's device picture, rendered from the web UI.
- `.circleci/`, `utils/ci/`: CI.

## The mainboard project

`gbc-cm4-aio.kicad_sch` is a block diagram: the `cm4` sheet in the middle,
wired to `power`, `display`, `audio` and `controls`. A signal between two
sheets is a hierarchical label on both and a labelled wire on the root, so
its net is `/NAME`; a net named on one sheet only is `/Sheet/NAME`. Supply
rails are power symbols.

Every symbol and footprint the board uses is in the project library
`gbc-cm4-aio` (`gbc-cm4-aio.kicad_sym`, `gbc-cm4-aio.pretty/`), stock KiCad
parts included, as they are on the board; project 3D models are in `3d/`.
A new part goes into that library first.

After a schematic change, both of these report nothing new:

```sh
kicad-cli sch erc hardware/mainboard/gbc-cm4-aio.kicad_sch
kicad-cli pcb drc --schematic-parity hardware/mainboard/gbc-cm4-aio.kicad_pcb
```

ERC is clean. DRC has no parity or library findings; its 90 findings are
in the layout, mostly dangling vias, track stubs and silkscreen text.

## After changing a board

Render the mainboard again and commit the picture with the change:

```sh
hardware/render.sh    # writes hardware/mainboard/pcb-3d.png
```

CI renders it again on `main` and commits the result if it differs. A `v*`
tag exports every board's Gerbers and drill files
(`utils/ci/gerbers.sh`) and publishes them as the tag's GitHub release.
