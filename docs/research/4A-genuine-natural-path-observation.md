# $4A (KEY_BIOS / EX_MEMOPEN): genuine System Card natural-execution observation

Status: observation record only. This document does not implement, verify, or
promote any API. It is not a compatibility claim and does not change any gate.

- Date (UTC): 2026-12-11
- Base: `origin/main` `3588f93c6f57e22017c62a7109c231a3f7592f55`
- Pinned core: Geargrafx `b49ae82a012eade566d72e9d61c9d95a5caa4da3`
  (`tools/dependencies.json` pin; debugger build linked locally)
- Inputs: a genuine System Card image and three local commercial disc classes
  ("media A/B/C" by the harness's sorted CUE index), supplied privately under
  `./rom/`-equivalent local storage and used **read-only**. No title, path,
  hash, sector content, audio, save, or BIOS byte appears here.
- Harness reused unchanged: `tests/integration/geargrafx_api_entry.py` +
  `geargrafx_api_entry_probe.cpp` (single-step, observation-only), with the
  probe's existing `OSS_PCE_PROBE_RUN_PULSE` (RUN key through the core Input
  API) and `OSS_PCE_PROBE_WATCH_SLOT=74` options. No BIOS patch, no injected
  JSR, no memory/register write.
- Safety invariants unchanged: reference BIOS JSR 0/81, genuine ABI VERIFIED
  0/81, DEV_CALLABLE false, `release_eligible=false`, G5_OBSERVED=false.

Evidence classes used below: **OBSERVED** (measured in this run),
**INFERRED** (a reading of observed data that is not itself measured),
**UNKNOWN** (not observable with this harness), **STATIC** (existing
documented/static reasoning, not re-measured here).

## 1. Method

The existing API-entry probe loads the genuine System Card image through the
pinned core's `LoadBiosFromBuffer(..., syscard=true)`, mounts one local disc
read-only through `LoadMedia(cue)`, single-steps the HuC6280, and records every
control transfer from the WRAM payload caller range (`$3000-$DFFF`) into the
BIOS. TABLE membership is aligned `$E000-$E0F2` in 3-byte entries; slot `$4A`
is entry `$E0DE`. The run executes cold, then `ResetMedia(true)`, then warm.
RUN is pulsed periodically through the core Input API because the genuine
System Card waits for it before starting the disc. The commercial output path
is local-only and structural (no RAM dumps); the probe's `RETURN` record is
emitted only under the slot filter and was captured with a local-only driver
that reuses `run_probe` unchanged.

Halt labels: the genuine BIOS has no project labels, so the probe's halt
symbols were given sentinel addresses. Consequently the runs below end on the
instruction budget, not on a confirmed halt; "budget" is not reported as a
halt or as an infinite loop.

Commands (private media root shown as `<media-root>`; output paths are
local-only):

```
make dev-rom
OSS_PCE_ALLOW_ROM_DIR=1 OSS_PCE_PROBE_RUN_PULSE=periodic \
  python3 tests/integration/geargrafx_api_entry.py --commercial \
    --rom-dir <media-root> --commercial-index 0 \
    --commercial-rom <media-root>/<system-card-image> \
    --commercial-labels <local-labels> \
    --commercial-output <private-output>/laneA-out-0.json --max-apicalls 64
# same invocation with OSS_PCE_PROBE_WATCH_SLOT=74 for RETURN records
```

Budget was the harness's fixed 80,000,000 single-steps per cycle.

## 2. Observed facts

### 2.1 $4A is reached through the natural boot path

**OBSERVED**, media A (cold and warm identical):

| # | caller PC | entry PC | slot | call kind | SP before/after | stack check |
|---|---|---|---|---|---|---|
| 1 | `$301D` | `$E0DE` | `$4A` | JSR (delta 2) | `$FF`/`$FD` | MATCH |
| 2 | `$4012` | `$E0DE` | `$4A` | JSR (delta 2) | `$FF`/`$FD` | MATCH |
| 3 | `$5439` | `$E0DE` | `$4A` | JSR (delta 2) | `$F7`/`$F5` | MATCH |
| 4 | `$56DD` | `$E0DE` | `$4A` | JSR (delta 2) | `$F7`/`$F5` | MATCH |

The first two calls happen early (steps ~1.97M and ~3.30M) with the initial
IPL mapping (MPR2-6 = `80`-`84`); the later two at steps ~9.13M and ~22.2M
with a different mapping (MPR2/6 = `82`, MPR3-5 = `6D`-`6F`). No direct call,
no JSR into `$4A`'s bank body, and no BIOS modification was used: these are
ordinary table JSRs from WRAM code that the genuine BIOS dispatched.

Media B: one call, caller `$4879`, entry `$E0DE`, JSR, SP `$FB`/`$F9`, MATCH.
Media C: **zero** `$4A` entries in 80M steps, with
`detector_valid_over_full_range=true` and `table_complete=true` (a valid
zero-in-this-budget observation, not a claim that media C never calls `$4A`).

Cold and warm runs produced the same call sites, entry states, return states
and counts for every media.

### 2.2 Entry state

**OBSERVED** (caller registers sampled at entry; MPR is the entry mapping):

