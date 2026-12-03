"""Host guard for Lane E observation conditions ($25/$1C). Docs-only."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "observation-conditions-25-1c.md"

class TestLaneEObservationConditions(unittest.TestCase):
    def test_doc_exists(self):
        self.assertTrue(DOC.is_file(), "observation conditions doc missing")

    def test_key_sections(self):
        text = DOC.read_text(encoding="utf-8")
        for marker in ("Observation entry-state capture set", "Harness / scaffold requirements", "Observation rows vs genuine ABI",
                       "BLOCKED_PERMISSION", "name-pointer probe", "cold + warm"):
            self.assertIn(marker, text, f"missing section marker: {marker}")

    def test_no_verified_promotion(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("release_eligible=false", text)
        self.assertIn("G5_OBSERVED=false", text)
        for bad in ("release_eligible=true", "G5_OBSERVED=true",
                    "genuine ABI VERIFIED", "genuine ABI OBSERVED"):
            self.assertNotIn(bad, text, f"forbidden promotion string: {bad}")

if __name__ == "__main__":
    unittest.main()
