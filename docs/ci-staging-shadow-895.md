# CI staging shadow PoC (#895, Wave 2; schema v3 after reviews 6100758181/6100884909/6100957754)

Parent: #895. Canonical staging source of truth: `tools/test_staging_map.json`
(v0) + `tools/test_staging_select.py` (#850–#858, unchanged by this change).

## What this is

`tools/ci_staging_shadow.py` is a **read-only, shadow-only** planner. Given
structured change records and a PR label set it emits a machine-readable plan:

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

## Safety contract (pinned by `tests/host/test_ci_staging_shadow_895.py`, 58 tests)

- Auto level **reuses the canonical map**: the spec is refused pre-read
  with zero read-API calls when lexically forbidden (empty/NUL/`..`/`rom`);
  exactly one canonical safe read (`_read_bytes_strict`: symlink
  final+parents and non-regular files refused without reading) provides
  the bytes that are validated (`load_bytes`, an extract-method refactor
  of `CanonicalJsonMapLoader.load` with identical behavior), classified
  and hashed. Refused specs are never reopened; validated/classified/
  hashed bytes are identical by construction. Any refusal -> L3 (R3-1, R4-1:
  a map the canonical selector would refuse is never treated as valid).
  Only validated maps are matched (exact/exact-list literally, glob via
  fnmatch, first match wins, fallback covers everything with L3).
  (B1: no second classification table is maintained; canonical exact
  L1/L2 entries such as `dev-slot-1E` and the `host-diag-*` tests are
  maintained for A/M records.)
- Change status is explicit: only `A`/`M` records receive the map verdict.
  `D`/`R`/`T`/`unknown`/missing/malformed records, lexically unsafe paths
  (absolute, `..`, NUL), legacy path-only input (status unverified),
  and inputs over `MAX_RECORDS` (10000) all resolve to L3. A rename
  arriving as delete+add is L3 via its `D` half. (B2)
- A matched L1/L2 entry whose four tests arrays are all empty escalates
  to L3, mirroring canonical `select()` empty-selection escalation
  (converted-command emptiness is exactly all-arrays-empty; validated
  above). L3 entries may legitimately list zero commands. (R4-2)
- `effective = max(auto, label)`. Labels escalate only; a lower label is
  refused and recorded in `refusals`. Removal recomputes statelessly from
  the auto floor; same-HEAD escalation memory is production-wiring scope
  tracked in #895, not implemented here.
- `ci:L4` is additive-only (`extended_additive`), never a substitute.
- Unknown `ci:*` labels force conservative L3.
- Empty input / diff failure / planner error -> L3 (`planner_error`
  flagged, exit 0 so the pipeline is never broken by the planner).
- docs-only diffs stay L3: the docs-only fast path is DISABLED and needs a
  separate safety review + Owner approval before introduction.
- Fingerprint preimage is deterministic JSON with typed field boundaries
  (`schema`/`sha`/`base`/`changed[{status,path,orig}]`/`labels`/`pins`)
  **plus the outcome** (`auto_level`/`effective_level`), the cap state
  (`capped`), and the map identity (`map_id`: content hash) or map error
  state (`map_error`: MapMissing/MapInvalid). Records are normalized and
  sorted, labels sorted and deduped; the raw count is reported but excluded
  from the preimage so below-cap duplicates keep their identity. It
  identifies an advisory plan, never trusted FULL evidence: unresolved
  SHA/base/run/attempt remain prerequisites for later wiring. (B3, R3-2)

## CLI

- `--records FILE|-`: JSON list of `{status,path[,orig]}` (recommended).
- `--files FILE|-` / stdin lines: legacy path-only input, every entry
  treated as status `unknown` -> L3 (fail-closed).
- `--labels`, `--sha`, `--base`, `--map`, `--json` as before.

## Wave 1 evidence feeding this design (read-only)

- CI run `46201634797` (success, head `06d7d7e3`, ci.yml): wall ~13m39s;
  scope 6s, provenance 10s, shards rc-1 4m04s / rc-2 5m28s / rc-0 6m02s /
  rc-3 7m21s (skew max/min ~1.8x), host-tests 8m50s, integration-direct
  8m45s, static-release 1m43s, verify-full 1m42s, verify/guard-verify ~5–7s.
  Critical path: scope → provenance → host-tests → verify-full → verify.
- PR #896 CI (head `db18969`, second sample): host 8m41s /
  integration-direct 11m30s / shards 6m08s, 5m13s, 7m50s, 3m45s — slowest
  shard differs per run, so single-sample comparisons are invalid.
- host double-run confirmed; per-job serial setup+build redundancy noted.
- Ruleset `25220357` (protect-main) enforces Required 6: `bios-dev`,
  `verify`, `guard-bios-dev`, `guard-verify`, `guard-core-harness`,
  `guard-bcdbin-core`. No `ci:*` labels exist yet. PR workflows have no
  `concurrency.cancel-in-progress`.

## Files (all NEW — zero edits to existing workflows/Makefile/selector)

- `tools/ci_staging_shadow.py` — planner (stdlib + canonical loader import).
- `tools/test_staging_select.py` — additive `load_bytes` only (extract-method
  refactor of `load`; behavior identical, 204 existing tests green).
- `tests/host/test_ci_staging_shadow_895.py` — 58 unittest pins (RED→GREEN).
- this document.

## Explicitly out of scope (Owner approval required)

- Editing `ci.yml` / Required Checks / ruleset / labels / branch protection.
- Production workflow wiring, trusted evidence aggregation, old-HEAD cancel.
- GHCR publish, cache-key changes, cross-SHA artifact sharing.
- Shard rebalancing, `JOBS`/`MAX_SLOTS` changes, host double-run removal.

## Follow-up

- Shadow workflow (isolated new file) emitting this plan per PR — draft only.
- Label-removal semantics for production wiring (auto floor vs same-HEAD
  escalation memory) — spec recorded in #895.
- Multi-run timing comparison (cold vs warm) for #853/#855 baseline update.
- Child issues only for independent units; reuse #849/#853–#858 otherwise.
