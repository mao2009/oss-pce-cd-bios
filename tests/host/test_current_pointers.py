"""Current-pointer checks for public docs updated to the 2026-12-01 main snapshot (Issue #634).

These docs are dated/current pointers rather than full ledger claim blocks, so they
are not part of PUBLIC_DOCS in test_public_docs_current.py. Each must still carry
the current DEV/stub counts and snapshot commit, and must not retain the stale
18/81 or 19/81 figures.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
SLOTS = LEDGER["slots"]
TOTAL = 81
IMPLEMENTED = sum(1 for slot in SLOTS if slot.get("implementation"))
STUBS = TOTAL - IMPLEMENTED
SNAPSHOT = "233bd189"

FILES = [
    "docs/architecture.md",
    "docs/api-inventory.md",
    "docs/building.md",
    "docs/testing.md",
    "docs/system-card-rom.md",
    "docs/readme-visuals.md",
    "docs/README.md",
]


class CurrentPointersTest(unittest.TestCase):
    def test_ledger_derived_totals(self):
        self.assertEqual(len(SLOTS), TOTAL)

    def test_each_file_carries_current_pointer(self):
        for name in FILES:
            with self.subTest(doc=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertIn(f"{IMPLEMENTED}/{TOTAL}", text, f"{name} missing {IMPLEMENTED}/{TOTAL}")
                self.assertIn(SNAPSHOT, text, f"{name} missing snapshot {SNAPSHOT}")
                # "59" must appear near a stub label.
                stub_near = re.search(r"stub.{0,40}" + str(STUBS) + r"|" + str(STUBS) + r".{0,40}stub", text, re.IGNORECASE | re.DOTALL)
                self.assertIsNotNone(stub_near, f"{name} missing 59 near stub label")
                self.assertNotIn("18/81", text, f"{name} still contains stale 18/81")
                self.assertNotIn("19/81", text, f"{name} still contains stale 19/81")


if __name__ == "__main__":
    unittest.main()
