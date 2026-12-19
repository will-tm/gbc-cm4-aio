#!/usr/bin/env python3
"""Write a firmware-only boot card for the cold boot test.

An MBR with one FAT32 partition holding Raspberry Pi's start4.elf and
fixup4.dat (pinned, checked by SHA-256) and a config.txt: the EEPROM
bootloader loads start4, which runs until it finds no kernel. Needs mtools.

    python3 -I tools/firmware_card.py OUT.img
"""

import hashlib
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

COMMIT = "65b6a5a78b5b8e9e9f1832ade0bb8749bca72c98"
FILES = {
    "start4.elf": "b9c512d0dd89c294a019e648ae9d6c7651177de151e0a72be5ffb157a6cbdcd7",
    "fixup4.dat": "c7ef88436750a443456256b3565341032969dfc985e141def01c87db3821beea",
}
SIZE = 64 << 20
START = 2048            # the partition's first sector


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = Path(sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        names = []
        for name, digest in FILES.items():
            url = f"https://raw.githubusercontent.com/raspberrypi/firmware/{COMMIT}/boot/{name}"
            with urlopen(url, timeout=60) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != digest:
                sys.exit(f"{name}: SHA-256 mismatch")
            (Path(tmp) / name).write_bytes(data)
            names.append(str(Path(tmp) / name))
        config = Path(tmp) / "config.txt"
        config.write_text("arm_64bit=1\nenable_uart=1\n")
        names.append(str(config))

        sectors = SIZE // 512 - START
        mbr = bytearray(512)
        # One FAT32 (LBA) partition; CHS fields unused
        mbr[446:462] = struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", 0x0c,
                                   b"\xfe\xff\xff", START, sectors)
        mbr[510:512] = b"\x55\xaa"
        with open(out, "wb") as f:
            f.write(mbr)
            f.truncate(SIZE)
        image = f"{out}@@{START * 512}"
        subprocess.run(["mformat", "-i", image, "-F", "-T", str(sectors),
                        "-h", "64", "-s", "32", "-v", "BOOT", "::"], check=True)
        subprocess.run(["mcopy", "-i", image, *names, "::"], check=True)
    print(out)


if __name__ == "__main__":
    main()
