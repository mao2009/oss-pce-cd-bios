# $4A (KEY_BIOS / EX_MEMOPEN): contract-identification attempt and data-address limits

Status: observation record only. This document does not implement, verify, or
promote any API. It is not a compatibility claim and does not change any gate.
ABI remains UNVERIFIED, DEV_CALLABLE is false, `release_eligible=false`.

- Date (UTC): 2026-12-12
- Base: `origin/main` `904e6448f2c461da2eca6ec225e1ee9d58af510a`
- Pinned core: Geargrafx `b49ae82a012eade566d72e9d61c9d95a5caa4da3`
  (`tools/dependencies.json` pin; debugger build linked locally)
- Inputs: one genuine System Card image and one local commercial disc class
  ("media A" by the harness's sorted CUE index), supplied privately and used
  **read-only**. No title, path, hash, sector content, audio, save, BIOS byte
  or memory value appears here.
- Relation to prior work: reuses
  `docs/research/4A-genuine-natural-path-observation.md` and
  `docs/research/4A-genuine-natural-path-differential.md`. Read-trace work in
  open PR #1208 is cited as a limit, not modified.
- Safety invariants unchanged: reference BIOS JSR 0/81, genuine ABI VERIFIED
  0/81, DEV_CALLABLE false, `release_eligible=false`, G5_OBSERVED=false.

Evidence classes: **OBSERVED** (measured in this run), **INFERRED** (a reading
of observed data), **UNKNOWN** (not observable with this method), **STATIC**
(existing documented/API reasoning, not re-measured).

Correlation vocabulary is reused: the observer establishes a **correlated
continuation candidate** (stacked return address, SP and PC structurally
consistent with a JSR/RTS pair); it does not prove that an RTS executed.

## 1. Question and method

The open question is what `$4A` computes, not merely what it returns in one
condition. Two sub-questions were addressed:

1. Can the contract be identified by varying conditions passively?
2. Can the **data address** of an access be determined at this core interface?

The genuine System Card is loaded through `LoadBiosFromBuffer(..., syscard=true)`,
one local disc is mounted read-only, and the HuC6280 is single-stepped. TABLE
entry `$4A` is `$E0DE`. RUN is pulsed through the core Input API. No BIOS patch,
no direct `$E0DE` call, no injected JSR and no guest register/RAM write is used.

The only harness change is a backward-compatible opt-in in
`tests/integration/geargrafx_api_entry_probe.cpp`:
`OSS_PCE_PROBE_READ_ADDR=none|stack_ret_lo|stack_ret_hi|stack_ret_both`
(default `none`). For a validated JSR frame it arms WRAM read breakpoints on
the low/high byte of the return slot (`$0100 + (SP_after+1/+2)`), counts hit
instructions, disarms at the correlated continuation candidate, and emits
`read_addr_mode`, `read_addr_hits` and `read_addr_valid` on the RETURN record.
Only counts and booleans are emitted; no memory value is read into output.
A refused arming or a failed disarm makes `read_addr_valid=false` (fail
closed, never "no reads").

## 2. Conditions actually run

All runs: media A, one probe process per mode, `max_apicalls=8`, watch slot
`$4A`, `OSS_PCE_PROBE_RUN_PULSE=periodic`, 3,000,000 single-steps per cold/warm
cycle (enough to reach the first natural call site at step ~1.96M).

| # | Read-address mode | $4A calls | Return values | `read_addr_hits` | `read_addr_valid` |
|---|---|---|---|---|---|
| M1 | `none` | 2 (cold+warm) | A=`$68` X=`$83` P=`$00` | not emitted | not applicable |
| M2 | `stack_ret_lo` | 2 | A=`$68` X=`$83` P=`$00` | 0 | true |
| M3 | `stack_ret_hi` | 2 | A=`$68` X=`$83` P=`$00` | 0 | true |
| M4 | `stack_ret_both` | 2 | A=`$68` X=`$83` P=`$00` | 0 | true |

All calls: caller `$301D`, entry `$E0DE`, `stack_check=MATCH`, return PC
`$3020`, `ret_delta=1`, `ret_kind=correlated`, MPR snapshot unchanged,
`sp_before=$FF`, `sp_after=$FD`, SP restored to `$FF` at the candidate. This
re-observes the prior first-call-site values in a shorter budget; it is not a
new contract field.

## 3. Data-address determination: what the core exposes

**STATIC (pinned-core API):** the memory-breakpoint interface calls
`CheckMemoryBreakpoints(type, address, read)` with the actual accessed address,
but stores only the *opcode* address of the reading instruction
(`SetBreakpointHitAddress(m_prev_opcode_address)`), and the public getter
`GetBreakpointHitAddress` returns that stored value. The data address is
discarded inside the core. PR #1208 observed the same limitation. Therefore:

- Exact data address of an access: **UNKNOWN** at this interface.
- The only determinable question is membership: "was address X (or range
  [A,B]) read?" by arming exactly that address/range. This requires one run per
  candidate address and, critically, a **positive control** proving the armed
  hook can fire.

