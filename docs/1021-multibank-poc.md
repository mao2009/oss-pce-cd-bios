# Issue #1021 Wave2 multibank PoC (slot $3F MA_MUL8U)

Experimental profile only. Bank0 common dispatcher (MPR7 fixed, MPR6 temporary) + Bank1 body.
Default DEV ROM unchanged. release_eligible=false. API entry $E0BD unchanged.

## Stack precondition

Dispatcher entry requires `S >= $0B` (experimental-only). The dispatcher
performs 4 stack saves (`php`/`pha`/`phx`/`pha` for P/A/X/MPR6; Y passes
through untouched) plus one balanced transient push and the `jsr $C000`
return address (2 bytes) before the bank1 body runs, and the
body itself requires `S >= $05` at its own entry. Hence body entry
S = dispatcher entry - 6, so dispatcher entries with `S = $05..$0A` would wrap
and are unsupported in this profile. The normal single-bank DEV ROM keeps its
own `S >= $05` contract (body linked directly, no dispatcher overhead); the
`$0B` requirement applies only to `multibank-experimental` calls through
`$E0BD` and must be met before any dispatcher-based call is promoted.

## MPR6 / register preservation (stack-only)

The dispatcher saves caller `A` (multiplicand), `X` (multiplier), `P`, and
`MPR6` on the stack page only (`Y` passes through untouched and is preserved
by the body); it never uses `$20FE` or any fixed RAM cell, so
the CD-read input cell (`IN_DL`/`IN_BASE_HI`/`CBLK_LO`) is unchanged across the
call. Body inputs are restored from stack slots via `TSX`-indexed loads before
`jsr $C000`; after return the results (`A`=low, `X`=high) are held on the stack
while `MPR6` is restored, then popped back. `Y`/`P` follow the existing body
contract (body `PHY`/`PHP` ... `PLY`/`PLP`). Interrupts are masked (`SEI`) only
across the MPR6 switch window and the caller flags (incl. `I`) are restored by
the final `PLP`.

## Verified domain (real-core proof scope)

- `MPR1` = work RAM (`$F8`) is a caller precondition, validated by the harness
  before `JSR`; `MPR1` != `$F8` is out of contract.
- Verified domain is T=0, I=1 (guest enters with `SEI`; `T` never set). The
  dispatcher and body contain no block-transfer instructions (`TIA/TDD/TII`/
  `TIN`/`TAI`), enforced by a static host check; `ADC` and other T-sensitive
  data-path instructions are *not* excluded and remain correct only inside
  the verified T=0 domain.
- T=1 entry and IRQ reentrancy across the switch window are explicitly
  UNVERIFIED and stay in #1024. Nothing in this PoC claims T=1 safety.

## Bank-map ledger (Lane C, Refs #1020)

`spec/multibank_map.json` (schema_version 1) is the machine-readable
ledger. Each slot records `bank`, `dispatcher` (always bank0), `body`,
`entry` (the slot's `$E000`-table address), and `body_start` (the fixed
`jsr` target inside the slot bank window). Each bank records `role`,
`window` (exactly one 8 KiB CPU window), and `mpr`. `shared_routines.bank0`
lists the only bank0 routines extra-bank bodies may call. It is empty for the
`$3F` PoC (that body makes no bank0 calls) and lists `div16u_finish` once the
`$42` body is banked (see the `$42` migration section). An entry is either a ca65 symbol name
(the current contract) or a legacy pinned `0x` address. A named routine is
resolved from the linked bank0 label output at build time -- the map never
pins its number -- and a bank body `.import`ing it is linked against a
generated no-bytes object that exports the resolved absolute symbol. A body
may not import anything not listed in the map, and an undefined, duplicated,
or out-of-bank0-window routine is refused. The structural verifier
(`tools/build_multibank_experimental.py`) enforces the ledger for every
mapped slot and covers all 32 ROM banks; see
`tests/host/test_multibank_ledger_lanec.py` and
`tests/host/test_1020_shared_routine_symbols.py` for the RED cases.

