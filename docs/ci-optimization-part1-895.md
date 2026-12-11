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
   B2 fix: the group is now workflow plus PR-number-or-run_id. PR runs
   share one group per workflow and PR (a newer HEAD cancels only its own
   superseded run); every non-PR run (push, workflow_dispatch) carries its
   own run_id, so main and manual runs never replace each other.
   The group contract is regression-pinned by
   `tests/host/test_ci_concurrency.py` (same-PR update, different PRs and
   workflows, three consecutive main pushes, push/dispatch overlap,
   multiple dispatches, PR/non-PR separation, plus a RED fixture showing
   the old ref-only template colliding).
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
   R2-1 fix: reporter measures direct/static shards as the sum of their
   complete, valid per-unit durations (the producer records no root
   duration there); host/real-core use the producer root wall time.
   Methods are explicit per row (shard-wall vs sum-of-units, in both the
   table and the JSON summary); incomplete or invalid unit sets degrade
   to INVALID gap rows, never to zero-filled measurements.
   B1 fix: the plan lives in `$RUNNER_TEMP/plan.json` (outside the repo;
   redirecting into the repo root made the selector classify its own
   output as untracked input and fall back to L3). BASE is the PR event's
   fixed base SHA (immune to origin/main movement); push/dispatch name
   origin/main explicitly and fall closed to L3 on an empty set. The
   summary reports level, fallback reason, and the compared head/base.
   The planner runs after scope+provenance (pre-execution boundary) and
   stays advisory: no gate depends on it.
