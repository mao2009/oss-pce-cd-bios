"""Lane E BLOCKED_CAPACITY basis: bank0 $E800 headroom vs queued DEV bodies.

Refs #926 (diet tracker), #1011 (EX_DMAMOD slot $34, open PR), #54 (EX_IRQON
slot $2C), #1020 (multibank parent). Host-only, cc65-gated. No emulator, no
./rom/ media, no System Card compatibility claim.

Scope discipline (no silent intake of unmerged spec):
- The only ROM built from project sources here is the MERGED tree
  (origin/main worktree root). No open-PR branch is checked out, read for
  content, copied, or linked.
- The overflow fixtures are synthetic NOP sleds sized from budgets, never
  project ABI code: slot $2C exists in the merged spec/api_slots.json
  candidate mapping, and the 44-byte body is pure `nop` + `rts`.
- The $34/$47/$50 net budgets (35/55/64) are cited as measurements of
  unmerged PR lanes (their own dev.map module sizes minus the 5-byte
  FALLBACK stub, an arithmetic fact of the layout, not merged spec). If any
  of those PRs revise their bodies, only the cited messages go stale; the
  $2C fixture proof and the headroom measurement stand on the merged tree.

What this pins (fail-closed: any of these turning false means bank0 capacity
changed and docs/1020-mb-laneE-capacity-survey.md must be re-surveyed):
- OVERRIDES ends at $E7EA on the base commit, headroom to the $E800 probe-
  overlay floor is 21 bytes (docs/1020-mb-laneE-capacity-survey.md section 1).
- 21 < 39, so the E2 slot-$2C net budget (+39 B) does not fit (BLOCKED).
- A synthetic 44 B slot-$2C body links fine and passes verify_dev_rom (the
  documented blind spot) but trips the capacity floor.
"""
import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_rom import build, verify_dev_rom  # noqa: E402
from environment import requires_cc65  # noqa: E402

# Net bank0 growth per added override = body bytes minus the 5-byte FALLBACK
# stub (LDX #slot + JMP) the override replaces. Sources: task budget for E2
# ($2C +39 B net); open-PR-lane dev.map module sizes for the rest ($34 R1
# 40 B -> +35; $47 60 B -> +55; $50 69 B -> +64). Unmerged measurements, not pins.
E2_SLOT_2C_NET = 39
DMAMOD_SLOT_34_NET = 35
ATNI_SLOT_47_NET = 55
DIV8U_SLOT_50_NET = 64

# Measured basis on origin/main 9bed9805 (see docs/1020-mb-laneE-capacity-survey.md).
BASIS_OVERRIDES_END = 0xE7EA
BASIS_HEADROOM = 21


def _load_floor_helpers():
    """Reuse the merged-tree floor checker (no logic duplicated here)."""
    path = ROOT / "tests" / "host" / "test_dev_capacity_floor.py"
    spec = importlib.util.spec_from_file_location("mb_laneE_floor_mod", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    map_path = ROOT / "tests" / "integration" / "geargrafx_dev_mul16s.py"
    map_spec = importlib.util.spec_from_file_location("mb_laneE_map_mod", map_path)
    map_mod = importlib.util.module_from_spec(map_spec)
    sys.modules[map_spec.name] = map_mod
    map_spec.loader.exec_module(map_mod)
    return mod.check_capacity_floor, mod.FLOOR, map_mod.parse_dev_map_segments


check_capacity_floor, FLOOR, parse_dev_map_segments = _load_floor_helpers()


def _synthetic_root(folder, slot_hex, body_bytes):
    """Temp-only over-floor fixture root: synthetic NOP sled, never merged."""
    root = folder / f"slot-{slot_hex}-root"
    shutil.copytree(ROOT / "src", root / "src", dirs_exist_ok=True)
    body = " nop\n" * (body_bytes - 1) + " rts\n"
    (root / "src" / "overrides" / f"slot_{slot_hex}.s").write_text(
        '.setcpu "huc6280"\n.segment "OVERRIDES"\n'
        f".export api_slot_{slot_hex}\napi_slot_{slot_hex}:\n" + body,
        encoding="utf-8")
    return root


@requires_cc65
class LaneEBlockedCapacityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        out = cls.folder / "real"
        cls.rom = build(out, root=ROOT).read_bytes()
        cls.map_text = (out / "dev.map").read_text()
        cls.segments = parse_dev_map_segments(cls.map_text)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_basis_headroom_matches_survey(self):
        """Pin the BLOCKED basis to the merged tree; fail closed on any drift."""
        end = self.segments["OVERRIDES"]["end"]
        self.assertEqual(BASIS_OVERRIDES_END, end,
                         f"OVERRIDES end moved ${end:04X}: re-survey "
                         "docs/1020-mb-laneE-capacity-survey.md before trusting this lane")
        headroom = FLOOR - end - 1
        self.assertEqual(BASIS_HEADROOM, headroom,
                         f"headroom is {headroom}B, not {BASIS_HEADROOM}B: re-survey the lane")
        # The real ROM itself stays below the floor (structural, not just pinned).
        check_capacity_floor(self.rom, self.segments)
        verify_dev_rom(self.rom, root=ROOT)

    def test_headroom_below_every_queued_net_budget(self):
        """BLOCKED inequalities: no queued body fits in the measured headroom."""
        headroom = FLOOR - self.segments["OVERRIDES"]["end"] - 1
        for name, net in (("$2C/E2", E2_SLOT_2C_NET),
                          ("$34/PR#1011", DMAMOD_SLOT_34_NET),
                          ("$47/PR#1010", ATNI_SLOT_47_NET),
                          ("$50/PR#1012", DIV8U_SLOT_50_NET)):
            self.assertLess(headroom, net,
                            f"headroom {headroom}B now covers {name} net +{net}B: "
                            "capacity changed, re-survey and revisit BLOCKED_CAPACITY")

    def test_e2_synthetic_body_trips_the_floor(self):
        """RED proof of the E2 claim on the merged tree: 44 B body, +39 B net."""
        body_bytes = E2_SLOT_2C_NET + 5  # 44 B: the 5 B stub it replaces + 39 B net
        root = _synthetic_root(self.folder, "2C", body_bytes)
        out = self.folder / "e2-out"
        rom = build(out, root=root).read_bytes()
        verify_dev_rom(rom, root=root)  # old gates stay green: the documented blind spot
        segments = parse_dev_map_segments((out / "dev.map").read_text())
        net = segments["OVERRIDES"]["end"] - self.segments["OVERRIDES"]["end"]
        self.assertEqual(E2_SLOT_2C_NET, net,
                         f"E2 fixture net growth is {net}B, expected {E2_SLOT_2C_NET}B")
        with self.assertRaisesRegex(ValueError, "probe overlay"):
            check_capacity_floor(rom, segments)


if __name__ == "__main__":
    unittest.main()
