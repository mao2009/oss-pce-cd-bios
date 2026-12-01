# EX_SETRCR ($38) DEV-only project contract — Issue #66

Status: **PROJECT_SPEC_ONLY**. The genuine System Card EX_SETRCR ABI
(slot `$38`, candidate entry `$E0A8`) is **UNVERIFIED / HYPOTHESIS**.
This ROM is **DEV ONLY** (`release_eligible: false`). This document and
the accompanying routine are **not** a compatible System Card BIOS and
make **no** genuine-ABI claim.

Provenance (no reference BIOS code used; `./rom/` never accessed in any
form — not listed, not read):
- Name/slot/candidate-entry (`EX_SETRCR` / `$38` / `$E0A8`) are taken as
  HYPOTHESIS from Issue #66. The Zeograd one-liner table and the Stum
  generation table named there were **not** re-fetched or copied for this
  task; no input/output register convention is sourced from them. Any
  future fetch that contradicts the choice below re-opens this contract.
- Hardware *locations* only (NOT BIOS behavior): in-tree project record
  `docs/55-ex-irqoff-contract.md` S5a and `docs/53-ex-rcroff-contract.md`
  S5a (pinned-Geargrafx hardware map as implemented by the core):
  `REG_CR 0x05 / REG_RCR 0x06` — the control register (R05) and the raster
  counter register (R06) are distinct; ST0 (`$0000`) selects the register,
  ST1 (`$0002`) = data low, ST2 (`$0003`) = data high.
