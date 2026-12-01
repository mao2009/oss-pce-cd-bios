"""HOST-ONLY repro for slot $33 EX_DSPOFF DEV contract gap (Lane F).

Dedicated host coverage for the DEV-only experimental $33 behaviour:
work-RAM shadow at $2502, initialization marker $A5 at $2503, C-flag
discipline (C=0 ok / C=1 reject). This is a project-own DEV contract only.

NOT a System Card BIOS. NOT a genuine ABI claim. NOT game compatibility.
No reference JSR ($E099) is executed or asserted. No ROM is built, linked,
or modified. No ./rom media is accessed (host synthetic model + static
source checks only). Real-core execution stays BLOCKED (no $33 override is
wired into the DEV ROM on this branch); the assemble smoke below SKIPs
(not PASSes) when the pinned cc65 toolchain is unavailable.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "ex_cr_family.s"
SPEC = ROOT / "spec" / "dev_implementations.json"

sys.path.insert(0, str(ROOT / "tools"))
from environment import executable, requires_cc65  # noqa: E402

SHADOW_LO_ADDR = 0x2502
MARKER_ADDR = 0x2503
MARKER_VALID = 0xA5
CLEAR_MASK = 0xC0  # BB (bit 7) + SB (bit 6)


def slot33_dev(shadow_lo, marker):
    """DEV-only $33 model: seeded shadow -> clear BB+SB, C=0; unseeded ->
    reject with C=1 and no VDC/shadow write. Returns
    (new_shadow_lo, marker, carry, vdc_written_or_None)."""
    if marker != MARKER_VALID:
        return shadow_lo, marker, 1, None
    cleared = shadow_lo & ~CLEAR_MASK & 0xFF
    return cleared, MARKER_VALID, 0, cleared


class DevModelTests(unittest.TestCase):
    def test_seeded_shadow_clears_bb_sb_and_reports_c0(self):
        for lo in (0x00, 0x40, 0x80, 0xC0, 0xFF, 0x4F, 0xB5):
            got_lo, got_marker, carry, written = slot33_dev(lo, MARKER_VALID)
            self.assertEqual(got_lo, lo & 0x3F, f"lo={lo:#04x}")
            self.assertEqual(got_marker, MARKER_VALID)
            self.assertEqual(carry, 0)
            self.assertEqual(written, lo & 0x3F)
            self.assertEqual(got_lo & CLEAR_MASK, 0)

    def test_unseeded_marker_rejects_with_c1_and_no_write(self):
        for lo, marker in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x00),
                           (0x00, 0x5A), (0xC0, 0x00), (0xFF, 0xFF)):
            got_lo, got_marker, carry, written = slot33_dev(lo, marker)
            self.assertEqual((got_lo, got_marker, carry, written),
                             (lo, marker, 1, None),
                             f"lo={lo:#04x} marker={marker:#04x}")

    def test_ok_path_is_stable(self):
        lo, _, _, _ = slot33_dev(0xF2, MARKER_VALID)
        self.assertEqual(slot33_dev(lo, MARKER_VALID), (lo, MARKER_VALID, 0, lo))

    def test_c_flag_discipline_ok_vs_reject(self):
        _, _, carry_ok, _ = slot33_dev(0xC0, MARKER_VALID)
        _, _, carry_reject, _ = slot33_dev(0xC0, 0x00)
        self.assertEqual(carry_ok, 0)
        self.assertEqual(carry_reject, 1)


class DevSourceStaticTests(unittest.TestCase):
    def _head(self):
        text = SRC.read_text(encoding="utf-8")
        return text.split(".ifdef NEED_CR33", 1)[1].split(".endif", 1)[0]

    def test_shadow_and_marker_discipline_in_head(self):
        head = self._head()
        self.assertIn("lda $2503", head)
        self.assertIn("cmp #$A5", head)
        self.assertIn("lda $2502", head)

    def test_mask_clears_bb_sb_only(self):
        head = self._head()
        self.assertIn("and #$3F", head)
        self.assertEqual(head.count("and #$3F"), 1)
        self.assertNotIn("ora ", head)

    def test_c_flag_tail_convention(self):
        text = SRC.read_text(encoding="utf-8")
        tail = text.split("cr_reject:", 1)[1]
        self.assertIn("sec", tail)
        self.assertIn("clc", tail)

    def test_head_is_exported_dev_only(self):
        self.assertIn(".export ex_dspoff, experimental_slot_33",
                      SRC.read_text(encoding="utf-8"))


class DevLedgerGapTests(unittest.TestCase):
    def test_ledger_stays_unwired_dev_only(self):
        import json
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        entry = next(s for s in data["slots"]
                     if s.get("candidate_name") == "EX_DSPOFF")
        self.assertIsNone(entry["implementation"])
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(entry["host_evidence"], [])
        self.assertEqual(entry["real_core_evidence"], [])
        self.assertEqual(entry["state"], "NOT_READY")


class ToolchainGateTests(unittest.TestCase):
    @requires_cc65
    def test_family_head_assembles_with_need_cr33(self):
        # Smoke only: the NEED_CR33 head assembles. SKIPs (never PASSes)
        # when the pinned cc65 toolchain is unavailable.
        ca65 = executable("ca65")
        with tempfile.TemporaryDirectory(prefix="pce-slot33-repro-") as td:
            obj = str(Path(td) / "ex_cr_family.o")
            subprocess.run([ca65, str(SRC), "-D", "NEED_CR33",
                            "-o", obj], check=True)
            self.assertTrue(Path(obj).is_file())


if __name__ == "__main__":
    unittest.main()
