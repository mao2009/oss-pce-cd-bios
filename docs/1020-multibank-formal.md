# Issue #1020 formal multibank migration contract

Formal migration plan for the Issue #1021 Wave2 multibank PoC
(slot $3F `MA_MUL8U`). This document is a **contract/design record only**:
it changes no build input, no table entry, and no ROM byte.
Since [#1106](https://github.com/mao2009/oss-pce-cd-bios/pull/1106) the normal DEV ROM is built with the `dev-multibank` profile, so "normal DEV" is already multibank; this document still promotes nothing new.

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
  never the API table, boot, or vectors. Banks are the `$C000-$DFFF`
  window under MPR6, linked by `src/bankN.cfg` (`CODE` at `$C000`).
  `spec/multibank_map.json` (experimental) maps `$3F`→bank1, `$34`→bank2,
  `$45`→bank3; the normal DEV map (`spec/multibank_map_dev.json`) maps
  `$3F`→bank1 and `$45`→bank3. Further banks follow the same rule:
  one window, one MPR, bodies only.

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
- Stack precondition (current-PoC contract only, not unconditional for all
  future APIs): three distinct levels. The original caller needs `S >= $0D`
  at its own call site: the caller `jsr` to the Bank0 dispatcher pushes 2
  return bytes, so the dispatcher observes `S = caller S - 2`. Dispatcher
  entry needs `S >= $0B` (experimental-only). Body entry needs `S >= $05`
  (5 pushes, indexed `$21xx,X` without wrap; dispatcher net cost before the
  body runs is 4 stack saves plus the `jsr`, i.e. 6 bytes, so dispatcher
  entry `S >= $0B` implies body entry `S >= $05`). Formal migration keeps
  the normal single-bank DEV contract (`S >= $05`, body linked directly)
  and keeps the `$0D`/`$0B` overhead scoped to dispatcher-based calls until
  a sub-issue re-proves a tighter bound. Future APIs must re-prove their
  own stack bounds; these levels are not unconditional. The `$0D`/`$0B`
  figures above are the `$3F` dispatcher's; per-slot dispatchers differ
  (for example `$34` is `$0A` dispatcher / `$04` body and `$45` is `$08`
  dispatcher / `$02` body). See `src/trampoline/multibank_dispatcher_*.s`.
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
- Return (two distinct paths; current-PoC contract only, not unconditional
  for all future APIs): (1) API body -> Bank0 dispatcher return: the
  dispatcher `jsr` to the fixed body window start stacks a logical bank0
  address (the dispatcher lives in `$E000-$FFFF` under fixed MPR7), so the
  body `rts` returns to the dispatcher even while MPR6 still selects the
  body bank. (2) Bank0 dispatcher -> original caller return: the caller
  `jsr` to the dispatcher stacks a logical address in the *caller* window
  -- a caller in `$C000-$DFFF` stacks an address in that window, not a
  bank0 address. Only the dispatcher->body `jsr` stacks a bank0 address.
  The dispatcher restores MPR6 from the stack before its own `rts`, so
  that `rts` returns to the original caller bank/window. Indexed stack
  restoration stays valid because each `rts` consumes the address its own
  `jsr` stacked; MPR restore precedes the dispatcher `rts`.

## 5. Invariants this migration must not change

- Normal DEV ROM bytes: this document changes none. The normal DEV image
  is already multibank (`spec/multibank_map_dev.json`: `$3F` in bank1,
  `$45` in bank3); promoting any further slot still requires a sub-issue
  proof and the #1020 review gates.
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

## 7. Bank0 tail capacity (`OVERRIDES_HI`)

Bank0 has a second, independent capacity region above the diagnostic probe
overlay: `BOOT` is fixed at `$F000` and `VECTORS` at `$FFF6`. `src/bank0.cfg`
declares an optional `OVERRIDES_HI` segment after `BOOT`; `tools/build_rom.py`
accepts it for NEW API bodies only, and `tools/multibank_link.py` counts it in
the bank0 usage record.

### 7.1 Capacity is measured, not assumed

`$FFF6 - $F005 = 4081 B` is the **nominal** tail: the gap only while `BOOT` is
the 5-byte reset marker. The **usable** tail is measured per profile from the
linked map as `VECTORS_start - (BOOT_end + 1)`, so any `BOOT` growth reduces it.
Measured at this change (both profiles have the 5-byte marker):

| Profile | `OVERRIDES` below `$E800` | `BOOT` | Nominal tail | Measured usable tail |
| --- | --- | --- | --- | --- |
| normal DEV (`dev-multibank`) | ends `$E7F7`, 8 B headroom | `$F000-$F004` | 4081 B | **4081 B** |
| `multibank-experimental` | ends `$E7FF`, 0 B headroom | `$F000-$F004` | 4081 B | **4081 B** |

The two rows are separate measurements: the experimental profile has no room
below the overlay, but its tail is not smaller *at this HEAD*. Neither 4081 B
figure is a guarantee - a larger `BOOT` shrinks the tail (the BOOT-heavy
overflow regression arms that), and the tail never includes `VECTORS` or the
reserved `$E800-$EFFF` overlay.

### 7.2 Existing APIs are never relocated

`spec/bank0_api_placement.json` is the independent baseline: every API that
already had a bank0 placement is listed with its approved segment. A listed API
linked into a different `OVERRIDES`/`OVERRIDES_HI` segment is refused, because a
move to the tail would raise its caller-SP bound (Owner ruling 1.A;
`docs/research/r52-api-81-table.md` §7.4/§8.4). The decision reads that
committed baseline, never the image being verified (no circular proof). A slot
absent from it is a genuinely new API and may use either segment.

### 7.3 Bounds

- The `$E800-$EFFF` probe overlay stays reserved and padding; `OVERRIDES_HI`
starts above it.
- A tail span may not overlap `BOOT` below or `VECTORS` (`$FFF6`) above; both
boundaries are checked against the linked debug info, not just the nominal
constants.
- Because the segment follows `BOOT`, a BOOT-heavy experimental image cannot
silently overlap it: the linker overflows and the build fails closed. New APIs
that use `OVERRIDES_HI` must not be leaked into an experimental image that
lacks the tail space.

This mechanism adds capacity without changing any existing API contract,
reserved region, ROM size, or safety gate. It does not promote any slot.

## 8. Experimental profile override scope

`spec/multibank_map.json` / `tools/build_multibank_experimental.py` deliberately
do not link `$30` EX_SPRON and `$31` EX_SPROFF (normal DEV overrides, Issues
#58/#59) into the multibank-experimental image. That profile is a dispatcher/
bank test image with a fixed feature set, not a full API image; bank0 has zero
headroom there. Migrating an existing body to a bank instead would raise an
existing caller-SP lower bound, which Owner ruling 1.A forbids (see
`docs/research/r52-api-81-table.md` §7.4/§8.4). The normal DEV ROM implements
both slots; the experimental image keeps their nonreturning stubs.
