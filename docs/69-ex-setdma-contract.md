# EX_SETDMA ($3B) DEV-only project contract — Issue #69

Status: **PROJECT_SPEC_ONLY**. The genuine System Card EX_SETDMA ABI
(slot `$3B`, candidate entry `$E0B1`) is **UNVERIFIED / HYPOTHESIS**.
This ROM is **DEV ONLY** (`release_eligible: false`). This document and
the accompanying routine are **not** a compatible System Card BIOS and
make **no** genuine-ABI claim.

Provenance (no reference BIOS code used; `./rom/` never accessed in any
form — not listed, not read):
- Name/slot/candidate-entry (`EX_SETDMA` / `$3B` / `$E0B1`) are taken as
  HYPOTHESIS from Issue #69. The Zeograd one-liner table and the Stum
  generation table named there were **not** re-fetched or copied for this
  task; no input/output register convention is sourced from them. Any
  future fetch that contradicts the choice below re-opens this contract.
- Hardware *locations* only (NOT BIOS behavior): in-tree project record
  `docs/63-ex-sprdma-contract.md` S5a (pinned-Geargrafx hardware map as
  implemented by the core): VDC registers `$0F` DCR (block-transfer
  control), `$10` SOUR (source), `$11` DESR (destination), `$12` LENR
  (length), `$13` DVSSR (VRAM–SATB source); ST0 (`$0000`) selects the
  register, ST1 (`$0002`) = data low, ST2 (`$0003`) = data high.
