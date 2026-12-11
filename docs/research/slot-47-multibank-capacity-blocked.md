# Slot $47 MA_ATNI multibank placement: BLOCKED on bank0 capacity

**Status: BLOCKED_CAPACITY. No map entry, no ROM wiring, no normal bank0 change.**
Genuine reference ABI remains UNKNOWN; this ROM stays DEV only (`release_eligible: false`).

Owner decision: place $47 in the multibank layout, do not accept the 23 B
bank0 headroom left by direct single-bank wiring, and do not re-baseline
pinned images. This note records why that cannot be completed without a
capacity decision, and what is already prepared.

## Measured bank0 budgets (base 3588f93c, pinned cc65)

| Profile | OVERRIDES extent | Headroom below `$E800` |
|---|---|---|
| `multibank-experimental` (`spec/multibank_map.json`, slots `$3F`/`$34`/`$45`) | `$E21A-$E800` | **0 B** |
| normal DEV / `dev-multibank` (`spec/multibank_map_dev.json`, slots `$3F`/`$45`) | `$E21F-$E7B0` | **80 B** (`$50`) |

A per-slot Bank0 dispatcher is 62 B (`far_call.inc`, non-carry). Wiring a
slot into the map also replaces its 5-byte fallback stub (`LDX #slot; JMP
api_unimplemented`), so the net bank0 cost is 57 B: the 62 B body leaves 23 B
in the normal DEV profile, while the gross 62 B measured against the current
extent leaves 18 B. Multibank placement therefore does not by itself create
bank0 room.

## Why it is blocked

- Experimental profile: adding the 62 B dispatcher makes
  `verify_multibank` reject the build (`OVERRIDES extent ... erodes $E800
  overlay floor`). The floor is a hard invariant, not a test to relax.
- Normal DEV profile: 80 B headroom fits the dispatcher (18 B left), but it
  changes the normal DEV image and therefore the pinned DEV/G5/IPL image
  hashes and linked-layout baselines. Re-baselining those is explicitly
  forbidden by the task.

## Options (all need an Owner/supervisor decision)

1. Approve a capacity-companion migration: move an existing large bank0
   override to its own bank in the same change (net bank0 shrinks). This is a
   second-slot migration with its own proof and is NOT approved here.
2. Approve adding $47 to `spec/multibank_map_dev.json` and re-baselining the
   normal DEV image pins (contradicts the current "do not re-baseline" rule).
3. Leave the prepared artifacts unlinked (this change).

## Unblock condition

An Owner-approved capacity-companion migration or an Owner-approved bank0
budget change. When unblocked, the remaining steps are: add `47` to the
chosen map with its own bank (planned bank 4), add the bank cfg, move
`tests/fixtures/mb47/multibank_dispatcher_47.s` into `src/trampoline/` and
`tests/fixtures/mb47/slot_47_bank4.s` into the map, register the stack bound
(dispatcher `$07` / body `$01`) in
`tests/host/test_wave4_laneB_dispatcher.py`, and extend
`tests/host/test_1020_mb_slot47_prepared.py` to the linked build.

## Prepared artifacts (unlinked)

- `tests/fixtures/mb47/slot_47_bank4.s` -- the 62-byte LIMITED ATNI body in `CODE`
  (unreferenced bank source; the build ignores it until mapped).
- `tests/fixtures/mb47/multibank_dispatcher_47.s` -- the `$47` dispatcher
  instance (`FAR_BANK = 4`, stack bound derivation in its header).
- `tests/host/test_1020_mb_slot47_prepared.py` -- model/body byte identity,
  stack-bound derivation from assembled bytes, MPR6 save/switch/restore and
  no-WRAM checks, and the capacity-blocked regression.

## Evidence boundaries

Host-only source/assembly checks. No linked ROM, no real core, no boot, no
ABI verification, no compatibility claim. `host_evidence` in
`spec/dev_implementations.json` records the prepared-body test only; the
ledger keeps `implementation: null` because the ordinary DEV ROM links no
`src/overrides/slot_47.s` (the ledger schema ties `implementation` to that
path).
