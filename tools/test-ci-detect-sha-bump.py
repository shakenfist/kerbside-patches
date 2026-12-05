#!/usr/bin/env python3
"""Tests for ci-detect-sha-bump.py, against throwaway git repositories.

Also checks that functional-tests.yml still wires the detector up, because a
typo in the step id would default sha_bumped to false and silently turn the
whole bump tier off with every unit test still green.

Usage:
    ./test-ci-detect-sha-bump.py
"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
import unittest.mock
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(os.path.dirname(HERE), '.github', 'workflows', 'functional-tests.yml')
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
COLLECTION = 'https://opendev.org/openstack/ansible-collection-kolla'
NEUTRON = 'https://opendev.org/openstack/neutron'
FORK = 'https://github.com/shakenfist/kolla-ansible'


class DetectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, 'repo')
        self.home = os.path.join(self.tmp.name, 'home')
        os.makedirs(self.root)
        os.makedirs(self.home)

        # Drop every inherited GIT_ variable and point git at a home of its
        # own, as test-collect-layer-data-pr.py does. Run from a git hook, as
        # pre-commit is on commit, GIT_INDEX_FILE and friends point at the
        # repository being committed to, and the git commands here would act
        # on it rather than on the throwaway repository. The configuration
        # also has to be isolated: a developer's commit.gpgsign, core.hooksPath
        # or commit.template would otherwise fail this hook for a reason that
        # has nothing to do with their change.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update({
            'HOME': self.home,
            'GIT_CONFIG_GLOBAL': os.path.join(self.home, 'gitconfig'),
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@example.com',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@example.com',
        })

        self.git('init', '-q')
        self.write('kolla', config(KOLLA, OLD))
        self.write('kolla-ansible', config(KOLLA_ANSIBLE, OLD))
        self.write('ansible-collection-kolla', config(COLLECTION, OLD))
        self.write('neutron', config(NEUTRON, OLD))
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        return subprocess.run(['git', '-C', self.root] + list(args), check=True, capture_output=True, text=True,
                              env=self.env).stdout

    def write(self, project, text):
        os.makedirs(os.path.join(self.root, project), exist_ok=True)
        with open(os.path.join(self.root, project, 'config.yaml'), 'w') as f:
            f.write(text)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'x')

    def run_main(self):
        # The detector shells out to git itself, so it needs the same cleaned
        # environment this test uses, for the reasons set out in setUp.
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                unittest.mock.patch.dict(os.environ, self.env, clear=True):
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

    def test_ansible_collection_kolla_bump(self):
        # The collection is part of the assembled source hashed into the image
        # tag, and patch199 installs it into the deployer image, so a rebase
        # which moves only its SHA can break a deploy on its own.
        self.write('ansible-collection-kolla', config(COLLECTION, NEW))
        code, out, err = self.run_main()
        self.assertEqual(0, code)
        self.assertEqual('sha_bumped=true\n', out)
        self.assertIn('ansible-collection-kolla', err)

    def test_non_openstack_fork_is_ignored(self):
        # watched() requires /openstack/, so a fork of a watched repo under
        # another namespace is not a project this guard is about.
        self.write('kolla-ansible-fork', config(FORK, OLD))
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.write('kolla-ansible-fork', config(FORK, NEW))
        self.assertEqual('sha_bumped=false\n', self.run_main()[1])

    def test_removing_a_project_is_not_a_bump(self):
        # A retired series is not an upstream move, so it must not pull in a
        # deploy lane on its own.
        self.git('rm', '-q', '-r', 'kolla-ansible')
        self.commit()
        self.assertEqual('sha_bumped=false\n', self.run_main()[1])

    def test_several_projects_are_each_listed(self):
        # The normal daily-rebase shape: every series of a repo moves at once.
        self.write('kolla', config(KOLLA, NEW))
        self.write('kolla-ansible', config(KOLLA_ANSIBLE, NEW))
        self.write('ansible-collection-kolla', config(COLLECTION, NEW))
        code, out, err = self.run_main()
        self.assertEqual('sha_bumped=true\n', out)
        # The order is the sorted config.yaml paths, so kolla-ansible sorts
        # before kolla ('-' is below '/').
        self.assertEqual(['source_sha bumped in ansible-collection-kolla',
                          'source_sha bumped in kolla-ansible',
                          'source_sha bumped in kolla'], err.strip().splitlines())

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


class BaseConfigTest(unittest.TestCase):
    """base_config's two failure branches, with git stubbed.

    Both are about how absence is told apart from a real error. Driving them
    through a real repository is not reliable -- making git show fail while the
    path resolves takes a corrupt object store -- so git is stubbed here.
    """

    @staticmethod
    def results(*rcs):
        """A subprocess.run stub returning the given exit codes in order."""
        calls = []

        def run(argv, **kwargs):
            calls.append(argv)
            rc = rcs[len(calls) - 1]
            # Deliberately a translated message: nothing may read it.
            return subprocess.CompletedProcess(
                argv, rc, stdout='source_sha: %s\n' % OLD,
                stderr='' if rc == 0 else 'Schwerwiegend: Pfad \'x\' existiert nicht in \'y\'')

        return run, calls

    def test_absence_is_decided_by_exit_code_not_message(self):
        run, calls = self.results(1)
        with unittest.mock.patch.object(subprocess, 'run', run):
            self.assertIsNone(cdsb.base_config('/r', 'base', '/r/kolla/config.yaml'))
        # Only the cheap existence check ran; git show was not reached.
        self.assertEqual(1, len(calls))
        self.assertIn('rev-parse', calls[0])

    def test_a_show_failure_after_the_path_resolves_is_an_error(self):
        run, calls = self.results(0, 1)
        with unittest.mock.patch.object(subprocess, 'run', run):
            with self.assertRaises(cdsb.DetectError):
                cdsb.base_config('/r', 'base', '/r/kolla/config.yaml')
        self.assertEqual(2, len(calls))
        self.assertIn('show', calls[1])


class WorkflowWiringTest(unittest.TestCase):
    """Check that functional-tests.yml still calls the detector.

    The unit tests above cannot see the glue, and the glue fails silently: a
    typo in the step id makes steps.bump.outputs.sha_bumped resolve to the
    empty string, the `|| 'false'` default takes over, and the bump tier is
    off with every other test still green. test-ci-auto-retry.py and
    test-collect-layer-data-pr.py check their workflow wiring the same way.
    """

    @classmethod
    def setUpClass(cls):
        with open(WORKFLOW) as f:
            cls.steps = yaml.safe_load(f)['jobs']['check_paths']['steps']

    def step(self, **match):
        found = [s for s in self.steps if all(s.get(k) == v for k, v in match.items())]
        self.assertEqual(1, len(found), 'expected exactly one check_paths step matching %s' % match)
        return found[0]

    def index_of(self, **match):
        return self.steps.index(self.step(**match))

    def test_the_detector_runs_on_pull_requests_after_fetching_the_base(self):
        bump = self.step(id='bump')
        self.assertEqual("github.event_name == 'pull_request'", bump['if'])
        self.assertIn('BASE_SHA', bump['env'])
        # shell: bash for pipefail, so a detector failure is not eaten by tee.
        self.assertEqual('bash', bump['shell'])
        # The base is fetched first; the checkout is a depth-one merge commit
        # which does not contain it, and the detector refuses an absent base.
        run = bump['run']
        self.assertLess(run.index('git fetch'), run.index('tools/ci-detect-sha-bump.py'))
        self.assertIn('--base "${BASE_SHA}"', run)
        self.assertIn('$GITHUB_OUTPUT', run)

    def test_the_selector_reads_the_detectors_output(self):
        lanes = self.step(id='lanes')
        self.assertEqual("${{ steps.bump.outputs.sha_bumped || 'false' }}", lanes['env']['SHA_BUMPED'])
        self.assertIn('--sha-bumped "${SHA_BUMPED}"', lanes['run'])
        # The detector has to have run before the selector reads it.
        self.assertLess(self.index_of(id='bump'), self.index_of(id='lanes'))


if __name__ == '__main__':
    unittest.main()
