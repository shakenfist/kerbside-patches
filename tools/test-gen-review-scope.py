#!/usr/bin/env python3
"""Tests for gen-review-scope.py.

Each test builds a small repository in a temporary directory: a series.yaml,
the series directories it names with their ORDER files, and a _patches
holding both the patches those ORDER files name and orphans nothing names.
What the generated config has to get right is which patches it re-includes,
so the tests read the re-include list back rather than the whole file.

Usage:
    ./test-gen-review-scope.py
"""

import contextlib
import io
import os
import sys
import tempfile
import tomllib
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

_loader = SourceFileLoader('gen_review_scope', os.path.join(HERE, 'gen-review-scope.py'))
gen = module_from_spec(spec_from_loader(_loader.name, _loader))
_loader.exec_module(gen)

INDEX = """\
# The patch series in this repository.

neutron:
  neutron-fixes:
    description: Bug fixes
    upstream: None
    status: push

kolla:
  kolla-held:
    description: Held for now
    upstream: None
    status: hold
  kolla-pin:
    description: Carries no patches
    upstream: None
    status: carry
    pin: true
"""


def make_tree(root, orders, patches):
    """Write a repository: series.yaml, each series' ORDER, and the patch files."""
    with open(os.path.join(root, 'series.yaml'), 'w') as f:
        f.write(INDEX)

    os.mkdir(os.path.join(root, '_patches'))
    for name in patches:
        with open(os.path.join(root, '_patches', name), 'w') as f:
            f.write('placeholder\n')

    for series_name, lines in orders.items():
        os.mkdir(os.path.join(root, series_name))
        with open(os.path.join(root, series_name, 'ORDER'), 'w') as f:
            f.write(''.join(line + '\n' for line in lines))


