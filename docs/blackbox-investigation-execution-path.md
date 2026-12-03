# Pure-BIOS Blackbox Investigation Execution Path (#1069)

> **Status**: DRAFT design proposal. **No approval granted. No gate bypass. No execution authorized.**
> **Evidence boundary**: Read-only repo inspection and design synthesis. No ROM/BIOS disassembly, no commercial media, no callee execution. No ROM/BIOS bytes.

## 1. Problem: ABI-unknown vs JSR-prohibited circular dependency

Current repo state (evidence: `tools/reference_jsr_gate.py`, `spec/reference_jsr_gate.json`, `docs/status.md`):
- `reference_jsr_gate.resolve()` never returns `ALLOWED`; `execution_permitted` is always `false`; `runner` is `NONE`; CLI exits BLOCKED.
- `require_allowed()` always refuses. Approval input is unauthenticated and cannot authorize execution.
- Per-slot hazards H1-H7 include uncontrolled/partial items (slot 1 example: H3 PARTIAL, H4/H5 UNCONTROLLED).
- `spec/api_contracts.json` has all 81 slots `NOT_RUN`, callee ABI fields largely UNKNOWN/HYPOTHESIS.
- `docs/status.md`: reference ABI VERIFIED 0/81, reference JSR permitted 0/81, `release_eligible=false`.

### Dependency cycle

1. **Need callee observation for ABI evidence** -> requires executing reference BIOS behavior.
2. **Reference JSR execution is prohibited** -> gate fail-closed, no runner, no ALLOWED.
3. **Need hazard control confidence for safe execution** -> requires ABI/behavior knowledge.
4. **Need authenticated approval/evidence for any gate/policy change** -> cannot be self-granted by tools/agents.

**Conclusion**: This is an intentional safety deadlock. Breaking it by bypassing the gate is forbidden. Lawful progress must add evidence without granting execution permission or promoting ABI/release/gate status.

## 2. Evidence tiers (proposed, #1069)

Tiers are evidence-maturity labels for reference-BIOS ABI claims. They are orthogonal to DEV implementation except where explicitly noted. No tier auto-promotes another.

