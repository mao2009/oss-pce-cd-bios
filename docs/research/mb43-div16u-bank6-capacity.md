# Slot $43 MA_DIV16U: bank6 migration and bank0 capacity

Status: **DEV ONLY / ABI UNVERIFIED / `release_eligible: false`.** No System Card
compatibility is implied. No reference BIOS code was read, disassembled,
executed or copied; no game media or `./rom/` input is used.

## 1. Why

The normal DEV multibank ROM links every new API body into the bank0
`OVERRIDES` region below the `$E800` diagnostic probe overlay. After the $10
AD_RESET body was added the `$47` body/dispatcher budget tripwire
(`tests/host/test_1020_mb_slot47_prepared.py`, 62 B) no longer fitted. The
Owner's multi-bank-first policy resolves capacity pressure by bank placement,
not by shrinking bodies. `$43` MA_DIV16U was the largest remaining bank0 body
(182 B) and its shared tail `div16u_finish` is a declared bank0 shared routine
that `$42` (already in bank4) reaches through MPR7.

## 2. Measured layout (pinned cc65, normal `dev-multibank` profile)

| Item | Base `fe404b04` | After (`$43` only) |
| --- | --- | --- |
| bank0 `OVERRIDES` extent | `$E1F7-$E7A1` | `$E1F7-$E779` |
| bank0 headroom below `$E800` | **94 B** | **134 B** |
| `$43` bank0 object | 182 B (body + tail) | 42 B (shared tail only) |
| `$43` dispatch trampoline (bank0) | - | 100 B (`FAR_RESULT_P` + caller-SP guard) |
| `$43` body in bank6 | - | 143 B |
| bank6 used | 217 B | 360 B |

On the delivered branch HEAD the `$10` AD_RESET body (59 B) is linked as well:
`OVERRIDES` is `$E1F2-$E7AF` and the headroom is **80 B**, still above the 62 B
tripwire. The 134 B row above is this `$43` change measured alone (94 B base +
40 B release).

Net bank0 release: `182 - 42 - 100 = 40 B`. The saving is smaller than the
body size because the trampoline must preserve the result flags (`C/V/N/Z`)
while keeping the caller's `I`, and carries the runtime caller-SP guard used by
the other guarded slots. The migration is still the sanctioned placement: the
body now lives in a bank window with ~7.8 KiB free instead of the fixed bank0
gap.

## 3. Contract

- `$43` table entry `$E0C9` is unchanged; it points at the bank0 trampoline.
- The trampoline saves A/X/P/MPR6 on the stack page, switches MPR6 to bank6 and
  restores it on the single return path. MPR7 is never switched.
- Stack: dispatcher entry `S >= $0D`, body entry `S >= $07`, caller
  `SP >= $0F` after pushing the two divisor bytes (`>= $11` before them).
  `T=0` is a caller precondition; `T=1` and IRQ/NMI reentrancy stay UNVERIFIED
  (#1024).
- The bank6 body takes the divisor from, and writes the remainder to, the
  public caller frame (`$2110/$2111`), never the trampoline's saved slots. The
  `div16u_finish` tail stays a single copy in bank0 and is reached by a
  same-bank tail `JMP` (MPR7 keeps bank0 mapped), for both `$42` and `$43`.

## 4. Evidence

- Host: `tests/host/test_wave4_laneB_dispatcher.py` (stack bounds, dispatcher
  shape), `tests/host/test_ma_div16u_dev.py` (algorithm model),
  `tests/host/test_1020_shared_routine_symbols.py` (single shared tail).
- Real core (pinned Geargrafx, synthetic media):
  `tests/integration/geargrafx_dev_div16u.py` PASS and
  `tests/integration/geargrafx_dev_div16s.py` PASS (the `$42` path through the
  same shared tail).

G5 bank0-only images fail `$43` closed through the same derived Option B stub
class as the other bank-dispatched slots, so the G5 ROM pins are re-baselined
(candidate values pending Owner approval).
