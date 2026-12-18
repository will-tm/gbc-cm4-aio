#!/usr/bin/env python3
"""Measure the frames a running machine actually puts on the panel.

Polls the DSI scanout mirror (a sequence word, then two 720 x 720 RGBA
slots) and reports scans published per second, frames whose content
changed per second, and the gaps between changed frames. Optionally holds
a button through the UI's HTTP API so the guest keeps animating.

    python3 -I tools/frame_rate.py .state/vm-XXXX/scanout --seconds 10 \\
        --hold right --ui http://127.0.0.1:8079
"""

import argparse
import hashlib
import json
import mmap
import struct
import time
from urllib.request import urlopen

SLOT = 720 * 720 * 4


def press(ui, name, down):
    body = json.dumps({"input": name, "pressed": down}).encode()
    with urlopen(ui + "/api/input", data=body, timeout=5):
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scanout")
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--hold", help="button to hold while measuring")
    ap.add_argument("--ui", default="http://127.0.0.1:8079")
    args = ap.parse_args()

    with open(args.scanout, "rb") as f:
        mirror = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    if args.hold:
        press(args.ui, args.hold, True)
    scans, changes, last_seq, last_hash = 0, [], None, None
    start = time.monotonic()
    try:
        while time.monotonic() - start < args.seconds:
            seq = struct.unpack_from("=I", mirror)[0]
            if seq != last_seq and seq:
                base = 4 + (seq & 1) * SLOT
                digest = hashlib.blake2b(mirror[base:base + SLOT],
                                         digest_size=16).digest()
                if struct.unpack_from("=I", mirror)[0] == seq:
                    scans += last_seq is not None
                    last_seq = seq
                    if digest != last_hash:
                        changes.append(time.monotonic())
                        last_hash = digest
            time.sleep(0.001)
    finally:
        if args.hold:
            press(args.ui, args.hold, False)
    elapsed = time.monotonic() - start
    gaps = sorted(1000 * (b - a) for a, b in zip(changes, changes[1:]))
    print(f"scans/s {scans / elapsed:.1f}  changed frames/s "
          f"{max(len(changes) - 1, 0) / elapsed:.1f}")
    if gaps:
        pct = [gaps[int((len(gaps) - 1) * q)] for q in (0.1, 0.5, 0.9, 0.99)]
        late = sum(g > 1000 / 60 * 1.5 for g in gaps)
        print("gap ms p10 %.1f p50 %.1f p90 %.1f p99 %.1f max %.1f" %
              (*pct, gaps[-1]), f" over 25 ms: {late}/{len(gaps)}")


if __name__ == "__main__":
    main()
