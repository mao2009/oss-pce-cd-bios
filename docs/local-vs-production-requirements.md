# Local research observation vs production operation: requirement classification

**Status: documentation only (Round 43, Lane K).** No gate, tool, test or code
behaviour is changed by this document. `spec/reference_jsr_gate.json` stays
`BLOCKED`, `spec/reference_observation_permits.json` stays `NOT_ISSUED` with
zero permits, genuine ABI VERIFIED stays `0/81`, `spec/api_contracts.json`
stays 81/81 `NOT_RUN`, `GENUINE_EXECUTION_DISABLED` is unchanged and
`release_eligible` stays `false`.

Related issues: #173, #84, #1016, #1230, #1297, #1305, #1306. The issue bodies
are not stored in this repository; the classifications below are grounded in
the code and documents that are (see §10).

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
| Emulated device state / media | MMIO writes (VDC, IRQ, SCSI) land before they can be refused | `tools/refobs/mmio.py` (`FORBIDDEN_MMIO` always refused, allowlist empty); native path can only detect/refuse (`docs/173-safety-monitor-limits.md`) |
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

## 3. Classification vocabulary and pipeline stages

Each requirement receives exactly one classification:

- **REQUIRED_FOR_LOCAL_OBSERVATION** -- needed for the Owner's first run on
  their own machine to be safe and to produce an honest local record.
- **REQUIRED_FOR_VERIFIED_ABI** -- needed before any slot/field may be
  promoted to ABI VERIFIED.
- **REQUIRED_FOR_PUBLIC_EVIDENCE** -- needed before an observation can be
  published as third-party-verifiable evidence.
- **REQUIRED_FOR_RELEASE** -- needed for a release decision / shipped build.
- **OPTIONAL** -- defense in depth or convenience; not required at any stage.
- **OWNER_DECISION_REQUIRED** -- the placement depends on an Owner
  risk-acceptance or policy decision that the evidence does not settle.

The six pipeline stages are kept distinct (they mirror the T1-T4 tiers and
S0-S6 path in `docs/blackbox-investigation-execution-path.md`):

