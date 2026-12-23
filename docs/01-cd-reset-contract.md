# Slot `$01` CD_RESET: project-defined DEV contract

**Status: DEV implementation with a PROJECT-DEFINED contract. This is NOT genuine System Card
ABI, NOT `DEV_CALLABLE` (no owner approval), and it makes no reference-behavior claim.**
The genuine reference contract stays `HYPOTHESIS`/`UNKNOWN`/`NOT_RUN` in
[spec/api_contracts.json](../spec/api_contracts.json) slot 1, and the reference-ABI research is
kept in [cd-reset-contract.md](cd-reset-contract.md) (BLOCKED_ABI, no callable reference
CD_RESET). `release_eligible` stays `false`.

- Source: [src/overrides/slot_01.s](../src/overrides/slot_01.s)
- Ledger: [spec/dev_implementations.json](../spec/dev_implementations.json) slot 1,
  `state: NOT_READY`, `approval.approved_by`/`review_ref`: null
- Host tests: `tests/host/test_cd_reset_dev.py`
- Real-core test: `tests/integration/geargrafx_dev_cdreset.py` (pinned Geargrafx, synthetic media)

## What this routine is

An original HuC6280 SCSI bus-reset service: assert `$1804` bit 1, fixed delay, release,
fixed delay, then a **bounded** poll of `$1800` until the bus is FREE (`(status & $F8) == 0`).
It is the measured bus-reset primitive of the project's own diagnostic
[src/cd_reset_probe.s](../src/cd_reset_probe.s) (Geargrafx `b49ae82a`, synthetic CD; see
[cd-read-diagnostic.md](cd-read-diagnostic.md)), reduced to the reset-and-wait part. It does
not select a target, send a command, read sectors, or touch CD_BASE/CD_READ.

## Contract

Entry: slot `$01`, CPU-visible jump-table entry `$E003` (`JMP api_slot_01`).

| Item | Project-defined value |
| --- | --- |
| `arguments` | None. No A/X/Y input is read. (Caller-side HuCC `cd_reset(void)` also declares none; that is caller evidence, not callee proof.) |
| `returns` | `A = 0`: success, the bus reached FREE inside the budget. `A = 1`: bounded timeout, the bus did not reach FREE inside the budget. These are the only two values. |
| `flags` on return | `Z` and `N` reflect `A` (`ORA #$00` after `PLP`); `C` and `V` are the caller's. `I`, `D`, `T` are restored from the caller's `P` by `PLP`. |
| `preserved` | `X`, `Y`, `MPR0`, `MPR1`, `SP` (balanced), and `P` as described above. |
| `clobbered` | `A` only (it is the return value). |
| `mpr` | `MPR0` saved with `TMA #$01`, set to `$FF` (hardware page), restored with `TAM #$01` before return. `MPR1` is never written. `MPR2`-`MPR7` are never written. |
| `stack` | `PHP` + `PHX` + `PHY` + `PHA` = 4 bytes plus the delay `JSR` = 2, i.e. 8 bytes below the `JSR` return address. Balanced before `RTS`. Caller `S >= $0B` so one 3-byte NMI frame still fits. |
| `ram` | None. No zero page, no work RAM, no result block. |
| `irq` | `I = 1` for the whole body (`SEI`); the caller's `I` is restored. NMI cannot be masked and no NMI contract is claimed. |
| `hw` | `$1804` bit 1 (SCSI bus reset) write; `$1800` read with mask `$F8`. The `$1804` readback is **not** checked. |
| `timing` | Bounded, never unbounded. Delay: fixed `32 * 256` loop after assert and after release. Poll budget: 16-bit `X:Y` counter = 256 * 256 = 65,536 polls. No branch to self, no wait on any other condition. |
| `errors` | Only the bounded-timeout code `A = 1`. There is no no-disc / drive-busy / SCSI-status error encoding in this contract. |
| `synchronization` | Completion is "bus FREE observed", not "drive ready". |

Preconditions: the caller stack bound above. Nothing else (the routine sets `MPR0` itself).
`T` and `D` are not used by the body.

## What is UNKNOWN about the genuine System Card CD_RESET ABI

None of the following is inferred from this implementation, and this routine does not claim
any of them:

- the genuine return values, error codes, and success encoding (`returns`, `errors`);
- which registers and flags the genuine callee preserves or clobbers (`preserved`,
  `clobbered`, `flags`);
- its MPR prerequisites and effects (`mpr`), its stack depth and balance (`stack`);
- its work-RAM writes and ranges (`ram`), its IRQ conditions (`irq`);
- its timing, reset pulse width, wait budget, and whether it blocks (`timing`);
- its behavior with no disc, a busy drive, or a failed reset (`synchronization`);
- whether it even performs a SCSI bus reset, and whether it selects a target or initializes
  media afterward.

Caller-side sources (HuCC equates/wrapper, Hu-Go HLE) describe what callers expect, not what
the genuine `$E003` callee does. No reference BIOS callee has been executed.

## Evidence scope

- Host model/static tests: `tests/host/test_cd_reset_dev.py` (dispatch, ledger guard, source
  contract; no emulator).
- Real core: `tests/integration/geargrafx_dev_cdreset.py` on the pinned Geargrafx core with
  synthetic media only (success, injected bounded-timeout, register/MPR/stack preservation).
  Geargrafx observations are not proof of physical hardware behavior.
- Not run and not claimed: genuine BIOS execution, commercial media, physical hardware,
  `ABI VERIFIED`, `DEV_CALLABLE`, release eligibility.

## Placement

Bank 0 `OVERRIDES` (below the `$E800` probe overlay), 71 bytes linked. Measured at this HEAD:
bank 0 headroom to the overlay after the change is 135 bytes, so no multibank body or
dispatcher is needed and no existing API body was moved. `OVERRIDES_HI` is not used.
