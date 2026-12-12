# Multibank -> normal DEV promotion conditions (Refs #1025 #1020)

Machine-checkable gate only. This document promotes nothing to normal DEV,
claims no ABI VERIFIED change, and never clears genuine ABI/release gates.
The normal DEV ROM path is unchanged by this document
(`release_eligible=false`, ABI `UNVERIFIED`, VERIFIED 0/81, reference JSR
permitted 0/81, `DEV_CALLABLE 0`).

## Non-goals

- No promotion PR is included here. Promotion, if ever evidenced, is a
  separate PR with owner approval.
- Genuine ABI/release gates are never promoted by Lane H: any assessment
  reporting readiness still returns `abi_release_guarded: true` and the
  manifest fields `abi == "UNVERIFIED"` / `release_eligible == false` are
  required, not cleared.

## Canonical evidence vs diagnostics-only (T1)

- Canonical evidence requires a git checkout: `source_root_is_git_repo is
  True`, `source_sha` / `source_tree` 40-hex, `working_tree_dirty is False`.
- Non-git builds still build (diagnostics-only) but
  `verify_multibank_manifest` refuses them as canonical evidence, and
  `collect_run_provenance` refuses to bind them to any commit/tree.
- Trust boundary: bypassing the git/tree/dirty attestation is refused with
  `ValueError` under both normal and `python -O` runs (no `assert` gates).

## Mode consistency (T2)

- `manifest.mode == manifest.run_conditions.mode == run mode` is required in
  both `verify_multibank_manifest` and `collect_run_provenance`
  (via `link_execution_evidence`). A mismatch in either gate is refused.

## Input path restriction (T3)

- Closed key alphabet in `verify_multibank_manifest`:
  `REQUIRED_MULTIBANK_INPUTS`, `src/overrides/slot_XX.s` (2-hex), or
  `include:<rel>` where `<rel>` is a relative POSIX path inside the repo
  (no absolute path, no `..`, no backslash, no empty segment, and the
  resolved path must stay inside the repo).
- Absolute/traversal/out-of-scope keys are refused even when their recorded
  hash would match disk. Legit `include:src/*.s` keys (e.g.
  `include:src/ex_bcdbin.s` from `--create-dep`) keep passing because they
  resolve inside the repo. `multibank_inputs()` refuses out-of-scope
  includes at build time as well.

## Execution-evidence linkage (generalized)

- `link_execution_evidence(manifest, git, trusted_sha, supplied_sha, probe_sha,
  mode)` binds one run to its sources: manifest `source_sha`/`source_tree`
  to harness `git commit`/`tree`, manifest `rom_sha256` to the trusted
  bytes, and manifest `mode` + `run_conditions.mode` to the run mode.
- `collect_run_provenance` calls this helper after `verify_multibank_manifest`,
  then additionally requires a clean tree on both sides, pinned cc65
  toolchain mapping (`cc65_revision` plus actual `ca65`/`ld65` strings
  reporting the pinned build ID, actual `python`/`platform` matching
  `run_conditions`), the mandatory probe SHA-256, and the mandatory runner
  SHA-256 (hash of the actual runner script/source used, distinct from the
  compiled probe binary; stale or untrusted runner evidence is refused).
- Per-bank matching: the manifest carries `bank0_sha256` plus one field per
  extra bank the selected map declares (`bank1_sha256`, `bank2_sha256`,
  `bank3_sha256` for the experimental map; `bank1_sha256`/`bank3_sha256` for
  normal DEV). `manifest_bank_sha_fields(map)` is the canonical field set and
  `verify_multibank_manifest` refuses both a missing and an undeclared bank
  field. `verify_bank_shas(supplied, trusted, manifest)` requires supplied
  banks byte-identical to the trusted in-harness build and every recorded
  bank equal to both images. `main()` records `evidence["bank_shas"]` before
  any core execution.

## Multi-API manifest completeness

