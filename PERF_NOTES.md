# Perf notes (draft) - Issue #1033

Actual greedy waves() for FULL_L3_SEQUENCE:
[['build'], ['test'], ['test-real-core'], ['check', 'verify-build-diff'], ['rom-provenance'], ['dev-integration'], ['dev-release-gate-blocked']]

Measured per-command durations (seconds):
| command | seconds | source |
|---|---|---|
| build | 0.06 | measured |
| test | 356.26 | measured (full L3 --jobs 4 attempt, fail-stop at test) |
| test-real-core | 1670.8 | measured (single run) |
| check | 2.70 | measured |
| verify-build-diff | ~0 | measured |
| rom-provenance | <1 | measured |
| dev-integration | 159.0 | measured (single run) |
| dev-release-gate-blocked | 0.06 | measured |

Full L3 --jobs 4 from clean state: fail-stop at `make test` (exit 2) due to environmental shallow-git failure (test_unified_builder.test_merged_head_ancestry...); provenance failure resolves after git fetch --unshallow (verified PASS on unshallowed tree). McpScreenshot failure is worktree-location artifact (/tmp is repo ancestor) documented, not product bug.

Fast subset (build,check,verify-build-diff,rom-provenance,dev-release-gate-blocked):
- jobs=1 wall: 3.664s (measured)
- jobs=4 wall: 3.476s (measured)

Honest Amdahl bound: test-real-core (~1670s) dominates; command-level parallelism caps L3 gain at ~15-20%. Reaching ~60% requires test-real-core decomposition — FOLLOW-UP (not implemented here).
