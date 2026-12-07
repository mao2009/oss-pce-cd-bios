# Pure-BIOS Track A Observation Runner Design (#1068)

> **Status**: DRAFT design proposal. No runner implementation/promotion by this document.
> **Evidence boundary**: Read-only repo inspection and design synthesis. No ROM/BIOS disassembly, no commercial media, no callee execution. No ROM/BIOS bytes. Geargrafx observations are not proof of physical hardware behavior.

## 1. Goal

Design a minimal pure System Card BIOS (syscard3.pce) blackbox observation runner on pinned Geargrafx, using synthetic fixtures and **natural execution only** (Track A). The runner captures external/metadata-only observations to support hypothesis refinement, not ABI verification.

## 2. Safety constraints

- Owner permission (2026-12-03 chat) allows local read-only `syscard3.pce` + Geargrafx execution for blackbox observation only. No ROM bytes in git/logs/issues/PRs/artifacts.
- No reference JSR gate bypass: no ROM patching to force JSR targets, no PC/register injection into BIOS entries, no `require_allowed` bypass.
- **No newly authored targeted reference calls**: Track A must not author synthetic guest payloads that directly or indirectly JSR/call a specific unknown-ABI BIOS slot under investigation. Natural boot/public-path observation is allowed only when the call path is an existing authorized/non-targeted path and the slot is not deliberately exercised as a reference-call target. Any newly authored direct/indirect targeted call attempt is fail-closed reject/BLOCKED unless separate gate-compliant Track B authorization exists.
- No disassembly/decompilation, no commercial media, no proprietary disc data.
- Case PASS does not promote `genuine_abi_verified`, reference JSR ALLOW, or `release_eligible`.

## 3. Existing reusable components

| Component | Reuse | Evidence |
|---|---|---|
| `tools/make_cd_image.py` | Deterministic synthetic CUE/BIN/track02 audio, SHA-256 manifest | `tools/make_cd_image.py` |
| `tests/integration/geargrafx_api.py` | `compile_probe`, `run_probe`, observation parsing/validation patterns | `tests/integration/geargrafx_api.py` |
| `tests/integration/geargrafx_frame_tracer.*` | Normal `RunToVBlank` execution, metadata-only RAM deltas, ring/cap/event schema, warm reset via `ResetMedia(true)` | `geargrafx_frame_tracer.cpp/py` |
| `tests/integration/geargrafx_harness.py` | Private job dir, timeout/output caps, process-tree kill, staged disc, hash-only attestation | `geargrafx_harness.py` |
| `tests/integration/geargrafx_cdread_probe.cpp` | RAM result/buffer dump pattern, confirmed halt, no guest mutation for positive path | `geargrafx_cdread_probe.cpp` |
| `tests/integration/geargrafx_api_probe.cpp` | BIOS syscard load path `LoadBiosFromBuffer(...,true)+LoadMedia` | `geargrafx_api_probe.cpp` |

## 4. Track A runner architecture

```text
local syscard3.pce path (CLI arg, local-only, never committed)
  + synthetic CUE/BIN (make_cd_image.py, temp)
  + synthetic diagnostic payload (IPL/boot-path loaded guest code)
      -> C++ probe (normal RunToVBlank, no instruction stepping, no guest mutation)
      -> GeargrafxCore: LoadBiosFromBuffer(syscard3, true) + LoadMedia(cue)
      -> cold frames / optional warm ResetMedia(true)
      -> guest payload observes natural boot/public-path behavior and writes RAM mailbox (no newly authored targeted slot JSR/call)
      -> probe reads allowlisted mailbox + CPU/MPR/PC/CD metadata only
      -> Python runner validates fail-closed schema, caps, timeout, isolation
      -> metadata-only JSONL + sanitized manifest (local raw; sanitized summary only)
```

## 5. RAM mailbox protocol (proposal)

### Principles
- Mailbox is **guest-written, runner-read-only**. Payload is untrusted; runner corroborates with external case manifest and runner metadata.
- No JSR injection. BIOS calls occur only through normal guest execution. **Targeted-call exclusion**: newly authored direct/indirect calls to specific unknown-ABI slots under investigation are prohibited in Track A; runner/payload review must reject them. Natural boot/public-path observation != deliberately targeted reference call.
- Fixed WRAM location, versioned layout, canaries, checksum, run/cycle identity.

