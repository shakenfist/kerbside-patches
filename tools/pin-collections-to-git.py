#!/usr/bin/env python3
"""Rewrite a Kolla-Ansible requirements file to install collections from git.

"kolla-ansible install-deps" installs the collections requirements-core.yml
names, and while that file names galaxy.ansible.com, which has answered HTTP
503 since 2026-12-26, nothing in the virtualenv deploy lane has another
source for them: the lane cannot bootstrap at all. Upstream Kolla-Ansible
answered the same outage by pinning that file to git sources, first in
tests/playbooks/run.yml (I34d1ab0663048462d76b0c7b512bb07d0746c3d8) and then
in the file itself, so the tree this repository pins usually arrives pinned
already and this rewrites nothing.

It runs anyway, because that is the assertion the lane otherwise lacks: a
single entry still naming Galaxy, whether upstream reverts their change or
adds a collection without one, stops the bootstrap here rather than in an
ansible-galaxy call half an hour into the deploy. tools/bootstrap-kolla-ansible
runs it against the assembled tree before "pip install -e": install-deps reads
the copy of the file installed under the virtualenv's share directory, and
that copy is made at install time.

The pins it writes are the ones patch199 vendors into the deployer image, so
for those entries the two deploy lanes install the same collection versions.
An entry upstream already pinned keeps upstream's tag, and the report says
when that differs from the image's.

Every pin written is checked against the bound the requirements file itself
declares, and a collection with no pin here is an error rather than an entry
left pointing at Galaxy. Entries that already use git are left alone,
whatever tag they carry: upstream's pins are upstream's to choose.

PyYAML is imported rather than avoided, as tools/check-kolla-config.py
avoids it, because install-deps reads this same file with PyYAML moments
after this runs.

Usage:
    ./pin-collections-to-git.py src/kolla-ansible/requirements-core.yml
"""

import argparse
import operator
import sys

import yaml

# Collection to (git repository, tag), from the kolla-ansible-plugin-*
# entries patch199 adds to kolla/common/sources.yaml. A tag here is checked
# against the requirements file's bound before it is written, but not that it
# exists: pick one from the repository's own tag list.
PINS = {
    'ansible.netcommon': ('https://github.com/ansible-collections/ansible.netcommon.git', 'v8.8.1'),
    'ansible.posix': ('https://github.com/ansible-collections/ansible.posix.git', '2.2.2'),
    'ansible.utils': ('https://github.com/ansible-collections/ansible.utils.git', 'v6.1.1'),
    'community.crypto': ('https://github.com/ansible-collections/community.crypto.git', '3.7.0'),
    'community.docker': ('https://github.com/ansible-collections/community.docker.git', '5.4.2'),
    'community.general': ('https://github.com/ansible-collections/community.general.git', '12.6.8'),
    'community.library_inventory_filtering_v1': (
        'https://github.com/ansible-collections/community.library_inventory_filtering.git', '1.1.5'),
    'containers.podman': ('https://github.com/containers/ansible-podman-collections.git', '1.21.2'),
}

# A git install resolves no dependencies of its own, so a dependency of a
# pinned collection has to be asked for in its own right.
DEPENDENCIES = {
    'ansible.netcommon': ('ansible.utils',),
    'community.docker': ('community.library_inventory_filtering_v1',),
    'community.general': ('community.library_inventory_filtering_v1',),
}

# Longest operators first: "<=" must not be read as "<".
OPERATORS = (
    ('<=', operator.le),
    ('>=', operator.ge),
    ('==', operator.eq),
    ('!=', operator.ne),
    ('<', operator.lt),
    ('>', operator.gt),
)


class PinError(Exception):
    """A requirements file this will not rewrite."""


def version_tuple(version):
    """Return a release tag as a tuple of integers, for comparison."""
    text = version.strip()
    if text.startswith('v'):
        text = text[1:]
    try:
        return tuple(int(part) for part in text.split('.'))
    except ValueError:
        raise PinError('cannot compare version "%s" numerically' % version)


