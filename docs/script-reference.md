# Script reference

This repository contains numerous helper scripts in the `_build/` and `tools/`
directories. This page documents each script and its purpose.

## Build Scripts (`_build/`)

### Core Build Scripts

| Script | Description |
|--------|-------------|
| `assemble-source.sh <release>` | Clones upstream OpenStack repositories and applies patches for the specified release (e.g., `master`, `2024.1`, `2024.2`). Creates the `src/` directory with patched source trees. |
| `build-containers.sh` | Builds Kolla container images using the patched source. Handles registry authentication and multi-release builds. Called by `buildall.sh`. |
| `imagebuild.sh` | Core container image build logic. Prepares artifacts, runs `kolla-build`, and manages image tagging. |
| `imagearchive.sh` | Archives built container images to `archive/imgs/` with SBOM generation. Exports patched source to `archive/src/`. |
| `debsecan-report.sh` | Scans built container images for known security vulnerabilities using `debsecan`. Extracts the dpkg database from each image and scans externally -- the pushed images are never modified. Supports Debian and Ubuntu; skips non-Debian-derived images. Reports saved to `archive/debsecan/`. |
| `common.sh` | Shared functions, command-line argument parsing, color output helpers, and default build configuration used by all other scripts. |

### Patch Testing Scripts

