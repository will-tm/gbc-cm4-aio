#!/usr/bin/env python3
"""Run dEQP case lists on several processes and compare with expectations.

Copyright (c) 2026 GBC CM4 AIO contributors
SPDX-License-Identifier: GPL-2.0-or-later
"""

import argparse
import concurrent.futures
import fnmatch
import os
import re
import subprocess
import tempfile
import threading
import time

PASS = {"Pass", "QualityWarning", "CompatibilityWarning", "NotSupported",
        "Waiver"}


def run(args, cases):
    """Results of the cases: (status, details), also after a crash"""
    results = {}
    while cases:
        with tempfile.TemporaryDirectory(prefix="deqp.") as tmp:
            path = os.path.join(tmp, "cases")
            with open(path, "w") as f:
                f.write("\n".join(cases) + "\n")
            command = [args.deqp, "--deqp-surface-width=256",
                       "--deqp-surface-height=256",
                       "--deqp-surface-type=pbuffer",
                       "--deqp-visibility=hidden",
                       "--deqp-gl-config-name=" + args.config,
                       "--deqp-log-images=disable",
                       "--deqp-log-shader-sources=disable",
                       "--deqp-caselist-file=" + path,
                       "--deqp-log-filename=" + os.path.join(tmp, "log.qpa")]
            p = subprocess.Popen(command, cwd=os.path.dirname(args.deqp),
                                 stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True,
                                 errors="replace")
            expired = threading.Event()

            def expire():
                expired.set()
                p.kill()

            timer = None
            current, seen = None, set()
            for line in p.stdout:
                if m := re.match(r"Test case '(.*)'\.\.", line):
                    current = m[1]
                    if timer:
                        timer.cancel()
                    timer = threading.Timer(args.timeout, expire)
                    timer.start()
                elif current and (m := re.match(r"  (\w+) \((.*)\)", line)):
                    results[current] = (m[1], m[2])
                    seen.add(current)
                    current = None
                elif line.startswith("mali:") and current:
                    with args.lock:
                        args.messages.setdefault(
                            re.sub(r"0x[0-9a-f]+", "0x..", line.strip()),
                            current)
            p.wait()
            if timer:
                timer.cancel()
        if current:
            results[current] = ("Timeout" if expired.is_set() else "Crash",
                                str(p.returncode))
            seen.add(current)
        rest = [c for c in cases if c not in seen]
        if len(rest) == len(cases):
            for c in rest:
                results[c] = ("Missing", str(p.returncode))
            break
        cases = rest
    return results


def read_list(path):
    with open(path) as f:
        return [line.split("#")[0].strip() for line in f
                if line.split("#")[0].strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deqp", type=os.path.abspath)
    parser.add_argument("lists", nargs="+")
    parser.add_argument("-j", "--jobs", type=int, default=8)
    parser.add_argument("-i", "--include", action="append", default=[])
    parser.add_argument("-x", "--exclude", action="append", default=[])
    parser.add_argument("--fraction", type=int, default=1,
                        help="run one case of so many")
    parser.add_argument("--config", default="rgba8888d24s8ms0")
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--chunk", type=int, default=100)
    parser.add_argument("--fails", action="append", default=[],
                        help="expectations: lines of case,status")
    parser.add_argument("-o", "--output")
    args = parser.parse_args()
    args.lock, args.messages = threading.Lock(), {}

    cases = [c for path in args.lists for c in read_list(path)]
    if args.include:
        cases = [c for c in cases
                 if any(fnmatch.fnmatchcase(c, p) for p in args.include)]
    cases = [c for c in cases
             if not any(fnmatch.fnmatchcase(c, p) for p in args.exclude)]
    cases = cases[::args.fraction]
    expected = {}
    for path in args.fails:
        expected.update(line.rsplit(",", 1) for line in read_list(path)
                        if "," in line)

    start, results = time.time(), {}
    chunks = [cases[i:i + args.chunk]
              for i in range(0, len(cases), args.chunk)]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for r in pool.map(lambda c: run(args, c), chunks):
            results.update(r)

    if args.output:
        with open(args.output, "w") as f:
            for c in cases:
                f.write("%s,%s,%s\n" % (c, *results[c]))
    counts = {}
    for status, _ in results.values():
        counts[status] = counts.get(status, 0) + 1
    bad = {c: r for c, r in results.items() if r[0] not in PASS}
    print("%d cases in %.0f s: %s" % (
        len(results), time.time() - start,
        ", ".join("%s %d" % i for i in sorted(counts.items()))))
    print("%d failures, %d of them expected" % (
        len(bad), sum(c in expected for c in bad)))
    groups = {}
    for c in bad:
        if c not in expected:
            groups.setdefault(".".join(c.split(".")[:4]), []).append(c)
    for name, members in sorted(groups.items(), key=lambda g: -len(g[1])):
        print("%5d  %s  e.g. %s (%s)" % (
            len(members), name, members[0], bad[members[0]][0]))
    for message, case in sorted(args.messages.items())[:40]:
        print("log: %s  [%s]" % (message, case))
    return bool(set(bad) - set(expected))


if __name__ == "__main__":
    raise SystemExit(main())
