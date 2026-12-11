# EX_DMAMOD `$34` pre-development contract note (Issue #62)

Status: **DEV-only / PROJECT_SPEC_ONLY. Reference ABI UNKNOWN. NOT a compatible
System Card BIOS. NOT genuine ABI. NOT DEV_CALLABLE. `release_eligible=false`.**
Reference JSR 0/81 and genuine ABI VERIFIED 0/81 are unchanged by this note.
No reference BIOS was executed, disassembled, or copied. No commercial media
was accessed. `./rom/` was not touched (no existence check, listing, or read).

This note is the pre-development package for the selected next-API candidate.
It adds no implementation, changes no ledger, no source, no gate, and no ROM
bytes. Its artifacts are this note, `tests/fixtures/ex_dmamod_contract.json`,
and `tests/host/test_62_ex_dmamod_predev.py`.

## 1. Candidate selection

| Candidate | Existing documented contract | Public hardware facts | Selection |
|-----------|------------------------------|-----------------------|-----------|
| `$34` EX_DMAMOD (#62) | **Complete project-own DEV contract**: input domain `$00/$01`, ok/reject split, VDC target, mirror cell, flags, MPR precondition, stack bounds (`docs/62-ex-dmamod-contract.md`) | VDC register #15 = DCR (pinned core); `$2243` BIOS work-RAM cell named by public notes | **SELECTED** |
| `$36` EX_SATCLR (#64) | Genuine ABI UNKNOWN in every behavioral field; B1-analogous preservation scaffold only | Strong SATB/DMA register map, but no BIOS→register link | Not selected |
| `$25` EX_SCRMOD (#47) | Genuine ABI UNKNOWN in every behavioral field; B1 preservation scaffold only | CR mask/stale-buffer facts only | Not selected |
| `$24` EX_DOTMOD (#46) | Genuine ABI UNKNOWN in every behavioral field; B1-analogous scaffold only | VCE/VDC register map, no BIOS link | Not selected |

Why `$34`: the task requires tests that are *meaningful* (they must fail when
the contract is violated). A test can only be falsifiable against a contract
that states expected outcomes. `$34` is the only candidate whose contract
states inputs, outputs, side effects, flags, preconditions and bounds; the
other three state UNKNOWN for every behavioral field, so their tests could
only restate UNKNOWN. `$2243` and VDC register #15 are also public facts,
whereas the other candidates have no public BIOS-contract link at all.

Because the DEV contract is complete **and** an implementation already exists
(`src/bank2/slot_34_bank2.s`, wired only in the multibank-experimental
profile), this package adds **no new implementation**. Extending `$34` into
the normal DEV ROM would be a capacity/placement decision (Issue #1020), not
a pre-development step, and is out of scope here.

## 2. Confirmed public hardware facts

These are hardware-level facts only. None of them states what the reference
System Card `$34` routine does.

| Fact | Ground |
|------|--------|
| VDC has a selected-register latch (`AR`) at ST0 `$0000`; data port low byte ST1 `$0002`, high byte ST2 `$0003` | Pinned Geargrafx `huc6270.h` (test dependency, `tools/dependencies.json`) |
| VDC register #15 (`$0F`) is the DMA/DCR control register, read/written through the data port pair | Same pinned core register map |
| `$2243` is a BIOS work-RAM cell listed by public System Card notes (alongside `$20F3`, `$20F7`, `$2214/$2215`, `$2227-$2232`) | Zeograd System Card notes (fact citation only; address listing, no behavior) |
| The VDC data port is 16 bits: a low-byte write leaves the high byte unchanged | Pinned core data-port implementation |

These facts justify *where* a routine could write. They never justify that
`$34` writes there, in what order, or with what value.

## 3. Project-own DEV contract

The contract is normative in `docs/62-ex-dmamod-contract.md` §3. The
machine-readable form is `tests/fixtures/ex_dmamod_contract.json`. Summary:

- Input: A = DMA-mode byte; legal values `$00`/`$01` only (bit 0). X/Y are not
  inputs.
- Ok path (A ≤ `$01`): `$2243 := A`; VDC AR := 15; DCR low := A (ST0+ST1
  only, high byte never written); `C=0`; A/X/Y/P/MPRs preserved.
- Reject path (A ≥ `$02`): `C=1`; no VDC access; `$2243` unchanged; no pushes.
- Preconditions: MPR1 maps work RAM (`$F8`); caller SP ≥ `$06` before JSR.
- Window: MPR0 := `$FF` under `SEI`, restored before RTS.
- Bounds: body ≤ 40 bytes; at most 4 transient stack bytes.

This is a **project-own** contract. It is not evidence about the reference
System Card, and the `C=0/C=1` convention follows in-tree DEV siblings
(`$2E`/`$3A`), not a public ABI source.

## 4. UNKNOWN reference ABI

Never guessed, never implemented from the name:

- U1. Genuine input registers and value domain (A/X/Y), and whether reserved
  bits are rejected or ignored.
- U2. Genuine outputs: return registers, work-RAM writes, error codes.
- U3. Genuine flags (Carry/Zero/etc.) and preserved/clobbered set.
- U4. Genuine VDC effects: which registers, which values, and when effective.
- U5. Genuine `$2243` direction: read, write, or untouched; ownership.
- U6. Genuine MPR preconditions and stack discipline.
- U7. Genuine timing, VBlank/DMA-wait, IRQ behavior.
- U8. Generation differences (bodies move per generation; single-behavior
  assumption forbidden).

The name `EX_DMAMOD` and the public one-liner ("sets VDC register #15 and
updates work RAM `$2243`") are HYPOTHESIS pointers only. They do not define a
value domain, flags, timing, or an error contract.

## 5. Verification of this package

`tests/host/test_62_ex_dmamod_predev.py` is fixture-driven and judges the
implementation against the contract above, not against one exact source
text. It also proves its own falsifiability: each contract-violating mutant
(wrong boundary, wrong mirror address, ST2 write, wrong VDC register, missing
`CLC`, dropped MPR0 restore, reordered mirror/ST1 stores, dropped Y restore,
deleted or retargeted reject branch, over-deep stack, unbalanced return path,
wrong MPR0 window value, broken MPR0 restore, IRQ enabled before `SEI`) must be
rejected by the checker. A checker that accepts a mutant fails the suite. The
stack cap is not hard-coded: the per-path maximum depth is walked from the
instruction sequence and every return path must balance to zero.

Not covered here: real-core execution of `$34` (already exists in
`tests/integration/test_multibank_ex_dmamod_carry.py` and is not repeated).
Genuine ABI stays UNVERIFIED/HYPOTHESIS.