- Discipline reused: `src/overrides/slot_3A.s` (EX_SETWRT, Issue #68) —
  SEI-guarded short port sequence, absolute (`a:`) port access so ca65
  never emits the zero-page form (zero page is `$2000`, not `$0000`),
  `X < $80` VRAM range rule, `C=0` ok / `C=1` reject convention,
  caller-register preservation, AR-left-at documented per API.
- Caller-owns-environment precedent: `src/overrides/slot_2E.s`
  (MPR1=`$F8` work-RAM precondition) and EX_RND state. Caller-owned
  untouched state (LENR high byte below) follows the slot_2E shadow
  honesty pattern: what the routine does not write, the caller owns.

## 1. Investigation (source/dest/length inputs)

Issue #69 asks for the VDC DMA source/destination/length setup inputs.
Findings for this DEV subset:

- No verified genuine input mapping (registers/flags/RAM/MPR/stack)
  exists anywhere in-tree; the genuine contract stays UNKNOWN.
- The project-own subset programs **one** register pair: the DMA
  **destination** (DESR, VDC `$11`) as a 16-bit VRAM word address from
  `A` (low) / `X` (high), with the SETWRT range rule (`X < $80`).
- **Source** (SOUR `$10`), **length** (LENR `$12`), **control**
  (DCR `$0F`), and **SATB source** (DVSSR `$13`) are explicitly
  DENIED below — not programmed, not started, not waited on. This
  routine configures a destination address only; it never configures
  or starts a transfer. Rationale: the OVERRIDES ceiling for this
  branch (`$E7D0`, §5) fits a single register-pair program (24 bytes);
  a source+dest+length program (≥30 bytes) does not fit, so length and
  source stay caller-owned future work, never silent behavior.

## 2. Contract (PROJECT_SPEC_ONLY)

- in: `A` = DESR bits 7-0, `X` = DESR bits 15-8. Valid range
  `$0000..$7FFF` (32K-word VRAM, same rule as EX_SETWRT). `Y` is not
  read (preserved, not an input).
- preconditions (caller-owned environment, out-of-contract if broken):
  MPR0 = `$FF` (VDC ports at `$0000-$0003`); caller SP ≥ `$04` (§4).
  The routine performs no TAM/TMA: MPRs are preserved by never
  touching them. MPR1 (stack page `$2100-$21FF`) is never remapped.
- ok (`X < $80`): VDC DESR = `X:A` (ST0=`$11`, ST1=low, ST2=high);
  AR left at `$11` (documented per-API convention: SETWRT leaves
  AR=0/MAWR, BGON leaves AR=5/CR). `C=0`. `A`, `X`, `Y`, MPRs
  preserved. Flags: `N/Z` = post-`CPX` values (restored by PLP, same
  convention as EX_SETWRT); `V` = caller `V` (CPX does not change V);
  `D/I/T` preserved (PLP restore; SEI/CLI never disturb them
  beyond the window).
- reject (`X >= $80`): `C=1`, no I/O access, nothing modified
  (`A`, `X`, `Y` unchanged; 0 pushes inside the routine).
- No VDC read of any kind (no VRR/VWR/CR/SR read); no VRAM, work-RAM,
  joypad, CD, ADPCM, BURAM, or VCE access. No VBlank wait; no DMA
  start/wait/completion semantic of any kind.

## 3. Explicit DENY (out of scope, not silent)

1. SOUR (`$10`): never selected, never written. No source address
   semantic is claimed.
2. LENR (`$12`, low and high): never selected, never written. The
   effective length register keeps its caller-owned value; the caller
   must not assume any length was programmed.
3. DCR (`$0F`): never touched. **No transfer is started, enabled,
   or waited for.** Any DMA-trigger reading of this routine is wrong.
4. DVSSR (`$13`) / SATB path: never touched.
5. MAWR/MARR/VRR/VWR/CR/RCR/BXR/BYR and all other VDC registers:
   never touched (AR is left at `$11`, nothing else).
6. VRAM contents: written only as the DESR *address latch* side
   effect of ST1/ST2 (the probe-relevant fact); VRAM data is not
   traced, so no claim is made about VRAM contents.
7. VDC data-port reads: none. The routine never depends on a
   read-modify-write of any VDC register.
8. Work RAM / zero page / stack page outside the call's own
   transient pushes: never written (see §4).
9. Callers with MPR0 != `$FF`: out of contract. The port stores
   would land on the wrong page (RAM/ROM), silently. The harness
   establishes MPR0=`$FF` before JSR.
10. `X >= $80`: rejected, `C=1`, byte-identical no-touch reject.
11. `Y`: not an input; its value is irrelevant and preserved.
12. Genuine ABI conformance, timing, VBlank alignment, transfer
    completion, and commercial-disc behavior: all UNVERIFIED /
    out of scope. Real-core observation: final endpoints only
    (`tests/integration/geargrafx_dev_setdma.py`): AR/DESR expected;
    R0/R5/R6/R15 observed; MARR/R1, SOUR/LENR/DVSSR unobserved. Endpoint
    invariance is NOT proof of no I/O access and says nothing about
    transient writes or DMA transfer. Work RAM is compared outside
    exactly `$2100-$21FF` (stack), `$2200-$2203` (output store) and
    `$2300-$2301` (MPR mark). `real_core_evidence` in the ledger stays
    empty; the host model (`tests/host/test_069_ex_setdma_dev.py`) checks
    the contract only, not these bytes; NOT_READY until owner approval.

## 4. Stack

Normal path pushes at most 2 bytes simultaneously (`php`, `pha`;
caller `A` only — `X`/`Y` ride through in registers, MPR0 is never
remapped so no MPR0 save is needed). JSR return address: 2 bytes
below caller SP. Total max depth below caller SP = 2 + 2 = 4.
SP=`$04` is the contract lower bound (deepest write at `$2101`,
inside stack page `$2100-$21FF`). SP=`$03` or lower wraps SP and is
out of contract. Reject path: `bcs` branches immediately, 0 pushes
inside the routine, only JSR's 2 bytes.

## 5. Size budget (why dest-only)

Body = 24 bytes (`cpx/bcs` 4 + `php/sei/pha` 3 + `lda/sta` 5 +
`pla/sta/stx` 7 + `plp/clc/rts` 3 + `sec/rts` 2). Measured debug build
with this routine linked: OVERRIDES `$E238-$E7C7` (size `$590`); without
it `$E23D-$E7B4` (size `$578`): delta exactly +`$18`. `$E7C7` is within
the solo-end ceiling `$E7D0` (slack 9; slack `$39` to the `$E800` probe
overlay). The naive base-exclusive-`$E7B5`+`$18` = `$E7CD` prediction overshoots
by 5 bytes because FALLBACK shrinks by 5 when this stub becomes an override
(`$13D` -> `$138`; `src/bank0.cfg` places OVERRIDES immediately after
FALLBACK with no fixed start, so reclaimed stub space shifts OVERRIDES down).
Total size is the invariant: +24 bytes of ROM for this routine. A dest+length
program needs a second select plus a second save/restore (≥30 bytes → end
≥`$E7CD`, slack ≤3 to the ceiling), so it is deferred rather than squeezed:
the ceiling decision stays with the Owner.

## 6. Ledger / release

`spec/dev_implementations.json` id 59 (`EX_SETDMA`):
`abi_contract.status` = `PROJECT_SPEC_ONLY`,
`implementation.source` = `src/overrides/slot_3B.s`,
`host_evidence` = [`tests/host/test_069_ex_setdma_dev.py`],
`real_core_evidence` = [], `state` = `NOT_READY`, no approval.
`release_eligible` stays `false`. Reference JSR gate untouched (0).