- `verify_multibank_map(map)` requires `schema_version 1`, the
  `multibank-experimental` profile, a non-empty `slots` table (2-hex keys,
  each with `bank`/`dispatcher`/`body`/`entry`), and a `banks` table
  covering every referenced bank (`role`/`window`/`mpr`).
- `verify_multibank_manifest` loads `spec/multibank_map.json` from disk,
  checks completeness, and requires every mapped slot in
  `manifest.overridden_slots`. Witness/variant builds (`variant_sources_sha256`
  present, even well-formed) are refused as canonical evidence.

## Real toolchain mapping

- Pinned `cc65_revision` (from `tools/dependencies.json`) plus actual
  `ca65 --version` / `ld65 --version` first lines recorded in
  `manifest.tool_versions`; both actual strings must contain the pinned
  build ID prefix. `run_conditions.python`/`platform` must match the actual
  interpreter/platform at run time.

## Promotion gate (`tools/multibank_promotion_gate.py`)

`assess_promotion(manifest, map_dict, evidence=None)` returns
`{"ready", "blockers", "abi_release_guarded": True, "readiness"}`.
`readiness` is `MATERIALS_COMPLETE` when ready, else `BLOCKED` -- never
`VERIFIED`, never a release claim. Ready requires ALL of:

1. Canonical git evidence (clean tree, 40-hex commit/tree linkage).
2. Mode consistency (`mode == run_conditions.mode == run mode`).
3. Provenance shape (pinned toolchain, per-bank SHAs, required inputs, no variant).
4. Multi-API map completeness + every mapped slot in `overridden_slots`,
   plus caller-map equality: the caller-passed `map_dict` must equal the
   canonical `spec/multibank_map.json` bound by `verify_multibank_manifest`
   (substitution with another well-formed map is refused).
5. `verify_multibank_manifest` passes on disk (structural verification bound).
6. Execution evidence bound to real SHAs (never self-reported flags alone):
   `manifest.source_sha`/`source_tree`/`rom_sha256` and every map-declared
   per-bank SHA-256 (`bank0_sha256` plus each used extra bank) must equal
   `provenance.git commit`/`tree`, `provenance.manifest_link` SHAs,
   `provenance.rom trusted/supplied` SHAs
   (with `supplied_is_trusted is True`), `evidence.bank_shas`, and
   `evidence.trusted_sha256`/`supplied_sha256` when present. Hollow evidence
   such as `{"provenance": {"manifest_link": {"commit_match": true,
   "tree_match": true}}, "cases": [{}]}` is refused: the flags must be
   true AND the recomputed SHA equalities must hold; `cases` must cover the
   full required real-core set with per-case observed results matching the
   `A*X` product (`A`/`X`/`Y`/`SP` echo, `$A5` sentinel, `P` mask,
   64-hex `variant_sha256`); `failures` must be an explicit empty list
   (missing failure info is NOT ok); `probe_sha256` and `runner_sha256`
   (top-level and provenance) are mandatory 64-hex and must agree;
   `runner_sha256` must match the trusted canonical runner script/source
   (`tests/integration/geargrafx_multibank_3f.py`) so missing, mismatched,
   or stale runner evidence is refused (never confused with probe hash);
   `mode` must match on manifest / `run_conditions` / provenance `run` /
   top-level; both sides must report a clean tree; pinned `cc65_revision`
   plus actual `ca65`/`ld65` strings reporting the pinned build ID and
   `python`/`platform` matching `run_conditions` are re-verified. Rule
   implementations delegate to the canonical verifiers
   (`verify_multibank_manifest` / `verify_multibank_map`) so this gate
   cannot diverge from the build/harness placement checks.
7. ABI/release guard intact (`abi UNVERIFIED`, `release_eligible false`,
   map profile not `dev`).

An empty blocker list means MATERIALS_COMPLETE at most -- never ALLOWED,
never VERIFIED, never a promotion. Promotion itself is a separate PR with
owner approval when evidence exists.
