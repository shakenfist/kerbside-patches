# Kerbside Development Mode (devmode) for Kolla-Ansible

This document explains how to enable and use development mode for rapid
iteration on the kerbside proxy in a deployed Kolla-Ansible environment.

## What is Devmode?

Devmode is a Kolla-Ansible feature that bind-mounts source code from the host
into containers. This allows you to make code changes without rebuilding
container images - changes take effect after a container restart.

**Warning**: Devmode is intended for development only. Do not use in
production environments.

Devmode replaces the kerbside python code in a running container. To
bake a locally built `kerbside-proxy` wheel into the image instead, see
[Overriding the kerbside-proxy wheel](building.md#overriding-the-kerbside-proxy-wheel).

## How Devmode Works

When devmode is enabled for kerbside, the following volume mount is added to
kerbside containers:

```
/opt/stack/kerbside:/dev-mode/kerbside
```

The container's entrypoint script detects the presence of `/dev-mode/kerbside`
and installs the code from there instead of using the code baked into the
image.

## Enabling Devmode

### Option 1: Enable Globally (All Hosts)

Add to `/etc/kolla/globals.yml`:

```yaml
kerbside_dev_mode: true
```

**Important**: This affects all hosts running kerbside containers. Every such
host needs the kerbside source code at `/opt/stack/kerbside`. The deploy clones
it there when it is absent (see [Source checkout](#source-checkout)), so the
containers only fail to start if that clone fails.

### Option 2: Enable for a Single Host (Recommended for Development)

To enable devmode on just one host, use host-specific variables in your
inventory file:

```ini
[kerbside:children]
control

[control]
node1
node2
node3 kerbside_dev_mode=true
```

Or create a `host_vars/<hostname>.yml` file:

```yaml
# host_vars/node3.yml
kerbside_dev_mode: true
```

This way only the specified host gets devmode enabled, and only that host
gets the source code cloned.

## Source checkout

With devmode on, the kerbside role's `clone.yml` clones
`kerbside_git_repository` (default `https://github.com/shakenfist/kerbside`)
at `kerbside_source_version` (default `develop`) into
`{{ kolla_dev_repos_directory }}/kerbside`. An existing checkout is left as
it is unless `kolla_dev_repos_pull` is true, which also sets
`kerbside_dev_repos_pull`. Then the git module tries to move it onto
`kerbside_source_version`, and it fails the deploy rather than discard local
edits, so a working copy with uncommitted changes in `/opt/stack/kerbside`
stops a deploy that pulls. Leave `kolla_dev_repos_pull` false on a host where
you are editing kerbside, or commit or stash first.

The automatic clone runs as root, so the checkout is not writable by you. On a
host where you will edit kerbside, clone it by hand first as your own user, or
`chown -R $USER:$USER /opt/stack/kerbside` afterwards.

## Development Workflow

### Initial Setup

1. **Enable devmode** using one of the methods above. The deploy clones
   kerbside into `/opt/stack/kerbside` on each host that lacks it.

2. **Clone it yourself first** only if you want a different remote or branch
   than the default: create `/opt/stack` owned by your user and
   `git clone` your fork into `/opt/stack/kerbside` before deploying.

3. **Deploy** (or reconfigure) with Kolla-Ansible:

   ```bash
   kolla-ansible -i inventory deploy
   # or for just kerbside:
   kolla-ansible -i inventory reconfigure --tags kerbside
   ```

### Iterating on Code Changes

1. **Edit code** in `/opt/stack/kerbside` on the host.

2. **Restart the container** to pick up changes:

   ```bash
   docker restart kerbside_proxy
   # or
   docker restart kerbside_api
   ```

   The container will reinstall the package from the mounted source on
   startup.

3. **Check logs** if needed:

   ```bash
   docker logs -f kerbside_proxy
   ```

### Debugging with remote_pdb

For interactive debugging, you can use `remote_pdb`:

1. **Install remote_pdb** in the container:

   ```bash
   docker exec -it -u root kerbside_proxy pip install remote_pdb
   ```

2. **Add a breakpoint** in your code:

   ```python
   from remote_pdb import RemotePdb
   RemotePdb('127.0.0.1', 4444).set_trace()
   ```

3. **Connect** when the breakpoint is hit:

   ```bash
   socat readline tcp:127.0.0.1:4444
   ```

## Key Paths

| Location | Purpose |
|----------|---------|
| `/opt/stack/kerbside/` | Host source directory (where you edit code) |
| `/dev-mode/kerbside` | Mount point inside the container |
| `/etc/kolla/globals.yml` | Global Kolla-Ansible configuration |

## Configuration Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `kolla_dev_mode` | `false` | Enable devmode globally for all services |
| `kerbside_dev_mode` | `{{ kolla_dev_mode }}` | Enable devmode for kerbside specifically |
| `kolla_dev_repos_directory` | `/opt/stack/` | Host directory where source is expected |

## Common Issues

### Container fails to start with devmode enabled

Ensure the source directory exists on the host:

```bash
ls -la /opt/stack/kerbside
```

If it doesn't exist, the deploy's clone failed: check its output, or clone the repository
by hand as described in the setup steps above.

### Changes not taking effect

- Ensure you restarted the container after making changes.
- Check that the volume mount is present:

  ```bash
  docker inspect kerbside_proxy | grep -A5 Mounts
  ```

- Verify devmode is enabled in the container's configuration:

  ```bash
  grep dev-mode /etc/kolla/kerbside-proxy/config.json
  ```

### Devmode enabled on wrong hosts

If you enabled devmode globally but only have source on one host, either:

- Clone the source to all affected hosts, or
- Switch to per-host configuration as described in Option 2 above.
