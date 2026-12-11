# R52 Lane A: complete 81-API inventory table

Status: **RESEARCH ONLY. DEV ONLY. No System Card compatibility is implied.**
This document is a linked-artifact inventory of the normal DEV ROM at branch
`r52/api-table` (base `b672a989`; main `a6bf33e4` already merged). It is not an
ABI verification, not a promotion decision, and not evidence for the genuine
System Card behaviour of any slot. The ROM stays `abi: UNVERIFIED` and
`release_eligible: false`.

No reference BIOS code was read, disassembled, executed, or copied for this
table. No game-disc bytes, titles, paths, hashes, sector contents, audio, saves
or `./rom/` access of any form appear here. Every byte figure is an ld65
segment/object size or a manifest value from a build made in this lane; no size
was derived by counting source lines.

## 1. Target, toolchain and conditions

| Item | Value |
| --- | --- |
| Branch | `r52/api-table` |
| Base HEAD | `b672a989f4c3522c8a61ccb90c604acd7109aab2` (`docs(research): R51 bank0 re-measurement at a6bf33e4`) |
| Target main | `a6bf33e40bbc394ef1c3c51080bf88e97b081358` (`a6bf33e4`), already merged into the base |
| Toolchain | cc65 `71746c829e77f74c2b601a7d16821170c2610df3` (`ca65`/`ld65` V2.19 - Git `71746c829`), `TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000` |
| Python / platform | 3.12.3, Linux |
| Normal profile | `dev-multibank` via `spec/multibank_map_dev.json` (`python3 tools/build_rom.py --mode debug`) |
| Experimental profile | `multibank-experimental` via `spec/multibank_map.json` (`--profile multibank-experimental`) |
| Image | 262144 B = 32 x 8192 B; bank0 at MPR7 `$E000-$FFFF`, extra-bank bodies at MPR6 `$C000-$DFFF` |
| Normal build result | bank0 used **1970**/8192, free 6222, headroom_to_overlay **80** |
| Experimental build result | bank0 used **2050**/8192, free 6142, headroom_to_overlay **0** |

`make build` builds only the smoke fixture; the BIOS image measurements come
from `tools/build_rom.py`.

## 2. What is measured and what is read

- **Linked bytes** (entry, body, dispatcher, bank body, bank0 attribution) come
  from the normal `build/debug/bios-dev/` artifacts and the
  `build/debug/bios-dev-multibank/` artifacts: `dev.map`, `dev.lbl`,
  `api_table.s`, `bank1.map`, `bank2.map`, `bank3.map`, `manifest.json`.
- **Contracts** (MPR use, stack floor, preserved/clobbered registers, flags)
  come from the per-slot source headers in `src/overrides/`, `src/bank1/`,
  `src/bank3/`, the C-3 static declarations in `spec/c3_static_contracts.json`,
  and the per-slot documents under `docs/`.
- **Tests** are listed as evidence that a host/real-core test exists in the
  tree. They were **not run in this lane** (no full host suite; real-core needs
  the pinned Geargrafx core).

## 3. Reproduction

```sh
export TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000
cd /tmp/r52-A
python3 tools/build_rom.py --mode debug
python3 tools/build_rom.py --profile multibank-experimental --mode debug
sed -n '/Modules list/,/Segment list/p' build/debug/bios-dev/dev.map
sed -n '/Segment list/,$p' build/debug/bios-dev/dev.map
sed -n '/Modules list/,/Segment list/p' build/debug/bios-dev-multibank/dev.map
```

## 4. Evidence codes

| Code | Artifact |
| --- | --- |
| A | `spec/api_slots.json` (slot id and candidate name) |
| M | `build/debug/bios-dev/dev.map` (module segment sizes, segment list, import list) |
| L | `build/debug/bios-dev/dev.lbl` (linked symbol addresses) |
| T | `build/debug/bios-dev/api_table.s` (generated 81-entry table) |
| B | `build/debug/bios-dev/bankN.map` (extra-bank `CODE` sizes) |
| C | `spec/c3_static_contracts.json` (per-file TAM/transfer/MMIO declarations) |
| S | source-header contract (`src/overrides/*.s`, `src/bank*/*.s`) |
| D | `dev.map` Imports list (cross-object dependencies) |
| P | `spec/multibank_map.json` / `spec/multibank_map_dev.json` |
| I | `spec/dev_implementations.json` (implementation ledger; 24 records) |
| H | host test model exists in `tests/host/` (not run here) |
| R | real-core Geargrafx test exists in `tests/integration/` for the slot, directly or through a shared harness (not run here) |
| X | experimental-profile/boot wiring or unlinked fixture (outside the 81-slot table) |

## 5. Row conventions

**Implementation** (one leading token per row):

