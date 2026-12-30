# The deployer launcher

`kolla-ansible-launcher` runs Kolla-Ansible from a container image
instead of from a Python virtual environment on the deploy host. It
installs a `kolla-ansible` command, and the four password tools
`kolla-genpwd`, `kolla-mergepwd`, `kolla-readpwd` and
`kolla-writepwd`. Each runs the same command inside the deployer
image, as the invoking user, with the files it names mounted in.

This is a prototype. The design, and the record of how it was built
and measured, are in
[the containerised deployer plan](plans/containerised-deployer.md).
The source is in `deployer/launcher/`. It uses only the Python
standard library.

The two launcher CI entries in `functional-tests.yml`
(`master-h-debian13-c-debian13-aio-launcher` and
`master-h-rocky10-c-debian-13-aio-launcher`) vote: a workflow run fails
if either of them fails.

## Installing

Install it with pip into a virtualenv of its own:

```
python3 -m venv ~/launcher-venv
~/launcher-venv/bin/pip install deployer/launcher
```

The launcher and the real `kolla-ansible` package both install a
script called `kolla-ansible`. The launcher checks at every run, and
refuses to start if the `kolla-ansible` distribution is installed in
the same environment. Do not share one.

It needs docker or podman on the deploy host, and the user running it
must be able to use that engine. On a fresh host with neither,
`sudo kolla-ansible launcher install-engine` installs one (see
below). The launcher never logs in to a registry. If the image needs
credentials, run `docker login` (or `podman login`) as that user
first.

## deployer.conf

The launcher reads `deployer.conf` from the Kolla configuration
directory: `--configdir`, else `$KOLLA_CONFIG_PATH`, else `/etc/kolla`.
It cannot read `globals.yml`, so the image is named here and changes
when you decide it should. The file is INI, with one `[deployer]`
section:

```
[deployer]
image = registry.example.com/kolla/kolla-ansible@sha256:...
engine = docker
host_namespaces = true
mounts = /srv/github /srv/other
```

| Key | Meaning |
|-----|---------|
| `image` | Required. The deployer image. Should be a digest reference. A tag works, with a warning each run. |
| `engine` | `docker` or `podman`. Default: the first of the two on `PATH`. |
| `host_namespaces` | Default `true`. Runs the container with `--privileged --pid host`, which the deploy host needs for `nsenter`. |
| `mounts` | Absolute paths, separated by whitespace, to mount in addition to the rest. See below. |

Unknown keys are ignored with a warning.

## Pinning and showing

`kolla-ansible launcher pin <image:tag>` pulls the image and writes
its digest to the `image` key. The rest of the file, comments
included, is left alone, and the file is created if it is missing. An
image that only exists on this host has no registry digest. It is
pinned by its local image ID, with a warning that the ID means
nothing on another host.

`kolla-ansible launcher show` prints the launcher's version, the
fields it parsed from the file (path, image, engine, `host_namespaces`
and `mounts`), whether the image is pinned, the image's labels, and
its launcher protocol. It exits non-zero if the image speaks a
launcher protocol this launcher does not.

## Installing an engine

`kolla-ansible launcher install-engine` is for a deploy host that has
no container engine yet, such as a stock cloud image. If `docker` or
`podman` is already on `PATH`, it says which and does nothing.
Otherwise it needs root, reads `ID` and `ID_LIKE` from
`/etc/os-release`, and installs the distribution's own engine:

* On the Debian family (Debian, Ubuntu), `docker.io`, plus
  `docker-cli` where the distribution has split the client out
  (Debian 13 has, Debian 12 has not), with `apt-get` and
  `DEBIAN_FRONTEND=noninteractive`.
* On the Red Hat family (RHEL, Rocky, CentOS, Fedora), `podman` with
  `dnf`. These distributions do not ship Docker.

Any other distribution is refused: install docker or podman by hand.
It never replaces an existing engine. `bootstrap-servers` installs the
engine Kolla deploys with, and on Debian `docker-ce` replaces
`docker.io`. On Rocky, `docker-ce` installs beside podman, and the
deployer image is then pulled once by each.

