# CI timing ledger (Issue #1034)

Measurement only. This ledger records observed wall-clock durations; it does
not gate Required CI, does not change test bodies, and does not claim
performance improvement by itself. Rebalancing decisions require measured
evidence over multiple runs, not count ratios.

## Baseline (latest main at ledger creation)

- Recorded: 2026-12-02
- Main SHA: `2c71a9edbf4ca73a21a26e3dc3fd254d961ebf0d`
- PR: #1052 merge commit
- Runner: GitHub Actions `ubuntu-24.04` (default)
- Source: GitHub Actions run job timestamps (wall clock, includes queue/setup inside job as recorded by API; not runner CPU time)

### CI (original fixture, not BIOS compatibility) — run 46892791936

| Job | Start (UTC) | End (UTC) | Duration (s) | Conclusion |
|---|---:|---:|---:|---|
| scope | 13:33:44 | 13:33:56 | 12 | success |
| provenance | 13:33:59 | 13:34:07 | 8 | success |
| planner | 13:34:11 | 13:34:17 | 6 | success |
| integration-direct | 13:34:10 | 13:45:36 | 686 | success |
| host-tests | 13:34:11 | 13:41:00 | 409 | success |
| real-core-shard-0 | 13:34:10 | 13:42:30 | 500 | success |
| real-core-shard-1 | 13:34:11 | 13:39:58 | 347 | success |
| real-core-shard-2 | 13:34:10 | 13:39:04 | 294 | success |
| real-core-shard-3 | 13:34:10 | 13:38:01 | 231 | success |
| static-release | 13:34:11 | 13:35:51 | 100 | success |
| verify-full | 13:45:39 | 13:47:29 | 110 | success |
| verify | 13:47:33 | 13:47:36 | 3 | success |
| guard-verify | 13:47:33 | 13:47:42 | 9 | success |

- Workflow wall: 13:33:44Z - 13:47:42Z = 838s (~13m58s)
- Critical path proxy (worker max): integration-direct 686s
- verify-full tail: 110s
- Sum of worker durations (runner-time proxy, overlaps on parallel workers): 2567s

### BIOS DEV diagnostics (not compatible firmware) — run 46892791924

| Job | Start (UTC) | End (UTC) | Duration (s) | Conclusion |
|---|---:|---:|---:|---|
| scope | 13:33:43 | 13:33:49 | 6 | success |
| bios-dev-full | 13:33:52 | 13:42:52 | 540 | success |
| bios-dev | 13:42:55 | 13:42:58 | 3 | success |
| guard-bios-dev | 13:42:56 | 13:43:12 | 16 | success |
| attest-cdread | 13:43:17 | 13:43:31 | 14 | success |
| verify-cdread-attestation | 13:43:34 | 13:43:48 | 14 | success |
| guard-cdread-verdict | 13:43:51 | 13:44:00 | 9 | success |
| attest-cdread-verdict | 13:44:03 | 13:44:14 | 11 | success |
| verify-cdread-verdict | 13:44:18 | 13:44:35 | 17 | success |

- Workflow wall: 13:33:43Z - 13:44:35Z = 652s (~10m52s)
- Critical path proxy: bios-dev-full 540s

## Notes

- Single-run baseline; runner queue/wait variance is not separated.
- "Required CI" as branch-ruleset checks spans both workflows (`verify`,
  `guard-verify` from CI; `bios-dev`, `guard-bios-dev`, and core-harness
  checks from their workflows). Use the max required-check completion time as
  the PR-level Required CI wall clock.
- This file is a measurement ledger for #1034; it is not a Required check and
  must not be used to weaken safety gates.
