# EX_SETRED ($39) DEV-only project contract — Issue #67

Status: **PROJECT_SPEC_ONLY**. The genuine System Card EX_SETRED ABI
(slot `$39`, candidate entry `$E0AB`) is **UNVERIFIED / HYPOTHESIS**.
This ROM is **DEV ONLY** (`release_eligible: false`). This document and
the accompanying routine are **not** a compatible System Card BIOS and
make **no** genuine-ABI claim.

Provenance (no reference BIOS code used; `./rom/` never accessed in any
form — not listed, not read):
- Name/slot/candidate-entry (`EX_SETRED` / `$39` / `$E0AB`) are taken as
  HYPOTHESIS from Issue #67. The Zeograd one-liner table and the Stum
  generation table named there were **not** re-fetched or copied for this
  task; no input/output register convention is sourced from them. Any
  future fetch that contradicts the choice below re-opens this contract.
- Hardware *locations* only (NOT BIOS behavior): in-tree project record
  `docs/46-ex-dotmod-contract.md` (VDC map: R00 MAWR, R01 MARR, R02
  VRR/VWR, R05 CR; pinned-Geargrafx hardware map as implemented by the
  core) plus `docs/69-ex-setdma-contract.md` S5a (VDC registers `$0F` DCR,
  `$10` SOUR, `$11` DESR, `$12` LENR, `$13` DVSSR; ST0 (`$0000`) selects
  the register, ST1 (`$0002`) = data low, ST2 (`$0003`) = data high).
- R05/R06 distinction precedent: `docs/53-ex-rcroff-contract.md` §3 —
  CR is R05, RCR is R06; clearing CR bit 2 is NOT writing RCR R06; the
  two registers are distinct. This contract applies the same discipline:
  SETRED touches the VDC **read** path (MARR, R01) only and never the
  RCR register (R06) nor the CR register (R05).
