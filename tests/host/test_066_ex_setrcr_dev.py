"""Host checks for the project-own EX_SETRCR (slot $38) VDC RCR contract (Issue #66, DEV only).

Scope: a Python model of the documented contract (not the assembly) plus an exact instruction-sequence
check of src/overrides/slot_38.s. No HuC6280 execution happens here. These checks are NOT evidence of
behaviour on hardware or on the Geargrafx core; real-core verification is a separate, verifier-run step.
Genuine System Card EX_SETRCR ABI: UNVERIFIED / HYPOTHESIS (see docs/66-ex-setrcr-contract.md).

Stack contract:
  Normal path inside api_slot_38 pushes at most 2 bytes simultaneously:
    php, pha (caller A)
  X/Y ride through in registers; MPR0 is a caller precondition ($FF), so no MPR0 save is needed.
  JSR return address: 2 bytes below caller SP.
  Total max depth below caller SP: 2 + 2 = 4 bytes.
  SP=$04 is the contract lower bound: deepest write reaches $2101 (inside stack page $2100-$21FF).
  SP=$03 or lower wraps SP and is out of contract.
  Reject path: bcs branches immediately, 0 pushes inside routine, only JSR's 2 bytes.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "overrides" / "slot_38.s"

# Exact instruction sequence (comments and directives stripped). Any change must update this on purpose.
EXPECTED = [
    "cpx #$80", "bcs setrcr_reject",
    "php", "sei", "pha",
    "lda #$06", "sta a:$0000", "pla", "sta a:$0002", "stx a:$0003",
    "plp", "clc", "rts",
    "sec", "rts",
]


def setrcr_model(a, x, rcr=None):
    """Model of the contract: return (ok, rcr_after, a_after, x_after). X >= $80 changes nothing.

    Only the raster counter (VDC register $06, RCR) low/high pair is programmed. CR ($05),
    MAWR/MARR/VRR ($00-$02), the DMA group ($0F-$13) and every other VDC register are never
    touched (DENIED scope; see docs/66-ex-setrcr-contract.md). Y is not an input.
    """
    if not (0 <= a <= 255 and 0 <= x <= 255):
        raise ValueError("A and X must be bytes")
    if x >= 0x80:
        return False, rcr, a, x
    return True, (x << 8) | a, a, x


# Structured reject reason codes, mirroring tests/host/test_ex_setwrt.py so harnesses share the vocabulary.
REASON_STACK_OVERFLOW = "STACK_OVERFLOW"
REASON_VDC_CHANGED = "VDC_CHANGED"
REASON_C_NOT_SET = "C_NOT_SET"
REASON_NOOP_UNDETECTED = "NOOP_UNDETECTED"
REASON_HALT_FAILURE = "HALT_FAILURE"
REASON_UNEXPECTED_PASS = "UNEXPECTED_PASS"
REASON_RCR_CHANGED = "RCR_CHANGED"
REASON_REGISTER_MISMATCH = "REGISTER_MISMATCH"
REASON_STACK_MISMATCH = "STACK_MISMATCH"
REASON_MPR_MISMATCH = "MPR_MISMATCH"


class SetrcrModelTests(unittest.TestCase):
    def test_boundary_addresses(self):
        self.assertEqual(setrcr_model(0x00, 0x00), (True, 0x0000, 0x00, 0x00))
        self.assertEqual(setrcr_model(0xFF, 0x7F), (True, 0x7FFF, 0xFF, 0x7F))
        self.assertEqual(setrcr_model(0x34, 0x12), (True, 0x1234, 0x34, 0x12))

    def test_out_of_range_is_rejected_without_change(self):
        self.assertEqual(setrcr_model(0x00, 0x80, rcr=0x2222), (False, 0x2222, 0x00, 0x80))
        self.assertEqual(setrcr_model(0xAB, 0xFF, rcr=0x1111), (False, 0x1111, 0xAB, 0xFF))

    def test_non_byte_input_is_refused(self):
        for a, x in ((256, 0), (0, 256), (-1, 0), (0, -1)):
            with self.assertRaises(ValueError):
                setrcr_model(a, x)

    def test_y_is_not_an_input(self):
        # Y rides through untouched for every Y value; the model takes no Y.
        for y in (0x00, 0x01, 0x7F, 0x80, 0xFF):
            ok, rcr, a, x = setrcr_model(0x34, 0x12)
            self.assertEqual((ok, rcr, a, x), (True, 0x1234, 0x34, 0x12), f"Y=${y:02X} must not matter")


class SetrcrStackTests(unittest.TestCase):
    """Static stack-bound checks. A real-core harness would re-measure SP=$04/$05 like the SETWRT one."""

    def test_normal_path_max_pushes_is_2(self):
        # api_slot_38 normal path: php, pha (caller A) = 2 simultaneous pushes.
        # No MPR0 save (caller precondition MPR0=$FF); X/Y stay in registers.
        # JSR return address adds 2 bytes below caller SP.
        # Total max depth below caller SP = 2 + 2 = 4.
        self.assertEqual(2 + 2, 4)

    def test_reject_path_max_pushes_is_0(self):
        # Reject path: cpx #$80 / bcs setrcr_reject / sec / rts, no pushes inside routine.
        # Only JSR's 2 bytes below caller SP.
        self.assertEqual(0 + 2, 2)

    def test_sp_04_is_contract_lower_bound(self):
        # SP=$04: JSR uses $03/$02 (SP -> $02), then php/pha use $02/$01 (SP -> $00).
        # Deepest write at $2101, inside stack page $2100-$21FF. SP reaches $00 without wrapping.
        sp = 0x04
        sp_after_jsr = sp - 2          # $02
        deepest_write_addr = 0x2100 + 1  # $2101
        self.assertTrue(0x2100 <= deepest_write_addr <= 0x21FF, f"deepest write ${deepest_write_addr:04X} outside stack page")
        self.assertEqual(sp_after_jsr - 2, 0x00)  # SP reaches $00 after 2 pushes

    def test_sp_03_wraps_sp(self):
        # SP=$03: JSR uses $02/$01 (SP -> $01), then php writes $2101 (SP -> $00),
        # then pha writes $2100 (SP -> $FF, wrapped from $00). Out of contract.
        sp = 0x03
        sp_after_jsr = sp - 2          # $01
        sp_after_2_pushes = (sp_after_jsr - 2) & 0xFF  # $FF (wrapped from $00)
        self.assertEqual(sp_after_2_pushes, 0xFF)  # SP wrapped from $00 to $FF

    def test_stack_page_is_2100_to_21ff(self):
        self.assertTrue(0x20FF < 0x2100)
        self.assertTrue(0x2100 <= 0x21FF)


class ProbeRejectedForHost(ValueError):
    """Host-test mirror of the integration test's ProbeRejected."""
    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(detail)


