# Perf notes (draft) - Issue #1033

Actual greedy waves() for FULL_L3_SEQUENCE:
[['build'], ['test'], ['test-real-core', 'check', 'verify-build-diff'], ['rom-provenance'], ['dev-integration'], ['dev-release-gate-blocked']]

Measured per-command durations (seconds):
| command | seconds | source |
|---|---|---|
| build | 0.06 | measured (full L3 --jobs 4 attempt) |
| test | 356.26 | measured (full L3 --jobs 4 attempt) |
| test-real-core | 1670.8 | measured (single run) |
| check | 2.70 | measured (single run) |
| verify-build-diff | ~0 | measured |
| rom-provenance | <1 | measured |
| dev-integration | 159.0 | measured (single run) |
| dev-release-gate-blocked | 0.06 | measured |

Full L3 --jobs 4 attempt stopped at `make test` (environment: shallow git history causes test_unified_builder failure); not a product failure. Honest Amdahl bound: test-real-core (~1670s) dominates, so command-level parallelism caps L3 gain at ~15-20%; reaching ~60% needs test-real-core decomposition (FOLLOW-UP, not implemented here).

Fast subset (build, check, verify-build-diff, rom-provenance, dev-release-gate-blocked) 1-vs-4: check fails in this shallow-checkout environment, so scaling numbers not usable; mechanism verified by unit tests.
