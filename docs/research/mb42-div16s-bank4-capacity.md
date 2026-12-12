# $42 MA_DIV16S bank4 migration: measured bank0 capacity release

**Status: measured on `feat/mb42-ma-div16s` (DEV only). ABI `UNVERIFIED`,
`release_eligible: false`, `DEV_CALLABLE 0`, reference `JSR 0/81`.**
The normal DEV ROM is byte-identical to `origin/main` (`537d575a…`), so
this does not change any pinned DEV image, the `$43` `div16u_finish` copy,
or the `$E800` overlay floor.

## Measurement (pinned cc65 `71746c82`, Geargrafx `b49ae82a` where real-core)

Base: `46aabddd` and head: `a7b0d881` (source) / `85f70d70` (evidence),
both rebuilt in this session from linker output -- the numbers below are
not inherited from an earlier note. The base is the same commit as the
first measurement (`2050 B` used, `$E21A-$E800`), so the release is a
direct before/after delta. Profile `multibank-experimental`
(`spec/multibank_map.json`), debug mode, pinned cc65 `71746c82`.

### Bank0 whole-bank usage (8 KiB window `$E000-$FFFF`)

| | used | free |
|---|---|---|
| before (`46aabddd`) | 2050 B | 6142 B |
| after (`a7b0d881`) | 1847 B | 6345 B |

### Bank0 `OVERRIDES` extent and distance to `$E800`

| | extent (exclusive end) | size | free to `$E800` |
|---|---|---|---|
| before (`46aabddd`) | `$E21A-$E800` | 1510 B | 0 B |
| after (`a7b0d881`) | `$E21A-$E735` | 1307 B | 203 B |

### Extra banks after migration (8 KiB each)

| bank | window | used | free |
|---|---|---|---|
| 1 (`$3F`) | `$C000-$DFFF` | 42 B | 8150 B |
| 2 (`$34`) | `$C000-$DFFF` | 40 B | 8152 B |
| 3 (`$45`) | `$C000-$DFFF` | 181 B | 8011 B |
| 4 (`$42`) | `$C000-$DFFF` | 288 B | 7904 B |

### Capacity released

`2050 - 1847 = 203 B` (= `1510 - 1307 = 203 B`). Components: the `$42` body
(288 B) moved to bank4, the `$42` bank0 dispatcher added 85 B (60
instructions, `FAR_RESULT_P`; the fourth `INX` of `a7b0d881` costs 1 B over
the earlier 84 B measurement), and `bank0_shared.o` emits no bytes (it only
exports the `div16u_finish` address resolved from the linked bank0 labels).
Net bank0 release is 203 B, all measured from linker output, not estimated.

The 203 B now available is the capacity that the blocked `$47` MA_ATNI
placement needs (see `slot-47-multibank-capacity-blocked.md`); this note
does not wire `$47`.

## Structural contracts re-checked

- **bank4 placement**: `spec/multibank_map.json` slot `$42` -> bank 4,
  window `$C000-$DFFF`, MPR6; the linker places bank4 at file offset
  `$08000` and `verify_multibank` enforces window start = MPR6 * `$2000`.
- **Shared tail**: `src/bank4/slot_42_bank4.s` does `.import div16u_finish`
  and `jmp div16u_finish` (tail, never `JSR`), so the stack frame is
  unchanged. `src/overrides/slot_43.s` keeps the single `div16u_finish`
  export.
- **FAR_RESULT_P**: `far_call.inc` saves the body P after the `JSR`,
  restores MPR6, then merges branchlessly
  `merged = callerP ^ ((callerP ^ bodyP) & ~$04)`: bit 2 keeps the caller's
  `I`, every other bit (C/V/N/Z) comes from the body. A/X/Y are delivered
  from the body. Host tests exhaustively check the merge bit contract and
  the checker derives the merge slots from the actual push/pull frame
  (`_slot42_frame_slots`): caller P is `SP+3` and body P `SP-1` from the
  MPR6 slot, so an off-by-one `INX` is rejected instead of being pinned as
expected.
- **MPR6 save/switch/restore**: `tma6`/`pha` save, `tam6` switch, `tam6`
  restore from the stack on a single return path; no fixed RAM cell and no
  `$20FE` use.
- **SP/stack bound**: dispatcher entry requires `S >= $0D` (body `S >= $07`
  plus a net 6), caller `SP >= $0F`; the host test proves each bound from
  the net cost and body depth.
- **IRQ scope**: `SEI` masks only the MPR6 switch window; the final `PLP`
  restores the caller's `I`. The dispatcher contains no block-transfer
  instructions.

## Tests run

| suite | result |
|---|---|
| `test_wave4_laneB_dispatcher` (focused, this session) | 32 tests OK |
| full `tests/host` discover (this session) | 9423 tests: 9405 pass, 10 failures + 1 error, 4 skipped, 3 expected failures. The 10 verdict-contract/consumer failures were caused by HEAD moving under the run (they pass 37/37 on re-run at the stable head); the remaining `test_mcp_screenshot` failure is the checkout living under `/tmp` (reproduced standalone, unrelated) |
| `make`-style host: `test_multibank_ledger_lanec`, `test_1021_multibank_poc`, `test_wave4_laneB_dispatcher` | 98 tests OK (earlier) |
| `test_1011_r1_mpr_safety`, `test_1020_mb_slot47_prepared`, `test_wave4_laneA_linker`, `test_1020_shared_routine_symbols` | 115 tests OK (earlier) |
| `geargrafx_multibank_3f.py --all --profile experimental` (real core, dispatcher infrastructure) | PASS (earlier) |
| `geargrafx_ma_div16s.py` (real core, `$42` body, normal DEV) | PASS, 4352 cases (earlier) |
| `$42` multibank flag checks on the real core (divide-by-zero, negative quotient) | NOT_RUN: no `$42` multibank harness exists; the pinned Geargrafx `b49ae82a` is present under the default `TOOLS_DIR`, but `geargrafx_multibank_3f.py` is `$3F`-specific |

## FAR_RESULT_P RED->GREEN (offset-aware check)

Rebuilt at this head with the merge temporarily shortened to the pre-fix
three-`INX` shape (then restored):

- RED (`inx` x3): `slot $42 dispatcher: FAR_RESULT_P merge must load the
  derived body-P slot and merge/store the derived caller-P slot: caller P
  is SP+3 and body P SP-1 from the MPR6 slot, got [('lda', -4), ('eor', -1),
  ('eor', -1), ('sta', -1)], expected [('lda', -4), ('eor', 0), ('eor', 0),
  ('sta', 0)]` -- the merge lands on the Ain slot.
- GREEN (`inx` x4, `a7b0d881`): the profile builds (`rc=0`).

## Proven vs unverified

**Proven**: the measured 203 B bank0 release at this head; bank4 placement;
the tail `JMP` to the single `div16u_finish`; the `FAR_RESULT_P` mask/bit
contract (exhaustive host model) and the caller-P slot offset derived from
the actual frame (RED->GREEN above); MPR6 save/restore, stack bounds and IRQ
scope by host/structural tests; the `$42` body's arithmetic on the real
core (normal DEV); the normal DEV ROM is unchanged.

**Unverified (remaining work for the PR)**:
- A real-core run through the multibank `$42` entry (MPR6 switch +
  `FAR_RESULT_P` flag delivery, divide-by-zero and negative quotient); no
  such suite exists yet, so it is NOT_RUN, not PASS.
- The `$42` ABI against a System Card reference remains `UNVERIFIED`
  (`DEV_CALLABLE 0`, reference `JSR 0/81`).
- Promoting the bank0 release to the `$47` placement needs its own change
  and proof.
