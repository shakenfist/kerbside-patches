#!/usr/bin/env python3
"""Tests for pin-collections-to-git.py.

MASTER is a snapshot of Kolla-Ansible's requirements-core.yml, so
the test that every pin satisfies its bound is a test of the pins this
repository will really install, not of the comparison alone. The rest pin
the refusals: a collection with no pin, a pin outside its bound, and a file
whose shape this does not recognise all stop the deploy here, where the
error names the cause, rather than inside ansible-galaxy later.

Usage:
    ./test-pin-collections-to-git.py
"""

import contextlib
import io
import os
import re
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = SourceFileLoader('pin_collections_to_git', os.path.join(HERE, 'pin-collections-to-git.py'))
pin = module_from_spec(spec_from_loader(_loader.name, _loader))
_loader.exec_module(pin)

MASTER = """---
collections:
  - name: ansible.netcommon
    source: https://galaxy.ansible.com
    version: <9
  - name: ansible.posix
    source: https://galaxy.ansible.com
    version: <3
  - name: ansible.utils
    source: https://galaxy.ansible.com
    version: <7
  - name: community.crypto
    source: https://galaxy.ansible.com
    version: <4
  - name: community.general
    source: https://galaxy.ansible.com
    version: <14
  - name: community.docker
    source: https://galaxy.ansible.com
    version: <6
  - name: containers.podman
    source: https://galaxy.ansible.com
    version: <2
"""

# An excerpt of a requirements file whose entries are already git sources:
# enough to exercise the left-alone and dependency-already-present paths.
UPSTREAM_GIT = """---
collections:
  - name: https://github.com/ansible-collections/ansible.netcommon
    type: git
    version: v8.8.1
  - name: https://github.com/ansible-collections/ansible.utils
    type: git
    version: v6.1.1
  - name: https://github.com/ansible-collections/community.general
    type: git
    version: 13.5.2
  # Dependency of community.docker and community.general
  - name: https://github.com/ansible-collections/community.library_inventory_filtering
    type: git
    version: 1.1.5
"""

FILTERING = 'https://github.com/ansible-collections/community.library_inventory_filtering.git'


def patch199_sections():
    """Return the text patch199 gives each file it touches, with the diff markers removed."""
    with open(os.path.join(HERE, '..', '_patches', 'patch199-kolla-ansible-deployer-image.patch'),
              encoding='utf-8') as f:
        text = f.read()
    sections = {}
    for chunk in re.split(r'^diff --git ', text, flags=re.MULTILINE)[1:]:
        header, _, body = chunk.partition('\n')
        path = header.split(' b/')[-1]
        sections[path] = '\n'.join(line[1:] for line in body.split('\n') if line[:1] in (' ', '+'))
    return sections


def patch199_vendored_sources():
    """Return the kolla-ansible-plugin-* sources patch199 adds, other than the kolla collection itself."""
    vendored = {}
    current = None
    for line in patch199_sections()['kolla/common/sources.yaml'].split('\n'):
        if line.startswith('kolla-ansible-plugin-ansible-collection-kolla'):
            current = None
        elif line.startswith('kolla-ansible-plugin-'):
            current = {}
            vendored[line.rstrip(':')] = current
        elif current is not None and line.strip().startswith(('reference:', 'location:', 'lts_branch:')):
            key, value = line.strip().split(':', 1)
            current.setdefault(key, value.strip().strip('"'))
    return vendored


def pinned(text):
    """Return the rewritten collections for a requirements file's text."""
    collections, _ = pin.pin_collections(yaml.safe_load(text))
    return collections


class VersionTestCase(unittest.TestCase):
    def test_a_tag_may_carry_a_v_prefix(self):
        self.assertEqual((8, 8, 1), pin.version_tuple('v8.8.1'))

    def test_shorter_versions_compare_as_if_zero_padded(self):
        self.assertTrue(pin.satisfies('v8.8.1', '<9'))
        self.assertFalse(pin.satisfies('2.2.2', '<2'))

    def test_every_operator_is_understood(self):
        self.assertTrue(pin.satisfies('3.7.0', '>=3.0.0,<4'))
        self.assertTrue(pin.satisfies('3.7.0', '!=3.6.0'))
        self.assertTrue(pin.satisfies('3.7.0', '3.7.0'))
        self.assertFalse(pin.satisfies('3.7.0', '>3.7.0'))
        self.assertTrue(pin.satisfies('3.7.0', '*'))

    def test_a_version_that_is_not_numeric_is_refused(self):
        with self.assertRaises(pin.PinError):
            pin.satisfies('3.7.0', '<2.0.0rc1')


