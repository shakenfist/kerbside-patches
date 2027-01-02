# Editing patch files by hand

The patches in `_patches/` are the source artifact for this repository, so
they get edited directly rather than being regenerated from a working tree.
That means keeping each `@@` hunk header in step with the body you just
changed, which is the fiddly part, and keeping the commit message embedded in
the patch correct, because nothing in the build reads it.

## The hunk header

```
@@ -86,11 +86,12 @@ jpeg_compression = {{ nova_spice_jpeg_compression }}
     │   │    │  │
     │   │    │  └── number of lines this hunk occupies in the new file
     │   │    └───── first line number in the new file
     │   └────────── number of lines this hunk occupies in the old file
     └────────────── first line number in the old file
```

The old count is context lines plus `-` lines. The new count is context lines
plus `+` lines. Text after the closing `@@` is a function-name hint that git
adds for readability; it is not checked.

Two further rules matter in practice:

- A count of exactly 1 is elided, so `-1,1` is written `-1`.
- Creating a file gives `-0,0 +1,N`; deleting one gives `-1,N +0,0`.

## Use the tool

`tools/recount-patch.py` recomputes every header in a patch from its body:

```bash
# See what the corrected patch would look like
tools/recount-patch.py _patches/patch008-use-routable-ip-for-spice-consoles.patch

# Fix the files in place
tools/recount-patch.py --in-place _patches/patch1*.patch

# Fail if any header is stale (this is what pre-commit runs)
tools/recount-patch.py --check _patches/*.patch
```

A pre-commit hook runs `--check` over `_patches/`, so a stale header is caught
before it reaches CI. `tools/test-recount-patch.py` is the test suite; it
builds throwaway git repositories, has git generate canonical patches, damages
them, and requires the recounted result either to match git's own output byte
for byte or to apply cleanly.

## Depends-On footers

A patch's commit message may carry a `Depends-On:` footer pointing at a change
on review.opendev.org that has to land first:

```
Depends-On: https://review.opendev.org/c/openstack/kolla-ansible/+/1005458
```

Nothing in the build reads it. It is there for Zuul, when the patch is pushed
upstream, and for whoever reads the patch next -- which means a wrong link is
invisible here. It only surfaces later as a gate job that waits on the wrong
thing, or a reviewer following the link somewhere unrelated.

`tools/check-depends-on.py` validates them:

```bash
# Every patch, including the Gerrit lookups
tools/check-depends-on.py

# Just the patches one project applies, and the projects it depends on
tools/check-depends-on.py kolla-ansible

# No network (this is what pre-commit runs)
tools/check-depends-on.py --offline _patches/patch182-*.patch
```

`_build/test-apply.sh` runs it over the projects it is about to test, before
cloning anything, so a bad link fails in seconds rather than after a tox run.
`--skip-depends-on-check` turns that off.

The check that earns its keep is **abandoned**. Abandoning a change and
re-uploading it -- the normal response to a change that has gone stale -- keeps
the subject but issues a new change number *and* a new Change-Id, so a link
copied before the re-upload still resolves, still looks right, and can never be
satisfied. The tool reports the status and then finds the open change with the
same subject in the same project, which is almost always the one the footer
meant:

```
_patches/patch182-kolla-ansible-master-check-logs-json.patch:17: Depends-On
https://review.opendev.org/c/openstack/kolla-ansible/+/1005370 is ABANDONED
    "Collect etcd logs with Fluentd." was abandoned, so this dependency can
    never be satisfied.
    The open change with that subject is 1005458:
        https://review.opendev.org/c/openstack/kolla-ansible/+/1005458
```

It also rejects a value that is not a change URL (Zuul deprecated the bare
Change-Id form), a URL whose project is not the change's real project, a change
number that does not exist, and a patch depending on its own change.

## The two copies of a commit message

A patch's commit message lives in the patch itself, indented four spaces
between the header and the first `diff --git`. `tools/extract-commit-message`
writes it out to `<patch>-message` at apply time, because `git commit --file`
needs a file. Many of those generated files are also committed.

That makes two copies of every footer, and they drift: fixing a `Depends-On` in
the patch and forgetting the `-message` beside it leaves a stale link in the
file a human is most likely to read. The offline half of `check-depends-on.py`
compares them, so a committed `-message` has to match the patch it came from.
Regenerate it, or delete it -- the build recreates it either way:

```bash
python3 tools/extract-commit-message _patches/patchNNN-whatever.patch
```

Both tools parse the message through `tools/patch_message.py`, so they cannot
disagree about where the message starts and ends.

## Why getting this wrong is worse than it looks

A header that is **too large** makes git reject the patch, which is loud and
obvious:

```
error: corrupt patch at line 25
```

A header that is **too small** is the dangerous one. git reads exactly as many
lines as the header declares and ignores whatever follows, so the hunk is
silently truncated and the patch applies with the wrong content. Nothing warns
you. This is why the pre-commit check is worth having even though a broken
patch usually fails loudly.

