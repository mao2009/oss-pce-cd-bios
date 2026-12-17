"""Placement policy for OVERRIDES vs OVERRIDES_HI (Owner ruling 1.A)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_rom import (  # noqa: E402
    EXISTING_OVERRIDE_SLOTS,
    OVERRIDES_HI_START,
    PROBE_OVERLAY_END,
    VECTORS_START,
    override_code,
    slot_may_use_overrides_hi,
)


def _dbg(slot, segment, address, size=3):
    return {
        "mod": [{"id": "1", "name": f"slot_{slot:02X}.o"}],
        "file": [{"id": "2", "mod": "1"}],
        "seg": [{"id": "3", "name": segment, "start": f"0x{address:04X}"}],
        "span": [{"id": "4", "seg": "3", "start": "0", "size": str(size)}],
        "line": [{"file": "2", "span": "4"}],
    }


class TestOverridesHiPlacementPolicy(unittest.TestCase):
    def test_baseline_matches_implementation_ledger(self):
        # The static baseline is the set of PRE-EXISTING APIs and must never
        # absorb a genuinely NEW slot: every implemented slot is either in the
        # baseline (OVERRIDES, below the probe overlay) or is actually placed
        # in OVERRIDES_HI by its source. The baseline itself stays static.
        ledger = json.loads((ROOT / "spec" / "dev_implementations.json").read_text())
        implemented = {s["id"] for s in ledger["slots"] if s.get("implementation")}
        hi_slots = {int(p.stem.removeprefix("slot_"), 16)
                    for p in (ROOT / "src" / "overrides").glob("slot_*.s")
                    if '.segment "OVERRIDES_HI"' in p.read_text(encoding="utf-8")}
        self.assertTrue(EXISTING_OVERRIDE_SLOTS <= implemented)
        self.assertFalse(EXISTING_OVERRIDE_SLOTS & hi_slots)
        # A new API may be placed in OVERRIDES_HI or, when bank0 headroom
        # allows, directly in OVERRIDES. $50 is the latter (Lane C).
        self.assertTrue(hi_slots <= implemented)
        self.assertTrue(EXISTING_OVERRIDE_SLOTS <= implemented - hi_slots)
        self.assertIn(0x50, implemented - hi_slots)

    def test_existing_slot_in_overrides_hi_rejected(self):
        # An existing API body (slot $1E is in the baseline) must not move.
        self.assertFalse(slot_may_use_overrides_hi(0x1E))
        self.assertIn(0x1E, EXISTING_OVERRIDE_SLOTS)
        with self.assertRaisesRegex(ValueError, r"existing API body|NEW APIs only"):
            override_code(_dbg(0x1E, "OVERRIDES_HI", OVERRIDES_HI_START), 0x1E)

    def test_new_slot_in_overrides_hi_accepted(self):
        # Slot $03 is not in the existing baseline -> genuinely new.
        self.assertTrue(slot_may_use_overrides_hi(0x03))
        self.assertNotIn(0x03, EXISTING_OVERRIDE_SLOTS)
        self.assertEqual(override_code(_dbg(0x03, "OVERRIDES_HI", OVERRIDES_HI_START), 0x03),
                         [(OVERRIDES_HI_START, 3)])

    def test_overrides_hi_overlap_overlay_or_vectors_rejected(self):
        # Inside $E800-$EFFF overlay.
        with self.assertRaisesRegex(ValueError, r"outside the bank0 tail"):
            override_code(_dbg(0x03, "OVERRIDES_HI", 0xE900), 0x03)
        # Overlapping VECTORS ($FFF6).
        with self.assertRaisesRegex(ValueError, r"outside the bank0 tail"):
            override_code(_dbg(0x03, "OVERRIDES_HI", 0xFFF4, size=3), 0x03)
        # Boundary sanity: just below VECTORS is allowed.
        self.assertEqual(override_code(_dbg(0x03, "OVERRIDES_HI", 0xFFF3, size=3), 0x03),
                         [(0xFFF3, 3)])

    def test_existing_overrides_placement_accepted(self):
        self.assertEqual(override_code(_dbg(0x1E, "OVERRIDES", 0xE200), 0x1E),
                         [(0xE200, 3)])


if __name__ == "__main__":
    unittest.main()
