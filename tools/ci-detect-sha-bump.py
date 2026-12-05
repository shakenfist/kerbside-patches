#!/usr/bin/env python3
"""Say whether a change bumps the source SHA of the deployment tooling.

Every project directory has a config.yaml naming the upstream repo it patches
and the SHA it is rebased onto. A daily rebase moves those SHAs, and that is
the change which can break a deploy without touching a single patch: an
upstream commit can remove something a carried patch depends on. The smoke
tier builds nothing a deploy needs, so such a change would otherwise first be
exercised in the merge queue. functional-tests.yml runs this on pull requests
and passes the verdict to ci-select-lanes.py.

A project counts when its config.yaml's repo is openstack/kolla,
openstack/kolla-ansible or openstack/ansible-collection-kolla, so the
kolla-kerbside, kolla-deployer and similar series are covered along with the
main ones. Those three are the trees which make up the deployment tooling
itself: _build/calculate-container-hash.sh hashes all of them into the image
tag, and patch199 installs the collection into the deployer image. The
service trees (neutron, keystone, the oslo libraries) are deliberately not
watched; they are exercised by the builds the smoke tier already runs. A
project that did not exist at the base counts as bumped.

The output is a single sha_bumped=true|false line, ready to append to
$GITHUB_OUTPUT, and the projects that bumped are listed on stderr.

Usage:
    ci-detect-sha-bump.py --base <commit> [--root .]

The base commit must be present in the repository (git fetch it first).
"""

import argparse
import glob
import os
import re
import subprocess
import sys

WATCHED_REPOS = ('kolla', 'kolla-ansible', 'ansible-collection-kolla')
KEY_VALUE = re.compile(r'^([A-Za-z_]+):\s*(\S*)\s*$')


class DetectError(Exception):
    pass


def parse_config(text):
    """Return the top-level scalar keys of a project config.yaml.

    The sibling config.yaml readers (tools/series.py and friends) use PyYAML,
    but this one is deliberately stdlib-only: check_paths runs it with the
    runner's bare python3, with no venv to install a dependency into. The
    keys read here are flat scalars, and a line this regexp cannot match is
    dropped, so losing source_sha raises DetectError rather than quietly
    reporting no bump. Do not "fix" this to yaml.safe_load without giving
    the workflow step somewhere to install PyYAML from.
    """
    values = {}
    for line in text.splitlines():
        m = KEY_VALUE.match(line)
        if m:
            values[m.group(1)] = m.group(2).strip('\'"')
    return values


def watched(config):
    repo = config.get('repo', '').rstrip('/')
    if repo.endswith('.git'):
        repo = repo[:-len('.git')]
    return '/openstack/' in repo and repo.rsplit('/', 1)[-1] in WATCHED_REPOS


def base_config(root, base, path):
    """Return the text of path at the base commit, or None if it did not exist there.

    Absence is decided by an exit code rather than by matching git's "does not
    exist" message, because that message is translated: under a non-C locale a
    new project directory would raise DetectError, failing check_paths and
    therefore both merge gates. rev-parse --verify --quiet is silent and exits
    1 for a path missing at the base, and git cat-file -e is not a substitute
    (it still prints a fatal for a path which exists on disk but not in the
    revision). Anything which fails after that really is an error.
    """
    rel = os.path.relpath(path, root)
    spec = '%s:%s' % (base, rel)
    present = subprocess.run(['git', '-C', root, 'rev-parse', '--verify', '--quiet', spec],
                             capture_output=True, text=True)
    if present.returncode != 0:
        return None
    r = subprocess.run(['git', '-C', root, 'show', spec], capture_output=True, text=True)
    if r.returncode != 0:
        raise DetectError('git show %s failed: %s' % (spec, r.stderr.strip()))
    return r.stdout


def check_base(root, base):
    r = subprocess.run(['git', '-C', root, 'rev-parse', '--verify', '--quiet', base + '^{commit}'],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise DetectError('base %s is not a commit in this repository; fetch it first' % base)


def bumped_projects(root, base):
    check_base(root, base)
    bumped = []
    for path in sorted(glob.glob(os.path.join(root, '*', 'config.yaml'))):
        with open(path) as f:
            config = parse_config(f.read())
        if not watched(config):
            continue
        if 'source_sha' not in config:
            raise DetectError('%s has no source_sha' % path)
        old = base_config(root, base, path)
        if old is None or parse_config(old).get('source_sha') != config['source_sha']:
            bumped.append(os.path.basename(os.path.dirname(path)))
    return bumped


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Say whether a change bumps a kolla, kolla-ansible or ansible-collection-kolla SHA.')
    parser.add_argument('--base', required=True, help='The commit to compare against')
    parser.add_argument('--root', default='.', help='The repository root')
    args = parser.parse_args(argv)

    try:
        bumped = bumped_projects(args.root, args.base)
    except (DetectError, OSError) as e:
        print('ERROR: %s' % e, file=sys.stderr)
        return 1

    for name in bumped:
        print('source_sha bumped in %s' % name, file=sys.stderr)
    print('sha_bumped=%s' % ('true' if bumped else 'false'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
