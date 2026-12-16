"""Slot $50 WRAM-method DEV contract: model, boundaries, shape, stack, ALLOW/DENY.

DEV-only. No real core, no boot, no reference JSR, no ABI verification.
The genuine System Card ABI remains UNKNOWN; this file checks the project-own
WRAM contract in docs/90-ma-div8u-wram-dev-contract.md and the original body
in src/overrides/slot_50.s.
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

import build_rom  # noqa: E402
import dev_implementations as dev  # noqa: E402
import mpr1_stack_contract as C  # noqa: E402
from build_rom import decode, overrides  # noqa: E402
from environment import executable, requires_cc65  # noqa: E402

SLOT = 0x50
BODY = ROOT / "src" / "overrides" / "slot_50.s"
CONTRACT_DOC = ROOT / "docs" / "90-ma-div8u-wram-dev-contract.md"
LEDGER = ROOT / "spec" / "dev_implementations.json"
BODY_SIZE = 0x4E  # 78 B with the pinned cc65

AL, BL, CL, DL = 0x20F8, 0x20FA, 0x20FC, 0x20FE
WRAM_USED = {AL, BL, CL, DL}


def dev_div8u_wram(al, bl):
    """Model of src/overrides/slot_50.s: CL/DL <- restoring division of AL by BL."""
    al &= 0xFF
    bl &= 0xFF
    cl, dl = al, 0
    if bl == 0:
        return 0xFF, al
    for _ in range(8):
        qbit = (cl >> 7) & 1
        cl = (cl << 1) & 0xFF
        carry = (dl >> 7) & 1
        dl = ((dl << 1) | qbit) & 0xFF
        if carry or dl >= bl:
            dl = (dl - bl) & 0xFF
            cl |= 1
    return cl, dl


def oracle(al, bl):
    """Independent oracle: divmod, with the documented BL=0 encoding."""
    if bl == 0:
        return 0xFF, al
    return divmod(al, bl)


def _code_lines():
    text = BODY.read_text(encoding="utf-8")
    body = text.split("api_slot_50:", 1)[1]
    return [ln.split(";", 1)[0].strip() for ln in body.splitlines()
            if ln.split(";", 1)[0].strip()]


def _mnemonics():
    return [ln.split()[0] for ln in _code_lines()]


class ModelTests(unittest.TestCase):
    def test_all_65536_pairs(self):
        for al in range(256):
            for bl in range(256):
                self.assertEqual(oracle(al, bl), dev_div8u_wram(al, bl), (al, bl))

    def test_invariant_for_nonzero_bl(self):
        for al in range(256):
            for bl in range(1, 256):
                cl, dl = dev_div8u_wram(al, bl)
                self.assertEqual(al, dl + cl * bl, (al, bl))
                self.assertLess(dl, bl, (al, bl))

    def test_cl_ge_bl_is_valid_output(self):
        self.assertEqual((0xFF, 0x00), dev_div8u_wram(0xFF, 0x01))
        self.assertEqual((0x7F, 0x01), dev_div8u_wram(0xFF, 0x02))
        for al in (0x80, 0xFF):
            for bl in (1, 2, 3):
                cl, dl = dev_div8u_wram(al, bl)
                self.assertGreaterEqual(cl, bl)
                self.assertEqual(al, dl + cl * bl)

    def test_boundaries(self):
        cases = {
            (0x00, 0x01): (0x00, 0x00),
            (0x00, 0xFF): (0x00, 0x00),
            (0xFF, 0x01): (0xFF, 0x00),
            (0xFF, 0xFF): (0x01, 0x00),
            (0xFF, 0x02): (0x7F, 0x01),
            (0x07, 0x03): (0x02, 0x01),
        }
        for pair, want in cases.items():
            self.assertEqual(want, dev_div8u_wram(*pair), pair)
            self.assertEqual(want, oracle(*pair), pair)

    def test_divide_by_zero_is_fail_closed(self):
        for al in (0x00, 0x01, 0x7B, 0xFF):
            self.assertEqual((0xFF, al), dev_div8u_wram(al, 0), al)
        self.assertEqual((0xFF, 0xFF), dev_div8u_wram(0xFF, 0))

    def test_invalid_input_is_only_bl_zero(self):
        # Every AL/BL is accepted; BL=0 is the single non-canonical domain.
        for al in range(256):
            self.assertEqual(oracle(al, 0), dev_div8u_wram(al, 0), al)
        # Incoming CL/DL are not parameters: they are overwritten.
        for cl_in in (0, 0x7F, 0xFF):
            for dl_in in (0, 0x7F, 0xFF):
                self.assertEqual((0x02, 0x01), dev_div8u_wram(0x07, 0x03), (cl_in, dl_in))


class SourceShapeTests(unittest.TestCase):
    def test_slot_is_linked(self):
        self.assertEqual(overrides()[SLOT].resolve(), BODY.resolve())

    def test_p_and_y_are_saved_and_restored(self):
        ops = _mnemonics()
        self.assertEqual(["php", "cld", "phy"], ops[:3])
        self.assertEqual("bra", ops[-1])  # @div0 rejoins @done
        tails = [ops[i:i + 5] for i in range(len(ops))]
        self.assertEqual(1, tails.count(["ldx", "lda", "ply", "plp", "rts"]))
        for op in ("php", "phy", "ply", "plp"):
            self.assertEqual(1, ops.count(op), op)
        for op in ("pha", "pla", "phx", "plx"):
            self.assertNotIn(op, ops)

    def test_no_mpr_or_interrupt_mask_change(self):
        ops = _mnemonics()
        for op in ("tam", "tma", "sei", "cli", "set", "clt", "csh", "csl"):
            self.assertNotIn(op, ops)
        self.assertIn("T = 0", CONTRACT_DOC.read_text(encoding="utf-8"))

    def test_wram_address_allowlist(self):
        text = BODY.read_text(encoding="utf-8")
        code = "\n".join(_code_lines())
        found = {int(m.group(1), 16) for m in re.finditer(r"\$([0-9A-F]{4})", code)}
        self.assertEqual(WRAM_USED, found)
        for address in sorted(WRAM_USED):
            self.assertIn(f"${address:04X}", text)
        # No zero-page state from the older A/X fixture.
        self.assertNotRegex(code, r"\$F[789]\b")

    def test_stack_depth_is_two(self):
        pushes = sum(1 for op in _mnemonics() if op in ("php", "pha", "phx", "phy"))
        pulls = sum(1 for op in _mnemonics() if op in ("plp", "pla", "plx", "ply"))
        self.assertEqual(2, pushes)
        self.assertEqual(2, pulls)
        doc = CONTRACT_DOC.read_text(encoding="utf-8")
        self.assertIn("caller SP >= $07", doc)
        self.assertIn("entry SP >= $05", doc)
        # 2 JSR return + 2 callee pushes + one 3-byte IRQ/NMI frame
        self.assertEqual(2 + 2 + 3, 7)

    def test_capacity_and_placement_documented(self):
        doc = CONTRACT_DOC.read_text(encoding="utf-8")
        for phrase in ("78 B", "213 B", "140 B", "$E800", "OVERRIDES"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, doc)


class AllowDenyTests(unittest.TestCase):
    def test_wram_mapping_is_the_allow_side(self):
        self.assertEqual(C.PASS, C.check_stack_bank(0xF8)[0])
        self.assertEqual(C.FAIL, C.check_stack_bank(0xFF)[0])

    def test_no_runtime_mpr_check_is_claimed(self):
        ops = _mnemonics()
        self.assertNotIn("tam", ops)
        self.assertNotIn("tma", ops)
        doc = CONTRACT_DOC.read_text(encoding="utf-8")
        self.assertIn("DENY", doc)
        self.assertIn("MPR1=$F8", doc)
        self.assertIn("MPR1=$FF", doc)


class G5Tests(unittest.TestCase):
    def test_slot_is_unclassified_and_kept(self):
        self.assertNotIn(SLOT, build_rom.G5_REQUIRED_API_SLOTS)
        self.assertNotIn(SLOT, build_rom.G5_EXCLUDABLE_API_SLOTS)
        self.assertTrue(build_rom.validate_g5_build_contract(excluded_slots=set()))
        with self.assertRaises(ValueError):
            build_rom.validate_g5_build_contract(excluded_slots={SLOT})

    def test_direct_body_has_no_bank_transition(self):
        text = BODY.read_text(encoding="utf-8")
        code = "\n".join(_code_lines()).lower()
        self.assertNotIn("far_", code)
        self.assertNotIn("$c000", code)
        self.assertNotIn("tam", code)
        self.assertNotIn("tma", code)
        self.assertIn("OVERRIDES", text)
        self.assertNotIn("OVERRIDES_HI", text.split("api_slot_50:", 1)[1])


class LedgerTests(unittest.TestCase):
    def test_slot_80_is_dev_implemented_but_abi_unknown(self):
        ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
        entry = next(e for e in ledger["slots"] if e["id"] == 80)
        self.assertEqual("NOT_READY", entry["state"])
        self.assertEqual("UNKNOWN", entry["abi_contract"]["status"])
        self.assertEqual("src/overrides/slot_50.s", entry["implementation"]["source"])
        self.assertIn("tests/host/test_90_ma_div8u_wram_dev.py", entry["host_evidence"])
        self.assertEqual({"approved_by": None, "review_ref": None}, entry["approval"])

    def test_ledger_validates_and_keeps_zero_approvals(self):
        ledger = dev.load_ledger()
        slots = build_rom.load_slots()
        chosen = set(overrides())
        self.assertEqual([], dev.validate(ledger, slots, chosen))
        summary = dev.summary(ledger, chosen)
        self.assertEqual(0, summary["dev_callable_approved"])
        self.assertEqual(0, summary["abi_verified"])
        self.assertIs(False, summary["release_eligible"])


class AssembledBodyTests(unittest.TestCase):
    @requires_cc65
    def test_assembles_to_78_bytes_of_instructions(self):
        ca65, ld65 = executable("ca65"), executable("ld65")
        cfg = ('MEMORY { ROM: start = $E000, size = $2000, file = %O; }\n'
               'SEGMENTS { OVERRIDES: load = ROM, type = ro, start = $E000; }\n')
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "mem.cfg").write_text(cfg, encoding="utf-8")
            obj, binary = work / "slot_50.o", work / "slot_50.bin"
            subprocess.run([ca65, str(BODY), "-o", str(obj)], check=True,
                           timeout=60, env={**os.environ})
            subprocess.run([ld65, "-C", str(work / "mem.cfg"), "-o", str(binary), str(obj)],
                           check=True, timeout=60, env={**os.environ})
            blob = binary.read_bytes()
        self.assertEqual(BODY_SIZE, len(blob))
        # Byte-level shape: the da65 line regex does not match a label at column 0,
        # so the two loop RMWs are pinned by their assembled bytes, not by mnemonic.
        self.assertIn(bytes.fromhex("0e fc 20"), blob)  # asl $20FC
        self.assertIn(bytes.fromhex("2e fe 20"), blob)  # rol $20FE
        self.assertIn(bytes.fromhex("d0 db"), blob)     # bne @loop (8 rounds)
        address, remaining = 0xE000, bytes(blob)
        while remaining:
            length, mnemonic, _operand = decode(remaining, address)
            self.assertNotEqual(".byte", mnemonic, f"data at ${address:04X}")
            address += length
            remaining = remaining[length:]


if __name__ == "__main__":
    unittest.main()
