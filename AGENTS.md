# AGENTS.md

Guidance for coding agents working in this repository. The QEMU machine
has its own guide in `qemu/AGENTS.md`.

## Layout

- `hardware/`: KiCad projects: `mainboard/` (v2.0 with an RK3506G2, KiCad 10)
  and the two display adapters (KiCad 8); `board-map.md` says which GPIO drives
  what, on v2.0 and on the CM4 mainboard v1.2, which the images and the QEMU
  machines are for.
- `qemu/`: the emulator, a patch series on QEMU v11.0.0 (`qemu/AGENTS.md`).
- `batocera/`: the `gbc-rpi-cm4-aio` and `gbc-opi-cm4-aio` (Orange Pi CM4)
  images, a patch series on Batocera 44 (`batocera/README.md`).
- `recalbox/`: the same two boards' Recalbox images, a patch series on
  Recalbox 10.1.2 (`recalbox/README.md`).
- `assets/hero.png`: the README's device picture, rendered from the web UI.
- `<module>/.circleci/config.yml`: the module's CI jobs and workflows, on the
  self-hosted runner `will-tm/artemis`. `.circleci/config.yml` merges those of
  the modules a push changed; `utils/ci/` holds the boards' scripts.

## The mainboard project

`gbc-cm4-aio.kicad_sch` is a block diagram: the `soc` sheet in the middle,
wired to `power`, `storage`, `wireless`, `display`, `audio` and `controls`;
`soc-power` holds the SoC's supply pins and their capacitors. A signal between
two sheets is a hierarchical label on both and a labelled wire on the root, so
its net is `/NAME`; a net named on one sheet only is `/Sheet/NAME`. Supply
rails are power symbols.

Every symbol and footprint the board uses is in the project library
`gbc-cm4-aio` (`gbc-cm4-aio.kicad_sym`, `gbc-cm4-aio.pretty/`), stock KiCad
parts included, as they are on the board; project 3D models are in `3d/`.
A new part goes into that library first. L1 and L2 share a footprint with
capacitors and have their 3D model set on the board: updating them from the
library resets it.

The DRC rules are JLCPCB's limits for a 4-layer board with 1 oz outer and
0.5 oz inner copper (jlcpcb.com/capabilities/pcb-capabilities), short of what
costs extra: tracks and gaps are 0.1 mm or more, vias 0.45 mm or more with a
0.2 mm hole or more. The board setup constraints hold the limits every item
shares, `gbc-cm4-aio.kicad_dru` the rest. Vias are tented, because filled ones
cost extra too: no via hole comes closer than 0.15 mm to a pad, and the exposed
pads of U9 and U12 open the solder mask in windows, with their vias in the webs
between them. The rule file also holds two exceptions for P1, whose land
pattern puts its shell stakes 0.1 mm from the board edge and its ground
pads 0.19 mm from its locating holes, one for the names on the legend, which
are 0.7 mm high where JLCPCB asks for 1 mm, and the design's own rules: pours
stay 0.5 mm inside the board edge and 0.3 mm from the lines of the net classes
DSI100, USB90, RF50 and SE50, whose widths and gaps are for the stackup
JLC04161H-3313; the DSI lanes have a length window and a skew limit; ground pads
inside a rule area named `U?? ground` join the pour without spokes, supply pads
of 0201 and 0402 parts with spokes of 0.3 mm.
Eleven checks that are not fabrication limits stay ignored (courtyards,
legend overlaps, thermal spokes).

After a change, ERC and DRC report nothing, and DRC still reports nothing
with `--refill-zones`:

```sh
kicad-cli sch erc hardware/mainboard/gbc-cm4-aio.kicad_sch
kicad-cli pcb drc --schematic-parity hardware/mainboard/gbc-cm4-aio.kicad_pcb
```

Two areas stay free of copper: the antenna's corner left of J1, on all layers,
whose arms and rule area are part of AE1's footprint, and the 9.1 mm square
under the SoC on B.Cu, which holds ground only: RK3506G2 packages with a larger
exposed pad exist.

The SoC and the parts it drives are all on the back, so a line stays on one
layer unless another line or a supply area is in its way. The card's six lines
leave out the no-copper strip under J4's contacts and pass around its ends.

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
