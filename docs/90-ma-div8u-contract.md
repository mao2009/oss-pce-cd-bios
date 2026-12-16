# MA_DIV8U project-DEV contract (Issue #90, slot `$50`)

> **Lane C note:** slot `$50` now has a separate DEV-only WRAM-method body
> (`src/overrides/slot_50.s`, contract `docs/90-ma-div8u-wram-dev-contract.md`).
> This document remains the contract for the unlinked CPU `A`/`X` fixture only;
> it is not the WRAM contract. Genuine ABI is still UNKNOWN.

**Status: PREPARED, UNLINKED. BLOCKED_CAPACITY (placement) / BLOCKED_SPEC (frozen $50 DIV8U-vs-CBASIS conflict). ABI UNKNOWN.**

DEV API candidate MA_DIV8U (slot `$50`, candidate entry `0xE0F0` derived from the dispatch table; callee identity HYPOTHESIS) **project-own contract**.
The reference System Card calling convention is **UNVERIFIED** (`spec/dev_implementations.json` slot 80
`abi_contract.status` stays `UNKNOWN`; this file never asserts VERIFIED). The ROM stays DEV ONLY
(`release_eligible: false`). No reference BIOS code is used and no reference JSR is executed
(the reference-JSR gate stays 0/81).

Implementation: `tests/fixtures/div8u/slot_50.s` (an unlinked fixture, **not** `src/overrides/slot_50.s`:
`tools/build_rom.py` links only `src/overrides/slot_*.s`). The fixture declares
`.segment "OVERRIDES"`; it is unlinked only because it lives under `tests/fixtures/`.
Moving it to `src/overrides/` would link it, so **moving it is forbidden** while slot `$50`
is frozen. Algorithm is original 8-bit restoring division (8 iterations), unsigned.
Capacity measurements and the unblock condition are in
`docs/research/90-ma-div8u-capacity-blocked.md`.

## Scope