## Bank0 shared-routine symbol path (#1020 unit (a))

A bank body may call a bank0 routine because MPR7 always maps bank0 at
`$E000-$FFFF`; only MPR6 is switched by the dispatcher. The linker path is:

1. `shared_routines.bank0` names the allowed routines (ca65 global names).
2. The bank0 link emits `-Ln` labels; `parse_bank0_labels()` reads the
exported `al AAAAAA .name` records.
3. `resolve_shared_routines()` binds each name to that linked address and
refuses an undefined name, a duplicate name, or an address outside the
bank0 window. No address is ever pinned in the map.
4. `render_shared_symbols_source()` emits a no-bytes object exporting the
resolved absolute symbols; it is assembled with `ca65 -D name=$ADDR` (values
from the link) and linked into every extra bank. A body `.import` then
resolves at ld65 time. `-D` alone cannot be used on the body: ca65 refuses
`-D` together with `.import` for the same symbol.
5. `check_body_shared_imports()` is a fast source-level diagnostic for body
`.import`/`.importzp` directives, and ld65 failures for a duplicate external
definition or an unresolved external are mapped to `ValueError`.
6. `check_bank_linked_imports()` is the authoritative gate. It parses the
linked bank's ld65 map and requires every external to be a mapped bank0
routine, defined by the generated shared object, and linked at exactly the
bank0-resolved address. A source scan cannot see `.include`, `.if`, or an
import resolved from another object in the same bank; the map can, because it
is generated from the assembled objects. The map's export address is also the
independent counterpart to the bank0 label file, so a name is only trusted
when both agree (R2). `parse_ld65_map_exports()` reads both entries on an
ld65 export line (the linker prints two per line) and refuses a truncated or
malformed second entry instead of ignoring it. The import definer is matched
on ld65's module name: `PrintImportMap()` prints `GetObjFileName()`, and
`GetModule()`/`FindName()` strip the directory, so the expected object is
compared by file name, not argv path (#1209). Shared-routine names are
validated with `fullmatch`, so a trailing newline cannot inject a second line
into the generated `.export` (R3).

Stack/IRQ/flags for a cross-bank call: `JSR`/`RTS` and `JMP` do not change
MPR7, so no bank switch or MPR save/restore is needed; the return address
stays a bank-body-window address and executes with MPR6 still selecting the
body bank. The dispatcher has already executed `SEI` and does not restore the
caller's `I` until after the body returns, so a bank0 routine is entered with
IRQs masked (I=1); IRQ reentrancy across the call is therefore not part of the
verified domain. Flags are whatever the bank0 routine's own contract leaves
(`JSR`/`RTS`/`JMP` do not touch P), and the tail's `PLP` restores the caller's
saved P. Stack cost is the routine's own documented cost plus the 2-byte
return address for `JSR`; a **tail** call must use `JMP` so the existing
frame (and the final `RTS`) is unchanged. `div16u_finish` is a shared tail,
not a callable entry: it pops the frame established by the division body.

Acceptance criteria for the follow-up `$42` migration (separate PR) --
status: implemented on `feat/mb42-ma-div16s` (DEV ONLY):

- `$42` body lives in its own bank and reaches `div16u_finish` with `JMP`
  (never `JSR`), proved structurally, so the stack frame is unchanged;
- `shared_routines.bank0` lists `div16u_finish` by name and the build
  resolves it from the linked bank0 labels (no pinned address);
- `$42` A/X/Y/P contract (C/V/N/Z) is preserved and re-proved by host tests;
- the `$42` body takes the divisor from, and writes the remainder back to,
  the public caller's argument frame (`$2110/$2111` at its own `X`), never the
  dispatcher's saved area (`$210A` MPR6, `$210B` X, `$210C` A, `$210D` P,
  `$210E/$210F` return). Slots are derived from the linked frames by
  `_verify_slot42_body_frame`, not listed literally. Real-core run through
  the public `$E0C6` entry: `tests/integration/geargrafx_multibank_42.py`
  (signed cases, divide-by-zero, overflow, C/V/N/Z, caller I/D, Y, MPR6/SP
  restore, SP `$11` minimum, `$43` tail regression; pre-fix RED detected as an
  MPR6 restore leak);
