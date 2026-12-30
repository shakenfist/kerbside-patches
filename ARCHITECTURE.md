# Architecture

Kerbside-patches is a patch management and container build
system for OpenStack components. It maintains patches that
enable native SPICE console support and builds Kolla
container images with those patches applied.

This document is the map. Building the images is
[docs/building.md](docs/building.md), the helper scripts are
catalogued in [docs/script-reference.md](docs/script-reference.md), the
CI data pipeline is [docs/ci-data.md](docs/ci-data.md), and
[docs/index.md](docs/index.md) indexes the rest.

## Directory Structure

```
kerbside-patches/
    .github/
        workflows/
            functional-tests.yml  # CI: the one gated workflow
            daily-rebase-checks.yml  # Dispatch-only upstream rebase check
            sha-bump.yml  # Dispatch-only upstream SHA bump
            local-container-builds.yml  # Local build (reusable)
            rebase-tests.yml  # Patch tests (reusable)
            heal-data-prs.yml  # Auto-resolve conflicted data PRs
    _build/                  # Build and CI scripts
        common.sh            # Shared functions and CLI parsing
        assemble-source.sh   # Clone repos, apply patches
        build-containers.sh  # Build + push images via occystrap
        imagebuild.sh        # Run kolla-build
        imagearchive.sh      # Archive images with SBOMs
        debsecan-report.sh   # Vulnerability scan with debsecan
        test-apply.sh        # Test patch application
        test-patches-for-ci.sh  # CI-friendly patch testing
        rebase-with-claude.sh   # Automated rebase with Claude
        bump-source-shas.sh    # Update upstream SHAs
    _patches/                # All patch files (shared pool)
        patchNNN-desc.patch  # Patch files
        patchNNN-desc.patch-message  # Optional commit messages
    data/                    # Per-image layer time series from CI
    deployer/
        launcher/            # kolla-ansible-launcher (Python, prototype)
    docs/                    # Additional documentation
    tools/                   # Utility scripts
        summarize_layers.py  # Layer data analysis
        write-build-manifest  # Image digests, build marker
        gerrit-pre-push-lint  # Gerrit pre-push linter
    ansible-collection-kolla/ # Kolla collection pin (no patches)
    kolla-deployer/          # Deployer patches on pristine Kolla (Gerrit topic containerised-deployer)
    kolla-ansible-deployer/  # Deployer patches on pristine Kolla-Ansible (same topic)
    kolla/                   # Kolla master patches
    kolla-2025.1/            # Kolla epoxy patches
    kolla-2025.2/            # Kolla flamingo patches
    kolla-ansible/           # Kolla-Ansible master patches
    kolla-ansible-2025.1/    # Kolla-Ansible epoxy patches
    kolla-ansible-2025.2/    # Kolla-Ansible flamingo patches
    nova-2025.1/             # Nova epoxy patches
    globals.yml              # Kolla-Ansible deployment config
    README.md.tmpl           # README template (edit this)
    README.md                # Generated README (do not edit)
```

## The Deployer Launcher

This repository now holds one program alongside its patches:
`deployer/launcher/`, a standard-library Python tool that runs
Kolla-Ansible from a container image. It is here because there is no
upstream file to patch, and it changes on nearly every commit while
young, so carried as a patch every edit would be a regenerated patch.
A repository of its own would take on the fleet's release machinery
before the launcher has proved itself. Whether it moves upstream is
still open: the
[containerised deployer plan](docs/plans/containerised-deployer.md)
ends with an upstream proposal. See
[docs/deployer-launcher.md](docs/deployer-launcher.md).

## Patch System

### Project Directories

`series.yaml` at the root is the list of series: each project's series,
with a status and the series each must be pushed after.

Each `<project>[-<version>]/` directory contains:

