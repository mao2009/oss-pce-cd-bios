# Pure-BIOS Blackbox Evidence Schema Design (#1067, aligns #1059)

> **Status**: DRAFT design proposal. No schema/gate/promotion change is implemented by this document.
> **Evidence boundary**: Read-only repo inspection and design synthesis only. No ROM/BIOS disassembly, no commercial media, no callee execution. No ROM/BIOS bytes in evidence. Geargrafx observations are not proof of physical hardware behavior.

## 1. Purpose

Define a fail-closed, additive evidence schema for pure System Card BIOS blackbox observations, separating per-case execution results from slot lifecycle/contract state. This addresses #1067 and aligns with #1059 case-result modeling.

## 2. Non-promotion invariants (must preserve)

- `derived.genuine_abi_verified` remains `false` unless canonical verification evidence model changes (not by blackbox observation PASS).
- `derived.reference_jsr_execution` remains `BLOCKED`; `derived.reference_jsr_release_eligible` remains `false`.
- `derived.release_eligible` remains `false`.
- `tools/reference_jsr_gate.py` fail-closed behavior unchanged; no ALLOWED path.
- `tools/generate_blackbox_contracts.py` R1-2 gate remains: `BB_DEV_BEHAVIOR_VERIFIED/BB_SYNTHETIC_VERIFIED/BB_STUB_STOP_VERIFIED` are rejected until evidence schema/validator is implemented and explicitly versioned.
- Per-case `PASS` is not genuine ABI verification, not reference JSR eligibility, not release eligibility.
- No raw ROM bytes, BIOS image bytes, copyrighted disc data, private absolute paths, or save dumps in committed/public evidence.

Evidence: `tools/generate_blackbox_contracts.py` R1-2/invariants; `tests/host/test_blackbox_contract_ledger.py` invariant tests; `AGENTS.md`.

## 3. Case verdict model (per-case, #1059-aligned)