- `$43` keeps the single copy of `div16u_finish`;
- bank0 OVERRIDES headroom is >= 62 B in `multibank-experimental`, the
  `$E800` floor is intact, ABI stays `UNVERIFIED`, `release_eligible: false`.

Measured from linker output (pinned cc65 `71746c82`, multibank-experimental
debug), re-measured at head `049ba02c` for this note. `origin/main` in this
table is `46aabddd` (the branch was rebased onto it; the multibank profile
sources are unchanged from the earlier `904e6448` baseline, so the baseline
numbers are identical).

Bank0 whole-bank usage (8 KiB window `$E000-$FFFF`, from `summarize_bank`):

| | used | free |
|---|---|---|
| before | 2050 B | 6142 B |
| after | 1847 B | 6345 B |

Bank0 `OVERRIDES` region extent and distance to the `$E800` overlay floor
(from the ld65 `OVERRIDES` segment record):

| | extent | size | free to `$E800` |
|---|---|---|---|
| before | `$E21A-$E800` (exclusive) | 1510 B | 0 B |
| after | `$E21A-$E735` (exclusive) | 1307 B | 203 B |

Extra-bank usage after migration: bank1 42 B, bank2 40 B, bank3 181 B,
bank4 288 B (each 8192 B capacity).

Components: `$42` body 288 B moved to bank4; `$42` bank0 dispatcher 85 B
(`FAR_RESULT_P`; 84 B before the fourth `INX` of `a7b0d881`);
`bank0_shared.o` emits no bytes (it exports the `div16u_finish` address
resolved from the linked bank0 labels, `$E4E9`). Measured net bank0 release
= 2050 - 1847 = 203 B (= 1510 - 1307 = 203 B). The normal DEV profile ROM
is byte-identical (`537d575a...`, the `dev-only-not-compatible-syscard3.pce`
artifact built by `python3 tools/build_rom.py --mode debug`; sizes are
unchanged at the final HEAD of this branch).

## What the experimental profile guarantees (and does not)

The static verifier pins the exact linked placement, not just the
ledger declarations:

- MPR number vs logical window: each bank window must start at
  `mpr * $2000` (MPR6 `<->` `$C000`, MPR7 `<->` `$E000`); MPRs are unique.
  Changing bank1 to MPR5 (or moving its window) is refused even though
  the linked bytes are unchanged.
- Physical bank vs dispatcher switch target: every adjacent
  `lda #bank; tam` pair in the dispatcher must name a declared bank
  whose ledger MPR matches the switched register, and at least one must
  target the slot's own bank. A dynamic `tam` restore (no immediately
  preceding `lda #imm`) is statically checked to target the contract
  MPR only; the restored bank value remains runtime-proven, not
  statically proven by this check.
- Linked CODE vs ledger: each body bank's linked CODE segment must start
  exactly at its ledger window start and fit inside it; the body entry
  must be the linked `api_slot_XX` label on a real instruction boundary.
- Control transfers: the dispatcher is straight-line by construction
  (W5-03 ordering proof precondition) - only the single JSR to the
  ledger body_start and a terminal RTS are allowed; any
  branch/jmp/bsr/bbr/bbs/rti/brk or non-terminal RTS is rejected
  fail-closed. In bodies, every direct JMP/JSR/branch target must land
  on a linked instruction (intra-bank) or on a declared shared routine
  that is itself linked bank0 code. Indirect JMP/JSR is unjustified in
  this profile and is rejected, not accepted. Bodies contain no
  `tam`/`tma`: only the dispatcher switches banks.

Not proven here: T=1 behavior, IRQ reentrancy across the switch window,
and the dynamic MPR restore value (see the real-core harness in
`tests/integration/geargrafx_multibank_3f.py`, issue #1024).
