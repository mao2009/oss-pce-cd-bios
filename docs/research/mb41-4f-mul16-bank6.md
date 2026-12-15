# $41 MA_MUL16U + $4F MA_MUL16S bank6 migration: dispatcher frame and operand offset

**Status: DEV only. ABI `UNVERIFIED`, `release_eligible: false`, `DEV_CALLABLE 0`,
reference `JSR 0/81`. Not a System Card compatibility claim.**
No reference BIOS code was read, disassembled, executed, or copied. `./rom/` was
never accessed. No game-disc bytes, titles, paths, hashes, sector contents, audio,
or saves appear here.

This note records the frame derivation behind the bank6 bodies
(`src/bank6/slot_41_bank6.s`, `src/bank6/slot_4F_bank6.s`) and their bank0
dispatchers (`src/trampoline/multibank_dispatcher_41.s`,
`multibank_dispatcher_4F.s`, both the shared `far_call.inc` with
`FAR_BANK = 6`). The bodies are the existing DEV algorithms; only the
caller-operand addressing changes (Owner ruling 2.A, body-side operand offset
variant).

## Conventions

- `s` = caller SP immediately before the caller pushes the four 16-bit operand
  bytes (the convention of `docs/ma-mul16s.md` and the $41/$4F integration
  tests). Caller pushes 4 bytes, then `JSR`.
- Push writes at the current S and then decrements (`tests/host/test_44_sp_boundary.py`
  models the same rule). `JSR` pushes return-address high then low.
- `X` = SP after the body's own pushes, i.e. the base of every `$21xx,X`
  access. `$21nn,X` is the 16-bit sum `$2100 + nn + X`; all bodies keep X as the
  exact in-page offset and a `$2100` base equivalent.

## Direct call (today, `src/overrides/slot_41.s`)

Caller operands occupy `s-3..s` (last pushed, multiplier hi, at `s-3`;
multiplicand lo at `s`). `JSR` puts the caller return address at `s-4` (PCH)
and `s-5` (PCL). Entry SP = `s-6`.

`$41` pushes 4 bytes (PHP, PHY, PHA, PHA) -> `X = s-10`:

| X offset | content | owner |
|---|---|---|
| X+1, X+2 | high word lo/hi | body temporary |
| X+3 | saved Y | body temporary |
| X+4 | saved P | body temporary |
| X+5, X+6 | caller JSR return (PCL, PCH) | caller return address |
| X+7..X+10 | multiplier hi, multiplier lo, multiplicand hi, multiplicand lo | caller operands |

`$4F` pushes 6 bytes (PHP, PHY, PHA x4) -> `X = s-12`:

| X offset | content | owner |
|---|---|---|
| X+1, X+2 | high word lo/hi | body temporary |
| X+3, X+4 | multiplier copies | body temporary |
| X+5 | saved Y | body temporary |
| X+6 | saved P | body temporary |
| X+7, X+8 | caller JSR return (PCL, PCH) | caller return address |
| X+9..X+12 | multiplier hi/lo, multiplicand hi/lo | caller operands |

`$4F` also does an early `TSX` after its first two pushes (`X1 = s-8`) to copy
the multiplier; the multiplier hi/lo are `X1+5`/`X1+6`, the same caller
operands.

## Banked call (this change)

Caller `JSR` to the bank0 dispatcher: return address at `s-4`/`s-5`, entry SP
= `s-6`. The `far_call.inc` instance (guarded: the entry SP guard is balanced
on the normal path, `PHX` ... `PLX`, so it changes no net S below; no
`FAR_RESULT_P`) then, instruction by instruction:

| # | instruction | S after | stack byte written |
|---|---|---|---|
| 1 | `php` | s-7 | s-6 caller P |
| 2 | `sei` | s-7 | - |
| 3 | `pha` | s-8 | s-7 caller A |
| 4 | `phx` | s-9 | s-8 caller X |
| 5 | `tma6` | s-9 | - |
| 6 | `pha` | s-10 | s-9 caller MPR6 |
| 7 | `lda #6` / `tam6` | s-10 | - |
| 8 | `tsx` | s-10 | X = s-10 |
| 9 | `lda $2103,x` / `pha` | s-11 | s-10 body input A (transient) |
| 10 | `lda $2102,x` / `tax` / `pla` | s-10 | - |
| 11 | `jsr $C000` | s-12 | s-11 dispatcher return PCH, s-12 PCL |

So the dispatcher costs a fixed net 6 bytes: body entry SP = `s-12` versus
`s-6` direct. The body then pushes the same bytes as before:

`$41` -> `X = s-16` (`$4F` -> `X = s-18`):

