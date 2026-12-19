# R2: genuine System Card API observation (passive, external state only)

Status: **observation record only. No implementation, no compatibility claim.**
`release_eligible=false`, `dev_callable=false`, genuine ABI VERIFIED 0/81,
reference-JSR permitted 0/81 (unchanged). This document contains no BIOS bytes,
no disc content, no media identity, no private path and no hash.

## 1. Purpose and permitted inputs

R1 could not observe the genuine BIOS: the emulated CPU stayed in a BIOS loop and
never called the API table. R2 identifies why and records the first entry/return
states of three APIs.

- Genuine System Card image: Owner-provided local input, used read-only.
- Commercial media A/B/C: Owner-provided local inputs, used read-only.
- Emulator: pinned Geargrafx revision (`tools/dependencies.json`). Emulator
  observations are not proof of physical-hardware behaviour.

Nothing was written to the disc images. No BIOS code was disassembled,
extracted or reused.

## 2. Method

Passive observation only: the existing API-entry single-step probe watches
control transfers from guest code into the BIOS table at `$E000 + slot*3` and
records structural register state. No active JSR into the reference BIOS, no
patch of the BIOS, no RAM write, no interrupt injection. Active reference-JSR
execution stays fail-closed (`spec/reference_jsr_gate.json`).

Two local-only, opt-in probe extensions were used for this observation (not
committed): periodic injection of the RUN key through the core input API, and a
per-slot record filter with return-state capture. The shipped probe already
reports entry state; it does not report return registers.

## 3. Cause of the R1 stall: RUN input

Same media, same 20,000,000-instruction budget, cold and warm, genuine BIOS:

| RUN injection | TABLE calls (cold / warm) | non-TABLE calls (cold / warm) |
| --- | --- | --- |
| none | 0 / 0 | 702 / 702 |
| one pulse (press at 100k, release at 200k) | 8039 / 8027 | 889 / 889 |
| periodic pulses (100k on, 200k off, every 1M) | 5088 / 5088 | 549 / 549 |

The TABLE-call counter is a full-range aggregate computed before the per-record
cap, so it is not affected by record truncation.

Conclusion (OBSERVED): without RUN input the genuine BIOS never reaches the game
API path; a single RUN pulse is sufficient to enter it. This is not a completed
boot: every run ended at the instruction budget with `halt_confirmed=false`.

## 4. Entry and return states (OBSERVED)

SP is the CPU stack pointer; MPR was `[255,248,128,129,130,131,132,0]`
(`MPR1=$F8`, work RAM at `$2000-$3FFF`) at every entry and return recorded.
Cold and warm runs are identical for every per-slot record; two independent
runs with different RUN schedules produced identical per-slot records.

| API | entry A/X/Y/P/SP | return A/X/Y/P/SP | calls |
| --- | --- | --- | --- |
| `$02` CD_BASE | `2/$FF/$FF/$01/255` | `$BD/$FF/$FF/$81/255` | 1 |
| `$1D` BM_FILES | `$FF/3/0/$81/249` | `1/$FF/1/$01/249` | 1 |
| `$1D` BM_FILES | `$48/$FF/0/$00/248` | `1/$FF/1/$01/248` | 1 |
| `$4A` EX_MEMOPEN | `0/3/0/$03/251` | `$68/$83/0/$00/251` | 1 |

TABLE calls observed in total: 5088 per cycle in the periodic run. The three
APIs above are the ones this record was filtered to; the aggregate includes
many other slots.

## 5. Classification

- OBSERVED: RUN input dependency; the entry/return register values above;
  MPR1=`$F8`; balanced stack (JSR delta 2); cold/warm equality per record.
- INFERRED: none promoted. The return values are consistent across two
  different `$1D` input pairs, but that does not establish that `$1D` ignores
  its inputs.
- UNKNOWN: the meaning of every input/output byte; the input domain; the effect
  of backup-memory content; the error set; memory and hardware side effects;
  whether the return flag changes are contractual or incidental.
- BLOCKED: active input variation (reference-JSR gate), contract promotion
  (no Owner-approved observation permit integrated), implementation.

## 6. Probe and harness limitations found

1. The probe treats every caller below `$E000` as payload, so BIOS code mapped
   at `$C000-$DFFF` is recorded as a caller. PR #1132 (merged) added an opt-in
   BIOS-internal TABLE caller scope.
