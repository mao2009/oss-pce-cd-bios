# CI optimization part 1 (Issue #895): contract-preserving changes

This documents the first optimization slice and the sequenced follow-ups.
Nothing here changes a verification contract: the six Required checks keep
their names and signals, every worker still runs unconditionally, and the
docs-only fast path stays disabled until its proof exists.

## Implemented in this slice

1. **Old-HEAD CI cancellation (part of #895, #853, #855).**
   Top-level `concurrency` on the four PR workflows (ci, api-source,
   core-harness, core-bcdbin). `cancel-in-progress` is true only for
   `pull_request` events, so push-to-main runs never cancel each other.
   Cancellation never reports SUCCESS for any check: a cancelled old HEAD
   simply stops consuming runners.
2. **Host double-run removal (part of #895).**
   ci.yml `host-tests` ran `make test` AND `ci_sharding.py run-host`
   (about 9m59s each in run 45990514643, cited as reference, not as a
   claim). Both use the same default-pattern discover over `tests/host`
   (6496 IDs locally), both fail closed on a missing cc65, both exit
   non-zero on failure, and the aggregate REDs on failures/errors plus a
   manifest check. run-host is now the single execution, with evidence.
   `tests/host/test_host_isolation.py` pins the single-execution contract;
   nightly.yml still runs `make test`.
3. **Shadow planner wired to the CI execution path, advisory only (#895-A).**
   New `planner` job in ci.yml runs `test_staging_select.py --json` and
   publishes the level to the per-run job summary. It gates nothing:
   verify-full/verify never need it (pinned by
   `tests/host/test_ci_planner_wiring.py`), and the same file pins the
   planner/CI vocabulary match (selector checks == ruleset six ==
   canonical map checks; every L3 make target exists).
   No artifact upload: the artifact guard requires every intermediate
   upload to have a downloading consumer job, and no gate may consume an
   advisory plan, so summary-only is the guard-compatible wiring.
4. **Timing measurement base (#853/#855-F).**
   New `tools/ci_perf_report.py` (with `tests/host/test_ci_perf_report.py`)
   renders per-shard durations, sum (runner-time proxy) and max
   (critical-path proxy) from the evidence verify-full already downloads.
   It exits 0 with loud MISSING rows, so measurement can never RED a
   Required check. Runner queue/wait time is not in the evidence and is
   not claimed.

## Deliberately deferred (with reasons, not as FOLLOW_UP evasion)

* **Staging gates / label escalation / docs-only fast path (#895-B).**
  Skipping workers changes Required-check signals and needs branch-ruleset
  semantics plus owner approval. The advisory planner plus the measurement
  base are the prerequisites; gating is a separate owner-approved proposal.
* **Toolchain/setup caching (#849-E).**
  Blocked: `actions/cache` is not in the artifact guard `KNOWN_ACTIONS`
  allowlist, and the guard jobs run the trusted main copy, so adding it
  REDs Required checks until a guard change merges first (owner decision).
  No new action may be introduced without that reviewed guard change.
* **Common build job / artifact reuse.**
  Changes the provenance handoff shape; needs guard-reviewed design plus
  the timing data this slice starts collecting.
* **Shard rebalancing (#846-D).**
  No unmeasured churn: rebalance only on the data the new timing report
  collects over several runs.

## Validation for this slice

* New/updated host tests RED on origin/main (missing planner job) and
  GREEN here; guard static + placement checks pass; provenance content
  scan passes on all touched files; planner CLI smoke returns L3
  fail-closed on untracked inputs.
* Required CI on the PR itself plus owner review remain mandatory before
  any merge. No merge without owner approval.
