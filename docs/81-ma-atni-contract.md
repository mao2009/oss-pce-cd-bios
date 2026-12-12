# MA_ATNI DEV-only contract (Issue #81)

Slot `$47`, candidate jump-table entry `$E0D5`. **Project-own routine, NOT the reference
System Card MA_ATNI ABI (genuine ABI stays UNVERIFIED).** This ROM stays DEV ONLY
(`release_eligible: false`).

The reference contract is fully UNKNOWN (`spec/api_contracts.json`: arguments / returns /
clobbered are all `UNKNOWN`, entry `HYPOTHESIS`). Nothing below describes the genuine
System Card behavior; it defines only what the DEV override formerly in `src/overrides/slot_47.s`
(now stored as the experimental fixture `tests/fixtures/slot_47.s`, NOT auto-assembled into any ROM)
does, mirroring the fixed-point convention of the sibling DEV math overrides MA_SIN
(slot `$45`, Issue #79) and MA_COS (slot `$46`, Issue #80): binary angle out, Q15 in/out
where applicable, `Y`/`P` kept, `X = $00` zero-extension for a byte result (as in MA_SQRT,
slot `$44`).

## Evidence status: grounded vs UNKNOWN

| Item | Status | Basis |
| --- | --- | --- |
| Slot number `$47` (= jump-table index 71) | GROUNDED as a mapping HYPOTHESIS | `spec/api_contracts.json` / `spec/api_slots.json`: HuC `pcengine.inc` equate list. A table index is not executable proof. |
| Candidate entry `$E0D5` | HYPOTHESIS | `$E000 + 3 * 71`. No reference callee has been executed. |
| Name `MA_ATNI` | GROUNDED as a name only | HuC equates plus the Hugo HLE selector list (a selector is not entry proof). |
| Genuine input registers / format | UNKNOWN | `spec/api_contracts.json` `arguments` = UNKNOWN. |
| Genuine output registers / range | UNKNOWN | `returns` = UNKNOWN. |
| Genuine flags / `Y` / `P` preservation | UNKNOWN | `flags` / `preserved` = UNKNOWN. |
| Genuine stack requirement | UNKNOWN | `stack` = UNKNOWN. |
| Genuine MPR / RAM / IRQ / errors / synchronization | UNKNOWN | all `UNKNOWN` in `spec/api_contracts.json`. |
| Reference ABI verification | UNVERIFIED | `verification.status` = `NOT_RUN`, `executed_callee` = false. |

The table below is the **project-own DEV definition** derived from the prepared body, not a
discovered System Card contract.

## Contract

| Item | DEV-only definition |
| --- | --- |
| Input | `X:A` = signed 16-bit Q15 slope `s` (`X` high byte, `A` low byte), value `s / 32768` in `[-1, +1)`. Every 65536 input is valid, including `$8000` (`-1.0` exactly). `Y` is not read. |
| Output | `A` = LIMITED binary angle `T[m >> 11]` negated mod 256 for negative inputs (`T` = 17-entry minimax table below; 1 LSB = `360/256` degrees). `X` = `$00` (zero-extended byte result). |
| Rounding | Per-cell minimax constants, NOT round-half-up per input. Proven bounds vs the round-half-up oracle, asserted exhaustively over all 65536 inputs by `tests/host/test_081_ma_atni_dev.py`: exact on 31032 inputs; `\|err\| <= 1` on 63554; `\|err\| <= 2` on 65468; max `\|err\| = 3` on 68 inputs (cell 0 top, `\|slope\|` in `[0.0614, 0.0625)`). Zero, rails, odd symmetry and magnitude-monotonicity are exact. |
| Kept | `Y` (never touched: no `PHY`/`PLY` pair) and `P` (restored by `PLP`; entry is `php` / `cld`). |
| Clobbered | `A` and `X` (the result). |
| Zero page | `$F8` (`m_hi`, magnitude high byte) and `$FA` (sign copy) only. No I/O, no MPR access, `I` is never changed. `$00-$07` are not used (`adt_dma_routine.s` clobbers them). |
| Stack | Caller `SP` (before `JSR`) `>= $06` (same precondition as slots `$44`/`$45`/`$46`): the routine pushes `php` only and pops it before `rts`. Maximum depth is caller `SP - 3`. |
| Errors / DENY | None. `atan` is total over the Q15 domain, so there are no domain errors and no DENY cases. `$8000` is accepted as slope `-1.0` and returns `224` (`-32`). |

## Fixed-point format

Q15 in, binary angle out — the inverse direction of MA_SIN / MA_COS (binary angle in,
Q15 out). Output byte layout: `0` = `0 deg`, `32` = `+45 deg`, `224` = `-45 deg`.
`192` (`-90 deg`) is never produced (the input domain `|slope| <= 1` limits the output to
`+-45 deg`). Odd symmetry holds exactly: `atni(-s) == -atni(s)` mod 256 for every input,
and `atni(0) == 0`.

## Algorithm (project-own, original)

- `m = |s|` as an unsigned 16-bit magnitude (`$8000` negates to itself, i.e. magnitude
  `32768`; this is the only magnitude with the high bit set and it selects index 16).
- `h = m >> 11` (from `m_hi >> 3`; the low 11 bits select inside the cell, cells 0..15
  span 2048 magnitudes each, cell 16 holds the single magnitude 32768).
- `T[i]` (`i = 0..16`) = minimax angle constant of cell `i`
  (magnitudes `[2048*i, 2048*i+2047]`, cell 16 = `{32768}`): the mid-range of the
  round-half-up oracle values the cell attains, pinned `T[0] = 0` (zero identity:
  `atni(0) == 0`) and `T[15] = T[16] = 32`
  (rails: `atni(+32767) == 32`, `atni(-32767) == atni(-32768) == 224`).
- The stored sign byte negates the magnitude angle mod 256 for negative inputs.
- The table values are `floor`-derived from `math.atan` (same derivation style as the
  MA_SIN quarter-wave table) and `tests/host/test_081_ma_atni_dev.py` checks the 17
  shipped bytes against the independently derived minimax-with-pins rule, and the
  proven error distribution against the independent oracle
  `floor(128/pi * atan(s/32768) + 0.5)`, plus boundary behavior, symmetry,
  monotonicity, and mutant detection.

## Why LIMITED instead of exact (accuracy tradeoff, documented)

An exact round-half-up `atan` over all 65536 Q15 inputs needs at minimum the 32
round-tie boundary thresholds as 16-bit words (64 bytes of table) plus a 16-bit binary
search (~70 bytes of code) — about 140 bytes total. Capacity is the binding constraint
for even the LIMITED version: at base `4c169997` the normal DEV bank0 OVERRIDES segment
ends at `$E7F8`, leaving **8 bytes** below the `$E800` diagnostic probe overlay, while
linking the body has a **57-byte net cost** (62-byte body minus the 5-byte fallback stub
it replaces) — a **49-byte shortfall**. Reclaiming layout space is an owner decision
(`src/bank0.cfg` must keep OVERRIDES below `$E800`; see
[slot-47-multibank-capacity-blocked](research/slot-47-multibank-capacity-blocked.md)).
The 17-entry minimax table (45 bytes of code + 17 bytes of table = 62 bytes) is the
smaller-accuracy version of the same routine; the accuracy cost is bounded and
machine-checked (see Rounding row), and exactness is future work requiring a layout
decision, not a silent change.

## Non-goals

- Not the reference MA_ATNI ABI: register placement, rounding, quadrant handling, flags and
  timing of the genuine System Card routine remain UNKNOWN / UNVERIFIED.
- No real-core evidence yet: the assembled bytes are exercised only by the host model test.
  A pinned-Geargrafx run (`tests/integration/geargrafx_dev_atni.py`, mirroring
  `geargrafx_dev_sin.py` / `geargrafx_dev_cos.py`) is future work; `real_core_evidence` stays
  empty until an owner-approved observation is committed.
- No second argument / `atan2` form: single-slope `atan` only. A two-argument quadrant form
  would be a separate contract and a separate issue.

## R3 Lane C strip (PR #1028) — #1010 takeover note

R3 removed ATNI from the ordinary DEV ROM wiring: `src/overrides/slot_47.s` is no
longer auto-discovered by `tools/build_rom.py` (the `src/overrides` glob and the
`0x47` entry in `_dev_override_list`) and the file is retained only as an
experimental fixture at `tests/fixtures/slot_47.s` (never assembled into a ROM).
The ledger (`spec/dev_implementations.json` slot 71) already records
`implementation: null` / `state: NOT_READY`, and the genuine ABI remains UNKNOWN.

Pieces #1010 should absorb (do NOT edit #1010 branch from here):
- Contract + oracle: `docs/81-ma-atni-contract.md`, `tests/host/test_081_ma_atni_dev.py`,
  `tests/host/test_081b_ma_atni_staleN_red.py`, and the experimental fixture
  `tests/fixtures/slot_47.s` (synthetic, source-level only).
- The stale-N regression guard (`test_081b`) is the merge-blocker evidence #1010 must
  keep green if it re-introduces the override.
- The independent atan oracle and proven error bounds (exact 31032 / within-1 63554 /
  within-2 65468 / max-err-3 68) are the acceptance oracle for any future ATNI work.
- Genuine ABI remains UNKNOWN and must stay a stub (`implementation: null`) until a
  verified reference contract exists; no VERIFIED rows.

BLOCKED_DEPENDENCY (not fixed here): `test_linked_dev_rom_keeps_overrides_out_of_probe_overlay`
fails because the OVERRIDES segment (including the 62-byte ATNI routine when wired)
exceeds the `$E800` probe-overlay headroom. Root cause is capacity ownership of the
OVERRIDES segment / probe overlay budget; R3 deliberately removed ATNI wiring rather
than relaxing the boundary. Re-introducing ATNI requires a capacity-owner decision
on overlay headroom, not a test/gate change.
