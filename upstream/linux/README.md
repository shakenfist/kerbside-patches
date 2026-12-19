# linux: ignore_damage_clips DRM core fix

See [../README.md](../README.md) for the layout and disposition
policy (this patch is meant for upstream submission -- see its
"Per-project status" section for the process and what still needs
Michael's own action), and
[../../docs/plans/upstream-series.md](../../docs/plans/upstream-series.md)
for the plan.

`__drm_atomic_helper_plane_duplicate_state()` clears the other
per-commit plane state fields but not `ignore_damage_clips`, so once a
driver sets it (vmwgfx, and virtio-gpu on stable kernels), every later
commit on that plane inherits it and reports full-plane damage even
when nothing changed. `series/v1/0001-*.patch` clears it on
duplication like the other per-commit fields. Full rationale and the
functional test result are in the patch's own commit message.

[`series/v1/BUG-REPORT.md`](series/v1/BUG-REPORT.md) is the working
note for submitting it: what the bug is, what mainline v7.4 already
fixes and what it leaves broken, the three ways the change could be
sent, what the kernel asks of an AI-assisted patch, and the facts about
other people's trees to re-check before sending. Sent to dri-devel on
2026-11-30: [the posting](https://lore.kernel.org/dri-devel/20261130083406.3214314-1-mikal@stillhq.com/), also recorded in `config.yaml`'s
`submitted` block.

## Sending it

`series/v1/0001-*.patch` went to dri-devel on 2026-11-30 ([the posting](https://lore.kernel.org/dri-devel/20261130083406.3214314-1-mikal@stillhq.com/)).
This section is the mechanics, kept because a v2 would use them again;
`series/v1/BUG-REPORT.md` is the argument, the open decisions and the facts to
re-check, and [../README.md](../README.md)'s "Per-project status" is the
policy. Sending is Michael's, by hand.

There was no reply by 2026-12-20 (local date, AEDT). [`followups/`](followups/) holds the
next two mails, also Michael's to send: a request that stable take
mainline's virtio-gpu fix pair, and a ping on this thread that links it.

### Where it goes

A DRM core patch goes to the DRM misc maintainers, Cc the lists -- there is no
Gerrit, no merge request and no web form, just a plain-text mail. Derive the
addresses at send time rather than reusing a list from here:

```
scripts/get_maintainer.pl 0001-drm-atomic-state-helper-*.patch
```

run inside a current `drm-misc-next` checkout, which is where DRM core patches
are expected. `BUG-REPORT.md`'s "Who are the recipients?" records who that
produced on 2026-11-26, who to add by hand (`get_maintainer.pl` emits no
virtio-gpu maintainers, because the patch touches no virtio file, and that is
half the argument for it), and why `stable@vger.kernel.org` is not among them.

Not from a shallow clone, though: `--fixes` is on by default and resolves the
`Fixes:` commit through git, so in a `--depth 1` tree it fails with
`fatal: ambiguous argument '35ed38d58257'` and silently leaves out both the
author of that commit and the vmwgfx maintainer. Either clone with history, or
take those two from `MAINTAINERS` and the commit itself by hand.

### The two by-hand edits, and what they cost

The patch was staged with no `Signed-off-by` and with its disclosure
paragraph behind a `[Sender: ...]` marker. Both absences were deliberate, and
together they were what stopped the staged patch being mailable by accident.
Both were made good by hand before the 2026-11-30 send:

1. `Signed-off-by: Michael Still <mikal@stillhq.com>`, in the trailer block
   **above** the `---`. It is an attestation, so only Michael adds it; the
   kernel's `Documentation/process/coding-assistants.rst` states that an AI
   agent must not. Putting it below the `---`, inside `Notes:`, looks right
   and is not: `git am` discards everything there, so the applied commit
   carries no attestation at all, and `checkpatch.pl --strict` does not
   notice -- it counts the line and reports no missing sign-off.
2. The disclosure paragraph adopted and its `[Sender: ...]` marker deleted.

So the safety property is spent: `series/v1/` now holds the text that was
sent, and it can be mailed again as it stands. A v2 restages from the same
two absences -- strip the sign-off and re-mark the paragraph when reworking.

Two things to check by hand at every send:

- The `From:` has to match the `Signed-off-by`, or the DCO reading of the
  patch does not hold together and reviewers notice. Over Gmail's SMTP that
  means the `From:` address must be a verified "Send mail as" alias on the
  account; otherwise Gmail refuses the message outright.
- Re-run `get_maintainer.pl`. The list goes stale, and two of the addresses
  in `BUG-REPORT.md`'s first pass already had.

The stored patch file keeps the `Date:` and `Message-ID:` `git format-patch`
gave it, which is why its header says September. `git send-email` replaces
both at send time, so the archive link is the authority for when it went.

### How to send it

`git send-email` -- `git-email` on Debian -- is what nearly everyone uses, and
what `Documentation/process/email-clients.rst` assumes:

```
git send-email --to=... --cc=... --suppress-cc=bodycc \
    series/v1/0001-drm-atomic-state-helper-*.patch
```

- `--suppress-cc=bodycc` matters: the commit message carries
  `Cc: stable@vger.kernel.org # v6.6+` as the tag that asks for a backport
  once the patch is in mainline, and `git send-email` would otherwise read
  that trailer and mail stable now, which is not what the tag means.
- Send it to yourself first and `git am` the result. If the patch does not
  apply out of the delivered mail, the mail path mangled it.
- A single patch needs no cover letter. If the series grows one, the
  disclosure paragraph moves there, per `BUG-REPORT.md`.

**A webmail compose window will not do.** `email-clients.rst` lists the Gmail
web GUI as "Does not work for sending patches": it converts tabs to spaces,
re-wraps lines at 78 characters with CRLF, and base64-encodes any message
containing a non-ASCII character. A kernel patch is tabs and exact
whitespace, so pasting one into a browser corrupts it before it is sent.

Having only a Gmail account is not an obstacle, though -- no mail server is
needed, because `git send-email` can speak to Gmail's SMTP directly:

```
git config --global sendemail.smtpServer smtp.gmail.com
git config --global sendemail.smtpServerPort 587
git config --global sendemail.smtpEncryption tls
git config --global sendemail.smtpUser <the gmail address>
```

Gmail will not accept the account password here; it needs an app password,
created in the Google account's own security settings, which Google only
offers once 2-Step Verification is on.

**The app password is not set anywhere in that config.** Because
`sendemail.smtpUser` is set and no password is, `git send-email` asks
`git-credential` for one the first time it sends -- "passwords need not be
specified in configuration files or on the command line", as its
documentation puts it -- and a credential helper, if one is configured, keeps
it for next time. The choice is between:

- **Nothing.** With no helper configured, it prompts on each send. For a patch
  mailed a handful of times that is the right answer: no password on disk.
- `git config --global credential.helper 'cache --timeout=3600'`, which holds
  it in memory while iterating on a series.
- `git config --global credential.helper store`, which writes it to
  `~/.git-credentials` in clear text. Note that this host's credential config
  is otherwise per-host helpers (`gh`, `glab`), so an unscoped `store` would
  begin capturing other hosts' credentials as well.

`sendemail.smtpPass` will also hold it, in clear text in `~/.gitconfig`. And
do not reach for `--smtp-pass` with no argument to force a prompt: that sends
an *empty* password instead, and the rejection that comes back does not say
so. Leaving `smtpUser` unset is the other trap -- without a username
`git send-email` does not attempt authentication at all, so nothing ever asks
for the password and Gmail refuses the message.

If the mail should come `From:` an address other than the Gmail account, set
that up as a "send mail as" alias in Gmail first, or Gmail rewrites the
`From:` and it stops matching the `Signed-off-by`.

`b4` is the other route, and the one that needs no SMTP at all: its web
submission endpoint posts a series through kernel.org over HTTPS. It wants the
series prepared with `b4 prep` and the patches signed, and registering a key
is a one-off exchange (`b4 send --web-auth-new`, then `--web-auth-verify`), so
it is more setup than Gmail's SMTP for a single patch -- but it is there if
SMTP is the part that will not work.

## Running the rig

The rig boots a 1280x800 virtio-vga guest that marks a 480x360 region
dirty at 30 fps, and counts what geometry QEMU is asked to flush. With
the bug, every flush is the whole plane; with the patch, each flush is
the region that actually changed. The guest is the same single-head KMS
guest qemu's series uses (`../qemu/rig/guest/init.c`, built by
`../qemu/rig/guest/build.sh`); this project does not have its own guest
sources.

Whole run: two or three minutes, most of it the 280 MB of Debian
packages it downloads and the three 15-second boots; 1 GB under
`rig/.build` and 220 MB under `../qemu/rig/guest/.build`. The module
build itself takes about ten seconds on 16 cores. Everything the two
scripts write is gitignored. Verified end to end on 2026-11-30 against
Debian 6.12.118-1; `results/README.md` records what that reproduced.

### Prerequisites

- A host with `/dev/kvm` (group membership is enough; no root is needed
  anywhere in this rig).
- `qemu-system-x86_64` **from the distribution is enough.** This
  project only reads two virtio-gpu tracepoints, which a packaged QEMU
  emits, so unlike the qemu series' rig there is nothing to build --
  `../qemu/README.md`'s "Building qemu" section is not a prerequisite
  here. Confirm with
  `qemu-system-x86_64 -trace help | grep virtio_gpu_cmd_res_flush`, and
  if it is missing, point `$QEMU` at a build that has it.
- Build tools for the guest: `gcc`, `libc6-dev`, `libdrm-dev`, `cpio`,
  `gzip`, `xz-utils`, `dpkg-dev`.
- Build tools for the module: `gcc-14` (Debian trixie's default, and
  what the headers package pins `CC` to in `.kernelvariables`), `make`,
  `bc`, `bison`, `flex`, `rsync`, `libelf-dev`, `libssl-dev`, `patch`.
- `apt-get download` reaching a Debian mirror.

### Choosing the kernel version

Both scripts take `DEBIAN_KERNEL_VERSION`, and both default to
6.12.118-1, which is the version the run recorded in `results/` used, so
the commands below work without setting it. Set it only to build against
a different kernel -- and then it has to be a version whose *whole*
package set is still in the archive. Debian keeps only the current
`linux-headers`/`linux-kbuild`/`linux-source` for a release, and
`snapshot.debian.org`'s `latest` does not carry superseded security
updates either, so the 6.12.101-1 the original measurement used can no
longer be fetched at all -- only its `linux-image` is still published,
which is exactly the trap: the guest builds happily on it and the module
build then finds nothing to build against. That is why `guest/build.sh`
no longer defaults to it. Pick one whose headers are still published:

```
apt-cache search --names-only '^linux-headers-6\.12.*deb13-amd64$'
```

and pass the same value to both scripts. `build-module.sh` takes the
version from the `vmlinuz` `guest/build.sh` left in place -- that is the
kernel `run-trace.sh` boots, so it is the one the rebuilt module's
vermagic has to match -- and refuses to build unless that kernel's
module tree is in the guest's sysroot. A mismatch is only visible in the
guest as `finit_module()` returning `EINVAL`, which is not a useful
clue, so it is worth catching on the host.

### Steps

From this directory (`upstream/linux/`):

```
DEBIAN_KERNEL_VERSION=6.12.118-1 ../qemu/rig/guest/build.sh
DEBIAN_KERNEL_VERSION=6.12.118-1 rig/build-module.sh
rig/run-trace.sh A-debian-stock ../qemu/rig/guest/initrd.gz
rig/run-trace.sh B-rebuilt-unfixed rig/initrd-rebuilt-unfixed.gz
rig/run-trace.sh C-rebuilt-fixed rig/initrd-rebuilt-fixed.gz
```

1. `../qemu/rig/guest/build.sh` compiles the two PID-1 guests, fetches
   the Debian kernel image package, and assembles `guest/vmlinuz` and
   `guest/initrd.gz` -- the "A" baseline, with Debian's own modules. Its
   step 3, a virtio-gpu-only prototype of this fix, is a manual step
   that this project does not need; the warnings it prints about
   `mods-fixed` and `initrd-fixed.gz` are expected here.
2. `rig/build-module.sh` builds `drm_kms_helper.ko` twice, stock and
   with `series/v1/`'s patch, and wraps each in an initrd with the rest
   of the guest's stock modules. It builds the module as an external
   module against the Debian headers package, from the Debian source
   package, which is what makes it loadable: the headers package's
   `utsrelease.h` gives the vermagic the guest kernel demands and its
   `Module.symvers` gives the symbol CRCs Debian's own build used, so
   `CONFIG_MODVERSIONS` is satisfied against the stock `drm.ko` already
   loaded. A vanilla `linux.git` checkout -- which this script used to
   clone, all 5 GB of it -- is both slower and not guaranteed to match
   either.
3. `rig/run-trace.sh <label> <initrd>` boots one guest for 15 seconds
   under QEMU with `-trace virtio_gpu_cmd_res_flush -trace
   virtio_gpu_cmd_res_xfer_toh_2d`, prints the flush geometries by
   count, and leaves the raw `serial.log`/`trace.log`/`qemu.log` in
   `rig/results/<label>/`. The `Killed` line bash prints at the end is
   the `timeout -s KILL` that ends the run, not a failure.

B is the control that matters: it is the same rebuild as C with the
patch left out, so a difference between them is the patch and not the
rebuild. A 1280x800-only histogram for A and B, and a mostly 480x360 one
for C, is the result. `res_xfer_toh_2d` carries no geometry, so only its
count is meaningful.

### When it does not work

| Symptom | Cause |
|---------|-------|
| `ANIM FATAL: /m/drm_kms_helper.ko.xz: Invalid argument`, and `decompression failed with status 6` on the serial console | The module was compressed with plain `xz -c`. The in-kernel decompressor accepts only what the kernel's own `scripts/Makefile.modinst` produces: `xz --check=crc32 --lzma2=dict=1MiB`. |
| `ANIM FATAL`, with `version magic ... should be ...` on the serial console | The module was built for a different kernel than the guest boots. Run both scripts with the same `DEBIAN_KERNEL_VERSION`. |
| `pahole: not found`, `Error 127` in `BTF [M]` | `CONFIG_DEBUG_INFO_BTF_MODULES` is on in Debian's config. `build-module.sh` overrides it off, since the BTF is of no use here; installing `dwarves` instead also works. |
| `No such file or directory` on `include /usr/src/linux-headers-...-common/Makefile` | The headers package's one-line `Makefile` includes the `-common` package by absolute path, which only works when the packages are installed. `build-module.sh` rewrites that line to point into its sysroot. |
| `apt-get download` fails on a headers, kbuild or source package | That kernel version has left the archive; see "Choosing the kernel version". |

## Results

`results/README.md` has the A (stock)/B (rebuilt, unpatched)/C
(rebuilt, patched) comparison: the patched module reports the actual
480x360 damaged region instead of the whole 1280x800 plane on every
flush, matching the numbers in the patch's own commit message.
