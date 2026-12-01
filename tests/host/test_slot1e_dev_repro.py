"""HOST-ONLY repro for $1E EX_GETVER DEV-only behavior (Lane F gap).

The committed reference-JSR gate only asserts BLOCKED for slot $1E; nothing
asserts that the DEV override body is still the project-own X=3/Y=0 routine.
This test pins both halves together without widening any claim:

* DEV presence: the ``api_slot_1E`` routine body in
  ``src/overrides/slot_1E.s`` (source lines between the ``api_slot_1E:``
  label and the routine end) is exactly, in order, ``LDX #major_version``,
  ``LDY #minor_version``, ``RTS`` -- with no extra instructions and no
  other X/Y-clobbering operation -- and the file defines
  ``major_version = 3`` / ``minor_version = 0``.
* Gate closure: the committed ``reference_jsr_gate`` ledger has no reviewed
  record for slot $1E, so ``resolve(30)`` is BLOCKED with
  ``NO_REVIEWED_GATE_RECORD`` and ``require_allowed("slot-1e")`` refuses.

This is a source-text structural pin only. It does NOT assemble the source
and makes no claim about assembled bytes. This is explicitly NOT a
genuine-ABI observation: the DEV X=3/Y=0 values are the DEV ROM's own
contract, not a System Card measurement. No ROM is built, no ``./rom``
private media is touched, and no emulator or probe runs.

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

# Mnemonics that write X or Y. The routine body must contain exactly one LDX
# (the major-version load) and one LDY (the minor-version load); any other
# occurrence of these -- or any extra instruction at all -- is rejected.
XY_WRITERS = frozenset({
    "ldx", "ldy", "dex", "dey", "inx", "iny",
    "tax", "tay", "txa", "tya", "plx", "ply",
})


def read_dev_source():
    return (ROOT / "src" / "overrides" / "slot_1E.s").read_text(encoding="utf-8")


def extract_routine_body(text):
    """Source lines of the api_slot_1E routine body.

    Starts after the ``api_slot_1E:`` label line and ends before the first
    routine-end marker: another label, a symbol assignment (e.g. the
    ``major_version = 3`` definition), an assembler directive, or EOF.
    Comments are stripped and blank lines dropped; returned lines are
    lowercased with internal whitespace collapsed.
    """
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.match(r"^\s*api_slot_1E\s*:", line):
            start = i + 1
            break
    assert start is not None, "api_slot_1E label missing"
    body = []
    for line in lines[start:]:
        code = line.split(";", 1)[0].strip()
        if not code:
            continue
        if re.match(r"^(?:[A-Za-z_]\w*\s*[:=]|\.)", code):
            break
        body.append(re.sub(r"\s+", " ", code.lower()))
    return body


class Slot1eDevReproTest(unittest.TestCase):
    def test_dev_override_source_still_defines_x3_y0_rts(self):
        """Routine-scoped: api_slot_1E body is exactly LDX/LDY/RTS in order."""
        text = read_dev_source()
        body = extract_routine_body(text)
        # Ordered sequence: LDX #major_version, LDY #minor_version, RTS.
        # A swap, a reordering, or a required insn moved outside the routine
        # changes this list and fails here (the old file-wide regex could not
        # see order or placement).
        self.assertEqual(
            body,
            ["ldx #major_version", "ldy #minor_version", "rts"],
            f"api_slot_1E routine body changed: {body!r}",
        )
        # No extra X/Y-clobbering operations: exactly one LDX, one LDY, and
        # no other X/Y writer anywhere in the body (an extra `ldx #9` before
        # the RTS would pass a presence check but fails here).
        mnemonics = [line.split(" ", 1)[0] for line in body]
        self.assertEqual(mnemonics.count("ldx"), 1)
        self.assertEqual(mnemonics.count("ldy"), 1)
        extras = [m for m in mnemonics if m in XY_WRITERS and m not in ("ldx", "ldy")]
        self.assertEqual(extras, [], f"extra X/Y-clobbering insn in routine body: {extras!r}")
        # DEV version contract lives outside the routine as symbol values.
        major = re.search(r"(?m)^major_version\s*=\s*(\d+)\s*$", text)
        minor = re.search(r"(?m)^minor_version\s*=\s*(\d+)\s*$", text)
        self.assertIsNotNone(major, "major_version assignment missing")
        self.assertIsNotNone(minor, "minor_version assignment missing")
        self.assertEqual((int(major.group(1)), int(minor.group(1))), (3, 0))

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