def generate(root, *args):
    """Run the generator, keeping its chatter out of the test output."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return gen.main(['--root', root] + list(args))


def reincluded(root):
    """The paths the generated config re-includes, without their '!'."""
    generate(root)
    with open(os.path.join(root, gen.SCOPE_PATH), 'rb') as f:
        config = tomllib.load(f)
    return sorted(p[1:] for p in config['exclude'] if p.startswith('!'))


class GenReviewScopeTestCase(unittest.TestCase):
    def test_order_patches_are_reincluded_and_orphans_are_not(self):
        """A patch an ORDER names is reviewed; one nothing names is not."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(
                root,
                {'neutron-fixes': ['../_patches/patch001-live.patch'],
                 'kolla-held': ['../_patches/patch002-live.patch'],
                 'kolla-pin': []},
                ['patch001-live.patch', 'patch002-live.patch', 'patch003-orphan.patch'])
            self.assertEqual(
                ['_patches/patch001-live.patch', '_patches/patch002-live.patch'],
                reincluded(root))

    def test_prepatch_and_additional_for_ci_patches_are_reincluded(self):
        """The build applies what PREPATCH and ADDITIONAL_FOR_CI name, so they are reviewed too."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(
                root,
                {'neutron-fixes': ['../_patches/patch001-live.patch'],
                 'kolla-held': [],
                 'kolla-pin': []},
                ['patch001-live.patch', 'patch002-pre.patch', 'patch002-pre.patch-message', 'patch003-ci.patch',
                 'patch003-ci.md', 'patch004-orphan.patch'])
            for listing, patch in (('PREPATCH', 'patch002-pre.patch'), ('ADDITIONAL_FOR_CI', 'patch003-ci.patch')):
                with open(os.path.join(root, 'neutron-fixes', listing), 'w') as f:
                    f.write('../_patches/%s\n' % patch)
            with open(os.path.join(root, 'neutron-fixes', 'PREPATCH'), 'w') as f:
                f.write('_patches/patch002-pre.patch\n')
            self.assertEqual(
                ['_patches/patch001-live.patch', '_patches/patch002-pre.patch',
                 '_patches/patch002-pre.patch-message', '_patches/patch003-ci.md', '_patches/patch003-ci.patch'],
                reincluded(root))

    def test_unreadable_listing_lines_and_unquotable_paths_fail_loudly(self):
        quoted = "patch002-it's.patch"
        for content, patches in (('not-a-patch.txt\n', ['patch001-live.patch']),
                                 ('../_patches/%s\n' % quoted, ['patch001-live.patch', quoted])):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as root:
                make_tree(root, {'neutron-fixes': ['../_patches/patch001-live.patch'], 'kolla-held': [],
                                 'kolla-pin': []}, patches)
                with open(os.path.join(root, 'neutron-fixes', 'PREPATCH'), 'w') as f:
                    f.write(content)
                self.assertEqual(2, generate(root))

    def test_held_order_lines_stay_in_scope(self):
        """A commented-out ORDER line is a patch waiting to be pushed, not one finished with."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(
                root,
                {'neutron-fixes': ['../_patches/patch001-live.patch',
                                   '# ../_patches/patch002-held.patch',
                                   '# A prose comment, naming no patch at all'],
                 'kolla-held': [],
                 'kolla-pin': []},
                ['patch001-live.patch', 'patch002-held.patch'])
            self.assertEqual(
                ['_patches/patch001-live.patch', '_patches/patch002-held.patch'],
                reincluded(root))

    def test_message_and_commentary_come_along_when_they_exist(self):
        """The commit message and the review commentary are reviewed with their patch."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(
                root,
                {'neutron-fixes': ['../_patches/patch001-live.patch'],
                 'kolla-held': ['../_patches/patch002-bare.patch'],
                 'kolla-pin': []},
                ['patch001-live.patch', 'patch001-live.patch-message', 'patch001-live.md',
                 'patch002-bare.patch'])
            self.assertEqual(
                ['_patches/patch001-live.md',
                 '_patches/patch001-live.patch',
                 '_patches/patch001-live.patch-message',
                 '_patches/patch002-bare.patch'],
                reincluded(root))

    def test_orphan_message_is_not_reincluded(self):
        """An orphan's message is as out of scope as the orphan itself."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(
                root,
                {'neutron-fixes': ['../_patches/patch001-live.patch'],
                 'kolla-held': [],
                 'kolla-pin': []},
                ['patch001-live.patch', 'patch003-orphan.patch', 'patch003-orphan.patch-message'])
            self.assertEqual(['_patches/patch001-live.patch'], reincluded(root))

    def test_generated_config_parses_and_excludes_the_generated_data(self):
        """The file is valid TOML, and keeps data/ and docs/plans/ out of review."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(root, {'neutron-fixes': [], 'kolla-held': [], 'kolla-pin': []}, [])
            generate(root)
            with open(os.path.join(root, gen.SCOPE_PATH), 'rb') as f:
                config = tomllib.load(f)
            self.assertEqual([], config['include'])
            for pattern in ('data/*', 'docs/plans/*', '_patches/*'):
                self.assertIn(pattern, config['exclude'])

    def test_check_reports_out_of_date_then_current(self):
        """--check is the pre-commit gate: 1 while the file disagrees, 0 once it does not."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(
                root,
                {'neutron-fixes': ['../_patches/patch001-live.patch'],
                 'kolla-held': [], 'kolla-pin': []},
                ['patch001-live.patch'])
            self.assertEqual(1, generate(root, '--check'))

            self.assertEqual(0, generate(root))
            self.assertEqual(0, generate(root, '--check'))

            # A new patch in an ORDER makes the committed file stale.
            with open(os.path.join(root, '_patches', 'patch004-new.patch'), 'w') as f:
                f.write('placeholder\n')
            with open(os.path.join(root, 'neutron-fixes', 'ORDER'), 'a') as f:
                f.write('../_patches/patch004-new.patch\n')
            self.assertEqual(1, generate(root, '--check'))

    def test_a_series_without_an_order_is_skipped(self):
        """check-series-index.py polices missing ORDER files; this one carries on."""
        with tempfile.TemporaryDirectory() as root:
            make_tree(root, {'neutron-fixes': ['../_patches/patch001-live.patch'],
                             'kolla-held': []}, ['patch001-live.patch'])
            os.mkdir(os.path.join(root, 'kolla-pin'))
            self.assertEqual(['_patches/patch001-live.patch'], reincluded(root))


if __name__ == '__main__':
    unittest.main()
