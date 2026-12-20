# `ignore_damage_clips` is sticky: the bug, and what sending it involves

Working notes for submitting `0001-drm-atomic-state-helper-*.patch`. The
patch's own commit message and `Notes:` block are the technical record,
written for the list; this file is what does not belong in a commit message --
the open decisions, what to re-check before sending, and what upstream policy
requires. **Sent to dri-devel on 2026-11-30**; "Status" at the end has the
posting and what has come back. The re-check questions below are kept for a
v2.

Facts about other people's trees go stale. Everything below was checked on
**2026-11-26** against mainline `4dce97c6c265` (v7.4-rc4+), `drm-misc-next`
`479e381e77dc` and `drm-misc-fixes` `1c986bc5918c`, plus a lore search; the
stable-branch facts on **2026-11-28**; and individual bullets carry a later
date of their own where they have one. "Before sending, re-check these" holds
each question and how to ask it again.

## The bug

`__drm_atomic_helper_plane_duplicate_state()` copies a plane's state and then
clears the fields that describe one commit only -- `fb_damage_clips`,
`color_mgmt_changed`, the fence, the commit. `ignore_damage_clips` was added
beside `fb_damage_clips` as another per-commit hint, but it is never cleared,
so once a driver sets it, every later state duplicated from that one inherits
it.

