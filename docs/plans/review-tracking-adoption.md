# Plan: adopt review tracking for the patches

## Prompt

Before responding to questions or discussion points in this document,
explore this repository thoroughly. Read the relevant files and ground
your answers in what they actually say. The authority on the tooling
being adopted is `docs/code-review-tracking.md` in
[shakenfist/development](https://github.com/shakenfist/development),
with `scripts/review-tracking.py` beside it; read both rather than
guessing at what a subcommand does. The adoption steps are numbered
there and this plan's phases are grouped from them, so a step that
looks missing here is probably folded into a phase.

The thing being tracked is unusual. Elsewhere in the fleet the files
under review are source; here they are patches on their way to
review.opendev.org, rewritten underneath us by the daily rebase. A
review mark therefore attests to a patch as it stood at one content
hash, and the rebase invalidating that mark is the mechanism working,
not a failure.

## Situation

A repush uploads each patch as it stands now. Nothing records which
patches have been read since they last moved, so the only thing
standing between an automated patch edit and Gerrit is memory.

The risk is not hypothetical. On 2026-12-17 the daily rebase bot's
`b4c387e67` refreshed
`_patches/patch235-neutron-master-lazy-db-api-ovn.patch` and absorbed a
new upstream `AllServicesNeutronWorker` entry into the patch's removal
side: upstream content folded into what the patch deletes, in a commit
nobody was obliged to read.

Measurements that shaped this plan, taken on 2026-12-22 against
`493dcac18`:

| Quantity | Count |
|----------|-------|
| Series in `series.yaml` | 24 |
| Patch files an `ORDER` still names | 67 |
| `.patch` files in `_patches/` | 256 |
| ...named by no `ORDER` | 189 |
| Live patches changed in 14 days | 57 |
| ...by a machine-assisted commit | 19 |
| ...by the unattended rebase bot | 2 |
| Tracked files in the repository | 1043 |
| Files in review scope after Phase 1 | 451 |

Two of those numbers decide the shape of the plan. The first is 57 of
67: a calendar window is nearly useless as a filter here, because
`repush-openstack.sh` rewrites every patch it uploads with
`--update-patches`, so the last repush touched most of the live set.
What is wanted is "changed since it was read", which is a content
comparison, not a date.

The second is 189 of 256. Most of `_patches/` is patches that merged
upstream or were abandoned and were dropped from their `ORDER`, and
the obvious response -- delete them, then review what is left -- is
unsafe. `_build/get-next-patch-number.py` allocates from the highest
`patchNNN` on disk. The highest live patch is `patch259` and the
highest orphan is `patch265`, so deleting the orphans would hand the
next six allocations numbers already spent on merged work, Gerrit
topics and `data/layers`. Archiving them to a subdirectory does the
same until that allocator's glob is widened. Scope is therefore
computed from the series rather than curated by deletion.

`tools/review-changed-patches.sh` (commit `68eb62264`) is the stopgap:
it reports and opens the live patches a machine-assisted commit touched
inside a window. It is useful today and it records nothing, which is
what this plan is for.

## Mission and problem statement

Adopt shakenfist/development's review tracking in this repository, so
that having read a patch is a recorded fact against a content hash
rather than a memory, and so that a repush can be preceded by a list of
exactly the patches that moved since they were read.

This plan does not cover reading the backlog itself beyond starting it,
does not change which patches exist or what they contain, and deletes
nothing from `_patches/`.

## Decisions

**Scope is generated, not written.** `tools/gen-review-scope.py` writes
`.vscode/review-scope.toml` from `series.yaml` and the `ORDER` files:
`_patches/*` excluded wholesale, then a `!` re-include for every patch
an `ORDER` names, with its `.patch-message` and its `.md` review
commentary where those exist. A hand-written list would go stale the
next time `reap-empty-series.py` retires a series. The `review-scope`
pre-commit hook fails when the file and the series disagree.

**A held patch stays in scope.** An `ORDER` line commented out so a
repush skips it is a patch waiting to be pushed, not one finished with,
so the generator reads commented lines too.

**`include` is empty.** Every tracked file is in scope unless excluded,
so a new kind of file joins the review queue by default and leaves it
only deliberately. The alternative -- enumerating extensions -- fails
the `review-scope-completeness` audit instead, which is a decision
either way; defaulting to in-scope is the safer direction for a
repository whose job is to hold other people's code.

**`data/` and `docs/plans/` are excluded.** The first is 281 files of
machine-written layer and CI reporting data, where a review mark would
attest to the collector. The second is a point-in-time record whose
reasoning moves into `docs/` when a plan retires, consistent with the
rest of the fleet.

## Open questions

* **Does `tools/review-changed-patches.sh` survive adoption?** Once
  marks exist, `prune` and `status --json` answer "what moved since it
  was read" exactly, and the script's window is a proxy for it. The
  default if nobody decides: keep it until the backlog is burned down,
  because it is the only thing that works before there are marks, then
  reassess rather than carrying two answers to one question.
* **Is 451 files the right scope, or only the 135 patch files?** The
  wider scope was chosen because Michael said the scripting should be
  covered too. The default if nobody decides: keep it, and expect the
  `review-coverage` audit to hold an issue open while the backlog is
  worked off, which the adoption doc says to expect.
* **Who else reviews here?** `import` can carry reviews over from
  shakenfist/development, and the sidecar names the reviewer. The
  default if nobody decides: one reviewer, Michael.

## Execution

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Scope, wrapper and hooks | Complete | |
| 2. Operator setup | Not started | |
| 3. Steady-state automation | Not started | |
| 4. CI filters | Not started | |
| 5. First review session | Not started | |
| 6. Push audit | Not started | |

### Phase 1: scope, wrapper and hooks

Adoption steps 1, 4 and 5. Done in the pull request that carries this
plan:

* `tools/gen-review-scope.py` and its unit tests, plus the
  `review-scope` and `gen-review-scope-tests` pre-commit hooks and the
  `flake8` entries for both files.
* `.vscode/review-scope.toml`, generated.
* `tools/review-tracking.sh`, copied byte-for-byte from
  `templates/review-tracking/review-tracking.sh` and verified with
  `git hash-object` (`fcadd30b9cea7aec8c747c7f43ef1864bc01bbef`).
* `.gitignore` gains `.vscode/.weauditdaylog`. `.vscode/` is not
  ignored here, so the marks and sidecars are committable already and
  only the day log needs excluding.

No pre-commit hook in this repository rewrites the files it is given,
so the `end-of-file-fixer` and `trailing-whitespace` exemptions the
adoption doc describes are deliberately absent; the
`review-marks-pre-commit` audit reports not applicable.

Verified: `./tools/review-tracking.sh scope-orphans` reports every
tracked file either in scope or explicitly excluded, and `status`
reports 451 in scope, 0 reviewed.

### Phase 2: operator setup

Adoption steps 2, 3 and the operator block in step 7. **This phase is
Michael's: it needs repository admin, and one of its steps rotates a
private key shared with every other adopting repository.** Nothing in
Phase 3 works until it is done, and the `prune-reviews` workflow fails
rather than silently committing nothing, so the order matters.

1. Commit signing configured for the clones reviews are made from.
2. A ruleset on `develop` carrying `non_fast_forward` and `deletion`,
   so the branch holding review state cannot be rewritten. Check
   whether the existing merge-queue ruleset (`25711613`) already
   satisfies this before adding another, as shakenfist/shakenfist's
   stricter ruleset does.
3. A `review-marks` environment with a custom branch policy naming
   `develop` alone, created before anything references it so that it
   does not come into being without a policy.
4. Because `develop` requires a pull request, the
   `shakenfist-review-marks` App (id 5538020) installed on the
   repository, its key set as the environment secret
   `REVIEW_MARKS_APP_KEY` in this and in every repository already
   holding it, and added to the ruleset's bypass actors.

Read each setting back as the adoption doc instructs; "admits the
default branch" is not the test for the branch policy.

### Phase 3: steady-state automation

Adoption step 7's files: `.github/workflows/prune-reviews.yml` and
`tools/ci-prune-reviews.sh`, copied byte-for-byte from
`templates/review-tracking/` and verified with `git hash-object`.
Changes to either go to the template, never to the copy. Blocked on
Phase 2.

### Phase 4: CI filters

Adoption step 8, which is the phase with the most repository-specific
judgment in it, because `develop` has a merge queue and required
checks. The trigger-level `paths-ignore` form is unsafe for a workflow
backing a required check: the workflow never starts, so the check never
reports and the merge waits forever. Those need the job-level
`dorny/paths-filter` form instead.

Three classes, three answers, decided by what a check reads rather than
how much of the tree it reads:

* Code-shaped lanes -- the CI tiers in `docs/ci.md`, lint, CodeQL:
  skip review-only changes.
* Content scanners -- `gitleaks-scan.sh`, the bidi/zero-width check: no
  filter of any kind. Review notes are prose, and prose is where a
  secret or a smuggled character would land.
* Whole-tree checks -- the source size ratchet: skip, on a filter of
  their own.

`.vscode/review-scope.toml` stays out of every pull request filter but
CodeQL's: it decides which files are reviewed at all, so narrowing it
is a change that deserves a full run.

### Phase 5: first review session

Burn down enough of the backlog to prove the loop, starting with the
135 files under `_patches/`, and in particular the 19 the stopgap
script flags. The loop is `./tools/review-tracking.sh next`, read, mark
in weAudit, `stamp`, then commit the marks, the sidecars and
`REVIEWS.md` together. A review session is the one kind of change that
may regenerate `REVIEWS.md` in a pull request.

`PLAN-TEMPLATE.md` says "There is no `REVIEWS.md` here, so the third
rule does not yet bite". That note becomes wrong the moment this phase
commits one, and fixing it is part of the phase.

### Phase 6: push audit

This repository has no `PUSH-AUDIT.md`, so this phase says so and
records what was done instead: the checklist from the
`plan-push-audit-phase` shared block applied to the recorded ranges,
plus a `/code-review` of them and a read of every doc page the plan
changed. Fetch first and diff against `origin/develop`; a stale local
`develop` silently widens the diff.

Two questions this repository's blast radius raises, for that
checklist's second and fourth items: `prune-reviews.yml` runs
unattended on a schedule, so confirm it reports its own failures
somewhere a human sees; and confirm that nothing else globbed
`_patches/` in a way the `_patches/*` exclude pattern now shadows.

## Risks and mitigations

| Risk | Mitigation |
|------|------------|
| Deleting orphan patches to shrink the queue breaks patch numbering | Scope excludes them instead; the hazard is recorded in `gen-review-scope.py`'s docstring, where the next person to have the idea will read it |
| The daily rebase stales marks faster than they can be made | That is the mechanism working. `prune` reports what it dropped in its commit message, so the history keeps what the marks no longer say |
| A 451-file backlog makes `review-coverage` hold an issue open for months | Expected and documented in the adoption doc; Phase 5 starts with the patches, which are the files the certification is actually for |
| `prune-reviews.yml` lands before Phase 2 and fails on every run | Phase 3 is explicitly blocked on Phase 2, and the workflow fails loudly rather than committing nothing |
| A branch regenerates `REVIEWS.md` from a stale tree | The `plan-phase-landing` shared block's third rule: only a review session touches it |

## Definition of done

* `pre-commit run --all-files` passes.
* `./tools/review-tracking.sh scope-orphans` reports no orphans, and
  `status` reports a scope that matches `series.yaml`.
* `tools/gen-review-scope.py --check` passes, and fails after an `ORDER`
  changes without regeneration.
* The wrapper, the workflow and `ci-prune-reviews.sh` hash-match their
  templates.
* `prune-reviews` has run green on `develop` at least once and left a
  commit.
* A required check has been confirmed still to report on a review-only
  pull request, rather than never arriving.
* `REVIEWS.md` exists, generated, with at least the patch files marked.
* Shell is shellcheck-clean; Python is wrapped at 120 characters, with
  single quotes for strings and double quotes for docstrings.

## Future work

* Decide the fate of `tools/review-changed-patches.sh` once marks
  exist, per the open question above.
* `docs/patch-editing.md` describes the `.md` review commentary as
  something `open-patch-series.sh` opens. Once review tracking is live
  the commentary is also a reviewed artifact, and that section may want
  to say so.
* `_patches/` is hunkydory's regression corpus. Nothing in this plan
  moves or deletes a patch, but any later proposal to archive the
  orphans has that consumer to consider as well as the allocator.

## Bugs fixed during this work

None yet. The `patch235` absorption described in Situation is a patch
content question for Phase 5's reading, not a tooling bug.

## Back brief

Before executing any step of this plan, please back brief the operator
as to your understanding of the plan and how the work you intend to do
aligns with that plan.
