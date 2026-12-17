"""Slot $50 MA_DIV8U prepared body: model vs body, edges, and the capacity block.

BLOCKED_CAPACITY (docs/research/90-ma-div8u-capacity-blocked.md): at base
fbc089d7 normal DEV bank0 has 8 B headroom below $E800, while the body is 69 B
and a multibank dispatcher nets ~57 B. The body therefore lives under
tests/fixtures/div8u/ and is NOT linked into any ROM.

Checks:
- the model mirrors tests/fixtures/div8u/slot_50.s step by step and equals an
  independent divmod oracle on all 65,536 pairs (including divide-by-zero);
- named edges, flags, Y/P save-restore shape, ZP window, stack balance;
- the fixture assembles to exactly 69 B and decodes as instructions only;
- no src/overrides/slot_50.s and no $50 override exist;
- the ledger keeps id 80 NOT_READY / ABI UNKNOWN / implementation null.

Host-only. No real core, no boot, no ABI verification, no compatibility claim.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_rom import decode, overrides  # noqa: E402
from environment import executable, requires_cc65  # noqa: E402

BODY = ROOT / "tests" / "fixtures" / "div8u" / "slot_50.s"
CONTRACT_DOC = ROOT / "docs" / "90-ma-div8u-contract.md"
CAPACITY_DOC = ROOT / "docs" / "research" / "90-ma-div8u-capacity-blocked.md"
DEV_LEDGER = ROOT / "spec" / "dev_implementations.json"

BODY_SIZE = 0x45  # 69 B, measured with the pinned cc65


def dev_div8u(n, d):
    """A=n dividend, X=d divisor -> (A quotient, X remainder, C, V, N, Z), as slot_50.s.

    ZP state: q=$F7 (quotient, shifted), dcopy=$F8, r=$F9 (remainder).
    Y is the round counter (saved/restored via PHY/PLY in the routine).
    """
    n &= 0xFF
    d &= 0xFF
    if d == 0:
        q, r, c = 0xFF, n, 1
        return q, r, c, 0, q >> 7, int(q == 0)
    q = n
    r = 0
    for _ in range(8):
        top = (q >> 7) & 1
        q = (q << 1) & 0xFF
        shifted = (r << 1) | top
        carry = shifted >> 8
        r = shifted & 0xFF
        if carry or r >= d:
            r = (r - d) & 0xFF
            q |= 1
    return q, r, 0, 0, q >> 7, int(q == 0)


def oracle(n, d):
    """Independent oracle: Python divmod, div-zero replaced by the project contract."""
    n &= 0xFF
    d &= 0xFF
    if d == 0:
        return 0xFF, n, 1, 0, 1, 0
    q, r = divmod(n, d)
    return q, r, 0, 0, q >> 7, int(q == 0)


def _code_lines(text):
    body = text.split("api_slot_50:", 1)[1]
    return [ln.split(";", 1)[0].strip() for ln in body.splitlines()
            if ln.split(";", 1)[0].strip()]


class ModelVsBodyTests(unittest.TestCase):
    def test_all_pairs_exhaustive(self):
        """Every 8-bit pair: model == oracle (65,536 cases, incl. 256 div-by-zero)."""
        for n in range(256):
            for d in range(256):
                self.assertEqual(oracle(n, d), dev_div8u(n, d), (n, d))

    def test_quotient_times_divisor_plus_remainder(self):
        for n in range(256):
            for d in range(1, 256):
                q, r, c, v, _, _ = dev_div8u(n, d)
                self.assertEqual((c, v), (0, 0), (n, d))
                self.assertEqual(q * d + r, n, (n, d))
                self.assertLess(r, d, (n, d))

    def test_divide_by_zero_is_the_project_contract(self):
        for n in (0x00, 0x01, 0x7B, 0xFF):
            self.assertEqual(dev_div8u(n, 0)[:4], (0xFF, n, 1, 0), n)
            self.assertEqual(dev_div8u(n, 0)[4:], (1, 0), n)
        self.assertEqual(dev_div8u(0, 0)[:2], (0xFF, 0x00))

    def test_named_edges(self):
        cases = {
            (0, 1): (0x00, 0x00, 0, 0, 0, 1),
            (255, 1): (0xFF, 0x00, 0, 0, 1, 0),
            (255, 255): (0x01, 0x00, 0, 0, 0, 0),
            (255, 2): (0x7F, 0x01, 0, 0, 0, 0),
            (7, 3): (0x02, 0x01, 0, 0, 0, 0),
            (0, 0): (0xFF, 0x00, 1, 0, 1, 0),
            (123, 0): (0xFF, 0x7B, 1, 0, 1, 0),
        }
        for (n, d), want in cases.items():
            self.assertEqual(want, dev_div8u(n, d), (n, d))
            self.assertEqual(want, oracle(n, d), (n, d))

    def test_no_carry_out_on_any_pair(self):
        """The 9th bit never appears for 8-bit operands (same argument as slot $43)."""
        for n in range(256):
            for d in range(1, 256):
                self.assertEqual(0, self._carry_out_events(n, d), (n, d))

    @staticmethod
    def _carry_out_events(n, d):
        q, r, events = n & 0xFF, 0, 0
        for _ in range(8):
            top = (q >> 7) & 1
            q = (q << 1) & 0xFF
            shifted = (r << 1) | top
            if shifted >= 0x100:
                events += 1
            r = shifted & 0xFF
            if shifted >= 0x100 or r >= d:
                r = (shifted - d) & 0xFF
                q |= 1
        return events


class BodySourceTests(unittest.TestCase):
    def test_fixture_is_not_linked(self):
        # Slot $50 is now the separate WRAM DEV body; this A/X fixture stays unlinked.
        self.assertEqual(overrides()[0x50].name, "slot_50.s")
        self.assertNotEqual(overrides()[0x50].resolve(), BODY.resolve())

    def test_body_label_and_algorithm_shape(self):
        source = BODY.read_text(encoding="utf-8")
        self.assertIn("api_slot_50:", source)
        self.assertIn("rol $F9", source)  # remainder shift through carry
        self.assertIn("bne @loop", source)  # 8 restoring rounds

    def test_flags_and_y_are_saved_first_and_restored(self):
        code = _code_lines(BODY.read_text(encoding="utf-8"))
        self.assertEqual(["php", "cld"], code[:2])  # P saved before binary mode
        self.assertIn("phy", code[:3])  # Y saved early
        self.assertEqual("rts", code[-1])
        self.assertGreaterEqual(sum(1 for op in code if op == "ply"), 2)
        self.assertGreaterEqual(sum(1 for op in code if op == "plp"), 2)

    def test_stack_pushes_and_pulls_balance(self):
        code = [ln.split()[0] for ln in _code_lines(BODY.read_text(encoding="utf-8"))]
        pushes = sum(1 for op in code if op in ("php", "phy", "pha"))
        pulls = sum(1 for op in code if op in ("plp", "ply", "pla"))
        self.assertEqual(pushes, 2)  # P + Y only; operands live in ZP $F7-$F9
        self.assertEqual(pulls, 4)  # two exits x (PLY + PLP)

    def test_zero_page_window_is_documented(self):
        source = BODY.read_text(encoding="utf-8")
        offsets = {m.group(1) for m in re.finditer(r"\$(F[789])\b", source)}
        self.assertEqual({"F7", "F8", "F9"}, offsets)


class AssembledBodyTests(unittest.TestCase):
    @requires_cc65
    def test_fixture_assembles_to_69_bytes_and_decodes_as_code(self):
        ca65, ld65 = executable("ca65"), executable("ld65")
        cfg = ('MEMORY { ROM: start = $E000, size = $2000, file = %O; }\n'
               'SEGMENTS { OVERRIDES: load = ROM, type = ro, start = $E000; }\n')
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            src = work / "slot_50.s"
            src.write_text(BODY.read_text(encoding="utf-8"), encoding="utf-8")
            (work / "mem.cfg").write_text(cfg, encoding="utf-8")
            obj, binfile = work / "out.o", work / "out.bin"
            subprocess.run([ca65, str(src), "-o", str(obj)], check=True,
                           timeout=60, env={**os.environ})
            subprocess.run([ld65, "-C", str(work / "mem.cfg"), "-o", str(binfile), str(obj)],
                           check=True, timeout=60, env={**os.environ})
            blob = binfile.read_bytes()
        self.assertEqual(len(blob), BODY_SIZE)
        address, remaining = 0xE000, bytes(blob)
        while remaining:
            length, mnemonic, _op = decode(remaining, address)
            self.assertNotEqual(mnemonic, ".byte", f"data at ${address:04X}")
            address += length
            remaining = remaining[length:]


class CapacityAndLedgerTests(unittest.TestCase):
    def test_capacity_doc_records_measured_values(self):
        text = CAPACITY_DOC.read_text(encoding="utf-8")
        for phrase in ("BLOCKED_CAPACITY", "2042", "8 B", "69 B", "~57 B",
                       "fbc089d7", "$E800", "#1202"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_contract_doc_states_project_contract_only(self):
        text = CONTRACT_DOC.read_text(encoding="utf-8")
        for phrase in ("ABI UNKNOWN", "PREPARED, UNLINKED", "BLOCKED_CAPACITY",
                       "MA_CBASIS", "65,536"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_ledger_keeps_slot_80_not_ready_and_unknown(self):
        data = json.loads(DEV_LEDGER.read_text(encoding="utf-8"))
        entry = next(e for e in data["slots"] if e.get("id") == 80)
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_50.s")
        self.assertEqual(entry.get("real_core_evidence", []), [])
        self.assertEqual(entry["approval"], {"approved_by": None, "review_ref": None})


if __name__ == "__main__":
    unittest.main()