- `implemented` - a project-owned body is linked into the **normal 81-slot API
  table**, even when it executes from an extra bank through a dispatcher.
- `stub` - the normal table entry is the fallback `ldx #slot; jmp
  api_unimplemented` and no other body exists.
- `stub; experimental ...` - the normal entry is the stub, but a body or
  fragment exists **outside** the normal table: the `multibank-experimental`
  profile (`$34`), the G5/experimental boot wiring (`$33`), or an unlinked
  fixture (`$47`).
- `partial` - defined for an incomplete linked body. **No row uses it at this
  SHA**: no linked slot has an incomplete body, and the experimental fragments
  are recorded under the `experimental` qualifier instead.

**Profile**: `dev` = the normal `dev-multibank` 81-slot table; `mb-exp` =
`multibank-experimental`; `g5-exp` = experimental BIOS boot used by the G5 DEV
profile; `fixture` = an unlinked test fixture.

**Entry / Body**: `Entry` is the public table entry `$E000 + 3*slot`. `Body` is
the linked `api_slot_XX` address in the normal build; for banked slots it is the
bank body at `$C000` (the public symbol is the bank0 dispatcher, given under
`Dispatcher bytes`). Stub rows show the fallback stub address.

**Body bytes / Entry bytes / Dispatcher bytes**: ld65 module sizes. Entry is
always the 3-byte `JMP`. A dispatcher is the bank0 trampoline for a banked body
(62 B plain; 85 B for the `$34` R3-02 carry-merge form in `mb-exp`).

**Bank0 contribution**: entry (3) + the bank0-resident attributable code: the
body for a bank0 slot, the dispatcher for a banked slot, or the 5-byte stub for
a stub. The shared 2-byte halt is shown as `+2/57` per stub and counted once.
Identity for the normal build: 243 (table) + 287 (fallback, 57 x 5 + 2) + 1425
(OVERRIDES) = **1955**; plus BOOT+VECTORS 15 = **1970** used.

**Minimum SP**: the contract floor at body entry (after the `JSR` push), as
stated by the source. `caller >=` means the floor is stated before the `JSR`.
`D>=` / `B>=` are dispatcher-entry / body-entry floors. `n/a` for stubs (the
halt never returns). `UNKNOWN` when the source states no floor.

**Stack usage**: pushes and balance from the source contract; `max N B` is the
maximum simultaneous depth below the JSR return.

**MPR / Flags / Operand contract**: from the source header and C-3 declaration.
Flag vocabulary: `STUB`, `HALT`, `IO`, `MPR0`, `IRQ`, `ZP`, `WRAM`, `MATH`,
`STACK`, `SHARED`, `DEP`, `MULTIBANK`, `REG`, `NOOP`.

**Relocation class** (re-derived for this table, not copied from R4-9):
`ALREADY_BANKED` (body linked in a bank other than 0); `FUTURE_UNIMPLEMENTED`
(no body); `FIXED_BANK0` (another body tail-jumps to this bank0 entry);
`BLOCKED_DEPENDENCY` (tail-calls code owned by another slot);
`CONDITIONAL_RELOCATION` (positive net saving, shared-code ownership must move
together); `EASY_RELOCATION` (positive net saving, no MPR/I/O/shared
dependency); `LOW_BENEFIT` (body smaller than a 62-byte dispatcher, net <= 0);
`BLOCKED_CONTRACT` (a move would raise the caller-SP lower bound or change the
operand contract; Owner ruling 1.A forbids raising existing caller-SP bounds).
Five slots qualify (`$41`, `$42`, `$43`, `$44`, `$4F`); their arithmetic saving
is nominal only and is NOT counted as feasible.
Net saving with an inline dispatcher is `body bytes - 62`; it is arithmetic
only, never feasible, when the class is `BLOCKED_CONTRACT`.

**UNKNOWN**: a cell is `UNKNOWN` when no linked artifact or source contract
confirms it. It is never filled from a sibling slot.

## 6. Full 81-API inventory (normal DEV unless a profile is named)

