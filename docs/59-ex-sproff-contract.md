# EX_SPROFF ($31 / $E093) DEV-only contract (Issue #59)

**NOT a System Card BIOS. NOT a reference ABI. NOT game compatibility.**
Reference contract: **UNKNOWN / UNVERIFIED**. Provenance: **PENDING**.
DEV implementation: `src/overrides/slot_31.s` (project-own, MIT).
This ROM stays DEV ONLY. Evidence: host model
`tests/host/test_ex_spron_sproff_dev.py`; real-core
`tests/integration/geargrafx_dev_spr.py` (pinned Geargrafx).
`release_eligible` stays `false`. Owner approval: none.
Reference JSR permitted 0/81; genuine ABI VERIFIED 0/81.

## 1. Target

`EX_SPROFF`, slot `$31` (decimal 49), candidate jump-table entry `$E093`
(`$E000 + 3*$31`, layout fact only, not ABI proof). Issue #59 asks for the
sprite-display-OFF contract. No public source defines the genuine callee, so
this document records only a **DEV-only project contract**. It is not evidence
for the reference behavior and never promotes the slot to VERIFIED.

## 2. Reference survey (REFERENCE_ONLY, no copy, no BIOS bytes)

| Source | What it says | Status |
|--------|--------------|--------|
| Zeograd tentative table | `EX_SPROFF` clears bit 6 of a RAM shadow; "does not update VDC reg #5" (sibling of EX_DSPON/EX_BGON/EX_BGOFF/EX_SPRON). The shadow address conflicts with the same page's own register table. | HYPOTHESIS |
| Stum generation table | Name/entry mapping only; bodies move per generation. | HYPOTHESIS |
| pce-devel/huc equates | Caller-side name-to-entry equate. | SOURCE_SUPPORTED caller fact, not a callee contract |
| mckayemu/hugo HLE selector | Selector define, not an executable entry proof. | HYPOTHESIS |
| NEC HuC6270 manual + pinned Geargrafx notes | CR R05 bit 7 = BB (background), bit 6 = SB (sprite); high bits unwritable. | SOURCE_SUPPORTED hardware facts |

No source defines A/X/Y/P, work-RAM, MPR, stack, IRQ, VDC/VRAM, error or timing
behavior for the genuine `$E093` callee. The reference contract stays UNKNOWN.
The DEV head intentionally DIFFERS from the Zeograd note by writing VDC CR
immediately (same choice as the reviewed `$2E`/`$2F`/`$32` overrides).

## 3. DEV contract (`src/overrides/slot_31.s`)

Mirrors the reviewed CR-shadow family with mask `CLEAR_MASK = $40`
(`AND #$BF`): clear SB only, keep BB and every other CR bit.

| Item | DEV contract |
|------|--------------|
| shadow | `$2502` = CR-low image (single writer: this family), `$2503` = `$A5` iff initialized, `$2504` reserved (never written) |
| magic meaning | `$A5` is an **initialization marker** only, not proof that the shadow matches hardware; the caller must **re-seed `$2502`/`$2503`** after any bypassing CR write. Desync is **out of contract** (stale shadow applied, no error) |
| MPR1 precondition | work RAM (`$F8`) mapped; the routine never remaps it |
| in | nothing read; X/Y never written |
| ok | VDC CR low := shadow `& $BF`; shadow published first, then `ST1`; CR high untouched; C=0; A/X/Y/MPRs restored; N/Z/V/D/I/T preserved |
| reject (uninitialized) | no VDC write, no RAM write outside transient stack slots; C=1; A/X/Y/MPRs and other flags preserved |
| VDC | `ST0` selects R05 (AR left at 5); CR low rewritten on ok; effective from the next horizontal display period |
| window | `SEI`; MPR0=`$FF` at `$0000`/`$0002` using `a:` absolute form; MPR0 restored before RTS; validity check before the window; NMI assumed absent |
| IRQ | IRQs masked only inside the window; caller I is restored by `PLP` |

### Stack limits

Maximum 3 bytes are pushed simultaneously below the JSR return address
(flags, A, MPR0). Caller SP before `JSR` must be **>= $05**; **SP=$04 or lower
is out of contract**. `PHP`/`PHA` and the caller's `JSR` do write stack RAM:
the transient pushes touch exactly `$21(caller_SP)..$21(caller_SP-3)` on the
reject path and additionally `$21(caller_SP-4)` on the ok path (MPR0 save).
They are balanced before RTS. The real-core harness allows only those slots
plus STORE, the shadow and the sentinel in its loaded/cold RAM diff.

## 4. ROM layout

`make dev-rom` on this branch after adding both `$30` and `$31`: bank0
`OVERRIDES` ends below the reserved `$E800-$EFFF` probe overlay with
**8 bytes of headroom** (the two 41-byte bodies replace two 5-byte fallback
stubs). The capacity floor is enforced by
`tests/host/test_dev_capacity_floor.py`; no byte-shaved implementation was
chosen for capacity (multibank-first policy).

## 5. Tests

- Host model: `tests/host/test_ex_spron_sproff_dev.py` (set/clear-bit cases,
  other-bit preservation, uninitialized reject, wrong marker, idempotence,
  pair round-trip, static source checks, ledger consistency, family regression).
  Model only, not an execution of the assembly.
- Real core: `tests/integration/geargrafx_dev_spr.py` (pinned cc65/Geargrafx,
  DEV ROM), judged against the independent `vdc_cr` probe observation
  (`GetState()->R[5]`), not only the guest port readback. Cases: SB set, BB
  kept, both set, other bits kept, uninitialized reject, SP=$07 and SP=$05
  boundaries. Mutants that must be rejected: SB not cleared, BB cleared too,
  other bits destroyed, CR high rewritten, stack-page smash, reject bypass
  (`CMP #$A5 -> CMP #$00`).

The real-core result is a DEV-ROM observation on the pinned emulator core; it
is not physical-hardware proof and not System Card ABI evidence.

## 6. Residual risk

The shadow can silently desync from the VDC if any caller writes CR directly;
correct operation is claimed only under the no-direct-CR-write discipline.
The genuine EX_SPROFF behavior remains UNKNOWN, and Geargrafx observations are
not proof of physical hardware behavior.
