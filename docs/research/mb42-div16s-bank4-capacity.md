# $42 MA_DIV16S bank4 migration: measured bank0 capacity release

**Status: measured on `feat/mb42-ma-div16s` (DEV only). ABI `UNVERIFIED`,
`release_eligible: false`, `DEV_CALLABLE 0`, reference `JSR 0/81`.**
The normal DEV ROM is byte-identical to `origin/main` (`537d575a…`), so
this does not change any pinned DEV image, the `$43` `div16u_finish` copy,
or the `$E800` overlay floor.

## Measurement (pinned cc65 `71746c82`, Geargrafx `b49ae82a` where real-core)

Base: `origin/main` `46aabddd` (re-measured after rebasing the branch onto
it; identical to the earlier `904e6448` baseline because the multibank
profile sources did not change). Profile `multibank-experimental`
(`spec/multibank_map.json`), debug mode.

### Bank0 whole-bank usage (8 KiB window `$E000-$FFFF`)

| | used | free |
|---|---|---|
| before | 2050 B | 6142 B |
| after | 1846 B | 6346 B |

### Bank0 `OVERRIDES` extent and distance to `$E800`

| | extent (exclusive end) | size | free to `$E800` |
|---|---|---|---|
| before | `$E21A-$E800` | 1510 B | 0 B |
| after | `$E21A-$E734` | 1306 B | 204 B |

### Extra banks after migration (8 KiB each)

| bank | window | used | free |
|---|---|---|---|
| 1 (`$3F`) | `$C000-$DFFF` | 42 B | 8150 B |
| 2 (`$34`) | `$C000-$DFFF` | 40 B | 8152 B |
| 3 (`$45`) | `$C000-$DFFF` | 181 B | 8011 B |
| 4 (`$42`) | `$C000-$DFFF` | 288 B | 7904 B |

### Capacity released

`2050 - 1846 = 204 B` (= `1510 - 1306 = 204 B`). Components: the `$42` body
(288 B) moved to bank4, the `$42` bank0 dispatcher added 84 B
(`FAR_RESULT_P`), and `bank0_shared.o` emits no bytes (it only exports the
`div16u_finish` address resolved from the linked bank0 labels). Net bank0
release is 204 B, all measured from linker output, not estimated.

The 204 B now available is the capacity that the blocked `$47` MA_ATNI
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
  reject a wrong mask, a missing body-P save, or a store to another slot.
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
| `make`-style host: `test_multibank_ledger_lanec`, `test_1021_multibank_poc`, `test_wave4_laneB_dispatcher` | 98 tests OK |
| `test_1011_r1_mpr_safety`, `test_1020_mb_slot47_prepared`, `test_wave4_laneA_linker`, `test_1020_shared_routine_symbols` | 115 tests OK |
| `geargrafx_multibank_3f.py --all --profile experimental` (real core, dispatcher infrastructure) | PASS |
| `geargrafx_ma_div16s.py` (real core, `$42` body, normal DEV) | PASS, 4352 cases |

## Proven vs unverified

**Proven**: the measured 204 B bank0 release; bank4 placement; the tail
`JMP` to the single `div16u_finish`; the `FAR_RESULT_P` merge contract,
MPR6 save/restore, stack bounds and IRQ scope by host/structural tests; the
`$42` body's arithmetic on the real core; the normal DEV ROM is unchanged.

**Unverified (remaining work for the PR)**:
- A real-core run through the multibank `$42` entry `$E0C6` (MPR6 switch +
  `FAR_RESULT_P` on hardware); no such suite exists yet.
- The `$42` ABI against a System Card reference remains `UNVERIFIED`
  (`DEV_CALLABLE 0`).
- Promoting the bank0 release to the `$47` placement needs its own change
  and proof.