| Slot | Name | Implementation | Profile | Entry | Body | Bank | Body bytes | Entry bytes | Dispatcher bytes | Bank0 contribution | Shared dependency | Minimum SP | Stack usage | MPR | Flags | Operand contract | Relocation class | Evidence | Related Issue/PR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| $00 | CD_BOOT | stub | dev (stub) | $E000 | $E100 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #9 (API) |
| $01 | CD_RESET | stub | dev (stub) | $E003 | $E105 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #10 (API) |
| $02 | CD_BASE | stub | dev (stub) | $E006 | $E10A | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #11 (API) |
| $03 | CD_READ | stub | dev (stub) | $E009 | $E10F | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #12 (API) |
| $04 | CD_SEEK | stub | dev (stub) | $E00C | $E114 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #13 (API) |
| $05 | CD_EXEC | stub | dev (stub) | $E00F | $E119 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #14 (API) |
| $06 | CD_PLAY | stub | dev (stub) | $E012 | $E11E | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #15 (API) |
| $07 | CD_SEARCH | stub | dev (stub) | $E015 | $E123 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #16 (API) |
| $08 | CD_PAUSE | stub | dev (stub) | $E018 | $E128 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #17 (API) |
| $09 | CD_STAT | stub | dev (stub) | $E01B | $E12D | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #18 (API) |
| $0A | CD_SUBQ | stub | dev (stub) | $E01E | $E132 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #19 (API) |
| $0B | CD_DINFO | stub | dev (stub) | $E021 | $E137 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #20 (API) |
| $0C | CD_CONTNTS | stub | dev (stub) | $E024 | $E13C | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #21 (API) |
| $0D | CD_SUBRQ / CD_SUBRD | stub | dev (stub) | $E027 | $E141 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #22 (API) |
| $0E | CD_PCMRD | stub | dev (stub) | $E02A | $E146 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #23 (API) |
| $0F | CD_FADE | stub | dev (stub) | $E02D | $E14B | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #24 (API) |
| $10 | AD_RESET | stub | dev (stub) | $E030 | $E150 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #25 (API) |
| $11 | AD_TRANS | stub | dev (stub) | $E033 | $E155 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #26 (API) |
| $12 | AD_READ | stub | dev (stub) | $E036 | $E15A | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #28 (API) |
| $13 | AD_WRITE | stub | dev (stub) | $E039 | $E15F | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #29 (API) |
| $14 | AD_PLAY | stub | dev (stub) | $E03C | $E164 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #30 (API) |
| $15 | AD_CPLAY | stub | dev (stub) | $E03F | $E169 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #31 (API) |
| $16 | AD_STOP | stub | dev (stub) | $E042 | $E16E | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #32 (API) |
| $17 | AD_STAT | stub | dev (stub) | $E045 | $E173 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #33 (API) |
| $18 | BM_FORMAT | stub | dev (stub) | $E048 | $E178 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #34 (API) |
| $19 | BM_FREE | stub | dev (stub) | $E04B | $E17D | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #35 (API) |
| $1A | BM_READ | stub | dev (stub) | $E04E | $E182 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #36 (API) |
| $1B | BM_WRITE | stub | dev (stub) | $E051 | $E187 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #37 (API) |
| $1C | BM_DELETE | stub | dev (stub) | $E054 | $E18C | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #38 (API) |
| $1D | BM_FILES | stub | dev (stub) | $E057 | $E191 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #39 (API) |
| $1E | EX_GETVER | implemented | dev | $E05A | $E21F | 0 | 5 | 3 | 0 | 8 | - | UNKNOWN (not stated) | balanced (JSR/RTS only) | none | REG | in: none; out: X=3, Y=0, A kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #40 |
| $1F | EX_SETVEC | stub | dev (stub) | $E05D | $E196 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #41 (API) |
| $20 | EX_GETFNT | stub | dev (stub) | $E060 | $E19B | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #42 (API) |
| $21 | EX_JOYSNS | implemented | dev | $E063 | $E224 | 0 | 50 | 3 | 0 | 53 | - | UNKNOWN (not stated) | balanced; max 6 B transient | MPR0=$FF window (restored); MPR1=$F8 stack | IO,MPR0,IRQ,STACK | in: none; out: A=pad1 (dir<<4 or btn&$0F); X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #43 |
| $22 | EX_JOYREP | implemented | dev | $E066 | $E256 | 0 | 2 | 3 | 0 | 5 | - | caller >= $02 | balanced (JSR/RTS only) | none | NOOP | in: none; out: none; A,X,Y,P kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #44 |
| $23 | EX_SCRSIZ | implemented | dev | $E069 | $E258 | 0 | 35 | 3 | 0 | 38 | - | UNKNOWN (not stated) | balanced; max 5 B transient | MPR0=$FF window (restored); MPR1=$F8 stack | IO,MPR0,IRQ,STACK | in: A=MWR low; out: A,X,Y kept; VDC MWR=$A, AR=$09 | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #45 |
| $24 | EX_DOTMOD | stub | dev (stub) | $E06C | $E1A0 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #46 (API) |
| $25 | EX_SCRMOD | stub | dev (stub) | $E06F | $E1A5 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #47 (API) |
| $26 | EX_IMODE | stub | dev (stub) | $E072 | $E1AA | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #48 (API) |
| $27 | EX_VMODE | stub | dev (stub) | $E075 | $E1AF | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #49 (API) |
| $28 | EX_HMODE | stub | dev (stub) | $E078 | $E1B4 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #50 (API) |
| $29 | EX_VSYNC | stub | dev (stub) | $E07B | $E1B9 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #51 (API) |
| $2A | EX_RCRON | stub | dev (stub) | $E07E | $E1BE | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #52 (API) |
| $2B | EX_RCROFF | stub | dev (stub) | $E081 | $E1C3 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #53 (API) |
| $2C | EX_IRQON | stub | dev (stub) | $E084 | $E1C8 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #54 (API) |
| $2D | EX_IRQOFF | implemented | dev | $E087 | $E27B | 0 | 2 | 3 | 0 | 5 | - | caller >= $02 | balanced (JSR/RTS only) | none | IRQ | in: none; out: I=1, other P kept; A,X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #55 |
| $2E | EX_BGON | implemented | dev | $E08A | $E27D | 0 | 41 | 3 | 0 | 44 | - | caller >= $05 | balanced; max 3 B transient | MPR0=$FF window (restored); MPR1=$F8 | IO,MPR0,IRQ,WRAM | in: none; out: C=0 ok (CR low:=shadow or $80), C=1 reject; A,X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #56 |
| $2F | EX_BGOFF | implemented | dev | $E08D | $E2A6 | 0 | 41 | 3 | 0 | 44 | - | caller >= $05 | balanced; max 3 B transient | MPR0=$FF window (restored); MPR1=$F8 | IO,MPR0,IRQ,WRAM | in: none; out: C=0 ok (CR low:=shadow and $7F), C=1 reject; A,X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #57 / PR #1146 |
| $30 | EX_SPRON | stub | dev (stub) | $E090 | $E1CD | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #58 (API) |
| $31 | EX_SPROFF | stub | dev (stub) | $E093 | $E1D2 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #59 (API) |
| $32 | EX_DSPON | implemented | dev | $E096 | $E2CF | 0 | 41 | 3 | 0 | 44 | - | caller >= $05 | balanced; max 3 B transient | MPR0=$FF window (restored); MPR1=$F8 | IO,MPR0,IRQ,WRAM | in: none; out: C=0 ok (CR low:=shadow or $C0), C=1 reject; A,X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #60 / PR #1103 |
| $33 | EX_DSPOFF | stub; experimental body (G5 boot only, not 81-table) | dev (stub) / g5-exp | $E099 | $E1D7 | 0 | 5 (G5 fragment, not in 81-table) | 3 | 0 | 8 (+2/57) | api_unimplemented (normal); experimental_slot_33 -> src/ex_cr_family.s (NEED_CR33) | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A,X | #61 / G5 #787 |
| $34 | EX_DMAMOD | stub; experimental body (mb-exp bank2) | dev (stub) / mb-exp | $E09C | $E1DC (normal) / $C000 (mb-exp b2) | 0 / 2 | 5 (normal) / 40 (mb-exp b2) | 3 | 0 / 85 @ $E72F | 8 (+2/57); mb-exp +80 | api_unimplemented (normal); mb-exp dispatcher + bank2 body | n/a / D>=$0A, B>=$04 | n/a / balanced; body MPR0 window | none (normal) / MPR6 dispatcher; MPR0 window in body | STUB,HALT (normal); MULTIBANK,IO,MPR0,IRQ (mb-exp) | none read (normal stub); mb-exp body contract in docs/62-ex-dmamod-contract.md | FUTURE_UNIMPLEMENTED (normal); ALREADY_BANKED (mb-exp) | M,L,T,A,B,P,X | #62 / PR #1011 (merged) |
| $35 | EX_SPRDMA | stub | dev (stub) | $E09F | $E1E1 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #63 (API) |
| $36 | EX_SATCLR | stub | dev (stub) | $E0A2 | $E1E6 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #64 (API) |
| $37 | EX_SPRPUT | stub | dev (stub) | $E0A5 | $E1EB | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #65 (API) |
| $38 | EX_SETRCR | implemented | dev | $E0A8 | $E2F8 | 0 | 24 | 3 | 0 | 27 | - | caller >= $04 | balanced; max 2 B transient | caller MPR0=$FF (not remapped); MPR1=$F8 stack | IO,IRQ,STACK | in: A=RCR lo, X=hi; out: C=0 ok, C=1 if X>=$80; A,X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #66 |
| $39 | EX_SETRED | implemented | dev | $E0AB | $E310 | 0 | 24 | 3 | 0 | 27 | - | caller >= $04 | balanced; max 2 B transient | caller MPR0=$FF (not remapped); MPR1=$F8 stack | IO,IRQ,STACK | in: A=MARR lo, X=hi; out: C=0 ok, C=1 if X>=$80; A,X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #67 |
| $3A | EX_SETWRT | implemented | dev | $E0AE | $E328 | 0 | 40 | 3 | 0 | 43 | - | caller >= $07 | balanced; max 5 B transient (+JSR=7) | MPR0=$FF window (restored); MPR1=$F8 stack | IO,MPR0,IRQ,STACK | in: A=MAWR lo, X=hi; out: C=0 ok, C=1 if X>=$80; A,X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #68 |
| $3B | EX_SETDMA | implemented | dev | $E0B1 | $E350 | 0 | 24 | 3 | 0 | 27 | - | caller >= $04 | balanced; max 2 B transient | caller MPR0=$FF (not remapped); MPR1=$F8 stack | IO,IRQ,STACK | in: A=DESR lo, X=hi; out: C=0 ok, C=1 if X>=$80; A,X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #69 |
| $3C | EX_BINBCD | implemented | dev | $E0B4 | $E368 | 0 | 32 | 3 | 0 | 35 | - | UNKNOWN (not stated) | balanced; 3 B (JSR+PHX) | none | REG | in: A=bin 0..99; out: A=BCD,C=0; A>=100: A kept,C=1; X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #70 |
| $3D | EX_BCDBIN | implemented | dev | $E0B7 | $E388 | 0 | 37 | 3 | 0 | 40 | - | UNKNOWN (not stated) | balanced; 4 B (JSR+PHX+PHY); max depth bound UNKNOWN | none | REG | in: A=BCD $00-$99, D=0; out: A=bin,C=0; invalid: A kept,C=1; X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #71 |
| $3E | EX_RND | implemented | dev | $E0BA | $E3AD | 0 | 50 | 3 | 0 | 53 | - | UNKNOWN (not stated) | balanced; next pushes X (1 B) | MPR1=$F8 (work RAM) precondition | WRAM,STACK | in: Y=1 seed X:A, Y<>1 next; out: A=rnd; X,Y kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #72 |
| $3F | MA_MUL8U | implemented | dev + mb-exp | $E0BD | $C000 (b1) | 1 | 42 | 3 | 62 @ $E734 | 65 | - | D>=$0B / B>=$05 | balanced; body 5 pushes + JSR | MPR6 saved/switched/restored; MPR7 fixed; MPR1=$F8 | MULTIBANK,MATH,STACK | in: A=mulcand, X=mult; out: A=prod lo, X=prod hi; Y,P kept | ALREADY_BANKED | M,L,T,A,B,P,C,S,D,H,R,I | #73 (API) / #436 (impl) |
| $40 | MA_MUL8S | implemented | dev | $E0C0 | $E3DF | 0 | 54 | 3 | 0 | 57 | - | B>=$05 | balanced; 5 pushes | none | MATH,STACK | in: A,X signed 8-bit; out: X:A signed product; Y,P kept | LOW_BENEFIT | M,L,T,A,C,S,H,R,I | #74 (API) / #461 (impl) |
| $41 | MA_MUL16U | implemented | dev | $E0C3 | $E415 | 0 | 77 | 3 | 0 | 80 | mul16s_epilogue (5 B, owned by $4F) | B $04..$F9 | balanced; 4 pushes + JSR | none | MATH,STACK,SHARED | in: 4 bytes on stack; out: product in same 4 bytes; A,X clobbered | BLOCKED_CONTRACT | M,L,T,A,C,S,D,H,R,I | #75 (API) / #448 (impl) |
| $42 | MA_DIV16S | implemented | dev | $E0C6 | $E462 | 0 | 288 | 3 | 0 | 291 | div16u_finish (42 B, owned by $43) | B>=$07 | balanced; 7 pushes | none | MATH,STACK,SHARED | in: X:A dividend + 2 divisor bytes; out: X:A quotient, divisor bytes=remainder, C,V | BLOCKED_CONTRACT | M,L,T,A,C,S,D,H,R,I | #76 (API) / #447 (impl) |
| $43 | MA_DIV16U | implemented | dev | $E0C9 | $E582 | 0 | 182 | 3 | 0 | 185 | owns div16u_finish (42 B; used by $42) | B>=$07 | balanced; 7 pushes | none | MATH,STACK,SHARED | in: X:A dividend + 2 divisor bytes; out: X:A quotient, divisor bytes=remainder, C,V | BLOCKED_CONTRACT | M,L,T,A,C,S,H,R,I | #77 (API) / #478 (impl) |
| $44 | MA_SQRT | implemented | dev | $E0CC | $E638 | 0 | 105 | 3 | 0 | 108 | - | caller >= $06 (B>=$04) | balanced; php only; max caller_SP-3 | none (ZP $F7-$FF only) | ZP,MATH | in: X:A u16; out: X:A floor sqrt; Y,P kept | BLOCKED_CONTRACT | M,L,T,A,C,S,H,R,I | #78 |
| $45 | MA_SIN | implemented | dev + mb-exp | $E0CF | $C000 (b3) | 3 | 181 | 3 | 62 @ $E772 | 65 | - | caller pre-JSR >= $0A (banked normal-dev + mb-exp); dispatcher entry >= $08; body entry >= $02; historical direct single-bank caller >= $06 | balanced; body php+phy; max caller_SP-4 | MPR6 saved/switched/restored; MPR7 fixed; MPR1=$F8 | MULTIBANK,MATH,STACK,ZP | in: A angle; out: X:A Q15 sin; Y,P kept | ALREADY_BANKED | M,L,T,A,B,P,C,S,H,R,I | #79 |
| $46 | MA_COS | implemented | dev | $E0D2 | $E6A1 | 0 | 9 | 3 | 0 | 12 | api_slot_45 (tail JMP) | caller pre-JSR >= $0A (normal-dev + mb-exp: tail JMP into $45 dispatcher); dispatcher entry >= $08; body entry >= $02; historical single-bank >= $06 | balanced; php...plp then tail JMP | inherited from $45 dispatcher (MPR6 save/switch/restore); no own MPR access | MATH,DEP | in: A angle; out: X:A Q15 cos; Y,P kept | FIXED_BANK0 | M,L,T,A,C,S,D,H,R,I | #80 |
| $47 | MA_ATNI | stub; experimental fixture (not linked) | dev (stub) / fixture | $E0D5 | $E1F0 | 0 | 5 (fixture size UNKNOWN) | 3 | 0 | 8 (+2/57) | api_unimplemented (normal); tests/fixtures/slot_47.s not assembled | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A,X | #81 |
| $48 | PSG_BIOS | stub | dev (stub) | $E0D8 | $E1F5 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #82 (API) |
| $49 | GRP_BIOS | stub | dev (stub) | $E0DB | $E1FA | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #83 (API) |
| $4A | KEY_BIOS / EX_MEMOPEN | stub | dev (stub) | $E0DE | $E1FF | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #84 (API) |
| $4B | PSG_DRIVE / PSG_DRIVER | stub | dev (stub) | $E0E1 | $E204 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #85 (API) |
| $4C | EX_COLORC / EX_COLORCMD | stub | dev (stub) | $E0E4 | $E209 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #86 (API) |
| $4D | AD_STREAM_START | stub | dev (stub) | $E0E7 | $E20E | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #87 (API) |
| $4E | AD_STREAM_POLL | stub | dev (stub) | $E0EA | $E213 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #88 (API) |
| $4F | MA_MUL16S | implemented | dev | $E0ED | $E6AA | 0 | 138 | 3 | 0 | 141 | owns mul16s_epilogue (5 B; used by $41) | B $08..$F9 | balanced; 6 pushes | none | MATH,STACK,SHARED | in: 4 bytes signed on stack; out: signed product in same 4 bytes; A,X clobbered | BLOCKED_CONTRACT | M,L,T,A,C,S,H,R,I | #89 (API) / #494 (impl) |
| $50 | MA_DIV8U / MA_CBASIS | stub | dev (stub) | $E0F0 | $E218 | 0 | 5 | 3 | 0 | 8 (+2/57) | api_unimplemented | n/a | n/a (never returns) | none | STUB,HALT | none read; `ldx #$XX`; halt | FUTURE_UNIMPLEMENTED | M,L,T,A | #90 (API) |

