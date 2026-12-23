# $02 CD_BASE: project-defined DEV contract v1 (LINKED (Round 48 lane B))

Status: **PROJECT_SPEC_ONLY / LINKED (Round 48 lane B).** No `src/overrides/slot_02.s`
exists, no API table entry changes, and `spec/dev_implementations.json` id 2 stays
`NOT_READY` with `implementation: null`. The reference System Card CD_BASE ABI is
**UNKNOWN** (`docs/cd-base-contract.md`, `docs/cd-base-abi-ledger.md`,
`docs/research/186-*.md`, `docs/research/187-*.md`). This document defines a
project-own DEV contract only; it promotes nothing and is not a compatibility
claim. `release_eligible: false`, reference JSR 0/81, ABI VERIFIED 0/81,
DEV_CALLABLE 0.

## 1. Why this contract is grounded and why it is unlinked

Grounded inputs from this project's own boot and CD-read code:

| Fact | Source |
| --- | --- |
| The normal DEV boot selects the first DATA track and records its INDEX 01 LBA at `TOC_RES+4..6` (LE, 21-bit) with a state byte at `TOC_RES+0` (0 = success) | `src/cd_toc_select.s` (Issue #145) |
| `recbase0` HI/MID/LO live at `$2400/$2401/$2402`, validity magic `$240B = $A5`, valid bits at `$240C` (bit 0 = recbase0, bit 1 = recbase1) | `src/cd_base_2base.s`, `src/cd_read_commercial.s` |
| `$02` has no override and its table entry is a fail-closed stub | `docs/stage6-api-entry.md` baseline |

Unlinked because bank0 capacity is a planning reserve: the `$47` body/dispatcher
budget tripwire (`tests/host/test_1020_mb_slot47_prepared.py`) needs 62 B of
headroom below `$E800`, and the prepared body assembles to 64 B against 80 B
of current headroom (pinned cc65). Linking it would leave 16 B and trip the
guard. Multibank placement does not help either: a `far_call` dispatcher is
62 B, so the net release would be only 2 B
(`docs/research/r49-bank0-api-inventory.md` §10). Linking therefore needs an
Owner capacity decision, not a code decision.

The prepared body is `tests/fixtures/cd_base/slot_02.s` (never linked into any
ROM) and the model is `tests/host/test_cd_base_dev_contract.py`.

## 2. Contract CD_BASE_DEV_V1

- **Entry**: `$E006` (slot `$02`, candidate mapping). A project-defined service,
  not the reference ABI.
- **Preconditions**: `MPR1 = $F8` (work RAM and stack), `T = 0`, stack in work RAM.
  Caller IRQ state is preserved (the body performs no I/O and does not change `I`).
- **Inputs**: none. `A`, `X`, `Y` are not inputs; `X` and `Y` are preserved.
- **Reads**: `TOC_RES` (`$3F60`): state `+0`, INDEX 01 LBA `+4` (low), `+5`
  (middle), `+6` (high).
- **Behavior**:
  1. state `!= 0` (the boot TOC selection failed): `A = $82`, `C = 1`, no state
     write. This is a fail-closed result, never a fabricated base.
  2. LBA high byte `>= $20` (outside the 21-bit READ(6) range): `A = $83`,
     `C = 1`, no state write.
  3. otherwise seed `recbase0`: `$2400 = LBA high`, `$2401 = LBA middle`,
     `$2402 = LBA low`, `$240B = $A5`, `$240C |= $01`; `A = $00`, `C = 0`.
- **Kept**: `X`, `Y`, `SP` (balanced), `MPR0-7`, the caller's `I/D/V` via `PLP`.
  `N/Z` reflect `A`; `C` carries the result.
- **Side effects**: only `$2400-$2402`, `$240B`, `$240C` on success. No CD/SCSI,
  VDC, PSG, joypad or BURAM access; no MPR write; no zero-page use.
- **Not defined** (stays UNKNOWN, never invented): any register/RAM *input* of the
  genuine ABI, the meaning of `_al/_bh/_cl`, the unit of the base, the return
  values of the genuine ABI, and its error set. `$82/$83` are project-own codes.

## 3. Explicit non-claims

- Not verified against a System Card; no genuine BIOS was executed.
- `TOC_RES` may be overwritten by a game before it calls `$02`; state `!= 0` then
  returns `$82` rather than a guessed base.
- This does not make `$02` callable (`DEV_CALLABLE` stays 0) and does not change
  the Stage 6 baseline until a body is linked.

## 4. Unblock condition

An Owner capacity decision (accept headroom below the 62 B reserve, or provide
another bank0 release), then: link `src/overrides/slot_02.s`, add the ledger row,
C3 classification, host test and Stage 6 real-core case, and re-pin.