Every run checks the image's `kolla_ansible_launcher_protocol` label
and refuses an image with no label or an unsupported value. The
label is how an old launcher and a new image notice that they no
longer fit.

## What it mounts

Everything is mounted at the same path inside the container as on the
host, so absolute paths in `globals.yml` and the inventory keep
working. The launcher does not parse the command line. It only looks
for the options whose values are paths, and passes the arguments on
unchanged.

* The current directory, which is also the working directory, so
  relative paths work.
* The configuration directory.
* Every path named by an option, such as `-i`, `-e @file`,
  `--passwords` or `--vault-password-file`.
* For a file, or a path that does not exist yet, its nearest existing
  parent directory, not the file alone. Ansible reads `group_vars/`
  and `host_vars/` from beside an inventory, and `@file` variable
  files often include their neighbours.
* The files named by five forwarded variables, in the same way:
  `ANSIBLE_CONFIG`, `ANSIBLE_INVENTORY` (a comma-separated list),
  `ANSIBLE_PRIVATE_KEY_FILE` and `ANSIBLE_VAULT_PASSWORD_FILE`
  read-only, and only if they exist, and `ANSIBLE_LOG_PATH`
  read-write, whether or not the log exists yet. A relative value is
  taken against the current directory, and a refusal names the
  variable. No other variable's value is mounted, so a file that some
  other `ANSIBLE_*` or `KOLLA_*` variable names must be in a mounted
  directory or in the `mounts` key.
* The user's `~/.ssh`, read-only, at its own path and also at
  `/var/lib/kolla-ansible/.ssh`, which is where OpenSSH looks.
* The SSH agent socket named by `SSH_AUTH_SOCK`. It is the socket
  itself, not its directory, which is often all of `/run/user/<uid>`.
* The paths in the `mounts` key.

Parents are deduplicated: a mount inside another read-write mount is
dropped.

The `mounts` key is for paths that only an inventory names, for
example the directory holding an `ansible_ssh_private_key_file`. The
launcher cannot see those on the command line. Each must exist.

### Protected directories

Mounting `/etc` over the image would replace the image's own `/etc`.
So `/`, `/etc`, `/var`, `/var/lib`, `/run` and `/opt` are never
mounted as directories. A single file directly in one of them, such as
a vault password in `/etc`, is mounted alone.

Nothing at all is mounted at or below `/usr`, `/bin`, `/sbin`, `/lib`
and its variants, `/boot`, `/dev`, `/proc`, `/sys`, `/var/lib/kolla`,
`/var/lib/kolla-ansible` or `/etc/kolla-ansible`, not even a single
file. `/etc/kolla-ansible` holds the image's `deployer.json` and
`manifest.json`; a host directory mounted over it would hide them, and
the deployer checks and digest pinning would silently not happen. So
a configuration directory, inventory, `-e @file` or `mounts` entry
kept there must move, for example to `/etc/kolla`, before the
launcher will run.

Any other path that needs a protected directory mounted is refused,
with a message saying to move it, for example:

```
kolla-ansible: error: refusing to mount /etc/kolla-ansible over the deployer image, which /etc/kolla-ansible/inventory needs; move it elsewhere
```

The current directory is silently not mounted if it is protected.

## The identity in the container

The container runs as your UID and GID, which the image does not
know, and OpenSSH refuses to run as a UID with no passwd entry. So
each run writes a `passwd` and a `group` file, with root and you, and
mounts them read-only over `/etc/passwd` and `/etc/group`. They go in
`$XDG_RUNTIME_DIR/kolla-ansible-launcher`, or
`~/.cache/kolla-ansible-launcher` if that is not usable. Your entry
comes from the host's user database, so LDAP and sssd users work.

The home directory in the entry is `/var/lib/kolla-ansible`, the
image's own `HOME`, and not your real one. Ansible expands `~` from
the passwd entry, and your real home is not writable in the
container. That is why `~/.ssh` is mounted at both places.

## What it forwards