2. The shipped stack check compares the stacked return address with
   `caller_pc + 2`, while the observed resumption was at `caller_pc + 3`.

   R3 correction: the stacked address R is what the caller's JSR pushed
   (`caller_pc + 2`), and `RTS` itself adds 1, so the resumption is
   `R + 1 = caller_pc + 3`. The shipped MATCH check (`ret == caller_pc + 2`) is
   therefore correct, and `caller_pc + 3` is not a probe defect. R3 measured
   `ret_delta=1` for all four recorded calls: that is the normal, unmodified
   `RTS` case and is not evidence that a service rewrote the stacked value. A
   return record reports the actual delta and classifies any delta other
   than 1 as an anomaly instead of assuming a convention.
3. The shipped probe records no return registers. The return states above come
   from the local-only extension.
4. The APICALL record window is capped at 64 per cycle; a per-slot filter is
   needed to study one API.

## 7. Next steps

- Add opt-in RUN injection and a per-slot return record to the existing probe
  under an Issue/PR (reuse #1068 / #1132 scope where possible) so the evidence
  is reproducible without local patches.
- Record the observations in #39 (`$1D`), #84 (`$4A`) and #11 (`$02`), and route
  the observation-permit questions in #1016 / #1019 to the Owner.
- Only after a contract review: consider an implementation. The observed return
  states are too narrow for a full ABI contract, and the genuine BIOS does not
  preserve P on return (e.g. `$1D` returns with I=0), which an implementation
  would have to handle explicitly.

## 8. R3 re-verification with the permanent probe

R3 made the two local extensions permanent as opt-in environment controls of
the existing probe (default unset = historical behavior): `RUN_PULSE`
(`none`/`once`/`periodic`) and `WATCH_SLOT` (0..80, enables the per-slot filter
and the RETURN record). Aggregates stay full-range and independent of both.
Unknown values are refused with exit 2.

Same inputs, same pinned core, cold and warm, 4M-20M instruction budget:

| API | entry A/X/Y/P/SP | return A/X/Y/P/SP | ret_delta | R vs R2 |
| --- | --- | --- | --- | --- |
| `$02` | `2/FF/FF/01/255` | `BD/FF/FF/81/255` | 1 | identical |
| `$1D` (call 1) | `FF/3/0/81/249` | `1/FF/1/01/249` | 1 | identical |
| `$1D` (call 2) | `48/FF/0/00/248` | `1/FF/1/01/248` | 1 | identical |
| `$4A` | `0/3/0/03/251` | `68/83/0/00/251` | 1 | identical |

- MPR unchanged at every entry and return (MPR1=`$F8`).
- Negative control: `RUN_PULSE=none` gives 0 TABLE calls and no `$1D` record;
  the CPU stays in the BIOS wait area (`pc` around `$C9xx`).
- Counting units in this section: 3 media observations x 2 cycles = 6 probe
  runs; 8 target API call records (4 cold + 4 warm); 4 unique input classes
  (`$1D` has 2); every class reproduced in both cycles; APIs with a fully
  confirmed contract: 0.

Contract surveys (read-only, no emulator) classify all three as
PARTIALLY_OBSERVED: one input class (two for `$1D`), no input-sensitivity data,
no measured memory/MMIO effects, and no backup-memory subsystem for `$1D`.
No implementation was attempted: the reference-JSR gate stays 81/81
fail-closed, `$4A`'s limited observation permit (#1016) is not integrated, and
`$1D` has no implementation contract: `spec/dev_implementations.json` records
slot 29 as `NOT_READY` with `abi_contract.status: UNKNOWN` (the `BLOCKED_ABI`
term is a schema enum in `spec/blackbox_contracts.json`, not this file's state). Genuine ABI
VERIFIED stays 0/81; `release_eligible` stays false.

### R4.2 return-classification tightening

`NORMAL` now requires an executed RTS (opcode `$60`) in addition to the SP/PC
match; PC/SP agreement without an RTS is counted as `watch_unknown` and
discarded, never reported as normal. Frames are discarded on 8-bit SP wrap, on
any MPR1 change (even if it is restored later), and all remaining frames are
discarded when one correlation is lost. After this change the records above
were reproduced: 2 correlated `$1D` candidates per cycle, 0 anomaly, 0 resync,
0 unknown, 0 unmatched, 0 dropped. `RETURN` is a stack correlation record, not
proof of the genuine ABI.

### R4.3 correction: RETURN is a stack-correlation candidate, not a confirmed return

The R4.2 statement that `NORMAL` requires an executed RTS is withdrawn. It was
implemented by reading the instruction at the current PC with `Memory::Read`,
which is not a side-effect-free observation interface (hardware-bank reads and
memory hooks), and the value was read *before* execution, so it was never proof
of a retired instruction.

Now: the probe does not read any instruction for the watch. A `RETURN` is
emitted only as a stack-correlation candidate with `ret_kind="correlated"`
(delta 1) or `"anomaly"` (delta 0/2/3), with the existing SP, MPR1, resync,
age-bound and nesting checks unchanged. A candidate is useful for hypothesis
forming and further contract research, but it is not a confirmed normal return
and is never a genuine-ABI observation. Proving an executed return needs a
side-effect-free execution event, which is tracked in #1149.

## 9. Re-observation with persisted RETURN records (2026-12-19)

Status: observation record update only. No gate change: reference JSR 0/81,
genuine ABI VERIFIED 0/81, DEV_CALLABLE false, `release_eligible=false`.

- Base: `origin/main` `6a542321e3578d0470bd4d8401697d17eed75890`.
- Inputs: the same Owner-provided genuine System Card image and commercial
  media A/B/C (sorted CUE index 0/1/2), read-only. No title, path, hash or
  sector content is recorded.
- Method: `geargrafx_api_entry.py` commercial mode, pinned Geargrafx, periodic
  RUN pulse, 80,000,000 single-steps per cold/warm cycle, `max_apicalls=64`,
  `OSS_PCE_PROBE_WATCH_SLOT` = 2 / 29 / 74 (one slot per run). The saved
  evidence now keeps RETURN/POSCTL/READADDR records; previously they were
  parsed and discarded. Host tests cover the projection.
- Every recorded call is a validated JSR (SP delta 2, `stack_check=MATCH`,
  MPR1=`$F8`). Cold and warm records are identical. A RETURN is a
  stack-correlation candidate, not a confirmed executed return (R4.3).

### 9.1 Entry classes (OBSERVED, per call)

| API | Media | Entry A/X/Y/P/SP |
| --- | --- | --- |
| `$02` | A | `02/FF/FF/01/255` |
| `$02` | B | `01/83/00/00/251`, `02/40/00/01/251` |
| `$02` | C | `01/00/01/00/251`, `02/40/01/01/251` |
| `$1D` | C | `FF/03/00/81/249`, `48/FF/00/00/248` |
| `$4A` | A | `BD/FF/FF/81/255`, `00/FF/FF/03/255`, `00/15/FF/03/247`, `FF/0F/FF/81/247` |
| `$4A` | B | `00/03/00/03/251` |

Media A/B/C had 0 `$1D` calls for A/B and 0 `$4A` calls for C within the
80M-step budget; that is a bounded observation, not proof of non-use.

### 9.2 Return candidates (OBSERVED, correlated only)

| API | Media | Return-candidate A/X/Y/P/SP | Calls |
| --- | --- | --- | --- |
| `$02` | A | `BD/FF/FF/81/255` | 1 |
| `$1D` | C | `01/FF/01/01/249` and `01/FF/01/01/248` | 2 |
| `$4A` | A | `68/83/FF/00/SP restored` | 4 |

For `$4A` media A, four distinct entry classes produced the same candidate in
this run, but the earlier record (§4) observed `Y=0` on a different call set:
dependence on entry state, call site or budget remains UNKNOWN. `$1D` produced
the same candidate for two different entry classes, consistent with §4; that
does not establish input independence.

### 9.3 Classification

- OBSERVED: the entry classes and return candidates above, cold/warm equality,
  MPR1 preservation, stack balance.
- NOT ESTABLISHED: executed returns, the meaning of any A/X/Y/P value, input
  sensitivity, error conditions, RAM/MMIO side effects, or any ABI promotion.
- Limits: one emulator, game-driven inputs only, 80M-step budget with
  `reason=budget` and `halt_confirmed=false`, no active input variation.
