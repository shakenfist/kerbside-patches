# CI data collection and reporting

The CI pipelines collect two kinds of data over time: container layer
metadata from the image builds, and reliability statistics for the
upstream OpenDev CI jobs this repository depends on.

## Layer data collection

The CI workflow collects layer metadata during the occystrap
image push pipeline and proposes a PR to add this data to the
`data/layers/` directory. This allows tracking of container
layer optimization over time.

In CI, the build uses an occystrap filtering proxy
(`--use-proxy`). kolla-build pushes images directly to the
local proxy as they finish building, and the proxy applies
filters (normalize-timestamps, exclude `.git`) before
forwarding to the CI registry. This overlaps build and push
for faster CI runs. Inspect filters in the proxy capture layer
metadata at each stage of that pipeline (as-built,
post-normalize and post-exclude).

The `collect_layer_data` CI job merges the per-stage records
into one record per image and appends it to a per-image time
series file, `data/layers/<build-name>/<image>.jsonl`. One line
is appended per build run, so the files are structured to
answer two questions: are images getting bigger over time (and
if so, which layer grew), and is the occystrap pipeline
increasing layer reuse between builds?

Use `tools/summarize_layers.py` to analyze the collected data.
It produces `growth`, `reuse` and `stages` reports; see
`--report`.

### Record format

Records are written in a version 2 format that exists because
version 1 was overwhelmingly repetition. A version 1 record inlined a
full `docker history` dump for each of the three stages, and the three
stages differ only in each layer's digest and size, so every layer's
command text was stored three times per record and again in full on
every subsequent run. On the `neutron-server` series that was 71% of
each 94KB record, to express 46 distinct commands across 102 runs of a
9MB file.

Version 2 removes both axes of that repetition. The fields that are
identical across the stages (the command, comment, creation time and
tags) are stored once per layer, with only the per-stage digest and
size kept per stage; and command text is replaced by a short hash
referring to `data/layers/<build-name>/commands.jsonl`, a dictionary
that gains a line only when a command is seen for the first time.
Together those take a record from about 94KB to about 20KB, measured
on real build artifacts.

Version 1 records stay readable -- `tools/summarize_layers.py` expands
version 2 records into the version 1 shape on load and the reports are
version agnostic -- so the existing history was left in place to age
out rather than rewritten. Reports run either side of the change
produce identical numbers. If a future filter ever makes the three
stages describe different layers, the shared fields cannot be hoisted;
the collector detects that, warns, and writes a version 1 record
instead of losing anything.

### Retention

Each series file keeps the most recent `--max-records` runs (90 by
default, about three months of daily builds) and drops the oldest
beyond that. Without a cap `data/layers` had reached 1.6GB and was
growing by about 20MB per run, which is also what pushed PR creation
past GitHub's ten second GraphQL timeout.

Trimming the oldest records is compatible with the union merge driver:
every data branch is cut from the same develop, so concurrent branches
trim the same leading records and only their appends need merging.
`tools/verify-data-merge.py` allows a series to lose records only when
everything still present is newer than everything dropped, so a
retention trim passes and a merge that drops live data does not.

The command dictionary is not trimmed, since records outlive the run
that first recorded their commands. It is rewritten deduplicated on
each run instead: a union merge duplicates its entries whenever two
data PRs both create it from scratch, and leaving that unchecked would
compound on every heal.

The `Check paths` job skips every functional test when only files in
`data/`, `docs/` or `README.md` change, preventing infinite loops when
layer data PRs are merged. The workflow itself still runs and its gates
pass on the skips, which is what lets a data PR go through the merge
queue; see [Continuous integration](ci.md).

The `collect_layer_data` job runs on merge groups, not on pull
requests. A merge group builds every variant once per queue entry, so
the series gets one point per entry, for all three build variants,
rather than one per push. An entry that is later ejected from the
queue has already contributed its point, so the series records builds
that never landed. The pull request is taken from the queue branch's
name and its title looked up; if either fails the data is still
collected and the run is named in the commit and body instead. The
resulting data PR is queued automatically when every file in it is
under `data/` and the repository has a merge queue.