> **Implementation note (#1059)**: the canonical seven-state model is now in
> `tools/blackbox_case_result.py`; the ledger publishes it under
> `state_model.case_result_model`, accepts only the non-manifest states, and the
> common runner records `result_state` per case. See
> [1059-blackbox-case-result-states.md](1059-blackbox-case-result-states.md).

Case verdicts record one case execution/observation outcome. They are distinct from slot `bb_verification_state`.

| Verdict | Meaning | PASS? | Required |
|---|---|---:|---|
| `PASS` | Observed outcome matches declared expected basis; no forbidden side effect observed. | case-level only | observed, expected, evidence_refs>=1, repro_key, sanitization true, no blockers |
| `FAIL` | Contradicts expected basis or forbidden side effect/termination violation observed. | no | observed, evidence_refs>=1, verdict_basis |
| `NOT_RUN` | Selected/planned but not executed. | no | observed null, verdict_basis |
| `NOT_APPLICABLE` | Case does not apply to slot/contract/scope. | no | observed null, verdict_basis |
| `BLOCKED_ABI` | Cannot execute/judge due to ABI/calling contract unknown/unverified. | no | blocked_reason non-empty, verdict_basis |
| `BLOCKED_IMPLEMENTATION` | Missing implementation/dispatch/dependency prevents observation. | no | blocked_reason non-empty, verdict_basis |
| `BLOCKED_ENVIRONMENT` | Tooling/core/fixture/environment unavailable/invalid; includes unavailable private media. | no | blocked_reason non-empty, verdict_basis |

Fail-closed: unknown/missing verdict or missing required fields is validation error and never PASS.
`INCONCLUSIVE` is **not** in the seven-state #1059 model and is rejected by the validator; ambiguous or insufficient evidence must use one of the states above plus a `verdict_basis`/note, never a new verdict label.

## 4. Proposed case object (additive overlay `cases[]`)

```json
{
  "case_schema_version": 1,
  "case_id": "S3F.MUL8U.SMOKE.001",
  "slot": 63,
  "execution_target": "GENUINE_BIOS|OSS_DEV_ROM|OSS_SYNTHETIC_ROM|HOST_MODEL",
  "kind": "CONTRACT|SMOKE|NEGATIVE|BOUNDARY|REGRESSION|BLOCKED_PROBE|OTHER",
  "verdict": "PASS|FAIL|NOT_RUN|NOT_APPLICABLE|BLOCKED_ABI|BLOCKED_IMPLEMENTATION|BLOCKED_ENVIRONMENT",
  "contract_under_test": "NONE|DEV_OBSERVED|SYNTHETIC_CONTRACT|STUB_STOP_CONTRACT|BLOCKED",
  "fixture_ref": "fixtures/synthetic/...",
  "preconditions": {"bb_state_required": "...", "fixture_kind": "...", "execution_environment": "...", "initial_state_ref": null},
  "input": {"status": "KNOWN|PARTIAL|UNKNOWN|NOT_APPLICABLE", "value": {}},
  "expected": {"status": "KNOWN|PARTIAL|UNKNOWN|NOT_APPLICABLE", "value": {}, "basis": "project_contract|public_spec_candidate|dev_observed|stub_stop|none", "refs": []},
  "observed": {"status": "KNOWN|PARTIAL|UNKNOWN|NOT_APPLICABLE", "value": {}},
  "verdict_basis": "short deterministic explanation",
  "blocked_reason": null,
  "evidence_refs": ["evidence/blackbox/...manifest.json#..."],
  "repro_key": "sha256-label-or-deterministic-key",
  "environment": {"geargrafx_rev": "UNKNOWN", "runner": "UNKNOWN", "host_os": "sanitized"},
  "provenance": {"commit_sha": "UNKNOWN", "spec_refs": [], "code_refs": []},
  "reproducibility": {"repeats": 0, "cold_warm": false, "deterministic": "unknown"},
  "sanitization": {"no_rom_bytes": true, "no_commercial_media": true, "no_private_paths": true, "no_disassembly": true},
  "timestamps": null,
  "duration_ms": null,
  "notes": ""
}
```

Notes:
- `execution_target` is **mandatory** and identifies what was actually executed/observed: `GENUINE_BIOS` (genuine System Card BIOS), `OSS_DEV_ROM` (project DEV ROM), `OSS_SYNTHETIC_ROM` (project synthetic/non-BIOS ROM fixture), `HOST_MODEL` (host/model-only, no ROM/core execution claim). Missing/unknown target is fail-closed validation error.
- `contract_under_test` describes the contract/evidence class; it does **not** identify the executed ROM/target. Validators must reject records where `execution_target` and `contract_under_test`/evidence are contradictory (e.g. HOST_MODEL claiming real-core ROM execution, or GENUINE_BIOS without genuine-BIOS evidence identity policy).
- Cross-target aggregation is forbidden: DEV/host/synthetic PASS must never be counted as genuine BIOS observation/PASS/ABI verification. Aggregations must be partitioned by `execution_target`.
- `bios_identity`: public/committed artifacts MUST NOT contain private BIOS/ROM/media hashes, fingerprints, or paths by default. Hash/fingerprint is not permission to publish. If identity is needed, use an owner-approved non-sensitive label scheme (not derived from private bytes) or a specific hash only when an explicit owner-approved publication policy records that exact hash as publishable. Default: excluded.
- `observed/input/expected` may include small numeric register/MPR/RAM-window values and metadata-only summaries; no raw dumps of proprietary regions.
- `evidence_refs` point to sanitized manifests/records; private raw artifacts remain local-only.

## 5. Evidence manifest (sanitized public/committed form)

Minimum fields for a publishable/committed observation record:

| Field | Required | Notes |
|---|---:|---|
| `schema` | yes | versioned, e.g. `oss-pce-cd-bios/blackbox-observation/v1` |
| `case_id`, `slot` | yes | binds record to case |
| `execution_target` | yes | mandatory discriminator bound to runner evidence; `GENUINE_BIOS|OSS_DEV_ROM|OSS_SYNTHETIC_ROM|HOST_MODEL`; missing/contradictory => fail-closed reject |
| `verdict` | yes | fail-closed enum |
| `commit_sha` | yes | repo HEAD or observation basis SHA |
| `geargrafx_rev` | yes | pinned core revision |
| `fixture_id` / `fixture_sha256` | yes | synthetic/public fixture identity only |
| `bios_identity_label` | cond | **Default excluded** from public/committed artifacts. Private BIOS/ROM/media hashes/fingerprints/paths MUST NOT be published unless explicit owner-approved publication policy records that exact hash/label as publishable. Prefer owner-approved non-sensitive labels not derived from private bytes. |
| `initial_state`, `input_summary`, `observed_summary` | yes | sanitized |
| `expected_basis` | yes | refs/kind; no copyrighted expected bytes |
| `reproducibility` | yes | repeats/cold_warm/deterministic |
| `sanitization` flags | yes | all required true for publishable record |
| `compatibility_claim` | yes | must be `false` |
| `release_eligible` | yes | must be `false` |

## 6. Sanitization/redaction rules

- **MUST EXCLUDE**: ROM/BIOS image bytes, firmware bytes, copyrighted sector/audio/game assets, proprietary dumps, save data, user-private absolute paths, `./rom/` paths, raw RAM dumps containing private/proprietary-derived content.
- **ALLOW (conditional/sanitized)**: Geargrafx version/rev, commit SHA, synthetic fixture hashes, small allowlisted RAM mailbox values, register/MPR snapshots, metadata-only frame traces, structural labels/hashes for public-approved artifacts.
- **Hash policy**: hash/fingerprint is not permission to publish private input. Private BIOS/ROM/media hashes/fingerprints are **excluded by default** from public/committed artifacts. They may appear only when an explicit owner-approved publication policy records that exact hash as publishable; otherwise validators must reject them (fail-closed).
- **Fail-closed validator**: unknown private key/path/hash/blob patterns rejected; sanitizer must not echo private values.
- **Execution-target binding**: manifest/case `execution_target` must match runner evidence target. Missing, unknown, or contradictory target evidence is a validation error (never PASS, never aggregated into another target).

## 7. Overlay/generator changes (minimal additive plan)

1. `spec/blackbox_contract_overlay.schema.json`: add `$defs/caseResultV1`; change `cases.items` from generic object to strict case schema (or versioned oneOf). Keep existing slot fields/additionalProperties.
2. `tools/generate_blackbox_contracts.py`: validate case fields/verdicts/fail-closed rules; reject promotion keys in cases; add `case_verdicts` to `state_model`; keep R1-2 rejection for verified-equivalent BB states.
3. `spec/blackbox_contracts.json`: regenerate deterministically.
4. `tests/host/test_blackbox_contract_ledger.py` (or new dedicated tests): invalid verdict/missing required fields/sanitization false/promotion key in case -> fail; empty cases still valid; determinism preserved.
5. `docs/testing.md`: add blackbox observation evidence subsection with non-promotion statement.

## 8. Migration

- Existing overlays with `cases: []` remain valid.
- No slot `bb_verification_state` auto-migration to verified-equivalent states.
- Case objects added incrementally; generator `--check` enforces validity.
- `execution_target` is mandatory for new case/manifest records; existing empty-case overlays remain valid but any added case record without a valid target is rejected.
- #1059 mapping remains: case verdicts are per-case; slot BB state remains conservative/explicit.

## 9. Risks / UNKNOWN

- #1059/#1067 issue bodies are authoritative for acceptance; this design should be reconciled against them before implementation merge.
- BIOS identity publication policy is fail-closed by default: private hashes/fingerprints excluded unless explicit owner-approved publication policy records the exact value as publishable.
- `INCONCLUSIVE` is not part of the #1059 seven-state model and is rejected as an invalid verdict; ambiguous evidence is recorded under an existing state with an explicit `verdict_basis`/note instead.
- Runner-to-ledger adapter for #1056 results needs careful mapping to avoid overclaiming.

## 10. Acceptance criteria for implementation PR

- Additive schema + generator validation + tests.
- Existing `generate_blackbox_contracts.py --check` equivalent passes.
- Fail-closed tests for invalid/unknown/missing verdict and promotion attempts.
- No change to `release_eligible`, `reference_jsr_execution`, or `genuine_abi_verified` derived values.
- Documentation updated with explicit non-promotion/sanitization rules.