### Proposed layout (candidate, requires collision audit)

> **Coordination note (2026-12-03)**: PR #1080 implements this v1 candidate layout for host-only structural/manifest-bound validation (`tools/blackbox_mailbox.py`). Any layout change must update both #1072 design and #1080 implementation in coordinated commits before dependent payload use.

CPU `$2680-$26FF` in WRAM (MPR1/F8 window), 128 bytes:

| Offset | Size | Field | Writer | Runner validation |
|---:|---:|---|---|---|
| +00 | 4 | `MAGIC="MBX1"` | payload init | exact |
| +04 | 1 | `VERSION=1` | payload init | exact |
| +05 | 1 | `FLAGS` | payload | known bits only |
| +06 | 1 | `CASE_ID` | payload | matches external manifest |
| +07 | 1 | `SEQ` | payload | monotonic |
| +08 | 1 | `STATUS` | payload | `IDLE/RUNNING/OK/FAIL/TIMEOUT_GUEST/INVALID` enum |
| +09 | 1 | `ERROR` | payload | payload-local subcode |
| +0A | 2 | `CALL_SLOT` | payload | expected slot or sentinel |
| +0C | 2 | `CALL_ENTRY_PC` | payload | echo, not proof |
| +0E | 2 | `EXPECTED_RET_PC` | payload | matches manifest |
| +10 | 8 | `INPUT_A,X,Y,P,SP,MPR1,MPR2,RES` | payload | echoes planned inputs |
| +18 | 8 | `OBS_A,X,Y,P,SP,MPR1,MPR2,RES` | payload | post-call observation, untrusted |
| +20 | 4 | `PRE_CANARY` | payload init | exact |
| +24 | 16 | `RESULT` | payload | case-specific structured bytes |
| +34 | 4 | `POST_CANARY` | payload init | exact |
| +38 | 2 | `STEP_COUNTER` | payload | monotonic |
| +3A | 2 | `CHECKSUM16/CRC16` | payload | covers fixed fields; algorithm fixed in schema |
| +3C | 4 | `RUN_ID` | payload init | case+cycle+non-sensitive random nonce; prevents stale reuse. MUST NOT be derived from BIOS/file content, hashes, or fragments. |
| +40 | 64 | `SCRATCH` | payload | case-specific; zero/canary outside used area |

### Anti-self-report bias / claim separation
- **Structural mailbox PASS** (layout/magic/version/RUN_ID/case/cycle/canaries/checksum/seq/monotonicity valid) is separate from and insufficient for **API observation PASS** or **functional PASS**.
- Guest-written mailbox fields (`STATUS`, observed registers, RESULT bytes) are untrusted self-report. `STATUS=OK` alone is never sufficient for any API-level claim.
- **API entry observation claim** requires independent core-side entry evidence (not guest mailbox): e.g. confirmed PC/step-trace entry at the expected observation point recorded by runner/core instrumentation, bound to the same run/case/cycle.
- **API exit observation claim** requires independent core-side return evidence: e.g. confirmed return/halt PC or step-trace return bound to the same run/case/cycle. A mailbox STATUS/SEQ update is not return evidence.
- **Functional PASS** requires (a) structural mailbox PASS, (b) required independent entry/exit evidence when the case claims call/return observation, and (c) the case-required external side effects observed (RAM/MPR/register/device metadata as declared by the case contract). Missing required side-effect evidence => non-PASS.
- Runner owns external case manifest (expected inputs/outputs/halt/metadata/required evidence). Runner corroborates with confirmed halt label/PC, step/budget, cold/warm consistency, and core-side evidence.
- Negative controls (must be rejected/fail-closed): forged STATUS, bad checksum, wrong RUN_ID, no-call, stale mailbox, mailbox-only claim without core-side entry/return evidence, missing required side-effect evidence, budget timeout.

## 6. Cold/warm, timeout, isolation

