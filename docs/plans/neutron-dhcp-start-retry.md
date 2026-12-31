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
  network finishes. Nine `@_wait_if_syncing` callers take the same
  lock, among them `dhcp_ready_ports_loop`, which runs every 0.2 s and
  is what tells the server a port's DHCP is ready. One hopeless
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
- **Retry shape and budget.** Default: attempts at 0, 1, 2, 4 and 8
  seconds -- five attempts in about 15 s -- as module constants in
  `neutron/agent/linux/dhcp.py`, with no new configuration option.
  Five attempts over 15 s covers the unbind race of bug #1811126 with
  room to spare, since that race resolves in the time it takes the
  kernel to release a socket. If a reviewer defends the 300 s on
  behalf of bug #1849676's slow systems, the fallback is to keep 300 s
  as the budget and make the sleeps exponential, which cuts the
  attempts from 300 to 8 and the wasted work with them, but leaves the
  stall. Take that trade to review rather than pre-empting it.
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

Patch 267, `dhcp: Bound the dnsmasq start retry`, after 266.

### Decisions

1. **Reproduce first.** Step 2a writes a test at the series tip that
   counts `spawn_process` calls for a driver that always raises.
   Expect about 300 -- `wait_until_true` evaluates the predicate
   before testing a strict `elapsed_time > timeout`, so 301 is the
   likely figure and the assertion must be a range, not equality. If
   the count is of a different order, stop and report: the premise of
   the phase is wrong. Patch both `time.time` and `time.sleep` in
   `neutron.common.utils`, per phase 1's survey; patching the sleep
   alone makes the test spin for 300 real seconds.
2. **Replace `wait_until_true` with an explicit loop** over the
   backoff constants of the Open questions, rather than passing a
   larger `sleep` to `wait_until_true`, whose interval is fixed. Keep
   `enable`'s contract from patch 239 exactly: `True` when the process
   started, `False` when it did not.
3. **The release note is the argument.** It says what the old
   behaviour cost (a resync blocked up to 300 s while holding the sync
   lock), why a short budget is safe now (patch 239 retries instead of
   caching a dead network), and that a network needing longer than the
   budget is retried on the next resync rather than abandoned.
4. The commit message cites 157e09e6af and aedc099176 and says the
   unbind race they fixed is still covered. A reviewer who remembers
   bug #1849676 must be able to see it was considered.

### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | medium | sonnet | none | Reproduce per Decision 1. Report the attempt count and the wall time with and without mocked sleep; leave the test uncommitted. |
| 2b | high | opus | none | Patch 267 per Decisions 2 to 4, on top of 239, including 2a's test turned into a regression test for the new attempt count. Tests in `test_dhcp.py`. Release note. |

### Definition of done

- [ ] 2a's test shows 300 attempts at the tip of 239 and the new count at the tip of 267.
- [ ] `tox -e py3 -- neutron.tests.unit.agent.linux.test_dhcp neutron.tests.unit.agent.dhcp` passes at 267.
- [ ] `tox -e pep8` passes at 267.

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
