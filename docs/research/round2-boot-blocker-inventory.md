# Research: real-title boot-blocker inventory ($4A, $1C, $25, $05, $29)

Status: **inventory / research record only.** No implementation, no ROM change, no media access, no new genuine observation.
`release_eligible=false`, `G5_OBSERVED=false`, genuine ABI VERIFIED 0/81, reference JSR permitted 0/81, owner-approved DEV_CALLABLE 0.
Base: `origin/main` `4c169997`.

Evidence access note: live GitHub Issue/PR state could not be queried from this documentation pass. The
open items named in the task (`#1188`, `#1200`, `#1197`, `#1192`, `#844`) are therefore **not cross-checked**
here; see "Non-duplication cross-check". Everything below is from already-published in-tree records.

## Current-state reconciliation (documentation only)

The dated historical findings above remain valid. Subsequent `$4A` observation work has since landed on
`origin/main` and supersedes parts of the earlier "next step" calls; this section prevents duplicate probe work.
Base for this reconciliation: `origin/main` `3e08e944` (2026-12-13). No new observation, no media access, no gate
change.

- **#1188 MERGED** - `$4A` differential genuine-path observation
  (`docs/research/4A-genuine-natural-path-differential.md`). Adds opt-in memory/IRQ/I-O boundary snapshots
  (WRAM/BRAM/CD-ROM RAM/VRAM deltas, candidate `IDR`/`IRR`, timer, SCSI/CD-ROM state) and establishes a
  **correlated continuation candidate**, not an executed RTS. This supersedes the earlier "write-breakpoint probe"
  call for side-effect capture; reuse #1188's probe extension instead of rebuilding it.
- **#1208 MERGED** - fail-closed genuine read trace across 18 calls (no caller-visible work-RAM read observed).
  Reuse its read-trace validity machinery; do not repeat a read probe.
- **#1214** - current/in-flight follow-up work. Coordinate with it before any new probe run so duplicate work is
  not performed.
- **#1200 and #1197 are also merged** on `origin/main` (`$29` and `$34` pre-development contract packages). The
  "open PR" cross-check below is therefore stale for those two and is retained only as the historical record.