Two patches in this repository were found in this state when the tool was
written: `patch137-horizon-requires-setuptools.patch` was outright corrupt and
`patch097-kolla-ansible-fixed-proxy-cert.patch` had a trailing context line git
was ignoring. Neither was referenced by an `ORDER` file, so neither was
breaking a build.

## The one ambiguous case

A blank line sitting between the last real body line and the next
`diff --git` may or may not belong to the hunk, and the body alone cannot say
— git resolves it by consuming exactly as many lines as the header declares.
patchutils' `recountdiff` guesses wrong here on several of this repository's
patches.

`recount-patch.py` breaks the tie using the header it was given: if ignoring
some trailing blanks makes both sides agree with the declared counts, that was
the original intent and it is preserved. Once you edit the body no
interpretation matches, and it falls back to counting every line — the safe
direction, since an over-large count fails loudly rather than truncating.

## Relationship to patchutils

`patchutils` solves the same problem and is worth knowing about:

```bash
recountdiff broken.patch > fixed.patch   # recompute counts and offsets
editdiff foo.patch                       # $EDITOR, with fixup on save
rediff orig.patch edited.patch           # uses the original as a reference
```

`rediff` can do something `recount-patch.py` cannot: because it sees the
patch before and after your edit, it can tell that you deleted a *context*
line, which is invisible to anything looking only at the final text.

We ship our own recounter anyway because it scores better on this
repository's corpus (175/175 round-tripping unchanged against
`recountdiff`'s 164/175, mostly the ambiguity above) and because it keeps
CI free of an apt dependency.

## Release-specific copies

The same patch is often listed in several `ORDER` files, for example
`kolla-ansible`, `kolla-ansible-2024.1` and `kolla-ansible-2025.1`.
`_build/find-patch-usage.py <patch>` lists them: `used_by` are the series
that apply it and `held_by` those whose `ORDER` line is commented out, which
still intend to push it. Only series `series.yaml` names are counted, and a
patch named in an `ORDER` comment that is prose rather than a held line is
not a use. When a patch fails in one release, there are two ways to fix it:

* **Modify in place** when the patch is used by only one project, or
  every project using it tracks the same upstream branch (the same
  `repo` and `source_branch` in their `config.yaml`). The main
  `kolla-ansible/` series and the `kolla-ansible-deployer/` and
  `kolla-ansible-kerbside/` series are all `master`, so a patch they
  share fails identically in each and gets one edit, never a copy.
* **Create a copy** when a user on a different upstream branch needs
  the patch left as it is. Give the copy the next free number
  (`_build/get-next-patch-number.py`, which also checks open PRs), name
  it for the release's codename, point the `ORDER` file of every series
  on the failing branch at it, and leave the original alone for the
  other releases.

Copies are named `patch{number:03d}-{project}-{codename}-{description}.patch`,
for example `patch118-kolla-ansible-epoxy-compressed-zstd.patch`. The
codenames come from `_build/release-names.yaml` (2025.1 is `epoxy`,
2026.1 is `gazpacho`, and `master` stays `master`).
`_build/analyze-shared-patches.py <results.json>` makes this decision
for a set of failures from `test-patches-for-ci.sh`, and suggests names.
Its output lists the other users of each failing patch split into
`same_source_users` and `other_release_users`, and for a copy the
`copy_for` list of series whose `ORDER` should point at it.
`tools/test-analyze-shared-patches.py` pins which way each case falls.

## Independent patch series

A fix that is going upstream on its own, unrelated to the rest of our
stack, gets its own series directory rather than a line in the
project's main `ORDER`: `neutron-import-time-config-check/`,
`kolla-magnum-setuptools-pin/` and `kolla-ansible-json-logging/` are
examples. Its `config.yaml` differs from the main series in three keys:

| Key | Set to | Why |
|-----|--------|-----|
| `release` | a name of its own, e.g. `master-neutron-import-time-config-check` | `assemble-source.sh` builds every series whose release matches the build's, so sharing `master` would pull it into image builds |
| `destination_branch` | a short name for the class of problem, e.g. `import-time-config` | `repush-openstack.sh` runs `git review` from this branch, and git review uses the branch name as the Gerrit topic |
| `skip_rebase` | `false` (or absent) | see below |

Creating the series also means adding it to `series.yaml`, which lists
every series under the project it patches. Each entry has a `status`:
`push` (keep it on Gerrit; `repush-openstack.sh` pushes it), `hold`
(pushable, but not now) or `carry` (downstream only, never pushed).
`after` lists the series that must be on Gerrit before this one is
pushed, because its patches carry a `Depends-On` for one of theirs; a
`note` is free text. `tools/series.py list --ordered` prints the series
in push order. The `check-series-index` pre-commit hook fails when a
series directory has no entry, an entry has no directory, or an `after`
names a missing series or forms a cycle.

A series that carries no patches, and is there only so the build pins a
repository it does not patch, sets `pin: true`:
`ansible-collection-kolla` is the one example. An empty `ORDER` is
expected of it.

A series that is a discussion starter rather than a change ready for
review sets `wip: true` as well. `repush-openstack.sh` then pushes it
with `git review --wip`, so every change in the series lands in Gerrit
marked work in progress, and reviewers are not asked for votes. Gerrit
keeps that state on later patchsets pushed without the flag, so removing
the key is not enough to take a series out of work in progress: push it
once with `git review --ready`, or press "Start Review" on each change.

