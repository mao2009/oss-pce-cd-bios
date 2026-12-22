# Local research observation vs production operation: requirement classification

**Status: documentation only (Round 43, Lane K).** No gate, tool, test or code
behaviour is changed by this document. `spec/reference_jsr_gate.json` stays
`BLOCKED`, `spec/reference_observation_permits.json` stays `NOT_ISSUED` with
zero permits, genuine ABI VERIFIED stays `0/81`, `spec/api_contracts.json`
stays 81/81 `NOT_RUN`, `GENUINE_EXECUTION_DISABLED` is unchanged and
`release_eligible` stays `false`.

Related issues: #173, #84, #1016, #1230, #1297, #1305, #1306. The issue bodies
are not stored in this repository; the classifications below are grounded in
the code and documents that are (see §9).

## 1. Question

Which of the requirements around the reference-observation runtime (#173)
actually protect the Owner's **first local observation on their own machine**,
and which are properties of **production operation, public evidence, ABI
promotion or release** that are currently imposed on every run?

This matters because the project mixes two different questions in one runtime:

- *Is this run safe and honest on the machine that performs it?*
- *Can a third party trust the record after it leaves that machine?*

Conflating them makes the second question block the first. The opposite
mistake -- treating a local record as public evidence -- is equally forbidden
by the existing gates.

## 2. Two threat models, kept separate

### 2.1 Runtime safety (the run must not harm the machine or its data)

| Asset | Threat | Existing mechanism |
| --- | --- | --- |
| Owner save data / BRAM image | Unknown reference code writes backup RAM; wrong image invalidates the run | `tools/refobs/isolation.py` (`BramIsolation`, pinned `O_NOFOLLOW` descriptor, disposable copy, post-run diff) |
| Host process and OS | A non-cooperating executor corrupts parent state, escapes the deadline, fakes a result | `tools/refobs/process_isolation.py`; `tools/refobs/hardstop.py`; `tools/refobs/mediated.py` |
| Emulated device state / media | MMIO writes (VDC, IRQ, SCSI) land before they can be refused | `tools/refobs/mmio.py` (empty allowlist; `FORBIDDEN_MMIO` always refused); native path can only detect/refuse (`docs/173-safety-monitor-limits.md`) |
| Host instruction/time budget | Runaway execution | `tools/refobs/budget.py`, `hardstop.py`, permit limits |

### 2.2 Evidence trustworthiness (the record must mean what it claims)

| Asset | Threat | Existing mechanism |
| --- | --- | --- |
| Authorization record | Forgery by a non-Owner; replay of an old approval | `tools/refobs/approval.py`, `nonce_store.py` |
| Environment identity | Impersonation of the environment that produced evidence; stale proof | `tools/refobs/challenge.py`, `environment.py` |
| Executed-input identity | Path swap between verification and execution | `tools/refobs/provenance.py` (`open_verified_input`, memfd seals) |
| Replay durability across storage | Restore/rollback of the nonce database | `tools/refobs/generation_anchor.py`, `external_anchor.py` |
| Publication hygiene | Proprietary bytes, paths, media identity in public artifacts | `tools/refobs/sanitize.py`; `AGENTS.md`; `docs/commercial-observation-evidence-contract.md` |

A mechanism that protects an asset in the second table does not by itself make
the run safer, and a mechanism that protects the first table does not make the
record trustworthy. Neither is weakened here.

## 3. Classification vocabulary and six stages

Each **requirement** receives exactly one classification. A requirement that
is needed at several stages keeps the same class at every stage; the stage
mapping in §6 says where it becomes binding and why. There is no second class
for a stage.

- **REQUIRED_FOR_LOCAL_OBSERVATION** -- needed for the Owner's first run on
  their own machine to be safe and to produce an honest local record.
- **REQUIRED_FOR_VERIFIED_ABI** -- needed before any slot/field may be
  promoted to ABI VERIFIED.
- **REQUIRED_FOR_PUBLIC_EVIDENCE** -- needed before an observation can be
  published as third-party-verifiable evidence.
- **REQUIRED_FOR_RELEASE** -- needed for a release decision / shipped build.
- **OPTIONAL** -- defense in depth or convenience; not required at any stage.
  (No requirement below is currently classified OPTIONAL.)
- **OWNER_DECISION_REQUIRED** -- the placement depends on an Owner
  risk-acceptance or policy decision that the evidence does not settle.

The six pipeline stages are kept distinct (they mirror the T1-T4 tiers and
S0-S6 path in `docs/blackbox-investigation-execution-path.md`):

| Stage | What it owns | What it may never claim |
| --- | --- | --- |
| Local research observation | An Owner-run, non-published observation with disposable state | ABI VERIFIED, public evidence, release |
| Synthetic verification | Host-model tests with synthetic executors and test doubles | Genuine ABI, real-core behaviour |
| Genuine-BIOS behavior observation | Recorded behaviour of the real System Card under an enabled executor | ABI VERIFIED, compatibility, release |
| Formal ABI VERIFIED promotion | Owner-approved promotion for a proven domain via the trusted path (#171/#124) | Release eligibility, compatibility |
| Third-party-verifiable public evidence | Sanitized, attributable, reproducible evidence a reviewer can check | ABI promotion by itself |
| Release decision | Separate Owner/release gate | Anything derived automatically from the stages above |

## 4. Currently enforced specification

This section records what the code enforces at HEAD `90f99bbf`. It is **not** a
proposal; §7 holds every proposal, and none of them is adopted.

- `tools/refobs/envelope.py::_require_production_gates` requires, only when
  `production=True`: `authority.verify_for`, a challenge, an environment
  provider, provenance, an anchored nonce store that is the authority's own,
  and BRAM isolation.
- `ProcessIsolation` can be supplied to the envelope; it then owns the parent
  deadline and the BRAM begin/verify pair, and the child enforces preflight,
  MMIO pre-block and the instruction meter (`docs/refobs-safety.md`). It is
  deliberately **not** in the production gate list. That is a gap, not an
  approval to omit host protection: without it the in-process `HardDeadline`
  is a last resort, not an isolation boundary (`tools/refobs/process_isolation.py`
  docstring). Host protection is required unless an equivalent protection is
  established; any relaxation is an Owner decision (§7 D-4).
- **MMIO control, merged main.** The host-model `MediatedMachine` checks
  `mmio.py` before a write with an empty allowlist and
  `FORBIDDEN_MMIO = {$1802, $1804, $1402, $1403}`. On the pinned native core,
  ST0/ST1/ST2 and those four addresses are **detect-and-refuse, not
  pre-block**: ST0/ST1/ST2 reach the VDC through `WriteFromCPU()`, and
  `$1802/$1804/$1402/$1403` complete their device write before the instruction
  boundary (`docs/173-safety-monitor-limits.md`, `docs/refobs-safety.md`).
- **MMIO control, unmerged PR #1331.** Branch `round43/mmio-feasibility`,
  commit `a50be801`, adds a probe that identifies VDC opcodes before stepping
  and refuses ST0/ST1/ST2 before execution, re-reading the VDC sentinel to
  prove the device state did not change. `$1802/$1804/$1402/$1403` remain
  detect-and-refuse there too. PR #1331 is **not merged** and is not treated as
  merged anywhere in this document.
- `tools/refobs/authority.py::UnconfiguredAuthority` refuses every run with
  `TRUSTED_APPROVAL_UNAVAILABLE`; `approval.py` refuses with
  `APPROVAL_REGISTRY_UNCONFIGURED` because `tools/refobs/trust/owner_keys.json`
  has `"keys": []`; `SignedApprovalAuthority` refuses without a `NonceStore`
  (`APPROVAL_NONCE_STORE_UNAVAILABLE`).
- `envelope.py` and `runner.py` refuse a genuine-marked executor with
  `GENUINE_EXECUTION_DISABLED`; `tools/reference_jsr_gate.py::resolve` never
  returns `ALLOWED` and `require_allowed` always refuses.

## 5. Classification table

One classification per requirement. "Stages" names where that requirement is
binding; an alternative mentioned in the notes is a §7 proposal, never an
adopted substitute.

| # | Requirement | Protected asset and threat | Classification | Stages |
| --- | --- | --- | --- | --- |
| 1 | Production Owner signing key | Authorization to execute; forgery by a non-Owner, repudiation, approval replay. A local Owner is physically present, so the threat has no separate adversary. | **REQUIRED_FOR_PUBLIC_EVIDENCE** | Public evidence |
| 2 | Owner public-key registry | Trust set for #1: which key is valid or revoked. Only meaningful once keys cross a trust boundary. | **REQUIRED_FOR_PUBLIC_EVIDENCE** | Public evidence |
| 3 | Environment secret | Possession of an environment secret (HMAC). It is explicitly *not* environment integrity (`environment.py`) and matters only when producer and verifier differ. | **REQUIRED_FOR_PUBLIC_EVIDENCE** | Public evidence |
| 4 | Challenge management | Freshness, one-shot use and bound issuance of #3; prevents replaying an old environment proof. | **REQUIRED_FOR_PUBLIC_EVIDENCE** | Public evidence |
| 5 | Production attestation | A measured claim that the run happened in the claimed environment (H4/H5 integrity). `SECRET_POSSESSION` and `HOST_IDENTITY_DECLARED` cannot reach `CONTROLLED`; only `HARDWARE_MEASUREMENT` can (`environment.py`). No hardware-measurement provider exists, so whether one can be obtained is UNKNOWN. | **REQUIRED_FOR_PUBLIC_EVIDENCE** | Public evidence (not genuine-BIOS observation) |
| 6 | Durable replay prevention | One signed approval authorizes at most one run across restarts (`nonce_store.py`). | **REQUIRED_FOR_PUBLIC_EVIDENCE** | Public evidence |
| 7 | External CAS anchor service | Durability of #6 against restore/rollback/backup of the nonce database (`generation_anchor.py`, `external_anchor.py`); independent durable state is a deployment property. | **REQUIRED_FOR_RELEASE** | Release |
| 8 | Process isolation | Host integrity and evidence integrity against an ordinary non-cooperating executor (`process_isolation.py`). | **REQUIRED_FOR_LOCAL_OBSERVATION** | Local observation |
| 9 | BRAM isolation | Owner save data and observation input identity (`isolation.py`); a genuine callee can touch backup RAM. | **REQUIRED_FOR_LOCAL_OBSERVATION** | Local observation |
| 10 | MMIO pre-block | Device/hardware state and observation integrity: a write that lands before refusal can change the measured state (`mmio.py`, `docs/173-safety-monitor-limits.md`). Detected-and-refused writes are enough to keep a disposable local run safe, but not enough for an ABI claim. | **REQUIRED_FOR_VERIFIED_ABI** | Formal ABI VERIFIED promotion |
| 11 | Genuine-executor enablement | All of the above at once: executing unknown reference BIOS code. It is an explicit Owner approval under #173. | **OWNER_DECISION_REQUIRED** | Genuine-BIOS behavior observation (blocking) |

Counts: REQUIRED_FOR_LOCAL_OBSERVATION 2, REQUIRED_FOR_VERIFIED_ABI 1,
REQUIRED_FOR_PUBLIC_EVIDENCE 6, REQUIRED_FOR_RELEASE 1, OPTIONAL 0,
OWNER_DECISION_REQUIRED 1 (11 requirements).

## 6. Stage mapping

| Stage | Requirements binding at this stage | Evidence / code |
| --- | --- | --- |
| Local research observation | #8 process isolation (an equivalent protection is only the §7 D-4 proposal), #9 BRAM isolation, plus the budget/deadline and MMIO detect-and-refuse described below | `process_isolation.py`, `isolation.py`, `hardstop.py`, `budget.py`, `mmio.py`, `mediated.py`, `native_executor.py` |
| Synthetic verification | None of the trust requirements; synthetic markers and test doubles only | `tests/host/test_refobs_*.py` |
| Genuine-BIOS behavior observation | #11 genuine-executor enablement (Owner). No #5 attestation and no #10 pre-block are claimed at this stage; a landed MMIO write discards the observation and it can never become ABI evidence. | `envelope.py`, `docs/genuine-api-observation-r2.md`, `docs/173-safety-monitor-limits.md` |
| Formal ABI VERIFIED promotion | #10 MMIO pre-block, domain-complete observation, independent review, Owner approval, trusted VERIFIED path (#171/#124) | `docs/abi-verification-tiers.md`, `spec/api_contracts.json` |
| Third-party-verifiable public evidence | #1 signing key, #2 registry, #3 environment secret, #4 challenge management, #5 attestation, #6 durable replay prevention, provenance manifest, sanitization | `approval.py`, `challenge.py`, `environment.py`, `nonce_store.py`, `provenance.py`, `sanitize.py` |
| Release decision | #7 external CAS anchor, all production gates, release gate and Owner decision | `generation_anchor.py`, `external_anchor.py`, `envelope.py`, `spec/dev_implementations.json` |

### 6.1 Safety conditions genuinely needed for local observation

These keep a run on the Owner's own machine safe and honest. They are distinct
from the public-evidence properties in §6.2:

- **BRAM isolation (#9):** pinned original descriptor, disposable copy,
  post-run diff; a changed original wins over any executor result.
- **Host protection (#8):** a separate child process with its own session and
  process group, parent-owned deadline and group teardown, or an equivalent
  protection accepted by the Owner (§7 D-4). The current mechanism is
  `ProcessIsolation`.
- **MMIO control:** empty allowlist; `$1802/$1804/$1402/$1403` always refused;
  ST0/ST1/ST2 detected and refused on the pinned core (merged main), or
  pre-blocked by PR #1331 if that PR is merged; disposable emulator state; any
  landed write discards the observation.
- **Budget and deadline:** instruction meter and hard deadline under the
  permit limits.
- **No publication:** the result is `LOCAL_ONLY`; sanitization and the
  public-evidence gates are not satisfied by a local run.

### 6.2 Trustworthiness conditions for public evidence and release

Signing key and registry (#1, #2), environment secret and challenge (#3, #4),
attestation (#5), durable replay prevention (#6), provenance and sanitization;
the external anchor (#7) additionally protects the approval ledger across
storage for release. These make a record verifiable by a third party; they are
not what makes the local run safe.

## 7. Owner decisions required (proposals, not adopted)

Each line is a proposal that could only be adopted after an Owner decision.
None is current specification, and this document does not present any of them
as adopted.

- **D-1: may a local-only observation run with an unsigned/local approval?**
  Relates to #1-#4, all `REQUIRED_FOR_PUBLIC_EVIDENCE`. Safety argument: the
  Owner is the only principal on the machine; the binding (slot/entry/run
  id/ROM/BRAM/environment), BRAM isolation, MMIO control and the
  genuine-executor gate remain. Residual risk: a mistaken or scripted run is
  not distinguished from the Owner's intent, and a local record could later be
  misrepresented as public evidence -- sanitization and the `LOCAL_ONLY` label
  must prevent that. `OWNER_DECISION_REQUIRED`.
- **D-2: is detect-and-refuse MMIO control sufficient for local research
  observation?** Relates to #10, `REQUIRED_FOR_VERIFIED_ABI`. Safety argument:
  emulated device state is disposable and the observation is discarded on any
  landed write; the pinned core cannot pre-block. Residual risk: a landed
  write can make an accepted-looking record wrong; it must never be promoted
  to ABI evidence. `OWNER_DECISION_REQUIRED`.
- **D-3: what must be true to enable a genuine executor?** Relates to #11,
  `OWNER_DECISION_REQUIRED`. The #173 conditions are an Owner decision; this
  document only classifies their inputs.
- **D-4: may an established equivalent protection replace process
  isolation?** Relates to #8, `REQUIRED_FOR_LOCAL_OBSERVATION`. Process
  isolation is currently the established host protection. Omitting it is only
  acceptable if an equivalent protection is demonstrated and the Owner accepts
  it; until then it stays required. `OWNER_DECISION_REQUIRED`.

## 8. Validation performed

Documentation-contract check for this docs-only change (no analyzer rule
violation is introduced):

- `documentation-analyzer validate-contract --root . --contract documentation.contract.json`
- `documentation-analyzer check --root . --contract documentation.contract.json --base HEAD --format json`
  (the same command the non-required documentation-contract workflow runs, via
  `tools/doc_contract_ci.py`; see `docs/ci-documentation-contract.md`).

Recorded evidence, not re-run by this documentation change: the refobs host
subset (`test_refobs_4a_end_to_end`, `envelope`, `approval`, `nonce_store`,
`generation_anchor`, `external_anchor`, `environment`, `challenge`,
`provenance`) passed 379 tests, and the ledger facts were read directly:
`spec/reference_jsr_gate.json` (4 slots, `BLOCKED`, `release_eligible:
false`), `spec/reference_observation_permits.json` (0 permits, `NOT_ISSUED`,
`genuine_abi_verified: "0/81"`), `spec/api_contracts.json` (81 APIs, 81/81
`NOT_RUN`), `tools/refobs/trust/owner_keys.json` (`"keys": []`).

## 9. Evidence references

- `docs/refobs-safety.md` -- runtime composition, production gates, limits.
- `docs/173-safety-monitor-limits.md` -- MMIO monitoring limits, GPL boundary.
- `docs/abi-verification-tiers.md` -- four axes; `LOCAL_ONLY` is not
  `OBSERVED`/`VERIFIED`.
- `docs/blackbox-investigation-execution-path.md` -- T1-T4 tiers, S0-S6 path,
  Track A/B approval.
- `docs/genuine-api-observation-r2.md` -- passive genuine observation already
  performed without active JSR injection.
- `docs/84-4a-contract.md` -- `$4A` contract UNKNOWN; entry observed.
- `docs/ci-documentation-contract.md` -- documentation-analyzer pin, contract,
  exit-code handling.
- `tools/refobs/{approval,permit,nonce_store,generation_anchor,external_anchor,environment,challenge,provenance,process_isolation,isolation,envelope,mmio,mediated,native_executor}.py`
- `tools/refobs/trust/owner_keys.json`, `spec/reference_jsr_gate.json`,
  `spec/reference_observation_permits.json`, `spec/api_contracts.json`.
