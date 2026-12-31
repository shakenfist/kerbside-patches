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

He is right, and the cost is worse than the comment says. Verified by
reading upstream master at `07b646c8bd` (the series' `source_sha`):

- **`enable` makes up to 300 attempts, not one.**
  `DhcpLocalProcess.enable` is
  `common_utils.wait_until_true(self._enable, timeout=300)`, and
  `wait_until_true` (`neutron/common/utils.py:728`) calls its
  predicate, then sleeps `sleep=1`, until the predicate is true or the
  budget is spent. `_enable` is not a probe: each call does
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
  the pre-pyroute2 `ip_lib`. Nobody chose 300 attempts; it is the
  unbind-race retry with a slow-spawn timeout pasted on to it.
- **The whole 300 s is spent under the sync lock.** `sync_state` is
  `@_sync_lock` (`neutron/agent/dhcp/agent.py:343`) and holds
  `_SYNC_STATE_LOCK` across `futures.wait` on the
  `num_sync_threads`-wide pool, so the lock is held until the slowest
  network finishes. Eight `@_wait_if_syncing` callers take the same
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
| 1 | 266 | Say why the start failed (new) |
| 2 | 239 | Do not report ports of a network with no dnsmasq (1012618) |
| 3 | 267 | Bound the start retry (new) |
| 4 | 268 | Back off resyncs for a network that will not start (new) |
| 5 | 269 | Report networks whose DHCP failed to start (new) |
| 6 | 240 | Keep every segment's subnets on the cached network (1012619) |
| 7 | 247 | Annotate the DHCP driver's return types (1019149's base) |

Patch 266 goes **before** 239, which is the one piece of this work
that is better off there: it is a pure logging change that stands on
its own merits, it needs no argument about retry policy, and without
it patch 239 turns a reasonless ERROR into a message the agent emits
every few seconds. 267, 268 and 269 must follow 239 because their
justification is that 239 made abandoning a network temporary.
Inserting 266 and the three follow-ups rebases 239, 240 and 247 onto
new parents without changing their diffs; neutron's copy condition for
`Code-Review` is `changekind:TRIVIAL_REBASE OR is:MIN`, so 240's `+2`
survives that.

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

Patch 266, `dhcp: Log why the dnsmasq process failed to start`, first
in the chain.

### Decisions

1. `_enable` keeps its `ProcessExecutionError` branch and its
   per-attempt `LOG.debug`, and additionally records the error on the
   instance. `enable`'s existing `LOG.error` carries it, so an
   administrator at the default level learns what dnsmasq said.
2. No behaviour change and no release note. The point of the patch is
   that it is a two-minute review.
3. Do not widen the `except` to bare `Exception` here. That any other
   exception escapes `enable` is a real finding, but it is a
   behavioural change and belongs with patch 267 or in its own
   change; record it in the findings document either way.

### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | low | sonnet | none | Patch 266 per the Decisions, on the series tip. Test in `neutron/tests/unit/agent/linux/test_dhcp.py`: a driver whose `spawn_process` always raises asserts the logged ERROR contains the error text. Put the ORDER insertion in this step so the chain is valid from here on. |

### Definition of done

- [ ] `tox -e py3 -- neutron.tests.unit.agent.linux.test_dhcp` passes, and the new test fails with the patch reverted.
- [ ] `_build/test-apply.sh --skip-tests neutron-dhcp-agent-fixes` passes with 266 first in ORDER.

## Phase 2 --- bound the start retry

Patch 267, `dhcp: Bound the dnsmasq start retry`, immediately after
239.

### Decisions

1. **Reproduce first.** Step 2a writes a test at the series tip that
   counts `spawn_process` calls for a driver that always raises, and
   asserts the count is 300 and that the call takes the whole budget
   with `time.sleep` mocked. If it is not 300, stop and report: the
   premise of the phase is wrong.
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
- [ ] The ten-minute simulation in 3a's test makes fewer than ten `get_active_networks_info` calls for one permanently broken network, against roughly 120 before.

## Phase 4 --- rebuild the chain and answer the review

### Decisions

1. Rebuild the whole series in order, run `_build/test-apply.sh
   neutron-dhcp-agent-fixes` with tests, and
   `tools/gerrit-pre-push-lint --stack 7`.
2. Draft the reply to 1012618 for Mikal: which patch answers which
   half of Brian's comment, why the sync lock is not being
   restructured, and the attempt-count and RPC-count numbers from
   phases 2 and 3. The draft goes in this plan's progress log, not
   straight to Gerrit.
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

## Progress

- 2027-01-01 (AEDT): Plan written. Facts in the Situation were read
  from upstream `07b646c8bd` and from Gerrit in this session; the
  review quotation is Brian Haley's comment on patch set 6 of
  1012618, dated 2026-12-16.
