# linux: follow-ups to the v1 posting

`series/v1` went to dri-devel on 2026-11-30 and had no replies by
2026-12-20 (local date, AEDT). The drafts here are the next step, and
both are Michael's to send by hand. Each one is a `Subject:` header
and a body, with no recipients: the recipients are in the commands
under "Sending" below.
With no `--to` on the command line and no `sendemail.to` configured,
`git send-email` prompts for recipients and aborts if none are given, so
neither file goes out unattended. Bracketed markers in a body, like the
`[Sender: ...]` and `[REPLACE: ...]` lines here, are the second
safeguard: they are visible text that has to be removed by hand.

| Draft | Goes to | What it does |
|-------|---------|--------------|
| `stable-backport-request.eml` | `stable@vger.kernel.org`, with the authors and maintainers of the two commits on Cc | Asks stable to take mainline's virtio-gpu fix pair, `730f8554f35c` then `a9cc9905ddb7`, by the "request a backport by mail" route of `Documentation/process/stable-kernel-rules.rst` |
| `ping.eml` | a reply on the v1 thread | Pings the core patch, links the stable request, and offers a vmwgfx-only change instead |

Send the stable request first. The ping links to it, so its lore URL
has to exist before the ping goes out, and the `[REPLACE: ...]` line in
`ping.eml` must then be replaced with it.

## After sending

Record each mail's lore URL and send date in the "Sending it" section
of `../README.md`, and edit the `[REPLACE: ...]` line in `ping.eml` in
place to the request's real URL, so the committed copy matches what
went out. Resolve the `[Sender: ...]` marker in the request the same
way; doing so spends that file's safeguard, as it did for `series/v1`.
`git send-email` rewrites the `Message-ID:`, so the lore URL is the
only reliable record.

## Why the stable request comes first

For Kerbside, the stable request matters more than the core patch.
The guests Kerbside relays run stable kernels, and every stable branch
with the flag still has it stuck: v6.6.166, v6.12.123, v6.18.69 and
v7.3.10 all still set it inside
`if (old_plane_state->fb != new_plane_state->fb)`. In mainline, the
core patch now changes only vmwgfx, which is not a Kerbside hypervisor.
Asking stable for two commits mainline already reviewed is cheap, and
it fixes exactly the case we measured. It also needs no new code from
us, so the kernel's rules for tool-written contributions are not the
question; see "Disclosure" below.

## Before sending, re-check these

Each of these was checked on 2026-12-20 and can drift:

- **The branches asked for.** kernel.org's `releases.json` listed 7.3.y,
  6.18.y, 6.12.y and 6.6.y as maintained. 7.2.y had reached end of
  life, and 6.1.y and older predate the flag. Drop a branch that has
  gone end of life since, and add any maintained branch that still
  carries the sticky condition: 7.2.y is omitted only because
  `releases.json` showed it end of life on 2026-12-20.
- **The pair applies.** Run `git format-patch 730f8554f35c~1..a9cc9905ddb7`
  in a mainline clone, then `git apply` the two patches in order on
  each branch's latest tag. A check that applies both at once fails
  spuriously, because the second patch's context is the first patch's
  result.
- **The quoted ids and subjects.** Run
  `git log -1 --format='%h ("%s")'` for `730f8554f35c` and `a9cc9905ddb7`
  in a mainline clone and compare with the two subjects in the request.
- **No placeholders left.** Run
  `grep -n '\[REPLACE\|\[Sender' upstream/linux/followups/*.eml`
  and resolve every hit.
- **The recipients.** Re-take the virtio-gpu maintainers from
  `MAINTAINERS` in a current clone, and the author and committer of
  each commit from
  `git log -1 --format='%an <%ae> / %cn <%ce>' <id>` for `730f8554f35c`
  and `a9cc9905ddb7`. Reconcile them with the `--cc=` lines below; the
  list goes stale, as `../README.md` warns.
- **The thread is still quiet.** Re-open the lore URL in
  `../config.yaml`'s `submitted` block. A reply makes the ping wrong
  and the request's "no review yet" sentence wrong.
- **The quoted tags.** The four tag names in the request must be the
  tags the apply check was actually run against; update them if you
  re-run it.
- **Nobody beat us to it.** Make sure each tag still has the sticky
  condition above, and search lore's stable list for the two commit
  ids. A backport already queued makes the request redundant.

## The stable rules' hurdle

`stable-kernel-rules.rst` takes fixes for "a real bug that bothers
people". It says that a notable performance or interactivity fix should
come from a distribution kernel maintainer. This bug can be read as
either. The request presents it as what it is: a flag that should
apply to one commit stays set forever, and throws away correct damage
information. It does not lead with the bandwidth figures. If stable
declines, the fallback is a distribution maintainer, such as Debian's
for 6.12, with the same evidence.

The request also says plainly that the pair was only checked to apply,
not built or booted on each branch. The rig in `../rig/` could close
that gap on 6.12: rebuild `virtio-gpu.ko` rather than
`drm_kms_helper.ko`, and the trace should show 480x360 flushes return.
That has not been run.

## Sending

Send the request as a new thread. The virtio-gpu maintainers are on it
this time. The README one level up explains why they were left off v1:
that patch asked nothing of them, and this request does. The Cc list is
the two commits' people (Christian Hergert wrote the pair, Lyude Paul
applied it), then the other virtio-gpu maintainers from `MAINTAINERS`.
Run these from the repository root.

```
git send-email \
    --to=stable@vger.kernel.org \
    --cc='Christian Hergert <christian@sourceandstack.com>' \
    --cc='Lyude Paul <lyude@redhat.com>' \
    --cc='Dmitry Osipenko <dmitry.osipenko@collabora.com>' \
    --cc='Gerd Hoffmann <kraxel@redhat.com>' \
    --cc='David Airlie <airlied@redhat.com>' \
    --cc=dri-devel@lists.freedesktop.org \
    --cc=virtualization@lists.linux.dev \
    upstream/linux/followups/stable-backport-request.eml
```

Do not add `--suppress-cc=all`. It would not change this command, but
it does drop the recipients of any draft that names them in a `Cc:`
header, which is easy to forget the next time a draft is written.

The ping replies to the v1 message, using the `message_id` in
`../config.yaml`'s `submitted` block. Reply to all of v1's recipients,
not just the list. They are in the `To:` and `Cc:` headers of the v1
posting on lore, and lore's "reply" link at the foot of the message
prints a `git send-email` command that already carries them:

```
git send-email --in-reply-to='<20261130083406.3214314-1-mikal@stillhq.com>' \
    --to=... --cc=... \
    upstream/linux/followups/ping.eml
```

The angle brackets are part of the `--in-reply-to` value;
`config.yaml` stores the id without them.

Dry-run both commands with `--dry-run` before sending. The request's
`RCPT TO` list should be the eight recipients above, and the ping
should carry `In-Reply-To:` and `References:` set to the v1 message id.

Offering a vmwgfx-only change in the ping commits us to writing one if
a maintainer accepts. That change would be build-tested only, the same
limit `../series/v1/BUG-REPORT.md` states for the core patch. Delete
that paragraph if the offer is not one to make.

## Disclosure

Neither draft is a patch, so `generated-content.rst`'s requirements on
contributions do not strictly reach them. That document still says to
"choose transparency" when in doubt. The stable request carries a
bracketed disclosure line for Michael to keep or reword. The ping is
too slight to need one, and it replies to a thread whose patch already
discloses its tool use in its `Notes:` block.
