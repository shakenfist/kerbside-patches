# Reading guide

An order to read this repository's code in, and what to look at in
each part. It is for somebody who has never opened it before.
[ARCHITECTURE.md](../ARCHITECTURE.md) is the map of what exists; this
is the path through it.

## Read this first

**Most of this repository is not code.** The bulk of it by volume is
`_patches/`, a flat pool of unified diffs against upstream OpenStack
projects, and the per-release series directories that list them. Those
are data. Read one or two to see the shape and move on -- there is no
reading order for three hundred patches, and
[patch-editing.md](patch-editing.md) is the document about them.

What there is to read is the machinery around that pool: tooling that
decides what a patch is and whether it is well formed, scripts that
apply the patches and build container images from the result, the CI
that runs all of it, and one actual program, the deployer launcher.
There is no single entry point, because there is no single binary.
Each of the five sections below starts at its own.

Conventions that hold everywhere:

* **Python is standard library only** except where a hook declares
  `additional_dependencies` (pyyaml, jinja2, click, requests), wrapped at
  120 columns, single quotes except for docstrings. `tools/` scripts are
  run from the checkout by path; only `deployer/launcher/` is a packaged
  project with a `pyproject.toml`.
* **Nothing finds a patch series with `find`.** `series.yaml` is the
  index and `tools/series.py` is the only reader of it.
* **A tool that writes a generated file rewrites it whole.** The
  baselines, `series.yaml`'s rewrites and `README.md` are all in that
  class, and a hand edit to a generated file is lost.
* **The tests live beside what they test**, named `test-<tool>.py` or
  `tools/test-<tool>.py`, and each is a pre-commit hook of its own.
  Which Python pre-commit lints is the flake8 hook's `files` regex in
  `.pre-commit-config.yaml`, not an inferable rule.

## 1. What a patch is

Start here. Everything else assumes it.

* `series.yaml`, then `tools/series.py`. The series index: one entry
  per series directory, with its project, status and `after`
  ordering. `series.py` is both a module and a command, and `list`,
  `after`, `patches` and `carrying` are the four things every other script
  asks it; `patches` and `carrying` take `held` because a commented-out
  ORDER line is not applied but has not merged either. Read the module docstring for the file format.
* `tools/patch_message.py`. What a patch file carries besides a diff:
  the commit message and `Author:` header embedded in it.
  `extract-commit-message`, `extract-commit-author.py`,
  `check-depends-on.py` and `gerrit-push-status.py` all read a patch
  through this module so they cannot disagree about what it says.
* `tools/recount-patch.py`. Recomputes `@@` hunk headers from the
  body. The invariant worth knowing before you hand-edit anything: a
  header whose count is too large makes git reject the patch, and one
  too small makes git **silently truncate the hunk** and apply the
  wrong content. That asymmetry is why the recount is a pre-commit
  hook and not advice.
* `tools/check-depends-on.py` and `tools/check-llm-attribution.py`.
  The two things a patch must satisfy beyond applying: a well-formed
  `Depends-On` footer naming a live Gerrit change, and LLM credit as
  `Assisted-By:` and never `Co-Authored-By:`. The second exists
  because OpenStack reserves `Co-Authored-By` for people. Note that
  `check-depends-on.py` splits into an offline half (pre-commit) and a
  Gerrit-backed half (`test-apply.sh`); the split is the interesting
  part.
* `tools/check-series-index.py` and `tools/reap-empty-series.py`. The
  lifecycle: a series' `ORDER` empties as its patches merge upstream,
  and the reaper is how a series ends. Look at how `reap-empty-series`
  edits `series.yaml` as text, reparsing before it writes, so comments
  and grouping survive.
* `tools/gerrit-push-status.py`. Says which patches a repush would
  upload, matching each to its Gerrit change by `Change-Id`. Look at
  why a diff is compared by applying the patch to the latest
  patchset's parent and comparing trees: Gerrit and git lay the same
  change's hunks out differently, so a textual comparison lies.

## 2. Applying patches and building images

Shell, mostly. Read `_build/common.sh` first for the shared argument
parsing and defaults every other script sources, then follow one build
through:

* `_build/assemble-source.sh` -- clones the upstream repositories at
  the SHAs each `config.yaml` pins and applies the series.
* `_build/test-apply.sh`, wrapping `apply-patches-and-test.sh` -- the
  same application, with the upstream test suites. `--skip-tests`,
  `--defer-tests` and `--test-patch` are the three ways to spend less
  time; read the difference before running it.
* `_build/build-containers.sh` into `imagebuild.sh` and
  `imagearchive.sh` -- `kolla-build`, then archiving with SBOMs.
  [building.md](building.md) is the prose version.
* `_build/analyze-shared-patches.py`. The decision a failing patch
  forces: edit the shared copy, or fork a release-specific one. This
  is the judgement the daily rebase automates, and the place to
  understand before trusting it.

## 3. CI

[ci.md](ci.md) explains the tiers; read it beside the code.

* `.github/ci-lanes.json`, then `tools/ci-select-lanes.py`. Every lane
  and which tiers hold it. The lane file is the data and the selector
  is the only thing that reads it; adding a lane is an edit to the
  JSON.
