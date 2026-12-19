# AGENTS.md

Guidance for coding agents working in this repository. The QEMU machine
has its own guide in `qemu/AGENTS.md`.

## Layout

- `hardware/`: KiCad 8 projects: `mainboard/` (v1.2) and the two display
  adapters; `board-map.md` says which CM4 GPIO drives what.
- `qemu/`: the emulator, a patch series on QEMU v11.0.0 (`qemu/AGENTS.md`).
- `batocera/`: the `gbc-aio-cm4` and `gbc-aio-opi-cm4` (Orange Pi CM4)
  images, a patch series on Batocera 44 (`batocera/README.md`).
- `qemu/image-patches/`: changes to the Batocera 40 tree the emulator's
  review card was built from.
- `assets/hero.png`: the README's device picture, rendered from the web UI.
- `.circleci/`, `utils/ci/`: CI.

## After changing a board

Render the mainboard again and commit the picture with the change:

```sh
hardware/render.sh    # writes hardware/mainboard/pcb-3d.png
```

CI renders it again on `main` and commits the result if it differs. A `v*`
tag exports every board's Gerbers and drill files
(`utils/ci/gerbers.sh`) and publishes them as the tag's GitHub release.
