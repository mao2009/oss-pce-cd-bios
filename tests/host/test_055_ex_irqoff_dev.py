"""MODEL-ONLY host check of the DEV EX_IRQOFF contract (slot $2D, Issue #55). Not the System Card ABI.

This host test checks a Python model of the documented DEV-only contract and
static checks on the assembly source. It does NOT assemble or execute
src/overrides/slot_2D.s by itself.

DEV contract (project-own, mask-only): SEI (CPU I flag := 1, all other P bits
preserved); A, X, Y, MPRs and SP preserved; no RAM, VDC, IRQ-controller
(IDR/IRR), status (SR), VRAM, joypad, CD, ADPCM or BURAM access; balanced
stack (the JSR/RTS pair is the only transient use). Genuine System Card
EX_IRQOFF ABI remains UNKNOWN/UNVERIFIED; this ROM stays DEV ONLY
(release_eligible: false). No reference code is used or copied.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "overrides" / "slot_2D.s"
SPEC = ROOT / "spec" / "dev_implementations.json"

I_BIT = 0x04


class DevIrqoffModel:
    """Model of the slot: SEI only. I := 1, everything else preserved."""

    @staticmethod
    def call(state):
        out = dict(state)
        out["p"] = (state["p"] | I_BIT) & 0xFF
        return out


class ModelContractTests(unittest.TestCase):
    def test_i_is_set_and_all_other_flags_preserved(self):
        for p in (0x00, 0x02, 0x06, 0x20, 0xB0, 0xFB):
            before = {"a": 0x12, "x": 0x34, "y": 0x56, "p": p, "sp": 0x06,
                      "mpr": [0x00, 0xF8, 0x01, 0x02, 0x03, 0x04, 0x05, 0x00],
                      "ram": bytes(range(256))}
            after = DevIrqoffModel.call(before)
            self.assertEqual(after["p"], (p | I_BIT) & 0xFF)
            self.assertEqual(after["p"] & ~I_BIT, p & ~I_BIT)
            for key in ("a", "x", "y", "sp", "mpr", "ram"):
                self.assertEqual(after[key], before[key], key)

    def test_already_masked_stays_masked(self):
        before = {"a": 0x00, "x": 0x00, "y": 0x00, "p": 0xFF, "sp": 0x02,
                  "mpr": list(range(8)), "ram": bytes(256)}
        self.assertEqual(DevIrqoffModel.call(before), before)

    def test_boundary_register_values_are_preserved_except_i(self):
        for regs in ({"a": 0x00, "x": 0x00, "y": 0x00, "p": 0x00, "sp": 0x02},
                     {"a": 0xFF, "x": 0xFF, "y": 0xFF, "p": 0xFB, "sp": 0xFF}):
            state = dict(regs, mpr=list(range(8)), ram=bytes(256))
            after = DevIrqoffModel.call(state)
            self.assertEqual(after["a"], state["a"])
            self.assertEqual(after["x"], state["x"])
            self.assertEqual(after["y"], state["y"])
            self.assertEqual(after["sp"], state["sp"])
            self.assertEqual(after["p"], (state["p"] | I_BIT) & 0xFF)

    def test_no_output_or_error_signal_exists(self):
        state = {"a": 0, "x": 0, "y": 0, "p": 0, "sp": 0x02,
                 "mpr": [0] * 8, "ram": b""}
        self.assertIsNone(DevIrqoffModel.call(state).get("error"))
        self.assertIsNone(DevIrqoffModel.call(state).get("output"))


class AssemblyStaticTests(unittest.TestCase):
    """The source must be exactly SEI + RTS: no reads, writes, branches, jumps or stack use."""

    def _code_lines(self):
        lines = []
        for line in SRC.read_text(encoding="utf-8").splitlines():
            code = line.split(";", 1)[0].strip()
            if not code or code.startswith(".") or code.startswith("api_slot_2D:"):
                continue
            lines.append(code)
        return lines

    def test_source_exists(self):
        self.assertTrue(SRC.is_file(), "src/overrides/slot_2D.s is missing")

    def test_body_is_sei_then_rts(self):
        self.assertEqual(self._code_lines(), ["sei", "rts"])

    def test_no_memory_operand_or_io_or_stack_mnemonic(self):
        text = "\n".join(self._code_lines()).lower()
        self.assertNotRegex(text, r"\$")
        for mnemonic in ("lda", "sta", "ldx", "stx", "ldy", "sty", "stz",
                         "pha", "pla", "php", "plp", "phx", "phy", "plx", "ply",
                         "cli", "jmp", "jsr", "bra", "bcc", "bcs", "beq", "bne",
                         "rti", "brk",
                         "tam", "tma", "tia", "tai", "tii", "tin", "tdd"):
            self.assertNotIn(mnemonic, text.split())

    def test_export_and_segment(self):
        text = SRC.read_text(encoding="utf-8")
        self.assertIn('.export api_slot_2D', text)
        self.assertIn('api_slot_2D:', text)
        self.assertIn('.segment "OVERRIDES"', text)

    def test_header_documents_dev_only_contract(self):
        text = SRC.read_text(encoding="utf-8")
        for phrase in ("DEV ONLY", "UNVERIFIED", "release_eligible: false",
                       "Issue #55", "project-own"):
            self.assertIn(phrase, text)


class SpecContractConsistencyTests(unittest.TestCase):
    """spec/dev_implementations.json must agree with the implementation."""

    def _entry(self):
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        return next(s for s in data["slots"] if s.get("candidate_name") == "EX_IRQOFF")

    def test_implementation_source_matches(self):
        entry = self._entry()
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_2D.s")
        self.assertTrue((ROOT / entry["implementation"]["source"]).is_file())
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")

    def test_evidence_lists_host_harness(self):
        entry = self._entry()
        self.assertIn("tests/host/test_055_ex_irqoff_dev.py", entry["host_evidence"])

    def test_not_ready_without_owner_approval(self):
        entry = self._entry()
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["approval"]["approved_by"])

    def test_provenance_is_project_own(self):
        entry = self._entry()
        provenance = entry["implementation"]["provenance"]
        self.assertIn("project-own", provenance)
        self.assertIn("#55", provenance)


if __name__ == "__main__":
    unittest.main()