- Implements **MA_DIV8U only**: unsigned 8-bit dividend / unsigned 8-bit divisor.
- **MA_CBASIS (radix conversion) is explicitly out of scope.** The candidate name
  `MA_DIV8U / MA_CBASIS` records a literature conflict (see Issue #90): the two names collide
  on slot `$50` across sources/generations. This work does not reconcile the conflict and
  does not implement any radix conversion. MA_CBASIS remains UNKNOWN / NOT_READY.
- Genuine ABI (register placement, flag returns, MPR/stack expectations of the reference BIOS)
  remains UNVERIFIED. The table below is the project's own DEV definition.

## WRAM preferred candidate (UNVERIFIED)

Reference-only, not archived here: Zeograd's and Stum's System Card notes describe a
WRAM-call shape for the method whose table-derived address is `$E0F0`. Their text is
**REFERENCE_ONLY** with **provenance PENDING**: it is not archived in this repository
and is not reproduced at length. The fields are BIOS work-RAM fields at
`$F8:20F8-$20FF`, **not** physical CPU registers: `AL` = value, `BL` = base, `CL` =
high digit, `DL` = low digit, with the reported invariant `AL = DL + CL*BL`.

- Mathematical content of the reported invariant `AL = DL + CL*BL` (a statement about
  the equation, independent of any reference claim): for `BL > 0`, the pair `(CL, DL)`
  is the canonical quotient/remainder `CL, DL = divmod(AL, BL)` **iff** `0 <= DL < BL`.
  The remainder range together with the invariant makes the pair unique.
- `0 <= CL < BL` is an **additional high-digit constraint**, not implied by the
  invariant. It is neither necessary nor sufficient for the remainder range:
  `AL=7, BL=3, CL=1, DL=4` satisfies `AL = DL + CL*BL` and `CL < BL`, but `DL >= BL`,
  so it is **not** canonical divmod. With only `AL = DL + CL*BL`, many `(CL, DL)`
  pairs exist (e.g. `7 = 4 + 1*3 = 1 + 2*3`).
- Whether the public documentation (Zeograd/Stum) actually constrains `DL < BL`, or
  only `CL < BL`, is **UNKNOWN / not re-verified here**. `BL = 0`, out-of-range
  outputs, and digit overflow remain **UNDEFINED / UNKNOWN** (digit clamping is
  possible); this project does not assert divmod behaviour there.
- `$E0F0` is a **table-derived address** (confirmed from the dispatch table), but the
  callee identity as `MA_DIV8U`/`MA_CBASIS` remains **HYPOTHESIS**; it is not
  established fact.
- `MA_CBASIS` and `MA_DIV8U` are both **UNOFFICIAL labels** for the same undocumented
  method; neither is an authoritative reference name.
- The claimed System Card **2.0+** existence range is **UNKNOWN** here: it depends on
  a prior-session reading that is not independently re-verified in this repository.
- The CPU `A`/`X` fixture contract in this document (and
  `tests/fixtures/div8u/slot_50.s`) is a **project-own DEV contract**. It is
  **not** proof of the WRAM contract or of the genuine ABI.
- `BL = 0` (base zero) and quotient >= base are **UNDEFINED / UNKNOWN**; this
  project does not invent their behaviour.

This is only a preferred candidate: the genuine ABI remains **UNKNOWN**
(`NOT_READY`, `implementation: null`, `approval: null`; reference-JSR gate and
release gate unchanged, no DEV_CALLABLE approval). Items not re-verified in this
repository are marked unverified.

## Inputs / outputs (register passing, mirrors `MA_MUL8U` slot `$3F` style)

| Item | Definition (project-own, DEV only) |
| --- | --- |
| In | `A` = dividend (unsigned 8-bit, `0..255`); `X` = divisor (unsigned 8-bit, `0..255`). Every pair is valid |
| Out | `A` = quotient (unsigned 8-bit); `X` = remainder (unsigned 8-bit). For a non-zero divisor `0 <= remainder < divisor` and `quotient * divisor + remainder == dividend` |
| C | `1` on divide-by-zero, else `0` (project contract, mirrors slot `$43` `C=1` convention; not a reference claim) |
| V | Always `0` (cleared via `CLV` on both paths) |
| N, Z | Reflect the returned quotient (`N` = quotient bit 7, `Z` = quotient == 0) |
| Y | Preserved (`PHY` / `PLY`) |
| P (I, D, T) | Preserved from the caller: `PHP` saves the caller flags, `PLP` restores them, then only `N/Z/C/V` are re-applied (`LDA` sets `N/Z`, `CLC`/`SEC` sets `C`, `CLV` clears `V`; `I/D/T` are untouched after `PLP`). `D` is forced binary inside via `CLD`. `B` is not a stored flag (`PHP` pushes `B=1`, `PLP` drops it) |
| Divide-by-zero | Quotient `$FF` (8-bit max, the 8-bit analogue of slot `$43` quotient `$FFFF`), remainder = dividend, `C=1`, `V=0`, `N/Z` from `$FF` (`N=1`, `Z=0`) |
| Clobbered | `A`, `X` (the results); zero page `$F7` (quotient), `$F8` (divisor copy), `$F9` (remainder). No other RAM, no BSS, no I/O, no MPR access, `I` never changed |
| Stack | `JSR` return (2 bytes) plus `PHP` + `PHY` (2 bytes). Balanced before `RTS`. Caller `S >= $04` so entry `S >= $02` |
| Precondition | Caller `T=0` at entry. `T=1` is OUT OF CONTRACT (same discipline as slots `$42`/`$43`): the routine does not execute `CLT`, and `T=1` behaviour on the pinned core / real hardware is UNKNOWN |
| Reentrancy | **Not reentrant** (shared ZP `$F7-$F9`, same class as `src/math/ma_div16u.s`): do not call from an interrupt that may preempt another call |

## Why this output placement

`MA_MUL8U` (slot `$3F`) passes both 8-bit operands in `A`/`X` and returns the product in `A`/`X`.
The 8-bit divide mirrors that register-only shape: no caller stack pushes are required
(unlike the 16-bit divides slots `$42`/`$43`, whose 16-bit operands do not fit in `A`/`X`
and whose divisor bytes are passed on the stack). The quotient goes in `A` (the primary
result register) and the remainder in `X`.

## Edge cases (host oracle in `tests/host/test_90_ma_div8u_prepared.py`)

| dividend / divisor | quotient | remainder | C | note |
| --- | --- | --- | --- | --- |
| `0 / 1` | `$00` | `$00` | 0 | `Z=1` |
| `255 / 1` | `$FF` | `$00` | 0 | max quotient, exact |
| `255 / 255` | `$01` | `$00` | 0 | exact |
| `255 / 2` | `$7F` | `$01` | 0 | max dividend, small divisor |
| `0 / 0` | `$FF` | `$00` | 1 | div-by-zero, remainder = dividend |
| `123 / 0` | `$FF` | `$7B` | 1 | div-by-zero, remainder = dividend |
| `7 / 3` | `$02` | `$01` | 0 | `2*3+1 == 7`, `1 < 3` |

The host test checks **all 65,536 pairs** (`0..255` x `0..255`) against the independent
oracle `q, r = divmod(n, d)` (div-zero replaced by the project contract above).

## What this does NOT prove

- Not the reference `MA_DIV8U` ABI (registers, flags, and error behaviour unknown).
- Not `MA_CBASIS` in any form.
- Not linked into any ROM and not real-core executed (the body is an unlinked fixture;
  assembling it with the pinned cc65 is the only byte-level check).
- `release_eligible` stays `false`; `docs/abi-contracts.md` and other shared ledgers are untouched.