4. **Timing measurement base (#853/#855-F).**
   New `tools/ci_perf_report.py` (with `tests/host/test_ci_perf_report.py`)
   renders per-shard durations, sum (runner-time proxy) and max
   (critical-path proxy) from the evidence verify-full already downloads.
   It exits 0 with loud MISSING rows, so measurement can never RED a
   Required check. Runner queue/wait time is not in the evidence and is
   not claimed.
   B3 fix: only the measurement step is non-gating (step-level
   continue-on-error); the mandatory aggregate, ROM/manifest, and handoff
   steps still fail closed. Duration validation is strict (missing,
   mistyped, non-finite, or negative durations, bad counts, or bad unit
   timings degrade to INVALID gap rows), and the table renders the row
   status.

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

## Part 2: staging executor parallelism (Issue #1033)

`tools/ci_staging_execute.py` gained opt-in parallel execution
(`--jobs 1/2/4/8/16`, default 1 = serial-compatible) over a static DAG
(`tools/ci_staging_dag.py`) built from measured per-command write-sets.
Serial handoff validation, the canonical argv allowlist, the single
trailing L4 sweep gate, fail-closed first-failure stop (with
process-group kill and deterministic plan-order results), and the
advisory-only labeling are unchanged. The workflow still invokes the
executor without `--jobs`, so current CI runs the serial path.

Parallel mode with real command sets remains **experimental**: no full-L3
parallel correctness or wall-time claim is made here. The bounded host
regression `tests/host/test_ci_staging_wave8_minors_1039.py` does run the
executor for real at `--jobs 4` over the fastest safe wave (`check`,
`verify-build-diff`) with a stand-in `make` that only rendezvouses, then
asserts both process groups are gone; it pins pool concurrency and child
reaping without building a ROM or running a test suite.

Measured L3 waves (greedy, from `dag.waves(FULL_L3_SEQUENCE)`):
`build | test | test-real-core | check,verify-build-diff |
rom-provenance | dev-integration | dev-release-gate-blocked`.
Heavy commands are necessarily serial (shared-tree read/write
hazards, proven by a real concurrent run that corrupted `smoke.o`).
Per-command walls below each come from a different run/record (bases in
the table; recorded in PERF_NOTES.md, folded into this doc at commit
be67d6cd) -- they are not one measured L3 wall, so their sum is an
arithmetic total, not a run result:
`test-real-core` 1670.8 s (single run) dominates the 2189.9 s sum of
parts (`build` 0.06 s, `test` 356.26 s from the full-L3 `--jobs 4`
attempt that fail-stopped at `test` on an environmental shallow-git
failure, `check` 2.70 s, `verify-build-diff` ~0 s, `rom-provenance`
<1 s, `dev-integration` 159.0 s single run,
`dev-release-gate-blocked` 0.06 s). Share figures and their
denominators: ~76.3% = 1670.8 / ~2190 (sum-of-parts denominator);
the ~82% figure uses a partial denominator excluding the 159 s
`dev-integration` single-run figure (1670.8 / ~2031). Neither is a
single-run L3 measurement. Command-level parallelism therefore yields
~0% on full L3 (parallel wall ~= serial wall). Fast subset measured:
`--jobs 1` 3.664 s vs `--jobs 4` 3.476 s (within noise; median-of-5
recommended before citing). The 60% staging goal is not achieved;
reaching it would need `test-real-core` decomposition (follow-up
#1038). No 5-minute/10-minute bound is claimed. F3/F7/F8 review minors
(#1039) are addressed in the executor: timeout partial output is retained,
Popen failures cover `OSError`/`ValueError`/`SubprocessError`, and the
bounded real parallel check above is the F7 decision (parallel mode stays
experimental for real command sets).
Independent reviews: BLOCKED on 1 MERGE_BLOCKER (fixed),
then MERGE_READY with 0 MERGE_BLOCKERs.

## Part 3: staging test-real-core decomposition (Issue #1038)

The advisory staging workflow now replaces only the L3 executor's monolithic
`test-real-core` command with five independently scheduled jobs: `direct` and
`rc-0`..`rc-3`. Each job has its own checkout, runs `make setup` and
`make build`, then invokes the same `tools/ci_sharding.py` Required runner for
that group. No co-located parallel mode is introduced: integration tests write
shared `build/debug` paths, so isolated runners are mandatory.

`tools/ci_staging_execute.py --defer-realcore-to-split` is opt-in and
fail-closed. It requires exactly one monolithic `{"make": "test-real-core"}`
entry in the effective plan. L3 handoff coverage is validated before
deferral, so FULL_L3 semantics do not change. At execution the entry becomes
an unstarted skip whose canonical note is
`deferred-to-split: test-real-core -> direct, rc-0, rc-1, rc-2, rc-3`; it does
not affect the executor exit code. `--validate-only` accepts the same flag,
checks that the entry exists, and spawns nothing. Non-L3 workflow runs do not
pass the flag and retain serial behavior.

The aggregate job asserts that all five split needs succeeded, downloads their
staging-scoped `intermediate-staging-rc-*` artifacts, and calls
`ci_staging_realcore.py aggregate --identity-json`. The identity binds
`github.sha`, `run_id`, and `run_attempt` plus the authoritative cc65 and
Geargrafx pins read through `ci_sharding._tool_pins()`. Missing, duplicate,
unknown, failed, tampered, or unexpectedly skipped group evidence remains RED.

### Scope union

The split imports `DIRECT_UNITS` and `INTEGRATION_SHARDS` from
`tools/ci_sharding.py`; it does not copy or rebalance them. Therefore:

`(FULL_L3 minus test-real-core) + {direct, rc-0, rc-1, rc-2, rc-3}`

has the same test scope as the former FULL_L3 sequence with one monolithic
`test-real-core` entry. The direct group covers the same ordered direct units;
the four module-disjoint groups cover exactly the live integration-test ID
universe. No test is removed or narrowed.

### Wall arithmetic (parallel values are ESTIMATED, not CI measurements)

The only measured staging input remains the 1670.8 s monolithic real-core
wall reported in Part 2. The 653 s four-shard total and 163.25 s/shard target
come from the wall-time-balanced manifest design, not from this workflow run.
Using `serial_vs_split` conservatively (direct phase first, then four shards
in parallel) gives the following arithmetic:

| Quantity | Seconds | Evidence status |
| --- | ---: | --- |
| Monolithic `test-real-core` | 1670.8 | measured input from Part 2 |
| Four-shard total target | 653.0 | ESTIMATED design target (4 x 163.25) |
| Direct residual (`1670.8 - 653`) | 1017.8 | DERIVED ESTIMATE, not separately measured |
| Conservative split real-core wall (`1017.8 + 163.25 + overhead`) | 1181.05 + overhead | ESTIMATED until CI measures it |
| Conservative real-core saving | 489.75 - overhead (29.3% before overhead) | ESTIMATED |
| Full-L3 sum-of-parts before split | 2189.9 | measured mixed-run arithmetic from Part 2 |
| Full-L3 split proxy (`2189.9 - 1670.8 + 1181.05`) | 1700.15 + overhead | ESTIMATED (22.4% before overhead) |

The workflow actually starts all five groups together, so its critical path
can be lower than this conservative `serial_vs_split` model. No parallel wall,
speedup, or staging goal attainment is claimed until CI measures actual group,
queue, setup, and aggregate durations.

### Advisory boundary and residual risks

- Staging GREEN is **not Required GREEN**. Required workflow names, needs,
  runners, manifests, and gates are unchanged.
- Actual split walls, runner queue time, repeated `setup`/`build` cost, and
  aggregate overhead are unmeasured. The 30-minute group and 10-minute
  aggregate timeouts must be evaluated against CI evidence.
- Artifact retention is one day; a later aggregate cannot reconstruct expired
  evidence. Missing artifacts fail closed when the workflow runs.
- Five isolated checkouts increase runner usage. This is intentional to avoid
  shared-tree races, not a claim of lower total compute.
- Local validation is host/synthetic only. No Geargrafx execution, private
  media, commercial-disc observation, or hardware claim is made here.

## Part 4: isolate the release refusal gate (Issue #1035, Seam A)

`api-source.yml` now runs `make dev-release-gate-blocked` in the dedicated
`bios-dev-release-gate-blocked` job instead of inside `bios-dev-full`.
The Makefile target self-provisions through `tools/expect_exit.py` and
`tools/build_rom.py --release-gate`: the latter reads source metadata and
always refuses the incomplete firmware (exit 3 plus `BLOCKED:`). It does not
consume a DEV ROM, cc65, Geargrafx, or another job's build artifacts, so the
new job needs only the existing SHA-pinned checkout, `contents: read`, and a
five-minute timeout. No cache, toolchain setup, fixture build, artifact, or
new action was added. Both workers retain the same `scope` dependency and
`docs_only != 'true'` condition; the workflow-level concurrency and
PR-only cancellation contract is unchanged.

Required semantics are preserved rather than delegated to a new required
check: `bios-dev` still owns the branch-ruleset name and now needs both
workers. Its `always()` aggregate requires `scope` success and both workers
to succeed; if the currently disabled docs-only path is ever enabled, both
workers must instead be skipped. Failure, cancellation, or an unexpected
skip in either worker therefore fails `bios-dev`. `bios-dev-full` also
depends on `bios-dev-release-gate-blocked`, so a failed, cancelled, or
unexpectedly skipped release gate blocks the full worker and the trusted
`guard-bios-dev` publication/attestation chain (guard-bios-dev keeps the
existing artifact-guard-compatible `needs: bios-dev-full` + success gate).
All six Required check names in `tools/test_staging_map.json` are unchanged.

Wiring tests keep existing assertions and add structured coverage for the
extracted job's minimal shape, exactly-once gate execution, aggregate
fail-closed result matrix, dependency-chain publication/attestation
blocking, and main-push attestation dependency on `guard-bios-dev`. No
existing test was removed or relaxed. This split moves one 0.06-second
reference command off the serial diagnostic path; it does not claim a
material wall-time win, and no Geargrafx build or real-core execution is
part of this change. The remaining long `bios-dev-full` steps and broader
CI decomposition are non-goals.

## Part 5: Required CI scope/provenance DAG cleanup (Issue #1034 PR A)

This slice is contract-preserving and makes no wall-time claim.

* **Redundant worker `needs: scope` edges removed in `ci.yml`.** All seven
  worker jobs (`host-tests`, `integration-direct`, `real-core-shard-0..3`,
  `static-release`) now declare `needs: provenance` only. `provenance`
  still declares `needs: scope`, so the scope gate remains transitively
  required before any worker executes. `planner` keeps
  `needs: [scope, provenance]` because it is advisory and not a worker
  gate; `verify-full`, `verify`, and `guard-verify` keep their existing
  needs and explicit result checks.
* **DAG contract tests updated.** `tests/host/test_host_isolation.py`
  `dag_problems` now asserts workers need `provenance` and do not carry a
  redundant direct `scope` edge, while preserving the provenance-before-
  workers, no-worker-work-in-provenance, and verify-full gate ordering
  contracts. Negative mutation tests were updated to the new form.
* **Measurement base retained.** `tools/ci_perf_report.py` remains the
  non-gating measurement/report path for shard evidence; it reports
  MISSING/INVALID rows as measurement gaps and never REDs a Required
  check. Per-test/per-unit durations continue to feed the slowest-units
  pool. Rebalancing decisions require measured evidence, not count ratios.
* **#1038 reserved paths.** This PR does not touch
  `.github/workflows/staging-dev.yml`, `tools/ci_staging_execute.py`,
  `tools/ci_staging_realcore.py`, or
  `tests/host/test_ci_staging_realcore_1038.py`; those remain owned by the
  #1038 staging-real-core lane.

### Required/contract invariants unchanged

Required check names/count unchanged (`verify`, `guard-verify`,
`bios-dev`, `guard-bios-dev`, `guard-core-harness`,
`guard-bcdbin-core`). No worker removed, no test body changed, no
product/ROM/cache/action-pin behavior changed, no docs-only fast path
enabled. `verify-full` still gates on every worker result before
setup/build, and the aggregate/smoke/handoff contracts are untouched.
