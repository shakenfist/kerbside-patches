# Agents Guide

This document provides guidance for AI agents working on
the kerbside-patches codebase.

## Project Overview

Kerbside-patches maintains patches against OpenStack
components (Nova, Kolla, Kolla-Ansible) to enable native
SPICE console functionality. It also contains container image
build infrastructure for Kolla-Ansible deployments.

These patches are for proof-of-concept and development use. Debian is
the only tested container OS: RHEL and Rocky dropped SPICE support.
(Rocky is still a CI *runner* OS; it is the images that are Debian.)

## Where the documentation lives

| Question | Document |
|----------|----------|
| How is it put together? | [ARCHITECTURE.md](ARCHITECTURE.md) |
| In what order should I read the code? | [docs/reading-guide.md](docs/reading-guide.md) |
| How do I hand-edit a patch file? | [docs/patch-editing.md](docs/patch-editing.md) |
| How do I build patched container images? | [docs/building.md](docs/building.md) |
| What does each helper script do? | [docs/script-reference.md](docs/script-reference.md) |
| How is CI laid out, and how do I change a lane? | [docs/ci.md](docs/ci.md) |
| How does CI data collection work? | [docs/ci-data.md](docs/ci-data.md) |
| How do the Zuul and Tempest jobs run? | [docs/kolla-ansible-tempest-jobs.md](docs/kolla-ansible-tempest-jobs.md) |
| How do I iterate quickly on Kerbside? | [docs/kolla-devmode.md](docs/kolla-devmode.md) |
| How do I report a vulnerability? | [SECURITY.md](SECURITY.md) |
| How does security scanning work? | [docs/security-scanning.md](docs/security-scanning.md) |
| How do I query review.opendev.org? | [docs/gerrit-api.md](docs/gerrit-api.md) |
| How do I get changes landed upstream? | [docs/tactics.md](docs/tactics.md) |

[docs/index.md](docs/index.md) is the full index. New user-visible
documentation belongs in `docs/`; this file and `ARCHITECTURE.md` are a
summary and an index into it.

The Python that pre-commit lints (flake8, 120 columns) is whatever the
flake8 hook's `files` regex in `.pre-commit-config.yaml` names; add a
new tool there, with its unit tests as a hook of their own. The exception is a
verbatim fleet-template copy (`tools/source-size-ratchet.py`), which is
linted and tested in shakenfist/development, not here.