## 7. Summary

### 7.1 Implementation totals

| Implementation token | Count |
| --- | --- |
| `implemented` (normal 81-slot table) | 24 |
| `stub` only | 54 |
| `stub; experimental` body outside the normal table | 3 |
| `partial` | 0 |
| **Total rows** | **81** |

Normal-table view: **24 implemented + 57 stubs = 81**. The three
`stub; experimental` rows (`$33`, `$34`, `$47`) are stubs in the normal table,
so they are inside the 57.

### 7.2 Relocation classes

| Class | Count | Slots |
| --- | --- | --- |
| ALREADY_BANKED | 2 | $3F, $45 |
| FUTURE_UNIMPLEMENTED | 57 | $00, $01, $02, $03, $04, $05, $06, $07, $08, $09, $0A, $0B, $0C, $0D, $0E, $0F, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19, $1A, $1B, $1C, $1D, $1F, $20, $24, $25, $26, $27, $28, $29, $2A, $2B, $2C, $30, $31, $33, $34, $35, $36, $37, $47, $48, $49, $4A, $4B, $4C, $4D, $4E, $50 |
| FIXED_BANK0 | 1 | $46 |
| BLOCKED_DEPENDENCY | 0 | - |
| CONDITIONAL_RELOCATION | 0 | - |
| EASY_RELOCATION | 0 | - |
| LOW_BENEFIT | 16 | $1E, $21, $22, $23, $2D, $2E, $2F, $32, $38, $39, $3A, $3B, $3C, $3D, $3E, $40 |
| BLOCKED_CONTRACT | 5 | $41, $42, $43, $44, $4F |
| **Total** | **81** | |

