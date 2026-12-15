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
= `s-6`. The plain `far_call.inc` instance (no `FAR_SP_GUARD`, no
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

No runtime SP guard is added in this change (no concrete destructive case is
proven here). Recorded for the separate guard decision, in caller-SP-before-JSR
terms: `$41` measured `$0C` (dispatcher entry `$0A`, body entry `$04`, deepest
S = body entry - 4 = `$00`), `$4F` measured `$0E` (dispatcher entry `$0C`, body
entry `$06`, deepest S = `$00`) versus the conservative `$4F` floor `$10`
(dispatcher entry `$0E`, body entry `$08`). The conservative `$10` is kept
provisionally (Owner ruling 3.A) and is distinguished from the measured `$0E`.
Below these floors the pushes wrap through `$FF`; rejection is a separate
API-by-API decision (Owner ruling 4.A) and is not implemented here.

## Measured result (pinned cc65 71746c82, debug profile)

`python3 tools/build_rom.py --mode debug` with both map entries:

| | bank0 used | headroom to `$E800` | bank6 used |
|---|---|---|---|
| before | 2107 B | 46 B | 0 B |
| after | 2016 B | 137 B | 217 B |

Net bank0 release **91 B** (`2107 - 2016`), matching the inventory's
`215 - 124` estimate for the `$41`+`$4F` pair. Counts stay 28/81.

## Remaining work

- The default-image SHA pin (`tests/host/test_696_default_image_hash.py`) and
  the `$4F` real-core mutant harness (`tests/integration/geargrafx_dev_mul16s.py`)
  still assume the direct bank0 body: the harness resolves the `$4F` window
  with an `$E000` base and its mutant byte patterns name the direct operand
  offsets. Both need a follow-up update for a bank6 body; they are RED in this
  change and are reported, not silently re-pinned.
- No runtime SP guard is added (Owner rulings 3.A/4.A); the recorded floors
  above are the input to that separate decision.
- ABI stays UNVERIFIED; no real-core run of the bank6 path was made here.
