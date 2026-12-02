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
lists the only bank0 addresses extra-bank bodies may call (empty for the
PoC: the body makes no bank0 calls). The structural verifier
(`tools/build_multibank_experimental.py`) enforces the ledger for every
mapped slot and covers all 32 ROM banks; see
`tests/host/test_multibank_ledger_lanec.py` for the RED cases.
