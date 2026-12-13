# $42 MA_DIV16S bank4 migration: measured bank0 capacity release

**Status: measured on `feat/mb42-ma-div16s` (DEV only). ABI `UNVERIFIED`,
`release_eligible: false`, `DEV_CALLABLE 0`, reference `JSR 0/81`.**
The normal DEV ROM is byte-identical to `origin/main`
(`537d575a…`, artifact `dev-only-not-compatible-syscard3.pce` from
`python3 tools/build_rom.py --mode debug`; test_696's `4ed3ab0e…` pins a
different artifact, the default IPL-loader 256 KiB image), so this does
not change any pinned DEV image, the `$43` `div16u_finish` copy, or the
`$E800` overlay floor.

## Measurement (pinned cc65 `71746c82`, Geargrafx `b49ae82a` where real-core)

Base: `46aabddd` and head: `049ba02c` (rebased from `8b0f2faa`
after the argument-frame fix), rebuilt in this session from linker output --
the numbers below are not inherited from an earlier note. The base is the
same commit as the first measurement (`2050 B` used, `$E21A-$E800`), so the
release is a direct before/after delta. Profile `multibank-experimental`
(`spec/multibank_map.json`), debug mode, pinned cc65 `71746c82`. The
argument-frame fix only changes operand bytes (`$210A/$210B` ->
`$2110/$2111`), so every size below is unchanged from `a7b0d881`.

### Bank0 whole-bank usage (8 KiB window `$E000-$FFFF`)

| | used | free |
|---|---|---|
| before (`46aabddd`) | 2050 B | 6142 B |
| after (`049ba02c`) | 1847 B | 6345 B |

### Bank0 `OVERRIDES` extent and distance to `$E800`

| | extent (exclusive end) | size | free to `$E800` |
|---|---|---|---|
| before (`46aabddd`) | `$E21A-$E800` | 1510 B | 0 B |
| after (`049ba02c`) | `$E21A-$E735` | 1307 B | 203 B |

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

### Re-measurement after the `origin/main` integration

Re-measured from a fresh linker run at the integrated branch HEAD (after
merging `origin/main` with #1182's per-bank SHA binding and #1205's
carry-merge diamond): the numbers are unchanged.

| Item | Value |
|---|---|
| bank0 used / free | 1847 B / 6345 B |
| `OVERRIDES` extent | `$E21A-$E735` (1307 B) |
| free to `$E800` | **203 B** |
| `$42` dispatcher | 85 B / 60 instructions |
| bank4 `$42` body | 288 B |
| bank1 / bank2 / bank3 | 42 B / 40 B / 181 B |

`$E800-$EFFF` stays reserved and untouched. This 203 B region is separate
from #1206's `4081 B` `OVERRIDES`-hi region: they are different placements
and must never be added together as one budget.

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
  plus a net 6); the caller SP is `>= $0F` *after* pushing the two divisor
  bytes (i.e. `>= $11` *before* pushing them), and the dispatcher entry is
  `$0D`; the host test proves each bound from the net cost and body depth.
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
| `geargrafx_multibank_42.py --all` (real core, public `$E0C6`) | PASS: 15 signed cases + 2 `$43` tail cases, RED variant detected (details below) |

## FAR_RESULT_P RED->GREEN (offset-aware check)

Rebuilt at this head with the merge temporarily shortened to the pre-fix
three-`INX` shape (then restored):

- RED (`inx` x3): `slot $42 dispatcher: FAR_RESULT_P merge must load the
  derived body-P slot and merge/store the derived caller-P slot: caller P
  is SP+3 and body P SP-1 from the MPR6 slot, got [('lda', -4), ('eor', -1),
  ('eor', -1), ('sta', -1)], expected [('lda', -4), ('eor', 0), ('eor', 0),
  ('sta', 0)]` -- the merge lands on the Ain slot.
- GREEN (`inx` x4, `a7b0d881`): the profile builds (`rc=0`).

## Argument-frame fix and real-core verification (`049ba02c`)

