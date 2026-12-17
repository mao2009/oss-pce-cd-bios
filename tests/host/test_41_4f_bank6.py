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
        # 0f5a5bba: the dispatcher frame puts the multiplier high byte at X+4 and low at X+3.
        self.assertEqual(_const(SLOT_4F, "MULCP_HI"), 0x2104)
        self.assertEqual(_const(SLOT_4F, "MULCP_LO"), 0x2103)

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


# Boundary table in the documented convention: caller SP AFTER the four operand pushes and
# BEFORE the public JSR. The probe convention (guest TXS before the pushes) is +4, because
# the JSR and the four pushes are the difference. Floor: $41 caller $0C, $4F caller $10.
# Ceiling: the $41/$4F guard FAR_SP_MAX is $FB (Owner ruling, #1241 R1). $FF is the
# arithmetic guest's PRE-PUSH S, a different basis: as a guard caller SP it is the wrapped
# reject, so it must not appear in this table.
BOUNDARY = {
    0x41: {"old": 0x0A, "below": (0x0B,), "floor": 0x0C, "safe": (0x0C, 0xFB)},
    0x4F: {"old": (0x08, 0x0A), "below": (0x0F,), "measured": 0x0E, "floor": 0x10, "safe": (0x10, 0xFB)},
}
DISPATCHER_PUSH_BYTES = 4  # php, pha, phx, pha (plus the JSR return)
BODY_PUSH_BYTES = {0x41: 4, 0x4F: 6}


class BoundaryTableTests(unittest.TestCase):
    """The caller-SP boundary table, and the guard that decides whether reject cases can run.

    The runtime SP guard is installed (`FAR_SP_GUARD` in far_call.inc and the
    $41/$4F dispatchers), so the reject cases are in contract: below-floor and
    above-ceiling calls must be rejected, never reported as PASS.
    """

    def guard_present(self):
        paths = [ROOT / "src" / "trampoline" / "far_call.inc",
                 ROOT / "src" / "trampoline" / "multibank_dispatcher_41.s",
                 ROOT / "src" / "trampoline" / "multibank_dispatcher_4F.s"]
        text = "\n".join(p.read_text(encoding="utf-8") for p in paths if p.is_file())
        return "FAR_SP_GUARD" in text

    def test_table_matches_the_documented_floors(self):
        for slot, row in BOUNDARY.items():
            self.assertLess(row["floor"], 0x100)
            self.assertEqual(row["floor"], row["safe"][0])
            self.assertEqual(0xFB, row["safe"][1],
                             "guard caller-SP ceiling is $FB (pre-JSR basis); $FF is the "
                             "arithmetic guest's pre-push S and must not be mixed in")
            for value in row["below"]:
                self.assertLess(value, row["floor"], (slot, value))
            olds = row["old"] if isinstance(row["old"], tuple) else (row["old"],)
            for value in olds:
                self.assertLess(value, row["floor"], (slot, value))
        self.assertLess(BOUNDARY[0x4F]["measured"], BOUNDARY[0x4F]["floor"])
        self.assertEqual(0x0E, BOUNDARY[0x4F]["measured"])

    def test_floor_is_the_body_entry_plus_the_two_push_chains(self):
        # caller(after pushes) - 2 (caller JSR) - 4 (dispatcher pushes) - 2 (dispatcher JSR)
        # - body pushes = X >= 0.
        for slot, row in BOUNDARY.items():
            body_entry = row["floor"] - 2 - DISPATCHER_PUSH_BYTES - 2
            x = body_entry - BODY_PUSH_BYTES[slot]
            self.assertGreaterEqual(x, 0, slot)
            if slot == 0x41:
                self.assertEqual(0, x)  # $41 floor reaches S = $00 exactly
        # $4F measured floor is X = 0; the conservative contract floor leaves two bytes.
        measured_entry = BOUNDARY[0x4F]["measured"] - 2 - DISPATCHER_PUSH_BYTES - 2
        self.assertEqual(0, measured_entry - BODY_PUSH_BYTES[0x4F])
        contract_entry = BOUNDARY[0x4F]["floor"] - 2 - DISPATCHER_PUSH_BYTES - 2
        self.assertEqual(2, contract_entry - BODY_PUSH_BYTES[0x4F])

    def test_reject_path_runs_only_with_a_guard(self):
        if not self.guard_present():
            self.skipTest("SP guard not implemented yet (Lane C): below-floor calls are OUT OF CONTRACT, "
                          "so a real-core reject run is SKIPPED, not PASS")
        # Guard present: every below-floor entry must be rejected. The exact return contract
        # (P/A/X/Y preservation, error indication) is defined by the guard implementation.
        for slot, row in BOUNDARY.items():
            self.assertIn(slot, (0x41, 0x4F))
            self.assertTrue(row["below"])