| X offset ($41) | X offset ($4F) | content | owner |
|---|---|---|---|
| X+1, X+2 | X+1, X+2 | high word lo/hi | body temporary |
| - | X+3, X+4 | multiplier copies | body temporary |
| X+3 | X+5 | saved Y | body temporary |
| X+4 | X+6 | saved P | body temporary |
| X+5, X+6 | X+7, X+8 | dispatcher `JSR` return | body return address |
| X+7 | X+9 | saved MPR6 | dispatcher save |
| X+8 | X+10 | saved X entry | dispatcher save |
| X+9 | X+11 | saved A entry | dispatcher save |
| X+10 | X+12 | caller P | dispatcher save |
| X+11, X+12 | X+13, X+14 | caller `JSR` return | caller return address |
| X+13..X+16 | X+15..X+18 | four operand bytes | caller operands |

## Offset

Every caller-operand byte moved by exactly **+6** (the dispatcher net cost):
`$41` `$2107..$210A,x` -> `$210D..$2110,x`; `$4F` `$2109..$210C,x` ->
`$210F..$2112,x`, and the early multiplier copy `$2105/$2106,x` ->
`$210B/$210C,x`. This is re-derived from the actual dispatcher frame above,
not carried over from the provisional +6.

**Not offset** (verified by the host test `tests/host/test_41_4f_bank6.py`):

- body temporaries: `$41` `$2101/$2102`; `$4F` `$2101/$2102` (high word) and
  `$2103/$2104` (multiplier copies);
- body return address: the dispatcher `JSR` return is consumed by the body
  `RTS` through the stack, never indexed;
- dispatcher saves (`$2107..$210A` in `$41`, `$2109..$210C` in `$4F`) are read
  only by the dispatcher epilogue, never by the body;
- the shared epilogue (`mul16s_epilogue`, owned by `$4F`, bank6): `pla; pla;
  ply; plp; rts` are pure stack operations. Under the dispatcher the top of
  stack is body P, then the dispatcher return address, exactly as the direct
  call has body P then caller return. No epilogue instruction is offset, and no
  cross-bank `jmp` is introduced (`$41` still tail-jumps to `$4F` in bank6).

The multiplication algorithm itself is unchanged; only the operand base
constants differ from `src/overrides/slot_41.s` / `slot_4F.s`.

## Stack floors

Per-API body-entry minimums are unchanged from the direct bodies: `$41` body
entry SP >= `$04` and `$4F` body entry SP >= `$08` (see `STACK_BOUNDS`).
`dispatcher_entry_min - 6 == body_entry_min` therefore registers dispatcher
entry `$0A` (`$41`) and `$0E` (`$4F`). With the four operand pushes and the
caller `JSR`, that is caller SP >= `$0C` / `$10` immediately before the public
`JSR` (after the operand pushes).

## Runtime guard (Owner rulings 4.A/5.A/6.A)

Both APIs now install the `far_call.inc` caller-SP guard (`FAR_SP_GUARD`), with
the floor parameterized per API (`FAR_SP_MIN`) instead of the `$44` literals.

Derivation from the actual linked prologue (not hardcoded): the caller `JSR`
pushes 2 bytes, the entry `PHP` 1 and the guard `PHX` 1, so `TSX` yields
`X = caller_SP - 4`; with `caller_SP >= FAR_SP_MIN` the accept window is
`FAR_SP_MIN - 4 <= X <= FAR_SP_MAX - 4` (the upper compare rejects
`X >= FAR_SP_MAX - 3`).

