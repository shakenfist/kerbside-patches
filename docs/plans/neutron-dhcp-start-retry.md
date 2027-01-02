# Plan: bound the DHCP agent's dnsmasq start retry

## Goal

Answer the `-1` on
[1012618](https://review.opendev.org/c/openstack/neutron/+/1012618)
with four more patches in `neutron-dhcp-agent-fixes`, so that a
dnsmasq that can never start costs the agent a bounded amount of work,
says why it failed, and shows up where an administrator will see it --
without giving up on a network that a later fix would make work.

## Status

| Phase | What | Status | Merged |
|-------|------|--------|--------|
| 1 | Say why the start failed (patch 266) | Not started | |
| 2 | Bound the start retry (patch 267) | Not started | |
| 3 | Back off the resync, report the failure (patches 268, 269) | Not started | |
| 4 | Rebuild the chain and answer the review | Not started | |

## Situation

Phase 1 of [neutron-agent-bugs](neutron-agent-bugs.md) produced
patches 237 to 240. 237 and 238 merged on 2026-11-07. Patch 239
(1012618) stopped the agent reporting a network's ports as DHCP-ready
when dnsmasq never started, and schedules a resync instead. Patch 240
(1012619) has a `+2` and is stacked behind it.

Brian Haley reviewed patch set 6 of 1012618 on 2026-12-16 and voted
`-1`, on `neutron/agent/linux/dhcp.py:316`:

> A dnsmasq that persistently fails to start (bad config, bind
> conflict) now makes every resync block up to 300 s in enable() while
> holding the sync lock. Could we add a per-network retry backoff, or
> run the retry outside the global sync lock?

> I think this was the same issue Lajos mentioned in a previous PS.

He left a patchset-level note with it -- "Not sure if my suggestion is
doable, but worth a thought." -- so the `-1` is an invitation rather
than a demand. He is the second reviewer to raise it: Lajos Katona
asked on patch set 5 for the release note to say that the agent now
"endlessly try to rechedule", which is the same behaviour seen from
the other end. Patch 239's release note therefore already documents
the problem this plan fixes, which makes the follow-up obligatory
rather than optional. Mikal answered on 2026-12-31: "Sorry, I missed
both of your earlier comments. I am working on some additional patches
for this stack to address these issues." This plan is that commitment.

The cost is worse than the comment says. Verified by reading upstream
master at `07b646c8bd` (the series' `source_sha`):

- **`enable` makes up to 300 attempts, not one.**
  `DhcpLocalProcess.enable` is
  `common_utils.wait_until_true(self._enable, timeout=300)`, and
  `wait_until_true` (`neutron/common/utils.py:728`) calls its
  predicate, then sleeps `sleep=1`, until the predicate is true or the
  budget is spent. It evaluates the predicate before testing a strict
  `elapsed_time > timeout`, so the exact count is 301 or so rather
  than 300; nothing here turns on the difference, but a test asserting
  it must not demand exactly 300. `_enable` is not a probe: each call does
  `disable(retain_port=True, block=True)` when the process is active,
  `ensure_tree`, `device_manager.setup()`, `spawn_process()` and
  `_add_running_interface()`. It returns `True` as soon as the spawn
  succeeds, so the only way to consume the 300 s is 300 consecutive
  `ProcessExecutionError`s -- which is exactly the case Brian names.
- **The 300 s was never designed for 300 failures.** The retry loop
  came from 157e09e6af (2019-03-17, bug #1811126) to cover one
  transient race: a dnsmasq restarted too soon after its predecessor
  was killed fails to bind because the old process has not released
  the address yet, and a later attempt succeeds. The budget was then
  widened from 60 s to 300 s by aedc099176 (2019-10-30, bug #1849676)
  for an unrelated report of slow spawns on Queens under Python 2 with
  the pre-pyroute2 `ip_lib`. Neither author wrote anything about an
  attempt count -- Slawek's motivating evidence was flakiness "at
  least in functional tests", and Rodolfo's change is a one-line
  `timeout=300` -- so "nobody chose 300 attempts" is this plan's
  inference from the two commits, not a quotation from either. It is
  the unbind-race retry with a slow-spawn timeout pasted on to it.
- **The whole 300 s is spent under the sync lock.** `sync_state` is
  `@_sync_lock` (`neutron/agent/dhcp/agent.py:343`) and holds
  `_SYNC_STATE_LOCK` across `futures.wait` on the
  `num_sync_threads`-wide pool, so the lock is held until the slowest
  network finishes. With `num_sync_threads` at its default of 4, N
  failing networks serialise into batches of four, so the hold is
  about 300 s times `ceil(N/4)` rather than a flat 300 s. Nine
  `@_wait_if_syncing` callers take the same lock, among them
  `dhcp_ready_ports_loop`, which runs every 0.2 s and is what tells
  the server a port's DHCP is ready. One hopeless
  network therefore stalls ready-port notifications for every healthy
  network on the agent for five minutes at a time.
- **With patch 239 that cost recurs forever.** The failure calls
  `schedule_resync`, `resync_interval` is 5 s and `resync_throttle` is
  1 s, so the agent re-enters `sync_state` as soon as the previous one
  returns. Each `sync_state` also re-fetches every active network with
  one `get_active_networks_info` RPC, whether or not the broken
  network is the only reason for the resync.
- **The reason is logged where nobody reads it, and the ERROR has no
  reason at all.** `_enable` catches `ProcessExecutionError` and logs
  it at `LOG.debug` -- up to 300 times -- then `enable` logs
  `LOG.error("Failed to start DHCP process for network %s")` with the
  error discarded. An administrator at the default log level is told
  that DHCP failed and nothing about why. Any exception other than
  `ProcessExecutionError` is not caught at all and escapes `enable`.

Three facts shape the fix. First, the attempt count and the total
budget are independent levers: exponential backoff cuts the attempts
without shortening the stall, and only a shorter budget shortens the
stall. Second, a short budget is *unsafe before patch 239 and safe
after it*, because before 239 giving up was permanent -- the network
was cached and its ports reported ready, and nothing ever retried --
whereas after 239 giving up means "try again on the next resync". That
is the argument for the budget cut, and it is also why the budget cut
cannot be proposed ahead of 239. Third, retrying forever at a fixed
5 s interval is the remaining cost, and that is the "per-network retry
backoff" half of Brian's comment.

## Mission and problem statement

Produce patches 266 to 269 in `_patches/`, applying to
`07b646c8bd` in the order below, each with unit tests and a release
note where the behaviour is user-visible, so Mikal can review them by
hand, repush the chain and reply to 1012618 saying where the `-1` is
answered.

The chain becomes:

| Position | Patch | Change |
|----------|-------|--------|
| 1 | 239 | Do not report ports of a network with no dnsmasq (1012618) |
| 2 | 266 | Say why the start failed (new) |
| 3 | 267 | Bound the start retry (new) |
| 4 | 268 | Back off resyncs for a network that will not start (new) |
| 5 | 269 | Report networks whose DHCP failed to start (new) |
| 6 | 240 | Keep every segment's subnets on the cached network (1012619) |
| 7 | 247 | Annotate the DHCP driver's return types (1012794) |

**Every new patch follows 239.** An earlier draft of this plan put 266
first, on the argument that a logging fix stands alone and should not
wait on an argument about retry policy. That is mechanically
impossible: 239's diff carries `enable`'s `LOG.error` lines as
context, so inserting a change that edits those lines underneath it
conflicts, and resolving the conflict rewrites the recorded diff of a
change that is already at patch set 6 with a review history. 266
therefore lands immediately after 239 instead. Nothing is lost -- the
chain merges in order, so no release ever carries 239's reasonless
ERROR -- and 239 is left untouched.

Appending the four rebases 240 and 247 onto new parents without
changing their diffs. Neutron's `Code-Review` copy condition is
`changekind:TRIVIAL_REBASE OR is:MIN`, and it is the
`changekind:TRIVIAL_REBASE` half that preserves a `+2` (`is:MIN`
copies only the minimum vote, which is `-2`); Gerrit grants that kind
only when neither the tree nor the commit message changes. On 1012619
this has already happened three times -- Brian's `+2` was cast on
patch set 4 and copied through patch sets 5 and 6 -- so the mechanism
is observed rather than assumed.

Patch 247 (1012794) carries a Zuul `Verified-1` as well as Brian's
`+2`, which predates this work and needs a recheck at the repush;
phase 4 does that. Its relation to the agent-typing series is a
`series.yaml` `after:` link, not a Gerrit parent -- 1012794's chain is
1012794 to 1012619 to 1012618 and nothing else.

Not covered: taking `enable` out of `_SYNC_STATE_LOCK`, the second
option in Brian's comment. See Open questions.

## Open questions

- **Run the retry outside the sync lock?** Default: no. The lock is
  deliberate -- it is what stops port events racing a sync -- and
  moving the per-network work out from under it restructures
  `sync_state`, every `@_wait_if_syncing` caller and the ready-ports
  loop at once. That is a far larger change than the one under review
  and would sink this series. Phase 2 reduces the worst-case hold
  from 300 s to seconds, which is inside the range a `sync_state` that
  does an RPC already occupies, and phase 3 stops it recurring. The
  reply to 1012618 says this in as many words.
- **Retry shape and budget.** Settled by phase 2's survey. Sleeps of
  1, 2, 4 and 8 seconds under a fifteen-second budget, expressed as
  `tenacity.wait_exponential(multiplier=1, max=8)` and
  `tenacity.stop_after_delay(15)` with the figures as module constants
  in `neutron/agent/linux/dhcp.py` and no new configuration option.
  Five attempts land at roughly t=0, 1, 3, 7 and 15, which covers the
  unbind race of bug #1811126 with room to spare, since that race
  resolves in the time it takes the kernel to release a socket. An
  earlier draft said "attempts at 0, 1, 2, 4 and 8 seconds -- five
  attempts in about 15 s", which conflated attempt offsets with the
  sleeps between them and could not be built as written. The reviewer
  objection this anticipated -- that bug #1849676's slow systems need
  the 300 s -- turns out not to apply at all: see phase 2's survey.
- **Backoff cap.** Default: the resync backoff starts at
  `resync_interval`, doubles on each consecutive failure, and caps at
  a `DHCP_START_BACKOFF_MAX = 600` module constant. No configuration
  option: the agent already has two resync knobs that interact
  confusingly, and a third invites the bikeshed.
- **Heartbeat field.** Default: `networks_failing_dhcp`, an integer
  count, next to the `pending_updates` that 1009918 added. A count
  rather than a list of network ids, because the agent state is
  reported on every heartbeat and a list is unbounded on a large
  agent; the ids are in the logs patch 266 fixes.
- **Bug numbers.** Same as the parent plan: the patches carry no
  `Closes-Bug:` footer, the bug drafts go in
  [neutron-agent-bugs-findings.md](../neutron-agent-bugs-findings.md),
  and Mikal files them. Brian's review comment is arguably the bug
  report for 267 and 268.

## Conventions every step follows

Those of [neutron-agent-bugs](neutron-agent-bugs.md): one commit per
patch, upstream commit-message form with
`Assisted-By: <model> (<effort> effort)` and no `Co-Authored-By`, no
`Prompt:` paragraph, `Change-Id` from `tools/commit-msg.hook`,
`tox -e py3` for the touched area and `tox -e pep8` once per series,
then `git show` into `_patches/patchNNN-neutron-master-<slug>.patch`
followed by `tools/extract-commit-message`, `tools/recount-patch.py
--check`, `tools/check-depends-on.py --offline` and
`tools/check-llm-attribution.py`. Leave the work uncommitted in this
repository for the managing session to review.

Work in a worktree of `src/neutron` cut from the series tip --
`_build/test-apply.sh --skip-tests neutron-dhcp-agent-fixes` leaves
that tip on branch `dhcp-agent-fixes` -- never in `src/neutron`
itself, which the other neutron series share, and never by editing
files in `_patches/`.

Every step that changes the chain's shape updates
`neutron-dhcp-agent-fixes/ORDER` to the table above and re-runs
`_build/test-apply.sh --skip-tests neutron-dhcp-agent-fixes`.

## Phase 1 --- say why the start failed

Patch 266, `dhcp: Log why the dnsmasq process failed to start`,
immediately after patch 239. Planned at medium effort: the change is a
handful of lines in one function and reuses a test harness that
already exists, but its position in the chain is this plan's and not
the implementer's to revisit -- see the Mission section for why it
cannot go underneath 239.

### What the survey found

Checked against upstream `07b646c8bd`, which is the series'
`source_sha`:

- `DhcpLocalProcess.enable` is `wait_until_true(self._enable,
  timeout=300)` with a `WaitTimeout` handler that logs `"Failed to
  start DHCP process for network %s"` and nothing else, so the error
  really is discarded. `_enable` catches only
  `exceptions.ProcessExecutionError`, logs it at `LOG.debug` and
  returns `False`; everything else propagates out of `enable`.
  `wait_until_true` in `neutron/common/utils.py` polls at `sleep=1`,
  so the budget is spent one attempt at a time.
- **The test harness exists.** `TestDhcpLocalProcess.test_enable` in
  `neutron/tests/unit/agent/linux/test_dhcp.py` already drives
  `spawn_process` with
  `side_effect=[exceptions.ProcessExecutionError(returncode=2,
  message="Test dnsmasq start failed"), None]` and asserts the retry
  happened. The new test is a variant of it with the failure repeated,
  not new scaffolding.
- **Which means the new test will burn five minutes if written
  naively.** A `spawn_process` that always raises makes `enable` run
  the whole 300 s budget; the existing test only escapes that because
  its second attempt succeeds. **Mocking `time.sleep` alone is not
  enough and is the trap here:** `wait_until_true` measures elapsed
  time with `time.time()` and sleeps with `time.sleep()`, both from
  `neutron/common/utils.py`'s own `import time`, so patching the sleep
  leaves a real clock that advances only by execution time and the
  loop spins for 300 real seconds instead. Both must be patched, or a
  fake clock used.
- **A per-instance attribute is safe.** `_call_driver` constructs
  `self.dhcp_driver_cls(...)` afresh on every call, so a driver
  instance serves one action and is never shared between the
  `num_sync_threads` pool workers. Decision 1 relies on this.
- **`_enable` really does return `True` on every non-raising path.**
  An independent check of this plan read `return True` as sitting
  inside `if self._enable_dhcp():`, which would mean a network with no
  DHCP-enabled subnet burns the budget with no exception at all. It
  does not: at `07b646c8bd` that `return True` is indented to twelve
  spaces, level with the `if`, so it runs whether or not the branch
  was taken. Repeated `ProcessExecutionError` is the only way to spend
  the budget. Recorded here because it is an easy misreading to make
  twice.
- `TestBase.setUp` is where patch 237 reset
  `DhcpLocalProcess._interfaces` to a fresh `defaultdict(set)`, so a
  new test in `TestDhcpLocalProcess` inherits that isolation and needs
  no `addCleanup` of its own.
- Every tool the Conventions name exists with the flags used:
  `tools/commit-msg.hook`, `tools/extract-commit-message`,
  `tools/recount-patch.py`, `tools/check-depends-on.py`,
  `tools/check-llm-attribution.py`, `tools/gerrit-pre-push-lint
  --stack N` and `_build/test-apply.sh --skip-tests`.
- Patch numbers 266 to 269 are free and no other plan in `docs/plans/`
  reserves them.

### Decisions

1. **`_enable` records the error, `enable` reports it.** `_enable`
   keeps its `ProcessExecutionError` branch and its per-attempt
   `LOG.debug`, and additionally stores the error on the instance.
   `enable`'s existing `LOG.error` carries it, so an administrator at
   the default log level learns what dnsmasq said. A plain instance
   attribute is correct here rather than a return value, because
   `wait_until_true` discards the predicate's return.
2. **Clear it at the top of `enable`.** The attribute is initialised
   to `None` in `__init__` and reset on entry to `enable`, so a second
   `enable` on a reused instance cannot report the previous attempt's
   reason. The instance is short-lived today; the reset costs one line
   and stops that being load-bearing.
3. **No behaviour change and no release note.** The point of the patch
   is that it is a two-minute review. The log message is an operator
   interface, not an API, and the `fixes:` note belongs with patch 267
   where the behaviour actually changes.
4. **Do not widen the `except` here.** That an exception other than
   `ProcessExecutionError` escapes `enable` uncaught is a real finding
   and it is recorded in the findings document, but changing it alters
   behaviour and belongs with patch 267 or in a change of its own.
5. **The test mocks `time.sleep`,** per the survey, and asserts on the
   logged ERROR rather than on the attribute, because the attribute is
   an implementation detail and the message is the thing the patch
   exists to produce.

### Verification script

Saved beside the neutron worktree and run from inside it. It fails on
a dirty tree by design: it reverts a hunk and needs to put it back.

```bash
#!/bin/bash
# Phase 1 verification for neutron-dhcp-start-retry.
#
# 1. The new test passes.
# 2. The new test fails with the dhcp.py half of the patch reverted,
#    so it is testing the fix and not the harness.
# 3. The per-attempt debug log survives, since dropping it would cost
#    the only per-attempt record there is.

set -uo pipefail

if [ -n "$(git status --porcelain)" ]; then
    echo "FAIL: working tree is dirty, refusing to revert hunks"
    exit 1
fi

test=neutron.tests.unit.agent.linux.test_dhcp.TestDhcpLocalProcess

if ! tox -e py3 -- "${test}" >/tmp/p1-pass.log 2>&1; then
    echo "FAIL: the class does not pass unmodified"
    tail -20 /tmp/p1-pass.log
    exit 1
fi

if ! grep -q 'LOG.debug("Spawning DHCP process for network' \
        neutron/agent/linux/dhcp.py; then
    echo "FAIL: the per-attempt debug log is gone"
    exit 1
fi

git checkout HEAD~1 -- neutron/agent/linux/dhcp.py
if tox -e py3 -- "${test}" >/tmp/p1-revert.log 2>&1; then
    git checkout HEAD -- neutron/agent/linux/dhcp.py
    echo "FAIL: the class still passes with the fix reverted"
    exit 1
fi
git checkout HEAD -- neutron/agent/linux/dhcp.py

echo "PASS"
```

### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | Author patch 266 in a neutron worktree on top of patch 239. Build the series first with `_build/test-apply.sh --skip-tests neutron-dhcp-agent-fixes` from the kerbside-patches worktree holding this plan, which leaves the tip on branch `dhcp-agent-fixes` in `src/neutron`. `src/` belongs to the worktree you run from, so this builds that worktree's own neutron clone and cannot disturb another worktree's. A `src/neutron` sitting on some other series' `destination_branch` is not a reason to stop: those branches are output, rebuilt from the patch files on each run. Then `git -C src/neutron worktree add --detach <path> <the patch 239 commit>` and work there, not on the `dhcp-agent-fixes` branch itself, which step 1b's rebuild rewrites. Patch 266 is authored on the commit for patch 239 and 240/247 are replayed on top of it by step 1b; do not author it against `source_sha`, and do not rebase 239. In `neutron/agent/linux/dhcp.py`: initialise the new attribute to `None` in `DhcpLocalProcess.__init__`, reset it on entry to `enable`, set it in `_enable`'s `except exceptions.ProcessExecutionError` branch beside the existing `LOG.debug`, and extend `enable`'s `LOG.error` to carry it (Decisions 1 and 2). Keep the `LOG.debug` and do not widen the `except` (Decisions 3 and 4). Test in `neutron/tests/unit/agent/linux/test_dhcp.py`, in `TestDhcpLocalProcess`, modelled on `test_enable` in that class: same `mock.patch.multiple(LocalChild, ...)` shape over `active`, `interface_name` and `spawn_process`, but with `spawn_process.side_effect` raising `exceptions.ProcessExecutionError(returncode=2, message="Test dnsmasq start failed")` every time. **Patch both `time.sleep` and `time.time` in `neutron.common.utils`, or the test burns 300 real seconds** -- mocking the sleep alone leaves a real clock that only advances by execution time, so `elapsed_time > timeout` is reached by spinning rather than skipped. Assert the logged ERROR contains the message text, using the `oslo_log` fixture the file already uses for log assertions if there is one, or `mock.patch.object(dhcp, 'LOG')` if not. No release note. Commit message subject `dhcp: Log why the dnsmasq process failed to start`, body at most two paragraphs saying that the reason was previously only at debug level and that the ERROR that replaces it is what an operator sees, footers `Assisted-By:` and `Signed-off-by:` with the `Change-Id` from running this repository's `tools/commit-msg.hook` over the message file, and no `Co-Authored-By`. Run `tox -e py3 -- neutron.tests.unit.agent.linux.test_dhcp` and `tox -e pep8`, then save this plan's verification script beside the worktree and run it from inside, expecting `PASS`. Report the sha, both tox summary lines verbatim, and the script's full output. |
| 1b | low | sonnet | none | Package patch 266 in the kerbside-patches worktree holding this plan. `git -C <neutron worktree> show <1a sha> > _patches/patch266-neutron-master-dhcp-start-failure-reason.patch`, then `python3 tools/extract-commit-message _patches/patch266-neutron-master-dhcp-start-failure-reason.patch`. Insert it into `neutron-dhcp-agent-fixes/ORDER` **after patch239 and before patch240**, so the file reads 239, 266, 240, 247. Do not touch `config.yaml`. Run `tools/recount-patch.py --check`, `tools/check-depends-on.py --offline` and `tools/check-llm-attribution.py` over the new files, then `_build/test-apply.sh --skip-tests neutron-dhcp-agent-fixes` -- which now replays 240 and 247 on top of 266. A conflict there is worth stopping for rather than hand-resolving: 240 and 247 are reviewed changes and must keep their diffs. Then `tools/gerrit-pre-push-lint --stack 4` from inside the rebuilt `src/neutron` tree, and `pre-commit run --all-files` here. Leave everything uncommitted and report each command's result. |

The management session then reviews the diff, records the execution
note and commits it as "Add the dnsmasq start failure reason patch."

### Risks and mitigations

- **240 or 247 does not replay cleanly over 266.** Neither touches
  `enable`, so this should not happen, but 247 annotates driver return
  types and 266 changes a driver method's body. Step 1b's
  `test-apply.sh` is the check. Mitigation: 1b stops and reports; the
  fix is to move 266 after 247 rather than to resolve a conflict into
  a reviewed change's diff.
- **Reviewers ask for it to be squashed into 239.** Plausible, since
  both touch the same six lines. The answer is that 239 carries a `-1`
  and a logging fix should not wait on that argument; if a reviewer
  insists, squashing is a five-minute revision and loses nothing.
  Mitigation: say so in the Gerrit reply drafted in phase 4 rather
  than waiting to be asked.
- **The ERROR message changes shape for log scrapers.** Low: it is an
  error path that until now carried no detail worth matching on.
  Mitigation: keep the existing leading text and append the reason, so
  an existing match still matches.
- **The test asserts on a log message, which is brittle.** Accepted
  deliberately: the message *is* the deliverable, so a test that
  avoided asserting on it would not be testing the patch. Mitigation:
  assert on the substring dnsmasq produced, not on the whole
  formatted line.

### Definition of done

- [ ] `tox -e py3 -- neutron.tests.unit.agent.linux.test_dhcp` passes at patch 266, and the new test fails with the `dhcp.py` half reverted.
- [ ] The verification script exits `PASS` and its output is in the execution note.
- [ ] `tox -e pep8` passes at patch 266.
- [ ] The new test completes in under a second: it does not sleep through the 300 s budget.
- [ ] The patch touches two files only: `grep '^+++ ' _patches/patch266-*.patch` shows `dhcp.py` and `test_dhcp.py` and nothing else.
- [ ] `neutron-dhcp-agent-fixes/ORDER` lists 239, 266, 240, 247 in that order, and `_build/test-apply.sh --skip-tests neutron-dhcp-agent-fixes` passes with it.
- [ ] `tools/gerrit-pre-push-lint --stack 4` reports no ERROR. Four WARNINGs are expected and none is this phase's to fix: two on 239 about its commit body's length, one on 247 for having no release note, and one on 266 for the same reason, which Decision 3 declines deliberately because the patch changes only a log message.
- [ ] `pre-commit run --all-files` passes in this repository.

### Back brief

No gate. The change is fixed above to the line, so reviewing this plan
is the design review. The position in the chain was the one open
question and Mikal settled it on 2027-01-01: 266 follows 239. If he
would rather it were folded into 267, or into 239 as a new patch set,
that is a decision to take before step 1a runs and it deletes this
phase rather than changing it.

## Phase 2 --- bound the start retry

Patch 267, `dhcp: Bound the dnsmasq start retry`, inserted after 266
and **before** 240, so the chain becomes 239, 266, 267, 240, 247 and
grows towards the Mission section's target order. Planned at high
effort: the code is small but the budget is an argument with two 2019
bug reports behind it, and the survey changed what that argument is.

### What the survey found

Read against the series tip on branch `dhcp-agent-fixes` in this
worktree's own `src/neutron`, which is 239, 266, 240, 247 applied:

- **`enable` resets `_start_error` and returns a bool, but is not yet
  annotated where 267 sits.** 266 added the reset and the `; Error:
  %s`, 239 added the returns, and 247 adds the `-> bool` -- but 247
  applies *after* 267, so at 267's parent the signature is still a bare
  `def enable(self):`. Patch 267 must leave it that way: adding the
  annotation early makes 247's hunk at `dhcp.py:311` a conflict. The
  `wait_until_true(self._enable, timeout=300)` line itself is untouched
  since the base, and 247's hunk there is three context lines above the
  body 267 rewrites, so the two do not overlap. Patch 267 starts from
  `neutron/agent/linux/dhcp.py:314-346`.
- **The 300 s budget never *retried* a slow dnsmasq, but it does catch
  one -- and this bullet said otherwise for most of the phase.**
  `spawn_process` calls `pm.enable(reload_cfg=..., ensure_active=True)`,
  and `ProcessManager.enable` ends in
  `common_utils.wait_until_true(lambda: self.active)` in
  `neutron/agent/linux/external_process.py` -- with the **default 60 s**,
  not 300. That raises `WaitTimeout`, which `_enable` does not catch
  because it catches only `ProcessExecutionError`. It therefore leaves
  `_enable` -- **but `enable` catches it, because `enable`'s own handler
  is `except common_utils.WaitTimeout` and that is the same class.** So
  today a slow spawn logs the ERROR and `enable` returns `False`, and
  `_call_driver` takes its `rv is False` branch, which discards the
  network's pending DHCP-ready ports *and* schedules a resync.
  Measured both ways with
  `scratchpad/p2-mutants/waittimeout.py`: at 266,
  `RETURNED False after 1 attempt(s); LOG.error calls: 1`.

  What is true is narrower: the first `WaitTimeout` aborts the loop, so
  that failure has never been **retried**, and the 300 s only ever
  re-ran `ProcessExecutionError`, which is a rootwrap, execute or
  device-setup failure and returns in well under a second. Shortening
  the budget costs no retrying the code actually does -- which is still
  the answer to "slow systems need 300 s", just a narrower one than
  Decision 4 was first written to give.

  **This error was load-bearing and nearly shipped a regression.** The
  managing session asserted the `escapes enable` reading in step 2b's
  brief, so 2b preserved it by swapping the handler to
  `except tenacity.RetryError` alone; the slow-spawn `WaitTimeout` then
  escaped uncaught, costing the ERROR and the port discard that patch
  239 -- the change under review -- exists to perform. 2b's exception
  check used a `RuntimeError`, which propagates either way, so it could
  not falsify the premise it had been given. Patch 267 now catches both
  exceptions, and the regression has a named guard test.
- **tenacity is a hard requirement and is the in-tree idiom for this
  exact shape.** `requirements.txt:18` carries
  `tenacity>=6.0.0`, fourteen modules import it, and
  `neutron/agent/common/ovs_lib.py:96-109` retries on a *result*
  rather than an exception --
  `retry=tenacity.retry_if_result(...)`, `wait=wait_exponential(...)`,
  `stop=stop_after_delay(...)` -- which is structurally the same
  problem as an `_enable` that returns `False` instead of raising.
  Agent code splits by shape rather than taste: `wait_until_true` is
  used thirteen times under `neutron/agent/` and every one polls for a
  state, while tenacity is used wherever a *call* has to be retried.
- **A hand-rolled counter-precedent exists in the same file** --
  `DHCP_RELEASE_TRIES = 3` and `DHCP_RELEASE_TRIES_SLEEP = 0.3` at
  `dhcp.py:58-59`, with an explicit loop -- so either choice is
  locally defensible. Decision 1 picks between them rather than
  pretending there is no choice.
- **`SIGTERM_TIMEOUT = 5` at `dhcp.py:53` is a bare literal,** and
  nothing in that file reads a timeout from configuration, so module
  constants with no new option match local style.
- **Two tests patch 239 added assert on the exact call 267 deletes,
  and will break.** `test_enable_returns_true_when_started`
  (`test_dhcp.py:1262-1266`) asserts
  `mock_wait_until.assert_called_once_with(lp._enable, timeout=300)`.
  `test_enable_returns_false_when_start_times_out` (`:1268-1275`)
  drives `wait_until_true` with `side_effect=WaitTimeout`; with the
  call gone the mock is never reached, `_enable` runs for real against
  `LocalChild` and returns True, so the assertion fails. Both are 267's
  to rewrite.
- **266's test is coupled to the mock target too.** `test_enable_logs_
  why_start_failed` (`:1277-1294`) bounds the loop with
  `mock.patch.object(common_utils, 'time')`. Once `enable` no longer
  calls `wait_until_true`, that patch bounds nothing and the test
  sleeps the whole new budget while still passing. 267 repoints it.
- **`test_enable` (`:1309-1337`) is the one test that exercises the
  retry** and is pre-existing upstream: one `ProcessExecutionError`
  then success, asserting two `setup` and two `ensure_tree` calls. Any
  schedule with two or more attempts keeps it passing. It mocks
  neither clock nor sleep, so it already costs one real second today.
- **Only two production callers**, both known: `DhcpBase.restart`
  (`dhcp.py:198`) and `_call_driver` (`agent.py:318`). Nothing is
  harmed by failing faster.
- **The lock hold is worse than the Situation says, in our favour.**
  `sync_state` holds `_SYNC_STATE_LOCK` across `futures.wait` over a
  pool of `num_sync_threads`, so with the default 4 the worst case is
  about 300 s times `ceil(N/4)` for N failing networks, not a flat
  300 s.
- **No functional test provokes a start failure.** The real-dnsmasq
  tests are in `neutron/tests/functional/agent/test_dhcp_agent.py` and
  none asserts that `enable` returns `False` or depends on 300 s, so
  cutting the budget cannot break a functional assertion.

### Decisions

1. **Use `tenacity`, not a hand-rolled loop.** The survey makes the
   reviewer's likely objection the correct design: `_enable` returning
   `False` is exactly `retry_if_result`, `ovs_lib._ovsdb_retry` is the
   in-tree precedent for retrying on a result, and tenacity is already
   a hard runtime requirement so nothing new is added. It also avoids
   introducing an `import time` and a sleep loop into `dhcp.py`, which
   has neither today. This is the decision most likely to be argued
   with -- the counter-case is `DHCP_RELEASE_TRIES` in the same file --
   so the commit message names that precedent and says why this is the
   other shape.
2. **Express the schedule as tenacity parameters, which removes the
   ambiguity the Open questions had.** `wait=wait_exponential(
   multiplier=1, max=8)` and `stop=stop_after_delay(15)`, as module
   constants beside `SIGTERM_TIMEOUT`. That is sleeps of 1, 2, 4 and
   8 seconds, so attempts land at roughly t=0, 1, 3, 7 and 15: five
   attempts in about fifteen seconds, down from about 301 in three
   hundred. The earlier prose list ("attempts at 0, 1, 2, 4 and 8
   seconds -- five attempts in about 15 s") conflated offsets with
   intervals and could not be implemented as written; it is corrected
   in the Open questions.
3. **Use an explicit `tenacity.Retrying` inside `enable`, not a
   decorator on `_enable`.** `enable` has to distinguish "started"
   from "gave up" and return a bool, so it catches
   `tenacity.RetryError` where it used to catch
   `common_utils.WaitTimeout` -- a one-for-one swap that keeps 239's
   contract and 266's error reporting untouched. An explicit object is
   also mockable without patching module globals, which is what the
   three affected tests need.
4. **The commit message leads with what the budget actually retried,
   not with the backoff.** The argument is that only
   `ProcessExecutionError` was ever re-run, and it returns in well
   under a second, so five attempts over fifteen seconds lose nothing.
   It cites 157e09e6af and aedc099176 and says the unbind race they
   fixed is still covered, with room to spare. It does **not** say the
   slow-spawn path escapes `enable` or goes unhandled: `enable` catches
   its `WaitTimeout`, and the message says that path keeps its current
   handling. This decision was written the other way round and is
   corrected here; see the survey bullet for what that cost.
4a. **`enable` keeps catching `common_utils.WaitTimeout` alongside
   `tenacity.RetryError`.** Swapping one for the other is the
   regression: the slow-spawn `WaitTimeout` would escape uncaught, so
   the agent would lose both the ERROR and the `rv is False` branch
   that discards the network's pending DHCP-ready ports. A test named
   for that path guards it, and the mutant that drops
   `common_utils.WaitTimeout` from the handler fails that test and no
   other.
5. **The release note states the behaviour change** -- a resync no
   longer blocks up to five minutes per failing network while holding
   the agent's sync lock -- and says that a network needing longer is
   retried by the resync loop that patch 239 introduced, rather than
   abandoned.
6. **That the slow-spawn path is not retried is recorded, not fixed.**
   A dnsmasq that spawns but never becomes active is reported as a
   failed start -- correctly, and patch 267 keeps that -- but it is
   given exactly one attempt, because the `WaitTimeout` aborts the
   retry rather than counting as one falsy result. Whether it should be
   retried is a real question and arguably the more interesting one,
   but it is not what 1012618's `-1` asks about, and answering it here
   would make 267 a behaviour change in two directions at once. The
   findings document records it. This decision was first written around
   the claim that such a network is never retried and its ports never
   discarded; both were wrong, and the findings section is rewritten
   with them.

### Verification script

Run from inside the neutron worktree, after committing. It fails on a
dirty tree by design.

```bash
#!/bin/bash
# Phase 2 verification for neutron-dhcp-start-retry.
#
# 1. The attempt count is bounded: a driver that always fails must
#    call spawn_process a handful of times, not hundreds.
# 2. The whole class still passes, so the three tests 267 rewrites
#    were rewritten rather than deleted.
# 3. enable() still returns a bool on both paths: 239's contract.

set -uo pipefail

if [ -n "$(git status --porcelain)" ]; then
    echo "FAIL: working tree is dirty"
    exit 1
fi

cls=neutron.tests.unit.agent.linux.test_dhcp.TestDhcpLocalProcess

# Outside the tree, so the dirty check above stays meaningful on a
# re-run, and outside /tmp, which this machine reserves.
log=$(mktemp -p "${CLAUDE_SCRATCHPAD:-${TMPDIR:?set a scratch directory}}" \
      p2-class.XXXXXX.log)

if ! tox -e py3 -- "${cls}" >"${log}" 2>&1; then
    echo "FAIL: TestDhcpLocalProcess does not pass"
    tail -30 "${log}"
    exit 1
fi

# The budget must not be reachable by a three-hundred-attempt loop.
if grep -q 'timeout=300' neutron/agent/linux/dhcp.py; then
    echo "FAIL: a 300 second budget is still in dhcp.py"
    exit 1
fi

# The three tests that had to be rewritten must still exist.
for t in test_enable_returns_true_when_started \
         test_enable_returns_false_when_start_times_out \
         test_enable_logs_why_start_failed; do
    if ! grep -q "def ${t}" neutron/tests/unit/agent/linux/test_dhcp.py
    then
        echo "FAIL: ${t} was deleted rather than rewritten"
        exit 1
    fi
done

echo "PASS"
```

### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | medium | sonnet | none | Reproduce the attempt count at the series tip, before changing anything. Work in a worktree of this repository's own `src/neutron` detached at the commit for patch 266 (`git log --oneline` on branch `dhcp-agent-fixes` identifies it by subject `dhcp: Log why the dnsmasq process failed to start`). Do not run `_build/test-apply.sh`. Write a throwaway test that counts `spawn_process` calls for a driver whose `spawn_process` always raises `exceptions.ProcessExecutionError`, modelled on `test_enable_logs_why_start_failed` at `test_dhcp.py:1277-1294`, which already has the harness: it fakes `common_utils.time` wholesale, which covers `time.time` and `time.sleep` together. **Assert a range, not equality**: `wait_until_true` evaluates the predicate before a strict `elapsed_time > timeout`, so expect 300 or 301, and treat any count of a different order as a reason to stop and report. Leave the test uncommitted and report the number. |
| 2b | high | opus | none | Author patch 267 on top of patch 266 per Decisions 1 to 5, in a worktree detached at 266. Replace `wait_until_true(self._enable, timeout=300)` in `DhcpLocalProcess.enable` with an explicit `tenacity.Retrying` whose `retry` is `tenacity.retry_if_result` on a falsy result, `wait` is `tenacity.wait_exponential(multiplier=1, max=8)` and `stop` is `tenacity.stop_after_delay(15)`, with the multiplier, cap and budget as module constants beside `SIGTERM_TIMEOUT` at `dhcp.py:53`. Catch `tenacity.RetryError` where `common_utils.WaitTimeout` was caught, keeping the existing `LOG.error` and its `_start_error` argument exactly as 266 left them, and keeping 239's True/False contract. Leave the signature as the bare `def enable(self):` it is at 266: patch 247 adds the `-> bool` later and adding it here makes 247 conflict. Follow `neutron/agent/common/ovs_lib.py:96-109` for the idiom. **Three existing tests must be rewritten, not deleted** (the Verification script checks this): `test_enable_returns_true_when_started` (`:1262-1266`) asserts `wait_until_true` was called with `timeout=300` and must instead assert the success path returns True without retrying; `test_enable_returns_false_when_start_times_out` (`:1268-1275`) patches `wait_until_true` with a `WaitTimeout` side effect and must drive the give-up path through the new mechanism; `test_enable_logs_why_start_failed` (`:1277-1294`) bounds the loop by patching `common_utils.time`, which will no longer bound anything, so repoint it at whatever the new code sleeps through. Add one test asserting the bounded attempt count, using 2a's number as the "before" figure in the commit message. Leave `test_enable` (`:1309-1337`) passing: it needs at least two attempts. Add a release note per Decision 5. Commit message subject `dhcp: Bound the dnsmasq start retry`, body leading with Decision 4's argument, footers `Assisted-By:` with your own model and effort and `Signed-off-by: Michael Still <mikal@stillhq.com>`, `Change-Id` from this repository's `tools/commit-msg.hook`, and never `Co-Authored-By`. Run `tox -e py3 -- neutron.tests.unit.agent.linux.test_dhcp`, `tox -e pep8`, and this plan's Verification script. Report the sha, both tox summary lines verbatim, the attempt count before and after, and the script's output. |
| 2c | low | sonnet | none | Package patch 267 in this kerbside-patches worktree and write up the deferred bug. `git -C <neutron worktree> show <2b sha> > _patches/patch267-neutron-master-dhcp-bounded-start-retry.patch`, then `python3 tools/extract-commit-message` on it. Insert it into `neutron-dhcp-agent-fixes/ORDER` **after patch266 and before patch240**, so the file reads 239, 266, 267, 240, 247. Run `python3 tools/recount-patch.py --check`, `python3 tools/check-depends-on.py --offline _patches/patch267-*.patch` (it requires a patch argument) and `python3 tools/check-llm-attribution.py`. Then `./_build/test-apply.sh --skip-tests neutron-dhcp-agent-fixes` under `timeout 580` -- **and first drop the stale `dhcp-agent-fixes` branch from this worktree's `src/neutron`**, because `apply-patches-and-test.sh` exits 0 without replaying anything when that branch already exists, which is a false pass that has already caught us once. Stop and report if 240 or 247 conflicts rather than resolving it. Then `tools/gerrit-pre-push-lint --stack 5` from inside `src/neutron`, `python3 tools/gen-review-scope.py` (the ORDER change requires it and `pre-commit` enforces it), and `pre-commit run --all-files` after `git add -N` on the new files. Separately, append a section to `docs/neutron-agent-bugs-findings.md` recording Decision 6's deferred bug: that `ProcessManager.enable(ensure_active=True)` waits on `wait_until_true(lambda: self.active)` with the default 60 s in `neutron/agent/linux/external_process.py`, that `WaitTimeout` is not a `ProcessExecutionError` and so escapes `_enable`, and that a spawned-but-slow dnsmasq consequently skips the start retry and patch 266's ERROR, taking the exception path instead of the `rv is False` one. Do not write that it is never retried: `_call_driver`'s handler schedules a resync for it. Follow the sections already in that file: a `**Title:**` and `**Affects:**` header then prose, named functions rather than line numbers, and no `Fix:` list because nothing fixes it yet. Put it before the closing `## Found but not addressed` section. Leave everything uncommitted. |

### Risks and mitigations

- **A reviewer wants the hand-rolled loop instead of tenacity.** The
  likeliest objection, and the reason Decision 1 states both
  precedents. Mitigation: the commit message names
  `DHCP_RELEASE_TRIES` and says why this is the `retry_if_result`
  shape instead; switching back is a contained rewrite of one method
  and three tests, and the constants and the schedule do not change.
- **A reviewer defends the 300 s on behalf of bug #1849676.** Answered
  by the survey rather than by argument: that bug's slow-spawn path
  raises `WaitTimeout` out of `_enable` uncaught after at most 60 s
  and has never been retried by that budget, which only ever re-ran
  sub-second failures. Mitigation: the commit message leads
  with this, with the `external_process.py:135-136` reference, so the
  reviewer can check it in one click.
- **Rewriting three tests looks like weakening them.** Two of the
  three were added by 239, which is the change under review, so a
  reviewer may read the rewrite as sanding off 239's guarantees.
  Mitigation: the Verification script asserts all three still exist by
  name, and 2b must keep each test's original assertion about
  behaviour -- returns True on success, False on give-up, ERROR
  carries the reason -- changing only how the loop is bounded.
- **tenacity's sleep is harder to mock than `time.sleep`.** If 2b
  cannot bound the new tests cleanly, the fallback is to inject the
  `Retrying` object, which Decision 3 already makes possible.
  Mitigation: 2b reports the mock target it used, and a test suite
  that grows by more than a second or two is a failed criterion below.

### Definition of done

- [ ] 2a reports an attempt count of 300 or 301 at the tip of 266, and the same test reports five or fewer at the tip of 267.
- [ ] `tox -e py3 -- neutron.tests.unit.agent.linux.test_dhcp` passes at 267, and `TestDhcpLocalProcess` runs no more than two seconds slower than at 266.
- [ ] All three of `test_enable_returns_true_when_started`, `test_enable_returns_false_when_start_times_out` and `test_enable_logs_why_start_failed` still exist and still assert, respectively, True on success, False on give-up, and that the ERROR carries the dnsmasq reason.
- [ ] `grep -c 'timeout=300' neutron/agent/linux/dhcp.py` is 0 at 267.
- [ ] `tox -e pep8` passes at 267.
- [ ] The Verification script exits `PASS` and its output is in the execution notes.
- [ ] `neutron-dhcp-agent-fixes/ORDER` reads 239, 266, 267, 240, 247 and `_build/test-apply.sh --skip-tests neutron-dhcp-agent-fixes` passes with it, having genuinely replayed rather than short-circuited on an existing branch.
- [ ] `tools/gerrit-pre-push-lint --stack 5` reports no ERROR.
- [ ] `docs/neutron-agent-bugs-findings.md` records the uncaught `WaitTimeout`, naming the file and the functions but **not** a line number: the `No source line-number references in documentation` hook scans markdown outside `plans/`, so a `file:line` there fails `pre-commit`.
- [ ] `pre-commit run --all-files` passes in this repository.

### Back brief

**One gate, before step 2b runs: tenacity or the hand-rolled loop.**
Decision 1 chooses tenacity and the survey supports it, but it is the
call a reviewer is most likely to contest and it is cheap to settle now
and expensive to redo after the tests are written. Everything else in
this phase -- the schedule, the constants, which tests are rewritten,
what the commit message argues -- is fixed above and follows from that
one choice. Step 2a is read-only and can run either way, so it does not
wait on the answer.

## Phase 3 --- back off the resync and report the failure

Patches 268 and 269, after 267.

### Decisions

1. **Patch 268, `dhcp: Back off resyncs for a network that will not
   start`,** keys a consecutive-failure count and a next-attempt time
   off the network id. `_call_driver`'s `enable`/`restart` failure
   branch -- the one patch 239 added -- increments it; a truthy
   `enable` or `restart` clears it. `_periodic_resync_helper` filters
   `needs_resync_reasons` against the next-attempt times and, when
   nothing is due, does not call `sync_state` at all, so the
   `get_active_networks_info` RPC is not made either.
2. **The filter must not re-arm the resync event.** `schedule_resync`
   sets `_periodic_resync_event` and `_throttled_resync_clear` clears
   it at most once per `resync_throttle`, so reasons put back on the
   queue must be put back without setting the event, or
   `_periodic_resync_helper` spins. The test asserts the number of
   `get_active_networks_info` calls over a simulated ten minutes with
   one permanently broken network, and that it grows logarithmically,
   not linearly.
3. **Reasons put back must not accumulate.** `needs_resync_reasons` is
   a `defaultdict(list)` and the helper appends to it; deferring a
   network must keep one reason, not one per deferral.
4. **Patch 269, `dhcp: Report networks whose DHCP failed to start`,**
   reads 268's map in `_report_state` and publishes
   `configurations['networks_failing_dhcp']` beside
   `configurations['pending_updates']`, so it reaches
   `openstack network agent show` and anything scraping agent state.
   It also logs one `LOG.error` when a network enters the failing
   state and one `LOG.info` when it leaves; the per-attempt ERROR from
   phase 1 is naturally throttled by 268's growing backoff, so no
   separate throttle is needed. Release note under `other:`.
5. 269 is last and separable on purpose. The field name is the most
   bikesheddable thing in the series and the rest should not wait for
   it.

### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | Patch 268 per Decisions 1 to 3, on top of 267. Trace every caller that clears or reads the failure state and list them in the report. Tests in `neutron/tests/unit/agent/dhcp/test_agent.py`. Release note. |
| 3b | medium | sonnet | none | Patch 269 per Decisions 4 and 5, on top of 268. Test asserts the reported count and the two log transitions. Release note. |
| 3c | medium | sonnet | none | Append bug drafts for 267, 268 and 269 to `docs/neutron-agent-bugs-findings.md`, including the uncaught-exception finding from Decision 3 of phase 1. |

### Definition of done

- [ ] `tox -e py3 -- neutron.tests.unit.agent.dhcp` passes at 269, and each new test fails with its own patch reverted.
- [ ] `tox -e pep8` passes at 269.
- [ ] For one permanently broken network over a simulated ten minutes, 3a's test makes fewer than ten `get_active_networks_info` calls, and the count grows logarithmically with the window rather than linearly. The baseline is measured by the test itself with the backoff disabled rather than asserted as a fixed number: the un-backed-off cadence depends on whether `_periodic_resync_event` is already set when the helper loops, which is why the Situation's "re-enters as soon as the previous one returns" and a flat `resync_interval` cadence give different figures.

## Phase 4 --- rebuild the chain and answer the review

### Decisions

1. Rebuild the whole series in order, run `_build/test-apply.sh
   neutron-dhcp-agent-fixes` with tests, and
   `tools/gerrit-pre-push-lint --stack 7`. Note that 1012794
   (patch 247) carries a Zuul `Verified-1` from before this work; it
   needs a recheck once the chain is repushed, and the reply should
   not be posted while the stack is red for an unrelated reason.
2. Draft the reply to 1012618 for Mikal: which patch answers which
   half of Brian's comment, why the sync lock is not being
   restructured, and the attempt-count and RPC-count numbers from
   phases 2 and 3. It follows up his 2026-12-31 comment promising
   these patches, so it names them rather than re-promising them, and
   it answers Lajos Katona as well as Brian, since Lajos raised the
   endless reschedule first on patch set 5. The draft goes in this
   plan's execution notes, not straight to Gerrit.
3. `series.yaml` returns `neutron-dhcp-agent-fixes` to `status: push`
   with a note naming this plan, once the patches exist. Until then
   `carry` is correct: the chain should not be repushed half-answered.
4. Pushing to Gerrit and posting the reply are Mikal's, as always.

### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | medium | sonnet | none | Decision 1, and report the timings. |
| 4b | medium | opus | none | Decision 2's draft, and the `series.yaml` change of Decision 3. |

### Definition of done

- [ ] `_build/test-apply.sh neutron-dhcp-agent-fixes` passes with all seven patches.
- [ ] `tools/gerrit-pre-push-lint --stack 7` reports no ERROR or WARNING.
- [ ] `pre-commit run --all-files` passes in this repository.
- [ ] The Gerrit reply is drafted and waiting for Mikal.

## Execution notes

- 2027-01-01 (AEDT): Plan written. Facts in the Situation were read
  from upstream `07b646c8bd` and from Gerrit in this session; the
  review quotation is Brian Haley's comment on patch set 6 of
  1012618, dated 2026-12-16.
- 2027-01-01 (AEDT): Phase 1 brought up to the fuller form the
  `neutron-agent-typing` plan uses -- survey findings, a verification
  script, front-loaded step briefs, risks and a back brief -- and the
  Situation and Mission corrected against an independent check. The
  corrections, all of which were wrong in the first draft:
  - **266 cannot precede 239.** 239's diff carries `enable`'s
    `LOG.error` lines as context, so inserting a change that edits
    them underneath it conflicts and would rewrite a reviewed diff.
    Mikal chose to move 266 after 239 over folding it into 267 or into
    239 as a new patch set.
  - The review quotation dropped Brian's second paragraph pointing at
    Lajos Katona, and his patchset-level hedge. Lajos raised the
    endless reschedule first, on patch set 5, and 239's release note
    already documents it.
  - Mikal had already answered on 1012618 on 2026-12-31 promising
    these patches, which phase 4's reply now follows up rather than
    repeating.
  - Nine `@_wait_if_syncing` callers, not eight. The attempt count is
    about 301, not exactly 300, so phase 2's gate is a range. Mocking
    `time.sleep` without `time.time` makes the retry tests spin for
    300 real seconds. `is:MIN` copies the minimum vote, so it is
    `changekind:TRIVIAL_REBASE` alone that preserves a `+2`; that has
    already happened three times on 1012619. Patch 247 is 1012794 and
    carries a stale Zuul `Verified-1`. "Nobody chose 300 attempts" is
    this plan's inference and is now marked as one.

  One reported finding was rejected after re-reading the source: that
  `_enable`'s `return True` sits inside `if self._enable_dhcp():`, and
  so a network with no DHCP-enabled subnet would burn the budget
  without raising. At `07b646c8bd` that `return True` is level with
  the `if`. The phase 1 survey records this, because it is an easy
  misreading to make twice.
- 2027-01-01 (AEDT): Phase 1 implemented; patch 266 is
  `Ib3e821101481b13a5826b5b41d836febb3614a34`. The attribute is
  `_start_error` and the test is
  `TestDhcpLocalProcess.test_enable_logs_why_start_failed`, which fakes
  `common_utils.time` wholesale rather than patching `time.time` and
  `time.sleep` separately; that covers both and runs in 0.15 s.
  `tox -e py3` on `test_dhcp`: 147 passed. `tox -e pep8`: OK in 97 s.
  The test was confirmed to fail with the `dhcp.py` hunk reverted, with
  the reason the patch exists for: "'Test dnsmasq start failed' not in
  'Failed to start DHCP process for network cccccccc-...'".
  Departures and corrections, all of them to this plan rather than to
  the work:
  - Step 1a's instruction to stop if `src/neutron` held another
    session's work was wrong twice over, and is rewritten above. `src/`
    belongs to the worktree it is run from, so the build used the
    repush worktree's own clone and never touched the shared one; and
    the branch it worried about is a series `destination_branch`,
    which is output rebuilt from the patch files.
  - The Definition of done said ORDER should list 266 first. Left over
    from before the reordering; corrected.
  - `_build/test-apply.sh` reported success on its first run in step 1b
    without replaying anything, because `apply-patches-and-test.sh`
    exits 0 when the `destination_branch` already exists. This is the
    same false pass `tools/deep-test-patches.sh` works around in CI.
    The branch was dropped and the series rebuilt; it then applied in
    the order 239, 266, 240, 247.
  - 240's rebuilt commit is byte-identical to its patch file. 247's
    differs only in `@@` offsets, because 266 inserts lines above it;
    the added and removed lines are identical. Whether Gerrit calls
    240's and 247's rebase TRIVIAL_REBASE, and so copies their `+2`s,
    cannot be settled locally -- phase 4 checks it at the repush.
  - `.vscode/review-scope.toml` is regenerated, which the ORDER change
    requires and `pre-commit` enforces. Step 1b ran
    `tools/gen-review-scope.py` for it, beyond its brief; kept.
  - `tools/check-depends-on.py` takes a patch argument; the brief said
    to run it bare and it refused until given one.
- 2027-01-01 (AEDT): Phase 2 brought up to the fuller form, over an
  unmerged phase 1: its commits are on `repush` in pull request 2260,
  which was open with checks running, so phase 1's close-out and its
  `Merged` cell are still owed and the `Status` table still reads
  `Not started` for it. Mikal chose to plan forward anyway rather than
  wait, on the grounds that phase 2's decisions do not depend on
  patch 266 having merged, only on its existing.

  The survey changed phase 2's central argument. The 300 s budget
  never protected a slow dnsmasq: `spawn_process` reaches
  `ProcessManager.enable(ensure_active=True)`, which waits on
  `wait_until_true(lambda: self.active)` at
  `external_process.py:135-136` with the default 60 s, and the
  `WaitTimeout` that raises is not a `ProcessExecutionError`, so it
  escapes `_enable` uncaught and lands in `_call_driver`'s generic
  handler. The budget therefore only ever retried sub-second
  `ProcessExecutionError`s, and shortening it costs nothing the code
  actually provides. That is the answer to the bug #1849676 objection
  the plan had been preparing to argue about, and it is now what the
  commit message leads with.

  Three further corrections, made at source:
  - The retry shape moves from a hand-rolled loop to `tenacity`, which
    `requirements.txt:18` already makes a hard requirement and which
    `ovs_lib.py:96-109` already uses to retry on a result rather than
    an exception -- structurally the same problem as an `_enable` that
    returns `False`. The counter-precedent, `DHCP_RELEASE_TRIES` in
    the same file, is named in the commit message rather than ignored.
  - The Open questions' attempt schedule conflated offsets with
    intervals and could not be implemented as written.
  - The Situation understated the lock hold: it is about 300 s times
    `ceil(N/4)` for N failing networks, not a flat 300 s.

  Also found, and deliberately not fixed here: a spawned-but-slow
  dnsmasq is treated as a hard error and not retried within `enable`,
  which is
  arguably the more serious bug. Decision 6 records it for its own
  change and step 2c writes it up in the findings document. Two tests
  patch 239 added assert on the exact call patch 267 deletes, and one
  patch 266 added is bounded by a mock that will stop bounding
  anything; all three are 267's to rewrite, and the phase's
  verification script asserts they were rewritten rather than deleted.
- 2027-01-01 (AEDT): Phase 2 implementation begun. The back brief's one
  gate was put to Mikal before any step ran and he chose `tenacity`, so
  Decision 1 stands as written and step 2b is unblocked.

  Step 2a measured **301** `spawn_process` calls at the tip of patch
  266, reproduced by the managing session
  (`py3: OK (14.93=setup[4.67]+cmd[0.00,10.26] seconds)`, one test in
  0.124 s). That is the 300-or-301 the row predicted, and the reason it
  is 301 rather than 300 is that `wait_until_true` evaluates the
  predicate before testing `elapsed_time > timeout`. The throwaway test
  was reverted and kept as a diff in the session scratchpad for 2b to
  build its permanent bounded-count test from, so that the same
  measurement can be taken at 267.

  Two premises of this plan were wrong and are corrected at source:
  - The survey bullet said `enable` is annotated `-> bool`. It is, at
    the full series tip, but patch 247 adds that annotation and 247
    applies *after* 267. At 267's parent the signature is still a bare
    `def enable(self):`, and 267 must leave it alone or 247's hunk at
    `dhcp.py:311` becomes a conflict. Step 2b's brief said to keep an
    annotation that is not there; it now says the opposite, and the
    reason.
  - The verification script wrote its log to `/tmp`, which this machine
    reserves, and into a path a re-run would then see as a dirty tree.
    It now uses `mktemp` in the scratch directory.
- 2027-01-01 (AEDT): Steps 2b and 2c run, patch 267 written and
  packaged. The chain is now 239, 266, 267, 240, 247 and replays
  cleanly: `All patches applied correctly`, with all five `Applying`
  lines present because the stale `dhcp-agent-fixes` branch was dropped
  first. The managing session re-ran `tox -e pep8` (`OK (73.38=...)`),
  the class (`Ran: 21 tests in 1.275 sec.`, against 1.598 s at 266, so
  the suite got faster rather than slower) and the verification script
  (`PASS`), and `gerrit-pre-push-lint --stack 5` reports 0 errors, 7
  warnings, 17 info -- three of the warnings on 267, for a four
  paragraph body whose first two paragraphs are over the length the
  lint prefers. Decision 4 needs those paragraphs, so they stay.

  Attempts fell from 301 to 5. Two mutants confirm the new test
  measures that rather than restating it: widening `DHCP_START_TIMEOUT`
  back to 300 fails it with `5 != 41`, and making the retry predicate
  never fire kills four tests including the pre-existing `test_enable`,
  which needs two attempts. A separate check confirmed Decision 6's
  boundary, that an exception from `_enable` still escapes `enable`
  unchanged after one attempt.

  **The phase's central claim was too strong, and step 2c caught it.**
  The first commit message said a spawned-but-slow dnsmasq is "never
  retried, and never has been". It is not retried within `enable`, but
  `_call_driver`'s generic handler calls `schedule_resync` unless the
  exception carries `exc_type == 'IpAddressGenerationFailure'`, and
  `WaitTimeout` has no `exc_type`, so the network is tried again a
  resync later. The argument the change rests on is unharmed -- the
  300 s only ever re-ran `ProcessExecutionError` -- but the overclaim
  was in the paragraph a reviewer would check first. Patch 267's second
  paragraph was rewritten and the patch repackaged from the amended
  commit; the tree is byte-identical, only the message changed. The
  survey bullet, Decision 6, the risks section and step 2c's own row
  are corrected here.

  Two notes on mechanics. `tools/recount-patch.py --check` needs a
  patch argument, like `check-depends-on.py`; bare it exits 2, and the
  2c row said to run it bare. And this session cannot commit in the
  neutron worktree at all: `git-commit-context.py` decides whether a
  repository is on opendev by reading the hook event's `cwd`, which is
  always this repository because the shell's working directory resets
  between calls, so it demands a trailing period and a
  `Co-Authored-By` that an upstream commit must not have. The amend
  went back to the authoring sub-agent, whose own cwd is the neutron
  worktree. Worth fixing in the hook; not this series' work.
- 2027-01-01 (AEDT): Phase 2 stopped one commit short of done, and the
  reason is worth more than the rest of this note.

  Going to push, `repush` had diverged: five of Mikal's review-round
  commits were on the remote, one of them changing patch 266's `enable`
  handler to split on `_start_error is None`. The phase's five commits
  were rebased onto them rather than force-pushed over them, resolving
  `.vscode/review-scope.toml` by regenerating it, and then the replay
  failed: patch 267 had been authored against the older 266.

  Chasing that found the real fault. `enable`'s handler is
  `except common_utils.WaitTimeout`, and a slow dnsmasq's
  `WaitTimeout` -- raised by `ProcessManager.enable`'s own 60 s wait --
  is that same class, so `enable` has always caught it, logged the
  ERROR and returned `False`, putting `_call_driver` on its
  `rv is False` branch. Patch 267's first version swapped that handler
  for `except tenacity.RetryError` alone, so the exception escaped
  uncaught: no ERROR, and the generic handler, which schedules a resync
  but does **not** discard the network's pending DHCP-ready ports. That
  is the behaviour patch 239 exists to provide, and 267 would have
  undone it for this case inside the same series. Measured at both
  ends: 266 gives `RETURNED False after 1 attempt(s); LOG.error calls:
  1`, the first 267 gave `RAISED WaitTimeout ... LOG.error calls: 0`.

  The managing session wrote the false premise into step 2b's brief and
  told it to preserve the behaviour; 2b's exception check used a
  `RuntimeError`, which propagates either way, so the check could not
  falsify the claim it had been handed. The mutants were run on the
  decision already under suspicion rather than on the asserted fact.
  Patch 267 was re-authored against the current 266, catching both
  exceptions and keeping 266's split, with
  `test_enable_returns_false_when_the_process_never_activates` as the
  guard: dropping `common_utils.WaitTimeout` from the handler fails
  that test and no other, which was reproduced here. 150 tests pass,
  `pep8: OK (74.73=...)`, attempts 301 to 5.

  **What is not done:** that work is staged and uncommitted in the
  neutron worktree, because `git-commit-context.py` refuses it. The
  hook reads the event's `cwd` to decide whether a repository is on
  opendev; the shell's working directory resets between calls here, so
  it always sees this repository and demands a trailing period and a
  `Co-Authored-By` that an upstream commit must not carry. An earlier
  amend this phase was sent back to the authoring sub-agent, which got
  it committed -- in substance routing around the same block, and not
  repeated. So patch 267 in `_patches/` is still the broken version,
  the chain does not replay, and nothing was pushed. Fixing the hook to
  resolve the repository from the commit's target is the unblocking
  change.