A source file (by extension: see the baselines section) crossing 1,500 lines, or growing more than 5% past its
entry, needs a hand edit to `tools/source-size-baseline`; a comment
block over 15 lines is exact, with no headroom, in
`tools/comment-block-baseline`. Make either edit in the same pull
request, with the reason in its description; the `source-size-ratchet`
hook fails otherwise. See
[docs/script-reference.md](docs/script-reference.md#the-source-size-baselines).

## Key Patterns

### Adding a New Patch

1. Create `_patches/patchNNN-description.patch`
2. Add it to the appropriate project's `ORDER` file
3. `.patch-message` is generated from the patch, not
   authored: edit the message inside the patch and
   regenerate with `tools/extract-commit-message`
4. Validate any `Depends-On` footer with
   `tools/check-depends-on.py`
5. Use `_build/get-next-patch-number.py` to find the next
   available number (checks both files and open PRs)
6. After editing a patch by hand, recount its `@@` headers with
   `tools/recount-patch.py --in-place` -- never by hand. A header
   that is too small makes git silently truncate the hunk rather
   than fail. Adding a `name:` to an Ansible task (ansible-lint's
   usual `name[missing]`) changes the count too.
7. Upstream patches credit an LLM with one
   `Assisted-By: <model> (<effort> effort)` line, never
   `Co-Authored-By:` (that is for people); pre-commit and
   `gerrit-pre-push-lint` enforce it.
8. When reviewers need context the message cannot carry, draft
   a Gerrit comment in `_patches/<patch stem>.md`; see
   [docs/patch-editing.md](docs/patch-editing.md#review-commentary).

A new series directory also needs an entry in `series.yaml`, the list
of series (status, and `after` for any series it must be pushed
after); the `check-series-index` hook fails without one. Scripts find
series with `tools/series.py list`, never `find`. A series whose
`ORDER` empties, because every patch of it merged upstream, is retired
with `tools/reap-empty-series.py --apply` -- never by deleting the
directory and hand-editing the index. See
[docs/patch-editing.md](docs/patch-editing.md#independent-patch-series).

A patch in `_patches/` can be listed by several `ORDER` files (one
per release). When only one release needs a change, copy the patch
rather than editing the shared one; see
[docs/patch-editing.md](docs/patch-editing.md#release-specific-copies)
for the naming convention.

### Modifying Build Pipeline

Build scripts live in `_build/`. Key files:

- `common.sh` -- shared functions and CLI argument parsing
- `build-containers.sh` -- orchestrates image builds and
  pushes via occystrap (proxy or sequential mode)
- `imagebuild.sh` -- runs kolla-build (supports `--push`
  and `--registry` for proxy mode)
- `imagearchive.sh` -- archives images with SBOMs
- `debsecan-report.sh` -- scans built images for known
  CVEs using debsecan (non-destructive, images unchanged)

In CI, `--use-proxy` starts an occystrap filtering proxy
on localhost:5050 before building. kolla-build pushes
images directly to the proxy, which filters and forwards
to the CI registry. If the proxy fails to start, the
build falls back to the sequential `occystrap process`
push loop.

### The Assembled Source Tree

`_build/assemble-source.sh` clones the upstream OpenStack
repos into `src/` and applies our patch stack to them. That
tree is generated output, not source: it is regenerated from
scratch on every build and is listed in `.gitignore`.

- Never edit `src/` to change patched behaviour, and never
  commit from it. Edits belong in `_patches/`; regenerate
  with `_build/test-apply.sh` to see them applied.
- Each subdirectory (`src/kolla`, `src/kolla-ansible`, ...)
  is a separate git repository with its own `.git`. The
  `git add -A .` and commit calls in
  `_build/apply-patches-and-test.sh` run inside those repos,
  so this repository's `.gitignore` does not affect them.
- Because `src/` is ignored, a finished build worktree can be
  torn down with a plain `git worktree remove`, with no
  `--force` needed.
- The `check-ansible-template-vars` pre-commit hook reads the
  assembled tree rather than the staged patch, because the
  templates only exist there. Without an assembled `src/` it
  passes with a notice, so it is not a gate on its own;
  `tools/check-kolla-ansible-lint.sh` runs the same check in
  CI, where the tree is always assembled.

### Working with Layer Data

Layer metadata is collected during CI builds via occystrap
inspect filters at three pipeline stages (as-built,
post-normalize, post-exclude). In proxy mode, all images
append to combined per-stage JSONL files. In sequential mode,
per-image per-stage JSONL files are produced. Data flows:

1. JSONL files written during push
2. Files packaged into `layers.tar.gz` tarball
3. CI uploads the tarball as a build artifact
4. `tools/collect-layer-data.py` merges the stages into one
   record per image and appends it to the time series file
   `data/layers/<build-name>/<image>.jsonl` via automated PR
5. `tools/summarize_layers.py` analyzes the time series
   (growth, reuse and stage-comparison reports)

### Modifying GitHub Actions Workflows

The main workflow is `.github/workflows/functional-tests.yml`.
It is large and has several jobs, described in
[docs/ci.md](docs/ci.md):

- `check_paths` -- path filter and lane selection
- `lint`, `assemble_source` -- pre-commit, and the patched source
- `build_images` -- builds container images (matrix strategy)
- `test_installs` -- deploys with kolla-ansible and runs tests
- `patch_tests`, `local_build` -- call `rebase-tests.yml` and
  `local-container-builds.yml`
- `collect_layer_data` -- aggregates layer data from builds, on merge groups
- `can_enqueue`, `can_merge` -- the gates a ruleset requires

Three conventions apply to it:

- Lanes live in `.github/ci-lanes.json`, not in the workflow.
- Never put `paths-ignore` or `paths` on its triggers; `check_paths`
  filters, so that the gates always report.
- A new VM job takes the merge-group concurrency key used by the
  existing jobs, and a called workflow's suffix must not repeat its
  caller's.
- A job a fork `pull_request` run can reach needs an entry in
  `.github/fork-exposure.json`; a job on `issue_comment`, `workflow_run`
  or `pull_request_target` needs a fork guard of its own. See
  [docs/ci.md](docs/ci.md#fork-pull-requests).
- Pull requests land through the merge queue. Automation must enqueue
  (`gh pr merge --auto`, `enqueuePullRequest`), never merge directly
  or pass `--admin`, because shakenfist-bot can bypass the queue.

The deploy steps (bootstrap, prechecks, pull, deploy,
install-clients, post-install) are shared with kerbside's
CI via the `shakenfist/actions/deploy-kolla-ansible` composite
action. Changes to the deploy flow should be made in that
action, not inlined in the workflow.

Every workflow needs a top-level `permissions:` block. Most of the
automation here authenticates as `DAILY_REBASE_TOKEN` rather than
`GITHUB_TOKEN`, so `contents: read` is usually the whole of it -- but
the block has to be there, and a new workflow without one fails the
fleet consistency audit.

If a job pushes a branch, its `actions/checkout` must take
`token: ${{ secrets.DAILY_REBASE_TOKEN }}`. Checkout persists whichever
token it used into `.git/config`, and that persisted credential is what
`git push` authenticates with -- setting `GITHUB_TOKEN` in the pushing
step's `env` only reaches `gh`, so with `contents: read` the push fails
as `github-actions[bot]` with a 403.

Never suppress a gitleaks finding for a credential that still
authorises something; rotate it first. For a false positive, add a
content regex to `.gitleaks.toml` rather than a path entry, because
patch files are rewritten wholesale on every upstream rebase. See
[docs/security-scanning.md](docs/security-scanning.md).

Other workflows:
- `rebase-tests.yml` -- reusable, called from
  `functional-tests.yml` as `Patch tests`: applies the patch
  stack and runs the test suites (`_build/test-apply.sh`) on
  debian-13 and rocky-9 VM runners
- `local-container-builds.yml` -- tests local builds work; called
  from `functional-tests.yml` as `Local build`, and dispatchable
- `daily-rebase-checks.yml` -- dispatch-only (the conductor's
  periodic tier); applies the patches to the latest upstream with
  Claude-assisted fixing, and opens a PR only when that changed a
  patch, an `ORDER` or `series.yaml`
- `sha-bump.yml` -- dispatch-only (the conductor's periodic tier);
  bumps the pinned upstream SHAs and opens a PR, or ends green with
  none if nothing moved. No patch is tested by it; the PR's own CI
  does that
- `ci-reporting.yml` -- on-demand refresh of the OpenDev CI
  reliability data in `data/ci-reporting/`. A workflow_dispatch
  dropdown picks the report; the report catalogue is in
  `tools/ci-report.sh` (described in `docs/ci-data.md`) and the
  shared scan/chart engine is `tools/count_ci_log_errors.py`.
  Incremental via committed per-report checkpoints so OpenDev is
  never re-scraped; uploads
  the refreshed data as a workflow artifact and proposes a
  data-update PR. The scan runs on a vm runner but the PR step
  runs on a static runner, because `gh` is only installed on
  static runners (same split as the layer data flow)
- `heal-data-prs.yml` -- runs on every push to develop and
  union-merges develop into any automated data PR that GitHub
  reports as conflicted. Data PRs append records to shared
  time-series files under `data/`, so concurrent PRs always
  conflict once one merges; the union of both sides' appended
  lines is always the correct resolution. The merge is verified
  append-only and well formed (`tools/verify-data-merge.py`)
  before being pushed (`tools/heal-data-prs.sh`)

**Runner types and constraints:**

- `vm` runners -- ephemeral VMs with full sudo access,
  provisioned on demand by the conductor (shakenfist/private-ci)
  per `runs-on` labels `[self-hosted, vm, <os>, <size>]`. OS
  labels are `debian-13` and `rocky-9` (`debian-12` images still
  exist but kolla-ansible master no longer supports bookworm, so
  new jobs should use `debian-13`); sizes are `s`, `m`, `xl`.
- `static` runners -- persistent machines without passwordless
  sudo for the CI user
- `claude-code` -- persistent runner with the Claude Code CLI,
  used by the automated fixers

All test jobs run directly on a `vm` runner of the OS under test
(there are no longer any bare-metal runners or nested Shakenfist
VMs). The runners have passwordless sudo, so privileged steps are
fine; `tools/ci-install-test-deps.sh` installs the apt-vs-dnf
dependencies and, on rocky-9, upgrades Python to 3.12 via
`tools/upgrade-python`.

Python CLI tooling (tox, yq, occystrap, clingwrap, ...) is never
installed into the system Python: pip cannot upgrade distro-owned
packages, so system installs break on every distro upgrade. Instead
`_build/setup-tools-venv.sh` maintains a shared venv at
`/srv/shakenfist/kerbside-patches-tools` and symlinks its console
scripts into `/usr/local/bin`. `_build/common.sh` (and the lint/test
entry points) activate that venv when it exists; the symlinks cover
everything else. Add new Python CLI tools via that helper, not pip.

### Documentation

- **Do not edit README.md directly.** Edit `README.md.tmpl`
  instead. The daily rebase and SHA bump workflows regenerate
  `README.md` from the template, replacing `%%date%%` with the
  current date. Direct edits to `README.md` will be lost during
  regeneration.
- Keep both files in sync when making manual changes.

## Testing

- **Patch application**: `./_build/test-apply.sh --skip-tests
  <project>`
- **Full test suite**: `./_build/test-apply.sh <project>`
- **Pre-commit**: `pre-commit run --all-files` (runs
  actionlint and shellcheck)
- **CI patch testing**: `./_build/test-patches-for-ci.sh`

## Common Tasks

- **Rebase patches on new upstream**: Use
  `_build/rebase-with-claude.sh --bump-shas`
- **Test a specific patch**: `_build/test-apply.sh
  --test-patch patchNNN <project>`
- **Check shared patch usage**: `_build/find-patch-usage.py
  _patches/patchNNN.patch`
- **Analyze layer optimization**: `tools/summarize_layers.py`
  (add `--report growth`, `--report reuse` or
  `--report stages` to narrow the output)