| Script | Description |
|--------|-------------|
| `apply-patches-and-test.sh <project>` | Applies patches from a project's ORDER file and optionally runs test suites (`tox -epy3`, `tox -epep8`, etc.). |
| `test-apply.sh [--skip-tests\|--defer-tests] [--test-patch NAME] <project>` | Wrapper for `apply-patches-and-test.sh`. `--skip-tests` only checks that the patches apply (fast); `--defer-tests` runs the test suites once, after every patch is applied; `--test-patch NAME` runs tests only for patches whose name contains `NAME`, which is the quick way to reproduce one patch's CI failure. The suites are `tox -epy3` and `tox -epep8`, plus `tox -efunctional` for Nova and `tox -elinters` for Kolla-Ansible. |
| `test-patches-for-ci.sh [projects...]` | CI-friendly patch testing that outputs JSON results: `success`, `projects_tested`, and a `failures` list of `{project, patch, error}`. Tests all projects if none specified. Used by automated rebase workflows. |
| `repush-openstack.sh` | Reapplies every series with `status: push` in `series.yaml` and pushes it to Gerrit with `git review` (`--wip` when the series sets `wip: true`). It first lists the series it will push, with their patch counts and Gerrit topics, and the series it will not, and asks before starting. Each series is then checked -- the destination branch, and exactly one commit per `ORDER` line since `source_sha` -- and shown before a second prompt. A series that fails is reported at the end without stopping the rest. A series whose patches carry a `Depends-On` naming another pushed series' repository is pushed after it, so the dependency's new patchset is in Gerrit before Zuul starts on the dependent (pushed first, Zuul dequeues the dependent and every change behind it when the dependency's patchset arrives). Run by hand; nothing pushes to Gerrit automatically. It rewrites the patch files with `--update-patches`, so expect commit header churn in `_patches/` afterwards. |
| `../tools/gerrit-push-status.py [--all] [series...]` | Says which patches a repush would upload. Each patch in a series' `ORDER`, held lines included, is matched to its Gerrit change by Change-Id and reported as `new` (never pushed), `changed` (diff or commit message differs from the latest patchset), `rebase` (unchanged, but the commit underneath it will change), `current`, `merged` or `abandoned`. A diff is compared by applying the patch to the latest patchset's parent and comparing trees, fetched into a cache under `~/.cache/kerbside-patches/`, because Gerrit and git can lay out one change's hunks differently. `--all` checks every series with `status: push` in `series.yaml`. Exits 1 when something would be uploaded, 2 when Gerrit or opendev.org cannot be reached and 3 when `series.yaml` or an `ORDER` file cannot be read. Read-only on Gerrit. |
| `../tools/review-tracking.sh <subcommand>` | Thin wrapper, copied byte-for-byte from `templates/review-tracking/review-tracking.sh` in shakenfist/development, which locates a clone of that repository and passes through to its `scripts/review-tracking.py`. `next` opens the next in-scope file with no review mark, `stamp` records the blob SHA of newly reviewed files, `prune` drops the marks of files whose content has moved since it was stamped, `status` reports coverage against HEAD and `scope-orphans` lists tracked files that are neither in scope nor excluded. Changes go to the template, never to this copy. |
| `../tools/gen-review-scope.py [--check]` | Generates `.vscode/review-scope.toml` from `series.yaml` and the `ORDER` files, so which patches are under review is computed rather than curated: `_patches/*` is excluded wholesale and every patch an `ORDER` names is re-included with its `.patch-message` and `.md` commentary, held (commented-out) lines included. The orphans it leaves out cannot simply be deleted, because `get-next-patch-number.py` allocates from the highest number on disk. `--check` exits 1 when the committed file disagrees with the series, which is what the `review-scope` pre-commit hook runs. |
| `../tools/test-find-patch-usage.py` | Test suite for `_build/find-patch-usage.py`: applied and held series reported separately, a patch no `ORDER` names, and a missing `series.yaml` failing with a message. Run by pre-commit. |
| `../tools/deep-test-patches.sh <series-directory>...` | What CI runs for the deep-test step: drops each series' destination branch from `src/<directory>` so a series sharing a branch with an earlier one is really applied, fails the series if `config.yaml` lacks `directory` or `destination_branch` or the branch cannot be dropped, then runs `_build/test-apply.sh`. Every series runs even after one fails. Destroys the destination branch in your `src/` clone when run by hand. |
| `../tools/test-deep-test-patches.py` | Test suite for `deep-test-patches.sh`, run against a stub `_build/test-apply.sh` and a scratch `src/` clone: the destination branch is dropped first, a branch that cannot be dropped is an error rather than a pass, and every series runs after one fails. Run by pre-commit. |
| `../tools/test-gen-review-scope.py` | Test suite for `gen-review-scope.py`, building a small repository per test and reading the re-include list back. Run by pre-commit. |
| `../tools/review-changed-patches.sh [options] [series...]` | Opens for review the patches of the active series which changed recently, so a repush does not upload a patch nobody re-read after it moved. Walks the `ORDER` of every series with `status: push` in push order, skipping the held lines a repush would not upload, and reports each patch that git says changed inside the window with the commits that changed it, each tagged `MACHINE` (`shakenfist-bot`, or a commit carrying a Claude `Co-Authored-By` trailer) or `HAND`. Each patch is opened in VS Code with its `.patch-message` and `.md` commentary beside it. `--since` sets the window (default `14 days ago`), `--status` the statuses to walk, `--no-open` reports without opening, and `--machine-only` narrows it to the patches a machine touched, which is the set a repush needs certified -- a bare window also catches everything `repush-openstack.sh` rewrote with `--update-patches` and everything you edited yourself. Named series are walked whatever their status. Read-only on git. |
| `../tools/series.py` | Reads `series.yaml`, the list of series. A module for other tools and a command for shell scripts: `list [--project P] [--status S] [--ordered]` prints series (`--ordered` in push order, following each series' `after`), `after SERIES` and `project SERIES` print one series' fields, and `patches SERIES [--held]` prints the patches its `ORDER` lists, one repository-relative path per line. `patches` and `carrying` are the only reader of `ORDER` files outside `_build` and `check-depends-on.py` (which also reads `PREPATCH` and `ADDITIONAL_FOR_CI`): both take `held`, which decides whether a patch whose line is commented out counts. It is not applied and not pushed, but it has not merged either, so anything asking whether a series still carries work passes `held=True`. Every script that needs the series calls this instead of using `find`. |
| `../tools/check-series-index.py` | Checks, offline, that `series.yaml` and the series directories agree: every directory has an entry and the reverse, projects match `config.yaml`, `after` names real series without a cycle, no `config.yaml` still has `repush`, and every series carries patches unless it is a `pin`, which must carry none. `src/` and `upstream/` are ignored. Run by pre-commit. |
| `../tools/test-series-index.py` | Test suite for `series.py` and `check-series-index.py`. Run by pre-commit. |
| `../tools/reap-empty-series.py [--list\|--apply]` | Reaps the series that have no patches left, which is how a series ends: the daily rebase drops each patch from its `ORDER` as it merges upstream, and the last one leaves an empty `ORDER`, a `config.yaml` pinning a SHA nobody reads and an entry in `series.yaml`. Deletes the directory and the entry, the project it was filed under when no other series is left there, the comment heading an emptied group, and the series' name from every `after` that waited on it. A series with `pin: true` in `series.yaml` carries no patches by design and is never reaped. With no flag it reports and exits 1; `--list` prints just the names for a shell to read. `series.yaml` is edited as text so its comments and grouping survive, and the rewrite is parsed and checked before it is written. Touches nothing in git. Run by `rebase-with-claude.sh`. |
| `../tools/test-reap-empty-series.py` | Test suite for `reap-empty-series.py`, comparing the rewritten `series.yaml` byte for byte. Run by pre-commit. |
| `../tools/test-gerrit-push-status.py` | Test suite for `gerrit-push-status.py`, run against a stubbed Gerrit and a local repository standing in for opendev.org. Run by pre-commit. |
| `extract-patch-failures.py` | Parses JSON output from `test-patches-for-ci.sh` into human-readable failure details. |
| `../tools/recount-patch.py [--in-place\|--check] <patch...>` | Recomputes the `@@` hunk headers in a patch from its body, for when a patch in `_patches/` has been hand edited. See [patch-editing.md](patch-editing.md). |
| `../tools/check-depends-on.py [--offline] [targets...]` | Validates the `Depends-On` footers in `_patches/`: the URL is a review.opendev.org change, the change exists, is in the project the URL names, and has not been abandoned. Targets are patch files or project directories (whose `ORDER` and `depends_on` chain are expanded); with none, every patch in `_patches/`. `--offline` skips the Gerrit lookups. Run by `test-apply.sh` and, in `--offline` form, by pre-commit. See [patch-editing.md](patch-editing.md). |
| `../tools/test-check-depends-on.py` | Test suite for `check-depends-on.py`, run against a stubbed Gerrit so it needs no network. |
| `../tools/check-llm-attribution.py [--fix] files...` | Checks how `.patch` and `.patch-message` files credit an LLM. The community asks for `Assisted-By:` only, so a `Co-Authored-By:` that credits an LLM is rejected, and every `Assisted-By:` must read `Assisted-By: <model> (<effort> effort)`, or just the model when the effort level is not known, with no email address or context window. `--fix` removes or converts the `Co-Authored-By:` line and rewrites `Assisted-By:` lines in that form, touching only the commit message and regenerating an existing `<patch>-message`. The rules live in `patch_message.attribution_problems`, shared with `gerrit-pre-push-lint`. Run by pre-commit. |
| `../tools/test-patch-message-attribution.py` | Test suite for the attribution rules in `patch_message`, `check-llm-attribution.py --fix` on temporary files, and `gerrit-pre-push-lint`'s attribution errors. Run by pre-commit. |
| `../tools/patch_message.py` | The commit message and `Author:` header embedded in a patch file. Shared by `extract-commit-message`, `extract-commit-author.py`, `check-depends-on.py` and `gerrit-push-status.py` so they cannot disagree about what a patch says. |
| `../tools/test-recount-patch.py` | Test suite for `recount-patch.py`, using git itself as the oracle: it generates canonical patches, damages them, and requires the recounted result to match git's output or apply cleanly. |

### Automated Rebase Scripts

| Script | Description |
|--------|-------------|
| `rebase-with-claude.sh [options] [projects...]` | Unified rebase helper for both CI and CLI use. Tests patches, analyzes failures, invokes Claude Code to auto-fix, and then reaps the series the fix left with no patches at all (`tools/reap-empty-series.py`, whose names it writes to `reaped-series.txt` in the output directory for the daily rebase workflow to commit). Options: `--bump-shas` (update to HEAD), `--step-forward N` (advance N commits from current), `--no-claude`, `--interactive`, `--ci`, `--max-turns N` (default 50), `--output-dir DIR`. |
| `bump-source-shas.sh [N]` | Updates `source_sha` in all project `config.yaml` files. With a positional arg N, sets to the Nth most recent upstream commit (default: 1 = HEAD). With `--forward N`, steps forward N commits from the current SHA. With `--changelog <path>`, writes a summary of new upstream commits (short hashes + oneline messages) to the specified file, listing each repository and range once even when several series patch that repository. It moves every series' SHA, including those with `skip_rebase: true`. |
| `analyze-shared-patches.py <results.json>` | Analyzes failing patches to determine fix strategy (`modify_in_place` vs `create_copy`): a copy only when another user of the patch tracks a different upstream branch, per `config.yaml`. Counts a series holding the patch back as a user, because it will apply the patch again and editing in place would break it then. |
| `find-patch-usage.py <patch-file>` | Finds the series whose `ORDER` lists a given patch, via `series.carrying`, so only series `series.yaml` names count and a patch merely mentioned in a comment does not. Returns JSON: `used_by` are the series that apply it, `held_by` those holding it back, which `_build/test-apply.sh` will not exercise. |
| `get-next-patch-number.py` | Returns the next available patch number by checking both existing files in `_patches/` and open GitHub PRs. |
| `release-names.yaml` | Maps OpenStack numeric release versions to codenames (e.g., `2025.1` → `epoxy`). |

The Claude-assisted scripts run in CI on a runner labelled `claude-code`,
which needs the Claude Code CLI installed and authenticated (`claude
login`) for the user that runs jobs. The daily rebase workflow creates its
PRs and issues with the `DAILY_REBASE_TOKEN` secret.

### Setup and Configuration Scripts

| Script | Description |
|--------|-------------|
| `setup-local-build-environment.sh` | Installs build dependencies on Debian systems (Docker, Python packages, etc.). |
| `install-build-dependencies.sh` | Installs Python build dependencies in the current environment. |
| `add-insecure-ci-registry.sh` | No-op kept for compatibility. The CI registry is now served over HTTPS. |
| `calculate-container-hash.sh <dirs...>` | Calculates a unique hash for container builds based on source content and date. Used to avoid redundant rebuilds in CI. |

## Deployment Tools (`tools/`)

### Kolla-Ansible Deployment

| Script | Description |
|--------|-------------|
| `bootstrap-kolla-ansible` | Bootstraps Kolla-Ansible into a virtualenv and prepares for deployment. In the virtualenv lane it runs `pin-collections-to-git.py` before `kolla-ansible install-deps`, so the collections come from git rather than Ansible Galaxy. With the `launcher` deployer it builds no Kolla-Ansible virtualenv: it installs [the deployer launcher](deployer-launcher.md) into a venv of its own, installs a container engine if there is none, and pins the deployer image. |
| `pin-collections-to-git.py` | Rewrites every collection in the `requirements-core.yml` of the tree being deployed that is not already a git source to the git tag patch199 vendors into the deployer image, checking each tag against the bound that file declares; an entry with no pin is an error. Run by `bootstrap-kolla-ansible` on the target, which therefore modifies `src/kolla-ansible/requirements-core.yml` in the assembled tree at deploy time (the rewrite is idempotent). |
| `postinstall-kolla-ansible` | Post-installation tasks after Kolla-Ansible deployment. |
| `install-openstack-clients` | Installs patched OpenStack clients (openstacksdk, python-openstackclient) from source. |
| `ka` | Shortcut wrapper for running kolla-ansible commands. |
| `check-launcher-inventory` | Fails if `etc/inventory-all-in-one-launcher-master` differs from `etc/inventory-all-in-one-master` by anything but its leading comment block and the `ansible_connection` settings. Run by pre-commit. |
| `check-deployer-launcher` | Asserts that a deploy really went through the launcher: the deployer marker and call log, the pinned image, the nsenter connection, the file capability on the image's `nsenter`, who owns the openrc files, and that bootstrap built no Kolla-Ansible venv. Run on the target by `functional-tests.yml` on the launcher entries. |
| `check-deployer-guards` | Asserts that the [deployer checks](deployer-launcher.md#deployer-checks) work on a deployed cloud: the record exists, a tag mismatch and a newer record are refused, and `--override-deployer-checks` overrides the refusal. It restores the record on exit. Run on the target by `functional-tests.yml` on the launcher entries. |
| `check-kolla-config.py` | Checks that everything under `/etc/kolla` has the permissions and owner Kolla-Ansible's CI expects: directories 770, files 600, 660 or 770, owned by root. It is the check upstream's `tests/check-config.sh` made before it became the `kolla-ansible-check` role, and it reads its exclusions from that role's defaults in the tree under test, so carried patches to them apply. Run on the target by `functional-tests.yml` on every deploy entry. |
| `check-deployer-manifest` | Asserts that the [build manifest](deployer-launcher.md#the-build-manifest) pins every Kolla container to its digest, that `deploy-containers` then recreates nothing, and that a missing manifest warns once. Run on the target by `functional-tests.yml` on the launcher entries. |

### Testing and Debugging

| Script | Description |
|--------|-------------|
| `test-console` | Tests SPICE console functionality by creating a VM and verifying console access. Downloads test images and configures Glance. |
| `inspect-kerbside` | Inspects the state of Kerbside deployment (containers, databases, logs). |
| `gather-logs` | Collects logs from Kolla containers for debugging. |
| `spice-connect.py` | Python script for testing SPICE console connections programmatically. |

### Layer Analysis Tools

| Script | Description |
|--------|-------------|
| `summarize_layers.py` | Analyzes the per-image layer data time series in `data/layers/`. The `growth` report tracks image size over time and attributes growth to specific layers, the `reuse` report tracks layer reuse between builds, and the `stages` report compares the effect of each occystrap pipeline stage. Use `--build` and `--image` to narrow the analysis. |
| `collect-layer-data.py` | Used by the `collect_layer_data` CI job to convert a build's `layers.tar.gz` artifact into appends to the per-image time series files in `data/layers/`. Writes the compact version 2 record format, maintains the per-build `commands.jsonl` dictionary, and caps each series at `--max-records` runs (90 by default). |

### Memory Analysis Tools (`tools/import-memory/`)

| Script | Description |
|--------|-------------|
| `scan.sh build\|probe\|marginal\|shell` | Builds a container of the OpenStack services from master and runs the probes below in it. See [import-memory-scans.md](import-memory-scans.md). |
| `probe.py ROLE MODULE...` | Imports a service role's entry point and plugins in a fresh interpreter and reports its RSS, its modules per package, and the import chain that loaded each package. Roles live in `roles.txt`. |
| `report.py PROBE.jsonl [--packages a,b] [--chain PACKAGE]` | Summarises `probe.py` output as a package-by-role table, or shows where a package is imported in each role. |
| `marginal.py BASE TARGET` | The anonymous RSS that importing `TARGET` adds on top of `BASE`: what a process saves by not importing it. |
| `memory-tracker-peaks.py LOG [--group] [--grep RE]` | Ranks the processes on a devstack CI node by peak RSS, from its `screen-memory_tracker.txt`; `--group` totals the Python services per project. |

### Automated PRs

| Script | Description |
|--------|-------------|
| `create-data-pr.sh --head BRANCH --title TITLE --body-file FILE [--assignee USER] [--reviewer USER] [--no-queue]` | Creates the pull request for an automated branch, tolerating the GitHub GraphQL timeout that makes `gh pr create` report a 502 for a pull request it has in fact created. An open pull request that already exists for the head is the answer, so a re-run of the job that pushed the branch does not fail on "already exists". Whenever the pull request exists (it already did, it was created, or it was created despite an error) it runs `data-pr-auto-merge.sh` on it, found beside itself; a failure there is only a warning. `--no-queue` suppresses that hand-off, for a branch whose pull request must reach a person instead; the caller states it rather than leaving it to the helper's own refusals. Used by the `collect_layer_data` CI job, by `ci-report-propose-pr.sh`, and with `--no-queue` by the "Push branch and create PR" step of `daily-rebase-checks.yml`. |
| `data-pr-auto-merge.sh <N>` | Puts data pull request `<N>` in the merge queue by setting auto-merge with `gh pr merge <N> --auto`, with no merge strategy and never the admin flag, because shakenfist-bot can bypass the queue. It acts only if `develop` has a merge queue rule (without one, auto-merge would merge directly), the pull request is open against `develop`, and every file it changes is under `data/`, reading the file list page by page. Each refusal is logged, and it, like a failed merge call, exits 0. Uses `GITHUB_REPOSITORY`, default `shakenfist/kerbside-patches`. |
| `test-data-pr-auto-merge.py` | Test suite for `data-pr-auto-merge.sh`, with a stub `gh` on `PATH`, covering each refusal and checking that no call ever asks for a direct merge. It also runs `create-data-pr.sh` beside a stub helper on each of its paths, and `heal-data-prs.sh` in a temporary repository against a conflicted data branch older than the helper. Run by pre-commit. |
| `heal-data-prs.sh [--dry-run]` | Run by the "Heal conflicted data PRs" workflow on every push to `develop`. For each open shakenfist-bot data pull request that conflicts with `develop`, it union-merges `develop` into the branch, checks the result with `verify-data-merge.py` and pushes it, or comments once when it cannot. Once it is back on the ref it started from, it runs `data-pr-auto-merge.sh` on each pull request it healed, because the conflict dropped it from the merge queue. `--dry-run` does the merges and checks but pushes, comments and queues nothing. |

### Automated Lint Fixing

| Script | Description |
|--------|-------------|
| `check-kolla-ansible-lint.sh [projects...]` | Lightweight lint checker that applies kolla-ansible patches (without tests) and runs `tox -elinters`. Used by the `lint_check` CI job. Exits 0 if clean, 1 if errors found. |
| `check-ansible-template-vars.py [--tree DIR] [--all]` | Checks that every variable a Jinja2 template references is defined somewhere in the assembled source tree -- role defaults and vars, group_vars, `vars:` blocks, `set_fact`, `register:`, `passwords.yml` -- or marked optional by the template itself with `| default(...)` or `is defined`. Reads each template's syntax tree rather than rendering it, so a reference inside a branch no deployment reaches is caught too; `ansible-lint` does not check this at all. Defaults to the templates `_patches/` touches; `--all` covers the whole tree and reports a great deal upstream owns. Names upstream leaves for the operator to supply are listed in `tools/ansible-template-vars-baseline.txt`, and an entry there that the tree has since defined is reported as stale. Run by pre-commit and by `check-kolla-ansible-lint.sh` in CI. Exits 0 if clean (or if `src/` is not assembled), 1 if not. |
| `fix-lint-with-claude.sh [options] [projects...]` | Auto-fixes ansible-lint errors in patch files using Claude Code. Applies patches, runs linters, builds a prompt that explains the patch-file indirection, runs Claude, verifies the fix, and commits/pushes. Options: `--ci`, `--interactive`, `--no-push`, `--no-commit`, `--max-turns N`. |

### Pre-Push Linting for Gerrit

| Script | Description |
|--------|-------------|
| `gerrit-pre-push-lint` | Pre-push linter for OpenStack Gerrit submissions. Checks for common issues that reviewers flag during code review (missing release notes, bug references, YAML line length, Jinja2 issues, etc.). It also learns subject conventions from the last 200 commits of the project: when at least 40% carry an area prefix (`ovn: `, `[OVN] `) it warns about a subject without one, and when at most 10% end with a period it warns about a subject that does. A shallow clone skips this check. It reports an error for a `Co-Authored-By:` that credits an LLM, and for an `Assisted-By:` not in the form `<model> (<effort> effort)`, using the same rules as `check-llm-attribution.py`. Supports checking stacked patches with `--stack N` or `--range origin/master..HEAD`. |
| `analyze-gerrit-review-times` | Analyzes Gerrit review timestamps to find optimal posting times. Fetches recent merged reviews and shows when reviewers are most active by hour and day of week. |
| `analyze-gerrit-patch-size` | Analyzes correlation between patch size, series length, and review response. Shows how patch complexity affects time to review, merge, and number of revision cycles needed. |
| `analyze-gerrit-new-roles` | Analyzes historical patterns for new Ansible role additions. Shows successful strategies, series vs standalone patterns, and recommendations for getting new roles merged. |

### Certificate and Network Configuration

| Script | Description |
|--------|-------------|
| `add-ca-certificate <cert-file>` | Adds a CA certificate to the system trust store. Works on Debian and RHEL-based systems. |
| `set-ca-path` | Sets the CA certificate path for OpenStack client connections. |
| `add_nodes_to_etc_hosts` | Adds cluster nodes to `/etc/hosts` for name resolution. |

### Container Registry Tools

| Script | Description |
|--------|-------------|
| `write-build-manifest` | Reads back the registry digest of every image a build pushed and writes `manifest.json`; also reports whether `kolla-ansible:<tag>` already carries one, and reads the `kolla-build-complete:<tag>` marker that decides whether a build can be skipped. Run by `build-containers.sh`. See [building.md](building.md#the-build-manifest) and [skipping a built tag](building.md#skipping-a-tag-that-is-already-built). |
| `test-write-build-manifest.py` | Test suite for `write-build-manifest`, against a fake registry, so it needs no network or credentials. Run by pre-commit. |
| `ci-select-lanes.py` | Chooses which CI lanes run for a workflow event, from `.github/ci-lanes.json`, where each image build, install test and patch test lists the tiers it runs in. `--event` is `pull_request` (smoke tier), `merge_group` (merge tier), `schedule` (weekly tier) or `workflow_dispatch`, where `--tier full` means the merge tier, `--tier weekly` the weekly tier, and an empty tier or `smoke` the smoke tier. A build's optional `images` regexp is passed through. `--sha-bumped true` (pull requests only) swaps the smoke tier's builds and installs for the `bump` tier's. Prints `key=value` lines for `$GITHUB_OUTPUT`: `builds`, `installs` and `patch_tests` as compact `{"test": [...]}` JSON, and `run_builds`, `run_installs`, `run_patch_tests` and `run_local_build` as `true` or `false`. `--code-changed false` selects nothing. Exits 1 on an unknown event or tier, a duplicate lane name, two selected image builds of one release and distro, or an install with no matching selected image build. |
| `test-ci-select-lanes.py` | Test suite for `ci-select-lanes.py`, on small fixture files, plus a check that the real `.github/ci-lanes.json` validates for every event and tier. Run by pre-commit. |
| `ci-detect-sha-bump.py` | Run by `check_paths` on a pull request, after fetching the base commit. Says `sha_bumped=true` when the `source_sha` of any project whose `config.yaml` names `openstack/kolla`, `openstack/kolla-ansible` or `openstack/ansible-collection-kolla` differs from the base commit's (or the project is new), listing the projects on stderr; `ci-select-lanes.py --sha-bumped` turns that into the bump tier. Those three are the trees the deploy itself is built from; the service trees are deliberately not watched. Standard library only, because the workflow runs it with the runner's bare python3. See [the bump tier](ci.md#the-tiers). Exits 1 if the base is not a commit here. |
| `test-ci-detect-sha-bump.py` | Test suite for `ci-detect-sha-bump.py`, against throwaway git repositories, with `HOME` and `GIT_CONFIG_GLOBAL` pointed at a temporary directory so it never reads the developer's git configuration, plus a check that `functional-tests.yml` still wires the detector into `check_paths` and passes its verdict to the lane selector. Run by pre-commit. |
| `ci-merge-group-current.sh` | Run as the last step of `check_paths` on a merge group. If GitHub has rebuilt the queue entry onto a newer base, so `BASE_SHA` is no longer the head of `BASE_REF` on origin, it cancels its own run (`RUN_ID`, with `GH_TOKEN` holding `actions: write`) before any job enters a concurrency group, so a superseded run cannot cancel the live one. An unreadable base branch is treated as current; a run that cannot cancel itself, or is still running after `CANCEL_WAIT_SECONDS` (default 120), exits 1. Copied from shakenfist/shakenfist; keep it in step with that copy. |
| `test-ci-merge-group-current.py` | Test suite for `ci-merge-group-current.sh`, run for real with stub `git` and `gh` commands on `PATH`, so it needs no network. Run by pre-commit. |
| `ci-weekly-report.sh` | Run by `Report weekly failures` in "Build test clouds" when the weekly scheduled run fails. Lists the run's failed and cancelled lanes (`RUN_ID`, `RUN_URL`), and opens an issue labelled `weekly-ci-failure`, or comments on the open one, so that a failure in a lane the merge queue does not run is seen. Needs `GH_TOKEN` with `issues: write` and `GH_REPO`. |
| `ci-auto-retry.sh` | Run by the "Auto-retry infrastructure failures" workflow when a "Build test clouds" run fails, or when a merge queue run of it passes. For a pull request run, it checks each failed job's annotations and then the last 2000 lines of its log against a list of infrastructure failure patterns (a lost runner, a full disk, opendev.org unreachable, sfcbr unable to place a test cloud, and so on). If any job matches and the run has not already been retried, it comments on the pull request with an `auto-retry-infra` marker and runs `gh run rerun --failed`. A run with no pull request, or no match, writes nothing. For a merge queue run it never re-runs or merges anything. It takes the pull request from the queue branch's name and the tested head from the merge commit's second parent, and acts only while the pull request is open, out of the queue and still at that head. If every failed job except `Can merge` matched a pattern, it puts the pull request back in the queue, requiring the head it tested, then comments with an `auto-requeue-infra` marker, once per head. Any other ejection, including a second infrastructure one of the same head, gets one comment (an `auto-retry-merge-group` marker) listing the failed jobs and their failed steps and naming the `merge-ci-triage` skill and a `tier=full` dispatch. A merge queue run which passed after its entry had left the queue gets one comment giving the run's duration and GitHub's reason, which is what the check timeout looks like. Reads `GH_TOKEN`, `REPO`, `RUN_ID`, `RUN_URL` and `WORKFLOW_NAME` from the environment, plus `EVENT`; when that is `merge_group`, `CONCLUSION`, `HEAD_BRANCH` and `HEAD_SHA` are required, and `REQUEUE_TOKEN` (the workflow passes `DAILY_REBASE_TOKEN`) is used for the re-queue and nothing else. Without it, or if the re-queue fails, it exits non-zero and posts nothing. `--dry-run` does every read but prints each write prefixed `DRY RUN:` instead of making it. |
| `test-ci-auto-retry.py` | Test suite for `ci-auto-retry.sh`, run for real with a stub `gh` on `PATH` that answers from fixture files, covering pull request and merge queue runs, plus checks on how the workflow calls the script. Run by pre-commit. |
| `collect-layer-data-pr.sh` | Run by the "Collect layer data and prepare PR" step of the `collect_layer_data` job in `functional-tests.yml`. Counts the downloaded `build-*` artifacts from the current run attempt whose `layers.tar.gz` holds a `.jsonl` file (an artifact from another attempt, with no `run_attempt` marker, or with no layer data is listed as excluded in the pull request body), switches to `develop`, runs `collect-layer-data.py` for each, commits the result to a `<prefix>-data-<datestamp>-run<id>` branch as shakenfist-bot, pushes it and calls `create-data-pr.sh`. It exits 0 without pushing when no build is included or nothing changed. The job runs on merge groups: the source pull request is taken from the queue branch's name (`gh-readonly-queue/<base>/pr-<N>-<sha>`, with or without `refs/heads/`) and its title looked up with `gh pr view`. A ref that names no pull request names the run instead, and a failed title lookup leaves the title out; either way the data is still collected. Because it switches the working tree, the workflow copies it, `collect-layer-data.py`, `create-data-pr.sh` and `data-pr-auto-merge.sh` to `$RUNNER_TEMP` and runs the copy; it finds the others beside itself. Reads `GITHUB_TOKEN`, `GITHUB_RUN_ID` and `CURRENT_ATTEMPT` (required) and `QUEUE_REF` (required, but may be empty) from the environment, plus `DATA_PREFIX` (default `layers`), `ARTIFACTS_DIR` (default `/tmp/build-artifacts`) and `GITHUB_REPOSITORY` (default `shakenfist/kerbside-patches`). |
| `test-collect-layer-data-pr.py` | Test suite for `collect-layer-data-pr.sh`, run for real in a temporary clone of a temporary bare origin with stub collection scripts, `gh` and `sleep`, and with `HOME` and `GIT_CONFIG_GLOBAL` pointed at a temporary directory so it never touches the developer's git configuration, plus checks on how `functional-tests.yml` calls the script and on the daily rebase workflow's 'Create rebase branch and bump SHAs' and 'Push branch and create PR' steps. Run by pre-commit, including on changes to `daily-rebase-checks.yml`. |
| `measure-deployer-bootstrap` | Measures bootstrap from the "Build test clouds" job logs, through the `gh` CLI. `timings --since DATE` pairs each containerised-deployer entry with its venv control in the same run and attempt and prints median and range of the "Deploy Kolla-Ansible" step, its nine composite sub-steps (bootstrap, prechecks, pull, deploy, ...), the sections of `bootstrap-kolla-ansible`, the deployer image pull and unpack, so the time the launcher saves in bootstrap can be followed to where it is spent. `galaxy-failures --since DATE` counts venv jobs whose bootstrap failed fetching Ansible collections, and separately those that recovered by retrying. `record --since D --until D` applies the rules for the launcher entries to become voting (every launcher job in the window, on any branch but `deployer-phase-*`, passes or fails for a reason that is not the launcher's; each entry passed in at least `--min-runs` runs, default 5, and `--min-rebases` of them, default 2, are daily rebases) and prints MET or NOT MET, exiting 1 when not met. `timings --logs-dir DIR` reads already downloaded job logs instead of GitHub; `--cache-dir` keeps downloaded zips. Durations are noisy. See [Bootstrap cost](deployer-launcher.md#bootstrap-cost), and the measurement in [the containerised deployer plan](plans/containerised-deployer.md). |
| `test-measure-deployer-bootstrap.py` | Test suite for `measure-deployer-bootstrap`, on logs built in memory and a fake `gh`, so it needs no network. Run by pre-commit. |

### Security Scanning

| Script | Description |
|--------|-------------|
| `gitleaks-scan.sh` | Scans every commit reachable from `HEAD` for leaked credentials, against `.gitleaks.toml`. Runs a positive control first -- it plants an AWS access key id and an SSH private key and fails if gitleaks does not report both -- so a clean scan means "found nothing" rather than "did nothing". Refuses to run against a shallow clone. Takes `--gitleaks PATH` to use a specific binary. See [security-scanning.md](security-scanning.md). |

### Pre-commit Hooks

This repository uses [pre-commit](https://pre-commit.com/) to validate files
before commits. To set up pre-commit hooks locally:

```
pip install pre-commit
pre-commit install
```

These checks also run automatically in CI on pull requests, so even if you don't
install the hooks locally, your PR will be checked.

The configured hooks include:

| Hook | Description |
|------|-------------|
| `actionlint` | Lints GitHub Actions workflow files for syntax errors, invalid expressions, and other issues. Custom runner labels are configured in `.github/actionlint.yaml`. |
| `shellcheck` | Static analysis tool for shell scripts. Checks scripts in `_build/` and `tools/` directories for common issues. Configuration is in `.shellcheckrc`. |
| `recount-patch` | Checks that every `@@` hunk header in `_patches/` matches its body. A too-large count makes git reject the patch; a too-small one makes git silently truncate the hunk and apply the wrong content. |
| `check-depends-on` | Runs the offline half of `check-depends-on.py`: every `Depends-On` value is a review.opendev.org change URL, and a committed `<patch>-message` still matches the message in its patch. The Gerrit-backed checks (does the change exist, is it abandoned) need the network, so they run in `test-apply.sh` instead. |
| `llm-attribution` | Runs `check-llm-attribution.py`: no `Co-Authored-By:` trailer may credit an LLM in a patch or its message file, and every `Assisted-By:` is in the standard form. |
| `flake8` | Lints the Python under `deployer/`, `tools/write-build-manifest`, `tools/measure-deployer-bootstrap`, `tools/series.py`, `tools/check-series-index.py`, `tools/test-series-index.py`, `tools/reap-empty-series.py`, `tools/test-reap-empty-series.py`, `tools/ci-select-lanes.py`, `tools/ci-detect-sha-bump.py`, `tools/test-ci-detect-sha-bump.py`, `tools/test-ci-merge-group-current.py`, `tools/test-ci-auto-retry.py`, `tools/test-collect-layer-data-pr.py`, `tools/test-data-pr-auto-merge.py`, `tools/check-llm-attribution.py`, `tools/test-patch-message-attribution.py`, `tools/pin-collections-to-git.py`, `tools/test-pin-collections-to-git.py`, `tools/gen-review-scope.py`, `tools/test-gen-review-scope.py`, `tools/test-find-patch-usage.py`, `tools/test-deep-test-patches.py`, `_build/find-patch-usage.py` and `_build/analyze-shared-patches.py`. |
| `review-scope` | Runs `gen-review-scope.py --check`: `.vscode/review-scope.toml` must be what the series and `ORDER` files imply. |
| `deployer-launcher-tests`, `write-build-manifest-tests`, `measure-deployer-bootstrap-tests`, `ci-select-lanes-tests`, `ci-detect-sha-bump-tests`, `ci-merge-group-current-tests`, `ci-auto-retry-tests`, `collect-layer-data-pr-tests`, `data-pr-auto-merge-tests`, `patch-message-attribution-tests`, `series-index-tests`, `reap-empty-series-tests`, `pin-collections-to-git-tests`, `gen-review-scope-tests`, `find-patch-usage-tests`, `deep-test-patches-tests` | Run the unit tests of the deployer launcher, of `write-build-manifest`, of `measure-deployer-bootstrap`, of `ci-select-lanes.py`, of `ci-detect-sha-bump.py`, of `ci-merge-group-current.sh`, of `ci-auto-retry.sh`, of `collect-layer-data-pr.sh`, of `data-pr-auto-merge.sh` with its two callers, of the attribution rules (`test-patch-message-attribution.py`), of `series.py` with `check-series-index.py`, of `reap-empty-series.py`, of `pin-collections-to-git.py`, of `gen-review-scope.py`, of `_build/find-patch-usage.py` and of `deep-test-patches.sh`. |
| `source-size-ratchet` | Runs `tools/source-size-ratchet.py`, the fleet's source size ratchet: no tracked source file may grow past 1,500 lines, and no comment block past 15, without the pull request editing a baseline to say so. See [the baselines](#the-source-size-baselines) below. |
| `skillsaw` | Lints the agent context in this repository -- `AGENTS.md` and the skills under `.claude/` -- for malformed skills, smuggled unicode and pasted credentials. The pin is kept current by renovate's pre-commit manager. |

#### The source size baselines

The ratchet reads two baselines and their exclude lists under `tools/`, and fails when a file
is above its entry or crosses a threshold without one. Neither is
edited by a tool when something grows: that hand edit is the point,
because it is a one-line diff a reviewer cannot scroll past, and the
reason for it belongs in the pull request description.

What each pass measures is by extension. The length pass covers
`.c .cc .cjs .cpp .css .cts .cxx .go .h .hh .hpp .js .jsx .mjs .mts .py
.rs .sh .ts .tsx`, and not YAML: that is why the length baseline is
empty even though `functional-tests.yml` is about 1,400 lines. The
comment pass covers those with a comment marker, which adds `.yaml`,
`.yml`, `.toml` and `.cfg`. Files with no extension, which is most of
`tools/`, are measured by neither.

The tool's own references to a "README.md" with a "Headroom" section
mean `templates/source-size-ratchet/README.md` in
shakenfist/development, not this repository's README. The reasoning
there, in one sentence: 5% headroom lets two pull requests grow one
file without conflicting over its baseline line, while the comment
baseline has none because a block over 15 lines should be exact.

| File | Holds |
|------|-------|
| `tools/source-size-baseline` | Tracked source files over 1,500 lines. Empty here: nothing in this repository is that long |
| `tools/comment-block-baseline` | Files with a comment block over 15 lines, as `<total> <longest> <path>`. Mostly the longer shell scripts in `tools/`, `_build/` and the `upstream/*/rig/` rigs |
| `tools/comment-block-exclude` | Trees the comment pass does not measure, one glob per line with a comment saying why |
| `tools/source-size-exclude` | The same for the length pass. Not present here; adding one means also adding it to the shellcheck `exclude` regex, as was done for the other tool files |

`globals.yml` and `etc/globals-*.yml` are excluded. They are
Kolla-Ansible's own `globals.yml`, copied from upstream with a handful
of lines uncommented, so nearly every line is upstream's commented-out
default configuration -- comment blocks hundreds of lines long that
nobody here wrote and that refreshing a copy would fail.
`tools/source-size-ratchet.py` is excluded for the related reason that
it is a byte-identical copy of the template, whose comments can only be
changed in shakenfist/development.

A file that has shrunk needs nothing: an entry above its file is a
note, not a failure. `--update` lowers entries and drops files that no
longer qualify; it never raises one. `--report` lists every oversize
comment block, longest first, reading no baseline.

### Git Hooks and Utilities

| Script | Description |
|--------|-------------|
| `commit-msg.hook` | Git commit-msg hook for validating commit message format. |
| `extract-commit-message` | Extracts commit messages from patch files. |
| `extract-commit-author.py` | Prints a patch file's `Author:` header. `apply-patches-and-test.sh` commits each patch as that author, so a change carried from someone else's review stays attributed to them when `repush-openstack.sh` pushes it back as a new patchset. |
| `find_changes` | Lists changed files for review. |
| `upgrade-python` | Helper for upgrading Python dependencies. |

