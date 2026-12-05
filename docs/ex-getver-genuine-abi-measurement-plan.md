# EX_GETVER ($1E) genuine ABI measurement readiness / approval request (draft)

> **Status: DRAFT planning document. No genuine BIOS execution performed. No approval granted.**
> **No `./rom/` access was performed for this document.** No reference BIOS bytes, commercial media, or private artifacts were accessed, copied, or published.
> This document does not promote `genuine_abi_verified`, reference JSR ALLOW, or `release_eligible`.

## 1. Purpose and boundary

This document records the minimum readiness plan for a future, Owner-approved, genuine-BIOS
measurement of EX_GETVER (`$1E`) as the first genuine-ABI verification candidate. It is a
preparation artifact only.

Hard boundaries (from AGENTS.md / project policy):

- Owner explicit approval is required before any genuine BIOS targeted call.
- `./rom/` access is forbidden without explicit Owner approval.
- No commercial media / proprietary BIOS bytes in repo, logs, issues, PRs, or CI artifacts.
- No disassembly/decompilation-derived implementation claims.
- A synthetic/DEV PASS does not become genuine ABI VERIFIED.
- Reference JSR gate remains fail-closed (`tools/reference_jsr_gate.py` never returns ALLOWED).

## 2. Current baseline (evidence)

