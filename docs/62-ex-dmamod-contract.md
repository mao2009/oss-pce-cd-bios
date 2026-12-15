# $34 EX_DMAMOD DEV contract (Issue #62)

Status: **DEV ONLY. PROJECT_SPEC_ONLY. Genuine System Card ABI UNVERIFIED / HYPOTHESIS.**
**NOT a compatible System Card BIOS. NOT genuine ABI. NOT DEV_CALLABLE.
`release_eligible: false`.**
Reference JSR 0/81, genuine ABI VERIFIED 0/81 (unchanged by this document).
No reference BIOS code was read, disassembled, executed, or copied.
No game-disc bytes, titles, paths, hashes, sector contents, audio, or saves
appear here. `./rom/` was not accessed in any form for this task
(no existence check, listing, or read).

Branch basis: `00b497db` (origin/main at task start, PR #1011 lineage). This document grounds
the project-own slot `$34` routine. Current DEV implementation lives at
`src/bank2/slot_34_bank2.s` and is wired in the **multibank-experimental**
profile via `src/trampoline/multibank_dispatcher_34.s` (map: slot $34 -> bank 2,
MPR6, body $C000). It is **not** wired in the normal single-bank DEV ROM
(OVERRIDES capacity). It changes no gate, grants no verification, and closes no issue by itself.
Placement options and post-capacity verification are in
`docs/62-ex-dmamod-placement.md`.

## 1. Purpose and scope

Issue #62 tracks candidate System Card 3.0 API **EX_DMAMOD** / slot `$34` /
candidate jump-table entry `$E09C`, for VDC DMA-mode control and mirror-RAM
update. Genuine status stays **HYPOTHESIS** (name/slot/entry), **UNKNOWN**
(arguments, returns, clobbered state, timing, errors).

This document defines a **minimal DEV-only subset** small enough to be
reviewable and safe on the pinned Geargrafx core:

- **DO:** accept a DMA-mode byte in A restricted to `$00`/`$01` (bit 0 =
  DMA-request mode intent; every reserved bit must be zero); publish the
  accepted byte to the BIOS mirror cell `$2243` (MPR1 work RAM); perform the
  minimal mode-set VDC write (ST0 select register 15 / DCR, ST1 := mode);
  report `C=0`; preserve A/X/Y/MPRs and I/D/T.
- **DENY (explicit):** any mode byte `>= $02` (reserved modes, SATB-auto
  variants, DSI/DSR signaling, transfer widths, sync/async and wait
  semantics are all unknowable) is rejected with `C=1` and **zero** I/O or
  RAM side effects. Multi-byte sequences, VBlank waits, DMA-start handshakes,
  VRAM/SATB/VCE access, and every behavior beyond the single ST0+ST1 pair
  plus the `$2243` mirror store are out of contract.

Rationale for the subset: the only public functional hint (S1) names VDC
register #15 and mirror `$2243` with no value domain, no flags, no timing,
and no error contract. A one-byte `ST1 := A&$01` write with fail-closed
`CMP #$02 / BCS reject` implements exactly the hinted shape and refuses
everything the hint does not cover. If the genuine behavior is wider, the
wider part stays unimplemented by design.

## 2. References and provenance

All external items are REFERENCE_ONLY / PENDING unless stated otherwise.
No file or fragment from them enters the firmware. Only fact citations.

| ID | Source | What it establishes about $34 | Disposition |
|----|--------|-------------------------------|-------------|
| S1 | Zeograd System Card notes, `https://www.zeograd.com/download/pce_bios.html` (System Card 3.0 scope; fact citation only, no page reproduced) | `EX_DMAMOD, Function #$34` one-liner: sets VDC register #15 and updates work RAM `$2243` (as already cited in-tree by `docs/63-ex-sprdma-contract.md` and `src/ex_sprdma.s`) | REFERENCE_ONLY, PENDING. Target hint only (register number + mirror address); zero call contract: no inputs, outputs, flags, timing, or value domain |
| S2 | In-repo ledger `spec/api_contracts.json` slot 52 (`EX_DMAMOD`, candidate entry `0xE09C`, mapping HYPOTHESIS from `huc:include/hucc/pcengine.inc`, all contract fields UNKNOWN) | Name/slot/entry hypothesis; every behavioral field UNKNOWN | Project record, unchanged. `$E09C = $E000+3*$34` is layout arithmetic, not ABI proof |
| S3 | Pinned Geargrafx (`tools/dependencies.json`, test-only): `src/huc6270.h` + VDC notes as summarized in `docs/64-ex-satclr-contract.md` S5a (R0F DCR block-transfer control; R00-R13 register map) | Hardware map AS IMPLEMENTED by the pinned core: register 15 (`$0F`) is the DMA/DCR control register | REFERENCE_ONLY. Hardware location only — NOT `$34` BIOS behavior. No code copied |
| S4 | In-tree DEV precedents: `src/overrides/slot_2E.s` (CR-family shadow + MPR0/`SEI`/absolute window + `C=0/C=1` convention + stack accounting), `src/overrides/slot_3A.s` (MAWR window, `CPX`/`BCS` fail-closed reject), `src/overrides/slot_23.s` (single-register VDC program) | Reusable discipline only (window shape, result convention, RAM-diff scoping), NEVER `$34` proof | PROJECT_SPEC_ONLY |
| S5 | Competing-user audit (this tree): no override selects VDC register 15; no linked code reads or writes `$2243` in any segment (`$2243` appears only in the `src/ex_sprdma.s` comment, which is experimental-only and never linked into the normal DEV ROM per `spec/c3_static_contracts.json`) | `$2243` is free for this routine's exclusive mirror ownership in the normal DEV ROM; no in-tree writer can desync it except a caller bypassing this contract | PROJECT_SPEC_ONLY. Direct VDC-port writes by a caller bypassing this routine desync the mirror (caller discipline, same class as the `$2E` shadow) |

Gate: S1/S3 PENDING/REFERENCE_ONLY; S2 project record; S4/S5
PROJECT_SPEC_ONLY. Genuine ABI stays UNVERIFIED/HYPOTHESIS.

## 3. DEV ABI contract table

| # | Item | Genuine `$34` | DEV `$34` (this contract) | Disposition |
|---|------|---------------|---------------------------|-------------|
| 1 | Name/slot/entry | `EX_DMAMOD` / `$34` / `$E09C` candidate | same labels as slot address only | S1/S2 HYPOTHESIS. Layout fact, not ABI proof |
| 2 | Input A | UNKNOWN | DMA-mode byte, legal `$00`/`$01` only (bit 0). Bits 7-1 reserved, must be zero | S1 gives no value domain; `$00`/`$01` is the smallest domain covering an off/on mode bit. Everything else DENY |
| 3 | Inputs X/Y | UNKNOWN | not read, never written | Minimal scope; no register contract claimed |
| 4 | OK path (`A <= $01`) | UNKNOWN | mirror `$2243 := A`; VDC AR := 15, DCR-low := A (ST0+ST1 only; high byte never touched, no ST2 write); `C=0`; A/X/Y preserved; caller I/D/T/N/V/Z restored by the body's entry PHP / exit PLP. On the multibank-experimental public entry the dispatcher (R2-01) also merges body result C into the saved caller P. The entry PHP precedes the range CMP, so the CMP's N/Z are never propagated. MPR0 restored; MPR6/MPR7 restored by dispatcher. | S1 hint shape only. `C=0/C=1` follows S4 sibling convention, never genuine proof. R2-01: carry preserved at public entry. |
| 5 | Reject path (`A >= $02`) | UNKNOWN | `C=1`; no VDC access; `$2243` unchanged. Body-only reject saves/restores caller P (one PHP/PLP pair; PLP precedes SEC), so caller N/Z/V/I/D/T are restored and C is the result. Public multibank-experimental dispatcher still performs its transient stack saves and MPR6 switch/restore even on reject (allowed transient footprint per dispatcher contract); caller-observable SP/MPR0/MPR6/MPR7/A/X/Y are restored. Public caller N/Z/V/I/D/T restored from caller P; C=result (SEC). | Fail-closed. Reserved modes stay unimplemented. R2-01: body vs public effects separated. |
| 6 | VDC side effects | UNKNOWN | AR left at 15 (documented, cf. `$3A` leaves AR=0 and `$2E` leaves AR=5). DCR-low = accepted mode from the next horizontal display period onward (same effectiveness wording as `$2E`) | Only ST0+ST1. No VRAM/SATB/VCE/status claim |
| 7 | Mirror `$2243` | S1 names `$2243` as updated; direction/owner/timing UNKNOWN genuine | DEV-owned mirror: written on ok path only, published before the ST1 write; never read back (plain write, no RMW, so no init marker is needed — unlike the `$2E` shadow) | S5: exclusive in-tree owner. Caller must not write VDC DCR or `$2243` outside this routine while relying on the mirror |
| 8 | MPR precondition | UNKNOWN | MPR1 must map work RAM (`$F8`) at call time; the routine never remaps MPR1. MPR0 is windowed to `$FF` under `SEI` and restored (S4 discipline) | Caller precondition, harness-checked, never probed in-body |
| 9 | Stack / public entry precondition | UNKNOWN | Multibank-experimental public entry is `api_slot_34` in bank0 OVERRIDES (dispatcher `src/trampoline/multibank_dispatcher_34.s` via `far_call.inc`); dispatcher adds 6 bytes overhead before JSR to bank2 body. Dispatcher-entry precondition: `S >= $0A` at dispatcher entry (after caller JSR), i.e. caller SP >= `$0C` before JSR to public entry. Body precondition: `S >= $04` at body entry. Max body transient pushes 4 (`PHP/PHY/PHA/PHA-MPR0`); JSR pushes 2 bytes, so caller SP before JSR must be >= `$06` for body-only entry and >= `$0C` for public dispatcher entry. Balanced before RTS. **Out of contract:** if the precondition is not satisfied, behavior is undefined and not guaranteed to fail closed (dispatcher/body may corrupt stack memory); callers must satisfy the precondition. | R1-04: precondition/undefined out-of-contract behavior made explicit; laneB-proved bounds (dispatcher 0x0A/body 0x04). |
| 10 | IRQ/NMI/timing | UNKNOWN | IRQs masked across the MPR0 window by design (SEI in body). NMI assumed absent for `$34` only ("PCE has no NMI source in use") -- this is `$34`'s own DEV design assumption, not a general or `$44` contract. Kept separate: the pinned Geargrafx core has no NMI execution path (`NOT_APPLICABLE` as a path, not a safety proof); real-hardware NMI is UNKNOWN. No VBlank wait (timing not constrained). Validated public-API domain (Geargrafx synthetic): T=0, I=1 only; T=1/IRQ reentrancy unverified. | Design contract stated; validated domain narrower than contract. NMI absence for `$34` is not evidence for any other API. |
| 11 | Flags (public entry) | UNKNOWN | C is result: ok `C=0`, reject `C=1`. I/D/T/N/V/Z restored to caller values by the body's exit PLP on both paths; on the multibank-experimental public entry the dispatcher PLP also restores caller P (R2-01 merges body C into saved caller P bit 0). A/X/Y preserved. T=1 entry and IRQ reentrancy across MPR6 switch window remain UNVERIFIED (#1024). | R2-01 public flag contract. Body and public entry now agree on N/Z restoration. |
| 12 | Errors beyond range | UNKNOWN | none defined. Range is the only check; every other misuse class is out of contract, not reported | No public error codes exist to report |

## 4. Body budget and static-shape contract

Linked body target `<= 41` bytes (sibling class: `$23`/`$2E`/`$3A` shapes,
plus one byte for caller-P restore on the reject exit). The algorithm is one
source, `src/ex_dmamod_body.inc` (41 bytes), included by
`src/bank2/slot_34_bank2.s` (multibank-experimental body) and by the linked
direct normal-DEV body `src/overrides/slot_34.s` (option C, linked after
#1233; see `docs/62-ex-dmamod-placement.md`). It is
41 bytes: `PHP` saves caller P first, `CMP/BCS` validate (window
stays one straight-line run), `SEI/PHY/PHA/TMA/PHA/LDA/TAM`, `LDA #$0F` +
`STA a:$0000`, `PLA/TAY/PLA`, `STA $2243` + `STA a:$0002`, `PHA/TYA/TAM/PLA/PLY/PLP/CLC/RTS`,
`PLP/SEC/RTS` reject. Saving P before the range `CMP` is what keeps caller
N/Z on the direct path (there is no dispatcher PLP behind it, #1236 R1).
`PHY` follows `SEI` and `PLY` precedes `PLP` (`PLY` sets N/Z,
same discipline as `$3A`). Static checks in `tests/host/test_062_ex_dmamod_dev.py`
pin the exact instruction sequence, the absolute (`a:`) VDC forms (zero-page
form would hit `$20xx`), the absence of any ST2/high-byte write, MPR0
save/restore pairing, the single shared algorithm (no divergent copy), and
the no-reference-code header markers
(DEV ONLY / PROJECT_SPEC_ONLY / UNVERIFIED).

## 5. Acceptance

- Host model + source-static tests GREEN (`tests/host/test_062_ex_dmamod_dev.py`).
- Full `python3 -m unittest discover -s tests/host` GREEN.
- `python3 tools/build_rom.py --mode debug` exit 0; OVERRIDES end/slack recorded.
- Genuine ABI stays UNVERIFIED/HYPOTHESIS; `release_eligible: false` untouched;
  no reference JSR; no `./rom/` involvement; no commercial-media claim.
