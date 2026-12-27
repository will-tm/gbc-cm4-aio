# AGENTS.md

Guidance for coding agents working in this repository. The QEMU machine
has its own guide in `qemu/AGENTS.md`.

## Layout

- `hardware/`: KiCad projects: `mainboard/` (v1.2, KiCad 10) and the two
  display adapters (KiCad 8); `board-map.md` says which CM4 GPIO drives what.
- `qemu/`: the emulator, a patch series on QEMU v11.0.0 (`qemu/AGENTS.md`).
- `batocera/`: the `gbc-rpi-cm4-aio` and `gbc-opi-cm4-aio` (Orange Pi CM4)
  images, a patch series on Batocera 44 (`batocera/README.md`).
- `recalbox/`: the same two boards' Recalbox images, a patch series on
  Recalbox 10.1.2 (`recalbox/README.md`).
- `paperplane/`: the same two boards' PaperPlane images, a patch series on
  PaperPlane 0.2.0 and its menu (`paperplane/README.md`).
- `assets/hero.png`: the README's device picture, rendered from the web UI.
- `<module>/.circleci/config.yml`: the module's CI jobs and workflows, on the
  self-hosted runner `will-tm/artemis`. `.circleci/config.yml` merges those of
  the modules a push changed; `utils/ci/` holds the boards' scripts and
  `release.sh`, which also puts the images built on `main` in the GitHub
  pre-release `images`. PaperPlane's images build on GitHub's arm64 runners
  (`.github/workflows/paperplane.yml`).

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

The DRC rules are JLCPCB's limits for a 4-layer board with 1 oz outer and
0.5 oz inner copper (jlcpcb.com/capabilities/pcb-capabilities): the board
setup constraints for the limits every item shares, `gbc-cm4-aio.kicad_dru`
for the rest. The rule file also holds two exceptions for P1, whose land
pattern puts its shell stakes 0.1 mm from the board edge and its ground
pads 0.19 mm from its locating holes, and the design's own rules: pours
stay 0.5 mm inside the board edge and 0.6 mm from the differential pairs.
Eleven checks that are not fabrication limits stay ignored (courtyards,
legend overlaps, thermal spokes).

After a change, ERC and DRC report nothing, and DRC still reports nothing
with `--refill-zones`:

```sh
kicad-cli sch erc hardware/mainboard/gbc-cm4-aio.kicad_sch
kicad-cli pcb drc --schematic-parity hardware/mainboard/gbc-cm4-aio.kicad_pcb
```

The zone fills stored in the board are not a fresh KiCad 10 fill. A
refill passes DRC but changes 20 to 40 mm² of copper a layer, most of it
gaps in the stored fill that close, and it redraws the small pours at J1;
look at the result before saving it.

KiCad writes the project file from memory when it closes: edit
`gbc-cm4-aio.kicad_pro` by hand only while KiCad is closed.

## After changing a board

Render the mainboard again and look at it:

```sh
hardware/render.sh    # writes hardware/mainboard/pcb-3d.png
```

CI renders it on `main` and has `.github/workflows/pages.yml` put it on GitHub
Pages, where the README shows it from. A `v*` tag exports every board's
Gerbers and drill files (`utils/ci/gerbers.sh`) and publishes them as the
tag's GitHub release.
