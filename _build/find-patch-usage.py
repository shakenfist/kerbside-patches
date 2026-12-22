#!/usr/bin/env python3
"""Find the series whose ORDER lists a given patch.

A patch held back -- its ORDER line commented out -- is reported separately:
the series still intends to push it, so a rebase must keep it applying, but
the build does not apply it and `_build/test-apply.sh` will not exercise it.

Usage:
    ./find-patch-usage.py <patch-filename>
    ./find-patch-usage.py _patches/patch008-use-routable-ip-for-spice-consoles.patch

Output (JSON):
    {
        "patch": "_patches/patch008-use-routable-ip-for-spice-consoles.patch",
        "used_by": ["kolla-ansible", "kolla-ansible-2025.1", ...],
        "held_by": []
    }

Exit status:
    0   success, even when no series lists the patch
    1   a usage error, or series.yaml is missing or invalid
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))

import series  # noqa: E402


def find_patch_usage(patch_path, root='.'):
    """Return which series apply *patch_path* and which hold it back.

    *root* is the repository to look in, the working directory by default,
    which is how _build's other scripts and this one's callers read the tree.
    """
    applies = series.carrying(root, patch_path)
    listed = series.carrying(root, patch_path, held=True)
    return {
        'patch': patch_path,
        'used_by': applies,
        'held_by': [name for name in listed if name not in applies],
    }


def main():
    if len(sys.argv) != 2:
        print('Usage: find-patch-usage.py <patch-filename>', file=sys.stderr)
        return 1

    try:
        result = find_patch_usage(sys.argv[1])
    except series.SeriesError as e:
        print(e, file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
