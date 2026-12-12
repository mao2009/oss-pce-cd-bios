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
