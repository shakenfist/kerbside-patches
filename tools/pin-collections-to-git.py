#!/usr/bin/env python3
"""Rewrite a Kolla-Ansible requirements file to install collections from git.

"kolla-ansible install-deps" installs the collections requirements-core.yml
names. This tool rewrites every entry that is not already a git source to one,
using the tags patch199 vendors into the deployer image, so the two deploy lanes
install the same versions and neither depends on Ansible Galaxy. An entry with
no pin here is an error, as is any entry type this tool cannot map to a pin,
and it stops the bootstrap here rather than in an ansible-galaxy call half an
hour into the deploy. Entries that already use git are left alone whatever tag
they carry, and the report says when that differs from the image's; a git entry
with no version is an error, as it would clone the default branch.

tools/bootstrap-kolla-ansible runs it against the assembled tree before
"pip install -e": install-deps reads the copy of the file installed under the
virtualenv's share directory, and that copy is made at install time. The rewrite
is in place and idempotent.

Every pin written is checked against the bound the requirements file itself
declares.

PyYAML is imported rather than avoided, as tools/check-kolla-config.py
avoids it, because install-deps reads this same file with PyYAML moments
after this runs.

Usage:
    ./pin-collections-to-git.py src/kolla-ansible/requirements-core.yml
"""

import argparse
import operator
import os
import sys

import yaml

# Pins are tags, not commit SHAs: the deploy trusts the upstream collection
# repositories not to move a tag (docs/deployer-launcher.md).
# community.general is deliberately one major behind its "<14" bound, matching
# the pin kolla-toolbox already carries.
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


def _dependencies_of(entry):
    """Return the dependencies of a git entry that is one of the pinned collections."""
    for name, (repository, _) in PINS.items():
        if repository_key(repository) == repository_key(entry['name']):
            return DEPENDENCIES.get(name, ())
    return ()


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
        if not isinstance(entry, dict) or not isinstance(entry.get('name'), str) or not entry['name']:
            raise PinError('a collections entry has no name: %r' % (entry,))
        name = entry['name']
        if entry.get('type') == 'git':
            if not entry.get('version'):
                raise PinError('git collection "%s" declares no version, so it would track the default branch' % name)
            pinned.append(entry)
            needed.extend(_dependencies_of(entry))
            report.append('%s is already a git source, left alone%s' % (name, _image_difference(entry)))
            continue
        if name not in PINS:
            raise PinError('no git pin for collection "%s": add one to PINS, with a tag inside the bound '
                           'this file declares for it, and vendor it as a kolla-ansible-plugin-* source in '
                           '_patches/patch199-kolla-ansible-deployer-image.patch (sources.yaml, '
                           'kolla_build_sources and the zuul.d/base.yaml override-checkout)' % name)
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
        if name not in PINS:
            raise PinError('dependency "%s" has no entry in PINS' % name)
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

    temporary = args.requirements + '.tmp'
    try:
        with open(args.requirements, 'r', encoding='utf-8') as f:
            requirements = yaml.safe_load(f)
        collections, report = pin_collections(requirements)
        if collections != requirements['collections']:
            text = '---\n' + yaml.safe_dump({'collections': collections}, default_flow_style=False, sort_keys=False)
            with open(temporary, 'w', encoding='utf-8') as f:
                f.write(text)
            os.replace(temporary, args.requirements)
        else:
            report.append('nothing to change, file left as it was')
    except (OSError, yaml.YAMLError, PinError) as e:
        if os.path.exists(temporary):
            os.unlink(temporary)
        print('%s: %s' % (args.requirements, e), file=sys.stderr)
        return 1

    for line in report:
        print(line)
    return 0


if __name__ == '__main__':
    sys.exit(main())