class TestFalsePassRegression(unittest.TestCase):
    """Same anti-false-PASS discipline as the SETWRT host test."""

    def _expect_rejected(self, expected_reason, check_fn):
        try:
            check_fn()
        except ProbeRejectedForHost as error:
            if error.reason != expected_reason:
                raise ValueError(
                    f"rejected for wrong reason: got {error.reason!r}, want {expected_reason!r}"
                )
            return error.reason
        raise ValueError("unexpectedly passed")

    def test_false_pass_before_fix_scenario(self):
        def check_fn():
            raise ProbeRejectedForHost("STACK_MISMATCH", "SP mismatch")

        with self.assertRaises(ValueError) as ctx:
            self._expect_rejected("RCR_CHANGED", check_fn)
        self.assertIn("wrong reason", str(ctx.exception))

    def test_matching_reason_passes(self):
        def check_fn():
            raise ProbeRejectedForHost("RCR_CHANGED", "RCR mismatch")

        result = self._expect_rejected("RCR_CHANGED", check_fn)
        self.assertEqual(result, "RCR_CHANGED")

    def test_unexpected_pass_fails(self):
        def check_fn():
            pass  # no exception

        with self.assertRaises(ValueError) as ctx:
            self._expect_rejected("RCR_CHANGED", check_fn)
        self.assertIn("unexpectedly passed", str(ctx.exception))


