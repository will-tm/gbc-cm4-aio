# Batocera image patches

These patches target the sibling Batocera source tree, not QEMU. The base
for `0001` is `gbc-aio-cm4-build-fixes` at `0587d36571`. Apply it once to
the source tree used by Buildroot. The board overlay supplies the init
script, and the EmulationStation package installs the Wayland launcher.
Reinstall the package before rebuilding the root filesystem.

```sh
# From this project's qemu/ directory, with QEMU built and mtools installed:
git -C ../../recalbox apply --check "$PWD/image-patches/0001-cm4-sway-startup.patch"
git -C ../../recalbox apply "$PWD/image-patches/0001-cm4-sway-startup.patch"
```

The boot regression uses an isolated diagnostic copy with serial logging
and the normal init sequence. It does not launch the compositor itself.
Supply a decompressed, power-of-two-sized card with the rebuilt rootfs as
`.state/session/sd.img` and the stock EEPROM as `.state/session/pieeprom.bin`.

```sh
python3 -I -c 'from pathlib import Path; import runpy; runpy.run_path("tools/review_media.py")["prepare"](Path(".state/session"))'
GBC_SESSION_SD=.state/session/aux.img python3 -I tests/test_session.py -v
```

This checks the init script's executable bit, a running Sway process, its
Wayland socket, the inherited lens settings, their use in the installed
launcher, and the connected DSI output. Mesa rendering and menu input are
separate acceptance criteria in `TODO.md`.
