"""HOST-ONLY repro for $1E EX_GETVER DEV-only behavior (Lane F gap).

The committed reference-JSR gate only asserts BLOCKED for slot $1E; nothing
asserts that the DEV override body is still the project-own X=3/Y=0 routine.
This test pins both halves together without widening any claim:

* DEV presence: ``src/overrides/slot_1E.s`` still defines the ``api_slot_1E``
  routine whose assembled body is ``a2 03 a0 00 60`` (LDX #3; LDY #0; RTS).
* Gate closure: the committed ``reference_jsr_gate`` ledger has no reviewed
  record for slot $1E, so ``resolve(30)`` is BLOCKED with
  ``NO_REVIEWED_GATE_RECORD`` and ``require_allowed("slot-1e")`` refuses.

This is explicitly NOT a genuine-ABI observation: the DEV X=3/Y=0 values are
the DEV ROM's own contract, not a System Card measurement. No ROM is built,
no ``./rom`` private media is touched, and no emulator or probe runs.

Host only: reads tracked source text plus the committed spec ledgers.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import reference_jsr_gate as G  # noqa: E402

SLOT = 0x1E
API_ID = "slot-1e"
DEV_BODY_BYTES = bytes.fromhex("a2 03 a0 00 60")  # LDX #3; LDY #0; RTS


def read_dev_source():
    return (ROOT / "src" / "overrides" / "slot_1E.s").read_text(encoding="utf-8")


class Slot1eDevReproTest(unittest.TestCase):
    def test_dev_override_source_still_defines_x3_y0_rts(self):
        """Bytescan: the DEV override source implies exactly a2 03 a0 00 60."""
        text = read_dev_source()
        self.assertIn("api_slot_1E", text)
        self.assertRegex(text, r"(?m)^\s*ldx\s+#major_version")
        self.assertRegex(text, r"(?m)^\s*ldy\s+#minor_version")
        self.assertRegex(text, r"(?m)^\s*rts\s*$")
        major = re.search(r"(?m)^major_version\s*=\s*(\d+)\s*$", text)
        minor = re.search(r"(?m)^minor_version\s*=\s*(\d+)\s*$", text)
        self.assertIsNotNone(major, "major_version assignment missing")
        self.assertIsNotNone(minor, "minor_version assignment missing")
        self.assertEqual((int(major.group(1)), int(minor.group(1))), (3, 0))
        # Opcode map for the implied assembly: LDX #imm = 0xA2, LDY #imm = 0xA0,
        # RTS = 0x60. The source therefore assembles to the DEV body bytes.
        implied = bytes((0xA2, int(major.group(1)), 0xA0, int(minor.group(1)), 0x60))
        self.assertEqual(implied, DEV_BODY_BYTES)

    def test_dev_override_is_marked_dev_only_not_reference(self):
        """The source and DEV ledger must say DEV-only; never a reference value."""
        text = read_dev_source()
        self.assertIn("NOT from any proprietary BIOS code", text)
        self.assertIn("not a reference BIOS value", text)
        self.assertIn("DEV ONLY", text)

    def test_reference_jsr_gate_blocks_slot_1e_without_reviewed_record(self):
        """Gate half: slot $1E has no reviewed gate record, so execution is BLOCKED."""
        ledger, contracts = G.load()
        self.assertNotIn(str(SLOT), ledger["slots"])
        record = G.resolve(SLOT, ledger, contracts)
        self.assertEqual(record["slot"], "$1E")
        self.assertEqual(record["candidate_entry"], "0xE05A")
        self.assertEqual(record["execution"], "BLOCKED")
        self.assertIn("NO_REVIEWED_GATE_RECORD", record["reasons"])
        self.assertEqual((record["runner"], record["jsr_count"], record["release_eligible"]),
                         ("NONE", 0, False))
        self.assertIs(record["execution_permitted"], False)
        self.assertFalse(G.is_execution_permitted(record["execution"]))
        with self.assertRaisesRegex(G.GateRefused, "NO_REVIEWED_GATE_RECORD"):
            G.require_allowed(API_ID)

    def test_dev_bytes_are_not_genuine_abi(self):
        """DEV presence plus gate BLOCKED must never read as a genuine ABI claim."""
        ledger, contracts = G.load()
        api = contracts["apis"][SLOT]
        self.assertEqual(api["candidate_name"], "EX_GETVER")
        self.assertEqual(api["verification"], G.VERIFICATION_NOT_RUN)
        self.assertFalse(api["verification"]["executed_callee"])
        self.assertEqual(api["provenance_status"], "PENDING")
        record = G.resolve(SLOT, ledger, contracts)
        self.assertNotEqual(record["execution"], "ALLOWED")
        self.assertIs(record["execution_permitted"], False)


if __name__ == "__main__":
    unittest.main()