- `config.yaml` -- repo URL, branch, source SHA, release
  name, dependencies, and the Gerrit and rebase settings
  an independent series needs (see
  [docs/patch-editing.md](docs/patch-editing.md#independent-patch-series))
- `ORDER` -- ordered list of patches to apply from
  `_patches/`
- `FORCE` (optional) -- forces inclusion even with no
  patches

### Patch Application Flow

```
config.yaml (repo + SHA)
    |
    v
git clone + checkout SHA
    |
    v
ORDER file (list of patches)
    |
    v
git apply each patch in order
    |
    v
optionally run test suites
```

### Shared Patches

Patches in `_patches/` can be referenced by multiple ORDER
files across releases. When a patch needs release-specific
changes, a copy is created with a release codename in the
filename.

## Container Build Pipeline

### Build Flow

The build pipeline supports two modes for pushing images to
the CI registry:

**Proxy mode** (`--use-proxy`, default in CI):

```
assemble-source.sh (clone + patch)
    |
    v
build-containers.sh starts occystrap proxy (background)
    |
    v
tools/write-build-manifest build-state <tag>
    kolla-build-complete:<tag> for this selection -> skip build
    |
    v
imagebuild.sh (kolla-build --push --registry 127.0.0.1:5050)
    images pushed to proxy as they finish building
    |
    v
occystrap proxy filters + forwards to CI registry:
    inspect (as-built)
        -> normalize-timestamps
    inspect (post-normalize)
        -> exclude .git
    inspect (post-exclude)
        -> registry push
    |
    v
build-containers.sh stops proxy (SIGTERM, graceful drain)
```

Build and push overlap: kolla-build pushes each image to the
local proxy as it finishes, and the proxy filters and forwards
to the CI registry concurrently. The proxy's layer cache
provides cross-image deduplication. A proxy that dies during the
build -- in practice to the OOM killer -- fails it at the next
check with a message auto-retry recognises (see
[docs/ci.md](docs/ci.md#automatic-retries)).

When using the proxy, kolla-build's `--namespace` is set to
the CI registry project path (`openstack/kolla-images`) so
that images land at the correct path in the downstream
registry.

**Sequential mode** (fallback):

```
assemble-source.sh (clone + patch)
    |
    v
imagebuild.sh (kolla-build, push=false)
    |
    v
build-containers.sh pushes each image via occystrap process:
    inspect (as-built)
        -> normalize-timestamps
    inspect (post-normalize)
        -> exclude .git
    inspect (post-exclude)
        -> registry push
```

**Build manifest** (both modes, once every push has landed):

```
tools/write-build-manifest deployer-state <tag>
    kolla-ansible:<tag> missing or already labelled -> stop
    |
    v
tools/write-build-manifest write <tag> manifest.json --images-file archive/images-<tag>
    archive/images-<tag>: image names kolla-build built
    registry: HEAD /v2/<repo>/manifests/<tag> -> digest
    |
    v
docker build FROM kolla-ansible@<digest>
    + /etc/kolla-ansible/manifest.json
    + LABEL kolla_build_manifest="1"
    |
    v
occystrap process -> kolla-ansible:<tag> (same filters)
```

**Build marker** (once the manifest and the debsecan scan pass):

```
tools/write-build-manifest write <tag> ... (every built image landed?)
    |
    v
docker build FROM scratch + manifest.json
    + LABEL kolla_build_complete, kolla_build_selection,
            kolla_build_images
    |
    v
occystrap process -> kolla-build-complete:<tag>
```

The marker is what the skip check at the start of the next run
with the same tag reads. It is pushed last, so a build that
failed part way is never skipped, and it does not depend on the
deployer image. See
[docs/building.md](docs/building.md#skipping-a-tag-that-is-already-built).

The digests are read back from the registry rather than taken
from kolla-build, because the push filters rewrite every
image. The manifest image takes the deployer's tag, so a
deployer pinned by tag or digest pins every image of its build. The
design, and the alternatives it rejected, are in
[docs/plans/containerised-deployer.md](docs/plans/containerised-deployer.md).

### Layer Data Collection

Layer metadata is collected during image pushes by occystrap
inspect filters at three pipeline stages: as-built,
post-normalize and post-exclude. In proxy mode all images
append to combined per-stage JSONL files (each line records
which image it describes). In sequential mode per-image
per-stage files are produced.

Data flow:
1. JSONL files written during push
2. Files are tarred into `layers.tar.gz`
3. CI uploads as build artifact
4. `collect_layer_data` job runs `tools/collect-layer-data.py`
   for each matrix build, which merges the three stages into
   one record per image
5. Each record is appended to the per-image time series file
   `data/layers/<build-name>/<image>.jsonl` and committed via
   automated PR

The time series structure is deliberate: one file per image
per build variant, one line per build run. That makes the two
questions the data exists to answer cheap to compute -- image
size over time (and which layer grew) is a single-file read,
and layer reuse between builds is a digest comparison between
adjacent lines.

### Security Vulnerability Scanning

After images are built, `debsecan-report.sh` scans each
image for known Debian/Ubuntu CVEs without modifying the
images:

```
docker create image → docker cp dpkg/status → debsecan
    |                                            |
    v                                            v
container removed              archive/debsecan/ reports
(image unchanged)              (detail, simple, fixable, summary)
```

A temporary scanner image is built from the same base distro
(`${distro}:${distro_version}`) so debsecan has the correct
vulnerability data source. Non-Debian-derived images are
detected via `/etc/os-release` and skipped.

The scan produces both human-readable (`summary.txt`) and
machine-parseable (`summary.json`) output. With
`--debsecan-fail-on-fixable`, the build fails if any
packages have available security fixes.

### Analysis

`tools/summarize_layers.py` processes the time series in
`data/layers/`:

- `--report growth` -- image size over time, attributing
  growth to specific layers (matched across runs by their
  CreatedBy command)
- `--report reuse` -- layer reuse between builds, based on
  the post-exclude digests actually pushed to the registry
- `--report stages` -- per-stage comparison showing how each
  filter affects layer count and size
- `--build` / `--image` -- narrow the analysis to one build
  variant or one image

## CI/CD

### Functional Tests Workflow

The one gated workflow, `functional-tests.yml` ("Build test clouds"),
runs on pull requests, merge queue entries, a weekly schedule and
manual dispatches. A
`check_paths` job filters out docs-only and data-only changes and
selects the lanes for the event from `.github/ci-lanes.json`; the
rest of the workflow reads its matrices from that selection:

1. **lint** and **assemble_source** -- pre-commit, and the patched
   source tree.
2. **build_images** (matrix) -- builds container images for each
   selected release and distro combination. After the build,
   clingwrap collects Docker daemon diagnostics (using the
   `openstack-kolla-ansible` target) to help debug build
   failures such as Docker daemon hangs. The diagnostics
   bundle is included in the build artifact.
3. **test_installs** (matrix) -- deploys OpenStack via
   kolla-ansible and runs functional tests (VM creation, console
   access)
4. **patch_tests** and **local_build** -- calls of the reusable
   workflows `rebase-tests.yml` and `local-container-builds.yml`,
   so that their results are part of this run.
5. **can_enqueue** and **can_merge** -- the two gates a ruleset
   requires. They need every job above directly and pass only on
   success or skip.
6. **collect_layer_data** -- appends each build's layer
   records to the per-image time series in `data/layers/`
   and proposes a PR. Runs on merge groups only, once per queue
   entry, and even when some builds fail (uses `!cancelled()`)
   so that layer data from successful builds is still collected.
   It is skipped when the builds were. It is outside the gates.

There are four tiers of lanes. The smoke tier runs on pull requests:
the Debian 13 patch tests and a Kerbside-only image build, and no test
cloud. The bump tier replaces the smoke tier's builds and installs on a
pull request which moves an upstream source SHA the deploy depends on,
with the full trixie build and the Debian 13 all-in-one, because an
upstream change can break a deploy without touching any carried patch.
The merge tier runs on the queue: it builds every distribution's images
and runs the Debian 13 all-in-one and containerised deployer clouds and
the local build. The weekly tier is a scheduled run on `develop` that
adds the other six clouds and the Rocky 9
patch tests, and `report_weekly` files an issue when it fails. The ruleset
requires the gates and sends merges through the queue. See
`docs/ci.md`.

Because each data PR appends a line to the same per-image
files, data PRs open concurrently conflict as soon as one of
them merges. The `heal-data-prs.yml` workflow runs on every
push to develop and re-resolves those conflicts with git's
`union` merge driver (configured in `.gitattributes`), which
keeps both sides' appended lines. The result is verified to be
append-only and well formed before it is pushed back to the PR
branch (`tools/heal-data-prs.sh` and
`tools/verify-data-merge.py`). GitHub's own conflict detection
ignores merge drivers, which is why the merge has to be redone
and pushed rather than just configured.

### Rebase Tests Workflow

`rebase-tests.yml` is a reusable workflow, called from
`functional-tests.yml` as `Patch tests`; it has no runs of its own.
It includes:

1. **lint_check** -- lightweight job that applies patches
   and runs `tox -elinters` for kolla-ansible projects.
   Runs in parallel with the deep tests.
2. **patch_tests** -- deep tests that apply patches with full test
   suites, one job per host OS (debian-13 and rocky-9) with a step
   per project.
3. **automated_lint_fixer** -- triggers on pull requests when
   `lint_check` fails and last commit is not from the bot. Uses
   Claude Code to fix ansible-lint errors in patch files, pushing
   with `DAILY_REBASE_TOKEN`, which the caller passes by name.
4. **check_bot_commit** -- prevents infinite loops by
   skipping automated fixers when the last commit was
   from the bot (same pattern as shakenfist).

### Security and Repository Automation

Four lanes run alongside the test workflows and are independent of
them:

- `secret-scanning.yml` -- scans for leaked credentials via
  `tools/gitleaks-scan.sh`: a pull request's own commits, the commits
  a push to develop added, and the full history daily. Deliberately
  its own workflow with no path filter, because a credential pasted
  into documentation is still a credential.
- `codeql-analysis.yml` -- CodeQL analysis on pushes and pull
  requests against develop, plus weekly.
- `export-repo-config.yml` -- exports the repository's GitHub
  settings daily and opens a PR when they drift, so configuration
  changes are reviewable rather than invisible.
- `pr-re-review.yml` and `pr-retest.yml` -- respond to
  `@shakenfist-bot please re-review` and `@shakenfist-bot please
  retest` from authorised commenters. Useful here because bot commits
  do not trigger CI. Both reach the trigger handling through
  `shakenfist/actions/pr-bot-trigger@main`, which refuses fork pull
  requests. The first review needs no comment: `functional-tests.yml`'s
  `Automated reviewer` job asks for one once `Can enqueue` passes.

See `docs/security-scanning.md` for the scanning half.

### Daily Rebase

`daily-rebase-checks.yml` keeps the patches current with
upstream. It has no schedule and is dispatched by the Shaken
Fist conductor's periodic tier. It updates source SHAs, tests
the patches against them and uses Claude Code to auto-fix
failures when possible, all in a working tree it does not
commit. Only a run that changed a patch, an `ORDER` or
`series.yaml` cuts a branch and opens a PR, which then carries
the SHA bump, the regenerated `README.md` and a summary of the
upstream commits pulled in for each project (short hashes and
oneline messages). Every other run ends green having opened
nothing, and an unfixable patch reports through an issue
instead.

`sha-bump.yml` is the SHA-bump half on its own: it has no
schedule and is dispatched by the Shaken Fist conductor's
periodic tier. It runs `_build/bump-source-shas.sh`, and only
when a `config.yaml` moved does it regenerate `README.md`, push
a `sha-bump-<date>-<run id>` branch and open a PR carrying the
upstream changelog. That PR runs the bump tier when one of the
three watched repositories moved. It is what moves the pins
between rebase checks that changed nothing; see `docs/ci.md`.

### CI Reliability Reporting

`ci-reporting.yml` (on demand, with a dropdown selecting the
report) refreshes datasets tracking upstream OpenDev CI failure
modes we have fixes in flight for. `tools/count_ci_log_errors.py`
is the shared engine: it walks the Zuul build history for a
project, locates a named log file in each build via
zuul-manifest.json, counts occurrences of a target string, and
renders a per-day chart (hits stacked by distro, plus hit rate)
with an optional fix-merged boundary marker. The per-report
configuration (target string, log paths, job filter, data file
names) lives in `tools/ci-report.sh`. State is committed under
`data/ci-reporting/` with per-report checkpoints so runs are
incremental and OpenDev is never re-scraped.
