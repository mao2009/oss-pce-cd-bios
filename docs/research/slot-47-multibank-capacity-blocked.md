# Slot $47 MA_ATNI multibank placement: BLOCKED on bank0 capacity

**Status: BLOCKED_CAPACITY. No map entry, no ROM wiring, no normal bank0 change.**
Genuine reference ABI remains UNKNOWN; this ROM stays DEV only (`release_eligible: false`).

Owner decision: place $47 in the multibank layout, do not accept the 23 B
bank0 headroom left by direct single-bank wiring, and do not re-baseline
pinned images. This note records why that cannot be completed without a
capacity decision, and what is already prepared.

## Measured bank0 budgets (base 4c169997, pinned cc65)

| Profile | OVERRIDES extent | Headroom below `$E800` |
|---|---|---|
| `multibank-experimental` (`spec/multibank_map.json`, slots `$3F`/`$34`/`$45`) | `$E21A-$E800` | **0 B** |
| normal DEV / `dev-multibank` (`spec/multibank_map_dev.json`, slots `$3F`/`$45`) | `$E215-$E7F8` | **8 B** |

An earlier measurement at `3588f93c` recorded the normal DEV profile as
`$E21F-$E7B0` (**80 B**); later merged API overrides consumed that space. The
experimental extent is unchanged. `make dev-rom` prints the same normal-DEV
number as `headroom_to_overlay 8`.

A per-slot Bank0 dispatcher is 62 B (`far_call.inc`, non-carry). Wiring a
slot into the map also replaces its 5-byte fallback stub (`LDX #slot; JMP
api_unimplemented`), so the net bank0 cost is 57 B: the normal DEV profile is
**short by 49 B** (57 - 8) and the experimental profile by 57 B. Direct
single-bank wiring of the body has the same 57 B net cost.

## Why it is blocked

- Experimental profile: adding the 62 B dispatcher makes
  `verify_multibank` reject the build (`OVERRIDES extent ... erodes $E800
  overlay floor`). The floor is a hard invariant, not a test to relax.
- Normal DEV profile: 8 B headroom cannot hold the 57 B net cost, so the
  `$E800` floor check (`src/bank0.cfg` / `verify_multibank`) would fail. Even
  at a larger budget, wiring changes the normal DEV image and therefore the
  pinned DEV/G5/IPL image hashes and linked-layout baselines. Re-baselining
  those is explicitly forbidden by the task.

## Options (all need an Owner/supervisor decision)

1. Approve a capacity-companion migration: move an existing large bank0
   override to its own bank in the same change (net bank0 shrinks). This is a
   second-slot migration with its own proof and is NOT approved here.
2. Approve adding $47 to `spec/multibank_map_dev.json` and re-baselining the
   normal DEV image pins (contradicts the current "do not re-baseline" rule).
3. Leave the prepared artifacts unlinked (this change).

## Unblock condition

An Owner-approved capacity-companion migration or an Owner-approved bank0
budget change. `tests/host/test_1020_mb_slot47_prepared.py` pins both
profiles fail-closed: `test_normal_dev_bank0_headroom_is_smaller_than_the_net_body_cost`
fails once normal DEV headroom reaches the 57 B net cost, which is the signal
to start integration rather than a silent overflow.

When unblocked, the remaining steps are:

1. add `47` to the chosen map with its own bank (planned bank 4) and the bank cfg;
2. move `tests/fixtures/mb47/multibank_dispatcher_47.s` into `src/trampoline/`
   and wire `tests/fixtures/mb47/slot_47_bank4.s` through the map;
3. register the stack bound (dispatcher `$07` / body `$01`) in
   `tests/host/test_wave4_laneB_dispatcher.py`;
4. extend `tests/host/test_1020_mb_slot47_prepared.py` to the linked build and
   replace the capacity-blocked assertions;
5. re-baseline the pinned DEV/G5/IPL images only with byte-diff confinement
   evidence, and sync counts only if a ledger state actually changes;
6. add a pinned-Geargrafx real-core case (`tests/integration/geargrafx_dev_atni.py`)
   and record `real_core_evidence`; the genuine ABI stays UNVERIFIED and
   `release_eligible` stays `false`.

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