Baseline commit (origin/main at session start): `ea65fa4752d013a844508020e1ddfccf466bb964`
(`Merge pull request #1086 ...`, 2026-12-05). During this session origin/main advanced to
`870d02aa035465fb0521da43449ccda399ac73fc` (merge of #1011; #1077 also merged). The EX_GETVER
facts below were checked against `ea65fa47` and remain consistent with `870d02aa` (no EX_GETVER
or gate-spec changes in those merges).

| Axis | Current value | Evidence |
| --- | --- | --- |
| API slot | `$1E` / slot 30 / `EX_GETVER` / candidate entry `$E05A` | `spec/api_contracts.json` (slot 30), `docs/api-inventory.md` |
| Mapping | `HYPOTHESIS` (HuCC/Hugo name+selector; entry not executable-proof) | `spec/api_contracts.json` mapping_status/name_observations |
| Reference ABI contract | UNKNOWN/HYPOTHESIS fields only; no callee-verified ABI | `spec/api_contracts.json` contract fields |
| Reference verification | `NOT_RUN` (all 81 slots) | `spec/api_contracts.json` verification.status |
| DEV implementation | Present (`src/overrides/slot_1E.s`), `state=NOT_READY`, owner approval null | `spec/dev_implementations.json` slot 30 |
| DEV contract (project-only) | X=major(3), Y=minor(0), A preserved, plain RTS, balanced stack | `src/overrides/slot_1E.s` comments/code; DEV-only, not reference BIOS value |
| Synthetic/DEV real-core evidence | host/real-core tests exist (`tests/host/test_getver_observation.py`, `tests/host/test_slot1e_dev_repro.py`, `tests/integration/test_getver_observation_real_core.py`, `tests/integration/dev_getver_multi_input.py`) | repo paths; not rerun in this session |
| Observation validator | `tools/getver_observation.py` validates synthetic DEV-ROM observations only; refuses REFERENCE_ROM; never grants VERIFIED/execution | `tools/getver_observation.py`, `docs/abi2-getver-observation.md` |
| Reference JSR gate | BLOCKED; no ALLOWED path; unauthenticated approval input cannot authorize execution | `tools/reference_jsr_gate.py`, `spec/reference_jsr_gate.json` |
| Reference JSR gate slot-30 record | No reviewed gate record for slot 30 in `spec/reference_jsr_gate.json` (only slot 1 present) => gate resolves NO_REVIEWED_GATE_RECORD/BLOCKED | `spec/reference_jsr_gate.json` inspection |
| Genuine ABI VERIFIED | 0/81 (no promotion) | `docs/status.md`, specs |
| Release eligibility | `false` | specs/status |

## 3. Known EX_GETVER ABI hypotheses (not verified)

Source-supported caller-side hypotheses (not BIOS callee proof):

- HuCC `cd_getver()` takes no explicit API arguments (macro supplies entry low byte via trampoline).
- Caller converts presumed BIOS X:A into HuCC Y:A (`TXA`/`SAY` pattern); `core-stage1` compares X
  against 3 for SuperCD/version check (caller-side behavior).
- Exact System Card 3.0 A value, minor-version encoding, flags, preserved registers, stack depth,
  MPR/RAM side effects, IRQ behavior, and error/sync semantics remain UNKNOWN.

Implication: the first genuine measurement must observe return registers and side effects without
assuming the DEV value (`X=3,Y=0`) is the genuine answer.

## 4. Hazards / H1-H7 (existing definitions and slot-30 state)

### 4.1 H1-H7 definitions (existing)

Source: `tools/cdreset_safety_preflight.py` (ordered hazard table; same IDs used by
`tools/reference_jsr_gate.py`). The #170 row notes below describe the merged slot-$1E guard's
historical coverage for that CD_RESET-shaped context; they are not a slot-30 genuine-call
clearance.

| Hazard | Name | Posture key | Existing enforcement note |
| --- | --- | --- | --- |
| H1 | `physical_bank_alias` | `physical_bank_alias_rejected` | #170 exit 8 |
| H2 | `dynamic_mpr_change` | `mpr_change_detected` | #170 MPR snapshot |
| H3 | `unmonitored_mmio_1804` | `hardware_page_policy` | #170 forbid $FF only |
| H4 | `vdc_st_bypass` | `st_instruction_intercept` | NONE |
| H5 | `irq_side_effect` | `irq_register_intercept` | NONE |
| H6 | `ram_write_outside_allowlist` | `ram_write_allowlist_enforced` | #170 map_write/breakpoints |
| H7 | `instruction_budget_timeout` | `instruction_budget_bounded` | #170 stepped budget |

### 4.2 Slot-30 gate/fulfillment state

- `spec/reference_jsr_gate.json` contains no slot-30 reviewed gate record (only slot 1).
  => `resolve()` would report `NO_REVIEWED_GATE_RECORD` and `BLOCKED` for slot 30.
- Per-hazard slot-30 controls are therefore **UNREVIEWED/UNRECORDED** (not claimed CONTROLLED).
- Existing safety mechanism is insufficient as a genuine execution authorization for slot 30:
  - H4/H5 have no interceptor in the referenced #170 posture.
  - H3 has only the `forbid $FF` construction in that posture and conflicts with reproducing a
    HuCC-like MPR0=$FF entry environment (known from CD_RESET analysis; EX_GETVER entry env is
    still not verified).
  - No slot-30 reviewed ABI, no authenticated approval, no callee-run evidence, no runner path.
- Conclusion: **H1-H7 fulfillment for genuine EX_GETVER targeted call is NOT established.**
  Genuine targeted call remains BLOCKED.

## 5. What is needed before any genuine targeted call (minimum)

The following are independent decisions/conditions. No single item authorizes execution by itself.

1. **Document/plan merged (optional, non-authorizing).** Merging this document records planning
   only; it does **not** approve or authorize genuine BIOS measurement/execution.
2. **Owner approval (explicit, scoped, necessary but not sufficient)** for the exact target BIOS,
   access scope, host/tool revisions, and operations. Owner scope approval alone does **not**
   authorize execution while the current gate returns BLOCKED.
3. **Separate legal/provenance confirmation** for local read-only BIOS use under the approved scope
   (no publication/copying of bytes).
4. **Separately reviewed authenticated safety-execution authorization design** (Track B or
   equivalent). This is not satisfied by PR comments, issue text, `resolve(approval=...)` input,
   or ad-hoc Owner chat text. It must not be an alternate bypass of `tools/reference_jsr_gate.py`
   fail-closed invariants. **While the current gate returns BLOCKED, genuine BIOS targeted call
   execution remains forbidden.**
5. **Hazard packet (H1-H7)** for slot 30 with CONTROLLED evidence or explicit stop; any UNCONTROLLED
   / UNKNOWN => no execution.
6. **Synthetic dry-run** proving the harness records required observations and fails closed on
   timeout/illegal access/state drift, without using genuine BIOS bytes.
7. **Authenticated audit record plan** (not PR comment text; not `resolve(approval=...)` input).
8. **Sanitized evidence schema** ready (no BIOS bytes/hashes/paths/private dumps).
9. **Independent review of measurement result** before any ABI status change discussion.
10. **Separate ABI-verification-state promotion decision** (Owner/maintainer process). No automatic
    promotion from measurement.

## 6. Proposed minimal measurement plan (Owner approval required)

This is a request template, not an approval and not an execution instruction.

| Item | Proposed value |
| --- | --- |
| Target API | EX_GETVER, slot `$1E` (30), candidate entry `$E05A` (HYPOTHESIS mapping) |
| Target BIOS | System Card 3.x candidate image, local read-only, Owner-approved only; exact file identity recorded locally only as non-published metadata unless separately approved for publication. No bytes copied to repo/artifacts. |
| Required access scope | Read-only local file access to the approved BIOS image only; Geargrafx real-core execution in isolated local job dir; no network upload; no writes to source tree; no `./rom/` access unless Owner explicitly names that path in approval. |
| Operations to perform (only after all required approvals/controls are satisfied) | (1) Verify local file presence/identity in approved scope. (2) Run synthetic dry-run first. (3) Run one minimal targeted call sequence: initialize pinned Geargrafx+approved BIOS, set minimal deterministic CPU state, execute candidate entry with hard budget, capture return registers/state. (4) Cold run only for first attempt; warm only as a separate explicitly approved follow-up. (5) Stop immediately on anomaly. **No operation is performed while the current reference JSR gate returns BLOCKED.** Any future execution also requires a separately implemented and reviewed authenticated gate/authorization mechanism in effect (not a bypass) plus all required approvals; Owner scope approval alone is not sufficient. |
| Initial state | Deterministic: pinned core rev, fixed MPR/bank mapping documented before run, fixed A/X/Y/P/SP, known stack region, no unrelated BIOS calls, no CD media required for first probe unless evidence requires and Owner approves. Initial state hash/values recorded in sanitized manifest (no BIOS bytes). |
| Observations | A,X,Y,P,SP,PC at return/stop; MPR0-7 before/after; cycle/step count; halt/timeout reason; allowlisted RAM/zero-page window diff (small, documented); MMIO access log summary (counts/ranges, no proprietary payloads); whether return occurred within budget. No BIOS ROM/RAM full dumps published. |
| Outcome classification (required, independent) | Each run is classified as exactly one of: **EXPECTED_NORMAL_RETURN** (candidate entry returned under the declared budget/constraints with required observations captured); **SAFE_CONTROLLED_STOP** (safety/control boundary stopped execution as designed; not a normal return); **TIMEOUT_BUDGET_EXHAUSTION** (step/cycle/wall-clock budget exceeded; not a normal return); **INDETERMINATE** (required observations missing/conflicting, or outcome cannot be classified); **SAFETY_GATE_VIOLATION** (gate/policy/hazard constraint violated; run invalid); **EVIDENCE_CAPTURE_FAILURE** (sanitizer/manifest/recording failure; run not usable as evidence). These classifications are not ABI-verification verdicts. |
| Measurement success condition (narrow) | A run counts as a **successful observation record** only when outcome is EXPECTED_NORMAL_RETURN **or** a predeclared SAFE_CONTROLLED_STOP, **and** required observations/evidence are complete and sanitized, **and** no safety-gate violation occurred. A SAFE_CONTROLLED_STOP is **not** a normal return, **not** ABI measurement success for return-value claims, and **not** ABI verification. TIMEOUT_BUDGET_EXHAUSTION / INDETERMINATE / SAFETY_GATE_VIOLATION / EVIDENCE_CAPTURE_FAILURE are not successful observation records. |
| ABI claim on success | **None automatic.** Even an EXPECTED_NORMAL_RETURN observation is at most a local observation record; promotion to any VERIFIED-equivalent state requires separate independent review, schema/trusted-path support, and Owner decision. DEV value match/mismatch is recorded as observation only. |
| Stop conditions | Any H1-H7 control uncertainty; MPR change outside allowed profile; out-of-budget steps/cycles/time; unexpected MMIO access; stack corruption; unexpected non-return; illegal memory access; tool/core mismatch; evidence sanitizer failure; any attempt to access non-approved path/media. On stop: classify outcome, preserve local evidence, do not retry outside approved scope. |
| Evidence storage | Local-only raw run artifacts in isolated temp dir; public/sanitized summary committed only if it contains no BIOS bytes, no private paths, no private hashes/labels, no disassembly-adjacent raw traces. Manifest includes commit SHA, tool/core rev, synthetic fixture IDs (if any), case ID, outcome classification, non-promotion flags. |
| Commercial/proprietary non-disclosure | No BIOS bytes, no ROM hashes/fingerprints derived from private bytes in public artifacts (default fail-closed), no file paths from `./rom/` or user-private locations, no screenshots/dumps containing proprietary content. |
| Safety-gate impact | No change to `tools/reference_jsr_gate.py` behavior by this PR; no ALLOWED state, no release gate change, no JSR policy bypass. **Current gate implementation returns BLOCKED and genuine BIOS targeted call execution is forbidden now.** This plan document does not implement or authorize execution. Any future execution would require a separately implemented and reviewed authenticated gate/authorization mechanism in effect (not a bypass) and all required approvals/controls; until then the gate remains BLOCKED for this case. |
| Operations NOT approved by this document | Any genuine BIOS execution; any `./rom/` access; any JSR gate bypass; any ABI/release promotion; any commercial media use; any disassembly/decompilation; any network upload of artifacts; any write to main. |

## 7. Smallest executable next steps (no Owner approval required)

1. Keep PR #1073/#1072/#1074 design PRs converged (Track B/A/evidence schema) without promotion.
2. Add/maintain a slot-30 hazard-packet template (doc-only) derived from H1-H7 and gate fields.
3. Confirm synthetic EX_GETVER observation tests remain green in normal CI.
4. Prepare a sanitizer/manifest checklist for future local-only genuine runs.
5. Do not touch `spec/reference_jsr_gate.json` to imply permission.

## 8. Owner approval request (to be decided by Owner)

Requested decisions (separate; none is implied by this document):

1. **Doc/plan acceptance (optional):** may this planning document be merged as a non-authorizing record?
2. **Scope approval (necessary, not sufficient):** may the Supervisor prepare/run the minimal EX_GETVER
   measurement described in §6 **only if** all required controls below are satisfied? Scope approval alone
   does **not** authorize execution.
3. **Execution authorization path:** a separately reviewed, formally implemented authenticated
   safety-execution gate/authorization mechanism is required before any genuine BIOS targeted call.
   PR comment/issue text/`resolve(approval=...)` input is not sufficient, and it must not be a bypass.

Execution remains forbidden unless/until all are true: explicit Owner scope approval, separate legal/provenance
confirmation, hazard packet H1-H7 satisfied, synthetic dry-run pass, sanitized evidence plan ready,
authenticated audit record plan, and a separately reviewed, formally implemented authenticated
gate/authorization mechanism is in effect (not a bypass). **While the current reference JSR gate returns
BLOCKED, genuine BIOS targeted call execution remains forbidden** regardless of Owner scope approval.
This document is a planning record only and does not authorize execution.

- If **not approved / no response**: remain BLOCKED; continue synthetic/docs/infra work only.
- If **approved in scope only**: still BLOCKED for execution until the authorization design/control
  conditions above are satisfied; no targeted call is performed.
