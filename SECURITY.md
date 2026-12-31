# Security policy

## Reporting a vulnerability

Please report security vulnerabilities privately, through GitHub's
private vulnerability reporting:

<https://github.com/shakenfist/kerbside-patches/security/advisories/new>

The same form is behind the **Report a vulnerability** button on the
repository's **Security** tab. Please do not report a vulnerability in
a public issue, pull request or discussion: those are visible to
everyone the moment they are posted.

A useful report says:

* which release, version or commit you found the problem in;
* what the problem is, and what an attacker could do with it;
* how to reproduce it, as precisely as you can;
* whether anyone else knows about it, and whether you intend to
  publish it yourself; and
* how you would like to be credited, if at all.

If you are not sure whether something is a security problem, report it
privately anyway. We would much rather close a private report than
find a vulnerability described in a public issue.

This policy covers the code in this repository. It does not cover
deployments of that code run by other people: a problem specific to
one of those belongs with whoever operates it.

## What happens next

Shaken Fist is a small project maintained by volunteers, so these are
best-effort commitments rather than guarantees. They are the ones we
work to:

* We will acknowledge your report within five business days.
* Within 14 days of the report we will tell you whether we consider it
  a vulnerability, and how severe we think it is.
* We will keep you informed while we work on a fix, and may ask you to
  help confirm that it works.
* We will develop the fix in private, then publish the fix, a release
  carrying it and a GitHub security advisory together. We request a
  CVE identifier through GitHub for each advisory we publish.
* We will credit you in the advisory, unless you ask us not to.

We follow coordinated disclosure, with a default embargo of 90 days
from the report. If a fix is ready sooner we will publish sooner. If a
fix needs longer, we will tell you before the 90 days are up and agree
a new date with you. If a vulnerability is being actively exploited,
or is already public, we may publish before the embargo ends, and will
tell you first.

If you have heard nothing after five business days, please open a
public issue saying that you have sent a private report and would like
someone to look at it. Say only that a report exists, not what it is
about.

Published advisories are listed at
<https://github.com/shakenfist/kerbside-patches/security/advisories>.

<!-- per-repository section: begin -->
## Supported versions

Nothing is released from this repository. It carries patches against
upstream OpenStack branches, and the patches it carries are the ones on
its default branch: there are no release series, and no older copy of a
patch is kept in support. A security fix lands on `develop`, and the
daily rebase carries it forward from there.

## Scope

In scope are the patches in this repository, the deployment
configuration they are applied with (`etc/`, `globals.yml`), and the
build, CI and helper tooling under `_build/` and `tools/`, plus the
`deployer/launcher/` program. See
[docs/security-scanning.md](docs/security-scanning.md) for what already
scans them.

A vulnerability in the upstream code a patch applies to -- Nova, Kolla,
Kolla-Ansible, Neutron, the clients -- belongs to that project, and
should go to the OpenStack vulnerability management team at
<https://security.openstack.org/> rather than here. Report it here if a
patch carried in this repository is what introduces it, in which case we
will coordinate with the project the patch is against.

Kerbside itself -- the SPICE proxy these patches exist to deploy -- is
in [shakenfist/kerbside](https://github.com/shakenfist/kerbside), and a
vulnerability in the proxy belongs there.
<!-- per-repository section: end -->