Consequences for the ranked plan:
- Rank 1 (`$4A`) next action is **not** "add a write-breakpoint capability". It is to consolidate the already
  published interface (2026-12-11), differential (#1188) and read-trace (#1208) observations, and to determine
  whether any genuinely unmeasured gap remains (for example memory effects outside the snapshotted regions).
- No new probe work should be started without first checking the outputs of #1188, #1208 and #1214.
- "RTS executed" remains an **inference only** (stack/PC correlation), never a directly observed fact; see
  `docs/research/4A-genuine-natural-path-differential.md` §3.1 vocabulary.
- Gates unchanged: reference JSR permitted 0/81, ABI VERIFIED 0/81, DEV_CALLABLE 0, `release_eligible=false`,
  G5_OBSERVED=false.


## Summary

All five slots are still non-returning stubs in the normal DEV ROM, and none has a verified System Card ABI
(0/81). Only `$4A` has a callee-side experimental body and genuine entry/return interface observations;
`$1C` and `$25` are known only as halt points reached downstream of an experimental `$4A` return; `$05` and
`$29` have no callee evidence and were INCONCLUSIVE in the bounded natural-TABLE run R56. Ranked by
real-title impact plus availability of a non-guessing next step: **`$4A` > `$25` > `$1C` > `$29` > `$05`.**

## Evidence classes

| Class | Meaning in this record |
| --- | --- |
| OBSERVED | Measured on the pinned Geargrafx core within a stated scope. For `$4A` this is interface state only (entry/return registers, stack, MPR), never semantics. |
| INFERRED | A reading of observed data that is not itself measured (for example "an RTS executed" from stack correlation). |
| UNKNOWN | Not observable or not sourced with the current harness. |
| BLOCKED_ABI | The genuine System Card contract cannot be stated from available evidence; no implementation may claim it. |

Source-document labels used below map to those classes: `CALLER-ONLY`/`SOURCE_FACT` = caller or repository fact (not a callee contract); `HYPOTHESIS` = INFERRED at most; `BLOCKED` = execution-permission blocked (distinct from `BLOCKED_ABI`).

Geargrafx observations are emulator evidence, not proof of physical-hardware behavior. A stub halt, a call
number, or a caller-side comment is never a callee contract.

## Findings

### 1. `$4A` KEY_BIOS / EX_MEMOPEN (`$E0DE`) - BLOCKED_ABI, but the best-evidenced blocker

| Item | State | Source |
| --- | --- | --- |
| DEV ledger | id 74: `state NOT_READY`, `abi_contract UNKNOWN`, `implementation null` | `spec/dev_implementations.json` |
| Normal DEV ROM | non-returning stub | `docs/status.md`, `src/ex_memopen.s` header |
| Experimental | preservation-only body `src/ex_memopen.s`, linked only into G5 experimental images; normal ROM and the 2-base builder default keep the stub | `src/ex_memopen.s`, `docs/84-4a-contract.md` |
| Related published work | #824 (experimental body), #803 (SIMULATED RTS+NOP diagnostic), #1017 (synthetic-only observation gate; no genuine execution permission, no DEV slot) | `docs/status.md`, `docs/g5-evidence-2026-11-18.md` |

Evidence:

- **OBSERVED (interface), genuine natural path.** 5 natural table JSRs into `$E0DE` across three media classes
  (A: 4 calls, B: 1, C: 0 in the budget). Entry A/X/Y/P varied (three distinct A values: `$BD/$00/$FF`); every call returned via a
  correlated stack event with `ret_delta=1`, SP restored, MPR unchanged, return A=`$68`, X=`$83`, P=`$00`, and
  cold/warm identical. Runs ended on the instruction budget, not a confirmed halt.
  Source: `docs/research/4A-genuine-natural-path-observation.md` (2026-12-11).
- **OBSERVED (interface), earlier probe.** Entry `A=0 X=3 Y=0 P=$03 SP=251` -> return `A=$68 X=$83 Y=0 P=$00 SP=251`.
  Source: `docs/genuine-api-observation-r2.md` (R2/R3).
- **OBSERVED (call-state only), G5 experimental.** Standard image halts at the `$4A` stub on both CUEs
  (`$02 -> $33 -> $4A`; `$1E -> $4A`). With the experimental preservation return, CUE[0] continues
  `$4A -> $23 -> $25` and CUE[1] continues `$4A -> $02 -> $02 -> $21 -> $1C`, both then halting.
  Sources: `docs/g5-commercial-reobservation-2026-11-18.md`, `docs/47-ex-scrmod-contract.md` S7.
- **INFERRED (not observed).** "An RTS executed" is an inference from stack/PC correlation only; no
  instruction identity is directly observed (see `docs/research/4A-genuine-natural-path-differential.md` §3.1).
  Y preservation is consistent with the data but not proven.
- **UNKNOWN.** RAM/BRAM effects, error set, input domain, IRQ state at return, transient MPR changes, timing, and
  the meaning of every input/output byte. The genuine ABI remains **BLOCKED_ABI**.

Confidence in the interface observations: **high within the pinned-core scope**; confidence in any semantics: **none**.

Single next safe step that does not require guessing: record the 2026-12-11 interface observation in the `$4A`
contract evidence table (documentation only), then add a **side-effect-free in-core write-breakpoint capability**
to the API-entry probe and validate it on synthetic media. A genuine-media run of that probe requires Owner
permission. No injected JSR, no guessed service, no invented success value.

Dependencies: Owner observation permission; probe memory-effect capability (cf. the executed-return event
question #1149); `MPR1=$F8` stack precondition; strict separation of synthetic, commercial-observed and
experimental evidence classes.

### 2. `$1C` BM_DELETE (`$E054`) - BLOCKED_ABI, destructive

| Item | State | Source |
| --- | --- | --- |
| DEV ledger | id 28: `NOT_READY`, `UNKNOWN`, `implementation null` | `spec/dev_implementations.json` |
| Implementation | normal ROM: none (stub). Host-only mock model + fail-closed judge already exist: `tools/bm_delete_fixture.py`, `tools/bm_delete_judge.py`, `tests/host/test_bm_delete_fixture.py`, `tests/host/test_bm_delete_judge.py`, `tests/integration/test_bm_delete_blocker.py` (25 fixture scenarios, recorded in `docs/38-bm-delete-blocker-20261127.md`). Residual tracked as #866. | `docs/38-bm-delete-contract.md` §9, `docs/38-bm-delete-blocker-20261127.md` |
| G5 reach | only under an experimental `$4A` return: `$1E -> $4A -> $02 -> $02 -> $21 -> $1C` halt | `docs/38-bm-delete-contract.md` §8 |

Evidence:

- **OBSERVED (reach structure only).** A table JSR to `$E054` happened after experimental `$4A` and `$21`
  returns; cold/warm matched. This is not evidence of the genuine `$1C` contract.
- **UNKNOWN (callee).** Name matching rule, erased range, fragmentation/compaction, checksum/header update,
  MMIO (`$1803`/`$1807`, MPR4=`$F7`), work-RAM writes, return-value set, atomicity on failure, reentrancy.
- Caller-side facts only (HuCC): 12-byte name pointer in `_ax`, A stored into `__bm_error`, Y cleared; the
  caller's expected `{OK, NOT_FOUND, NOT_FORMATTED}` set is CALLER-EXPECTED, not a verified callee set.

Single next safe step: do **not** rebuild the mock/judge; it is already merged. Re-scope the residual #866 items
(see `docs/38-bm-delete-blocker-20261127.md`) and keep the judge fail-closed. It must not `JSR $E054`, touch real
BRAM, MMIO, or a save device. A mock PASS proves only self-consistency and keeps the overall verdict `BLOCKED_ABI`.

Dependencies: destructive-operation safety; MPR1 mapping; runtime MMIO interception (#173); separate G5
re-observation that does not credit SIMULATED_NEXT_API as genuine progress.

### 3. `$25` EX_SCRMOD (`$E06F`) - BLOCKED_ABI

| Item | State | Source |
| --- | --- | --- |
| DEV ledger | id 37: `NOT_READY`, `UNKNOWN`, `implementation null` | `spec/dev_implementations.json` |
| Implementation | normal ROM: none (stub). Experimental B1 preservation-only scaffold exists: `src/ex_scrmod.s`, `docs/47-ex-scrmod-b1.md`, `tests/integration/test_g5_scrmod_25.py`, `tests/host/test_47_ex_scrmod_scaffold.py`; B1 scaffolds #828/#829/#830/#834 are MERGED. | `docs/47-ex-scrmod-contract.md`, `docs/47-ex-scrmod-b1.md` |
| G5 reach | CUE[0] `$02 -> $33 -> $4A -> $23 -> $25` halt after the experimental `$4A` return | `docs/47-ex-scrmod-contract.md` §1 |

Evidence:

- **OBSERVED (stub halt only).** Execution stops at `$25`; no entry registers or return values were measured because
  the stub is never entered as a body.
- **UNKNOWN (callee).** Target VDC register(s), input encoding, shadow ownership, timing, flags, errors, IRQ effects.
- The `$23 -> $25` order is a call sequence, not a data-flow proof; `$23` DEV behavior is not `$25` evidence.
- Policy verdict in the contract document: keep the stub (policy A) as the required baseline; B1/B2
  preservation-only scaffolds are conditional and Owner-permitted only; a guessed VDC body (policy C) is
  **FORBIDDEN**.

Single next safe step: use the existing B1 scaffold/harness evidence instead of rebuilding it, and define the
**G1 functional contract** only if public evidence supports a target register/input/shadow/timing. B1 is
SIMULATED pathfinding, never `$25` semantics, and any further experimental wiring stays Owner-gated.

Dependencies: genuine target register/input/shadow/timing; a pin-able VDC manual citation (current bit/mask claims
are HYPOTHESIS); experimental image placement; no VDC oracle exists yet.

### 4. `$29` EX_VSYNC (`$E07B`) - BLOCKED_ABI

| Item | State | Source |
| --- | --- | --- |
| DEV ledger | id 41: `NOT_READY`, `UNKNOWN`, `implementation null` | `spec/dev_implementations.json` |
| Implementation | none; no DEV body | `docs/51-ex-vsync-contract.md` |
| Reach | R56: INCONCLUSIVE (0 aligned TABLE entries in 10M steps per cycle) | `docs/genuine-blackbox-r56-natural-table-scope-20261209.md` |

Evidence:

- **CALLER-ONLY.** `ex_vsync = $00:E07B` is a caller equate; the name suggests vertical synchronization, nothing more.
- **UNKNOWN (callee).** All ten contract fields: inputs, outputs, flags, preserved registers, wait edge/timeout,
  IRQ interaction, MPR/stack/return, errors, timing.
- **HYPOTHESIS.** The reference `vsync_hook`/`vdc_sr` variable names suggest an IRQ-driven design. On the pinned
  core, VDC status reads are read-to-clear and VBlank status is latched only when CR VBlank enable is set, so a
  polling wait would consume a caller's IRQ events.

Single next safe step: none that implements `$29`. The prerequisite is an approved VBlank/IRQ handler
architecture for the DEV ROM, with `$2C`/`$2D` owned separately, or an Owner-approved wait-semantics decision.

Dependencies: IRQ architecture; VDC status semantics; reference-JSR gate remains closed.

### 5. `$05` CD_EXEC (`$E00F`) - BLOCKED

| Item | State | Source |
| --- | --- | --- |
| DEV ledger | id 5: `NOT_READY`, `UNKNOWN`, `implementation null` | `spec/dev_implementations.json` |
| Implementation | none; no ROM wiring | `docs/cd-exec-contract-ledger.md` F1 |
| Caller | fixed HuCC revision contains **no** call to `cd_exec`/`CD_EXEC`/`E00F` | `docs/cd-exec-contract-ledger.md` A1 |
| Reach | R56: INCONCLUSIVE | `docs/genuine-blackbox-r56-natural-table-scope-20261209.md` |

Evidence:

- **SOURCE_FACT (caller/repo).** The SDK overlay path enters `exec_overlay` and calls `cd_read` directly; it does not
  use `$E00F`. Slot `$05` is a stub/non-service entry in this ROM's API table (the table entry exists but points at
  a non-returning stub / no executable callee); it is not an absent table entry.
- **HYPOTHESIS.** Success does not return (from the SDK loader's `jmp $4000` and overlay documentation).
- **UNKNOWN (callee).** Failure return, arguments, MPR/SP/IRQ effects, PC target, error path.
- **BLOCKED.** No executable callee is available; reference-JSR execution is not permitted; runtime MMIO
  interception (#173) is unresolved.

Single next safe step: keep the stub and run only host contract regression. Any measurement waits for an
executable callee plus interception, and an Owner/gate decision on reference JSR.

Dependencies: executable callee; reference-JSR permission; runtime interception; CD hardware model; resolution of
the non-return vs return question.

## Cross-cutting facts

- `spec/reference_jsr_gate.json` records only slot 1 (`BLOCKED`). Every other slot has no record and fails closed;
  the published count is reference JSR permitted 0/81.
- All 81 rows of `spec/dev_implementations.json` are `NOT_READY`; `NOT_READY` is the approval axis, not an
  implementation-existence axis. Owner-approved DEV_CALLABLE is 0.
- No slot in this inventory has been promoted to ABI VERIFIED, DEV_CALLABLE, or release eligibility.

## Ranked recommendation

| Rank | Target | Next executable milestone | Why this rank | Permission | Main risk |
| --- | --- | --- | --- | --- | --- |
| 1 | `$4A` | Consolidate the published interface (#1188 differential, #1208 read trace) observations; check #1214 before any new probe work; add new probe capability only for a genuinely unmeasured gap | The only blocker with genuine entry/return data and an experimental body; first stop on both observed CUEs | Synthetic: none. Genuine media: Owner | Reuse merged probe work; do not duplicate write-breakpoint/read-trace probes |
| 2 | `$25` | Reuse merged B1 scaffold evidence; define a G1 functional contract only with public register/input evidence | Non-destructive, next stop on CUE[0]; B1 already exists | Owner for further experimental wiring | A scaffold can be mistaken for an implementation |
| 3 | `$1C` | Re-scope residual #866 on the existing mock/judge | Destructive slot; the mock/judge is already merged and is the only safe executable work | None | Mock PASS proves only self-consistency |
| 4 | `$29` | No implementation; decide the VBlank/IRQ architecture first | Blocked on architecture and not reached in R56 | Owner architecture decision | Polling would consume IRQ events |
| 5 | `$05` | No implementation; obtain an executable callee/interception first | No caller, no callee, non-returning hypothesis | Reference JSR + #173 | Wrong control transfer |

**Recommended next target: `$4A` (rank 1).** If genuine-observation permission or probe work is unavailable,
the fallback is `$25` G1 (rank 2), which is synthetic and self-contained.

## Non-duplication cross-check

- **Supervisor live-state check at integration (origin/main `4c169997`, 2026-12-11):**
  - #1188 (now MERGED): `$4A` differential genuine-path contract observation - rank-1 `$4A` work must coordinate with
    it and must not rebuild its probe extension.
  - #1200 OPEN PR: `$29` EX_VSYNC pre-development contract package - rank-4 `$29` work must not duplicate it.
  - #1197 OPEN PR: `$34` EX_DMAMOD pre-development contract package - outside this inventory.
  - #1192 OPEN Issue: multibank-experimental bank0 capacity at the `$E800` floor - capacity dependency.
  - #844 OPEN Issue: G5 P1 CR shadow / PUBLIC loader BUF overlap + marker validity - upstream of any CR-family claim.
  - #1193 OPEN DRAFT PR: `$30/$31/$33` display family - not part of this inventory after #1198.
  - #1208 (now MERGED): fail-closed genuine read trace - reuse its validity machinery; do not repeat a read probe.
  - #1214 (current/in-flight): coordinate before any new probe run.
  No document read here duplicates those scopes; reference them instead of repeating their work.
- **In-tree related work that is already published and should be referenced rather than repeated:** #824
  (`$4A` experimental body), #803 (`$4A` SIMULATED diagnostic), #1017 (`$4A` synthetic observation gate), #1132
  (BIOS-internal TABLE caller scope), #1149 (executed-return event), #1068 (targeted-call scope), #802 (G5
  commercial observation parent), #1103 (branch basis of the `$29` contract document).

## Contradictions

- `$4A`: the genuine return sample is constant (A=`$68`, X=`$83`, P=`$00`) across calls with varying entry state,
  while the experimental body deliberately returns entry state. These are different evidence classes; the constant
  genuine sample must not be read as proof that preservation is the genuine contract. Carry sensitivity also
  differed between CUE[0] (forcing C=0 changed the continuation to `$05`) and CUE[1] (no change observed).
- `$1C`: HuCC caller comments expect `{OK, NOT_FOUND, NOT_FORMATTED}`, while the HuC direct library can produce
  `{1, 3, 4, $FF}`. Neither is genuine BIOS evidence; the genuine return set is UNKNOWN.
- `$25`: System Card 2.x and 3.0 share one body address, but address equality does not imply behavioral equality.
- `$05`: the HuC and HuCC `cd_execoverlay` implementations disagree on error return; both are SDK functions, not `CD_EXEC`.
- `$29`: none found.

## Missing evidence

- No genuine ABI for any of the five slots; no independent (non-emulator) confirmation.
- `$4A`: memory/BRAM effects, error set, input domain, IRQ at return, transient MPR, timing.
- `$1C`: matching rule, erased range, fragmentation, checksum, MMIO, work-RAM effects, return set, atomicity, reentrancy.
- `$25`: target VDC register(s), input encoding, shadow ownership, timing, flags, errors.
- `$29`: wait semantics, IRQ interaction, inputs/outputs, preserved registers, return mechanism, errors.
- `$05`: arguments, return vs non-return, MPR/SP/IRQ effects, PC target, error path.
- Nothing here establishes real-title compatibility or `G5_OBSERVED`.

## Sources

- Kept: `docs/84-4a-contract.md` - `$4A` contract research, provenance and experimental scope.
- Kept: `docs/research/4A-genuine-natural-path-observation.md` - genuine `$4A` entry/return interface observation.
- Kept: `docs/genuine-api-observation-r2.md` - R2/R3 permanent probe and `$4A` entry/return state.
- Kept: `docs/38-bm-delete-contract.md` - `$1C` contract ledger and mock plan.
- Kept: `docs/47-ex-scrmod-contract.md` - `$25` contract research, policy comparison and test plan.
- Kept: `docs/51-ex-vsync-contract.md` - `$29` contract research.
- Kept: `docs/cd-exec-contract-ledger.md` - `$05` caller-side ledger and BLOCKED state.
- Kept: `docs/genuine-blackbox-r56-natural-table-scope-20261209.md` - bounded INCONCLUSIVE reach result.
- Kept: `docs/g5-commercial-reobservation-2026-11-18.md`, `docs/g5-evidence-2026-11-18.md` - sanitized G5 call-state records.
- Kept: `docs/status.md`, `docs/api-inventory.md`, `spec/dev_implementations.json`, `spec/reference_jsr_gate.json`, `src/ex_memopen.s`.
- Deprioritized: #1188/#1200/#1197/#1192/#844 - not reachable in this pass; not used.
- Rejected: `./rom/` and commercial media - not accessed by instruction for this task.
- Rejected: Hu-Go, KickC and HuC library sources cited by the ledgers - license PENDING/UNKNOWN, so their content is not used as evidence.
- Deprioritized: `docs/cd-base-abi-ledger.md` - consulted for method only; it is not evidence for any slot in this inventory.

## Next steps

1. Re-verify the live state of #1188/#1200/#1197/#1192/#844/#1208/#1214 before starting any ranked item.
2. For rank 1 (`$4A`), reuse #1188/#1208 probe work and coordinate with #1214 before adding any new probe capability;
   otherwise do rank 2 (`$25` G1).
3. Do not implement `$29` or `$05` until the architecture and callee prerequisites are approved.
4. Keep every genuine ABI claim `BLOCKED_ABI` until independent evidence exists.