### 7.3 Already banked, movable, blocked

- **Already banked**: 2 normal slots (`$3F` MA_MUL8U in bank1, `$45` MA_SIN in
  bank3) plus `$34` EX_DMAMOD in the `mb-exp` profile only (bank2).
- **Movable candidates: 0.** Five slots have a positive *arithmetic* dispatcher
  delta but are `BLOCKED_CONTRACT` (Owner ruling 1.A): `$44` (+43 nominal),
  `$41`+`$4F` (+91 nominal), `$42`+`$43` (+346 nominal). Moving any of them
  would raise an existing caller-SP lower bound (`$44` `$06->$09`, `$41`
  `$0A->$10`, `$4F` `$0E->$12`; `$42`/`$43` likewise), so these savings are
  nominal/arithmetic-only and are NOT counted as feasible.
- **BLOCKED_CONTRACT**: 5 (`$41`, `$42`, `$43`, `$44`, `$4F`). `$46` stays
  `FIXED_BANK0` (tail JMP to `$45`); it is also contract-blocked if moved but
  was never counted as movable.

### 7.4 $45/$46 caller-SP contract (profile-specific)

The `$06` figure in earlier single-bank rows is historical. Current normal-dev is
already multibank: `$45` is banked in bank3, and `$46` does `php ... plp` and then
tail-JMPs into the `$45` dispatcher. Therefore:

| Path | Caller pre-JSR SP | Dispatcher entry SP | Body entry SP |
|---|---:|---:|---:|
| banked normal-dev / mb-exp (`$45`, and `$46` via its tail JMP) | >= `$0A` | >= `$08` | >= `$02` |
| historical single-bank direct call | >= `$06` | n/a | n/a |

This corrects the documented contract only. It does not raise the existing caller
contract: Owner ruling 1.A keeps the current SP lower bounds. If an implementation
needs more than the published contract, record it as a separate product issue with
its safety impact instead of silently changing the contract here.

### 7.5 UNKNOWN cells

8 cells in the table are `UNKNOWN`:

- Minimum SP not stated by the source: `$1E`, `$21`, `$23`, `$3C`, `$3D`, `$3E`.
- `$3D` maximum stack depth bound (only the 4-byte push total is stated).
- `$47` fixture body size (the fixture is not assembled into any ROM).

Everything else is either a linked artifact value, a stated source contract, or
`n/a` (stub).

## 8. Specific re-checks

### 8.1 `$2F` EX_BGOFF - now merged

`$2F` is **implemented** in the normal build: `src/overrides/slot_2F.s`, issue
#57, merged by PR #1146 at `a6bf33e4` (base already contains it). Linked body
**41 B** at `$E2A6`; bank0 contribution **44 B** (3-byte entry + 41-byte body).
The R4-9/R50 numbers (stub, `8 + 2/58`) are superseded: the change is
`+41 - 5 = +36 B` in bank0, which is exactly the R51 1970/80 vs 1934/116
reconciliation. Contract: caller SP >= `$05`; MPR0 `$FF` window restored;
MPR1 `$F8`; work-RAM shadow `$2502`/`$2503`; `C=0` ok / `C=1` uninitialised;
relocation class `LOW_BENEFIT` (41 < 62).