Because every run appends a line to the same per-image files, data PRs
that are open at the same time conflict as soon as one of them merges.
The `heal-data-prs.yml` workflow runs on each push to develop and
re-resolves those conflicts automatically: it union-merges develop into
the conflicted PR branch (git's `union` merge driver, configured in
`.gitattributes`, keeps both sides' appended lines), verifies the
result is append-only and well formed with
`tools/verify-data-merge.py`, and pushes the merge back to the PR
branch. Record order within a file does not matter because
`tools/summarize_layers.py` sorts records by their embedded datestamp.
`tools/heal-data-prs.sh --dry-run` shows what the healer would do.

GitHub's conflict detection ignores merge drivers, so committing
`.gitattributes` is not enough on its own: the merge has to be redone and
pushed, which is the healer's job. It only touches bot-authored data PRs.
A human PR whose branch was cut from (or cherry-picked) a data commit that
has since merged separately conflicts in the same files, but a union merge
there would duplicate the records. If develop already holds every record
the branch adds, take develop's side instead:

```bash
git merge origin/develop           # conflicts in data/**.jsonl
git checkout --theirs -- data/
git add data/
git diff --cached origin/develop -- data/   # expect no output
```

### Automated pull requests

The layer data job, `tools/ci-report-propose-pr.sh` and the daily
rebase (with `--no-queue`) create their pull request through
`tools/create-data-pr.sh` rather than calling `gh pr create` directly.
A data PR touches every time series file at once, and GitHub terminates
any GraphQL request that takes longer than ten seconds with `HTTP 502:
502 Bad Gateway`. The `createPullRequest` mutation has already taken
effect when that happens, so the pull request exists and only the
response was lost -- comparing a PR's `createdAt` against the 502 in the
job log shows exactly ten seconds. Layer data runs from 2026-08-28
onwards failed this way, each with its pull request created and merged
regardless.

`create-data-pr.sh` treats a failed create as inconclusive: it asks
GitHub whether a pull request now exists for the head branch, succeeds
if one does, and only retries a branch that genuinely has none. Any
pull request for the head counts, merged ones included, so a re-run of a
layer data job whose pull request already merged does not append its
record a second time. A caller whose head branch outlives its pull
request (the daily rebase's is named for the date) passes
`--head-reused`, and then only an open one counts, so a failed create is
never mistaken for success by the old one. A pull request found after an
error, or already there, is also asked for the `--reviewer` and
`--assignee`, which `gh` requests in a second call that the error may
have lost.

## CI reliability reporting

The `CI reliability reporting` workflow (`ci-reporting.yml`, run on
demand via workflow_dispatch) tracks the health of the upstream OpenDev
CI jobs that this repository depends on. The workflow_dispatch form has
a dropdown selecting which report to refresh; the report catalogue
lives in `tools/ci-report.sh` and currently covers:

- `mariadb-ist` -- how often mariadb scenario jobs log the Galera error
  `IST didn't contain all write sets`, which is terminal for the
  joining node under the current `mariadb_recovery` flow (upstream
  MariaDB MDEV-36621 / MDEV-33089).
- `wsrep-sync-fatal` -- hard failures of the `Wait for first MariaDB
  service to sync WSREP` bootstrap handler, the failure mode fixed by
  kolla-ansible change 989612.
- `libvirt-limit` -- how often Kolla CI builds log the libvirt message
  `Client hit max requests limit`, the failure mode fixed by
  kolla-ansible change 995171. Kept to confirm the fix holds; it
  should stay at zero.
- `scheduler-unhealthy` -- how often kolla-ansible's post-deploy and
  post-reconfigure `check-failure.sh` finds `nova_scheduler`
  unhealthy. The container healthcheck is `healthcheck_port
  nova-scheduler 5672`, which asserts an established AMQP connection,
  at a 30 second interval with 3 retries -- 90 seconds of tolerance.
  Every kolla-ansible deploy and reconfigure SIGTERMs the scheduler's
  cotyledon workers and takes a very consistent ~163 seconds to
  respawn them, during which no process holds a connection and the
  probe correctly reports unhealthy. Whether a job fails is therefore
  down to where its sanity check lands relative to that window.
  Measured over 30 days this hits 328 builds and is fatal to 118 of
  them, spread evenly across rocky-10, ubuntu-noble and debian-trixie
  on OpenDev's own nodes, so it is an upstream defaults mismatch
  rather than anything about our hardware. Raising
  `nova_scheduler_healthcheck_retries` past the reload window is the
  workaround this report justifies. That landed upstream as change
  999789 on 2026-08-19, which the report now carries as its
  `fix_merged` date, so the chart marks the boundary and the report
  becomes a measurement of whether the fix worked.
- `ovs-create-tap` -- os-vif refusing to pre-create a TAP device for a
  hybrid-plugged OVS port, logged by nova-compute as `create_tap is
  only supported for VIFOpenVSwitch`. Neutron's ML2/OVS mechanism
  driver began advertising `ovs_create_tap` on 2026-07-31 without
  consulting `OVS_HYBRID_PLUG`; nova copies the flag onto a shared
  port profile before it chooses `VIFBridge`, and os-vif then rejects
  the plug, so no instance boots at all. Kolla-Ansible hardcodes the
  hybrid firewall driver, so Kolla CI is exposed as soon as it picks
  up a new enough neutron. We tripped it first because we rebuild
  from master daily -- our patch178 opts out locally, and this report
  watches for the same failure reaching upstream.
- `fluentd-missing-logs` -- how often `check-logs.sh` aborts a job
  because fluentd never started tailing a log file under
  `/var/log/kolla`, logged as `no match for <file>`. Its
  `check_fluentd_missing_logs()` requires every non-exempt log file to
  have a matching `following tail of <file>` line in `fluentd.log` and
  treats a gap as critical, but it never waits for one to appear.
  fluentd's `in_tail` discovers files created after it started only on
  its `refresh_interval`, which Kolla leaves at the 60 second default
  (every `following tail of` line in a build lands on the same
  once-a-minute tick), so any service whose first log line arrives
  within a minute of the check is reported missing even though nothing
  is wrong. That makes the exposure a function of deploy order rather
  than of the service: `ansible/site.yml` applies masakari second to
  last and skyline last, and heat and horizon are also in the tail, so
  those are the names that show up. A second, rarer path reaches the
  same signature -- fluentd only refreshes while its output plugin is
  healthy, so an OpenSearch stall (`Could not communicate to
  OpenSearch`) stretches the window, and the script's guard loop for
  that greps only the last five lines of `fluentd.log`, so it stops
  waiting when the warning scrolls out of view rather than when fluentd
  has caught up. A genuine gap -- a service fluentd is not configured
  to collect at all -- looks identical in the chart but reproduces on
  every run of that scenario. The `log_url` column in the CSV points at
  the `fluentd-error.txt` naming the files, which is what tells the
  cases apart.
- `haproxy-layer7-timeout` -- how often a control plane API stalls long
  enough for haproxy to mark its backend DOWN with `reason: Layer7
  timeout`. A Layer7 timeout means the service accepted the connection
  but did not answer the HTTP health check within haproxy's 10 second
  window, which is a different thing from the `Layer4 connection
  problem, Connection refused` seen while services are still starting
  during a deploy. Any tempest request in flight across that window
  comes back 502 or 504 and fails the job, usually as a handful of
  unrelated-looking network or compute tests. The service that stalls
  varies between keystone, neutron-server and nova-api, which is what
  distinguishes node-wide resource starvation from a bug in any one
  service. The report deliberately sets no job filter, because which
  jobs stall is the question: the CSV's `job_name` column carries the
  breakdown. A first scan of a two day window on 2026-09-09 found 35
  of 722 builds affected (4.8%), 31 of which failed, and the exposure
  was strikingly uneven. The plain scenario jobs were untouched --
  zero across 72 builds of `kolla-ansible-{debian-trixie,rocky-10,
  ubuntu-noble}` -- while the nested virt and NFV jobs were nearly
  always hit: 5/5 on both `debian-trixie-nfv` and `ubuntu-noble-nfv`,
  6/7 on `rocky-10-kvm`, 4/7 on `debian-trixie-kvm`, and both aarch64
  builds in the window. So the signature tracks jobs whose nodes are
  doing something expensive (nested virtualisation, NFV feature sets,
  emulated aarch64) rather than jobs with a large control plane: the
  cells jobs, which pack a super conductor plus three cells onto one
  16GB nodeset, were only 1 of 27. That single cells hit is the one
  that failed our own change 976889. Note also that three of the 35
  builds passed despite stalling, so a hit is a strong but not
  perfect predictor of failure -- treat the CSV's `result` column as
  part of the signal rather than assuming every hit is a job loss.
- `mariadb-collation` -- how often a database migration aborts with
  MariaDB error 1267, `Illegal mix of collations`. Newer MariaDB
  resolves a bare `CHARACTER SET utf8mb3` (no `COLLATE`) to
  `utf8mb3_uca1400_ai_ci` rather than the historical
  `utf8mb3_general_ci`, and the two do not compare, so a JOIN between a
  table that named a charset and one that did not now aborts. The
  flip is [MDEV-25829](https://jira.mariadb.org/browse/MDEV-25829),
  which landed in MariaDB 11.5.1: it did not change the compiled-in
  defaults but gave the `character_set_collations` variable (added in
  11.2) a non-empty default mapping every Unicode charset to its
  uca1400 collation. CI brackets that exactly -- on 2026-09-21
  `debian-trixie` (MariaDB 11.8.6) hit this while `ubuntu-noble` and
  `rocky-10` (both 11.4.13) did not -- so exposure tracks the MariaDB
  version rather than the distro as such. Note that Kolla's own
  `galera.cnf` already pins `collation-server = utf8_general_ci`, which
  does not help: a table that names a charset takes the server's
  charset-default mapping and never consults the database default. The
  documented way back is `character-set-collations=''`.
  A 30 day scan on 2026-09-22 found 82 hits across 12,953 builds, all of
  them in `kolla-ansible-debian-trixie-magnum`, all job failures, and all
  with exactly six matches -- a deterministic signature rather than a
  flake, and magnum is the only service whose migration chain straddles
  the two declaration styles. `rocky-10-magnum` and `ubuntu-noble-magnum`
  ran the same migrations 166 times on 11.4.13 with no hits, but they
  fail for unrelated reasons, so trixie-magnum turning green is not a
  usable signal that a fix worked. Why only trixie sees a newer MariaDB
  is itself a Kolla bug: `kolla/template/repos.yaml` pins the MariaDB
  11.4 repository for all three distros, but its Debian entry can only
  offer `bookworm` builds ("11.4 does not have trixie builds yet"), so
  the trixie image resolves to Debian's own MariaDB 11.8 instead. That
  makes trixie an accidental preview rather than an outlier -- rocky and
  noble get the same exposure as soon as that pin moves past 11.5. The
  scan also cannot see the more serious case, because Kolla's upgrade
  jobs run the same trixie containers on both sides, so every table in
  them was created under the new MariaDB; a database created under an
  older MariaDB and later served by a newer one has no CI coverage at
  all. Our patch193 pins the mapping in `galera.cnf` and patch194 warns
  from `kolla-ansible check` when a database already holds both
  collations -- the MariaDB prechecks cannot do it, because they run
  before any schema exists on a fresh deploy and against the
  pre-upgrade schema otherwise, and the mixture is created by the
  service migrations partway through the run. Both are carried in the
  `kolla-ansible-mariadb-collations` stream. patch195 in
  `magnum-mariadb-collations` is the change that actually unbreaks the
  job: `nodegroup`, `federation` and `magnum_service` are created without
  a character set while magnum's other ten tables and its
  `models.table_args()` both ask for `UTF8`, so declaring it on those
  three makes every magnum table resolve the same way.

  Our own functional tests carry a reproduction of this. The master
  all-in-one and multinode jobs deploy trixie containers, so
  `etc/globals-master.yml` sets `enable_magnum: true` and
  `tools/bootstrap-kolla-ansible` writes
  `/etc/kolla/config/galera.cnf` with `character-set-collations = ''`.
  That is patch193's effect delivered through kolla-ansible's
  supported `node_custom_config` merge rather than through the patch
  stream, which keeps the kerbside series about kerbside. Removing
  that file is how to reproduce the upstream failure on demand.

  Two runs of that job pair establish the fix. Without the galera.cnf
  override the three debian-container all-in-ones and the multinode job
  all abort in `c04e925e65c2_nodegroups_v2` with error 1267, while the
  ubuntu-container job passes on MariaDB 11.4 as a control; with it,
  the same commits produce no 1267 at all and magnum bootstraps to
  completion on 11.8. Enabling magnum also exposed a second, unrelated
  break: `magnum-cluster-api` still imports `pkg_resources`, which
  setuptools 82 removed, so `magnum_conductor` aborts on startup on the
  debian and rocky images. patch196 in `kolla-magnum-setuptools-pin`
  pins setuptools below 82 until a magnum-cluster-api release includes
  https://github.com/vexxhost/magnum-cluster-api/pull/1156, which drops
  `pkg_resources`; it is the same shape as the pin Kolla carried for
  horizon and then reverted.

  Magnum is the first casualty, because its migration chain straddles
  the two styles -- `bay`/`cluster` was created in 2015 with
  `mysql_DEFAULT_CHARSET='UTF8'` and no collation, while `nodegroup`
  was added in 2019 naming no charset at all. `c04e925e65c2_nodegroups_v2`
  then runs `UPDATE nodegroup INNER JOIN cluster ON
  nodegroup.cluster_id=cluster.uuid`, which fails outright and takes
  the whole `kolla-ansible deploy` with it --
  `kolla-ansible-debian-trixie-magnum` failed 18 of its last 20 builds
  when this report was added on 2026-09-22, and Zuul's retention shows
  it red as far back as it goes (2026-07-25).

  That deterministic breakage is not itself the interesting part, and
  the chart will sit flat while it lasts. The report exists because the
  target string names no project: magnum's chain is simply old enough
  to straddle the change first, and any other service whose chain does
  the same will produce the identical error. The `job_name` column is
  therefore the point of the report -- it is what tells you whether
  this stays one broken service or spreads as MariaDB rolls forward.
  The suffixes are the ansible run logs rather than a service log
  because the traceback is emitted by the bootstrap container and
  captured by the failing ansible task, not written under
  `/var/log/kolla`. Set `fix_merged` once a fix lands upstream.
- `ovn-metadata-agent-missing` -- how often the
  `neutron_ovn_metadata_agent` container dies at start with
  `kolla_start: line 27: exec: neutron-ovn-metadata-agent: not found`.
  Neutron removed the standalone OVN metadata agent, which had been
  deprecated since 2024.2, together with its console script in neutron
  change 998787 ("ovn: Remove standalone OVN Metadata agent"), merged
  2026-09-30 and announced the same day on openstack-discuss
  ("Any project, CI or deployment tool still relying on this agent needs
  to be migrated to the OVN agent"). Metadata is now served only by the
  `metadata` extension of `neutron-ovn-agent`. Kolla-Ansible still deploys the old container
  for every ML2/OVN deployment, so once Kolla's published master images
  picked up that neutron the container restart-loops, the `Restart
  neutron-ovn-metadata-agent container` handler times out on an
  unhealthy container, and `kolla-ansible deploy` fails. The last
  `kolla-ansible-ubuntu-noble-ovn` pass was 2026-09-30 14:23 and the
  first hit was 2026-10-02. Since then every
  `kolla-ansible-{debian-trixie,rocky-10,ubuntu-noble}-ovn` and
  `-ovn-upgrade` build has failed on every change. Those jobs are
  non-voting, so they fail quietly rather than blocking the gate. The
  upstream fix is the switch to the OVN agent extension, proposed as
  kolla-ansible 996083 and 996078 (and the competing 997744), none of
  them merged when this report was added on 2026-10-07. Our own
  functional tests deploy ML2/OVS and are not exposed.

  Like `mariadb-collation`, this is deterministic rather than a flake,
  so the chart sits at 100% until the fix lands. The `job_name` column
  shows the blast radius beyond the scenario jobs, and `fix_merged`
  marks the switch once it merges. The signature file stops being
  published once Kolla-Ansible no longer deploys the standalone agent,
  so the report also names `container_logs/ovn_controller.txt` as a
  denominator. That keeps fixed builds visible as misses instead of
  dropping out of the report altogether.
- `galaxy-install` -- how often `kolla-ansible install-deps` gives up
  fetching collections from galaxy.ansible.com (`Failed to install
  Ansible collections`). The job dies before deploying anything, so a
  hit is pure infrastructure noise, and every kolla-ansible job,
  voting ones included, is exposed. The background rate is under 1% of
  builds: read timeouts, TLS handshake timeouts, and ansible-galaxy
  crashing with `KeyError: 'results'` on a truncated API response. From
  about 03:00 UTC on 2026-09-21 connection resets pushed it to 7-20% of
  builds a day, arriving in bursts separated by clean stretches of
  several hours, so a few quiet hours are not evidence of recovery.

  The failures are confined to one provider. Of 3,366 kolla and
  kolla-ansible builds from 2026-09-21 to 2026-09-24, all 879 hits ran
  on `vexxhost-ca-ymq-1` (48% of that provider's builds), and none of
  the 1,526 builds on the nine other providers failed this way. The
  pre-outage background is the same shape: 36 of 37 hits from
  2026-09-15 to 2026-09-20 were on vexxhost. The problem is the network
  path from that region to Galaxy, not Galaxy itself, so it belongs
  with OpenDev infra (or in a collection mirror or install-deps retry
  in kolla-ansible CI), not in any change under test. The CSV's
  `provider` column (see below) is where to watch that split.

  The job filter excludes kayobe, which installs its collections
  differently: none of 789 failed kayobe builds over the same period
  contained the string.
- `mariadb-service-check` -- how often the `service-check` role fails a
  `kolla-ansible deploy` or `upgrade` with `The following mariadb
  containers are unhealthy: mariadb`. It fires shortly after the
  mariadb rolling restart, on a node whose WSREP state already reads
  `Synced`, so the database is fine and the check lands before the
  container healthcheck catches up. `service-check` was a silent no-op
  until kolla-ansible change 991842 ("Fix container unhealthy checks")
  fixed its filter on 2026-10-16, backported to stable/2026.1 as
  1010920 the same day. The race is therefore older than the
  signature: the check only began reporting it on that date, and the
  chart has nothing to show before then. A three day scan of the
  `-mariadb-upgrade` jobs on 2026-10-28 found it in 8 of 63 master
  builds (13%), spread across debian-trixie (2), rocky-10 (3) and
  ubuntu-noble (3). Every hit was in the initial stable/2026.1 deploy
  rather than the upgrade itself, and one was in the gate. The
  `service-check` task is fatal, so every hit failed its job, and the
  ubuntu-noble job votes.

  The report sets no job filter. Every scenario deploys mariadb and
  then runs `service-check` against it, so the `job_name` column shows
  whether only the multinode mariadb jobs lose the race or the
  single-node scenarios do too. That is the first clue to where a fix
  belongs: in the mariadb role's restart handlers, so they wait for the
  container to report healthy and not just for WSREP to sync, or in
  `service-check` itself. It scans the same ansible logs as
  `mariadb-collation`, so a refresh costs no more per build than that
  report already does. No bug has been filed yet; set `fix_merged` once
  a fix lands.

Each report is a target string plus the log file(s) to scan for it; the
shared scan/aggregate/chart engine is `tools/count_ci_log_errors.py`
(generalized from the earlier `count_libvirt_errors.py`, which was
prototyped in a separate repository). The chart marks the fix-merge
boundary, once a fix has merged, so the before/after effect stays
visible over time.

A report's denominator is implicit: it is the set of builds that
published any of its log files, because a build with no matching file is
not recorded at all. That is usually what you want, but it breaks for a
signature whose log file only exists when the check has already failed.
`fluentd-missing-logs` is such a case -- `fluentd-error.txt` is written
only when `check-logs.sh` finds something critical, and the job then
fails, so on its own the report would chart a constant 100% hit rate
over a handful of builds. It therefore names a second log suffix,
`kolla/fluentd/fluentd.txt`, purely as a denominator: fluentd's own log
is published by exactly the builds where the check runs, and can never
contain the target string, so those builds are recorded as misses and
the hit rate becomes a real per-build failure rate. Use the same trick
for any future signature that is only published on failure, or whose
log file stops being published once the fix lands
(`ovn-metadata-agent-missing`).

Every row also records the nodepool `provider` the build's nodes ran on
(for example `vexxhost-ca-ymq-1-main`), read from the build's
`zuul-info/inventory.yaml`, and each run's summary prints builds and
hits per provider. Some failures belong to one cloud's network rather
than to anything under test -- `galaxy-install` is entirely
`vexxhost-ca-ymq-1` -- and the provider column is how to tell. The
inventory is only fetched for builds that published a matching log
file. Rows recorded before the column existed have it empty: the
scanner adds the column to older CSVs on its next run, but their builds
are already checkpointed and are not refetched.

State lives in `data/ci-reporting/` (per-report CSVs, their
checkpoints, and the charts) and is committed to the repository. Runs
are incremental: the committed checkpoint means only builds newer than
the previous run are fetched, and the Zuul API is listed exactly once
per run, keeping load on OpenDev's infrastructure to a minimum. Each
run uploads the refreshed data as a workflow artifact and proposes a PR
updating the committed data.
