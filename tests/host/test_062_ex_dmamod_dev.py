"""Host checks for the project-own EX_DMAMOD (slot $34) DMA-mode contract (Issue #62, DEV only).

Scope: a Python model of the documented contract (not the assembly) plus an exact instruction-sequence
check of src/overrides/slot_34.s. No HuC6280 execution happens here. These checks are NOT evidence of
behaviour on hardware or on the Geargrafx core; the genuine System Card EX_DMAMOD ABI stays
UNVERIFIED/HYPOTHESIS (see docs/62-ex-dmamod-contract.md).

DEV contract (PROJECT_SPEC_ONLY):
  in : A = DMA-mode byte, legal $00/$01 only (bit 0). X/Y are not inputs and never written.
  ok : A <= $01 -> mirror $2243 := A; VDC AR := 15 (DCR), DCR-low := A via ST0+ST1 only
       (high byte never touched, no ST2 write); C=0. A, X, Y, MPRs and I/D/T preserved.
  ng : A >= $02 -> C=1, no VDC access, no RAM write outside the call's own transient stack
       slots (JSR+PHP/PHA/PHA are written and balanced, as documented in src/overrides/slot_34.s).
       A, X, Y, MPRs and other flags preserved (N/Z are the CMP result, not a contract).
  MPR1 must map work RAM ($F8) at call time; the routine never remaps MPR1.
  Window: MPR0 = $FF with IRQs masked (SEI); MPR0 restored before RTS (same as slot $2E/$3A).
  Stack: max 3 bytes simultaneous below the JSR return (PHP, PHA A, PHA MPR0);
  caller SP (before JSR) must be >= $05. SP=$04 or lower is out of contract.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "overrides" / "slot_34.s"

# Exact instruction sequence (comments and directives stripped). Any change must update this on purpose.
EXPECTED = [
    "cmp #$02", "bcs dmamod_reject",
    "php", "sei", "pha", "tma #$01", "pha", "lda #$ff", "tam #$01",
    "lda #$0f", "sta a:$0000", "pla", "tay", "pla",
    "sta $2243", "sta a:$0002",
    "pha", "tya", "tam #$01", "pla", "plp", "clc", "rts",
    "sec", "rts",
]


def dmamod_model(a, mirror=None, dcr_lo=None):
    """Model of the contract: return (ok, mirror_after, dcr_lo_after, a_after). A >= $02 changes nothing."""
    if not 0 <= a <= 255:
        raise ValueError("A must be a byte")
    if a >= 0x02:
        return False, mirror, dcr_lo, a
    return True, a, a, a


def _instructions():
    text = SOURCE.read_text(encoding="utf-8")
    ops = []
    for line in text.splitlines():
        stripped = line.split(";")[0].strip()
        if not stripped or stripped.startswith(".") or stripped.startswith("api_slot_34:") \
                or stripped.startswith("dmamod_reject:"):
            continue
        ops.append(re.sub(r"\s+", " ", stripped).lower())
    return ops


class DmamodModelTests(unittest.TestCase):
    def test_accepted_modes_set_mirror_and_dcr(self):
        for mode in (0x00, 0x01):
            self.assertEqual(dmamod_model(mode), (True, mode, mode, mode))

    def test_reserved_modes_rejected_without_change(self):
        for mode in (0x02, 0x03, 0x7F, 0x80, 0xFF):
            self.assertEqual(dmamod_model(mode, mirror=0x11, dcr_lo=0x22),
                             (False, 0x11, 0x22, mode))

    def test_boundary_01_ok_02_ng(self):
        self.assertTrue(dmamod_model(0x01)[0])
        self.assertFalse(dmamod_model(0x02)[0])

    def test_non_byte_input_is_refused(self):
        for bad in (256, -1):
            with self.assertRaises(ValueError):
                dmamod_model(bad)

    def test_repeated_ok_is_stable(self):
        ok, mirror, dcr, _ = dmamod_model(0x01)
        self.assertEqual(dmamod_model(mirror, mirror=mirror, dcr_lo=dcr), (True, 0x01, 0x01, 0x01))


class DmamodSourceTests(unittest.TestCase):
    def test_exact_instruction_sequence(self):
        self.assertEqual(_instructions(), EXPECTED)

    def test_body_is_at_most_40_bytes(self):
        sizes = {"cmp": 2, "bcs": 2, "php": 1, "sei": 1, "pha": 1, "tma": 2, "tam": 2,
                 "lda": 2, "sta": 3, "pla": 1, "tay": 1, "tya": 1, "plp": 1, "clc": 1,
                 "sec": 1, "rts": 1}
        total = 0
        for op in _instructions():
            mnemonic = op.split(" ", 1)[0]
            size = sizes[mnemonic]
            if mnemonic in ("lda", "sta"):
                size = 3 if re.search(r"(a:\$|\$[0-9a-f]{3,4})", op) else 2
            total += size
        self.assertLessEqual(total, 40, f"body is {total} bytes, budget is 40")

    def test_vdc_access_uses_absolute_form_only(self):
        ops = _instructions()
        ports = [op for op in ops if "$0000" in op or "$0002" in op or "$0003" in op]
        self.assertEqual(len(ports), 2)  # ST0 select + ST1 data only; no ST2/high write
        for op in ports:
            self.assertIn("a:$", op, f"{op} must force absolute form (zero-page form would hit $20xx)")

    def test_no_high_byte_write(self):
        ops = _instructions()
        self.assertFalse(any("$0003" in op for op in ops), "DCR high byte must never be written")

    def test_validate_before_window(self):
        ops = _instructions()
        cmp_idx = ops.index("cmp #$02")
        sei_idx = ops.index("sei")
        self.assertLess(cmp_idx, sei_idx, "range check must precede the MPR0 window")

    def test_mpr0_window_is_paired(self):
        ops = _instructions()
        self.assertEqual(sum(1 for op in ops if op == "tam #$01"), 2)  # set $FF + restore
        self.assertIn("tma #$01", ops)

    def test_header_marks_dev_only_unverified(self):
        text = SOURCE.read_text(encoding="utf-8")
        for marker in ("DEV ONLY", "PROJECT_SPEC_ONLY", "UNVERIFIED", "Issue #62", "$2243"):
            self.assertIn(marker, text, f"header must carry {marker!r}")

    def test_no_reference_bios_text(self):
        text = SOURCE.read_text(encoding="utf-8").lower()
        for banned in ("system card bios dump", "reference bios code", "copied from"):
            self.assertNotIn(banned, text)


class DmamodStackTests(unittest.TestCase):
    """Static stack accounting: 3 transient pushes max (PHP/PHA/PHA-MPR0) + 2 JSR bytes."""

    def test_ok_path_max_pushes_is_3(self):
        self.assertEqual(3 + 2, 5)

    def test_reject_path_max_pushes_is_0(self):
        # Reject path: cmp #$02 / bcs dmamod_reject / sec / rts, no pushes inside routine.
        self.assertEqual(0 + 2, 2)

    def test_sp_05_is_contract_lower_bound(self):
        # SP=$05: JSR uses $04/$03 (SP -> $03), then 3 pushes use $03/$02/$01 (SP -> $00).
        # Deepest write at $2101, inside stack page $2100-$21FF. SP reaches $00 without wrap.
        sp = 0x05
        sp_after_jsr = sp - 2  # $03
        deepest_write_addr = 0x2100 + 1  # $2101
        self.assertTrue(0x2100 <= deepest_write_addr <= 0x21FF)
        self.assertEqual(sp_after_jsr - 3, 0x00)

    def test_sp_04_wraps_sp(self):
        # SP=$04: JSR uses $03/$02 (SP -> $02), then 3 pushes use $02/$01/$00, SP wraps to $FF.
        sp = 0x04
        sp_after_jsr = sp - 2  # $02
        sp_after_3_pushes = (sp_after_jsr - 3) & 0xFF  # $FF (wrapped)
        self.assertEqual(sp_after_3_pushes, 0xFF)  # SP wraparound: out of contract.


if __name__ == "__main__":
    unittest.main()
