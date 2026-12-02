# Issue #1020 formal multibank migration contract

Formal migration plan for the Issue #1021 Wave2 multibank PoC
(slot $3F `MA_MUL8U`). This document is a **contract/design record only**:
it changes no build input, no table entry, and no ROM byte.
The normal DEV ROM path is unchanged by this document.

Status: ABI `UNVERIFIED`, reference ABI VERIFIED **0/81**,
reference JSR permitted **0/81**, `release_eligible: false`.
Nothing in this document promotes any experimental call condition
to normal DEV, and nothing here claims ABI VERIFIED (stays UNVERIFIED, 0/81).

## 1. Bank roles

- **Bank0 — common.** CPU window `$E000-$FFFF` under MPR7. Owns the API
  table (`$E000` entries, e.g. `$E0BD`), boot, vectors, and one
  per-slot trampoline dispatcher under `src/trampoline/`.
  Linked by `src/bank0.cfg` (`ROM0`, OVERRIDES below the `$E800`
  diagnostic probe overlay floor).
- **Extra banks — API bodies.** Each extra bank owns slot bodies only,
  never the API table, boot, or vectors. Bank1 (PoC precedent) is the
  `$C000-$DFFF` window under MPR6 holding the slot `$3F` body,
  linked by `src/bank1.cfg` (`CODE` at `$C000`).
  Further banks follow the same rule: one window, one MPR, bodies only.

## 2. Slot-to-bank mapping management

- `spec/multibank_map.json` remains the machine-readable slot-to-bank
  record. Its current `profile` stays `multibank-experimental`; it is
  **not** promoted to the normal DEV profile by this document.
- Formal migration extends the map one reviewed slot at a time
  (schema stays `schema_version 1` until a sub-issue explicitly
  justifies a version bump). Each new slot entry records
  `bank`, `dispatcher`, `body`, and `entry`, and the structural
  verifier must keep refusing any layout the map does not declare.
- Existing API entries keep their addresses (e.g. slot `$3F` stays
  at `$E0BD`). Adding a bank never renumbers the `$E000` table.

## 3. Common dispatcher approach

- Every migrated slot gets a Bank0 trampoline following the PoC
  pattern (`src/trampoline/multibank_dispatcher.s`): MPR7 stays on
  bank0, the target MPR is switched temporarily, the body is entered
  with `jsr` to the fixed body window start, and exactly one return
  path restores the MPR before `rts`.
- The dispatcher performs stack-page saves only (never `$20FE` or any
  fixed RAM cell), so call-irrelevant state such as the CD-read input
  cell is unchanged across the call.
- The `$E0BD`-style table entry must keep pointing at the Bank0
  dispatcher, never directly at an extra-bank body; the verifier
  keeps enforcing this (`entry == dispatcher`, dispatcher inside the
  Bank0 body below the overlay floor, exactly one `jsr` to the body
  window start on an instruction boundary).

## 4. MPR/stack/return contract

- MPR management: the dispatcher saves the target MPR on the stack
  (`tma6`/`pha`), switches it to the body bank (`tam6`), and restores
  it from the stack before return. MPR7 (bank0) is never switched.
  `MPR1` = work RAM (`$F8`) remains a caller precondition.
- Stack precondition: the PoC proves `S >= $0B` at dispatcher entry
  (experimental-only) with `S >= $05` at the body entry. Formal
  migration keeps the normal single-bank DEV contract (`S >= $05`,
  body linked directly) and keeps the `$0B` overhead scoped to
  dispatcher-based calls until a sub-issue re-proves a tighter bound.
- Register preservation: `Y` passes through untouched (dispatcher never
  writes `Y`; the body preserves it), `P`/`A`/`X`/target-MPR travel on
  the stack, and leftover save slots are dropped without popping into
  `A`/`X`/`Y`. Results are stashed on the stack across the MPR restore
  and reloaded after.
- Interrupts/flags: `SEI` masks only the MPR switch window; the final
  `PLP` restores the caller `P` (including `I`). Verified domain stays
  T=0, I=1 (guest enters with `SEI`); block-transfer instructions stay
  excluded by static check; T=1 entry and IRQ reentrancy across the
  switch window remain UNVERIFIED (tracked in #1024).
- Return: the `jsr`/`rts` return address is a logical bank0 address
  (MPR7 fixed), so indexed stack restoration stays valid even when the
  caller issued `jsr` from the body window; MPR restore precedes `rts`.

## 5. Invariants this migration must not change

- Normal DEV ROM bytes: unchanged (formal work lands in the
  experimental profile until a sub-issue proves promotion).
- Image size 256 KiB fixed; `$E800` overlay floor intact
  (OVERRIDES extent must stay below it).
- WRAM ALLOW/DENY contract unchanged.
- Owner-approved DEV_CALLABLE 0, reference ABI VERIFIED 0/81,
  reference JSR permitted 0/81, `release_eligible=false`, ABI UNVERIFIED.

## 6. Migration breakdown (proposals, not filed)

The formal migration splits into small independently verifiable
sub-issues (recorded in the lane report, filed only with supervisor
approval). This document is step 1 (contract record + host guard);
it is independently verifiable via
`tests/host/test_1020_multibank_formal.py` and changes no ROM byte.
