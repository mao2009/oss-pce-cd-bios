"""W14-G diet evidence: slot $41 -> $4F shared epilogue (-2B) and slot $3E INC (-2B).

Host-only, cc65-gated (links the real DEV ROM). No emulator, no ./rom media,
no System Card compatibility claim. This pins the two diet deltas adopted on
branch agent/w14-g-cd-scsi:

- class H (same-bank shared tail, precedent: slot $42 -> div16u_finish in
  slot $43): slot $41 ends with JMP to mul16s_epilogue in slot $4F instead of
  its own pla,pla,ply,plp,rts. Net OVERRIDES -2 bytes.
- class F (RAM-only RMW): slot $3E zero-state seeding uses INC $2500 instead of
  LDA #1 / STA $2500. Net OVERRIDES -2 bytes.

Total OVERRIDES 0x59A -> 0x596 (-4), end $E7D6 -> $E7D2, floor $E800 intact,
end parity kept odd. ABI/IRQ/I/O/stack/MPR/flags contracts are unchanged: the
JMP touches no flags/stack, the shared bytes are the identical pop sequence,
and INC writes the same $01 to the same address with no device side effect.
"""
import importlib.util
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_rom import build, verify_dev_rom  # noqa: E402
from environment import requires_cc65  # noqa: E402

ROM_DIR = ROOT / "build" / "debug" / "bios-dev"
ROM_PATH = ROM_DIR / "dev-only-not-compatible-syscard3.pce"
MAP_PATH = ROM_DIR / "dev.map"

PRE_DIET_SIZE = 0x59A  # OVERRIDES bytes at base 87c5a29 (w12-c diet applied)
PRE_DIET_END = 0xE7D6  # last OVERRIDES byte at base
FLOOR = 0xE800  # probe-overlay floor: OVERRIDES must end strictly below


