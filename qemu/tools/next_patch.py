#!/usr/bin/env python3
"""Write qemu-src's changes since the last patch as the next patch.

Applies patches/*.patch to a throwaway worktree of QEMU v11.0.0, commits
that as the baseline, overlays every file qemu-src changes or adds, and
writes the difference as patches/NNNN-NAME.patch. Run checkpatch on it.

    python3 -I tools/next_patch.py NAME [--only PATH ...]

--only limits the patch to those qemu-src paths (files or directories).
"""

import argparse
import filecmp
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "qemu-src")
PATCHES = os.path.join(ROOT, "patches")
BASE = "98b060d"
SKIP_DIRS = {".git", "build", ".cache", "__pycache__", "subprojects"}


def git(*args, cwd, **kw):
    return subprocess.run(["git", *args], cwd=cwd, check=True, **kw)


def changed_files(tree):
    """Files under qemu-src that differ from, or are missing in, tree."""
    for dirpath, dirnames, filenames in os.walk(SRC):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name == ".DS_Store":
                continue
            src = os.path.join(dirpath, name)
            rel = os.path.relpath(src, SRC)
            dst = os.path.join(tree, rel)
            if not os.path.exists(dst) or not filecmp.cmp(src, dst, shallow=False):
                yield rel


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name", help="short name, e.g. max17048-fuel-gauge")
    ap.add_argument("--only", nargs="+", metavar="PATH",
                    help="qemu-src paths to include, files or directories")
    args = ap.parse_args()

    patches = sorted(p for p in os.listdir(PATCHES) if p.endswith(".patch"))
    number = int(patches[-1][:4]) + 1 if patches else 1
    out = os.path.join(PATCHES, f"{number:04d}-{args.name}.patch")

    with tempfile.TemporaryDirectory() as tmp:
        tree = os.path.join(tmp, "tree")
        git("worktree", "add", "-q", "--detach", tree, BASE, cwd=SRC)
        try:
            for p in patches:
                git("apply", os.path.join(PATCHES, p), cwd=tree)
            git("add", "-A", cwd=tree)
            git("-c", "user.name=next_patch", "-c", "user.email=next_patch@localhost",
                "commit", "-q", "--allow-empty", "-m", "baseline", cwd=tree)
            files = [rel for rel in changed_files(tree)
                     if not args.only or any(
                         rel == o or rel.startswith(o.rstrip("/") + "/")
                         for o in args.only)]
            if not files:
                sys.exit("qemu-src matches patches/: nothing to write")
            for rel in files:
                os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
                shutil.copy2(os.path.join(SRC, rel), os.path.join(tree, rel))
            git("add", "-A", cwd=tree)
            diff = git("diff", "--cached", cwd=tree, capture_output=True).stdout
        finally:
            git("worktree", "remove", "--force", tree, cwd=SRC)
    with open(out, "wb") as f:
        f.write(diff)
    print(out)
    for rel in files:
        print("  ", rel)


if __name__ == "__main__":
    main()
