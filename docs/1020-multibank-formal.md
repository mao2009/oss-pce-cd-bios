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
- **Extra banks — API bodies, data-only, or code+data.** An API-body bank owns slot bodies only,
  never the API table, boot, or vectors. Banks are the `$C000-$DFFF`
  window under MPR6, linked by `src/bankN.cfg` (`CODE` at `$C000`).
  `spec/multibank_map.json` (experimental) maps `$3F`→bank1, `$34`→bank2,
  `$45`→bank3, `$42`→bank4 and `$44`→bank5; the normal DEV map
  (`spec/multibank_map_dev.json`) maps `$3F`→bank1, `$42`→bank4,
  `$44`→bank5 and `$45`→bank3, and declares `div16u_finish` (the `$43`
  tail) as a named bank0 shared routine for the bank4 `$42` body. A bank
  explicitly declared `data_only` (§9) carries non-API data instead and is
  never an execution target; a bank declared `code_data` (§10) carries
  non-API code and data together with declared entry names. Further banks
  follow the same rule: one window, one MPR, bodies or declared content only.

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
  (for example `$34` is `$0A` dispatcher / `$04` body, `$45` is `$08`
  dispatcher / `$02` body, and `$42` is `$0D` dispatcher / `$07` body).
- `$42` caller-SP floor (Owner-approved DEV bound): Owner ruling
  2026-12-15 (PR #1254) approves `$11` as the development-stage caller-SP
  floor for `$42`; caller SP `$0B..$10` is out of contract with no
  backward compatibility. This is a development-stage bound, **not
  genuine-ABI verification**: `$42` ABI stays UNVERIFIED and the ruling
  changes no code behavior or verification state.
  See `src/trampoline/multibank_dispatcher_*.s`.
- Stack-page operand bound (#1173): the dispatcher's indexed stack
  reads are all `$21xx,X` in the `$2100-$21FF` page, which lives in
  `MPR1` (work RAM), never in the `MPR6`-switched `$C000-$DFFF` window.
  The MPR6 switch therefore does not affect their validity: every
  stack-page operand read in `far_call.inc` happens after the switch
  (`$2103,X`/`$2102,X` to ferry the body inputs, `$2100,X` afterwards).
  `$2100,X` is in-page for every 8-bit `X` (`$2100 + $FF = $21FF`). A
  nonzero base is in-page only while `X` has a proven offset from `S`.
  After `TSX`, `X = S`; a later push/pop changes `S` but not `X`, so the
  verifier tracks `X = S + k` (`k` = pushes minus pops since `TSX`) with
  HuC6280 8-bit wrap: a negative `k` (DEX without matching INX) can wrap
  `X` to a high value and is treated as unknown, not as a small bound.
  With entry `S <= $FF` and the no-wrap premise, the deepest nonzero-base
  read is `$2102,X` at `D = 5` (`k = 1`), where `X = entry_S - 4` and
  `$2102,X <= $21FD`; the earlier `$2103,X` read at `D = 4` has the same
  `X` bound (`<= $21FE`). The no-wrap premise is entry `S >= 6`, set by the
  deepest `TSX` (`D = 6`; the body `rts` pops the `JSR` return address, so
  the call frame is not counted, and the deepest nonzero-base read alone
  needs only `S >= 4`). Slots without their own caller-contract row use
  exactly this documented premise (`_DISPATCHER_ENTRY_MIN_DEFAULT`); the
  verifier never raises the premise to the push depth observed in the
  candidate dispatcher. Every per-slot bound is >= `$08` and
  `tests/host/test_wave4_laneB_dispatcher.py` pins both deepest depths.
  `TXS` from unknown `X` clears the `S` provenance, and a branch merge or
  `JSR` (the body may clobber `X`, while its `rts` leaves the continuation's
  `S` unchanged) drops the `X` relation rather than assuming the linear
  path. A backward branch is refused: the single linear pass has no proof
  for a second iteration's state. An IRQ/NMI inside the window can push below the
  TSX but cannot change the already-computed `X`; reentrancy itself remains
  UNVERIFIED (#1024).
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

- Normal DEV ROM bytes: the base document changes none. The normal DEV
  image is multibank (`spec/multibank_map_dev.json`: `$3F` in bank1,
  `$45` in bank3, since the `$44` MA_SQRT capacity migration `$44` in
  bank5 -- see `docs/research/mb44-sqrt-bank5-dev-capacity.md` -- and
  since the Lane B `$42` MA_DIV16S migration `$42` in bank4 with
  `div16u_finish` declared shared from bank0 -- see
  `docs/research/mb42-normal-dev-bank4-capacity.md`);
  promoting any further slot still requires a sub-issue proof and the #1020
  review gates.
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
overlay: `BOOT` is fixed at `$F000` and `VECTORS` at `$FFF6`, so the tail
`$F005-$FFF5` (in the normal DEV image) is free. `src/bank0.cfg` declares an
optional `OVERRIDES_HI` segment after `BOOT`; `tools/build_rom.py` accepts it
for NEW API bodies only, and `tools/multibank_link.py` counts it in the bank0
usage record.

- Existing API bodies stay in `OVERRIDES` below `$E800`. They are never moved
to the tail, because a move would raise an existing caller-SP bound (Owner
ruling 1.A; `docs/research/r52-api-81-table.md` §7.4/§8.4).
- The `$E800-$EFFF` probe overlay stays reserved and padding; `OVERRIDES_HI`
starts above it and must end below `VECTORS` (`$FFF6`).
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

## 9. Data-only banks

A bank can be declared as **data-only** when it carries non-API data and must
never be an execution target. The declaration is explicit in the map:

```json
"banks": {
  "7": {
    "role": "data_only",
    "window": "0xC000-0xDFFF",
    "mpr": 6,
    "source": "src/bank7/data_logo.s"
  }
}
```

Rules (fail-closed, `tools/build_multibank_experimental.py`):

- Bank0 is the common bank and can never be data-only.
- Only the exact role `data_only` may carry `source`; a `source` on any other
  bank is refused.
- The source is `src/bank<N>/data_<name>.s` and the directory bank must equal the
  declared bank.
- Any slot `bank`, `dispatcher` or `body` reference to a data-only bank is
  refused, and a data-only bank cannot be a `shared_routines` entry: these are
  the executable entry references the map can declare, so a data-only bank is
  never an API slot, dispatcher or API-body target.
- Its window is a full 8 KiB bank below the bank0 table window (MPR6
  `$C000-$DFFF` in the current layout). The bank cfg memory area is the
  placement contract: the verifier reads the ld65 debug records and requires
  every non-empty linked segment to lie inside the declared window, the
  first linked byte to be at the window base, and every segment's output-file
  offset (`ooffs`) to identity-map to the window (`ooffs == start - window_start`),
  so the 8 KiB file offset maps one-to-one onto the window. A matching 8192-byte
  image whose segment is linked elsewhere (for example `$A000` while the map
  declares `$C000`) or whose file offsets are reordered/load-run split is
  refused. The tests use an explicit `DATA` segment, but the check is
  address/span based, not segment-name based.
- The builder links the data bank with its own `bankN.cfg`, without the
  shared-routine object, and the verifier requires the image to be present,
  map-consistent and non-padding. It also refuses assembled instruction spans
  in the data bank (ld65 span metadata), so a data unit that emits
  instructions is not treated as data-only. API-body banks keep all existing
  dispatcher/body checks.

Guarantee scope: this is structural verification of the declaration, the link
and the existing execution paths. It does not prove that arbitrary data bytes
can never be executed (a wild jump could still reach them), and there is no
general byte disassembly or CPU execution monitor here. A segment name alone is
never treated as proof that a bank contains no executable code.

This is not "any empty or unknown bank is allowed": undeclared banks stay
`$FF` padding, and a map-named data bank without a built image is refused.

## 10. Code+data banks

A bank can be declared as **code+data** when it carries non-API executable
code and data together, distinct from an API body bank and from a data-only
bank (Issue #1266). The concrete user is the logo display unit: display code
and the logo data share one bank, so the display needs no MPR switch between
them. The declaration is explicit in the map:

```json
"banks": {
  "7": {
    "role": "code_data",
    "window": "0xC000-0xDFFF",
    "mpr": 6,
    "sources": {
      "code": "src/bank7/code_logo.s",
      "data": "src/bank7/data_logo.s"
    },
    "entries": ["logo_entry"]
  }
}
```

Rules (fail-closed, `tools/build_multibank_experimental.py`):

- Bank0 is the common bank and can never be code+data.
- Only the exact role `code_data` may carry `sources`/`entries`; those fields
  on any other role are refused, and a data-only bank may not add them (the
  data-only contract is not relaxed).
- The sources are `src/bank<N>/code_<name>.s` and `src/bank<N>/data_<name>.s`,
  both in the declared bank's own directory and distinct. `entries` is a
  non-empty list of unique ca65 symbol names: the bank's formal execution
  targets.
- Any slot `bank`, `dispatcher` or `body` reference to a code+data bank is
  refused (it is never an API slot, dispatcher or API-body target), and it
  cannot be a `shared_routines` entry. It is also never bank0, so a bank0-only
  G5 image has no dispatcher into it: G5 keeps its bank0-only contract and the
  safe path is logo omission/refusal, not execution of `$FF` padding.
- Both linked objects are resolved from ld65 debug records (module -> file ->
  line -> span -> segment) and each content kind must lie inside the declared
  window at its actual logical address; the first linked byte must be at the
  window base and every non-empty segment's output-file offset (`ooffs`) must
  identity-map to the window (`ooffs == start - window_start`), so the 8 KiB
  file offset maps one-to-one onto the window (rejecting reversed file order or
  load/run mismatches). Code and data regions may not overlap, and the data
  object may not contain assembled instruction spans.
- Every declared entry must be a linked label in that bank, an instruction
  boundary inside the code region (never the data region), and must not
  collide with a bank0 API/dispatcher/body symbol. An entry that only exists
  in another bank is refused as undeclared.
- The bank is linked self-contained (no shared-routine or external/bank
  imports) with its own `bankN.cfg`; only declared same-bank code/data-object
  references are allowed, and each imported symbol's linked address is verified
  against the definer object's extents. Provenance tracks both sources, and the
  existing per-bank SHA-256 binding and promotion gate apply unchanged.

Guarantee scope matches §9: structural verification of the declaration, the
link and the declared entries, not a CPU-execution monitor or a disassembler.