### 8.2 `$44` MA_SQRT

Implemented, **105 B** at `$E638`, bank0 contribution 108. Uses zero page
`$F7-$FF` and the stack (php only); caller SP >= `$06` (body >= `$04`); no
MPR/I/O.
Class **`BLOCKED_CONTRACT`** (Owner ruling 1.A): the **+43** is arithmetic only,
not feasible - a dispatcher would raise caller SP `$06->$09`. Evidence: host
`tests/host/test_ma_sqrt_dev.py`, real-core
`tests/integration/geargrafx_dev_sqrt.py`.

### 8.3 `$41` MA_MUL16U and `$4F` MA_MUL16S

`$41` **77 B** at `$E415`, `$4F` **138 B** at `$E6AA`. `$41` tail-calls
`mul16s_epilogue` (5 B) owned by `$4F`, so they remain a dependency pair. Both
are **`BLOCKED_CONTRACT`** (Owner ruling 1.A); the pair **+91** is arithmetic
only, not feasible - a dispatcher would raise caller SP `$0A->$10` for `$41`
and `$0E->$12` for `$4F`. Stack floors: `$41` body SP `$04..$F9`, `$4F` body SP
`$08..$F9`.

### 8.4 `$42` MA_DIV16S and `$43` MA_DIV16U