Review 6313088216 (MAJOR): the bank4 body read and overwrote
`$210A/$210B`, which in the dispatcher frame are the saved MPR6 and the
caller X, not the divisor. Derivation from the actual frame (X = S after
the body's seven pushes):

| X-relative | content | owner |
|---|---|---|
| `$2101..$2107` | remainder, count, flags, quotient, body P | body locals |
| `$210A` | saved MPR6 | dispatcher |
| `$210B` | caller X | dispatcher |
| `$210C` | caller A | dispatcher |
| `$210D` | caller P | dispatcher |
| `$210E/$210F` | caller return address | dispatcher |
| `$2110/$2111` | divisor high/low -> remainder high/low | public caller |

Maximum depth below the pre-divisor-push caller SP: 2 argument bytes +
2 public `JSR` return + 4 dispatcher saves + 2 body `JSR` return + 7 body
pushes = 17, so caller SP `$11` is the minimum: dispatcher entry is
`$11 - 2 argument bytes - 2 public JSR return = $0D`, and body entry is
`$0D - 6 dispatcher net cost = $07` -- the existing contract, unchanged.
Both JSRs are counted: the public caller -> dispatcher `JSR` and the
dispatcher -> body `JSR`. `_verify_slot42_body_frame` derives all slots
from the linked dispatcher net cost (6) and the body's actual pushes
before `TSX` (7), refuses access to any dispatcher save, requires both
argument bytes to be read and written back, and proves every base+index
access stays in the stack page at the maximum caller SP (`$FF`). It also
pins X provenance: after the first `TSX` the body may not write X
(`INX/DEX/TAX/TXA/TSX/TXS/PLX/LDX` are refused), because every derived
slot is X-relative. It reuses the existing $42 frame simulation instead of
adding a second generic stack verifier; the generic dispatcher S/X
provenance and fixed entry-SP checks stay #1183's responsibility.

Real-core run (`geargrafx_multibank_42.py --all`, pinned Geargrafx
`b49ae82a`, public `$E0C6`, experimental ROM built in-harness):

- signed `q`/`r` for `+7/2`, `+7/-2`, `-7/2`, `-7/-2`, `$7FFF/1`,
  `$8000/1`, `$8000/-1` (V=1), `-1/-1`, `-$80/$80`;
- divide by zero (`$1234`, `$8000`, `$0000`): q=0, r=dividend, C=1;
- C/V/N/Z delivered while caller I=1 and D=1 are kept (body runs `CLD`);
- Y kept, MPR6 restored to `$F8`, SP restored to `sp-2`, MPR2-5 sentinels;
- SP `$11` (minimum) and `$80`;
- `$43` shared tail (`$E0C9`): `$1234/2` and `$1234/0` still match the
  unsigned contract.
- RED: a byte patch of the trusted bank4 body back to `$210A/$210B`
  (8 hi + 7 lo operands) is detected on the real core as
  `mpr6-restore-leak` (MPR6 `$00` instead of `$F8`); GREEN is the trusted
  body. Host RED->GREEN: `TestLaneBBodyArgumentFrame` builds the current
  body (accepted) and the pre-fix variant (refused with "touches the
  dispatcher mpr6 save").

T is not directly observable on this core (PHP always pushes T=0); the
T=0 contract is unchanged and remains documented, not real-core-proven.

## Proven vs unverified

**Proven**: the measured 203 B bank0 release at this head; bank4 placement;
the tail `JMP` to the single `div16u_finish`; the `FAR_RESULT_P` mask/bit
contract (exhaustive host model) and the caller-P slot offset derived from
the actual frame (RED->GREEN above); MPR6 save/restore, stack bounds and IRQ
scope by host/structural tests; the `$42` body's arithmetic on the real
core (normal DEV); the normal DEV ROM is unchanged.

**Unverified (remaining work for the PR)**:
- The `$42` ABI against a System Card reference remains `UNVERIFIED`
  (`DEV_CALLABLE 0`, reference `JSR 0/81`); the real-core run above is
  against this project's own contract only.
- T=1 entry / IRQ reentrancy across the MPR6 window stay in #1024 (T is
  not observable on the pinned core; the T=0 domain is unchanged).
- Promoting the bank0 release to the `$47` placement needs its own change
  and proof.
