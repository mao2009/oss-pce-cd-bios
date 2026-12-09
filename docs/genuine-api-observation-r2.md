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
   at `$C000-$DFFF` is recorded as a caller. Open PR #1132 addresses an opt-in
   BIOS-internal TABLE caller scope.
2. The shipped stack check compares the stacked return address with
   `caller_pc + 2`, while the observed resumption was at `caller_pc + 3`; the
   check can therefore report MATCH while the recorded return PC convention is
   wrong.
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
