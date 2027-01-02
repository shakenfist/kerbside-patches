# Code review tracking

A repush uploads each patch as it stands now, not as it stood when it
was last read. The daily rebase refreshes patches that stopped
applying, and sessions edit them while addressing review, so the patch
going to Gerrit is not always the patch somebody read. This repository
therefore records what has been reviewed, using the review tracking
from [shakenfist/development](https://github.com/shakenfist/development)
— `docs/code-review-tracking.md` there is the reference for the tooling
itself, and this page covers only what is particular here.

Adoption is in progress; `docs/plans/review-tracking-adoption.md`
tracks what is done and what is not.

## What is under review

`.vscode/review-scope.toml` says which files are in scope. It is
**generated** by `tools/gen-review-scope.py` from `series.yaml` and the
`ORDER` files — edit the generator, not the config. The `review-scope`
pre-commit hook fails when the two disagree.

`include` is empty, so every tracked file is in scope unless something
excludes it. A new kind of file therefore joins the review queue by
default, and leaves it only because somebody decided it should.

Three things are excluded:

- `data/*` — layer and CI reporting data written by
  `collect-layer-data.py` and the data PR workflows. Reviewing a
  machine's measurements would attest to the collector.
- `docs/plans/*` — a point-in-time record of what was intended. When a
  plan retires, its reasoning moves into the docs that are reviewed.
- `_patches/*`, then a re-include for every patch an `ORDER` still
  names, with its `.patch-message` and its `.md` review commentary.

A held patch — an `ORDER` line commented out so a repush skips it —
stays in scope. It is a patch waiting to be pushed, not one that is
finished with.

## Why the orphans are not simply deleted

Most of `_patches/` is patches that merged upstream or were abandoned,
dropped from their `ORDER` but left on disk: most of the `.patch` files
(`./tools/review-tracking.sh status` has the current figures). Deleting them would be the obvious way to shrink
the review queue, and it would break patch numbering.

`_build/get-next-patch-number.py` allocates the next number from the
highest `patchNNN` in `_patches/`. Deleting any orphan numbered above the
highest live patch therefore lowers the ceiling and hands the next
allocations numbers already spent on merged changes, Gerrit topics and
`data/layers`. Moving them to a
subdirectory has the same effect until that glob is widened.

Excluding them from review scope achieves what deleting them was for,
and costs nothing. `_patches/` is also hunkydory's regression corpus,
which any later archival proposal has to consider as well.

## Running a review session

```bash
./tools/review-tracking.sh next          # opens the next unreviewed file
# read it; in weAudit: Mark File as Reviewed
./tools/review-tracking.sh stamp         # record the blob SHA; regenerates REVIEWS.md
git add .vscode/*.weaudit* REVIEWS.md
```

`next` takes a path to narrow the pick, so `next _patches` works
through the patches and nothing else.

A review session is the one kind of change that may regenerate
`REVIEWS.md` in a pull request. Any other branch leaves it alone: the
`prune-reviews` workflow heals it on the next push to `develop`, and
pruning from a branch compares stamps against the branch tip, which
drops marks for the files the pull request itself touched while keeping
marks `develop` has already pruned.

## Before a repush

Until the review backlog has been worked off, use
`tools/review-changed-patches.sh --machine-only`, which lists the live
patches a machine-assisted commit touched inside a window and opens
each one. It records nothing — it is the stopgap until the marks can
answer the same question exactly, by content rather than by date.

Once marks exist, `./tools/review-tracking.sh status` is the real
answer: it reports which in-scope files carry a currently-valid mark
and which have gone stale since they were stamped.