* `.github/workflows/functional-tests.yml`. The one gated workflow.
  Follow `check_paths` to `assemble_source` to `build_images` to
  `test_installs`, and then to `can_enqueue` and `can_merge`, which
  are the two jobs the branch rules actually require.
* `tools/ci-merge-group-current.sh` and `tools/ci-auto-retry.sh`. A
  superseded merge-group entry cancels itself, and an infrastructure
  failure is retried rather than reported. Both decide to do nothing
  far more often than they act, which is what their tests are mostly
  about.
* `.github/fork-exposure.json`. What each CI lane does with a fork's
  code. Read it before approving a fork pull request; the posture it
  belongs to is [ci.md's fork section](ci.md#fork-pull-requests).
* `tools/collect-layer-data.py`, `tools/summarize_layers.py` and
  `tools/verify-data-merge.py`. The layer time series under `data/`:
  how a build's records are appended, read back, and checked after the
  automatic merge of a data pull request. [ci-data.md](ci-data.md) is
  the prose.

## 4. The deployer launcher

`deployer/launcher/` is the one program here, and the only part with a
conventional reading order. Its modules, named below by bare filename,
are in `deployer/launcher/kolla_ansible_launcher/`. It runs Kolla-Ansible from a container
image; [deployer-launcher.md](deployer-launcher.md) says why it is in
this repository rather than upstream or in one of its own.

Read it in call order:

* `cli.py` -- the console scripts. `main_kolla_ansible` is the entry
  point, and `refuse_kolla_ansible_distribution` and
  `refuse_subcommand` are the guards that stop it running against the
  wrong thing. Start here.
* `config.py` -- `deployer.conf`, and `set_image`/`write_image`, which
  rewrite the image key in place. `is_digest_reference` is the
  distinction the rest of the tool leans on.
* `engine.py` -- every call to podman or docker. `resolve` and
  `choose_digest` are where a tag becomes a digest; `check_protocol`
  and `normalise_repository` are the defensive edges.
* `command.py`, then `mounts.py` and `identity.py` -- building the
  engine command line. The invariant is **same-path bind mounts**: a
  host path appears at the same path inside the container, because
  Kolla-Ansible's own arguments are host paths and rewriting them was
  worse. `is_protected` in `mounts.py` is what stops the launcher
  mounting something it should not, and `identity.py` synthesises a
  `passwd` and `group` for the invoking user rather than running as
  root.
* `args.py` -- which Kolla-Ansible arguments are path-valued, and so
  which have to be mounted. This is a table about somebody else's CLI;
  expect it to need updating when Kolla-Ansible's does.
* `bootstrap.py` and `chroot.py` -- the hardest pair, and worth the
  time. `bootstrap-servers` cannot run in a container, so the image is
  unpacked and entered as a chroot instead. Read `build_spec` and
  `write_spec` in `bootstrap.py` beside `load` and `mount_all` in
  `chroot.py`: the spec file is the whole interface between them.
  `CrossesMount`, `mounts_under` and `safe_rmtree` are the refusals
  that keep a cleanup inside the run directory, and
  `refuse_unless_root` is why this half is separate.
* `install.py` -- installing an engine on a host that has none, read
  from `/etc/os-release`. Note that it is two command lists, Debian
  and Red Hat, rather than an abstraction.

The tests in `deployer/launcher/tests/` are the specification for all
of the above, and are usually the fastest way to answer "what is this
supposed to do".

## 5. The rigs and the measurement tools

Last, because nothing else depends on them. These are instruments
rather than product: each exists to answer one question that a plan
asked, and each is read with that plan beside it.

* `upstream/qemu/rig/` -- `guest/init.c` and `init2.c`, a minimal
  init for a measurement guest, and `bench/bench.c`. The `tools/`
  scripts there (`spicepcap.py`, `traceana.py`, `ryllana.py`,
  `summary.py`) parse what a run produced.
* `upstream/spice/rig/summarise-spice.py` -- the same shape for the
  SPICE series.
* `tools/import-memory/` -- `probe.py`, `report.py`, `marginal.py`
  and `memory-tracker-peaks.py`, the import-footprint measurements
  behind [import-memory-scans.md](import-memory-scans.md).
* `tools/count_ci_log_errors.py` -- counts a string across OpenDev
  Zuul logs. The longest of the measurement tools, and the one least
  connected to anything else.
* `tools/check-ansible-template-vars.py` and
  `tools/source-size-ratchet.py` -- repository hygiene. The ratchet is
  a byte-identical copy of a fleet template and is read in
  shakenfist/development, not here.

## A seam to know about

`_build/` and `tools/` do not divide cleanly, and the documentation
shows the strain: [script-reference.md](script-reference.md) lists
fourteen `tools/` scripts under its *Build Scripts* heading with `../`
in front of their paths, because that is where a reader looking for
them would be. The honest division is by consumer -- `_build/` is
sourced by other build scripts and `tools/` holds things invoked on
their own -- but `_build/analyze-shared-patches.py` and
`tools/series.py` are each on the wrong side of it. Nothing here is
broken by that, and the fix is a move with a lot of callers, so it is
written down rather than worked around.