def _load_probe_mod():
    path = ROOT / "tests" / "integration" / "geargrafx_dev_mul16u.py"
    spec = importlib.util.spec_from_file_location("w14g_diet_probe_mod", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _module_size(map_text, object_name):
    """OVERRIDES bytes contributed by one linked object module (ld65 Modules list)."""
    size = 0
    in_module = False
    for line in map_text.splitlines():
        if line[:1].isspace():
            if in_module and line.split()[0] == "OVERRIDES":
                match = re.search(r"Size=([0-9A-Fa-f]+)", line)
                if match:
                    size += int(match.group(1), 16)
            continue
        in_module = line.strip() == f"{object_name}:"
    return size


def _segment_size(map_text):
    match = re.search(r"OVERRIDES\s+[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)\s+([0-9A-Fa-f]+)", map_text)
    return int(match.group(1), 16), int(match.group(2), 16)


def _labels(map_text):
    """Exported symbol -> address from the ld65 Exports list (several per line)."""
    return {name: int(addr, 16) for name, addr in re.findall(r"(\S+)\s+([0-9A-F]{6})\s+RLA", map_text)}


@requires_cc65
class W14GDietBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.TemporaryDirectory()
        out = Path(cls.tmp.name) / "real"
        cls.data = build(out, root=ROOT).read_bytes()
        cls.map_text = (out / "dev.map").read_text()
        verify_dev_rom(cls.data, root=ROOT)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        super().tearDownClass()

    def test_overrides_shrank_by_4_with_floor_intact(self):
        end, size = _segment_size(self.map_text)
        self.assertEqual(size, PRE_DIET_SIZE - 4)
        self.assertEqual(end, PRE_DIET_END - 4)
        self.assertLess(end, FLOOR - 1)  # last byte strictly below the floor
        self.assertEqual((end + 1) & 1, 1)  # next-free parity kept odd (MUL16S window)

    def test_per_module_deltas(self):
        self.assertEqual(_module_size(self.map_text, "slot_41.o"), 0x4F - 2)
        self.assertEqual(_module_size(self.map_text, "slot_3E.o"), 0x34 - 2)
        self.assertEqual(_module_size(self.map_text, "slot_4F.o"), 0x8A)  # tail owner unchanged

    def test_shared_epilogue_linkage(self):
        labels = _labels(self.map_text)
        ep = labels["mul16s_epilogue"]
        body41 = labels["api_slot_41"]
        size41 = _module_size(self.map_text, "slot_41.o")
        tail = self.data[body41 - 0xE000 + size41 - 3:body41 - 0xE000 + size41]
        self.assertEqual(tail, bytes((0x4C, ep & 0xFF, ep >> 8)))  # JMP abs to the shared tail
        self.assertEqual(0xE000 <= ep < 0xFFF6, True)
        self.assertEqual(self.data[ep - 0xE000:ep - 0xE000 + 5],
                         bytes((0x68, 0x68, 0x7A, 0x28, 0x60)))  # pla,pla,ply,plp,rts

    def test_shared_tail_matches_removed_sequence(self):
        # The bytes slot $41 used to carry inline are exactly the shared tail bytes.
        labels = _labels(self.map_text)
        ep = labels["mul16s_epilogue"]
        body4f = labels["api_slot_4F"]
        size4f = _module_size(self.map_text, "slot_4F.o")
        owned = self.data[body4f - 0xE000 + size4f - 7:body4f - 0xE000 + size4f]
        self.assertEqual(owned, bytes((0x68, 0x68, 0x68, 0x68, 0x7A, 0x28, 0x60)))
        shared = self.data[ep - 0xE000:ep - 0xE000 + 5]
        self.assertEqual(owned[-5:], shared)

    def test_slot_3e_uses_inc_and_keeps_layout(self):
        labels = _labels(self.map_text)
        body = labels["api_slot_3E"] - 0xE000
        code = self.data[body:body + _module_size(self.map_text, "slot_3E.o")]
        self.assertIn(bytes((0xEE, 0x00, 0x25)), code)  # INC $2500
        self.assertNotIn(bytes((0xA9, 0x01, 0x8D, 0x00, 0x25)), code)  # LDA #1 / STA gone
        self.assertEqual(code[-1], 0x60)  # still ends RTS (layout parity NOP kept)
        self.assertIn(bytes((0xEA,)), code)  # the MUL16S-window parity NOP is untouched


@requires_cc65
class W14GProbeResolverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.TemporaryDirectory()
        out = Path(cls.tmp.name) / "real"
        cls.data = build(out, root=ROOT).read_bytes()
        cls.map_text = (out / "dev.map").read_text()
        cls.mod = _load_probe_mod()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        super().tearDownClass()

    def test_resolver_follows_shared_tail_to_shared_plp(self):
        labels = _labels(self.map_text)
        code_at = labels["api_slot_41"] - 0xE000
        ep = labels["mul16s_epilogue"] - 0xE000
        got = self.mod.resolve_plp_rts(bytes(self.data), code_at, self.map_text)
        self.assertEqual(got, ep + 3)  # the shared PLP inside the slot $4F tail
        self.assertEqual(self.data[got:got + 2], b"\x28\x60")

    def test_resolver_keeps_plain_layout(self):
        blob = bytearray(b"\x08\xD8" + b"\xEA" * 100)
        blob[20:22] = b"\x28\x60"
        self.assertEqual(self.mod.resolve_plp_rts(bytes(blob), 0, "slot_41.o: nothing"), 20)

    def test_resolver_rejects_layouts_fail_closed(self):
        blob = bytes(b"\x08\xD8" + b"\xEA" * 120)  # no PLP;RTS, no JMP
        with self.assertRaises(ValueError):
            self.mod.resolve_plp_rts(blob, 0, "slot_41.o:\n    OVERRIDES         Offs=00019B  Size=00004D")
        bad_target = bytearray(b"\x08\xD8" + b"\xEA" * 117 + b"\x4C\x00\xE0")  # JMP to non-PLP
        with self.assertRaises(ValueError):
            self.mod.resolve_plp_rts(bytes(bad_target), 0,
                                      "slot_41.o:\n    OVERRIDES         Offs=00019B  Size=00004D")
        with self.assertRaises(ValueError):  # no dev.map size to resolve the JMP
            self.mod.resolve_plp_rts(bytes(bad_target), 0, "no modules here")


if __name__ == "__main__":
    unittest.main()
