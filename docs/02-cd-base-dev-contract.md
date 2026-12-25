# $02 CD_BASE: project-defined DEV contract v1 (LINKED DEV, not DEV_CALLABLE)

Status: **PROJECT_SPEC_ONLY / LINKED (PR #1340).** `src/overrides/slot_02.s`
now exists and is linked into the normal DEV ROM; `spec/dev_implementations.json`
id 2 stays `NOT_READY` (implementation recorded, approval null). The reference System Card CD_BASE ABI is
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
| `$02` is a linked DEV override since PR #1340 (historically a fail-closed stub; see `docs/stage6-api-entry.md` baseline history) | `src/overrides/slot_02.s`, `src/bank2/code_cd_read.s` CBASE |

Originally unlinked because bank0 capacity is a planning reserve: the `$47` body/dispatcher
budget tripwire (`tests/host/test_1020_mb_slot47_prepared.py`) needs 62 B of
headroom below `$E800`, and the prepared body assembles to 64 B against 80 B
of current headroom (pinned cc65). Linking it would leave 16 B and trip the
guard. Multibank placement does not help either: a `far_call` dispatcher is
62 B, so the net release would be only 2 B
(`docs/research/r49-bank0-api-inventory.md` §10). Linking therefore needs an
Owner capacity decision, not a code decision.

The linked body is `src/overrides/slot_02.s` (bank0 wrapper) +
`src/bank2/code_cd_read.s` CBASE segment; the earlier prepared fixture remains
at `tests/fixtures/cd_base/slot_02.s`, and the model is
`tests/host/test_cd_base_dev_contract.py`.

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
- This does not make `$02` DEV_CALLABLE (`DEV_CALLABLE` stays 0). The linked
  body returns on the Stage 6 harness (sentinels preserved, `$02` RETURN
  baseline in `docs/stage6-api-entry.md`); RETURN alone is not successful
  CD_BASE semantics (CR60-05). Real-core coverage today: return + sentinel
  preservation (Stage 6 / matched-selection harnesses, incl. SP/MPR/order
  records on the unified path). The `$82/$83` TOC/range error paths and the
  bank-absent error 9 path are covered by the host model, static guards,
  and the dedicated real-core cases in
  `tests/integration/test_cd_base_dev_contract_realcore.py` (Round62).
- Caller obligations (CR60-03): valid stack in work RAM (entry PHP/PHX and
  the JSR/body pushes write it before any check can run), MPR1 mapping work
  RAM for the `$2400` state writes, `T = 0`. None can be refused safely
  after entry; the bank-absent refusal (error 9) is safe only in that its
  pushes are balanced and no body call or state write occurs. The wrapper
  masks IRQ (SEI) before switching MPR6 and restores caller I via PLP only
  after MPR6 restoration. Accumulator immediates after PLP (`CMP`/`ORA`
  here and in the body) are T-sensitive on HuC6280: with T=1 the
  memory-to-memory mode can redirect them to a zero-page address
  (CR62-01, `docs/10-ad-reset-contract.md`); T=0 remains a hard
  precondition. A pinned-core T=1 characterization (PLP-set T=1 at
  payload entry, caller T restored by PLP, contract values observed) is
  recorded in `tests/integration/test_cd_base_dev_contract_realcore.py`
  as characterization only, not T=1 support.

## 4. Capacity state (known deviation, Owner decision pending)

PR #1340 linked the body ahead of the Owner capacity decision this document
originally required. Measured normal DEV bank0 headroom was 49 B below the
`$E800` overlay floor after the $02 link (62 B `$47` reserve), and is
now **18 B** after the Round 64 $1D wrapper link (38 B wrapper after the Round 67 BIT signature-check shrink; the 14 B MA_MUL16S trampoline minimum plus diet-shift margin), further
under the 62 B `$47` body/dispatcher reserve
(`tests/host/test_1020_mb_slot47_prepared.py` and the capacity-floor family
report this; LOGO_CALL placement is likewise affected). Closing this needs
an Owner decision: accept headroom below the 62 B reserve, provide another
bank0 release, or revert the link. ROM re-pin is likewise Owner-gated.
