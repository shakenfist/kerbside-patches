#!/usr/bin/env python3
"""Tests for deep-test-patches.sh.

The script drops a series' destination branch from the shared src/ clone
before testing it, so that a second series sharing the branch is really
applied, and then runs _build/test-apply.sh. The failure it has to get right
is the quiet one: a branch it could not drop would let test-apply.sh report a
pass for a series it never applied. Each test copies the script into a
throwaway repository with a stub test-apply.sh that records what it was asked
to test, and a git clone standing in for src/<directory>.

Usage:
    ./test-deep-test-patches.py
"""

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'deep-test-patches.sh')

STUB = """\
#!/bin/bash
echo "$1" >> "$(dirname "$0")/../applied.log"
[ ! -e "$(dirname "$0")/../fail-$1" ]
"""


def clean_env(**extra):
    """Return the environment with git's own variables removed.

    Run from a git hook, GIT_DIR and GIT_INDEX_FILE point at the outer
    repository and would redirect every git call the test makes.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com')
    env.update(extra)
    return env


def git(*args, cwd):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, env=clean_env())


@unittest.skipUnless(shutil.which('yq'), 'yq is needed to read config.yaml')
class TestDeepTestPatches(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        os.makedirs(os.path.join(self.root, 'tools'))
        os.makedirs(os.path.join(self.root, '_build'))
        shutil.copy(SCRIPT, os.path.join(self.root, 'tools', 'deep-test-patches.sh'))
        with open(os.path.join(self.root, '_build', 'test-apply.sh'), 'w') as f:
            f.write(STUB)
        os.chmod(os.path.join(self.root, '_build', 'test-apply.sh'), 0o755)

    def tearDown(self):
        self._tmp.cleanup()

    def series(self, name, directory='proj', branch='dest', with_branch=True):
        os.makedirs(os.path.join(self.root, name))
        with open(os.path.join(self.root, name, 'config.yaml'), 'w') as f:
            f.write(f'directory: {directory}\ndestination_branch: {branch}\n')
        tree = os.path.join(self.root, 'src', directory)
        if not os.path.isdir(tree):
            os.makedirs(tree)
            git('init', '-q', cwd=tree)
            git('commit', '-q', '--allow-empty', '-m', 'base', cwd=tree)
        if with_branch:
            git('branch', '-f', branch, cwd=tree)
        return tree

    def branches(self, tree):
        out = subprocess.run(['git', 'branch', '--format=%(refname:short)'], cwd=tree, check=True,
                             capture_output=True, text=True, env=clean_env()).stdout
        return out.split()

    def run_script(self, *args):
        return subprocess.run(['bash', os.path.join(self.root, 'tools', 'deep-test-patches.sh'), *args],
                              capture_output=True, text=True, cwd=self.root, env=clean_env())

    def applied(self):
        path = os.path.join(self.root, 'applied.log')
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().split()

    def test_destination_branch_is_dropped_before_testing(self):
        tree = self.series('one')
        result = self.run_script('one')
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertNotIn('dest', self.branches(tree))
        self.assertEqual(['one'], self.applied())

    def test_series_sharing_a_branch_are_each_applied(self):
        tree = self.series('one')
        self.series('two')
        result = self.run_script('one', 'two')
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(['one', 'two'], self.applied())
        self.assertNotIn('dest', self.branches(tree))

    def test_a_tree_without_the_branch_is_still_tested(self):
        self.series('one', with_branch=False)
        result = self.run_script('one')
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(['one'], self.applied())

    def test_an_undroppable_branch_is_an_error_not_a_pass(self):
        tree = self.series('one')
        # A git wrapper on PATH that lets everything through except the branch deletion, which it silently skips.
        bindir = os.path.join(self.root, 'bin')
        os.makedirs(bindir)
        real = shutil.which('git')
        with open(os.path.join(bindir, 'git'), 'w') as f:
            f.write('#!/bin/bash\nfor a in "$@"; do [ "$a" == "-D" ] && exit 0; done\nexec %s "$@"\n' % real)
        os.chmod(os.path.join(bindir, 'git'), 0o755)
        result = subprocess.run(['bash', os.path.join(self.root, 'tools', 'deep-test-patches.sh'), 'one'],
                                capture_output=True, text=True, cwd=self.root,
                                env=clean_env(PATH=bindir + os.pathsep + os.environ['PATH']))
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn('Could not drop dest', result.stdout)
        self.assertEqual([], self.applied(), 'a series whose branch survived must not be reported as tested')
        self.assertIn('dest', self.branches(tree))

    def test_a_missing_series_directory_is_an_error(self):
        result = self.run_script('nonesuch')
        self.assertEqual(1, result.returncode)
        self.assertIn('No such series directory: nonesuch', result.stdout)
        self.assertIn('Deep tests failed for: nonesuch', result.stdout)

    def test_a_config_missing_a_key_is_an_error_not_a_pass(self):
        for missing in ('directory', 'destination_branch'):
            with self.subTest(missing=missing):
                tree = self.series('bad-' + missing)
                path = os.path.join(self.root, 'bad-' + missing, 'config.yaml')
                with open(path) as f:
                    kept = [line for line in f if not line.startswith(missing)]
                with open(path, 'w') as f:
                    f.writelines(kept)
                result = self.run_script('bad-' + missing)
                self.assertEqual(1, result.returncode)
                self.assertIn('has no directory or destination_branch', result.stdout)
                self.assertNotIn('PASS', result.stdout)
                self.assertIn('dest', self.branches(tree))
        self.assertEqual([], self.applied())

    def test_every_project_runs_after_one_fails(self):
        self.series('one', directory='a', branch='b1')
        self.series('two', directory='b', branch='b2')
        open(os.path.join(self.root, 'fail-one'), 'w').close()
        result = self.run_script('one', 'two')
        self.assertEqual(1, result.returncode)
        self.assertEqual(['one', 'two'], self.applied())
        self.assertIn('Deep tests failed for: one\n', result.stdout)
        self.assertIn('PASS two', result.stdout)

    def test_no_arguments_is_a_usage_error(self):
        result = self.run_script()
        self.assertEqual(1, result.returncode)
        self.assertIn('Usage', result.stdout)


if __name__ == '__main__':
    unittest.main()