`$42` **288 B** at `$E462`, `$43` **182 B** at `$E582`. `$42` tail-calls
`div16u_finish` (42 B) owned by `$43`. Both are **`BLOCKED_CONTRACT`** (Owner
ruling 1.A); the pair **+346** is arithmetic only, not feasible - a dispatcher
would raise both caller-SP bounds. Body SP >= `$07`, stack-only, no MPR.

### 8.5 `$47` MA_ATNI

At this SHA the normal table entry is the **stub** (`$E1F0`); no
`src/overrides/slot_47.s` exists. `tests/fixtures/slot_47.s` and
`tests/host/test_081_ma_atni_dev.py` exist but the fixture is **not assembled
into any ROM** (`docs/81-ma-atni-contract.md`), so there is no linked ATNI body
to measure. Fixture body size: **UNKNOWN** (not linked). Another session may be
working on it, but nothing of that work is present in this checkout; this row
records only the linked state at `b672a989`.

### 8.6 `$33` EX_DSPOFF - normal vs experimental

- **Normal `dev-multibank`**: stub at `$E1D7` (8 B + 2/57), no `$33` override.
- **Experimental**: the EX_DSPOFF fragment is the `NEED_CR33` head of
  `src/ex_cr_family.s` (exported as `ex_dspoff` / `experimental_slot_33`), wired
  into the G5 experimental boot (`g5-exp` profile), **not** through the 81-slot
  table. (The older `docs/61-dspoff-contract.md` names a standalone
  `src/ex_dspoff.s`; at this SHA the body lives in the shared CR-family unit.)
  Its DEV contract (CR shadow, clear BB+SB, caller SP >= `$05`) is documented
  there; the fragment is a project-own experiment, never the genuine `$E099`
  ABI.
- Relocation class of the normal row: `FUTURE_UNIMPLEMENTED`. The fragment's
  linked size in the 81-slot table is UNKNOWN because it is not linked there
  (its G5 BOOT-region size is a different build context and is not compared).

### 8.7 `$32` EX_DSPON - normal vs experimental

`$32` is **implemented in both profiles with the same bank0 body**: 41 B at
`$E2CF` (issue #60, PR #1103). There is no banked `$32` variant. Caller SP >=
`$05`; MPR0 `$FF` window restored; MPR1 `$F8`; CR shadow `$2502`/`$2503`.
Class `LOW_BENEFIT`.

## 9. Bank0 attribution cross-check

| Figure | Normal `dev-multibank` | `multibank-experimental` |
| --- | --- | --- |
| API table | 243 | 243 |
| FALLBACK | 287 (57 x 5 + 2) | 282 (56 x 5 + 2) |
| OVERRIDES | 1425 | 1510 |
| - bank0 bodies (22) | 1301 | 1301 |
| - dispatchers | 124 (`$3F` 62 + `$45` 62) | 209 (`$34` 85 + `$3F` 62 + `$45` 62) |
| BOOT + VECTORS | 15 | 15 |
| **used** | **1970** | **2050** |
| headroom to `$E800` | 80 | 0 |

The experimental build differs by `+85` (the `$34` dispatcher) `-5` (one stub
removed) = `+80`, exactly `1970 + 80 = 2050`.

## 10. Unknowns and limits

- Reference System Card ABI for all 81 slots: **UNKNOWN** (0/81 verified);
  every DEV contract here is project-own.
- Minimum SP is not stated for six linked slots (see 7.4).
- `$3D` maximum stack depth is not bounded by its contract; `$47`'s fixture
  size is unknown because it is not linked.
- Real-core behaviour was not executed in this lane; `H`/`R` only say a test
  exists.
- T=1 entry and IRQ reentrancy across the MPR6 dispatcher window remain
  UNVERIFIED (#1024).
- Commercial-game compatibility, physical hardware behaviour, and genuine ABI
  semantics are not measured by this table.
- Whether `$34`'s experimental bank2 placement should be merged into the normal
  profile is an Owner decision; this table records the current profiles
  separately.

## 11. Related issues and PRs

- Per-slot API issues: #9-#90 (`docs/api-inventory.md`).
- Recent merges re-checked here: PR #1146 (`$2F`), PR #1103 (`$32`), PR #1011
  (`$34`, merged; the `$34` body is still `mb-exp`-only).
- Multibank foundation: #1020 (umbrella), #1021, #1024, #1025, PR #1106
  (normal DEV multibank), PR #1163 (test-only `$34` mutant judging).
- Banked slots: #436 (`$3F`), #79 (`$45`).
- Shared pairs: #448/#494 (`$41`/`$4F`), #447/#478 (`$42`/`$43`), #78 (`$44`).
