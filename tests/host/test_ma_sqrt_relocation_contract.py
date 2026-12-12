"""Contract guard for the $44 MA_SQRT experimental-profile stack contract.

Refs #78, #1020. Host-only static analysis: it does NOT assemble or execute a
ROM, and it does NOT prove System Card ABI compatibility (VERIFIED 0/81).
Normal DEV keeps caller SP >= $06; the experimental-profile contract is
caller SP >= $0C -> dispatcher entry $0A -> body entry $04, i.e. the body sees
the same entry S as in normal DEV ($06 - 2 = $04).

A failure means the shared dispatcher, the $44 body, or the documented
contract drifted. It is not runtime evidence and not evidence of boot.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DISPATCHER = ROOT / "src" / "trampoline" / "far_call.inc"
BODY = ROOT / "src" / "overrides" / "slot_44.s"
NOTE = ROOT / "docs" / "44-ma-sqrt-relocation-contract.md"

CALLER_SP_EXPERIMENTAL = 0x0C
DISPATCHER_NET_COST = 6
CALLER_SP_NORMAL = 0x06
BODY_PUSH_DEPTH = 1  # slot_44.s: php only, no pha/phx/phy/tsx

PUSHES = {"php", "pha", "phx", "phy"}
POPS = {"plp", "pla", "plx", "ply"}
ZP_F7_FF = {f"${n:02X}" for n in range(0xF7, 0x100)}


def _code_lines(path):
    """Source lines with `;` comments removed and blank lines dropped."""
    out = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        code = line.split(";")[0].strip()
        if code:
            out.append((number, code))
    return out


def _mnemonics(path):
    """Lower-case instruction mnemonics, skipping labels and assembler directives."""
    result = []
    for _number, code in _code_lines(path):
        token = code.split()[0].lower()
        if token.startswith(".") or token.endswith(":"):
            continue
        result.append(token)
    return result


class TestDispatcherStackContract(unittest.TestCase):
    def test_net_cost_and_max_depth_to_body_jsr(self):
        depth = 0
        maximum = 0
        saw_jsr = False
        for mnemonic in _mnemonics(DISPATCHER):
            if mnemonic == "jsr":
                depth += 2
                maximum = max(maximum, depth)
                saw_jsr = True
                break
            if mnemonic in PUSHES:
                depth += 1
            elif mnemonic in POPS:
                depth -= 1
            maximum = max(maximum, depth)
        self.assertTrue(saw_jsr)
        self.assertEqual(depth, DISPATCHER_NET_COST)
        self.assertEqual(maximum, DISPATCHER_NET_COST)

    def test_single_p_save_restore_pair_and_mpr6(self):
        mnemonics = _mnemonics(DISPATCHER)
        self.assertEqual(mnemonics.count("php"), 1)
        self.assertEqual(mnemonics.count("plp"), 1)
        self.assertEqual(mnemonics.count("sei"), 1)
        self.assertEqual(mnemonics.count("tma6"), 1)
        self.assertEqual(mnemonics.count("tam6"), 2)
        self.assertNotIn("tam7", mnemonics)
        self.assertNotIn("tma7", mnemonics)
        self.assertNotIn("cli", mnemonics)
        self.assertEqual(mnemonics[-2:], ["plp", "rts"])

    def test_no_fixed_ram_store_outside_carry_merge(self):
        lines = _code_lines(DISPATCHER)
        ifdef = next(i for i, (_n, code) in enumerate(lines)
                     if code.startswith(".ifdef FAR_RESULT_CARRY"))
        endif = next(i for i, (_n, code) in enumerate(lines)
                     if code == ".endif" and i > ifdef)
        for index, (number, code) in enumerate(lines):
            if code.split()[0].lower() in ("sta", "stx", "sty"):
                self.assertTrue(ifdef < index < endif,
                                f"{DISPATCHER.name}:{number} store outside carry merge: {code}")


class TestSqrtBodyContract(unittest.TestCase):
    def test_single_push_pop_pair(self):
        mnemonics = _mnemonics(BODY)
        self.assertEqual(mnemonics.count("php"), 1)
        self.assertEqual(mnemonics.count("plp"), 1)
        for forbidden in ("pha", "phx", "phy", "pla", "plx", "ply", "tsx"):
            self.assertNotIn(forbidden, mnemonics)
        self.assertEqual(mnemonics[-2:], ["plp", "rts"])

    def test_no_mpr_io_or_interrupt_control(self):
        mnemonics = _mnemonics(BODY)
        for forbidden in ("tam", "tma", "tam6", "tma6", "tam7", "tma7",
                          "sei", "cli", "brk", "rti"):
            self.assertNotIn(forbidden, mnemonics)
        code = "\n".join(line for _n, line in _code_lines(BODY))
        self.assertNotIn("a:", code)
        self.assertNotIn("$2", code)
        # Every address operand is in zero page $F7-$FF.
        for operand in re.findall(r"\$([0-9A-Fa-f]{2})", code):
            self.assertIn(f"${operand.upper()}", ZP_F7_FF,
                          f"unexpected address operand ${operand}")

    def test_normal_dev_caller_contract_comment_kept(self):
        text = BODY.read_text(encoding="utf-8")
        self.assertIn("caller SP (before JSR) >= $06", text)


class TestStackArithmetic(unittest.TestCase):
    def test_approved_boundaries(self):
        dispatcher_entry = CALLER_SP_EXPERIMENTAL - 2
        body_entry = dispatcher_entry - DISPATCHER_NET_COST
        self.assertEqual(dispatcher_entry, 0x0A)
        self.assertEqual(body_entry, 0x04)
        self.assertEqual(body_entry, CALLER_SP_NORMAL - 2)
        self.assertEqual(body_entry - BODY_PUSH_DEPTH, 0x03)
        self.assertEqual(CALLER_SP_NORMAL - 2 - BODY_PUSH_DEPTH, 0x03)

    def test_measured_hard_floor_and_margin(self):
        # Purely measured: body needs 1 byte of stack for php.
        hard_caller = BODY_PUSH_DEPTH + DISPATCHER_NET_COST + 2
        self.assertEqual(hard_caller, 0x09)
        self.assertEqual(CALLER_SP_EXPERIMENTAL - hard_caller, 3)


class TestContractNote(unittest.TestCase):
    def test_note_records_contract_and_unverified_scope(self):
        text = NOTE.read_text(encoding="utf-8")
        for phrase in ("$0C", "$0A", "$04", "$03", "$09", "$06",
                       "MPR6", "MPR7", "#1140", "UNVERIFIED",
                       "normal DEV", "fail-closed", "no branch"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
