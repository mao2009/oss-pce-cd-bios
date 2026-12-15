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
  hidden.
- T=0 entry remains a precondition (T=1 is out of contract), unchanged.
  IRQ reentrancy across the MPR switch window remains UNVERIFIED
  (#1024), unchanged.
- Real-core verification of this normal-DEV image is BLOCKED here: no
  Geargrafx/mednafen executable is available in this environment. The
  structural verifier, host stack model, and host arithmetic tests are
  the evidence produced; ABI stays UNVERIFIED.