| Tier | Name | Allowed claims | Required evidence | Gate/approval | Cannot promote to |
|---|---|---|---|---|---|
| T1 | Repo/public-spec hypothesis | "Public/fixed-source material suggests X" (HYPOTHESIS/SOURCE_FACT/UNKNOWN). | Fixed locators/URLs, source kind, confidence, contradiction, provenance status. | No JSR. Provenance review before reuse of third-party material. | OBSERVED/PARTIAL/VERIFIED, DEV_CALLABLE, reference JSR ALLOW, release eligible. |
| T2 | Track A natural pure-BIOS observation | "On permitted local setup, observable signal Y occurred under conditions Z; diagnostic/structural observation only." | Synthetic/non-proprietary fixtures, owner-authorized local read-only BIOS runtime input (no bytes/paths/hashes in public artifacts), pinned core/tool rev, sanitized metadata-only evidence, command/repro manifest, explicit non-ABI-verified scope. | No reference JSR gate bypass. No commercial game ROM/CD media. No `./rom` staging/commit. No proprietary bytes/hashes/paths in public artifacts. | Genuine ABI OBSERVED/PARTIAL/VERIFIED, JSR ALLOW, release eligible, commercial compatibility, physical hardware proof. |
| T3 | Track B gated investigation JSR observation | "Under explicitly approved investigation run R, slot S produced observed outputs O" only within measured scope. | All T2 hygiene + exact slot/entry binding, hazard H1-H7 controls, authenticated owner approval (see §4), isolated runner, full transcript, producer-authenticated evidence path, explicit investigation label. | **Hard gate**: currently impossible by design (no ALLOWED, no runner). Any future path requires separate owner-approved design; unauthenticated approval input is insufficient. | ABI VERIFIED by itself, JSR ALLOW for normal/public path, release eligible, DEV_CALLABLE, compatibility claims. |
| T4 | Genuine ABI VERIFIED | "Reference BIOS ABI for slot/field/domain D is VERIFIED" only for proven domain. | Domain-complete callee verification, authenticated/trusted evidence path (#124/#171-class requirements as applicable), independent review, reproducible evidence, owner approval. | Schema/tooling/trusted path must support it; currently unreachable. | Automatic release eligibility, commercial compatibility, unrelated slots/domains. |

## 3. Track A — Natural execution (no per-slot JSR injection)

### Definition
Observe externally visible behavior through natural execution flows where no harness injects a direct per-slot JSR into an unknown-ABI reference candidate. BIOS/guest code runs normally; runner observes RAM/register/MPR/metadata through allowlisted, metadata-only channels. **Targeted-call exclusion**: newly authored direct/indirect guest or host calls that deliberately exercise a specific unknown-ABI BIOS slot/candidate entry are prohibited in Track A, regardless of mechanism (host JSR injection, PC/register manipulation, synthetic guest JSR/indirect call, IPL payload targeting). Only already-authorized natural boot/public-path observation that does not deliberately target the slot is in scope; otherwise gate-compliant Track B authorization is required.

### Allowed
- Synthetic disc/fixture inputs only.
- Pinned Geargrafx core. Owner-authorized local read-only BIOS may be used only as local runtime input; no bytes/paths/hashes in repo/logs/public artifacts. This does not authorize commercial game ROM/CD media, `./rom` staging, or publication of non-public evidence.
- RAM mailbox protocol written by guest payload; runner reads allowlisted RAM windows/register snapshots/metadata-only frame traces.
- Cold/warm, timeout, isolation, reproducibility manifests.

### Forbidden
- No ROM patching to force JSR targets, no PC/register injection into BIOS entry, no `require_allowed` bypass, no gate patching. No newly authored synthetic guest payload that directly/indirectly targets a specific unknown-ABI slot/candidate entry; any such attempt is fail-closed reject/BLOCKED.
- No commercial game ROM/CD media, no disassembly, no ROM/BIOS bytes in public artifacts. Owner-authorized local read-only BIOS runtime input is permitted only within its approved scope and must remain local-only/non-published.
- No promotion of case PASS to ABI VERIFIED/JSR ALLOW/release eligible.

### Evidence produced
Diagnostic/structural observation records with explicit limits. Useful for hypothesis refinement and hazard analysis; not callee ABI verification.

## 4. Track B — Limited investigation JSR observation (separate approval)

### Definition
A narrowly scoped, owner-approved, isolated investigation that may execute a specific candidate slot under controlled conditions to collect ABI/hazard evidence. Not a gate bypass, not routine CI, not release evidence, not general authorization.

### Preconditions (all required before any execution)
- Explicit Owner approval for exact scope (slot, case, command, host, core rev, fixture, time window), recorded as an **authenticated approval artifact**: cryptographically/verifiably authenticated or producer-authenticated record bound to exact scope+commit+slot+fixture+time window, verified by tooling, auditable. **Not sufficient**: GitHub PR review/comment, issue text, template field completion, or `tools/reference_jsr_gate.py resolve(approval=...)` caller-supplied input. Absent/ambiguous authentication => BLOCKED.
- Hazard H1-H7 packet with controls, residual risk, abort criteria; uncontrolled hazards => BLOCKED.
- ABI-unknown call envelope: minimal caller state, isolated snapshots, hard step/wall-clock budget.
- Synthetic/non-proprietary inputs by default. Any private `./rom`/BIOS use requires separate owner authorization and local-only handling.
- Authenticated audit record plan; unauthenticated `resolve(approval=...)` input is not authorization and is explicitly excluded from Track B approval authentication.
- Sanitized evidence plan; raw private artifacts local-only.

### What remains BLOCKED even after Track B
- `reference_jsr_gate.py` ALLOWED path remains absent by design unless separately redesigned/approved.
- `reference_jsr_permitted` remains 0/81 for normal/public/release paths.
- `genuine_abi_verified` remains 0 until independent verification process satisfied.
- `release_eligible` remains false.

## 5. Lawful staged path

| Stage | Objective | Allowed output | Gate/approval | Stop condition | Promotion limit |
|---|---|---|---|---|---|
| S0 | Hygiene baseline | Evidence register, provenance classifications, UNKNOWN/BLOCKED inventory | No execution | Missing provenance/ambiguous rights => BLOCKED | T1 |
| S1 | T1 hypothesis package | Per-slot hypothesis ledger with fixed locators, contradictions, confidence | No JSR; no schema change unless owner-approved | Any ABI-verified/compat claim => reject | T1 |
| S2 | Track A natural observation | Synthetic-fixture diagnostics, sanitized evidence packs, negative-scope statements | No JSR bypass; no commercial game media; no private bytes/paths/hashes in public artifacts; owner-authorized local read-only BIOS runtime input only within approved scope | Needs targeted callee JSR or non-authorized proprietary input => NOT_RUN/BLOCKED | T2 diagnostic only |
| S3 | Track B gate design (no execution) | Threat model, H1-H7 plan, authenticated approval design (verification method, scope binding, excluded mechanisms), runner design, audit schema | Owner decision required before any gate/policy change | Self-declared/unauthenticated approval or missing auth/runner => BLOCKED | No promotion |
| S4 | Controlled Track B investigation | Minimal-scope exact-slot observations | Independent authenticated approval (tool-verified, scope-bound; not PR comment/issue/template/resolve() input), controlled hazards, trusted runner, legal/provenance clearance | Any ambiguity/scope drift/missing/unauthenticated auth => fail closed | T3 scoped observation |
| S5 | Genuine ABI verification | Domain-complete callee verification, independent review | Trusted VERIFIED path, owner approval, schema support | Partial domain/missing auth/trusted path => not VERIFIED | T4 for proven domain only |
| S6 | Post-verification product claims | Separate compatibility/release decisions | Separate release/compat gates | Missing evidence => release_eligible false | No auto promotion |

## 6. Owner approval request template (Track B)

> **TEMPLATE ONLY. NO APPROVAL GRANTED.**

| Field | Value |
|---|---|
| Request ID/issue | `<#...>` |
| Slot/case | `<$NN / case-id>` |
| Purpose | `<specific falsifiable question>` |
| Why Track A insufficient | `<evidence + gap>` |
| Preconditions | `<all YES required; any NO/UNKNOWN => BLOCKED>` |
| ABI unknowns | `<entry, inputs, outputs, clobbers, MPR, RAM, flags, IRQ, errors, sync>` |
| Hazard H1-H7 controls | `<CONTROLLED/UNCONTROLLED/UNKNOWN + monitor + stop condition>` |
| Isolation/fixture | `<synthetic fixture, pinned core rev, dedicated env, no repo writes>` |
| Observation scope | `<allowlisted fields only; forbidden: private bytes, extra slots, promotion claims>` |
| Timeout/rollback | `<step budget, wall-clock, max attempts, cleanup, post-stop disposition>` |
| Evidence to collect | `<commands, SHAs, hashes of synthetic fixtures, verdicts, H1-H7 observations, contradictions/UNKNOWN>` |
| **Non-promotion statement** | This run, if approved, **does not** promote ABI VERIFIED, DEV_CALLABLE, JSR ALLOW, release eligible, or compatibility. It does not authorize execution outside exact approved scope. Template completion/Owner decision field is not machine authentication, not `tools/reference_jsr_gate.py` input, and does not authorize execution; future execution requires separately approved authenticated mechanism and fail-closed gate design. |
| Owner decision | `PENDING / APPROVED / REJECTED` |
| Owner/date/scope/conditions | `<required>` |

## 7. Risks / UNKNOWN

- #1069 issue body not found in repo; this proposal should be reconciled with the canonical issue text.
- "Track A/B" labels are proposal terms; owner/project may prefer different names.
- H1-H7 formal definitions are referenced by gate but need authoritative hazard-semantics document for Track B packets.
- Trusted producer auth / VERIFIED path (#124/#171 class) remains unresolved; T3/T4 are not currently reachable.
- Any private BIOS/ROM handling carries legal/provenance risk; default remains no private bytes in artifacts.
