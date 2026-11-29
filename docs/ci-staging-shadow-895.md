# CI staging shadow-mode PoC (#895, Wave 2)

Parent: #895. Canonical staging source of truth: `tools/test_staging_map.json`
(v0) + `tools/test_staging_select.py` (#850–#858, unchanged by this change).

## What this is

`tools/ci_staging_shadow.py` is a **read-only, shadow-only** planner. Given a
changed-file list and a PR label set it emits a machine-readable plan:

```json
{
  "effective_level": "L2",
  "partial": true,
  "full_required": "L3",
  "sha": "…", "base": "origin/main",
  "fingerprint": "…",
  "pins": {"cc65": "71746c8…", "geargrafx": "b49ae82…", "actionlint": "v1.7.7"}
}
```

Shadow mode means: the existing full CI keeps running untouched; the plan
is recorded alongside as `PARTIAL_PLAN` and never satisfies a Required Check.

## Safety contract (pinned by `tests/host/test_ci_staging_shadow_895.py`)

- `effective = max(auto, label)`. Labels escalate only; a lower label is
  refused and recorded in `refusals`.
- `ci:L4` is additive-only (`extended_additive`), never a substitute.
- Unknown `ci:*` labels force conservative L3.
- Empty input / diff failure / planner error → L3 (`planner_error` flagged,
  exit 0 so the pipeline is never broken by the planner).
- docs-only diffs stay L3: the docs-only fast path is DISABLED and needs a
  separate safety review + Owner approval before introduction.
- Shared/safety surface (`.github/`, selector/map, guards, ABI, provenance,
  pins, `Makefile`) → L3. Unclassified / deleted / renamed → L3.

## Wave 1 evidence feeding this design (read-only, 2026-11-29)

- CI run `46201634797` (success, head `06d7d7e3`, ci.yml): wall ~13m39s;
  scope 6s, provenance 10s, shards rc-1 4m04s / rc-2 5m28s / rc-0 6m02s /
  rc-3 7m21s (skew max/min ~1.8x), host-tests 8m50s, integration-direct
  8m45s, static-release 1m43s, verify-full 1m42s, verify/guard-verify ~5–7s.
  Critical path: scope → provenance → host-tests → verify-full → verify.
  Queue time ~20s in this run (not the bottleneck here).
- host double-run confirmed (`make test` + `ci_sharding.py run-host` in the
  same job; ~9m59s each in run 45990514643 per map v0 `ci_facts`).
- Per-job serial `make setup` + `make build` across 8 parallel jobs
  (wall-time win, CPU-time loss) — redundancy candidate, kept in Wave 1
  (trusted prebuilt sharing needs Owner-gated #849 work).
- Ruleset `25220357` (protect-main) enforces Required 6: `bios-dev`,
  `verify`, `guard-bios-dev`, `guard-verify`, `guard-core-harness`,
  `guard-bcdbin-core`. No `ci:*` labels exist yet. PR workflows have no
  `concurrency.cancel-in-progress` (only nightly/pages define concurrency
  with `cancel: false`).

## Files (all NEW — zero edits to existing workflows/Makefile/selector)

- `tools/ci_staging_shadow.py` — planner (stdlib only).
- `tests/host/test_ci_staging_shadow_895.py` — 15 unittest pins (RED→GREEN).
- this document.

## Explicitly out of scope (Owner approval required)

- Editing `ci.yml` / Required Checks / branch ruleset.
- Creating `ci:*` labels, enabling docs-only fast path, cancelling old HEAD CI.
- GHCR publish, cache-key changes, artifact sharing across SHA/run.
- Shard rebalancing, `JOBS`/`MAX_SLOTS` changes.

## Next steps

1. Shadow workflow (isolated new file) emitting this plan per PR — draft only.
2. Multi-run timing comparison (cold vs warm) for #853/#855 baseline update.
3. Child issues only for independent units; reuse #849/#853/#854/#855 otherwise.