| Stage | What it owns | What it may never claim |
| --- | --- | --- |
| Local observation | An Owner-run, non-published observation with disposable state | ABI VERIFIED, public evidence, release |
| Synthetic verification | Host-model tests with synthetic executors and test doubles | Genuine ABI, real-core behaviour |
| Genuine-BIOS behavior observation | Recorded behaviour of the real System Card under an enabled executor | ABI VERIFIED, compatibility, release |
| ABI VERIFIED promotion | Owner-approved promotion for a proven domain via the trusted path (#171/#124) | Release eligibility, compatibility |
| Third-party verifiable public evidence | Sanitized, attributable, reproducible evidence a reviewer can check | ABI promotion by itself |
| Release decision | Separate Owner/release gate | Anything derived automatically from the stages above |

## 4. Classification table

| # | Requirement | Protected asset and threat | Needed for first local observation? | Simpler safe local substitute | Undecidable now? | Classification |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Production Owner signing key | Authorization to execute; forgery by a non-Owner, repudiation, approval replay. Local Owner is physically present, so the threat has no separate adversary. | No. Owner presence can authorize. | A local approval record bound to the run, or an ephemeral self-generated key. | Local policy: yes (see §8). | **REQUIRED_FOR_PUBLIC_EVIDENCE** |
| 2 | Owner public-key registry | Trust set for #1: which key is valid/revoked. Only meaningful once keys cross a trust boundary. | No. | One self-held key; no reviewed registry. | No. | **REQUIRED_FOR_PUBLIC_EVIDENCE** |
| 3 | Environment secret | Possession of an environment secret (HMAC). It is explicitly *not* environment integrity (`environment.py`). Matters only when the evidence producer differs from the verifier. | No. Owner and environment are the same principal. | None needed: the environment is the Owner's own machine. | No. | **REQUIRED_FOR_PUBLIC_EVIDENCE** |
| 4 | Challenge management | Freshness, one-shot use, bound issuance of #3. Prevents replaying an old environment proof. | No. | None needed: no remote responder exists locally. | No. | **REQUIRED_FOR_PUBLIC_EVIDENCE** |
| 5 | Production attestation | A measured claim that the run happened in the claimed environment (H4/H5 integrity). `SECRET_POSSESSION` and `HOST_IDENTITY_DECLARED` cannot reach `CONTROLLED`; only `HARDWARE_MEASUREMENT` can (`environment.py`). | No. | Direct Owner statement of the local machine; no attestation. | **Yes** -- no hardware-measurement provider exists; whether one can be obtained is UNKNOWN. | **REQUIRED_FOR_PUBLIC_EVIDENCE** |
| 6 | Durable replay prevention | One signed approval authorizes at most one run, across restarts (`nonce_store.py`). | No. Replaying one's own approval locally is an accounting error, not an adversarial gain. | An in-memory store within one process, or one local SQLite store. | No. | **REQUIRED_FOR_PUBLIC_EVIDENCE** |
| 7 | External CAS anchor service | Durability of #6 against restore/rollback/backup of the nonce database (`generation_anchor.py`, `external_anchor.py`). Independent durable state is a deployment property. | No. | Local SQLite generation plus the per-namespace clock high-water mark; accept the documented restore/rollback risk locally. | No (the service is absent, the classification is clear). | **REQUIRED_FOR_RELEASE** |
| 8 | Process isolation | Host integrity and evidence integrity against an ordinary non-cooperating executor (`process_isolation.py`). | Defense in depth. | The native probe child process already bounds the real-core path; for synthetic host-model runs, `MediatedMachine` + `HardDeadline` + `InstructionMeter` suffice. | For a future non-native genuine executor: yes. | **OPTIONAL** |
| 9 | BRAM isolation | Owner save data and observation input identity (`isolation.py`). A genuine callee can touch backup RAM. | **Yes.** | Disposable copy plus pinned digest -- already the design. | No. | **REQUIRED_FOR_LOCAL_OBSERVATION** |
| 10 | MMIO pre-block | Device/hardware state and observation integrity: a write that lands before refusal can change the measured state (`mmio.py`, `docs/173-safety-monitor-limits.md`). | For an emulator-based research run, detect-and-refuse plus disposable state is adequate for safety; it is not adequate for an ABI claim. Real-hardware local observation would make it local-required (Owner risk decision). | Detect-and-refuse and discard the observation; disposable emulator state. | **Yes** -- the pinned core cannot pre-block ST0/ST1/ST2/`$1802`/`$1402`/`$1403`. | **REQUIRED_FOR_VERIFIED_ABI** |
| 11 | Genuine-executor enablement | All of the above at once: executing unknown reference BIOS code. | It is the gate itself. | Passive observation is already possible without it (`docs/genuine-api-observation-r2.md`). | **Yes** -- it is an explicit Owner approval under #173. | **OWNER_DECISION_REQUIRED** |

Counts: REQUIRED_FOR_LOCAL_OBSERVATION 1, REQUIRED_FOR_VERIFIED_ABI 1,
REQUIRED_FOR_PUBLIC_EVIDENCE 6, REQUIRED_FOR_RELEASE 1, OPTIONAL 1,
OWNER_DECISION_REQUIRED 1.

## 5. Gate impact of each classification

Current gates that refuse today:

- `tools/refobs/authority.py::UnconfiguredAuthority` refuses every run with
  `TRUSTED_APPROVAL_UNAVAILABLE`; `tools/refobs/approval.py` refuses with
  `APPROVAL_REGISTRY_UNCONFIGURED` because
  `tools/refobs/trust/owner_keys.json` has `"keys": []`.
- `tools/refobs/approval.py::SignedApprovalAuthority` refuses without a
  `NonceStore` (`APPROVAL_NONCE_STORE_UNAVAILABLE`).
- `tools/refobs/envelope.py::_require_production_gates` requires, only when
  `production=True`: `authority.verify_for`, a challenge, an environment
  provider, provenance, an anchored nonce store that is the authority's own,
  and BRAM isolation. Process isolation is deliberately **not** in that list.
- `tools/refobs/envelope.py` and `runner.py` refuse a genuine-marked executor
  with `GENUINE_EXECUTION_DISABLED`.
- `tools/reference_jsr_gate.py::resolve` never returns `ALLOWED`;
  `require_allowed` always refuses.

The classifications do not change any of these. Requirements #1-#7 are
enforced by gates that are already gated behind `production=True` or behind
configuring a signed authority; the empty default configuration is what makes
them refuse. Requirements #9 and #10 are enforced on every native/host-model
run. Requirement #11 is the explicit gate flip.

## 6. Stage mapping

| Stage | Requirements that belong to it | Evidence / code |
| --- | --- | --- |
| Local observation | BRAM isolation (#9); MMIO control as detect-and-refuse (#10, partial); process isolation as available defense (#8) | `isolation.py`, `mmio.py`, `mediated.py`, `native_executor.py` |
| Synthetic verification | None of the trust requirements; synthetic markers and test doubles only | `tests/host/test_refobs_*.py` (379 focused tests pass; see §9) |
| Genuine-BIOS behavior observation | Genuine-executor enablement (#11, Owner); environment integrity measurement (#5); MMIO pre-block (#10) | `envelope.py`, `environment.py`, `docs/173-safety-monitor-limits.md`, `docs/genuine-api-observation-r2.md` |
| ABI VERIFIED promotion | MMIO pre-block (#10); domain-complete observation; independent review; Owner approval; trusted VERIFIED path (#171/#124) | `docs/abi-verification-tiers.md`, `spec/api_contracts.json` |
| Third-party verifiable public evidence | Owner signing key (#1), registry (#2), environment secret (#3), challenge management (#4), attestation (#5), durable replay prevention (#6), provenance manifest, sanitization | `approval.py`, `challenge.py`, `provenance.py`, `sanitize.py` |
| Release decision | External CAS anchor (#7), all production gates, release gate and Owner decision | `generation_anchor.py`, `external_anchor.py`, `envelope.py`, `spec/dev_implementations.json` |

## 7. Requirements over-applied to local observation

The following are properties of *evidence leaving the machine*, not of *running
on it*. Requiring them before a first local observation blocks research without
protecting a local asset:

1. **Owner signing key and public-key registry** (#1, #2). Locally the Owner is
   the authorizer; a signature protects against a different party and gives
   attribution later.
2. **Environment secret and challenge management** (#3, #4). These prove secret
   possession for an opaque environment token. `environment.py` states
   explicitly that this is not integrity; locally there is no second
   environment to impersonate.
3. **Production attestation** (#5). No hardware-measurement provider exists.
   It is an input to a public integrity claim, not to running on one's own
   machine.
4. **Durable replay prevention and external anchor** (#6, #7). They protect an
   approval ledger across processes, machines and restores; a local Owner can
   keep one process and one database.

These are not "unsafe to have"; they are *cheap to add later* and *expensive to
require first*. None weakens #9, #10 or #11.

## 8. Owner decisions required (not decided here)

Each line is a proposed separation, explicitly **not** adopted:

- **D-1: may a local-only observation run with an unsigned/local approval?**
  Safety argument: the Owner is the only principal on the machine; the
  binding (slot/entry/run id/ROM/BRAM/environment), BRAM isolation, MMIO
  control and the genuine-executor gate remain. Residual risk: a mistaken or
  scripted run is not distinguished from the Owner's intent, and a local
  record could later be misrepresented as public evidence -- sanitization and
  the `LOCAL_ONLY` label must prevent that. Requires the Owner's decision.
- **D-2: is detect-and-refuse MMIO control sufficient for local research
  observation?** Safety argument: emulated device state is disposable and the
  observation is discarded on any landed write; no pre-block exists on the
  pinned core. Residual risk: a landed write can make an accepted-looking
  record wrong; it must never be promoted to ABI evidence. Requires the
  Owner's decision.
- **D-3: what must be true to enable a genuine executor?** The #173 conditions
  are an Owner decision; this document only classifies their inputs.

## 9. Validation performed

- `python3 -m unittest` over the refobs host subset
  (`test_refobs_4a_end_to_end`, `envelope`, `approval`, `nonce_store`,
  `generation_anchor`, `external_anchor`, `environment`, `challenge`,
  `provenance`): **379 tests, OK**.
- Ledger facts read directly: `spec/reference_jsr_gate.json` (4 slots,
  `BLOCKED`, `release_eligible: false`), `spec/reference_observation_permits.json`
  (0 permits, `NOT_ISSUED`, `genuine_abi_verified: "0/81"`),
  `spec/api_contracts.json` (81 APIs, 81/81 `NOT_RUN`),
  `tools/refobs/trust/owner_keys.json` (`"keys": []`).

## 10. Evidence references

- `docs/refobs-safety.md` -- runtime composition, production gates, limits.
- `docs/173-safety-monitor-limits.md` -- MMIO monitoring limits, GPL boundary.
- `docs/abi-verification-tiers.md` -- four axes; `LOCAL_ONLY` is not
  `OBSERVED`/`VERIFIED`.
- `docs/blackbox-investigation-execution-path.md` -- T1-T4 tiers, S0-S6 path,
  Track A/B approval.
- `docs/genuine-api-observation-r2.md` -- passive genuine observation already
  performed without active JSR injection.
- `docs/84-4a-contract.md` -- `$4A` contract UNKNOWN; entry observed.
- `tools/refobs/{approval,permit,nonce_store,generation_anchor,external_anchor,environment,challenge,provenance,process_isolation,isolation,envelope,mmio,mediated,native_executor}.py`
- `tools/refobs/trust/owner_keys.json`, `spec/reference_jsr_gate.json`,
  `spec/reference_observation_permits.json`, `spec/api_contracts.json`.