class PinCollectionsTestCase(unittest.TestCase):
    def test_every_pin_satisfies_the_bound_master_declares(self):
        for entry in yaml.safe_load(MASTER)['collections']:
            repository, tag = pin.PINS[entry['name']]
            self.assertTrue(pin.satisfies(tag, entry['version']),
                            '%s %s is outside %s' % (entry['name'], tag, entry['version']))

    def test_pins_match_the_collections_patch199_vendors(self):
        vendored = patch199_vendored_sources()
        self.assertEqual(len(pin.PINS), len(vendored))
        ours = {(pin.repository_key(repo), tag) for repo, tag in pin.PINS.values()}
        theirs = {(pin.repository_key(v['location']), v['reference']) for v in vendored.values()}
        self.assertEqual(ours, theirs)

    def test_every_dependency_is_pinned(self):
        for name, dependencies in pin.DEPENDENCIES.items():
            self.assertIn(name, pin.PINS)
            for dependency in dependencies:
                self.assertIn(dependency, pin.PINS)

    def test_lts_branch_is_the_major_version_of_the_pinned_tag(self):
        for source, details in patch199_vendored_sources().items():
            self.assertEqual(str(pin.version_tuple(details['reference'])[0]), details.get('lts_branch'), source)

    def test_a_git_entry_with_no_version_is_refused(self):
        with self.assertRaises(pin.PinError):
            pin.pin_collections({'collections': [{'name': 'https://example.com/x.git', 'type': 'git'}]})

    def test_patch199_names_each_pin_consistently_in_zuul_and_the_build_sources(self):
        sections = patch199_sections()
        zuul = sections['zuul.d/base.yaml']
        mapping = sections['roles/kolla-build-config/defaults/main.yml']
        for source, details in patch199_vendored_sources().items():
            path = '/'.join(pin.repository_key(details['location']).split('/')[-2:])
            match = re.search(r'name: %s\n\s+override-checkout: (\S+)' % re.escape(path), zuul)
            self.assertIsNotNone(match, '%s has no override-checkout in zuul.d/base.yaml' % path)
            self.assertEqual(details['reference'], match.group(1), path)
            self.assertIn(source, mapping, '%s is not in kolla_build_sources' % source)

    def test_master_is_rewritten_entirely_to_git(self):
        collections = pinned(MASTER)
        self.assertTrue(all(entry['type'] == 'git' for entry in collections))
        self.assertTrue(all(entry['name'].startswith('https://github.com/') for entry in collections))
        self.assertNotIn('source', str(collections))

    def test_an_undeclared_dependency_is_installed_too(self):
        # community.docker and community.general both need it, and a git
        # install resolves no dependencies, so it is added exactly once.
        names = [entry['name'] for entry in pinned(MASTER)]
        self.assertEqual(1, names.count(FILTERING))
        self.assertEqual(len(yaml.safe_load(MASTER)['collections']) + 1, len(names))

    def test_a_dependency_already_requested_is_not_repeated(self):
        text = MASTER + ('  - name: %s\n    type: git\n    version: 1.1.5\n' % FILTERING[:-len('.git')])
        names = [entry['name'] for entry in pinned(text)]
        self.assertEqual(1, len([name for name in names if 'library_inventory_filtering' in name]))

    def test_a_tree_upstream_has_already_pinned_is_left_as_it_is(self):
        self.assertEqual(yaml.safe_load(UPSTREAM_GIT)['collections'], pinned(UPSTREAM_GIT))

    def test_one_galaxy_entry_among_pinned_ones_is_still_rewritten(self):
        text = UPSTREAM_GIT + '  - name: ansible.posix\n    source: https://galaxy.ansible.com\n    version: <3\n'
        collections = pinned(text)
        self.assertEqual(5, len(collections))
        self.assertNotIn('galaxy.ansible.com', str(collections))

    def test_a_git_pin_of_a_collection_with_a_dependency_still_gets_the_dependency(self):
        text = UPSTREAM_GIT.replace(
            '  # Dependency of community.docker and community.general\n'
            '  - name: https://github.com/ansible-collections/community.library_inventory_filtering\n'
            '    type: git\n    version: 1.1.5\n', '')
        self.assertNotIn('library_inventory_filtering', text)
        names = [entry['name'] for entry in pinned(text)]
        self.assertEqual(1, len([name for name in names if 'library_inventory_filtering' in name]))

    def test_a_name_that_is_not_a_string_is_refused(self):
        for text in ('---\ncollections:\n  - name: 1.2\n    type: git\n    version: v1\n',
                     '---\ncollections:\n  - name: 1.2\n    version: <3\n'):
            with self.assertRaises(pin.PinError):
                pinned(text)

    def test_a_git_entry_is_left_alone(self):
        text = """---
collections:
  - name: https://opendev.org/openstack/ansible-collection-kolla
    type: git
    version: master
"""
        self.assertEqual(yaml.safe_load(text)['collections'], pinned(text))

    def test_a_collection_with_no_pin_is_refused(self):
        text = MASTER + '  - name: example.unknown\n    source: https://galaxy.ansible.com\n    version: <2\n'
        with self.assertRaises(pin.PinError) as caught:
            pinned(text)
        self.assertIn('example.unknown', str(caught.exception))

    def test_a_pin_outside_its_bound_is_refused(self):
        text = MASTER.replace('  - name: ansible.posix\n    source: https://galaxy.ansible.com\n    version: <3',
                              '  - name: ansible.posix\n    source: https://galaxy.ansible.com\n    version: <2')
        with self.assertRaises(pin.PinError) as caught:
            pinned(text)
        self.assertIn('ansible.posix', str(caught.exception))

    def test_a_collection_with_no_bound_is_refused(self):
        text = '---\ncollections:\n  - name: ansible.posix\n    source: https://galaxy.ansible.com\n'
        with self.assertRaises(pin.PinError):
            pinned(text)

    def test_a_file_of_another_shape_is_refused(self):
        for text in ('---\ncollections: []\n', '---\nroles:\n  - name: ansible.posix\n',
                     '---\ncollections:\n  - ansible.posix\n'):
            with self.assertRaises(pin.PinError):
                pinned(text)


class MainTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, 'requirements-core.yml')

    def write(self, text):
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(text)

    def run_main(self):
        # The report it prints is for a deploy log, not for a test run.
        with mock.patch('sys.argv', ['pin-collections-to-git.py', self.path]):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return pin.main()

    def read(self):
        with open(self.path, 'r', encoding='utf-8') as f:
            return f.read()

    def test_the_file_is_rewritten_in_place(self):
        self.write(MASTER)
        self.assertEqual(0, self.run_main())
        self.assertNotIn('galaxy.ansible.com', self.read())
        self.assertEqual(8, len(yaml.safe_load(self.read())['collections']))

    def test_rewriting_twice_changes_nothing_the_second_time(self):
        self.write(MASTER)
        self.assertEqual(0, self.run_main())
        once = self.read()
        self.assertEqual(0, self.run_main())
        self.assertEqual(once, self.read())

    def test_other_top_level_keys_are_refused_not_dropped(self):
        text = MASTER + 'roles:\n  - name: example.role\n'
        self.write(text)
        self.assertEqual(1, self.run_main())
        self.assertEqual(text, self.read())

    def test_a_missing_file_is_reported_not_a_traceback(self):
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(1, self.run_main())

    def test_an_upstream_pin_that_differs_from_the_image_is_reported(self):
        self.write(UPSTREAM_GIT)
        out = io.StringIO()
        with mock.patch('sys.argv', ['pin-collections-to-git.py', self.path]):
            with contextlib.redirect_stdout(out):
                self.assertEqual(0, pin.main())
        self.assertIn('the deployer image has 12.6.8, this has 13.5.2', out.getvalue())

    def test_a_refusal_leaves_the_file_as_it_was(self):
        text = MASTER + '  - name: example.unknown\n    source: https://galaxy.ansible.com\n    version: <2\n'
        self.write(text)
        self.assertEqual(1, self.run_main())
        self.assertEqual(text, self.read())


if __name__ == '__main__':
    unittest.main()
