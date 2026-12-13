# EX_BGOFF ($2F / $E08D) DEV-only contract (Issue #57)

**NOT a System Card BIOS. NOT a reference ABI. NOT game compatibility.**
Reference contract: **UNKNOWN / UNVERIFIED**. Provenance: **PENDING**.
DEV implementation: `src/overrides/slot_2F.s` (project-own, MIT).
This ROM stays DEV ONLY. Evidence: host model `tests/host/test_ex_bgoff_dev.py`; real-core
`tests/integration/geargrafx_dev_bgoff.py` (pinned Geargrafx).
`release_eligible` stays `false`.

## 1. Target

`EX_BGOFF`, slot `$2F` (decimal 47), candidate jump-table entry `$E08D`
(`$E000 + 3*$2F`, layout fact only, not ABI proof). Issue #57 asks for the
background-display-OFF contract. No public source defines the genuine callee,
so this document records only a **DEV-only project contract**. It is not
evidence for the reference behavior and never promotes the slot to VERIFIED.

## 2. Reference survey (REFERENCE_ONLY, no copy, no BIOS bytes)

| Source | What it says | Status |
|--------|--------------|--------|
| Zeograd tentative table | `EX_BGOFF` clears bit 7 of a RAM shadow; "does not update VDC reg #5" (sibling of EX_BGON/EX_DSPON). The shadow address conflicts with the same page's own register table. | HYPOTHESIS |
| Stum generation table | Name/entry mapping only; bodies move per generation. | HYPOTHESIS |
| pce-devel/huc equates | Caller-side name-to-entry equate. | SOURCE_SUPPORTED caller fact, not a callee contract |
| mckayemu/hugo HLE selector | Selector define, not an executable entry proof. | HYPOTHESIS |
| NEC HuC6270 manual + pinned Geargrafx notes | CR R05 bit 7 = BB, bit 6 = SB; high bits 13-15 unwritable. | SOURCE_SUPPORTED hardware facts |

No source defines A/X/Y/P, work-RAM, MPR, stack, IRQ, VDC/VRAM, error or timing
behavior for the genuine `$E08D` callee. The reference contract stays UNKNOWN.
The DEV head intentionally DIFFERS from the Zeograd note by writing VDC CR
immediately (same choice as the reviewed `$2E` EX_BGON and `$32` EX_DSPON
overrides).

## 3. DEV contract (`src/overrides/slot_2F.s`)

Mirrors the reviewed CR-shadow family (`slot_2E.s`, `slot_32.s`) with mask
`CLEAR_MASK = $80` (`AND #$7F`): clear BB only, keep SB and every other CR bit.

| Item | DEV contract |
|------|--------------|
| shadow | `$2502` = CR-low image (single writer: this family), `$2503` = `$A5` iff initialized, `$2504` reserved (never written) |
| magic meaning | `$A5` is an **initialization marker** only, not proof that the shadow matches hardware; the caller must **re-seed `$2502`/`$2503`** after any bypassing CR write. Desync is **out of contract** (stale shadow applied, no error) |
| MPR1 precondition | work RAM (`$F8`) mapped; the routine never remaps it |
| in | nothing read; X/Y never written |
| ok | VDC CR low := shadow `& $7F`; shadow published first, then `ST1`; CR high untouched; C=0; A/X/Y/MPRs restored; N/Z/V/D/I/T preserved |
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

`make dev-rom` on this branch: `OVERRIDES` stays below the reserved
`$E800-$EFFF` probe overlay with **8 bytes of headroom** in the current DEV
ledger (slot `$2F` itself is a 36-byte net increase; later CR-family bodies
`$30`/`$31` are counted too). The capacity floor is enforced by
`tests/host/test_dev_capacity_floor.py`.

## 5. Tests

- Host model: `tests/host/test_ex_bgoff_dev.py` (clear-bit cases, other-bit
  preservation, uninitialized reject, SP boundary, static source checks,
  ledger consistency). Model only, not an execution of the assembly.
- Real core: `tests/integration/geargrafx_dev_bgoff.py` (pinned cc65/Geargrafx,
  DEV ROM). Cases: BB set, SB kept, other bits kept, uninitialized reject,
  SP=$07 boundary. mutants that must be rejected: BB not cleared, SB spuriously
  cleared, other bits destroyed, CR high rewritten, stack-page smash, and
  reject bypass (`CMP #$A5 -> CMP #$00`).

## 6. Residual risk

The shadow can silently desync from the VDC if any caller writes CR directly;
correct operation is claimed only under the no-direct-CR-write discipline.
The genuine EX_BGOFF behavior remains UNKNOWN, and Geargrafx observations are
not proof of physical hardware behavior.