**OBSERVED (this run):** arming the two return-slot bytes produced no hit in
either byte (M2-M4), cold and warm. **This is not evidence that the bytes were
unread**, because these runs had no positive control for the single-address
hook. The zero is consistent with two different explanations that cannot be
separated here:

- the return slot is not read (e.g. the return path does not use the stacked
  word as a data read), or
- the single-address arming did not take effect in this configuration.

`read_addr_valid=true` only means "no arming/disarming failure and no
ambiguity"; it does not prove a hit was possible. Under the evidence rules of
PR #1208, a trace without a fired positive control is INVALID, never
"no reads". The same rule is applied here: M2-M4 are **INCONCLUSIVE**.

## 4. Contract table (delta from prior records)

| Field | Status | This run |
|---|---|---|
| Caller/entry/return correlation | OBSERVED | same as prior first call site (`$301D` → `$E0DE` → `$3020`), cold/warm identical |
| Candidate A/X/P | OBSERVED, not ABI | `$68`/`$83`/`$00` again; still not promoted |
| Entry A/X/Y/P | OBSERVED, not a convention | unchanged from prior record |
| Data address of reads | UNKNOWN | core API reports opcode address only |
| Return-slot read membership | INCONCLUSIVE | 0 hits with no positive control (M2-M4) |
| Success/failure/error path | UNKNOWN | no error path reached or identifiable passively |
| Semantics of `$68`/`$83` | UNKNOWN | no new identifying evidence |

No observed constant is promoted to ABI.

## 5. Effect on the `$02 → $33 → $4A` stub halt

No gate change and no boot-path change. This run contributes a measurement
constraint, not a contract field: before any read-membership claim can be used
to identify what `$4A` consults, the single-address hook needs a positive
control (a known-read address that fires), and exact data addresses remain
unavailable at this core interface. Clearing the stub halt still requires
either a validated membership method or an interface that exposes data
addresses; neither exists yet. ABI UNVERIFIED, DEV_CALLABLE false,
`release_eligible=false`.

## 6. Residual risks

- M2-M4 are inconclusive for lack of a positive control; they must not be read
  as "the return slot is not read".
- Geargrafx observations are not proof of physical hardware behavior.
- Runs stopped on the instruction budget, not at a halt.
- The harness option observes WRAM addresses only; other regions are not
  covered by it.

## 7. Positive control and corrected membership result (2026-12-13)

Status: observation record update only. No gate change: ABI UNVERIFIED,
DEV_CALLABLE false, `release_eligible=false`. Reference BIOS JSR 0/81,
genuine ABI VERIFIED 0/81.

### 7.1 Why M2-M4 were invalid

A positive control was added to the same opt-in hook: after the correlated
continuation, the identical WRAM-read arming call is applied to the
continuation opcode address (`caller+3`, a WRAM address under the observed
MPR map), which the next instruction must fetch. A `POSCTL` record reports the
hit count and `pc_valid`.