`skip_rebase: true` stops `test-patches-for-ci.sh` -- and so the daily
rebase and its Claude fixer -- from applying the series. It does not
stop `bump-source-shas.sh` moving the series' `source_sha` when the SHAs
are bumped. Set it only on a "wave" directory whose every patch is also
listed by a series that is tested; on an independent series it means the
pin moves while nothing checks that the patches still apply.

Several series can patch the same repository. The daily changelog
lists each repository and commit range once, whichever series reaches
it first.

### Retiring a series

A series ends by merging. Each patch merges upstream on its own, stops
applying, and the daily rebase's fixer drops it from the `ORDER` files
that list it. When the last patch goes, the series is finished, and
what is left behind applies nothing while its `config.yaml` pins a
`source_sha` that every SHA bump moves again.

`tools/reap-empty-series.py` reaps it: the directory, the `series.yaml`
entry, the project it was filed under if no other series is left there,
and the series' name in every `after` that waited for it to reach
Gerrit. `rebase-with-claude.sh` runs it, so the daily rebase's pull
request carries the removal, and the names it reaped are in
`reaped-series.txt` in the output directory. Run it by hand after
emptying an `ORDER` yourself, rather than deleting a directory and
hand-editing the index:

```bash
tools/reap-empty-series.py            # what would go, and what waits on it
tools/reap-empty-series.py --apply    # delete it; then commit
```

It leaves git alone, so review and commit the deletion yourself. A
series with `pin: true` is never reaped, and the `check-series-index`
hook fails on any other series whose `ORDER` lists no patches, so a
series cannot sit empty unnoticed -- which is how `neutron-timecost-fix`
stayed in the tree for three days after its one patch merged. The patch
files themselves stay in `_patches/`: that directory is a pool with a long history, and most of
what is in it is no longer listed by any `ORDER`.

One piece of work can span several repositories, for example
telemetry in devstack followed by fixes in oslo.privsep and neutron.
Give each repository its own series named
`<repository>-<topic>-<NNN>`, where the shared topic marks them as a
group and `NNN` only names the series: `devstack-privsep-memory-001`,
`oslo.privsep-privsep-memory-002`, `neutron-privsep-memory-003`. The
push order is the `after` links in `series.yaml`, not the number; a
series numbered 014 once had to be pushed before 007. Give them all
the same `destination_branch` so they share a Gerrit topic. Put a
cross-series `Depends-On` only on the root patch of the later series,
and name the series it depends on in `after`.

## Review commentary

Most patches should be understandable from their commit message alone.
Sometimes a reviewer needs context that does not belong in the message: how
the problem was found, the evidence, design alternatives that were weighed,
or related work that is deliberately left out. Typical cases are a fix in a
project we do not usually contribute to, or a race found through another
project's tests. For those, write a review comment next to the patch, in a
file with the patch's own stem and a `.md` extension:

```
_patches/patch259-oslo.service-master-loopingcall-restart-after-wait.patch
_patches/patch259-oslo.service-master-loopingcall-restart-after-wait.patch-message
_patches/patch259-oslo.service-master-loopingcall-restart-after-wait.md
```

The file opens with a short header:

- **Status:** `draft`, or `posted on PS<N>, <date>`.
- **Change:** the project and the Change-Id.
- **Post:** when the comment should be posted.

Everything after a `---` line is the comment itself, written as Gerrit
Markdown. Nothing posts the comment automatically: Mikal posts it and
then updates the status line. If a new patchset changes something the
comment describes, revise the comment before posting it again.

The comment complements the Launchpad bug rather than repeating it. The bug
says what is broken and how to see it. The comment explains the patch to its
reviewers, and links the bug.

These files are Markdown outside `docs/plans/`, so the
`docs-line-references` pre-commit hook applies to them. Refer to code by
function name, or by a link pinned to a commit, not by file and line number.
`tools/open-patch-series.sh` opens the comment next to its patch, and the
patch tools ignore it, because they only read `.patch` and `.patch-message`
files. `tools/review-changed-patches.sh` opens it too, for the narrower job
of re-reading what moved since the last repush.

## Re-reading before a repush

A repush uploads each patch as it stands now. Between repushes the daily
rebase refreshes patches that stopped applying, and a session may have
edited one while addressing review, so the patch going to Gerrit is not
always the patch that was last read.
`tools/review-changed-patches.sh --machine-only` lists the patches of the
active series that a machine-assisted commit touched and opens each one, so
they can be re-read before `repush-openstack.sh` runs. Without
`--machine-only` the window catches every patch
`repush-openstack.sh --update-patches` rewrote last time as well, which on a
busy fortnight is most of them.

## Linter issues

Kolla-Ansible runs `tox -elinters`, which includes ansible-lint. The common
one is `name[missing]` — every Ansible task needs a `name:`. Adding that line
changes the hunk's new-side count, so recount afterwards.

Verify a patch really applies with:

```bash
./_build/test-apply.sh --skip-tests kolla-ansible
```
