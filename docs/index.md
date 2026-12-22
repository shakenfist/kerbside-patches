# Kerbside patches documentation

This repository maintains the patches against OpenStack (mostly Nova,
Kolla, and Kolla-Ansible) needed for native SPICE console support via
[Kerbside](https://github.com/shakenfist/kerbside), plus the tooling
that keeps those patches applying, builds patched container images,
and tracks the health of the pipelines involved.

## Contents

- [Reading guide](reading-guide.md) — an order to read the code in,
  and what to look at in each part, for somebody opening this
  repository for the first time.
- [Building patched container images](building.md) — host setup
  (Debian and Rocky), the assemble-source / buildall flow, deploying
  with Kolla-Ansible, and the debsecan vulnerability scan.
- [Script reference](script-reference.md) — every helper script in
  `_build/` and `tools/`, including the automated rebase and lint-fix
  tooling, Gerrit helpers, and pre-commit hooks.
- [Editing patch files by hand](patch-editing.md) — the anatomy of a
  hunk header, the `recount-patch.py` tool that keeps them correct, why
  a too-small count is more dangerous than a too-large one, and the
  `check-depends-on.py` validation of `Depends-On` footers.
- [Continuous integration](ci.md) — the two CI tiers and their lanes,
  the path filter, the lane file, the `Can enqueue` and `Can merge`
  gates, and the concurrency key every VM job takes.
- [CI data collection and reporting](ci-data.md) — the container layer
  data time series and the upstream OpenDev CI reliability reports.
- [Code review tracking](code-review.md) — which files are under
  review, why the scope is generated from `series.yaml` rather than
  written by hand, and how a review session runs.
- [Security scanning](security-scanning.md) — the gitleaks credential
  scan, CodeQL, the GitHub-side secret scanning settings, and how to
  accept a finding.
- [Kolla-Ansible Zuul and Tempest CI](kolla-ansible-tempest-jobs.md) —
  notes for adding Kerbside-enabled Zuul jobs to Kolla-Ansible.
- [Kerbside development mode](kolla-devmode.md) — rapid iteration on
  the kerbside proxy inside a deployed Kolla-Ansible environment.
- [Gerrit API notes](gerrit-api.md) — querying review.opendev.org over
  SSH and REST, with examples for batch-fetching reviews.
- [The deployer launcher](deployer-launcher.md) — a prototype that
  runs Kolla-Ansible from a container image: installing it,
  `deployer.conf`, what it mounts, and what it refuses.
- [The containerised deployer](containerised-deployer.md) — running
  Kolla-Ansible from a Kolla-built image: building it, the version
  safeguards and build manifest, what CI shows, and what did not work.
- [Scanning OpenStack services for unneeded imports](import-memory-scans.md)
  — finding packages a service loads but never uses, tracing the import
  that pulls them in, and costing them per process and per node.
- [Draft Launchpad bug for oslo.privsep memory](privsep-memory-bug-draft.md)
  — written but held until upstream is ready for it, with what to
  refresh before filing.
- [Plans](plans/index.md) — the planning documents for work in
  flight here and upstream, oldest first, with a one-line status for
  each.
- [Tactics](tactics.md) — advice for getting Kolla/Kolla-Ansible
  patches reviewed quickly, based on reviewer activity analysis.
