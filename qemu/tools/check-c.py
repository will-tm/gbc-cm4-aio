#!/usr/bin/env python3
"""Syntax-check C files in qemu-src with their own build flags.

Uses qemu-src/build/compile_commands.json, so several people can check
their files at once without running ninja. Usage:
    python3 tools/check-c.py hw/misc/bcm2711_otp.c [more files...]
"""

import json
import os
import shlex
import subprocess
import sys

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                   "qemu-src")
BUILD = os.path.join(SRC, "build")


def main():
    with open(os.path.join(BUILD, "compile_commands.json")) as f:
        db = json.load(f)
    by_file = {os.path.normpath(os.path.join(e["directory"], e["file"])): e
               for e in db}
    status = 0
    for name in sys.argv[1:]:
        path = os.path.normpath(os.path.join(SRC, name))
        entry = by_file.get(path)
        if not entry:
            print(f"{name}: not in compile_commands.json (listed in a "
                  "meson.build?)", file=sys.stderr)
            status = 1
            continue
        args = shlex.split(entry["command"])
        out = []
        skip = False
        for a in args:
            if skip:
                skip = False
                continue
            if a in ("-o", "-MF", "-MQ"):
                skip = True
                continue
            if a in ("-MD", "-c"):
                continue
            out.append(a)
        out.append("-fsyntax-only")
        r = subprocess.run(out, cwd=entry["directory"])
        status |= r.returncode
        print(f"{name}: {'ok' if r.returncode == 0 else 'errors'}")
    sys.exit(status)


if __name__ == "__main__":
    main()
