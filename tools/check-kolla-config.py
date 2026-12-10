#!/usr/bin/env python3
"""Check the permissions and ownership of the configuration Kolla-Ansible wrote.

This is the check upstream's tests/check-config.sh made, which Kolla-Ansible
replaced with the kolla-ansible-check Zuul role. Running that role needs
Zuul's playbooks and an Ansible on the target, and the launcher entries have
no Ansible outside the deployer container, so this runs the same check in
plain Python instead. The settings and the exclusions are read from the role's
defaults in the Kolla-Ansible tree being tested, so carried patches to them
(patch201 adds deployer.conf) and upstream's later changes apply here too.

Directories must be mode 770 and files 600, 660 or 770, all owned by the
configured user and group. Run it on the target as root, because the
directories are root's and mode 770:

    sudo python3 tools/check-kolla-config.py \\
        --defaults src/kolla-ansible/roles/kolla-ansible-check/defaults/main.yml

It uses only the standard library, since the target may have no PyYAML, and
so reads the defaults with a parser for just the shapes that file uses. A
setting it cannot find is an error rather than a default, so a reshaped file
fails the check instead of quietly checking less.
"""

import argparse
import grp
import os
import pwd
import re
import stat
import sys

PATH_PLACEHOLDER = re.compile(r'\{\{\s*kolla_ansible_check_config_path\s*\}\}')
SCALARS = ('kolla_ansible_check_config_path', 'kolla_ansible_check_config_owner_user',
           'kolla_ansible_check_config_owner_group')
LISTS = ('kolla_ansible_check_config_exclude_regexes', 'kolla_ansible_check_config_exclude_names')


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        return value[1:-1]
    return value


def parse_defaults(text, path=None):
    """Return the scalars and lists in SCALARS and LISTS from a role defaults file.

    A path overrides the configuration directory the file names.
    """
    settings = {}
    current = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#') or line == '---':
            continue
        if not line[0].isspace():
            key, _, value = line.partition(':')
            current = None
            if key in SCALARS:
                settings[key] = _unquote(value)
            elif key in LISTS and not value.strip():
                current = settings.setdefault(key, [])
            continue
        if current is not None and line.lstrip().startswith('- '):
            current.append(_unquote(line.lstrip()[2:]))

    missing = [k for k in SCALARS + LISTS if not settings.get(k)]
    if missing:
        raise ValueError('role defaults have no %s' % ', '.join(missing))

    if path:
        settings['kolla_ansible_check_config_path'] = path
    path = settings['kolla_ansible_check_config_path']
    for key in LISTS:
        settings[key] = [PATH_PLACEHOLDER.sub(path, v) for v in settings[key]]
        if any('{{' in v for v in settings[key]):
            raise ValueError('%s uses a variable this check cannot expand' % key)
    return settings


def _owner(st):
    try:
        user = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        user = str(st.st_uid)
    try:
        group = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        group = str(st.st_gid)
    return '%s:%s' % (user, group)


def check(settings):
    """Return a list of error strings, mirroring the role's tasks/config.yml."""
    root = settings['kolla_ansible_check_config_path']
    if not os.path.isdir(root):
        return ['%s does not exist' % root]

    # The role tests each path with Ansible's match, which is re.match, against
    # these two alternations.
    exclude_path = re.compile('^(' + '|'.join(settings['kolla_ansible_check_config_exclude_regexes']) + ')$')
    exclude_name = re.compile(
        '.*/(' + '|'.join(re.escape(n) for n in settings['kolla_ansible_check_config_exclude_names']) + ')$')
    expected_owner = '%s:%s' % (settings['kolla_ansible_check_config_owner_user'],
                                settings['kolla_ansible_check_config_owner_group'])

    errors = []
    paths = []
    for dirpath, dirnames, filenames in os.walk(root):
        paths.extend(os.path.join(dirpath, n) for n in dirnames + filenames)

    for path in sorted(paths):
        if exclude_path.match(path) or exclude_name.match(path):
            continue
        st = os.lstat(path)
        mode = '%o' % stat.S_IMODE(st.st_mode)
        if stat.S_ISDIR(st.st_mode):
            if mode != '770':
                errors.append('Unexpected permissions on directory %s. Got %s, expected 770' % (path, mode))
        elif mode not in ('600', '660', '770'):
            errors.append('Unexpected permissions on file %s. Got %s, expected 600, 660 or 770' % (path, mode))
        owner = _owner(st)
        if owner != expected_owner:
            errors.append('Unexpected ownership on %s. Got %s, expected %s' % (path, owner, expected_owner))
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--defaults', required=True,
                        help='the kolla-ansible-check role defaults file, roles/kolla-ansible-check/defaults/main.yml')
    parser.add_argument('--path', help='check this directory instead of the one the defaults name')
    args = parser.parse_args(argv)

    try:
        with open(args.defaults) as f:
            settings = parse_defaults(f.read(), args.path)
    except (OSError, ValueError) as e:
        print('ERROR: cannot read %s: %s' % (args.defaults, e))
        return 2
    errors = check(settings)
    for error in errors:
        print('ERROR: %s' % error)
    if errors:
        return 1
    print('Configuration under %s has the expected permissions and ownership.'
          % settings['kolla_ansible_check_config_path'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
