#!/usr/bin/env python3
"""Tests for ci-detect-sha-bump.py, against throwaway git repositories.

Usage:
    ./test-ci-detect-sha-bump.py
"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = SourceFileLoader('ci_detect_sha_bump', os.path.join(HERE, 'ci-detect-sha-bump.py'))
cdsb = module_from_spec(spec_from_loader(_loader.name, _loader))
_loader.exec_module(cdsb)

OLD = 'a' * 40
NEW = 'b' * 40


def config(repo, sha, previous='c' * 40):
    return ('repo: %s\nsource_branch: master\ndestination_branch: x\nshallow_clone: false\n'
            'directory: x\nrelease: master\ndepends_on: \'\'\nsource_sha: %s\nprevious_source_sha: %s\n'
            % (repo, sha, previous))


KOLLA = 'https://opendev.org/openstack/kolla'
KOLLA_ANSIBLE = 'https://opendev.org/openstack/kolla-ansible'
NEUTRON = 'https://opendev.org/openstack/neutron'


class DetectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.git('init', '-q')
        self.write('kolla', config(KOLLA, OLD))
        self.write('kolla-ansible', config(KOLLA_ANSIBLE, OLD))
        self.write('neutron', config(NEUTRON, OLD))
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com',
                   GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com')
        return subprocess.run(['git', '-C', self.root] + list(args), check=True, capture_output=True, text=True,
                              env=env).stdout

    def write(self, project, text):
        os.makedirs(os.path.join(self.root, project), exist_ok=True)
        with open(os.path.join(self.root, project, 'config.yaml'), 'w') as f:
            f.write(text)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'x')

    def run_main(self):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cdsb.main(['--base', self.base, '--root', self.root])
        return code, out.getvalue(), err.getvalue()

    def test_no_change(self):
        self.assertEqual((0, 'sha_bumped=false\n', ''), self.run_main())

    def test_kolla_bump(self):
        self.write('kolla', config(KOLLA, NEW))
        code, out, err = self.run_main()
        self.assertEqual(0, code)
        self.assertEqual('sha_bumped=true\n', out)
        self.assertIn('kolla', err)

    def test_kolla_ansible_bump(self):
        self.write('kolla-ansible', config(KOLLA_ANSIBLE, NEW))
        self.assertEqual('sha_bumped=true\n', self.run_main()[1])

    def test_series_of_kolla_is_covered(self):
        self.write('kolla-kerbside', config(KOLLA, OLD))
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.write('kolla-kerbside', config(KOLLA, NEW))
        self.assertEqual('sha_bumped=true\n', self.run_main()[1])

    def test_other_project_bump_is_ignored(self):
        self.write('neutron', config(NEUTRON, NEW))
        self.assertEqual('sha_bumped=false\n', self.run_main()[1])

    def test_previous_sha_change_alone_is_ignored(self):
        self.write('kolla', config(KOLLA, OLD, previous='d' * 40))
        self.assertEqual('sha_bumped=false\n', self.run_main()[1])

    def test_committed_bump_is_seen(self):
        self.write('kolla', config(KOLLA, NEW))
        self.commit()
        self.assertEqual('sha_bumped=true\n', self.run_main()[1])

    def test_new_project_counts_as_bumped(self):
        self.write('kolla-new', config(KOLLA, OLD))
        self.assertEqual('sha_bumped=true\n', self.run_main()[1])

    def test_missing_source_sha_is_an_error(self):
        self.write('kolla', 'repo: %s\n' % KOLLA)
        code, out, err = self.run_main()
        self.assertEqual(1, code)
        self.assertEqual('', out)
        self.assertIn('no source_sha', err)

    def test_unknown_base_is_an_error(self):
        self.base = 'f' * 40
        code, out, err = self.run_main()
        self.assertEqual(1, code)
        self.assertEqual('', out)
        self.assertIn('ERROR', err)

    def test_quoted_and_git_suffixed_values(self):
        self.write('kolla', config(KOLLA + '.git', '"%s"' % NEW))
        self.assertEqual('sha_bumped=true\n', self.run_main()[1])


if __name__ == '__main__':
    unittest.main()
