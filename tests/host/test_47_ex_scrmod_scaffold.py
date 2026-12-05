import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "ex_scrmod.s"
DOC = ROOT / "docs" / "47-ex-scrmod-contract.md"
B1_DOC = ROOT / "docs" / "47-ex-scrmod-b1.md"


class ExScrmodScaffoldGuardTests(unittest.TestCase):
    def test_scaffold_source_exists_and_is_fail_closed_experimental(self):
        self.assertTrue(SRC.exists(), "src/ex_scrmod.s missing")
        text = SRC.read_text(encoding="utf-8")
        # Safety/non-promotion markers
        for needle in [
            "EXPERIMENTAL",
            "NOT a compatible System Card BIOS",
            "NOT the genuine EX_SCRMOD ABI",
            "NOT release eligible",
            "NOT DEV_CALLABLE",
            "SIMULATED",
            "NO VDC/MMIO writes",
        ]:
            self.assertIn(needle, text)
        # Must not claim genuine ABI verification or production readiness.
        lower = text.lower()
        for bad in ["genuine abi verified", "release_eligible=true", "production adoption"]:
            self.assertNotIn(bad, lower)

    def test_scaffold_is_preservation_only_no_io_side_effect_ops(self):
        text = SRC.read_text(encoding="utf-8")
        # Preservation-only return shape.
        for op in ["php", "pha", "phx", "phy", "ply", "plx", "pla", "plp", "rts"]:
            self.assertRegex(text, rf"(?m)^\s*{op}\b")
        # No MMIO/VDC/remap/interrupt-control instructions expected for B1 scaffold.
        forbidden = ["tam", "tma", "st0", "st1", "st2", "sta $0000", "sta $0002", "sta $0003", "sei", "cli", "txs"]
        for op in forbidden:
            self.assertNotRegex(text.lower(), rf"(?m)^\s*{re.escape(op.lower())}\b")

    def test_contract_docs_present(self):
        self.assertTrue(DOC.exists(), "docs/47-ex-scrmod-contract.md missing")
        self.assertTrue(B1_DOC.exists(), "docs/47-ex-scrmod-b1.md missing")
        doc = DOC.read_text(encoding="utf-8").lower()
        self.assertIn("synthetic", doc)
        # Must not claim verification/promotion.
        self.assertNotIn("genuine abi verified: true", doc)
        self.assertNotIn("release_eligible=true", doc)


if __name__ == "__main__":
    unittest.main()