- Discipline reused: `src/overrides/slot_3A.s` (EX_SETWRT, Issue #68) and
  `src/overrides/slot_3B.s` (EX_SETDMA, Issue #69) — SEI-guarded short
  port sequence, absolute (`a:`) port access so ca65 never emits the
  zero-page form (zero page is `$2000`, not `$0000`), `X < $80`
  range rule, `C=0` ok / `C=1` reject convention, caller-register
  preservation, AR-left-at documented per API.
- Caller-owns-environment precedent: `src/overrides/slot_2E.s`
  (MPR1=`$F8` work-RAM precondition) and EX_RND state. Caller-owned
  untouched state follows the slot_2E shadow honesty pattern: what the
  routine does not write, the caller owns.

## 1. Investigation (A/X input candidates)

Issue #66 asks for the raster-counter-register setting A/X input
candidates to be verified.

Findings for this DEV subset:

- No verified genuine input mapping (registers/flags/RAM/MPR/stack)
  exists anywhere in-tree; the genuine contract stays UNKNOWN.
- The project-own subset programs **one** register pair: the raster
  counter (RCR, VDC `$06`) as a 16-bit value from `A` (low) / `X`
  (high), with the SETWRT range rule (`X < $80`). `Y` is not read.
- The genuine raster-compare domain (10-bit counter, `$0000..$03FF`
  on the hardware counter) is explicitly NOT enforced here: the
  routine latches `X:A` into the RCR low/high ports and makes no
  claim about how the core interprets latched bits ≥ 10 (DENY §3.5).
  Narrowing to `X < $04` would add a project-own restriction with no
  genuine grounding, so the family-uniform `X < $80` rule is kept and
  the upper-bits interpretation stays out of contract.

## 2. Contract (PROJECT_SPEC_ONLY)

- in: `A` = RCR bits 7-0, `X` = RCR bits 15-8. Valid range
  `$0000..$7FFF` (same rule as EX_SETWRT/EX_SETDMA). `Y` is not
  read (preserved, not an input).
- preconditions (caller-owned environment, out-of-contract if broken):
  MPR0 = `$FF` (VDC ports at `$0000-$0003`); caller SP ≥ `$04` (§4).
  The routine performs no TAM/TMA: MPRs are preserved by never
  touching them. MPR1 (stack page `$2100-$21FF`) is never remapped.
- ok (`X < $80`): VDC RCR = `X:A` (ST0=`$06`, ST1=low, ST2=high);
  AR left at `$06` (documented per-API convention: SETWRT leaves
  AR=0/MAWR, SETDMA leaves AR=$11/DESR, BGON leaves AR=5/CR). `C=0`.
  `A`, `X`, `Y`, MPRs preserved. Flags: `N/Z` = post-`CPX` values
  (restored by PLP, same convention as EX_SETWRT/EX_SETDMA);
  `V` = caller `V` (CPX does not change V); `D/I/T` preserved
  (PLP restore; SEI/CLI never disturb them beyond the window).
- reject (`X >= $80`): `C=1`, no I/O access, nothing modified
  (`A`, `X`, `Y` unchanged; 0 pushes inside the routine).
- No VDC read of any kind (no VRR/VWR/CR/SR read); no VRAM, work-RAM,
  joypad, CD, ADPCM, BURAM, or VCE access. No VBlank wait; no
  raster-compare/IRQ arming semantic of any kind.

## 3. Explicit DENY (out of scope, not silent)

1. CR (`$05`): never selected, never written. Programming `$05`
   would touch the control register (display/DMA/IRQ enables); that
   is exactly what this routine must not do. Any CR reading of this
   routine is wrong.
2. MAWR/MARR/VWR/VRR (`$00`/`$01`/`$02`): never selected, never
   written. No VRAM address latch is programmed.
3. DMA group DCR/SOUR/DESR/LENR/DVSSR (`$0F`/`$10`/`$11`/`$12`/
   `$13`): never selected, never written. No transfer is configured,
   started, or waited on.
4. BXR/BYR/MWR (`$07`/`$08`/`$09`), SATB, and all other VDC
   registers: never touched (AR is left at `$06`, nothing else).
5. Latched RCR bits ≥ 10: the ports receive the full `X:A` value;
   how the core interprets (masks/ignores) upper bits is hardware
   behavior, UNVERIFIED and out of contract. No raster-line claim.
6. Raster timing, VBlank alignment, scanline-IRQ arming/completion:
   none. This routine programs the counter latch only; it never
   waits for, and never claims, any raster event.
7. VDC data-port reads: none. The routine never depends on a
   read-modify-write of any VDC register.
8. Work RAM / zero page / stack page outside the call's own
   transient pushes: never written (see §4).
9. Callers with MPR0 != `$FF`: out of contract. The port stores
   would land on the wrong page (RAM/ROM), silently. The harness
   establishes MPR0=`$FF` before JSR.
10. `X >= $80`: rejected, `C=1`, byte-identical no-touch reject.
11. `Y`: not an input; its value is irrelevant and preserved.
12. Genuine ABI conformance, timing, VBlank/raster alignment, and
    commercial-disc behavior: all UNVERIFIED / out of scope. Real-core
    observation: none committed (`real_core_evidence: []`); the host
    model (`tests/host/test_066_ex_setrcr_dev.py`) checks the contract
    only, not these bytes; NOT_READY until owner approval.

## 4. Stack

Normal path pushes at most 2 bytes simultaneously (`php`, `pha`;
caller `A` only — `X`/`Y` ride through in registers, MPR0 is never
remapped so no MPR0 save is needed). JSR return address: 2 bytes
below caller SP. Total max depth below caller SP = 2 + 2 = 4.
SP=`$04` is the contract lower bound (deepest write at `$2101`,
inside stack page `$2100-$21FF`). SP=`$03` or lower wraps SP and is
out of contract. Reject path: `bcs` branches immediately, 0 pushes
inside the routine, only JSR's 2 bytes.

## 5. Size budget (why RCR-only)

Body = 24 bytes (`cpx/bcs` 4 + `php/sei/pha` 3 + `lda/sta` 5 +
`pla/sta/stx` 7 + `plp/clc/rts` 3 + `sec/rts` 2). Measured debug build
with this routine linked: OVERRIDES `$E238-$E7C7` (size `$590`); without
it `$E23D-$E7B4` (size `$578`): delta exactly +`$18`. `$E7C7` is within
the solo-end ceiling `$E7D0` (slack 9; slack `$39` to the `$E800` probe
overlay). The 5-byte gap versus a naive base+`$18` prediction is the FALLBACK
reclaim: one fewer stub when this slot becomes an override (bank0.cfg places
OVERRIDES immediately after FALLBACK, no fixed start).
Total size is the invariant: +24 bytes of ROM for this routine. A wider
program (e.g. a CR-shadowed read-modify-write pair, ≥30 bytes) does not
fit, so anything beyond the single register-pair program stays caller-owned
future work, never silent behavior: the ceiling decision stays with the Owner.

## 6. Ledger / release

`spec/dev_implementations.json` id 56 (`EX_SETRCR`):
`abi_contract.status` = `PROJECT_SPEC_ONLY`,
`implementation.source` = `src/overrides/slot_38.s`,
`host_evidence` = [`tests/host/test_066_ex_setrcr_dev.py`],
`real_core_evidence` = [], `state` = `NOT_READY`, no approval.
`release_eligible` stays `false`. Reference JSR gate untouched (0).