def satisfies(pin, bound):
    """Is a pinned tag inside the bound a requirements file declares?"""
    for constraint in str(bound).split(','):
        constraint = constraint.strip()
        if constraint in ('', '*'):
            continue
        compare = None
        for token, candidate in OPERATORS:
            if constraint.startswith(token):
                compare = candidate
                wanted = constraint[len(token):]
                break
        if compare is None:
            # A constraint with no operator is an exact version.
            compare = operator.eq
            wanted = constraint
        left = version_tuple(pin)
        right = version_tuple(wanted)
        width = max(len(left), len(right))
        left += (0,) * (width - len(left))
        right += (0,) * (width - len(right))
        if not compare(left, right):
            return False
    return True


def repository_key(name):
    """A repository URL in the one spelling, so one clone is not two entries."""
    key = name.strip().rstrip('/')
    return key[:-len('.git')] if key.endswith('.git') else key


def _image_difference(entry):
    """Return a report suffix when an existing git pin is not the tag the deployer image vendors."""
    for repository, tag in PINS.values():
        if repository_key(repository) == repository_key(entry['name']):
            if str(entry.get('version')) != tag:
                return ' (the deployer image has %s, this has %s)' % (tag, entry.get('version'))
            break
    return ''


def pin_collections(requirements):
    """Return (collections, report) with every Galaxy entry pinned to git.

    report is one line per collection, for the deploy log to show which
    versions this run will install.
    """
    if not isinstance(requirements, dict) or not isinstance(requirements.get('collections'), list):
        raise PinError('no collections list to pin')
    extra = sorted(str(key) for key in requirements if key != 'collections')
    if extra:
        raise PinError('top-level keys other than "collections" would be lost by the rewrite: %s' % ', '.join(extra))
    if not requirements['collections']:
        raise PinError('the collections list is empty')

    pinned = []
    report = []
    needed = []
    for entry in requirements['collections']:
        if not isinstance(entry, dict) or not entry.get('name'):
            raise PinError('a collections entry has no name: %r' % (entry,))
        name = entry['name']
        if entry.get('type') == 'git':
            pinned.append(entry)
            report.append('%s is already a git source, left alone%s' % (name, _image_difference(entry)))
            continue
        if name not in PINS:
            raise PinError('no git pin for collection "%s": add one to PINS, with a tag inside the bound '
                           'this file declares for it' % name)
        bound = entry.get('version')
        if not bound:
            raise PinError('collection "%s" declares no version bound' % name)
        repository, tag = PINS[name]
        if not satisfies(tag, bound):
            raise PinError('pinned %s %s is outside the bound "%s" this file declares' % (name, tag, bound))
        pinned.append({'name': repository, 'type': 'git', 'version': tag})
        report.append('%s %s from %s (bound %s)' % (name, tag, repository, bound))
        needed.extend(DEPENDENCIES.get(name, ()))

    have = set(repository_key(entry['name']) for entry in pinned)
    for name in needed:
        repository, tag = PINS[name]
        if repository_key(repository) in have:
            continue
        pinned.append({'name': repository, 'type': 'git', 'version': tag})
        have.add(repository_key(repository))
        report.append('%s %s from %s (dependency of another collection)' % (name, tag, repository))
    return pinned, report


def main():
    parser = argparse.ArgumentParser(
        description='Rewrite a Kolla-Ansible requirements file so that its collections install from git, '
                    'needing no Ansible Galaxy.')
    parser.add_argument('requirements', help='path to the requirements-core.yml of the tree being deployed')
    args = parser.parse_args()

    try:
        with open(args.requirements, 'r', encoding='utf-8') as f:
            requirements = yaml.safe_load(f)
        collections, report = pin_collections(requirements)
    except (OSError, yaml.YAMLError, PinError) as e:
        print('%s: %s' % (args.requirements, e), file=sys.stderr)
        return 1

    if collections != requirements['collections']:
        with open(args.requirements, 'w', encoding='utf-8') as f:
            f.write('---\n')
            yaml.safe_dump({'collections': collections}, f, default_flow_style=False, sort_keys=False)
    else:
        report.append('nothing to change, file left as it was')

    for line in report:
        print(line)
    return 0


if __name__ == '__main__':
    sys.exit(main())
