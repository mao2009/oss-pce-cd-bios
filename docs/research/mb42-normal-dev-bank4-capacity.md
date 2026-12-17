# $42 MA_DIV16S normal-DEV bank4 migration: measured bank0 capacity release

**Status: measured on `feat/mb42-normal-dev-bank4` (DEV only). ABI
`UNVERIFIED`, `release_eligible: false`, `DEV_CALLABLE 0`, reference
`JSR 0/81`.** This is the normal DEV profile (`dev-multibank`,
`spec/multibank_map_dev.json`), not a promotion of the experimental
profile. Owner-approved Lane B independent work (Refs #1020, #76).

## What changed

PR #1215 migrated `$42` to bank4 only in the multibank-experimental
profile. This change reuses that framework in normal DEV:

- `spec/multibank_map_dev.json`: slot `$42` -> bank4 (entry `$E0C6`,
  body `$C000`), bank4 declared, and `div16u_finish` declared as a named
  bank0 shared routine;
- the existing `src/trampoline/multibank_dispatcher_42.s` instance is
  linked into bank0 `OVERRIDES` in place of `src/overrides/slot_42.s`;
- `src/bank4/slot_42_bank4.s` is linked in bank4 (`src/bank4.cfg`);
- the `$43` `div16u_finish` tail is resolved from the linked bank0 labels
  (`bank0_shared.o` emits no bytes) and stays the single copy.

No new dispatcher, bank configuration, map schema, verifier, or
promotion-gate mechanism was added.

## Measurement (pinned cc65 `71746c82`, debug mode)

Base: `origin/main ce7cb341`. Both sides rebuilt in this session from
linker output; the numbers are not inherited from the #1215 note.

### Bank0 whole-bank usage (8 KiB window `$E000-$FFFF`)

| | used | free |
|---|---|---|
| before (`ce7cb341`) | 2143 B | 6049 B |
| after | 1940 B | 6252 B |

### Bank0 `OVERRIDES` extent and distance to `$E800`

| | extent (inclusive) | size | free to `$E800` |
|---|---|---|---|
| before | `$E206-$E7F5` | 1520 B | 10 B |
| after | `$E206-$E72A` | 1317 B | 213 B |

`OVERRIDES_HI` is unchanged (`$FF7A-$FFE0`, 103 B; 21 B free to the
vectors at `$FFF6`). The `$E800-$EFFF` probe overlay stays reserved and
padding on both sides.

### Extra banks after migration (8 KiB each)

| bank | window | used | free |
|---|---|---|---|
| 1 (`$3F`) | `$C000-$DFFF` | 42 B | 8150 B |
| 3 (`$45`) | `$C000-$DFFF` | 181 B | 8011 B |
| 4 (`$42`) | `$C000-$DFFF` | 288 B | 7904 B |
| 5 (`$44`) | `$C000-$DFFF` | 105 B | 8087 B |

### Capacity released

`2143 - 1940 = 203 B` (= `1520 - 1317 = 203 B` = `213 - 10 B`).
Components, all from linker output: the `$42` body (288 B) left bank0,
the `$42` bank0 dispatcher added 85 B (`slot_42.o` `OVERRIDES` size
`0x55`), and `bank0_shared.o` emits no bytes. The 203 B is the measured
release; it is not assumed from the earlier 203/211/226 B notes.

The normal DEV ROM bytes change. The default IPL-loader image pin moved
from `f75e5356…` to `3c048315…` (`tests/host/test_696_default_image_hash.py`,
with the rebuild procedure recorded there). Byte diff of the 256 KiB
loader images: 48 runs / 1052 bytes, all confined to bank0 (772 B) and
bank4 (280 B). Zero diff bytes at or above bank0 file offset `0x800`
(`$E800-$EFFF`, BOOT, VECTORS) and zero in banks 1/2/3/5. Bank4 holds
the 288-byte `$42` body (8 bytes coincide with the previous `$FF`
padding). The bank0 delta is the removed 288-byte body, the added
85-byte dispatcher, and the resulting link shift / `JMP` operand fixups.

## $50 MA_DIV8U (69 B) capacity question -- no implementation

Quantitatively the 69-byte `$50` body now fits: 69 B <= 213 B bank0
headroom, leaving 144 B. `OVERRIDES_HI` has only 21 B free, so `$50`
would have to use `OVERRIDES`.

This is a capacity statement only. `$50` remains **frozen pending an
explicit Owner unfreeze** (commit `95422920` reverted its DEV override);
this change does not implement it, and its ABI/caller-SP contract would
need its own proof.

## ROM pin regeneration

Every image in `spec/rom_pins.json` was re-measured with
`tools/rom_pins.py check` (18/18 match). The G5 `$42` exclusion changes the
17 G5-derived pins; the default IPL-loader pin (which keeps the original
extra banks) is unchanged by that exclusion. The values are candidates:
**hash-specific Owner approval is NOT obtained** and each manifest entry
is marked `OWNER-APPROVAL-PENDING` (Owner-approved work on #76/#1020
approves the migration, not an individual hash). `generation.origin_commit`
stays `62726951`: the manifest schema and `tools/rom_pins.py` do not define
it as the build-source commit and the tool never updates it, so it records
the #1236 lineage the manifest was seeded from. It is not hand-edited on a
guess.

## Caller-SP contract (audit)

`$42` is entered through the bank0 dispatcher at `$E0C6`; the dispatcher
net cost is 6 bytes (P/A/X/MPR6 saves = 4 pushes, a transient A push balanced
by `PLA`, and the 2-byte `JSR $C000`). The body then pushes 7 bytes before
its first `TSX`.

| point | minimum S | derivation |
|---|---|---|
| dispatcher entry (`$E0C6`) | `$0D` | `STACK_BOUNDS[$42].dispatcher_entry_min` |
| body entry (`$C000`) | `$07` | `$0D - 6` = `STACK_BOUNDS[$42].body_entry_min` |
| caller after pushing divisor low/high | `$0F` | dispatcher entry + 2 |
| caller before divisor pushes / before `JSR` | `$11` | dispatcher entry + 2 divisor bytes + 2-byte `JSR` |

Before this migration `$42` was called directly at `$E0C6` (no dispatcher),
so the caller floor was body entry `$07` + the same 4-byte caller frame =
`$0B`. **Caller SP `$0B..$10` is now OUT OF CONTRACT.** The total frame is
17 bytes, so for those values the pushes wrap through `$00` and write above
the caller's SP (one byte at `$10`, six bytes `$FF-$FA` at `$0B`). There is
no backward compatibility and no runtime case is executed there; the pure
SP model is `TestLaneBCallerSpContract` in
`tests/host/test_wave4_laneB_dispatcher.py`. The real-core probe keeps its
boundary at caller SP `$11`.

In-repo callers: none in `src/`. The only call sites are the real-core
guests in `tests/integration/geargrafx_dev_div16s.py` and
`tests/integration/geargrafx_multibank_42.py`; both use caller SP `$FF` for
ordinary cases and `$11` for the boundary. `src/math/ma_div16s.s` is the
direct routine, not the `$42` public entry, and the API table's `JMP` is the
only `src/` reference to `api_slot_42`.

### Owner approval: caller-SP floor `$11`

**Owner ruling (2026-12-15, PR #1254): `$11` is the approved
development-stage caller-SP floor for `$42`.** This approves the floor the
dispatcher migration already produced. Caller SP `$0B..$10` is **out of
contract, with no backward compatibility**: the pre-migration `$0B` floor is
not preserved. The ruling approves a development-stage bound only, and is
**NOT genuine-ABI verification** -- `$42` ABI stays `UNVERIFIED`,
`DEV_CALLABLE` stays 0 and `release_eligible` stays false. The bounds behind
the floor are `STACK_BOUNDS[$42]` (`dispatcher_entry_min 0x0D`,
`body_entry_min 0x07`), exercised by `TestLaneBCallerSpContract` in
`tests/host/test_wave4_laneB_dispatcher.py`.

## Contract notes

- Arithmetic, result registers, and flags are the existing verified
  `$42` bank4 body from #1215: `FAR_RESULT_P` delivers the body's
  C/V/N/Z, keeps the caller's I, returns A/X, leaves Y to the body, and
  writes the remainder into the caller's divisor stack slots.
- MPR6 is saved, switched to bank4, and restored on the single return
  path; MPR7 (bank0) is never switched, so the `div16u_finish` tail in
  `$43` remains reachable.
- Caller stack bound rises for `$42`: body entry is still `S >= $07`,
  but with the dispatcher the caller needs dispatcher entry `S >= $0D`
  (`STACK_BOUNDS`: `dispatcher_entry_min 0x0D`, `body_entry_min 0x07`),
  i.e. caller SP `>= $0F` after pushing the two divisor bytes (`>= $11`
  before them) and before the public `JSR`. This raise is recorded, not
  hidden; caller SP `$0B..$10` is out of contract (see the audit above).
- T=0 entry remains a precondition (T=1 is out of contract), unchanged.
  IRQ reentrancy across the MPR switch window remains UNVERIFIED
  (#1024), unchanged.
- When this note was first written, real-core verification of this
  normal-DEV image was BLOCKED by the environment (no Geargrafx/mednafen
  executable). That was a historical environment constraint, not a code
  limit. Final evidence: `tests/integration/geargrafx_dev_div16s.py` PASS
  (22 cases: 20 at caller SP `$FF`, 2 at the `$11` boundary; 11 arithmetic
  mutants and the no-CLD mutant rejected), recorded in
  `docs/evidence/mb42-normal-dev-bank4/div16s-evidence.json` (the same
  folder records the `$43` shared-tail/MPR6-restore run). ABI stays
  UNVERIFIED.
