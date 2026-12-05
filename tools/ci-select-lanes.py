#!/usr/bin/env python3
"""Select the CI lanes to run for a workflow event.

The lanes live in a data file, not in the workflow, so that each kind of lane
(image build, install test, patch test) has exactly one job definition and a
lane is added or moved between tiers by editing data. The file is under
.github/ rather than etc/ because .github/ is outside the image hash: changing
which lanes run must not invalidate the images that were already built.

Each lane carries the tiers it runs in. A pull request runs the smoke tier,
the merge queue runs the merge tier, and the weekly schedule runs the weekly
tier, which holds every lane. A manual dispatch runs smoke unless it asks for
full, which means the merge tier, or weekly.

A pull request that bumps the source SHA of kolla or kolla-ansible (see
ci-detect-sha-bump.py) runs the bump tier's image builds and installs in place
of the smoke tier's, and the smoke tier's patch tests as before. The smoke
tier never builds the deploy images, so a SHA bump that breaks a deploy would
otherwise first be seen in the merge queue.

A build may carry "images", a kolla-build regexp narrowing what it builds; the
smoke tier's kerbside-only build does. It is passed through to the workflow
like any other field.

The output is one key=value per line, ready to append to $GITHUB_OUTPUT:
builds, installs and patch_tests are compact JSON of the form {"test": [...]}
(so jobs keep reading matrix.test.*), and run_builds, run_installs,
run_patch_tests and run_local_build say whether each kind of job should run.

Usage:
    ci-select-lanes.py --lanes .github/ci-lanes.json --event pull_request \
        --code-changed true [--sha-bumped true]
"""

import argparse
import json
import sys

EVENT_TIERS = {
    'pull_request': 'smoke',
    'merge_group': 'merge',
    'schedule': 'weekly',
}
DISPATCH_TIERS = {
    '': 'smoke',
    'smoke': 'smoke',
    'full': 'merge',
    'weekly': 'weekly',
}
LANE_KINDS = ('builds', 'installs', 'patch_tests')
INSTALL_BUILD_KEY = ('release', 'container_distro', 'container_distro_version')


class SelectionError(Exception):
    pass


def selected_tier(event, tier):
    if event == 'workflow_dispatch':
        if tier not in DISPATCH_TIERS:
            raise SelectionError('unknown tier %r, expected smoke, full, weekly or empty' % tier)
        return DISPATCH_TIERS[tier]
    if event not in EVENT_TIERS:
        raise SelectionError(
            'unknown event %r, expected pull_request, merge_group, schedule or workflow_dispatch' % event)
    return EVENT_TIERS[event]


def check_unique_names(lanes):
    for kind in LANE_KINDS:
        seen = set()
        for lane in lanes[kind]:
            if lane['name'] in seen:
                raise SelectionError('duplicate %s lane name %r' % (kind, lane['name']))
            seen.add(lane['name'])


def strip_tiers(lane):
    return {k: v for k, v in lane.items() if k != 'tiers'}


def select(lanes, event, tier, code_changed, sha_bumped=False):
    """Return the output as an ordered dict of key to string value."""
    chosen = selected_tier(event, tier)
    check_unique_names(lanes)

    # Image builds and installs are the lanes that cost a deploy, so only they
    # move up to the bump tier; the cheap patch tests stay on the smoke tier.
    # Only a pull request bumps: a dispatch or a queue entry already names its
    # tier.
    tiers_for = {kind: chosen for kind in LANE_KINDS}
    if sha_bumped and event == 'pull_request':
        tiers_for['builds'] = tiers_for['installs'] = 'bump'

    selected = {}
    for kind in LANE_KINDS:
        if code_changed:
            selected[kind] = [strip_tiers(lane) for lane in lanes[kind] if tiers_for[kind] in lane['tiers']]
        else:
            selected[kind] = []

    # The build result artifacts, and so the image tag an install reads, are
    # named by release and distro alone, so two selected builds of the same
    # pair would collide.
    built = set()
    for build in selected['builds']:
        key = tuple(build[k] for k in INSTALL_BUILD_KEY)
        if key in built:
            raise SelectionError(
                'more than one image build is selected for %s' % ', '.join(
                    '%s=%s' % pair for pair in zip(INSTALL_BUILD_KEY, key)))
        built.add(key)
    for install in selected['installs']:
        key = tuple(install[k] for k in INSTALL_BUILD_KEY)
        if key not in built:
            raise SelectionError(
                'install %r needs an image build for %s, but none is selected' % (
                    install['name'], ', '.join('%s=%s' % pair for pair in zip(INSTALL_BUILD_KEY, key))))

    output = {}
    for kind in LANE_KINDS:
        output[kind] = json.dumps({'test': selected[kind]}, separators=(',', ':'))
    for kind in LANE_KINDS:
        output['run_' + kind] = 'true' if selected[kind] else 'false'
    local_build = code_changed and chosen in lanes['local_build']['tiers']
    output['run_local_build'] = 'true' if local_build else 'false'
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description='Select the CI lanes to run for a workflow event.')
    parser.add_argument('--lanes', required=True, help='Path to the lanes JSON file')
    parser.add_argument('--event', required=True, help='pull_request, merge_group, schedule or workflow_dispatch')
    parser.add_argument('--tier', default='', help='smoke, full, weekly or empty; only read for workflow_dispatch')
    parser.add_argument('--sha-bumped', default='false', choices=['true', 'false'],
                        help='Whether the change bumps the source SHA of kolla or kolla-ansible; '
                             'only read for pull_request')
    parser.add_argument('--code-changed', required=True, choices=['true', 'false'],
                        help='Whether anything outside the docs-only paths changed')
    args = parser.parse_args(argv)

    try:
        with open(args.lanes) as f:
            lanes = json.load(f)
        output = select(lanes, args.event, args.tier, args.code_changed == 'true',
                        args.sha_bumped == 'true')
    except (SelectionError, OSError, ValueError, KeyError) as e:
        print('ERROR: %s' % (e if not isinstance(e, KeyError) else 'lanes file lacks %s' % e), file=sys.stderr)
        return 1

    for key, value in output.items():
        print('%s=%s' % (key, value))
    return 0


if __name__ == '__main__':
    sys.exit(main())