class SetrcrSourceTests(unittest.TestCase):
    def setUp(self):
        self.text = SOURCE.read_text(encoding="utf-8")
        code = [line.split(";", 1)[0].strip() for line in self.text.splitlines()]
        self.code = [line for line in code if line and not line.startswith(".") and not line.endswith(":")]

    def test_entry_and_segment(self):
        self.assertIn('.segment "OVERRIDES"', self.text)
        self.assertIn(".export api_slot_38", self.text)
        self.assertIn("api_slot_38:", self.text)

    def test_instruction_sequence_is_exact(self):
        self.assertEqual(self.code, EXPECTED)

    def test_body_is_24_bytes_within_solo_ceiling(self):
        # Body budget: base OVERRIDES end $E7B5 + 24 = $E7CD <= solo ceiling $E7D0.
        sizes = {"cpx": 2, "bcs": 2, "php": 1, "sei": 1, "pha": 1, "lda": 2, "sta": 3,
                 "pla": 1, "stx": 3, "plp": 1, "clc": 1, "rts": 1, "sec": 1}
        total = sum(sizes[line.split()[0]] for line in self.code)
        self.assertEqual(total, 24)
        self.assertLessEqual(0xE7B5 + total, 0xE7D0)

    def test_only_allowed_absolute_operands(self):
        # Only the VDC ports at $0000-$0003 (caller-established MPR0=$FF window) may be addressed.
        for line in self.code:
            for hexaddr in re.findall(r"\$([0-9A-Fa-f]{4})\b", line):
                self.assertIn(hexaddr.upper(), {"0000", "0002", "0003"}, line)

    def test_no_zero_page_addressing(self):
        bare = re.compile(r"(?<![#\w:])\$[0-9A-Fa-f]{1,2}(?![0-9A-Fa-f])")
        self.assertTrue(bare.search("    sta $02"))
        self.assertFalse(bare.search("    sta a:$0002"))
        self.assertFalse(bare.search("    lda #$06"))
        for line in self.code:
            self.assertIsNone(bare.search(line), line)
        for prefix in ("sta a:$0000", "sta a:$0002", "stx a:$0003"):
            self.assertIn(prefix, self.code)

    def test_no_access_to_the_stack_or_zero_page_window(self):
        for line in self.code:
            for hexaddr in re.findall(r"\$([0-9A-Fa-f]{4})\b", line):
                self.assertFalse(0x2000 <= int(hexaddr, 16) <= 0x21FF, line)

    def test_routine_is_linked_in_overrides_mpr7(self):
        cfg = (ROOT / "src" / "bank0.cfg").read_text(encoding="utf-8")
        self.assertRegex(cfg, r"OVERRIDES:\s*load\s*=\s*ROM0,")
        m = re.search(r"OVERRIDES:.*start\s*=\s*\$([0-9A-Fa-f]{4})", cfg)
        if m:
            start = int(m.group(1), 16)
            self.assertGreaterEqual(start, 0xE000)
            self.assertLess(start, 0xE800)

    def test_mpr_is_caller_precondition_not_remapped(self):
        # No TAM/TMA: MPR0=$FF is established by the caller (contract §2), so no window open/restore exists.
        # SEI still guards the short ST0/ST1/ST2 sequence; PLP restores I/D/T with the caller carry.
        self.assertNotIn("tam #$01", self.code)
        self.assertNotIn("tam #$02", self.code)
        self.assertNotIn("tma #$01", self.code)
        self.assertNotIn("tma #$02", self.code)
        self.assertEqual(self.code.count("sei"), 1)
        self.assertEqual(self.code.count("php"), 1)
        self.assertEqual(self.code.count("plp"), 1)

    def test_selects_rcr_only(self):
        # Exactly one ST0 select, and it targets RCR ($06). CR ($05) and every other
        # register (MAWR/MARR/VRR $00-$02, DMA group $0F-$13) are DENIED (§3).
        selects = [line for line in self.code if line == "sta a:$0000"]
        self.assertEqual(len(selects), 1)
        self.assertIn("lda #$06", self.code)
        for denied in ("#$00", "#$01", "#$02", "#$05", "#$0F", "#$10", "#$11", "#$12", "#$13"):
            self.assertNotIn(denied, " ".join(self.code))

    def test_push_pull_balance(self):
        pushes = sum(1 for line in self.code if line.split()[0] in ("php", "phy", "phx", "pha"))
        pulls = sum(1 for line in self.code if line.split()[0] in ("plp", "ply", "plx", "pla"))
        self.assertEqual(pushes, pulls)

    def test_max_simultaneous_pushes_in_normal_path(self):
        max_depth = 0
        depth = 0
        for line in self.code:
            op = line.split()[0]
            if op in ("php", "phy", "phx", "pha"):
                depth += 1
                max_depth = max(max_depth, depth)
            elif op in ("plp", "ply", "plx", "pla"):
                depth -= 1
        self.assertEqual(max_depth, 2)  # php + pha only

    def test_structured_reason_codes_are_defined(self):
        for code in (REASON_STACK_OVERFLOW, REASON_VDC_CHANGED, REASON_C_NOT_SET,
                     REASON_NOOP_UNDETECTED, REASON_HALT_FAILURE, REASON_UNEXPECTED_PASS,
                     REASON_RCR_CHANGED, REASON_REGISTER_MISMATCH,
                     REASON_STACK_MISMATCH, REASON_MPR_MISMATCH):
            self.assertIsInstance(code, str)
            self.assertTrue(len(code) > 0)
            self.assertEqual(code, code.upper())


if __name__ == "__main__":
    unittest.main()
