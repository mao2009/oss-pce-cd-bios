# AD_RESET ($10 / $E030): project-defined DEV contract

Status: **DEV ONLY / PROJECT_SPEC_ONLY / NOT DEV_CALLABLE / release_eligible:
false**. The reference System Card AD_RESET ABI is **UNKNOWN**. No System Card
code was executed, disassembled or copied; no game media or `./rom/` input is
used.

## 1. What is grounded and what is not

| Item | Basis | Status |
| --- | --- | --- |
| Slot `$10`, candidate entry `$E030` | `spec/api_slots.json`, `spec/api_contracts.json`, the 81-entry table `$E000 + 3*slot` | HYPOTHESIS (name/mapping) |
| ADPCM status `$180C`, mask `$8D` (play `$08`, read-busy `$80`, write-busy `$04`, END IRQ `$01`) | project-own measured diagnostic `src/ad_reset_idle.s` (Issue #295) on the pinned Geargrafx core | MEASURED at the device layer on that core |
| CONTROL `$180D`, bit 7 reset, bit 5 play | same diagnostic | MEASURED at the device layer |
| Genuine `$10` inputs, outputs, flags, work-RAM, IRQ, error codes | public sources give the name only | **UNKNOWN** |

Device-layer measurement on Geargrafx is not physical-hardware proof and not a
BIOS ABI. The routine below is an original project implementation of a
reset-to-idle service; it is NOT the reference System Card AD_RESET ABI.

## 2. DEV contract

- **in**: nothing read. `A`, `X`, `Y` are not inputs; `X` and `Y` are preserved.
- **out**: `A = $00`, `C = 0` when `$180C & $8D == 0` within a bounded poll
  after the reset write. `A = status & $8D`, `C = 1` when the controller is
  still playing/busy/END-IRQ after 256 reads. A failure is never reported as
  success. `N/Z` reflect `A`.
- **kept**: `X`, `Y`, `SP` (balanced), `MPR0-7`. The caller's `P` is restored
  except that `C` carries the result and `N/Z` reflect `A`.
- **hw**: `$180D <- $80` (reset, play clear); bounded reads of `$180C`. No VDC,
  CD, PSG, joypad or BURAM access.
- **ram**: none (no zero page, no work RAM, no result block).
- **window**: `MPR0 = $FF` only inside each short hardware window (one control
  write, then one status read per poll iteration), and restored before any
  branch. Each set/read/restore run is straight-line with no label, branch,
  call or return inside it, as the C3 static MPR contract (`CI-3.02`)
  requires; the poll branch sits after the restore. `SEI` masks each window
  and the caller `I` is restored by `PLP`. `MPR1` is never written. NMI is
  assumed absent.
- **stack**: `PHP + PHX + PHY` plus one balanced `PHA` inside a window = 4
  transient bytes at the deepest point, below the JSR return address; caller
  `SP >= $09` so one 3-byte NMI frame still fits.
- **bounded**: a 256-iteration counter, never an unbounded wait or self-branch.
- **precondition**: caller `SP >= $09` and `T = 0`. `T = 1` is OUT OF
  CONTRACT (as for slots `$42`/`$43`): the immediate-form accumulator
  instructions (the `ORA` after `PLP`, and the earlier `LDA`/`AND`) are only
  well-defined with `T = 0`; with `T = 1` the HuC6280 memory-to-memory mode
  can redirect them to a zero-page address.

## 3. Evidence

- Host: `tests/host/test_ad_reset_slot10_dev.py` (contract model, source
  structure, dispatch, ledger and non-promotion guards), plus the repository
  C3 static contracts (`spec/c3_static_contracts.json` classifies
  `src/overrides/slot_10.s` and declares its two MPR0 windows).
- Device layer (not this API): `src/ad_reset_idle.s` and the Issue #295
  Geargrafx guest diagnostics.
- Real core: `tests/integration/geargrafx_dev_adreset.py`
  (`make dev-adreset-api-integration`) calls the linked `$E030` entry on the
  pinned Geargrafx core with synthetic media and checks the return, X/Y/SP/MPR
  regression and the core's internal ADPCM state. This is one positive case
  (reset from idle), not a proof of the genuine ABI.

## 4. Unchanged state

Reference JSR 0/81, genuine ABI VERIFIED 0/81, DEV_CALLABLE 0,
`release_eligible=false`. The ledger row stays `NOT_READY` with no approval.
`spec/api_contracts.json` is unchanged and stays HYPOTHESIS/UNKNOWN.