`FAR_SP_MAX` is the caller-SP ceiling. For `$41`/`$4F` it is `$FB` (Owner
ruling, #1241 R1): the caller pushes four operand bytes before the `JSR`, so
`caller_SP > $FB` starts those pushes at `caller_SP + 4 > $FF`; they wrap
through `$00` and the 4-byte stack operand access can cross the
`$2100-$21FF` stack page. `$FC-$FF` is therefore REJECTED for these APIs.
For `$44` the default `FAR_SP_MAX = $FF` keeps the old range: there the upper
compare is the wrap threshold (`CPX #$FC`), and `X = $FC..$FF` is exactly
`caller_SP = $00..$03`, which the lower compare alone would accept. For
`$41`/`$4F` the same compare (`CPX #$F8`) still rejects that wrapped range
(`X = $FC..$FF >= $F8`).

| API | `FAR_SP_MIN` | `FAR_SP_MAX` | lower / upper compare | source of the bounds |
|---|---|---|---|---|
| `$41` | `$0C` | `$FB` | `CPX #$08` / `CPX #$F8` | dispatcher entry `$0A` + caller `JSR` 2; ceiling = `$FF` pre-push - 4 operand pushes |
| `$4F` | `$10` | `$FB` | `CPX #$0C` / `CPX #$F8` | dispatcher entry `$0E` + caller `JSR` 2 (contract); same ceiling |
| `$44` | `$09` | `$FF` | `CPX #$05` / `CPX #$FC` | dispatcher entry `$07` + caller `JSR` 2; default ceiling = wrap threshold |

The `$4F` guard keeps the conservative contract floor `$10`; the linked-byte
measured no-wrap floor `$0E` (dispatcher entry `$0C`, body entry `$06`, deepest
S = `$00`) is tracked separately and is NOT the guard threshold. `$41`'s
contract floor `$0C` equals its measured no-wrap floor (dispatcher entry `$0A`,
body entry `$04`, deepest S = `$00`).

NMI boundaries re-derived after the guard (normal deepest S = `caller_SP - D`,
`D` = 2 `JSR` + 6 dispatcher net + body pushes; a 3-byte NMI entry frame is
assumed). `$41` `D = 12`: `$0C` no-interrupt floor only, `$0D` one byte above,
`$0E` NMI-entry-only boundary, `$0F` combined normal+NMI-entry no-wrap floor.
`$4F` `D = 14`: `$0E` no-interrupt floor only (measured), `$0F` one byte above,
`$10` NMI-entry-only boundary (= the contract floor), `$11` combined floor. The
handler's own stack use is UNSETTLED, NMI is NOT_APPLICABLE in the pinned core
(not a safety proof) and UNKNOWN on hardware.

Guard size (instruction-size derivation, ca65 fixed sizes): 11 bytes on the
normal prefix (`PHX TSX CPX# BCC CPX# BCS PLX` = 1+1+2+2+2+2+1) plus the 4-byte
reject stub (`PLX PLP SEC RTS`), i.e. 15 bytes per guarded dispatcher, 30 bytes
for the `$41`+`$4F` pair -- confirmed by the measured bank0 delta below
(`2016 -> 2046`).

Reject: balanced (`PLX` pops the guard `PHX`, `PLP` the entry `PHP`, `RTS` the
caller return); `C = 1` is auxiliary, `A/X/Y` and every other P bit are the
caller's; no MPR write and no caller operand is consumed.

## Measured result (pinned cc65 71746c82, debug profile)

`python3 tools/build_rom.py --mode debug` with both map entries:

| | bank0 used | headroom to `$E800` | bank6 used |
|---|---|---|---|
| before this migration (after the earlier `$44` guard) | 2107 B | 46 B | 0 B |
| after the `$41`/`$4F` body migration (gross) | 2016 B | 137 B | 217 B |
| after the `$41`/`$4F` runtime guard | 2046 B | 107 B | 217 B |
| current HEAD (after later branch changes) | 2082 B | 71 B | 217 B |

The `$41`/`$4F` body migration released **91 B gross** (`2107 - 2016`),
matching the inventory's `215 - 124` estimate for that pair. The caller-SP
guard then consumes **30 B = 15 B x 2** (one 15-byte guard per dispatcher;
`2016 -> 2046`), so the **net** release at that measurement is **61 B**
(`2107 - 2046 = 91 - 30`). At the current HEAD bank0 uses 2082 B and has
**71 B free** to `$E800`: later branch changes consumed a further 36 B after
the guard measurement (`2046 -> 2082`). Keep the three figures distinct:
**91 B gross, 61 B net, 71 B current free** - they are not interchangeable.
Counts stay 28/81.

## Remaining work

- The `$4F` real-core mutant harness (`tests/integration/geargrafx_dev_mul16s.py`)
  is bank6-aware at this HEAD and passes (27/27 mutants rejected, including the
  body-layer P mutants and the external dispatcher P contract; see its module
  doc). The earlier note that it still assumed a direct bank0 body is historical.
- The guard's compare values are re-derived from the linked prologue
  (`CPX #$08`/`#$0C`/`#$F8` for `$41`/`$4F`; `$44` keeps `#$05`/`#$FC`) and
  pinned by the host verifier (`_verify_sp_guard`). The real-core boundary
  suite now covers both ends: `$41` `$0B`/`$0C`/`$FA`/`$FB`/`$FC`, `$4F`
  `$0E`/`$0F`/`$10`/`$FA`/`$FB`/`$FC`, the explicit `$FC-$FF` and wrapped
  `$00-$03` rejects, and the `$44` normal/reject regression (MA_SQRT).
- The 18 ROM pins (G5 stub-default family, `g5-expg-full`, and
  `default-ipl-loader`) were re-pinned to the Owner-approved candidates in
  PR #1241 comment 7740991950; `tools/rom_pins.py check --rebuilds 2` now
  reports 18/18 match. The default-image SHA pin
  (`tests/host/test_696_default_image_hash.py`) passes at the same HEAD.
- ABI stays UNVERIFIED; the bank6 path has synthetic pinned-core coverage only
  (no hardware run).
