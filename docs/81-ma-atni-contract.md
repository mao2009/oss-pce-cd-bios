# MA_ATNI DEV-only contract (Issue #81)

Slot `$47`, candidate jump-table entry `$E0D5`. **Project-own routine, NOT the reference
System Card MA_ATNI ABI (genuine ABI stays UNVERIFIED).** This ROM stays DEV ONLY
(`release_eligible: false`).

The reference contract is fully UNKNOWN (`spec/api_contracts.json`: arguments / returns /
clobbered are all `UNKNOWN`, entry `HYPOTHESIS`). Nothing below describes the genuine
System Card behavior; it defines only what the DEV override in `src/overrides/slot_47.s`
does, mirroring the fixed-point convention of the sibling DEV math overrides MA_SIN
(slot `$45`, Issue #79) and MA_COS (slot `$46`, Issue #80).

## Contract

| Item | DEV-only definition |
| --- | --- |
| Input | `X:A` = signed 16-bit Q15 slope `s` (`X` high byte, `A` low byte), value `s / 32768` in `[-1, +1)`. Every 65536 input is valid, including `$8000` (`-1.0` exactly). `Y` is not read. |
| Output | `A` = binary angle `round(128/pi * atan(s / 32768))` mod 256, i.e. the signed range `-32..+32` (`224..255, 0..32`; 1 LSB = `360/256` degrees). `X` = `$00` (zero-extended, same shape as MA_SQRT slot `$44` which returns `X = 0` for a byte result). |
| Rounding | Round-half-up (`floor(x + 0.5)`), same rule as MA_SIN / MA_COS. Bit-exact on all 65536 inputs (see Algorithm). |
| Kept | `Y` and `P` (restored by `PLY` / `PLP`; entry is `php` / `cld` / `phy`). |
| Clobbered | `A` and `X` (the result). |
| Zero page | `$F7` (`m_lo`), `$F8` (`m_hi`), `$F9` (search index), `$FA` (sign copy) only. No I/O, no MPR access, `I` is never changed. `$00-$07` are not used (`adt_dma_routine.s` clobbers them). |
| Stack | Caller `SP` (before `JSR`) `>= $06` (same precondition as slots `$44`/`$45`/`$46`): the routine pushes `php` and `phy` and pops them before `rts`. Maximum depth is caller `SP - 4`. |
| Errors / DENY | None. `atan` is total over the Q15 domain, so there are no domain errors and no DENY cases. `$8000` is accepted as slope `-1.0` and returns `224` (`-32`). |

## Fixed-point format

Q15 in, binary angle out — the exact inverse direction of MA_SIN / MA_COS (binary angle in,
Q15 out). Output byte layout: `0` = `0 deg`, `32` = `+45 deg`, `224` = `-45 deg`,
`192` = `-90 deg` is never produced (the input domain `|slope| <= 1` limits the output to
`+-45 deg`). Odd symmetry holds: `atni(-s) == -atni(s) mod 256` for every input, and
`atni(0) == 0`.

## Algorithm (project-own, original)

Exact round-half-up via a 32-entry tie-boundary table plus a 5-probe binary search:

- `m = |s|` as an unsigned 16-bit magnitude (`$8000` negates to itself, i.e. magnitude
  `32768`; this is the only magnitude with the high bit set and is handled explicitly).
- `B[a]` (`a = 1..32`) = the smallest magnitude `m` with `round(128/pi * atan(m/32768)) >= a`
  (the rising tie `a - 0.5` crossing, `B[32] = 31974 = $7CE6`).
- `m >= B[32]` yields `32` directly; otherwise a binary search over `B[1..31]` with steps
  `16, 8, 4, 2, 1` counts how many boundaries `m` reaches. The count (0..31) is the magnitude
  angle; the stored sign byte negates it mod 256 for negative inputs.
- The table values are `floor`-derived from `math.atan` (same derivation style as the MA_SIN
  quarter-wave table) and `tests/host/test_081_ma_atni_dev.py` checks all 65536 inputs
  against the independent oracle `floor(128/pi * atan(s/32768) + 0.5)`, plus boundary
  minimality (`B[a]-1` rounds to `a-1`, `B[a]` rounds to `a`). No input is within `1e-6` of a
  rounding tie on the oracle side, so the float oracle is trustworthy.

## Non-goals

- Not the reference MA_ATNI ABI: register placement, rounding, quadrant handling, flags and
  timing of the genuine System Card routine remain UNKNOWN / UNVERIFIED.
- No real-core evidence yet: the assembled bytes are exercised only by the host model test.
  A pinned-Geargrafx run (`tests/integration/geargrafx_dev_atni.py`, mirroring
  `geargrafx_dev_sin.py` / `geargrafx_dev_cos.py`) is future work; `real_core_evidence` stays
  empty until an owner-approved observation is committed.
- No second argument / `atan2` form: single-slope `atan` only. A two-argument quadrant form
  would be a separate contract and a separate issue.
