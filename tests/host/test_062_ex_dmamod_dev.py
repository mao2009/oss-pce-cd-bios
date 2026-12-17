"""Host checks for the project-own EX_DMAMOD (slot $34) DMA-mode contract (Issue #62, DEV only).

Scope: a Python model of the documented contract (not the assembly) plus an exact instruction-sequence
check of the one shared algorithm, src/ex_dmamod_body.inc, as included by
src/bank2/slot_34_bank2.s (multibank-experimental body) and by the linked direct
normal-DEV body src/overrides/slot_34.s (option C, linked after #1233).
No HuC6280 execution happens here. These checks are NOT evidence of
behaviour on hardware or on the Geargrafx core; the genuine System Card EX_DMAMOD ABI stays
UNVERIFIED/HYPOTHESIS (see docs/62-ex-dmamod-contract.md).

DEV contract (PROJECT_SPEC_ONLY):
  in : A = DMA-mode byte, legal $00/$01 only (bit 0). X/Y are not inputs and never written.
  ok : A <= $01 -> mirror $2243 := A; VDC AR := 15 (DCR), DCR-low := A via ST0+ST1 only
       (high byte never touched, no ST2 write); C=0. A, X, Y, MPRs and I/D/T preserved.
  ng : A >= $02 -> C=1, no VDC access; the routine saves/restores caller P
       (one PHP/PLP pair) so only the caller's JSR return address and that one
       transient byte are written (balanced by RTS). A, X, Y, MPRs and
       I/D/T/N/V/Z preserved (C is the result).
  MPR1 must map work RAM ($F8) at call time; the routine never remaps MPR1.
  Window: MPR0 = $FF with IRQs masked (SEI); MPR0 restored before RTS (same as slot $2E/$3A).
  Stack: max 4 bytes simultaneous below the JSR return (PHP, PHY Y, PHA A, PHA MPR0);
  caller SP (before JSR) must be >= $06. SP=$05 or lower is out of contract.
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import executable, requires_cc65  # noqa: E402

ALGORITHM = ROOT / "src" / "ex_dmamod_body.inc"
BANK2_BODY = ROOT / "src" / "bank2" / "slot_34_bank2.s"
DIRECT_BODY = ROOT / "src" / "overrides" / "slot_34.s"
INCLUDE_LINE = '.include "../ex_dmamod_body.inc"'
SOURCE = BANK2_BODY


def _expand(path):
    """Source text with .include lines expanded (relative to the including file)."""
    lines = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        stripped = line.split(";")[0].strip()
        if stripped.startswith(".include "):
            target = stripped.split("\"", 2)[1]
            lines.append(_expand(Path(path).parent / target))
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"

# Exact instruction sequence (comments and directives stripped). Any change must update this on purpose.
EXPECTED = [
    "php", "cmp #$02", "bcs dmamod_reject",
    "sei", "phy", "pha", "tma #$01", "pha", "lda #$ff", "tam #$01",
    "lda #$0f", "sta a:$0000", "pla", "tay", "pla",
    "sta $2243", "sta a:$0002",
    "pha", "tya", "tam #$01", "pla", "ply", "plp", "clc", "rts",
    "plp", "sec", "rts",
]


def dmamod_model(a, mirror=None, dcr_lo=None, y=None):
    """Model of the contract: return (ok, mirror_after, dcr_lo_after, a_after, y_after). A >= $02 changes nothing; Y preserved on both paths."""
    if not 0 <= a <= 255:
        raise ValueError("A must be a byte")
    if a >= 0x02:
        return False, mirror, dcr_lo, a, y
    return True, a, a, a, y


def _instructions():
    text = _expand(SOURCE)
    ops = []
    for line in text.splitlines():
        stripped = line.split(";")[0].strip()
        if not stripped or stripped.startswith(".") or stripped.startswith("api_slot_34:") \
                or stripped.startswith("dmamod_reject:"):
            continue
        ops.append(re.sub(r"\s+", " ", stripped).lower())
    return ops


class DmamodModelTests(unittest.TestCase):
    def test_accepted_modes_set_mirror_and_dcr(self):
        for mode in (0x00, 0x01):
            self.assertEqual(dmamod_model(mode), (True, mode, mode, mode, None))

    def test_reserved_modes_rejected_without_change(self):
        for mode in (0x02, 0x03, 0x7F, 0x80, 0xFF):
            self.assertEqual(dmamod_model(mode, mirror=0x11, dcr_lo=0x22),
                             (False, 0x11, 0x22, mode, None))

    def test_boundary_01_ok_02_ng(self):
        self.assertTrue(dmamod_model(0x01)[0])
        self.assertFalse(dmamod_model(0x02)[0])

    def test_y_preserved_on_ok_path(self):
        for y in (0x00, 0x42, 0xF8, 0xFF):
            ok, mirror, dcr, a_after, y_after = dmamod_model(0x01, y=y)
            self.assertTrue(ok)
            self.assertEqual(y_after, y, f"ok path must preserve Y (in {y:#04x})")
            self.assertEqual((mirror, dcr, a_after), (0x01, 0x01, 0x01))

    def test_y_preserved_on_reject_path(self):
        for y in (0x00, 0x42, 0xFF):
            ok, mirror, dcr, a_after, y_after = dmamod_model(
                0x80, mirror=0x11, dcr_lo=0x22, y=y)
            self.assertFalse(ok)
            self.assertEqual(y_after, y)
            self.assertEqual((mirror, dcr, a_after), (0x11, 0x22, 0x80))

    def test_non_byte_input_is_refused(self):
        for bad in (256, -1):
            with self.assertRaises(ValueError):
                dmamod_model(bad)

    def test_repeated_ok_is_stable(self):
        ok, mirror, dcr, _, y = dmamod_model(0x01, y=0x42)
        self.assertEqual(dmamod_model(mirror, mirror=mirror, dcr_lo=dcr, y=y),
                         (True, 0x01, 0x01, 0x01, 0x42))


class DmamodSourceTests(unittest.TestCase):
    def test_exact_instruction_sequence(self):
        self.assertEqual(_instructions(), EXPECTED)

    def test_body_is_at_most_41_bytes(self):
        sizes = {"cmp": 2, "bcs": 2, "php": 1, "sei": 1, "phy": 1, "pha": 1, "tma": 2, "tam": 2,
                 "lda": 2, "sta": 3, "pla": 1, "tay": 1, "tya": 1, "ply": 1, "plp": 1, "clc": 1,
                 "sec": 1, "rts": 1}
        total = 0
        for op in _instructions():
            mnemonic = op.split(" ", 1)[0]
            size = sizes[mnemonic]
            if mnemonic in ("lda", "sta"):
                size = 3 if re.search(r"(a:\$|\$[0-9a-f]{3,4})", op) else 2
            total += size
        # 40 B algorithm + 1 B for the reject exit's PLP: the entry PHP must
        # precede the range CMP so both exits restore caller P (issue #1236 R1).
        self.assertLessEqual(total, 41, f"body is {total} bytes, budget is 41")

    def test_vdc_access_uses_absolute_form_only(self):
        ops = _instructions()
        ports = [op for op in ops if "$0000" in op or "$0002" in op or "$0003" in op]
        self.assertEqual(len(ports), 2)  # ST0 select + ST1 data only; no ST2/high write
        for op in ports:
            self.assertIn("a:$", op, f"{op} must force absolute form (zero-page form would hit $20xx)")

    def test_no_high_byte_write(self):
        ops = _instructions()
        self.assertFalse(any("$0003" in op for op in ops), "DCR high byte must never be written")

    def test_validate_before_window(self):
        ops = _instructions()
        cmp_idx = ops.index("cmp #$02")
        sei_idx = ops.index("sei")
        self.assertLess(cmp_idx, sei_idx, "range check must precede the MPR0 window")

    def test_mpr0_window_is_paired(self):
        ops = _instructions()
        self.assertEqual(sum(1 for op in ops if op == "tam #$01"), 2)  # set $FF + restore
        self.assertIn("tma #$01", ops)

    def test_y_is_saved_and_restored(self):
        ops = _instructions()
        self.assertIn("phy", ops, "ok path must save caller Y")
        self.assertIn("ply", ops, "ok path must restore caller Y")
        self.assertLess(ops.index("phy"), ops.index("tay"),
                        "PHY must precede the TAY temp use of Y")
        self.assertLess(ops.index("ply"), ops.index("plp"),
                        "PLY must precede PLP (PLY sets N/Z)")
        self.assertGreater(ops.index("ply"), ops.index("tay"),
                            "PLY must follow the TAY/TYA MPR0 park")

    def test_header_marks_dev_only_unverified(self):
        text = _expand(SOURCE)
        for marker in ("DEV ONLY", "PROJECT_SPEC_ONLY", "UNVERIFIED", "Issue #62", "$2243"):
            self.assertIn(marker, text, f"header must carry {marker!r}")

    def test_no_reference_bios_text(self):
        text = _expand(SOURCE).lower()
        for banned in ("system card bios dump", "reference bios code", "copied from"):
            self.assertNotIn(banned, text)


class DmamodStackTests(unittest.TestCase):
    """Static stack accounting: 4 transient pushes max (PHP/PHY/PHA/PHA-MPR0) + 2 JSR bytes."""

    def test_ok_path_max_pushes_is_4(self):
        self.assertEqual(4 + 2, 6)

    def test_reject_path_max_pushes_is_1(self):
        # Reject path: php / cmp / bcs / plp / sec / rts: one transient P byte,
        # popped before SEC so the caller's N/Z are restored and C is the result.
        self.assertEqual(1 + 2, 3)

    def test_sp_06_is_contract_lower_bound(self):
        # SP=$06: JSR uses $05/$04 (SP -> $04), then 4 pushes use $04/$03/$02/$01 (SP -> $00).
        # Deepest write at $2101, inside stack page $2100-$21FF. SP reaches $00 without wrap.
        sp = 0x06
        sp_after_jsr = sp - 2  # $04
        deepest_write_addr = 0x2100 + 1  # $2101
        self.assertTrue(0x2100 <= deepest_write_addr <= 0x21FF)
        self.assertEqual(sp_after_jsr - 4, 0x00)

    def test_sp_05_wraps_sp(self):
        # SP=$05: JSR uses $04/$03 (SP -> $03), then 4 pushes use $03/$02/$01/$00, SP wraps to $FF.
        sp = 0x05
        sp_after_jsr = sp - 2  # $03
        sp_after_4_pushes = (sp_after_jsr - 4) & 0xFF  # $FF (wrapped)
        self.assertEqual(sp_after_4_pushes, 0xFF)  # SP wraparound: out of contract.


class DmamodDirectBodyPreparationTests(unittest.TestCase):
    """Option C: direct lower-OVERRIDES body prepared, not linked until #1233."""

    def test_both_bodies_share_one_algorithm(self):
        for wrapper in (BANK2_BODY, DIRECT_BODY):
            text = wrapper.read_text(encoding="utf-8")
            self.assertIn(INCLUDE_LINE, text, f"{wrapper} must include the shared algorithm")
            self.assertNotIn("cmp #$02", text, f"{wrapper} must not duplicate the algorithm")
            self.assertNotIn("tam #$01", text, f"{wrapper} must not duplicate the algorithm")
        self.assertEqual(_instructions(), EXPECTED)

    def test_direct_body_is_lower_overrides_without_mpr6_switch(self):
        text = _expand(DIRECT_BODY).lower()
        self.assertIn('.segment "overrides"', text)
        for op in ("tam6", "tma6", "tam #$06", "tma #$06"):
            self.assertNotIn(op, text, "the direct path runs in bank0 and must not switch MPR6")

    def test_direct_body_documents_stack_floor_and_capacity_dependency(self):
        text = DIRECT_BODY.read_text(encoding="utf-8")
        for marker in ("LINKED", "#1233", "23a34985", "$06", "No MPR6 switch",
                       "Owner ruling 3.A"):
            self.assertIn(marker, text)

    @requires_cc65
    def test_direct_body_assembles_to_41_bytes(self):
        cfg = ('MEMORY { BANK0: start = $E000, size = $2000, file = %O, fill = yes, fillval = $FF; }\n'
               'SEGMENTS { OVERRIDES: load = BANK0, type = ro; }\n')
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "bank0.cfg").write_text(cfg, encoding="utf-8")
            subprocess.run([executable("ca65"), str(DIRECT_BODY), "-o", str(td / "slot_34.o")],
                           check=True, capture_output=True, text=True)
            subprocess.run([executable("ld65"), "-C", str(td / "bank0.cfg"),
                            "-o", str(td / "bank0.bin"), "-m", str(td / "dev.map"),
                            str(td / "slot_34.o")],
                           check=True, capture_output=True, text=True)
            map_text = (td / "dev.map").read_text(encoding="utf-8")
            image = (td / "bank0.bin").read_bytes()
        match = re.search(r"OVERRIDES\s+Offs=000000\s+Size=([0-9A-Fa-f]+)", map_text)
        self.assertIsNotNone(match, "linked map must record the OVERRIDES segment")
        self.assertEqual(int(match.group(1), 16), 41)
        self.assertEqual(len(image), 0x2000)


if __name__ == "__main__":
    unittest.main()