The first run of that control produced **0 hits at an address that was
provably fetched** (the PC advanced past it), so the detector itself was
proven unable to fire. Cause (STATIC, pinned core): the debugger entry point
only checks memory breakpoints when the caller enables them
(`EnableBreakpoints(debug->stop_on_breakpoint, ...)`); the probe passed
`stop_on_breakpoint=false`. The hook was therefore inert in M1-M4, and the
earlier 0 counts were never a membership answer. They are **INVALID**,
superseding INCONCLUSIVE for M2-M4.

Fix (this record's probe change): `stop_on_breakpoint` is enabled exactly when
`OSS_PCE_PROBE_READ_ADDR` is not `none`; default-off behavior is unchanged.

### 7.2 Conditions re-run with a fired positive control

Same inputs and budget class as §2 (one genuine System Card image, media A,
`max_apicalls=8`, watch slot `$4A`, periodic RUN pulse, 3,000,000 single-steps
per cold/warm cycle, one process per mode).

| # | Read-address mode | Cycle | Return-slot hits | Positive control |
|---|---|---|---|---|
| P1 | `stack_ret_lo` | cold, warm | 1, 1 | fired (`pc_hits=1`, `pc_valid=true`) |
| P2 | `stack_ret_hi` | cold, warm | 1, 1 | fired (`pc_hits=1`, `pc_valid=true`) |
| P3 | `stack_ret_both` | cold, warm | 1, 1 | fired (`pc_hits=1`, `pc_valid=true`) |

Every call: caller `$301D`, entry `$E0DE`, correlated continuation
(`ret_delta=1`, SP restored), MPR unchanged.

### 7.3 What this establishes

- **OBSERVED:** both bytes of the validated JSR return slot are read during
  the `$4A` call (each armed alone produced a hit with the positive control
  fired). This is a membership answer for the two bytes, not a data-address
  measurement.
- **OBSERVED:** the in-run positive control fires for a fetched WRAM opcode
  address with the same hook/arming configuration, so a 0 target count in
  this configuration would now be a valid negative.
- **NOT established:** instruction identity. A hit is per reading
  instruction; the core records the *opcode* address of that instruction, not
  the data address it read. The return-slot membership is consistent with an
  RTS pop but does not prove that an RTS executed, and it does not identify
  which instruction performed the read.
- Region scope: the hook observes WRAM only. Stack-page membership is
  therefore separate from an all-regions question; zero page, CD-ROM RAM,
  card RAM, backup RAM and VRAM membership were **not** measured (UNKNOWN for
  this method; a region-specific arming run would be required).

### 7.4 Contract table delta

| Field | Status | This run |
|---|---|---|
| Return-slot read membership (both bytes) | OBSERVED | read (positive control fired in each single-byte mode) |
| Positive control for the hook | OBSERVED | fired at the continuation opcode fetch |
| Semantics of `$68`/`$83`/P=`$00` | UNKNOWN | unchanged; no input variation is possible without a direct JSR (DENY) |
| Success/failure/error conditions | UNKNOWN | no error path reached; return values still not identified |
| All-regions read membership | UNKNOWN | detector is WRAM-only in this run |

No observed constant is promoted to ABI.

### 7.5 Residual risks

- Geargrafx observations are not proof of physical hardware behavior.
- `stop_on_breakpoint=true` changes when a step returns (a hit ends the step).
  The step counts for the watched frame were unchanged in structure
  (correlated continuation still reached), but instruction-count comparisons
  against runs with breakpoints disabled are not valid.
- One hit per byte is a per-instruction count, not a count of reads.

## 8. Observer-correctness revision: POSCTL pairing and fail-closed validity

Status: observation record update only. No gate change: ABI UNVERIFIED,
DEV_CALLABLE false, `release_eligible=false`. Reference BIOS JSR 0/81,
genuine ABI VERIFIED 0/81.

### 8.1 Why §7 was not yet sufficient

§7.2 reported `read_addr_hits=1` per byte with a fired continuation-opcode
control. Under the acceptance conditions below, that report is
**NOT_REVALIDATED** (it was acquired at HEAD `37239b34`, schema
`read_addr_valid` finalized at RETURN time, no Python-side POSCTL pairing).
The continuation opcode fetch shares the WRAM breakpoint type with the stack
page, but it does not by itself prove the detector fires for the **target
stack address**; and `read_addr_valid` was emitted before the control
completed, so a RETURN could be read as valid even if its POSCTL never fired
or never arrived.

### 8.2 Preserved evidence table (acquired HEAD `37239b34`)

Conditions: one genuine System Card image, media A, `max_apicalls=8`, watch
slot `$4A`, `OSS_PCE_PROBE_RUN_PULSE=periodic`, 3,000,000 single-steps per
cold/warm cycle, one process per mode, `stop_on_breakpoint=true` (enabled by
the read-address option), schema without driver-side POSCTL pairing.
Nothing in this table is re-asserted; it is kept only with its acquisition
conditions.

| # | Mode | Cycle | Old `read_addr_hits` | Old control | Status now |
|---|---|---|---|---|---|
| P1 | `stack_ret_lo` | cold, warm | 1, 1 | `pc_hits=1` (continuation) | NOT_REVALIDATED |
| P2 | `stack_ret_hi` | cold, warm | 1, 1 | `pc_hits=1` (continuation) | NOT_REVALIDATED |
| P3 | `stack_ret_both` | cold, warm | 1, 1 | `pc_hits=1` (continuation) | NOT_REVALIDATED |

Return values A=`$68` X=`$83` P=`$00` remain OBSERVED, not ABI. They are not
re-interpreted here.

### 8.2.1 Validity determination

- Return-slot read membership under the current acceptance conditions:
  **UNKNOWN** (the preserved hits are not evidence until re-acquired and
  paired; a zero hit would also be UNKNOWN, never "unread").
- Continuation-opcode hook liveness: OBSERVED in §7, but it is not a
  target-address control.
- Target-address positive control: **not established in-run**. The detector
  was validated only for a fetched WRAM code address. The planned control is
  a synthetic fixture (`JSR` to a returning slot, whose authored `RTS` reads
  the exact armed return-slot bytes); it has not been executed in this lane.

### 8.3 Corrected observer contract (this HEAD)

- `RETURN` emits `read_addr_mode`, `read_addr_hits`,
  `read_addr_structural_valid`, `read_addr_pc` (`pending`/`unavailable`) and
  `read_addr_stop_on_breakpoint`. It never emits a final validity.
- `POSCTL` is the only finalizer: `cycle`, `step`, `seq`, `pc_addr`,
  `pc_hits`, `target_hits`, `pc_valid`, `read_addr_valid`,
  `stop_on_breakpoint`, `state` (`ok`/`no_control`/`discarded`/`unterminated`).
- The Python driver parses `POSCTL` and pairs records strictly per
  `(cycle, seq)`: duplicate, orphan, unterminated or malformed records are
  refused (fail closed). Final validity additionally requires the control to
  have fired, breakpoints to have been enabled, the structural result to be
  non-ambiguous, `state=ok`, and a clean cycle cleanup
  (`read_addr_discarded=0`, `read_addr_cleanup_failed=0` in that cycle's RUN).
- Arming rollback, target disarm, control disarm and cycle cleanup removals
  are all checked; a failed removal keeps the frame armed for cleanup and
  invalidates the cycle. Nested live frames mark each other ambiguous.
- A hit count is a per-reading-instruction count, not a count of reads; with
  both bytes armed one `RTS` reads both but counts once.

### 8.4 BLOCKED_ABI fields

| Field | Status | Reason |
|---|---|---|
| Meaning of returned A/X/P (`$68`/`$83`/`$00`) | BLOCKED_ABI | no input variation without a direct JSR (DENY); no public contract source |
| Success/failure/error conditions of `$4A` | BLOCKED_ABI | no error path reached or identifiable passively |
| `$4A` input registers / direction | BLOCKED_ABI | not observable without a reference JSR (denied) |

### 8.5 Remaining items

1. Re-acquire the §8.2 runs under the §8.3 schema and report paired
   `RETURN`/`POSCTL` results.
2. Execute the synthetic target-address control fixture (returning slot,
   authored `RTS`) in a real-core environment and record it before any
   membership claim.
3. If the target control cannot fire, keep membership UNKNOWN and do not
   repeat the same observation.