| media/call | A | X | Y | P | MPR0-7 | IDR/IRR |
|---|---|---|---|---|---|---|
| A/1 | `$BD` | `$FF` | `$FF` | `$81` | `FF F8 80 81 82 83 84 00` | 0/0 |
| A/2 | `$00` | `$FF` | `$FF` | `$03` | `FF F8 80 81 82 83 84 00` | 0/0 |
| A/3 | `$00` | `$15` | `$FF` | `$03` | `FF F8 82 6D 6E 6F 82 00` | 0/0 |
| A/4 | `$FF` | `$0F` | `$FF` | `$81` | `FF F8 82 6D 6E 6F 82 00` | 0/0 |
| B/1 | `$00` | `$03` | `$00` | `$03` | `FF F8 80 81 82 83 84 00` | 0/0 |

- MPR1 is `$F8` (WRAM stack page) at every observed entry; MPR0 is `$FF`;
  MPR7 is `$00`. This matches the documented general discipline (STATIC).
- Entry A/X/Y/P are **not** constant: five calls show four distinct A values,
  three X values, two Y values and two P values. No fixed input convention is
  established by these observations.
- IDR/IRR are 0 at entry (no pending/active interrupt-request bits visible
  in this sample).
- VDC snapshot at entry (non-invasive state reads only; captured by the
  local-only `run_probe` driver with `vdc_snapshot=True`, which has no CLI
  flag): AR 2 or 5; CR `$88` on the first call of A and B and `$08` afterwards;
  RCR 0; SR 0.

### 2.3 Return state

**OBSERVED** (`RETURN` records; `ret_kind=correlated`, `ret_delta=1`,
i.e. RTS resumed at caller+3):

| media/call | ret PC | A | X | Y | P | SP | MPR0-7 |
|---|---|---|---|---|---|---|---|
| A/1 | `$3020` | `$68` | `$83` | `$FF` | `$00` | `$FF` | unchanged |
| A/2 | `$4015` | `$68` | `$83` | `$FF` | `$00` | `$FF` | unchanged |
| A/3 | `$543C` | `$68` | `$83` | `$FF` | `$00` | `$F7` | unchanged |
| A/4 | `$56E0` | `$68` | `$83` | `$FF` | `$00` | `$F7` | unchanged |
| B/1 | `$487C` | `$68` | `$83` | `$00` | `$00` | `$FB` | unchanged |

- Every observed call returns (5/5); no halt, no non-return, no stack
  anomaly, no watch resync in these records.
- SP is restored exactly (delta 2 JSR push popped).
- The MPR snapshot at return equals the entry snapshot (all 5 calls). No MPR
  change is OBSERVED across the call boundary; transient remapping inside the
  body is not observable this way (UNKNOWN).
- Return A=`$68`, X=`$83`, P=`$00` in all 5 calls, while entry values differed.
  P=`$00` means Carry, Zero, Negative, Overflow, Decimal and IRQ-disable all
  read 0 at return on these paths (entry P had Carry set in all 5 samples).
- Return Y equals entry Y in all 5 calls. That is consistent with Y being
  preserved, but preservation is **INFERRED**, not proven (no call with a
  mid-body Y change was observed).

### 2.4 What the call does / stop point

- **OBSERVED**: the RETURN record is correlated with the caller JSR (SP
  restored, return PC = caller+3, MPR unchanged). **INFERRED**: an RTS
  executed (the probe correlates the stack only; it reads no instruction).
  **UNKNOWN**: IRQ state at return (IDR/IRR are not recorded at return).
- **UNKNOWN**: RAM reads/writes, BRAM/extended-RAM access, side effects on
  work RAM variables, and the meaning of A=`$68`/X=`$83`/P=0. The commercial
  probe deliberately emits no RAM dumps, so no memory-effect claim is made.
  "MEMOPEN" remains a name-only hint (STATIC), not an observed behavior.
- **OBSERVED stop point**: all three media runs stop on the instruction
  budget (`reason=budget`, `halt_confirmed=false`), not at `$4A`. Media A:
  ~133,000 WRAM-to-BIOS transfers per cycle (~1,500 TABLE), final PC in the
  WRAM payload range (CPU executing WRAM code at the budget stop). Media B: ~292,800 transfers
  (~5,071 TABLE). Media C: ~38,900 transfers (~23,143 TABLE). The runs are
  therefore not "stopped before `$4A`" for A/B; for C the budget ended before
  any `$4A` call.

## 3. Unknowns and limits

- No RAM/BRAM write observation; no operand or side-effect identification.
- Return values are from 5 calls on 2 media; generalization to arbitrary
  inputs is UNKNOWN. In particular, the fixed A/X/P at return could be
  path-dependent rather than a contract.
- Transient MPR changes inside the body, IRQ behavior during the call, and
  timing are not observed.
- Media C's zero is budget-scoped only.
- Geargrafx observations are not proof of physical hardware behavior.
- The probe's halt symbols were sentinels, so no halt classification is
  available for the genuine BIOS.

## 4. Unblock conditions

- An observation-only probe with in-core write breakpoints (no RAM dump at the
  commercial boundary) to identify memory touched by `$4A`.
- A return-state matrix that varies A/X/Y/P at the same call site to separate
  fixed outputs from path-dependent ones.
- A longer or media-specific budget for media C before concluding anything
  about `$4A` reach.
- Independent hardware or a documented contract before any ABI claim; the
  existing `$4A` implementation scope (`src/ex_memopen.s`) is unchanged and
  remains DEV_EXPERIMENTAL, not genuine.

## 5. Effect on gates

None. This is an observation record: reference JSR 0/81, genuine ABI VERIFIED
0/81, DEV_CALLABLE false, `release_eligible=false`, G5_OBSERVED=false.