* The environment variables `ANSIBLE_*`, `KOLLA_*` and
  `SSH_AUTH_SOCK`, by name. Only the five variables listed under
  [What it mounts](#what-it-mounts), and the agent socket, have the
  file they name mounted too.
* Not `ANSIBLE_COLLECTIONS_PATH` or `ANSIBLE_COLLECTIONS_PATHS`. The
  image sets its own, and a stale host value would hide the
  collections it carries.
* `--network host`, and `--privileged --pid host` unless
  `host_namespaces` is false.
* `-t` only when stdin is a terminal.
* With podman as a non-root user, `--userns=keep-id`, so files the
  run writes belong to you. That also keeps your supplementary groups.
* With docker, or podman as root, `--group-add <gid>` for each of your
  supplementary groups (sorted, without your primary group), so host
  `sudo` rules that name a group still match tasks run through
  `nsenter`.

The launcher then replaces itself with the engine, so the exit status
and signals are the container's. `bootstrap-servers` is the
exception, and is described below.

## Running on the deploy host itself

When the deploy host is the machine running the launcher, tasks reach
it through the `community.docker.nsenter` connection plugin rather
than SSH. The container enters the host's namespaces with
`nsenter --target=1`, using the file capabilities on the image's
`/usr/bin/nsenter`, and runs each command as your UID and groups.
This puts requirements on the image, the engine and the inventory.

The image and engine:

* `/usr/bin/nsenter` in the image must keep its file capabilities
  (`cap_sys_admin` among them). Check with
  `docker run --rm --entrypoint getcap <image> /usr/bin/nsenter`.
  `tools/check-deployer-launcher` does this in CI.
* An image pushed with a tool that drops file capabilities breaks
  every task with `Operation not permitted`. Push through occystrap
  0.4.17 or later (shakenfist/occystrap#151).
* The container needs `--privileged --pid host`, which is the
  `host_namespaces` default. Docker must not set `no-new-privileges`.

The inventory:

* **The deploy host must not be named `localhost`.** Kolla-Ansible
  runs some tasks with `delegate_to: localhost` and `connection:
  local`, among them keystone's fernet cron generator, using paths
  that exist only in the container. An inventory host named
  `localhost` replaces the implicit one, and the host's
  `ansible_connection` would send those tasks to the host, where
  they fail. Every use of `localhost` must stay in the container.
* `ansible_remote_tmp` must not start with a bare `~`. The plugin
  passes the container's `HOME` (`/var/lib/kolla-ansible`) to the
  host, so `~` expands to a path the host does not have. `~<user>` is
  expanded by the host's shell from the host's passwd database, so
  `~{{ lookup('pipe', 'id -un') }}/.ansible/tmp`, which both the
  upstream `all-in-one-deployer` inventory and CI's set, is the user's
  real home on the host. A fixed path under `/tmp` also works, but is
  shared between users and open to a symlink race.
* The plugin passes the container's whole environment (`PATH`,
  `HOME`, `KOLLA_*`) to commands on the host. Python interpreter
  discovery on the host therefore depends on the `PATH` of whatever
  ran Ansible.
* `bootstrap-servers` installs the Docker SDK into the Python that
  interpreter discovery finds on the host. Through the launcher it
  runs with the image's `PATH`, as the deploy does, so both find the
  same `/usr/bin/python3` and the interpreter does not need pinning.
  (A `bootstrap-servers` run from a venv on the host would find the
  venv's Python instead, and the deploy would then lack the SDK.)

## bootstrap-servers

`kolla-ansible bootstrap-servers` is the one subcommand that does not
run in a container. It installs the container engine Kolla deploys
with, and on Debian that removes the distribution's engine and every
container it runs, which would include the deployer. So the launcher
runs it from an unpacked copy of the image instead:

1. It pulls the image if need be, and checks its protocol label, as
   for any run.
2. It makes a fresh directory under `/var/lib/kolla-ansible-launcher/`
   (`bootstrap-<random>`, mode 0700), and unpacks the image's root
   filesystem into it with `<engine> create`, `<engine> export` piped
   into `tar -x -p --numeric-owner`, and `<engine> rm`. It prints how
   long that took and how much it wrote (`du -sx`). The image is
   about 1.7 GB, and the unpacked tree measured 1170 MiB in CI
   (*Bootstrapping the deploy host* in the containerised deployer
   plan).
3. In a private mount namespace (`unshare --mount --propagation
   private`), a helper bind-mounts the host's `/proc`, `/sys` and
   `/dev`, `/etc/resolv.conf` and `/etc/hosts` (read-only), and the
   same paths a container run would mount (see above), at the same
   paths. It then `chroot`s into the directory and runs the image's
   `kolla-ansible` with the original arguments.
4. When it exits, the launcher deletes the directory and exits with
   its status.

The unpack uses whichever engine is on `PATH`, docker first, or the
`engine` key of `deployer.conf`. On a fresh Rocky host that is the
podman `install-engine` installed. If `deployer.conf` names an engine
that is not installed yet, the run is refused, so leave the key out
until bootstrap has installed it.

The environment in the chroot is the image's own (`PATH` starts with
the image's venv), plus the variables a container run forwards and
`TERM`, with `HOME=/root`. There is no PID namespace and no
`dumb-init`: `kolla-ansible` is an ordinary process on the host,
running as root, and Ctrl-C reaches it directly.

**It needs root.** Unpacking with the image's ownership, mounting and
`chroot` all need it, so the launcher refuses to run
`bootstrap-servers` unless the effective UID is 0: run it with
`sudo`. That is a change from a venv install, where an operator runs
`bootstrap-servers` as their deploy user and Ansible's `become`
escalates each task. The launcher does not escalate on its own,
because that would hide the escalation from the operator. As root,
the targets are reached with root's `~/.ssh`, and with root's
`SSH_AUTH_SOCK` if `sudo` keeps one.

The unpacked directory is deleted after every run. There is no
cache, because `bootstrap-servers` is rare. The deletion never goes
through a mount:

* The mounts exist only in the helper's namespace, never in the
  launcher's.
* If anything is mounted under the directory in the launcher's
  namespace all the same, the launcher leaves the directory in place,
  with a warning naming it and the mount.
* The deletion does not follow symlinks, and stops, with the same
  warning, at any directory on a different device from the top.

A directory left this way, or by a launcher that was killed, stays in
`/var/lib/kolla-ansible-launcher/` until you delete it. The launcher
never deletes a run directory it did not create in the same run.

## Deployer checks

A deployer image packages one version of Kolla-Ansible and is built
with one set of service images. Kolla-Ansible checks the deployer
itself, before anything changes a host, so that the wrong one stops
early and clearly. The checks are in the Kolla-Ansible patch
`patch206` (`ansible/deployer-checks.yml`, with the rules in
`kolla_ansible/deployer_checks.py`), not in the launcher.

**When they run.** Only when `/etc/kolla-ansible/deployer.json`
exists, which is to say from a deployer image. A Kolla-Ansible
installed in a virtualenv does not check, because its release is
whatever `openstack_release` in `globals.yml` says, so it has nothing
reliable to compare. It still writes the record below. The checks run
once for every action that gathers facts, and in `post-deploy`,
`octavia-certificates`, `bifrost`, `mariadb-backup`, `mariadb-recovery`
and `rabbitmq-reset-state`. `destroy` is deliberately **not** checked:
it must work whatever the versions, because it is how a mistake is
cleaned up. In `post-deploy` and `octavia-certificates`, which act on
the deploy host only, just the configuration is checked.

**The configuration check.** The image records the tag and release it
was built with (`tag` and `openstack_release` in `deployer.json`, and
`kolla_tag` and `openstack_release` as image labels, which
`launcher show` prints). The run is refused if `openstack_tag` or
`openstack_release` differs. Only `openstack_tag` is checked: a
per-service `<service>_tag` override is not.

**The record.** Each successful `deploy`, `deploy-containers`,
`reconfigure`, `upgrade` and `migrate-container-engine` writes
`/etc/kolla/kolla-ansible-deployment.json` on every host it acted on
(the directory is `node_config_directory`). It is owned by
`config_owner_user`, mode 0600, so it passes the CI configuration
check (`tools/check-kolla-config.py`). It is written whatever `--tags`
were given, because a partial deploy still changed the host.

```
{
    "deployer_tag": "master-debian-trixie-956ffea5",
    "format_version": 1,
    "kolla_action": "reconfigure",
    "kolla_ansible_git_sha": "a5f569044ddc3a7ae20bfcb945932852b2f35a6e",
    "kolla_ansible_version": "23.1.0.dev18",
    "openstack_release": "master",
    "openstack_tag": "master-debian-trixie-956ffea5",
    "timestamp": "2026-10-11T13:49:02Z"
}
```

**The record check.** The deployer is compared with each target's
record. Releases compare as series (`2025.2` < `2026.1`), with
`master` above every series; Kolla-Ansible versions compare as PEP 440
versions. A host with no record is not checked.

* A deployer for an older release, or for the same release with an
  older Kolla-Ansible version, is refused for every action.
* A deployer for a newer release may run only `bootstrap-servers`,
  `pull`, `prechecks`, `gather-facts` and `upgrade`. Anything else
  is refused until the upgrade is done.
* `upgrade` may move to the next series, or from a `.1` series to the
  next `.1` (a SLURP upgrade). Anything further is refused. An
  upgrade to `master` is allowed, with a warning.

Every refusal says what the record says, what the deployer is, and
how to override it.

**Overriding.** `--override-deployer-checks`, an option of
`kolla-ansible` itself (so `kolla-ansible deploy -i inventory
--override-deployer-checks`), turns every refusal, of the
configuration check and of the record check, into a warning that says
what was overridden. Use it, for example, after an upgrade done by
hand outside these rules. It does not skip the checks, and nothing is
recorded about having used it.

`tools/check-deployer-guards` shows the checks in CI: it makes
`kolla-ansible gather-facts` pass, then refuse a mismatched tag, then
refuse a record claiming a Kolla-Ansible of 9999.0.0, then pass with
the override, and restores the record afterwards.

## The build manifest

A deployer image built by `_build/build-containers.sh` carries a
manifest of every image its build pushed, at
`/etc/kolla-ansible/manifest.json` (`kolla_image_manifest_path`), and
Kolla-Ansible pulls those images by digest instead of by tag. The
rules are in the Kolla-Ansible patches `patch208` (digest references
in `kolla_container`) and `patch209` (the manifest), and are described
in Kolla-Ansible's `doc/source/user/operating-kolla.rst`, which is
the source of truth for this section.

**What it is.** `format_version`, the build `tag`, and `images`, a map
from each image's repository within `docker_namespace` to its digest.
The key is kolla-build's name for the image plus any
`docker_image_name_prefix`, with no registry, so a manifest still
applies to images mirrored unchanged to another registry. It lists
every image the build pushed except the deployer itself, which cannot
name its own digest: 85 on Debian and Ubuntu and 81 on Rocky, about
8 KiB. Digests are read back from the registry after the push, not
taken from `kolla-build`, because the push filters rewrite each image.

**Where it lives.** After the push, `build-containers.sh` builds a
second image on top of the pushed deployer, with the manifest copied
in and a `kolla_build_manifest` label, and pushes it to
`kolla-ansible:<tag>`. So the deployer's tag moves, and a
`launcher pin` taken after the build records the digest of the
manifest-bearing image. Nothing in the launcher knows about the
manifest. The build artifact keeps a copy as
`archive/manifest-<tag>.json`.

**Digest or tag.** Every `<service>_image_full` is resolved by the
`kolla_image_full` lookup. It gives `<image>@<digest>` when the
manifest names the image **and** the service's tag is the manifest's
`tag`, and `<image>:<tag>` otherwise. So a per-service
`<service>_tag` override is used as written, as is an image outside
`docker_registry` and `docker_namespace` and an image the manifest
does not name (such as the versioned RabbitMQ image of a RabbitMQ
upgrade). Overriding `openstack_tag` alone changes every tag and so
makes every image fall back to its tag.

**Without a manifest.** A deployer image with no manifest, for
example one built locally and never pushed, warns once per action,
"This deployer image has no build manifest at *path*, so images will
be pulled by tag", and pulls everything by tag. A virtualenv install
has neither `deployer.json` nor a manifest and says nothing. To pull
by tag on purpose, set `kolla_image_manifest_path` to a path that
does not exist.

**It fails closed.** A manifest which cannot be read, or whose
`format_version` this Kolla-Ansible does not understand, is refused
by the deployer checks and by the lookup, and
`--override-deployer-checks` does not change that, because falling
back to tags is what the manifest exists to prevent. A manifest whose
`tag` differs from the deployer's is refused too, but that one the
override turns into a warning.

**Switching recreates every container once.** Moving a deployment
between tag and digest references changes each container's image
string, so every container, MariaDB and RabbitMQ included, is
recreated. Do it during an upgrade. A fresh deployment, as in CI, never
sees this. A second run of the same deployer recreates nothing, as far
as CI checks (the `common` and `cron` roles).

`tools/check-deployer-manifest` shows it in CI, on the launcher
entries: the pinned image has the label and a usable manifest, every
Kolla container runs `<name>@<digest>` with that digest from the
manifest, `deploy-containers --tags common,cron` leaves the container
IDs unchanged, and a nonexistent manifest path produces the warning
once. It passed on Docker's classic image store (Debian) and its
containerd store (Rocky).

## Bootstrap cost

The launcher takes `ansible-galaxy` and `kolla-ansible install-deps` out
of bootstrap, but the whole deploy step is not reliably shorter for
it. Over 26 pairs of launcher and venv entries in the same CI run,
created 2026-10-10 to 2026-10-13, the bootstrap sub-step took a median of 99s
(launcher) against 231s (venv) on a Debian 13 host, and 144s against
239s on Rocky 10; the venv's `install-deps` alone ranged from 42s to
493s. The "Deploy Kolla-Ansible" step as a whole took 1583s against
1866s on Debian and 1875s against 1841s on Rocky, and per-pair
differences ranged from -947s to +777s. The launcher's own costs are
small: about two seconds more per call before Ansible starts, and 18s
(Debian) to 27s (Rocky) to pull and unpack the deployer image. Of the 982 venv jobs since 2026-07-16, four hit a Galaxy failure
and one of them failed the job. Durations depend on the cluster's load
and are noisy.

Neither deploy lane depends on Galaxy. The venv lane clones the
collections from git on every deploy: `bootstrap-kolla-ansible` runs
`tools/pin-collections-to-git.py`, which rewrites every entry in Kolla-Ansible's
`requirements-core.yml` that is not already a git source to one, and treats an
entry with no pin as an error. The launcher's collections are baked into the
deployer image. The two lanes install the same versions for entries the tool
rewrites; an entry upstream already pinned to git keeps upstream's tag, which
can differ from the image's, and the tool reports when it does.

The pins are git tags, not commit SHAs: a deploy trusts the upstream
collection repositories not to move a tag, and a git install has no checksum
check. This replaced Galaxy, which was down with HTTP 503 from 2026-12-26,
and which served unpinned latest releases before the pins.

The numbers come from:

```
tools/measure-deployer-bootstrap timings --since 2026-10-10
tools/measure-deployer-bootstrap galaxy-failures --since 2026-07-16
```

Both need an authenticated `gh`; add `--cache-dir DIR` before the
subcommand to keep the downloaded logs. The method, the full tables and
what they do not show are in the Outcome of making the prototype entry
voting, in [the containerised deployer plan](plans/containerised-deployer.md).

## What it refuses

* A `kolla-ansible` distribution in the same environment.
* `kolla-ansible install-deps`. The collections are already in the
  image.
* `kolla-ansible bootstrap-servers` without root, and a mount point
  that the image reaches through a symlink.
* `launcher install-engine` without root, or on a distribution
  outside the Debian and Red Hat families, when there is no engine.
* A missing or unparsable `deployer.conf`, a missing `image`, an
  `engine` that is not docker or podman, or a relative path in
  `mounts`.
* An image with no, or an unsupported, protocol label.
* A path that needs a protected directory mounted, a path containing
  a colon, and two different paths that would land at one mount point.

Each error is one line on stderr, prefixed with the tool name, and
the exit status is 1. The exceptions are a mistake in the arguments to
`launcher` itself, which argparse reports with a usage line and exit
status 2 (as does `launcher` with no action, after printing its
help), and `bootstrap-servers` failing to run the image's
`kolla-ansible` inside the chroot, which exits with status 127.

The deployer checks above and the build manifest's refusals are
refusals too, but come from Kolla-Ansible, not from the launcher, and
are written to the output of the run.
