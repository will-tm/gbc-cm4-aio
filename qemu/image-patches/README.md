# Batocera image patches

These patches target the sibling Batocera source tree, not QEMU. The base
for `0001` is `gbc-aio-cm4-build-fixes` at `0587d36571`. Apply it once to
the source tree used by Buildroot. The board overlay supplies the init
script, and the EmulationStation package installs the Wayland launcher.
`0002` adds a board-specific Vulkan Tools patch and an S55 overlay. The
init script enumerates physical device versions without creating a display
surface or logical device. On an existing build, reinstall EmulationStation
and run `vulkan-tools-dirclean` then `vulkan-tools` before regenerating the
root filesystem so Buildroot applies the board patch. `0003` makes the
Bluetooth agent wait for a BlueZ adapter on D-Bus. Run
`batocera-scripts-reinstall` before rebuilding the filesystem. This does
not supply a controller or change the kernel's HCI transport. `0004` pairs
an updated `batocera-usbmount` producer with the S11 overlay consumer;
install both in the same build with `batocera-scripts-reinstall` and
`rootfs-squashfs`. On Linux, run `sh tests/test_usbmount.sh ../../recalbox`
against the patched sources to exercise the queue without mounting devices.

`0005` marks extensionless, forced metadata records in `es_systems.cfg`.
The CM4 EmulationStation build reads them for group descriptions, not as
launchers. For an existing build, apply the board patch by rebuilding
`batocera-emulationstation` from a clean package tree. Run
`batocera-es-system-rebuild` in a separate make invocation before rebuilding
SquashFS so the generated XML and the executable agree. `0006` batches
new ROM directories and preserves timestamps in the S12 overlay, so an
unset real-time clock does not cause redundant copies. `0007` identifies
SW1 by its GPIO5 input device in Triggerhappy. Opening the switch requests
shutdown immediately; momentary power buttons retain Batocera's release
handling. Reinstall `batocera-scripts` before rebuilding SquashFS. `0008`
replaces the per-button `gpio-key` keyboards with one `gpio-keys` gamepad,
"GBC AIO Gamepad", from the `gbc-aio-buttons` overlay: D-pad, A, B, X, Y,
Start and Select report `BTN_*` codes, so Batocera configures it as a
controller (Select is the hotkey; Select+Start quits a game). The nav
switch stays Volume Up/Down and Escape. Its `es_input.cfg` entry reaches
new cards only; an existing userdata keeps its own copy. Rebuild
`linux` and `batocera-emulationstation` before the boot partition. `0009`
makes a software power-off with SW1 still closed halt quietly: the switch
holds the rails, so `gpio-poweroff` waits for it to open instead of
warning after 3 s and leaving the kernel to report RCU stalls. Only the
boot partition changes. `0010` starts the
serial console's getty as `xterm-256color` instead of Buildroot's `vt100`,
so full-screen tools such as htop get colours; regenerate the root
filesystem (`/etc/inittab`). `0011` removes three waits from the firmware's
boot: `boot_delay=3` (for USB boot drives the board does not have), the
probe for an official DSI display (`display_auto_detect`), and the official
touchscreen probe, which the board's `config.txt` meant to skip but
misspelt as `lcd_ignore`. Only the boot partition changes. `0012` adds the `gbc-aio-fuel-gauge`
overlay: the MAX17048G on I2C1 at 0x36 (alert on GPIO6), so the `max17040`
driver exposes the battery and EmulationStation shows its level. Rebuild
`linux` before the boot partition.

```sh
# From this project's qemu/ directory, with QEMU built and mtools installed:
git -C ../../recalbox apply --check "$PWD"/image-patches/*.patch
git -C ../../recalbox apply "$PWD"/image-patches/*.patch
```

The boot regression uses an isolated diagnostic copy with serial logging
and the normal init sequence. It does not launch the compositor itself.
Supply a decompressed, power-of-two-sized card with the rebuilt rootfs as
`.state/session/sd.img` and the stock EEPROM as `.state/session/pieeprom.bin`.

```sh
GBC_STATE_DIR=.state/session python3 -I tools/review_media.py
GBC_SESSION_SD=.state/session/aux.img python3 -I tests/test_session.py -v
```

Run the optional prime step once to boot and freeze an initialized clone.
The private `initialized.img` contains guest-generated data including SSH
keys. Do not distribute it. Reviews use a disposable snapshot and still
execute the complete firmware and Linux boot. If `aux.img` or the diagnostic
EEPROM is newer, the launcher boots the fresh card instead.

```sh
GBC_STATE_DIR=.state/session python3 -I tools/prime_review.py
```

To review this build without replacing the default card or EEPROM:

```sh
GBC_STATE_DIR=.state/session ./run.sh --review -- -D /dev/null
```

The test checks the init script's executable bit, a running Sway process, its
Wayland socket, the inherited lens settings, their use in the installed
launcher, and the connected DSI output. The GPU trace must include the
initial 720 × 720 modeset draw and all 144 tile stores. Composited frames
and menu input are separate acceptance criteria in `TODO.md`.
