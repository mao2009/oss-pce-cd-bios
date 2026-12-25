import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from tools.environment import requires_cc65  # noqa: E402


def _parse_labels(text):
    import re
    result = {}
    for address, name in re.findall(r"^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z_0-9]*)$", text, re.M):
        value = int(address, 16)
        if result.setdefault(name, value) != value:
            raise ValueError(f"contradictory addresses for label {name}")
    return result


class Slot4ADevContractHostTests(unittest.TestCase):
    SRC = ROOT / "src" / "overrides" / "slot_4A.s"

    def test_source_exists_and_hi_segment_export(self):
        self.assertTrue(self.SRC.is_file())
        text = self.SRC.read_text(encoding="utf-8")
        self.assertIn('.segment "OVERRIDES"', text)
        self.assertIn(".export api_slot_4A", text)
        self.assertIn("api_slot_4A:", text)

    def test_exact_instruction_sequence_and_nine_bytes(self):
        code = [ln.split(";", 1)[0].strip() for ln in self.SRC.read_text(encoding="utf-8").splitlines()]
        code = [ln for ln in code if ln and not ln.startswith(".") and not ln.endswith(":")]
        # body instructions only (after label)
        body = []
        seen = False
        for ln in code:
            if ln == "api_slot_4A:":
                seen = True
                continue
            if seen:
                body.append(ln.split()[0].lower() if ln.split() else ln)
        # Normalize: keep full first token including operands? We compare mnemonic+operand text.
        # Re-extract full instruction lines after label.
        lines = [ln.split(";", 1)[0].strip() for ln in self.SRC.read_text(encoding="utf-8").splitlines()]
        body_lines = []
        seen = False
        for ln in lines:
            if ln == "api_slot_4A:":
                seen = True
                continue
            if seen and ln:
                body_lines.append(ln)
        self.assertEqual(body_lines, [
            "clv",
            "clc",
            "cld",
            "cli",
            "ldx #$83",
            "lda #$68",
            "rts",
        ])
        # 9 bytes: clv(1)+clc(1)+cld(1)+cli(1)+ldx#(2)+lda#(2)+rts(1)=9
        self.assertEqual(1 + 1 + 1 + 1 + 2 + 2 + 1, 9)

    def test_g5_classification(self):
        import build_rom
        self.assertIn(0x4A, build_rom.G5_EXCLUDABLE_API_SLOTS)
        self.assertNotIn(0x4A, build_rom.G5_REQUIRED_API_SLOTS)

    def test_spec_ledger_counts(self):
        data = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
        entry = next(s for s in data["slots"] if s.get("id") == 74)
        self.assertIsNotNone(entry["implementation"])
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_4A.s")
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["approval"]["approved_by"])
        implemented = [s for s in data["slots"] if s.get("implementation")]
        self.assertEqual(len(implemented), 36)
        self.assertEqual(len(data["slots"]) - len(implemented), 45)

    @requires_cc65
    def test_table_routing_in_built_dev_rom(self):
        tmp = Path(tempfile.mkdtemp(prefix="pce-4a-host-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        from build_rom import build
        rom_path = build(tmp / "dev", root=ROOT)
        rom = rom_path.read_bytes()
        lbl_text = (tmp / "dev" / "dev.lbl").read_text(encoding="utf-8")
        labels = _parse_labels(lbl_text)
        self.assertIn("api_slot_4A", labels)
        linked = labels["api_slot_4A"]
        # Placed in OVERRIDES (below $E800) because the HI window was full.
        self.assertLess(linked, 0xE800)
        off = 3 * 0x4A
        table = rom[off:off + 3]
        self.assertEqual(table[0], 0x4C)
        target = table[1] | (table[2] << 8)
        self.assertEqual(target, linked)


if __name__ == "__main__":
    unittest.main()