- **Cold**: fresh core+media load. Reject stale valid RUN_ID.
- **Warm**: `ResetMedia(true)` at requested frame; record RESET event; RUN_ID includes cycle.
- **PASS rule**: cold and warm both satisfy all required checks; mismatch => FAIL/INCONCLUSIVE.
- **Budget**: hard step/instruction/cycle budget and wall-clock timeout; budget exhaustion is non-PASS.
- **Halt confirmation**: require N consecutive instructions at same halt PC for halt-expected cases (reuse 64-step discipline where applicable).
- **Isolation**: private job dir, process-group kill, stdout/stderr/event caps, staged synthetic disc only, cleanup.

## 7. Observation surface and gaps

| Needed | Current | Gap | Smallest extension |
|---|---|---|---|
| Natural RunToVBlank execution | frame tracer yes | no mailbox protocol | add allowlisted MAILBOX event; API-level claims still require independent core-side entry/exit evidence |
| CPU A/X/Y/P/SP/PC/MPR | frame tracer/API probe yes | frame tracer lacks full P/SP semantics in some views | emit scalar snapshot in MAILBOX/event |
| ZP/stack/RAM windows | partial (API probe hex windows; frame tracer metadata only) | no allowlisted small public window schema | allowlisted fixed mailbox window only, no raw dump |
| VDC/VRAM/PSG/ADPCM/BRAM/pad/timer/IRQ | partial/specialized probes | no unified Track A metadata snapshot | add optional metadata-only device snapshot fields/capability bits |
| BIOS identity handling | local-only paths used in some runs | no standard sanitized bios identity label policy | BIOS hash/fingerprint/label derived from private bytes is local-only and excluded from public/committed artifacts by default (fail-closed). No "approved" public-hash exception in this design; any future exception requires separate owner-approved publication policy. |

**PC/APICALL/BIOS-address metadata**: disassembly-adjacent. Raw BIOS-space PC/entrypoint addresses, APICALL traces, and detailed device snapshots are local-only by default; public/sanitized artifacts must not include them unless a separate owner-approved sanitization policy explicitly allows a redacted form. Default fail-closed.

## 8. Evidence and reproducibility

- **Manifest**: schema version, commit SHA, Geargrafx rev, synthetic fixture ID/hash (synthetic only), case id, cold/warm, frame/budget, verdict, sanitization flags, `compatibility_claim=false`, `release_eligible=false`. No BIOS path/hash/fingerprint/label derived from private bytes in public/committed manifests; `RUN_ID`/artifact IDs non-sensitive only.
- **JSONL**: CAP/RESET/MAILBOX/CD/RAM_SUMMARY/END metadata only; fail-closed versioned field allowlist. **Allowed (public/sanitized, when non-sensitive)**: run/case IDs (non-sensitive), schema/case/verdict, timestamps, frame/step/budget, synthetic fixture IDs, Geargrafx/core rev labels, high-level CD event kind/response code, redacted/bucketed non-BIOS PC class only if explicitly approved. **Local-only by default**: raw BIOS-space PC/entrypoint addresses, APICALL trace addresses/args, raw memory/register dumps, device snapshots that may encode private content, BIOS identity. Unknown fields => reject/fail-closed. Raw traces are disassembly-adjacent and not published.
- **Private raw artifacts**: local-only outside repo; never committed/uploaded.
- **Determinism**: record pinned core, probe source sha, args, fixture generator/version, cycle schedule. Any non-determinism => INCONCLUSIVE/FAIL (not PASS).

## 9. Smallest implementation slices

1. Host-only schema/validator for mailbox layout, checksum, RUN_ID, stale-record rejection.
2. Synthetic guest payload that writes mailbox with no BIOS call (negative control).
3. Negative control: payload attempts/encodes a targeted slot call pattern => runner rejects/fail-closed (no execution authorization).
4. Natural-execution probe extension: frame tracer skeleton + allowlisted mailbox read + MAILBOX event; core-side entry/exit evidence capture required for API observation claims (mailbox alone is structural only).
5. One Track A synthetic case exercising an already-authorized natural boot/public-path observation; cold/warm; metadata-only manifest; structural mailbox PASS and API observation/functional PASS recorded separately with required core-side evidence.
6. Independent review before claiming any case as observed.

## 10. Non-promotion statement

Track A observations are diagnostic/structural only. They do **not** establish genuine ABI verification, reference JSR execution permission, release eligibility, or physical hardware compatibility. Natural boot observation and forced reference JSR execution are distinct paths; this design does not authorize or implement forced reference JSR.
