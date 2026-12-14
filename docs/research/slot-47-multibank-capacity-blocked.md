# Slot $47 MA_ATNI multibank placement: BLOCKED on bank0 capacity

**Status: IMPLEMENTED (DEV only, OVERRIDES_HI).** Slot $47 MA_ATNI is now a real DEV-only override in OVERRIDES_HI ($FF7A, 62 B, both profiles). Genuine ABI remains UNKNOWN; release_eligible false. Shared OVERRIDES_HI placement fixed by #1217 (origin/main a9965ce2): fixed absolute start $FF7A in all profiles.
Genuine reference ABI remains UNKNOWN; this ROM stays DEV only (`release_eligible: false`).

Owner decision: place $47 in the multibank layout, do not accept the 23 B
bank0 headroom left by direct single-bank wiring, and do not re-baseline
pinned images. This note records why that cannot be completed without a
capacity decision, and what is already prepared.

## Measured budgets after #1215 (origin/main 0b535ab1, pinned cc65)

Re-measured on this branch after merging origin/main (#1215 moved $42
MA_DIV16S to bank4). The prepared $47 body is 62 B and the bank0 dispatcher
is 62 B (net 57 B after replacing the 5-byte fallback stub).

| Profile / region | Extent or usage | Free / headroom |
|---|---|---|
| `multibank-experimental` bank0 `OVERRIDES` | `$E21A-$E735` | **203 B** (was 0 B) |
| normal DEV bank0 `OVERRIDES` | `$E215-$E7F8` | **8 B** |
| experimental bank4 (slot $42 body) | 288 B used | **7904 B** free |
| normal DEV bank4 | not linked | n/a |
| bank0 `OVERRIDES_HI` tail (new APIs only) | `$FF7A-$FFF5` | **124 B** total (62 B used by $47; 62 B free) |

An earlier measurement at `3588f93c` recorded the normal DEV profile as
`$E21F-$E7B0` (**80 B**); later merged API overrides consumed that space. The
experimental extent is unchanged. `make dev-rom` prints the same normal-DEV
number as `headroom_to_overlay 8`.

A per-slot Bank0 dispatcher is 62 B (`far_call.inc`, non-carry). Wiring a
slot into the map also replaces its 5-byte fallback stub (`LDX #slot; JMP
api_unimplemented`), so the net bank0 cost is 57 B: the normal DEV profile is
**short by 49 B** (57 - 8). The experimental profile has 203 B headroom,
so after the 57 B net cost the residual is **146 B** (203 - 57); it is not
short. Direct single-bank wiring of the body has the same 57 B net cost.

## Why it is still not promoted

- Experimental profile: bank0 now has 203 B of headroom, enough for the 62 B
  $47 dispatcher, so the hard `$E800` floor is no longer the blocker there.
  Promotion still needs an Owner placement decision and image re-baseline
  evidence.
- Normal DEV profile: 8 B headroom cannot hold the 57 B net cost, so the
  `$E800` floor check (`src/bank0.cfg` / `verify_multibank`) would fail.
  The OVERRIDES_HI tail is the non-conflicting candidate for a single-bank
  body, but it is reserved for NEW APIs only and is not additive with the
  203 B experimental bank0 release.
- Even where capacity fits, wiring changes the DEV image and therefore the
  pinned DEV/G5/IPL image hashes and linked-layout baselines. Re-baselining
  those is explicitly forbidden by this task.

## Options (all need an Owner/supervisor decision)

1. Experimental multibank: add slot $47 to `spec/multibank_map.json` with its
   own bank (planned bank 4), reusing the prepared body/dispatcher. Bank0
   now has 203 B headroom, so the dispatcher fits; bank4 has 7904 B free.
   Normal DEV remains blocked unless option 2 or 3 is also approved.
2. Single-bank new-API placement in the `OVERRIDES_HI` tail (`$FF7A-$FFF5`,
   124 B total). Historical pre-#1217 builds described this tail as `$F005-$FFF5`
   (4081 B) because OVERRIDES_HI followed BOOT; that era is superseded. Slot $47 is absent from
   `EXISTING_OVERRIDE_SLOTS`, so it is eligible. This uses no bank4 space and
   no bank0 `OVERRIDES` headroom, but it is not additive with the 203 B
   experimental release and needs its own placement/pin decision.
3. Capacity-companion migration: move an existing large bank0 override to its
   own bank, shrinking normal DEV bank0 enough for the 57 B net cost. This is
   a second-slot migration with its own proof and is NOT approved here.
4. Leave the prepared artifacts unlinked (current state).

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

Linked DEV ROM and real-core evidence now exist. Host checks plus pinned Geargrafx
real-core run (`tests/integration/geargrafx_dev_atni.py`) are recorded in
`spec/dev_implementations.json` (host_evidence and real_core_evidence). The shared
OVERRIDES_HI placement issue (#1216) remains an external dependency for the loader/
experimental rebuild; no per-API workaround is applied here.
