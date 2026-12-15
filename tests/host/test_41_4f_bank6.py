"""$41/$4F bank6 migration: operand offset applied only to caller operands (host-only).

Pins the body-side operand offset variant (Owner ruling 2.A) for
src/bank6/slot_41_bank6.s / slot_4F_bank6.s:
- caller-operand accesses are +6 from the direct frame (the dispatcher net cost
  derived in docs/research/mb41-4f-mul16-bank6.md);
- body temporaries, the body return address, the dispatcher saves and the
  shared epilogue are never offset.

A failure means an operand access drifted back to a direct-frame offset (which
would read the dispatcher's saved MPR6/X/A/P or the caller return address) or a
temporary was wrongly offset.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

BANK6 = ROOT / "src" / "bank6"
SLOT_41 = BANK6 / "slot_41_bank6.s"
SLOT_4F = BANK6 / "slot_4F_bank6.s"
OFFSET = 6


def _code(path):
    return "\n".join(line.split(";")[0] for line in path.read_text(encoding="utf-8").splitlines())


def _op(code):
    m = re.search(r"^OP\s*=\s*(\d+)", code, re.MULTILINE)
    assert m, "OP"
    return int(m.group(1))


def _const_from(code, name):
    m = re.search(rf"^{name}\s*=\s*(\$[0-9A-Fa-f]+|\d+)(\s*\+\s*OP)?", code, re.MULTILINE)
    assert m, name
    value = m.group(1)
    base = int(value[1:], 16) if value.startswith("$") else int(value)
    return base + _op(code) if m.group(2) else base


def _const(path, name):
    return _const_from(_code(path), name)


class OperandOffsetTests(unittest.TestCase):
    def test_slot41_operand_constants_are_direct_plus_six(self):
        self.assertEqual(_const(SLOT_41, "OP"), OFFSET)
        self.assertEqual(_const(SLOT_41, "MUL_HI"), 0x2107 + OFFSET)
        self.assertEqual(_const(SLOT_41, "MUL_LO"), 0x2108 + OFFSET)
        self.assertEqual(_const(SLOT_41, "MC_HI"), 0x2109 + OFFSET)
        self.assertEqual(_const(SLOT_41, "MC_LO"), 0x210A + OFFSET)
        # Body temporaries keep the direct-frame addresses.
        self.assertEqual(_const(SLOT_41, "HIGH_LO"), 0x2101)
        self.assertEqual(_const(SLOT_41, "HIGH_HI"), 0x2102)

    def test_slot4f_operand_constants_are_direct_plus_six(self):
        self.assertEqual(_const(SLOT_4F, "OP"), OFFSET)
        self.assertEqual(_const(SLOT_4F, "MUL_HI"), 0x2109 + OFFSET)
        self.assertEqual(_const(SLOT_4F, "MUL_LO"), 0x210A + OFFSET)
        self.assertEqual(_const(SLOT_4F, "MC_HI"), 0x210B + OFFSET)
        self.assertEqual(_const(SLOT_4F, "MC_LO"), 0x210C + OFFSET)
        self.assertEqual(_const(SLOT_4F, "EARLY_MUL_HI"), 0x2105 + OFFSET)
        self.assertEqual(_const(SLOT_4F, "EARLY_MUL_LO"), 0x2106 + OFFSET)
        # Body temporaries keep the direct-frame addresses.
        self.assertEqual(_const(SLOT_4F, "HIGH_LO"), 0x2101)
        self.assertEqual(_const(SLOT_4F, "HIGH_HI"), 0x2102)
        self.assertEqual(_const(SLOT_4F, "MULCP_HI"), 0x2103)
        self.assertEqual(_const(SLOT_4F, "MULCP_LO"), 0x2104)

    def test_no_literal_caller_operand_offset_in_bodies(self):
        # Every indexed access uses a named constant; a literal direct-frame
        # operand offset would bypass the +6 and hit a dispatcher save.
        for path, operands in ((SLOT_41, {0x2107, 0x2108, 0x2109, 0x210A}),
                               (SLOT_4F, {0x2105, 0x2106, 0x2109, 0x210A, 0x210B, 0x210C})):
            code = _code(path)
            used = {int(v, 16) for v in re.findall(r"\$21([0-9A-Fa-f]{2}),x", code)}
            self.assertFalse(used & operands, (path.name, sorted(hex(v) for v in used & operands)))

    def test_wrong_operand_offset_mutation_is_detected(self):
        # Sensitivity: with OP mutated to 5 the same invariant must fail, so a
        # real drift away from +6 cannot pass the pin above silently.
        for path, name in ((SLOT_41, "MUL_HI"), (SLOT_4F, "EARLY_MUL_LO")):
            with self.subTest(path=path.name, name=name):
                mutated = _code(path).replace("OP = 6", "OP = 5")
                self.assertNotEqual(_const_from(mutated, name), _const(path, name))

    def test_shared_epilogue_is_in_bank6_and_not_offset(self):
        code = _code(SLOT_4F)
        self.assertIn("mul16s_epilogue:", code)
        tail = code.split("mul16s_epilogue:", 1)[1]
        for insn in ("pla", "ply", "plp", "rts"):
            self.assertIn(insn, tail)
        self.assertNotRegex(tail, r"\$21[0-9A-Fa-f]{2},x")


class MapTests(unittest.TestCase):
    def test_dev_map_places_both_slots_in_bank6(self):
        import json
        m = json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))
        self.assertEqual(m["slots"]["41"]["bank"], 6)
        self.assertEqual(m["slots"]["4F"]["bank"], 6)
        self.assertEqual(m["slots"]["41"]["body_start"], "0xC000")
        # $4F follows the $41 body; its dispatcher FAR_ENTRY must agree.
        self.assertEqual(m["slots"]["4F"]["body_start"], "0xC04F")
        entry = re.search(r"^FAR_ENTRY\s*=\s*\$([0-9A-Fa-f]+)",
                          (ROOT / "src" / "trampoline" / "multibank_dispatcher_4F.s")
                          .read_text(encoding="utf-8"), re.MULTILINE)
        self.assertIsNotNone(entry)
        self.assertEqual(int(entry.group(1), 16), 0xC04F)


if __name__ == "__main__":
    unittest.main()
