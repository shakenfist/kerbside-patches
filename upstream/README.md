# Non-OpenStack upstream series

This tree carries patch series against upstreams outside OpenStack --
today, qemu, the Linux kernel, Open vSwitch and spice-server. The
qemu, Linux and spice-server series came out of building
[Kerbside](https://github.com/shakenfist/kerbside); see
[docs/plans/upstream-series.md](../docs/plans/upstream-series.md) for
the plan the qemu and Linux series were built from and its current
phase, and [spice/README.md](spice/README.md) for spice-server. The
Open vSwitch patch came out of
[docs/plans/privsep-memory.md](../docs/plans/privsep-memory.md).

## How this differs from `_patches/`

`_patches/` holds OpenStack patches as individually numbered files
(`patchNNN-description.patch`, tracked in each project's `ORDER` file)
that the build pipeline applies and rewraps at build time. A series
here is different in kind: it is developed and reviewed as a unit --
v1, v2 and so on, with a cover letter -- and mailed or carried whole,
the way `git format-patch` produces it and `git am` expects it. Splitting
it into numbered files would lose that shape for no benefit, since
none of the OpenStack build tooling should be touching these series
anyway.

That tooling finds projects with `find . -maxdepth 2 -name config.yaml`
(`_build/assemble-source.sh`, `_build/bump-source-shas.sh`,
`_build/test-patches-for-ci.sh`, `_build/imagebuild.sh`) or a
`*/config.yaml` glob (`tools/rebase-with-claude.sh`), and matches patch
hooks on `^_patches/`. Everything under `upstream/` sits one level
deeper than that discovery expects (`upstream/<project>/config.yaml`,
not `./<project>/config.yaml`), so none of it is visible to those
tools. Run `find . -maxdepth 2 -name config.yaml` after adding a new
project here to confirm the set of depth-2 projects has not changed.

## Layout

```
upstream/
  README.md            this file
  <project>/
    config.yaml         repo, branch, base_sha, disposition, ...
    series/vN/          git format-patch output, cover letter included;
                        may also hold submission notes as markdown
    rig/                guest sources, run scripts, analysis tools
    results/            summary tables (curated, small; not raw captures)
    followups/          (optional) drafted mails that follow a posting,
                        such as a ping or a stable backport request
```

`series/` keeps every mailed version (v1, v2, ...), not just the
current one, as a record of how the series developed; `config.yaml`'s
`current_series` says which one is live. A series may also keep a
markdown note beside its patches for what a submission needs to say but
a commit message should not carry -- the decisions still open, the
upstream's own policy on AI assistance, and the facts about other
people's trees to re-check before sending. `linux/series/v1/BUG-REPORT.md`
is the example. Nothing globs markdown there, so it does not disturb
`git am series/vN/*.patch`. `results/` holds only
summary tables generated from a run, in the tens of KB at most -- raw
captures (qemu traces, pcaps, serial logs) run to hundreds of MB per
run and are not committed; the rig regenerates them. `rig/` scripts
resolve their own inputs relative to themselves (or via env var
overrides, documented in each script's header) rather than any
absolute or scratch path, so a checkout of this repository is
sufficient to know what a script needs.

## `config.yaml` keys

| Key | Meaning |
|-----|---------|
| `repo` | The canonical upstream repository URL. |
| `branch` | The branch this series is developed against. May be a `repo#branch` pair when it differs from `repo`, e.g. Linux's `drm-misc-next` living in a separate tree from Torvalds' `linux.git`. |
| `base_sha` | The full 40-character commit SHA the current series was last verified to `git am` cleanly onto. |
| `current_series` | Which `series/vN/` directory is the one to apply. |
| `disposition` | `carry` (kept downstream, not submitted upstream) or `submit` (mailed upstream; see the project's own notes below). |
| `submitted` | (optional) when `current_series` was mailed upstream, the list it went to, and the archive URL of the posting. Absent until a series has been sent; it is the authority for the send date and `Message-ID:`, because `git send-email` rewrites both and the stored patch file keeps whatever `git format-patch` wrote. |
| `also_applies_to` | (optional) other refs the series was confirmed to also apply to cleanly, each with the base SHA tested and the `repo` to fetch it from -- which matters when the ref lives in a different tree, e.g. Linux stable tags are in `stable/linux.git`, not `torvalds/linux.git`. Informational only. |

## Per-project status

### qemu -- carried downstream

qemu's [`docs/devel/code-provenance.rst`](https://www.qemu.org/docs/master/devel/code-provenance.html)
declines contributions believed to include or derive from AI-generated
content, and names Claude specifically. This series was developed with
Claude's help (see the `Co-Authored-By` trailers in
`qemu/series/v2/*.patch`), so it is not submitted upstream. It is
carried downstream (`disposition: carry`) while Michael gets more
familiar with qemu's ui/ code and can consider rewriting it by hand.
Whether that is ever worth doing also depends on kerbside's
son-of-SPICE spike (a Rust SPICE server on qemu's D-Bus display, which
would bypass `ui/spice-display.c` entirely for Kerbside's own use,
though Nova and oVirt deployments would still run in-qemu SPICE).

## Licensing of what `upstream/` carries

Each series is a derivative work of the project it patches and carries
that project's licence, not this repository's:

| Series | Licence | Why |
|--------|---------|-----|
| `qemu/` | GPL-2.0-or-later | Patches against qemu, and `rig/bench/bench.c` transcribes qemu's `qemu_spice_create_update()`. |
| `spice/` | LGPL-2.1-or-later | Patches against spice-server. |
| `linux/` | GPL-2.0-only | Patches against the kernel. |

The rigs beside each series are covered by the same licence as the series
they exercise, because each reproduces or links against that project's
code. Add an SPDX identifier to any new rig file that does.

### linux -- submitted by Michael, awaiting review

The kernel's
[`Documentation/process/coding-assistants.rst`](https://docs.kernel.org/process/coding-assistants.html)
accepts AI-assisted patches, and requires that a human take
responsibility for the change with their own `Signed-off-by`; it states
that an AI agent **must not** add one. `Documentation/` documents **no**
`Assisted-by:` trailer: `1e035297ffda` ("docs: remove Assisted-by
references", v7.4-rc1) deleted it from `coding-assistants.rst` and
`submitting-patches.rst` and dropped its handling from `checkpatch.pl`,
which now reports an error for `Assisted-by: LLM`. Disclosure instead
goes in prose, per `Documentation/process/generated-content.rst`. So
`linux/series/v1/0001-*.patch` carries **no** `Assisted-by:` trailer and
discloses the tool use in its `Notes:` block. It was staged behind a
`[Sender: ...]` marker and with **no** `Signed-off-by`, both of which
Michael added or removed by hand before sending -- the sign-off is his
attestation that he wrote or reviewed the patch and has the right to
submit it under the kernel's license, so only he can add it, and the
kernel states an AI agent must not. Both are now present in the staged
patch, because it is the text that was sent (`config.yaml`'s
`submitted` block), so it no longer has the property of being
unmailable by accident; a v2 restages from those same two absences.
The tag survives as a minority convention (427 of 4680 non-merge
mainline commits since 2026-10-20), so dropping it is a close call;
[`linux/series/v1/BUG-REPORT.md`](linux/series/v1/BUG-REPORT.md) argues
it both ways. Recipients came from `get_maintainer.pl` and were derived again at
send time rather than baked into the patch: the five DRM misc
maintainers, with dri-devel, LKML, the `Fixes:` commit's author and
Zack Rusin for vmwgfx on Cc. The virtio-gpu maintainers are
deliberately **not** among them -- `get_maintainer.pl` does not emit
them, because the patch touches no virtio file, and in mainline it
asks nothing of them; adding them by hand would only be right for a
submission that also asked for the virtio-gpu backport.
`stable@vger.kernel.org` was not mailed either, since the `Cc: stable`
trailer asks for a backport once the patch is in mainline rather than
now. Mainline has carried a narrower, virtio-gpu-only fix for the same
underlying bug since v7.4 (`a9cc9905ddb7`, with no stable tag, so no
stable branch has it and `vmwgfx` is unfixed everywhere); a single
patch needs no cover letter, so that argument is made in the commit
message and the `Notes:` block instead. With no reply by 2026-12-20 (local date, AEDT),
[`linux/followups/`](linux/followups/) stages a stable request for that
virtio-gpu pair and a ping on the v1 thread.

### openvswitch -- to be submitted by Michael

Open vSwitch's `Documentation/internals/contributing/submitting-patches.rst`
allows AI-assisted patches, disclosed with an `Assisted-by:` tag (model
name, then tool name), with the author responsible for the DCO through
their `Signed-off-by`. `openvswitch/series/v1/0001-*.patch` (python-ovs's
poller stops importing eventlet) carries both; Michael reviews it and
sends it to dev@openvswitch.org with `git send-email`, as
`openvswitch/README.md` describes.

### spice -- to be submitted by Michael

spice-server has no written policy on AI-assisted patches, but its
history accepts them: 56 commits on master since 2026-02-09 carry a
`Co-Authored-By: Claude` trailer (to adeb620a04, 2026-10-29). Its maintainer
wrote 54 of them, and two other authors one each (9d6be696 and
4ff6e95f). So, unlike qemu, the series is `submit`. The patches in
`spice/series/v1/` carry `Assisted-by: Claude Opus 5.5` and no
`Signed-off-by`, which the Linux series also withholds for the same
reason (the Linux series discloses in prose instead of a trailer; see
above): Michael reviews it, adds his
own `Signed-off-by`, and sends it, either as a merge request on
gitlab.freedesktop.org or to the spice-devel list, which
spice-server's `README` names for patches. `spice/README.md` has the
recipe, and notes that spice-server's own AI-assisted commits use a
`Co-Authored-By:` trailer, which the sender may convert to.

## How to verify a series applies

```
git clone --shared <repo> /tmp/verify-<project>
cd /tmp/verify-<project>
git fetch origin <base_sha>
git checkout <base_sha>
git am /path/to/upstream/<project>/series/<current_series>/*.patch
# excluding the 0000-*cover-letter*.patch, which git am will otherwise
# choke on -- it has no diff.
```

`--shared` avoids re-fetching the whole history when a local mirror or
`/srv/src-reference` clone is available; drop it to work from a
throwaway clone instead. A clean `git am` of every patch in order is
the acceptance bar; phase 2 of
[docs/plans/upstream-series.md](../docs/plans/upstream-series.md) adds
a script and a scheduled check that automates this against the
project's moving branch.
