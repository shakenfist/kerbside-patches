#!/usr/bin/env python3
"""Tests for _build/find-patch-usage.py.

The check-patches and rebase-patch skills act on this script's output when
deciding whether a shared patch is edited in place or copied for one release,
so which series it reports as applying a patch, and which as merely holding
it, is pinned here. Each test builds a throwaway repository with a
series.yaml and ORDER files and runs the script in it.

Usage:
    ./test-find-patch-usage.py
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), '_build', 'find-patch-usage.py')

INDEX = """\
kolla:
  applies-it:
    status: push
  also-applies-it:
    status: push
  holds-it:
    status: push
  unrelated:
    status: push
"""


def make_tree(root, orders, index=INDEX):
    if index is not None:
        with open(os.path.join(root, 'series.yaml'), 'w') as f:
            f.write(index)
    for name, lines in orders.items():
        os.makedirs(os.path.join(root, name))
        with open(os.path.join(root, name, 'ORDER'), 'w') as f:
            f.write(''.join(line + '\n' for line in lines))


def run(root, *args):
    return subprocess.run([sys.executable, '-I', SCRIPT, *args], cwd=root, capture_output=True, text=True)


class TestFindPatchUsage(unittest.TestCase):
    PATCH = '_patches/patch001-thing.patch'

    def test_applied_and_held_are_reported_separately(self):
        with tempfile.TemporaryDirectory() as root:
            make_tree(root, {
                'applies-it': ['../' + self.PATCH],
                'also-applies-it': ['../' + self.PATCH],
                'holds-it': ['# ../' + self.PATCH],
                'unrelated': ['../_patches/patch002-other.patch'],
            })
            result = run(root, self.PATCH)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual(
                {'patch': self.PATCH, 'used_by': ['also-applies-it', 'applies-it'], 'held_by': ['holds-it']},
                json.loads(result.stdout))

    def test_a_series_that_applies_and_holds_is_only_used_by(self):
        """used_by and held_by are disjoint: a series lists the patch in one state."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(root, {
                'applies-it': ['../' + self.PATCH, '# ../' + self.PATCH],
                'also-applies-it': [], 'holds-it': [], 'unrelated': [],
            })
            found = json.loads(run(root, self.PATCH).stdout)
            self.assertEqual(['applies-it'], found['used_by'])
            self.assertEqual([], found['held_by'])

    def test_a_patch_no_order_names_is_success_with_empty_lists(self):
        with tempfile.TemporaryDirectory() as root:
            make_tree(root, {name: [] for name in ('applies-it', 'also-applies-it', 'holds-it', 'unrelated')})
            result = run(root, '_patches/patch999-nobody.patch')
            self.assertEqual(0, result.returncode, result.stderr)
            found = json.loads(result.stdout)
            self.assertEqual([], found['used_by'])
            self.assertEqual([], found['held_by'])

    def test_a_missing_series_yaml_is_a_message_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as root:
            make_tree(root, {'applies-it': ['../' + self.PATCH]}, index=None)
            result = run(root, self.PATCH)
            self.assertEqual(1, result.returncode)
            self.assertIn('series.yaml', result.stderr)
            self.assertNotIn('Traceback', result.stderr)
            self.assertEqual('', result.stdout)

    def test_wrong_argument_count_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as root:
            result = run(root)
            self.assertEqual(1, result.returncode)
            self.assertIn('Usage', result.stderr)


if __name__ == '__main__':
    unittest.main()