| | |
|---|---|
| Introduced by | `35ed38d58257` ("drm: Allow drivers to indicate the damage helpers to ignore damage clips"), v6.8; itself tagged `Cc: stable # v6.4+` and backported to 6.6.y in v6.6.15 |
| Affected drivers | `vmwgfx` from 6.12.y on, including current mainline (6.6.y's `vmwgfx` does not set the flag); `virtio-gpu` before v7.4, hence on every stable branch that has the flag |
| Affected versions | mainline v6.8 onwards, and 6.6.y from v6.6.15; hence the patch's `Cc: stable # v6.6+` |
| Fix | one line in the helper, plus kernel-doc saying the flag is per-commit |

The two affected drivers set the flag only to `true`, and only when the
framebuffer attached to the plane changes. On most systems the first such
change is the initial modeset, so from that moment every commit on the plane
ignores its damage clips and `drm_atomic_helper_damage_iter_init()` reports
the whole plane as damaged -- whether or not the framebuffer changed again.

Clearing the flag on duplication restores what both drivers meant rather
than changing it. `vmwgfx_kms.c`'s own comment gives the condition as the
framebuffer having "changed since the last plane update (page-flip)", because
uploads are done per buffer -- a fact about that one commit, which the sticky
flag silently extends to every later one. With `virtio-gpu` fixed in v7.4,
`vmwgfx` is the only mainline driver whose behaviour the patch changes, and we
can only build-test it, so this is the argument a DRM reviewer will want; it
is worth a sentence in the commit message if the list asks.

Four other drivers touch the flag, and none of them is hurt by the
stickiness, which matters because the patch's claim that no driver relies on
the flag persisting has to hold for all of them:

| Driver | Use | Exposure |
|---|---|---|
| `gud` | sets `true` from the per-device `GUD_DISPLAY_FLAG_FULL_UPDATE` flag, on every check | none: the device flag does not change, so the value is the same every commit |
| `virtio-gpu` (v7.4+) | assigns `fb changed && bo->dumb` on every check | none: reassigned every commit |
| `drm/ms91xx` (on the list, v2 2026-11-04) | assigns `fb changed \|\| needs modeset` on every check | none, same reason -- a new driver that got it right |
| `amdgpu` | honours the flag (`ac11060c6d49`, v7.2, backported to 6.6.y/6.12.y/6.18.y/7.1.y -- every live branch that has the flag) | none: it never sets it |

An i915 patch to honour the flag was resent to the list on 2026-11-24. More
consumers honouring the flag is the main thing that has changed since the
patch was drafted in September 2026: the flag's lifetime matters to more code
than it did, which is the argument for the kernel-doc half of the patch.

## Why we care

Kerbside relays SPICE from hypervisor guests, and a guest reporting full-plane
damage is the difference between sending a cursor-sized update and sending the
screen. On `virtio-gpu` the flag turns every `DRM_IOCTL_MODE_DIRTYFB` on a
dumb buffer into a full-plane transfer and `RESOURCE_FLUSH`: with a 1280x800
buffer and a client dirtying a 480x360 region per frame, qemu receives a
1280x800 flush every frame instead of a 480x360 one. That is what the guests
we actually relay from -- stable kernels -- still do.

This is the kernel half of a wider display-path investigation; the qemu half
is the series in `../../../qemu/`, which is carried downstream rather than
submitted.

## What upstream already has, and why this patch is still worth sending

`a9cc9905ddb7` ("drm/virtio: Recalculate ignore_damage_clips on every
update") and its prerequisite `730f8554f35c` landed in **v7.4-rc1**. They
recompute the flag on every atomic check in `virtio-gpu` alone, and carry no
`Fixes:` tag and no stable tag. So:

- `virtio-gpu` is fixed in mainline from v7.4;
- every stable branch that has the flag still has it sticky. Those are 6.6.y
  (v6.6.163; the flag arrived in v6.6.15), 6.12.y (v6.12.119), 6.18.y
  (v6.18.65), 7.2.y (v7.2.15) and 7.3.y (v7.3.6), plus the end-of-life 7.1.y
  (v7.1.13): `virtio-gpu` on each still assigns the flag inside
  `if (old_plane_state->fb != new_plane_state->fb)`, and nothing resembling a
  backport of either commit has been posted for stable review. 5.10.y, 5.15.y
  and 6.1.y predate the flag and are not affected. This list is what
  "every stable branch" means everywhere else in this note and in the patch;
- `vmwgfx` is not fixed anywhere, including current mainline and
  `drm-misc-next`, and nothing is pending for it on the list, so it is now the
  whole of the *mainline* case for this patch;
- the next driver to use the flag inherits the same trap, which is what the
  kernel-doc half of this patch is for -- though the last two drivers to use
  it (`gud`, `drm/ms91xx`) both wrote code that is immune to it.

A one-line change in the shared helper covers all four points at once, and is
a safer thing to ask stable to take than a two-commit driver series.

## Evidence

Measured on a Debian 6.12.101 guest whose `virtgpu_plane.c` still sets the
flag only on framebuffer change, with `drm_kms_helper.ko` rebuilt against the
guest kernel's own ABI and `virtio-gpu.ko` left stock. A static test program
drew into a 1280x800 dumb buffer and called `DRM_IOCTL_MODE_DIRTYFB` on a
480x360 region at 30 fps, plus an 80x28 region once a second. Over about
twelve seconds of qemu `virtio_gpu_cmd_res_flush` traces:

| Module | Flushes | Shape |
|---|---|---|
| Unpatched | 380 | every one 1280x800+0+0 |
| Patched | 381 | 362 x 480x360+437+241, 13 x 80x28+24+740, 5 x 1280x800 (modeset and initial full dirty), 1 x 8x16 |

`../../rig/` rebuilds the module and runs the trace; `../../results/README.md`
has the full A (stock) / B (rebuilt, unpatched) / C (rebuilt, patched)
comparison.

Two limits on this evidence, both of which the submission should state
plainly:

- **`vmwgfx` is build-tested only** -- we have no vmwgfx hardware or guest,
  as the patch's `Notes:` says.
- **The virtio-gpu demonstration cannot be reproduced on current mainline**,
  because v7.4 reassigns the flag in the driver on every check. It reproduces
  on every stable branch that has the flag (6.6.y onwards), which is where it
  matters to us;
  on v7.4+ the remaining exposure is vmwgfx, which we cannot measure. A
  reviewer who asks "does this still happen on a recent kernel?" needs that
  answer, not the 6.12 numbers alone.

The patch was re-verified on 2026-11-26 against `drm-misc-next`: `git am`
clean, `allmodconfig` x86-64 build of `drivers/gpu/drm/` warning-free (so
`vmwgfx` still compiles with the kernel-doc change), `scripts/kernel-doc` clean
on `include/drm/drm_plane.h`, and `checkpatch.pl --strict` clean apart from the
deliberately absent `Signed-off-by`.

## The three ways to send this

A decision for us, not something to settle in the patch as drafted:

1. **The core helper fix, as drafted.** Fixes every driver and stable branch
   at once, documents the flag's lifetime, and is one line for stable. The
   risk is scope: a maintainer may not want a core helper changed for one
   remaining mainline driver, now that `virtio-gpu` is fixed in v7.4.
2. **A `vmwgfx`-only change**, mirroring what `a9cc9905ddb7` did for
   `virtio-gpu`, plus a separate request that the `drm-misc-next` pair be
   backported to stable. Narrower and likely the easier sell, but it leaves
   the helper's trap in place for the next user of the flag, and asks stable
   for two commits instead of one.
3. **Neither patch: just ask for the backport.** Cheapest, fixes only
   `virtio-gpu`, leaves `vmwgfx` broken. Mentioned for completeness; the
   `vmwgfx` exposure is real, so this is probably not enough.

The patch as drafted takes option 1 and names option 2 in its `Notes:`, so
the list can push back. That seems the right opening move: it is easier to
narrow a submission after review than to widen one.

## What the kernel asks of an AI-assisted patch

**The `Assisted-by:` tag no longer exists.** `1e035297ffda` ("docs: remove
Assisted-by references", v7.4-rc1, 2026-10-14) removed it from
`coding-assistants.rst` and `submitting-patches.rst`, dropped its handling
from `checkpatch.pl`, and removed it from the translations. The reasoning in
that commit: about 10% of 7.3 commits carried the tag while actual LLM use was
far wider, so its presence or absence told a maintainer nothing. The Maintainer
Summit's view was that how a patch was made belongs in the **cover letter**,
where it can be described, rather than in a trailer.

What remains in force:

- `Documentation/process/coding-assistants.rst` still requires a human
  `Signed-off-by` and full human responsibility for the patch.
- `Documentation/process/generated-content.rst` (unchanged) asks for
  transparency in cover letters and changelogs: which tools, the prompts or a
  summary of them, which parts of the content the tool produced, and how the
  result was tested. It also states plainly that maintainers may reject
  tool-generated work outright or demand extra scrutiny.

The patch therefore carries **no `Assisted-by:` trailer**, and the disclosure
lives in the `Notes:` block below the `---`, which reviewers see and the git
history does not. That placement follows the Maintainer Summit's reading:
how a patch was made is cover-letter material, and for a single patch with no
cover letter the `Notes:` block is where cover-letter material goes. It does
mean the disclosure is gone once the patch is applied. If
`generated-content.rst`'s "changelogs" is read as the commit message itself,
move the paragraph above the `---`; that is the sender's call, and either
placement is defensible.

This reverses the earlier call, made in the phase 6 audit, which saw the same
removal commit, read the tag as surviving convention, and kept
`Assisted-by: LLM`; [`../../../README.md`](../../../README.md)'s "Per-project
status" now records the current decision. Two facts decided it the other way
on 2026-11-26, and both are worth re-checking, because the call is close:

- `checkpatch.pl --strict` now reports `WARNING: Non-standard signature:
  Assisted-by:` **and** `ERROR: Unrecognized email address: 'LLM'` for the
  tag, because `1e035297ffda` removed its special handling. A patch that
  trips a checkpatch error invites a bot reply before a human reads it.
- The convention is real but shrinking and no longer uniform: 427 of 4680
  non-merge mainline commits since 2026-10-20 carry the tag (240 of them as
  exactly `Assisted-by: LLM`, the rest naming a model or tool), and 34 of 517
  `drivers/gpu/drm` commits in `drm-misc-next`. It is a minority practice
  with no documented form, against a documented request for prose disclosure.

If the tag goes back in, put it back as `Assisted-by: LLM` -- still the
commonest form -- and expect the two checkpatch complaints.

The disclosure paragraph in the patch's `Notes:` names the tool and says what
it was asked to do and what it produced, as `generated-content.rst` asks. If
the series grows a cover letter, the paragraph moves there. It ends in
Michael's voice -- "I reviewed the change and the measurement" -- which is his
statement to make, not ours, so it opens with a bracketed `[Sender: ...]`
marker. **The marker is deliberate**, like the missing `Signed-off-by`: it
comes out by hand, once he has read the paragraph and adopted or rewritten
it, so an accidental send cannot carry an attestation he has not made.

The patch was also **deliberately staged with no `Signed-off-by`**, which no
later automated pass should have "fixed": the sign-off is Michael's
attestation that he wrote or reviewed the change and has the right to submit
it under the kernel's licence, so he added it by hand before sending, and its
absence was what stopped the staged patch being mailable by accident.

It went in below the `---` first, inside the `Notes:` block, which looks
right and is not. `git am` discards everything after the separator, so
applying the patch produced a commit whose message ended at the `Cc: stable`
trailer with no attestation in it at all -- and `checkpatch.pl --strict` does
not catch it, because it counts the misplaced line and then reports no
missing sign-off. It belongs in the trailer block above the `---`, which a
`git am` of the result confirms. A v2 restages without it.

## Before sending, re-check these

Everything in this section is a fact about other people's trees and will go
stale. Each answer below is as of **2026-11-26**, with the check that produced
it.

- **Has `a9cc9905ddb7` picked up a stable tag, or been backported?** No. It
  landed in v7.4-rc1 with no `Fixes:` and no stable tag, no stable-review
  posting exists for it or for `730f8554f35c`, and no `linux-*.y` branch
  contains either. Re-check with
  `git show $b:drivers/gpu/drm/virtio/virtgpu_plane.c | grep -B2 ignore_damage_clips`
  for each live stable branch, plus a lore search for the two subjects.
- **Which stable branches have the flag at all?** 6.6.y onwards, as listed
  under "What upstream already has". `git grep -c ignore_damage_clips $b --
  include/drm/drm_plane.h` for each branch in kernel.org's `releases.json`
  answers it; a new hit on an older branch, or a newly live branch, changes
  the patch's `Cc: stable # v6.6+` and its `Notes:`. The patch applies, with
  offsets, to 6.12.y, 6.18.y and 7.3.y, but **not to 6.6.y**: its
  `__drm_atomic_helper_plane_duplicate_state()` ends at `fb_damage_clips`,
  with no `color_mgmt_changed` line, so the hunk's context misses. Expect
  stable's "failed to apply" mail for 6.6 and answer it with the same
  one-line insertion after `state->fb_damage_clips = NULL;`.
- **Has `vmwgfx` been fixed separately?** No.
  `vmwgfx_kms.c`'s `if (old_fb != new_fb) new_state->ignore_damage_clips = true;`
  is identical in mainline, `drm-misc-next` and `drm-misc-fixes`, and a lore
  search for `ignore_damage_clips AND vmwgfx` turns up no patch. If this
  changes, only the kernel-doc and future-proofing half of this patch
  survives, which is probably not worth a submission on its own.
- **Do the recorded base SHAs still apply?** Yes. `config.yaml` now records
  `drm-misc-next` `479e381e77dc` plus `drm-misc-fixes` `1c986bc5918c`,
  mainline `4dce97c6c265` and stable `v6.12.119`; the patch `git am`s onto all
  four without fuzz. The original base `2302669bb4b5` is still an ancestor of
  `drm-misc-next`, so that branch has not been rewound. Re-verify against
  current `drm-misc-next`, since that is where DRM core patches go.
- **Who are the recipients?** Nine addresses, derived on **2026-11-30**
  against `drm-misc-next` `5ce32a0c94a8`. `scripts/get_maintainer.pl` on the
  patch, in a `drm-misc-next` checkout, gives the five maintainers -- Maarten
  Lankhorst `<maarten.lankhorst@linux.intel.com>`, Maxime Ripard
  `<mripard@kernel.org>`, Thomas Zimmermann `<tzimmermann@suse.de>`, David
  Airlie `<airlied@gmail.com>` and Simona Vetter `<simona@ffwll.ch>` -- plus
  `dri-devel@lists.freedesktop.org`, where it will actually be reviewed, and
  `linux-kernel@vger.kernel.org`. Its `--fixes` pass, on by default, adds the
  signers of `35ed38d58257`: Javier Martinez Canillas
  `<javierm@redhat.com>`, who wrote it, Zack Rusin, who has to see this patch
  because vmwgfx is now the only driver whose behaviour it changes, and
  Thomas Zimmermann and Simona Vetter, who are on the list already.

  `stable@vger.kernel.org` is deliberately not among them. The `Cc:` trailer
  in the commit message is the request for a backport once the patch is in
  mainline, and `git send-email` will mail that trailer unless it is given
  `--suppress-cc=bodycc`.

  **Take the two `--fixes` names from `MAINTAINERS`, not from
  `get_maintainer.pl`'s output.** `35ed38d58257` is from 2024, and its
  trailers carry `Zack Rusin <zackr@vmware.com>` and
  `Sima Vetter <daniel.vetter@ffwll.ch>`; both have since moved, to
  `zack.rusin@broadcom.com` and `simona@ffwll.ch`, so pasting that output
  mails two addresses that may bounce. The lookup also needs real history: in
  a `--depth 1` clone it fails with
  `fatal: ambiguous argument '35ed38d58257'` and drops both names silently,
  with the rest of the output looking perfectly normal.

  **The virtio-gpu maintainers came off this list on 2026-11-30** -- Gerd
  Hoffmann, Dmitry Osipenko, David Airlie `<airlied@redhat.com>` and
  `virtualization@lists.linux.dev`, which earlier revisions of this note said
  to add by hand. The patch touches no virtio file, and since `a9cc9905ddb7`
  landed in v7.4 virtio-gpu is fixed in mainline, so this submission asks
  nothing of them; their stake is in the stable branches, which this mail does
  not raise. That reasoning inverts for options 2 and 3 under "The three ways
  to send this", both of which ask for the virtio-gpu backport: either one
  puts them back on.

  Christian Hergert `<christian@sourceandstack.com>` and Lyude Paul
  `<lyude@redhat.com>`, who wrote and applied that v7.4 fix, are the marginal
  call. Their commit is the alternative this patch argues against, so they
  may want to weigh in, but `dri-devel` reaches them either way: eleven
  addresses with them, nine without.

  Re-run `get_maintainer.pl` at send time rather than reusing any of this.
- **Does the measurement still reproduce on a current kernel?** On stable,
  yes -- the driver code that produces it is unchanged on every live branch.
  On current mainline, no: see the second limit under "Evidence". If a fresh
  number is wanted, run the rig against a current 6.12.y or 7.3.y guest
  rather than a current mainline one.
- **Has the kernel's policy on AI assistance changed again?** It changed once
  already (see the section above). `coding-assistants.rst`,
  `generated-content.rst` and `submitting-patches.rst` are the files to read
  at send time.

## Status

Sent to dri-devel on 2026-11-30, as a single patch with no cover letter:

- **Subject** `[PATCH] drm/atomic-state-helper: Clear ignore_damage_clips on
  state duplication`
- **Archive**
  <https://lore.kernel.org/dri-devel/20261130083406.3214314-1-mikal@stillhq.com/>
- **To** the five DRM misc maintainers (Maarten Lankhorst, Maxime Ripard,
  Thomas Zimmermann, Dave Airlie, Simona Vetter); **Cc** dri-devel,
  linux-kernel, Javier Martinez Canillas as the `Fixes:` commit's author, and
  Zack Rusin for vmwgfx. `stable@vger.kernel.org` was *not* mailed:
  `--suppress-cc=bodycc` keeps the `Cc: stable` trailer from being read as a
  recipient, which is right, because that tag asks for a backport once the
  patch is in mainline.
- **No replies** as of 2026-12-20 (local date, AEDT). Follow-ups are staged in
  `../../followups/`: a stable backport request (the option 2 half of "The
  three ways to send this", drafted while the option 1 patch stands) and a
  ping on the thread.

`config.yaml` records `disposition: submit` and a `submitted` block with the
same date and archive link; it is the machine-readable copy of the above. The
series is not carried in any build. Replying to review is Michael's, by hand,
and we work through it together.
