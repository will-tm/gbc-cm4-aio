#!/bin/sh
# Check the series without building an image: every patch applies to fresh
# clones, tools/make_patches.py writes the same patches back, PaperPlane's
# tests of the data that the series changes pass, and the menu has the facts
# of the devices as PaperPlane gives them.
set -eu

here=$(cd "$(dirname "$0")" && pwd)

"$here/setup.sh"
python3 -I "$here/tools/make_patches.py"
git -C "$here" diff --exit-code -- patches

cd "$here/paperplane-src"
export PP_REPO_VIEW=worktree    # test_repo: the files as they are, not as committed
for test in device_data flash_rk3506 kernels patch_series pkg repo licences; do
    echo ">>> test_$test"
    python3 -I "tests/unit/test_$test.py"
done
PAPERPLANE_BASE=$PWD python3 -I ../paperplane-menu/scripts/gen_device_facts.py --check