- Discipline reused: `src/overrides/slot_3B.s` (EX_SETDMA, Issue #69) —
  SEI-guarded short port sequence, absolute (`a:`) port access so ca65
  never emits the zero-page form (zero page is `$2000`, not `$0000`),
  `X < $80` VRAM range rule, `C=0` ok / `C=1` reject convention,
  caller-register preservation, AR-left-at documented per API; and
  `src/overrides/slot_3A.s` (EX_SETWRT, Issue #68) — the write-path
  sibling (MAWR R00, AR left at 0). SETRED is the read-path mirror
  (MARR R01, AR left at 1), never the write path.
- Caller-owns-environment precedent: `src/overrides/slot_2E.s`
  (MPR1=`$F8` work-RAM precondition) and EX_RND state. Caller-owned
  untouched state follows the slot_2E shadow honesty pattern: what the
  routine does not write, the caller owns.

## 1. Investigation (read-address inputs)

Issue #67 asks for the VDC VRAM read-address setup inputs. Findings
for this DEV subset:

- No verified genuine input mapping (registers/flags/RAM/MPR/stack)
  exists anywhere in-tree; the genuine contract stays UNKNOWN.
- The project-own subset programs **one** register pair: the VDC
  **read** address latch (MARR, VDC `$01`) as a 16-bit VRAM word
  address from `A` (low) / `X` (high), with the SETWRT range rule
  (`X < $80`).
- **Write path** (MAWR `$00`), **transfer/data path** (VRR/VWR
  `$02`), **control** (CR `$05`, RCR `$06`, DCR `$0F`), **DMA**
  (SOUR `$10`, DESR `$11`, LENR `$12`, DVSSR `$13`) are explicitly
  DENIED below — never selected, never written. This routine latches
  a read address only; it never latches a write address, never reads
  or writes VRAM data, never configures or starts a transfer.
  Rationale: the OVERRIDES ceiling for this branch (`$E7D0`, §5)
  fits a single register-pair program (24 bytes); a read+write or
  read+control program (≥30 bytes with MPR save) does not fit, so
  everything beyond MARR stays caller-owned future work, never
  silent behavior.

## 2. Contract (PROJECT_SPEC_ONLY)

- in: `A` = MARR bits 7-0, `X` = MARR bits 15-8. Valid range
  `$0000..$7FFF` (32K-word VRAM, same rule as EX_SETWRT). `Y` is not
  read (preserved, not an input).
- preconditions (caller-owned environment, out-of-contract if broken):
  MPR0 = `$FF` (VDC ports at `$0000-$0003`); caller SP ≥ `$04` (§4).
  The routine performs no TAM/TMA: MPRs are preserved by never
  touching them. MPR1 (stack page `$2100-$21FF`) is never remapped.
- ok (`X < $80`): VDC MARR = `X:A` (ST0=`$01`, ST1=low, ST2=high);
  AR left at `$01` (documented per-API convention: SETWRT leaves
  AR=0/MAWR, BGON leaves AR=5/CR, SETDMA leaves AR=`$11`/DESR).
  `C=0`. `A`, `X`, `Y`, MPRs preserved. Flags: `N/Z` = post-`CPX`
  values (restored by PLP, same convention as EX_SETWRT); `V` =
  caller `V` (CPX does not change V); `D/I/T` preserved (PLP
  restore; SEI/CLI never disturb them beyond the window).
- reject (`X >= $80`): `C=1`, no I/O access, nothing modified
  (`A`, `X`, `Y` unchanged; 0 pushes inside the routine).
- No VDC read of any kind (no VRR/VWR/CR/SR read); no VRAM, work-RAM,
  joypad, CD, ADPCM, BURAM, or VCE access. No VBlank wait; no DMA
  start/wait/completion semantic of any kind.

## 3. Explicit DENY (out of scope, not silent)

1. MAWR (`$00`, write path): never selected, never written. This
   routine is the read-path mirror of EX_SETWRT; any write-latch
   reading of this routine is wrong. AR is left at `$01`, never `$00`.
2. VRR/VWR (`$02`, data path): never touched. No VRAM data is read
   or written by this routine (the ST1/ST2 latch side effect is the
   only probe-relevant fact; VRAM contents are not traced).
3. CR (`$05`): never touched. No IE-bit, display-gate, or shadow
   semantic is claimed.
4. RCR (`$06`): never touched. R05/R06 distinction (docs/53 §3):
   MARR (R01) ≠ CR (R05) ≠ RCR (R06). Setting the read latch is NOT
   programming the raster counter. Any RCR reading is wrong.
5. SOUR (`$10`), DESR (`$11`), LENR (`$12`), DCR (`$0F`), DVSSR
   (`$13`) / SATB path: never touched. **No transfer is started,
   enabled, or waited for.**
6. All other VDC registers: never touched (AR is left at `$01`,
   nothing else).
7. VRAM contents: written only as the MARR *address latch* side
   effect of ST1/ST2 (the probe-relevant fact); VRAM data is not
   traced, so no claim is made about VRAM contents.
8. VDC data-port reads: none. The routine never depends on a
   read-modify-write of any VDC register.
9. Work RAM / zero page / stack page outside the call's own
   transient pushes: never written (see §4).
10. Callers with MPR0 != `$FF`: out of contract. The port stores
    would land on the wrong page (RAM/ROM), silently. The harness
    establishes MPR0=`$FF` before JSR.
11. `X >= $80`: rejected, `C=1`, byte-identical no-touch reject.
12. `Y`: not an input; its value is irrelevant and preserved.
13. Genuine ABI conformance, timing, VBlank alignment, transfer
    completion, and commercial-disc behavior: all UNVERIFIED /
    out of scope. Real-core observation: none committed
    (`real_core_evidence: []`); the host model
    (`tests/host/test_067_ex_setred_dev.py`) checks the contract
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

## 5. Size budget (why MARR-only)

Body = 24 bytes (`cpx/bcs` 4 + `php/sei/pha` 3 + `lda/sta` 5 +
`pla/sta/stx` 7 + `plp/clc/rts` 3 + `sec/rts` 2). Measured debug build
with this routine linked: OVERRIDES `$E238-$E7C7` (size `$590`); without
it `$E23D-$E7B4` (size `$578`): delta exactly +`$18`. `$E7C7` is within
the solo-end ceiling `$E7D0` (slack 9; slack `$39` to the `$E800` probe
overlay). The naive base-exclusive-`$E7B5`+`$18` = `$E7CD` prediction overshoots
by 5 bytes because FALLBACK shrinks by 5 when this stub becomes an override
(`$13D` -> `$138`; `src/bank0.cfg` places OVERRIDES immediately after
FALLBACK with no fixed start, so reclaimed stub space shifts OVERRIDES down).
Total size is the invariant: +24 bytes of ROM for this routine. A MARR+MPR-save
variant (SETWRT shape, 40 bytes → end ≥`$E7D7`) does not fit the ceiling, so it
is deferred rather than squeezed: the ceiling decision stays with the Owner.

## 6. Ledger / release

`spec/dev_implementations.json` id 57 (`EX_SETRED`):
`abi_contract.status` = `PROJECT_SPEC_ONLY`,
`implementation.source` = `src/overrides/slot_39.s`,
`host_evidence` = [`tests/host/test_067_ex_setred_dev.py`],
`real_core_evidence` = [], `state` = `NOT_READY`, no approval.
`release_eligible` stays `false`. Reference JSR gate untouched (0).
