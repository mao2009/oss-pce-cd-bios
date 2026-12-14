"""HOST-ONLY repro for slot $33 EX_DSPOFF DEV contract gap (Lane F).

Dedicated host coverage for the DEV-only experimental $33 behaviour:
work-RAM shadow at $2502, initialization marker $A5 at $2503, C-flag
discipline (C=0 ok / C=1 reject). This is a project-own DEV contract only.

NOT a System Card BIOS. NOT a genuine ABI claim. NOT game compatibility.
No reference JSR ($E099) is executed or asserted. No ROM is built, linked,
or modified. No ./rom media is accessed (host synthetic model + static
source checks only). Real-core execution is environment-gated: the linked
$33 override exists at OVERRIDES_HI $FF7A, but runs are BLOCKED_ENV where the
pinned Geargrafx debugger objects are absent; the assemble smoke below SKIPs
(not PASSes) when the pinned cc65 toolchain is unavailable.

Test-organization note: DevModelTests is a SPEC EXAMPLE ONLY (a labelled
Python illustration of the DEV contract, disconnected from the assembled
bytes). DevImplementationRegressionTests is the IMPLEMENTATION REGRESSION
suite: every check there pins the exact normalized instruction sequence
of the NEED_CR33 body and the shared cr_reject / cr_tail_publish blocks
in src/ex_cr_family.s against an independently-defined static sequence
(order + no-insertion enforced). Only the regression suite may be cited
as evidence that the source implements the contract.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "ex_cr_family.s"
SPEC = ROOT / "spec" / "dev_implementations.json"

sys.path.insert(0, str(ROOT / "tools"))
from environment import executable, requires_cc65  # noqa: E402

SHADOW_LO_ADDR = 0x2502
MARKER_ADDR = 0x2503
MARKER_VALID = 0xA5
CLEAR_MASK = 0xC0  # BB (bit 7) + SB (bit 6)


def slot33_dev(shadow_lo, marker):
    """SPEC EXAMPLE ONLY (not implementation evidence): DEV-only $33 model:
    seeded shadow -> clear BB+SB, C=0; unseeded -> reject with C=1 and no
    VDC/shadow write. Returns (new_shadow_lo, marker, carry,
    vdc_written_or_None). For the implementation proof see
    DevImplementationRegressionTests, which is bound to src/ex_cr_family.s."""
    if marker != MARKER_VALID:
        return shadow_lo, marker, 1, None
    cleared = shadow_lo & ~CLEAR_MASK & 0xFF
    return cleared, MARKER_VALID, 0, cleared


def _code_lines(fragment):
    """Strip comments/directives/labels; return normalized code lines."""
    lines = []
    for raw in fragment.splitlines():
        code = raw.split(";", 1)[0].strip()
        if not code:
            continue
        s = code.strip()
        if s.startswith("."):
            continue
        if s.endswith(":"):
            continue
        lines.append(" ".join(s.split()).lower())
    return lines


def _scope(text):
    """Split real source text into NEED_CR33 head + shared tail blocks.

    Follows the real branch targets within scope: the head's branches must
    land on the `cr_reject` / `cr_tail_publish` labels defined in this same
    unit (Issue #843 single source). Returns (head_lines, reject_lines,
    tail_lines) as lower-cased code lines.
    """
    try:
        head_frag = text.split(".ifdef NEED_CR33", 1)[1].split(".endif", 1)[0]
    except IndexError:
        raise AssertionError("NEED_CR33 head not found in src/ex_cr_family.s")
    try:
        after_reject = text.split("cr_reject:", 1)[1]
    except IndexError:
        raise AssertionError("cr_reject: label not found (reject target missing)")
    if "cr_tail_publish:" not in after_reject:
        raise AssertionError("cr_tail_publish: label not found (success target missing)")
    reject_frag, tail_frag = after_reject.split("cr_tail_publish:", 1)
    return (_code_lines(head_frag), _code_lines(reject_frag),
            _code_lines(tail_frag))


# Independently-defined normalized pins for the 3 in-scope blocks.
# Written by hand from the reviewed source (NOT generated from the source
# at test time): each regression test below asserts exact list equality,
# so any insertion, deletion, reorder, or operand change in any block
# fails. In particular an `lda #$00` (or any flag-clobbering instruction)
# inserted after AND #$3F, or between CMP #$A5 and BNE, breaks equality.
# Normalization is `_code_lines` only (comment/blank/label/directive
# strip + whitespace-fold + lowercase); there is no per-mnemonic
# denylist and no parser/interpreter here.
EXPECTED_CR33_HEAD = [
    "php",
    "pha",
    "lda $2503",
    "cmp #$a5",
    "bne cr_reject",
    "sei",
    "tma #$01",
    "pha",
    "lda #$ff",
    "tam #$01",
    "lda #$05",
    "sta a:$0000",
    "lda $2502",
    "and #$3f",
    "bra cr_tail_publish",
]

EXPECTED_CR_REJECT = [
    "pla",
    "plp",
    "sec",
    "rts",
]

EXPECTED_CR_TAIL_PUBLISH = [
    "sta $2502",
    "sta a:$0002",
    "pla",
    "tam #$01",
    "pla",
    "plp",
    "clc",
    "rts",
]


class DevModelTests(unittest.TestCase):
    """SPEC EXAMPLE ONLY: exercises the test-local slot33_dev Python model.

    Disconnected from src/ex_cr_family.s by design; NOT implementation
    evidence. Catches nothing about the assembled bytes. Kept only as a
    labelled illustration of the DEV contract stated in the module docstring.
    """

    def test_seeded_shadow_clears_bb_sb_and_reports_c0(self):
        for lo in (0x00, 0x40, 0x80, 0xC0, 0xFF, 0x4F, 0xB5):
            got_lo, got_marker, carry, written = slot33_dev(lo, MARKER_VALID)
            self.assertEqual(got_lo, lo & 0x3F, f"lo={lo:#04x}")
            self.assertEqual(got_marker, MARKER_VALID)
            self.assertEqual(carry, 0)
            self.assertEqual(written, lo & 0x3F)
            self.assertEqual(got_lo & CLEAR_MASK, 0)

    def test_unseeded_marker_rejects_with_c1_and_no_write(self):
        for lo, marker in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x00),
                           (0x00, 0x5A), (0xC0, 0x00), (0xFF, 0xFF)):
            got_lo, got_marker, carry, written = slot33_dev(lo, marker)
            self.assertEqual((got_lo, got_marker, carry, written),
                             (lo, marker, 1, None),
                             f"lo={lo:#04x} marker={marker:#04x}")

    def test_ok_path_is_stable(self):
        lo, _, _, _ = slot33_dev(0xF2, MARKER_VALID)
        self.assertEqual(slot33_dev(lo, MARKER_VALID), (lo, MARKER_VALID, 0, lo))

    def test_c_flag_discipline_ok_vs_reject(self):
        _, _, carry_ok, _ = slot33_dev(0xC0, MARKER_VALID)
        _, _, carry_reject, _ = slot33_dev(0xC0, 0x00)
        self.assertEqual(carry_ok, 0)
        self.assertEqual(carry_reject, 1)


class DevImplementationRegressionTests(unittest.TestCase):
    """IMPLEMENTATION REGRESSION: bound to actual src/ex_cr_family.s.

    Host-only static exact-sequence pins (no emulator, no HuC6280
    interpreter, no $33 BIOS wiring, no ROM build). Scope is the NEED_CR33
    head plus the shared reject/tail it branches to; sibling $2C/$2B heads
    are out of scope. Each test asserts exact equality between the
    normalized source block and its independently-defined EXPECTED pin,
    so order is enforced and any insertion (e.g. `lda #$00` after
    AND #$3F, or a flag-breaker between CMP and BNE), deletion, reorder,
    or operand change fails. Branch targets are pinned as part of the
    head sequence and the label/scope test checks the targets exist in
    this same unit (Issue #843 single source).
    """

    def _scope(self, text=None):
        src = text if text is not None else SRC.read_text(encoding="utf-8")
        return _scope(src)

    def test_cr33_head_exact_sequence(self):
        head, _, _ = self._scope()
        self.assertEqual(head, EXPECTED_CR33_HEAD,
                         "NEED_CR33 body must match the pinned sequence "
                         "(marker read, CMP $A5, reject branch, $2502 read, "
                         "AND #$3F, publish branch; no insertions)")

    def test_cr_reject_exact_sequence(self):
        _, reject, _ = self._scope()
        self.assertEqual(reject, EXPECTED_CR_REJECT,
                         "cr_reject must match the pinned sequence "
                         "(restore, SEC for C=1, RTS; no stores)")

    def test_cr_tail_publish_exact_sequence(self):
        _, _, tail = self._scope()
        self.assertEqual(tail, EXPECTED_CR_TAIL_PUBLISH,
                         "cr_tail_publish must match the pinned sequence "
                         "(shadow publish, VDC write, restore, CLC for C=0, RTS)")

    def test_entry_labels_and_branch_targets_in_scope(self):
        src = SRC.read_text(encoding="utf-8")
        head_frag = src.split(".ifdef NEED_CR33", 1)[1].split(".endif", 1)[0]
        self.assertIn("ex_dspoff:", head_frag)
        self.assertIn("experimental_slot_33:", head_frag)
        self.assertIn("cr_reject:", src)
        self.assertIn("cr_tail_publish:", src)
        self.assertIn(".export ex_dspoff, experimental_slot_33", src)
        head, _, _ = self._scope()
        self.assertIn("bne cr_reject", head)
        self.assertIn("bra cr_tail_publish", head)


class DevSourceStaticTests(unittest.TestCase):
    def _head(self):
        text = SRC.read_text(encoding="utf-8")
        return text.split(".ifdef NEED_CR33", 1)[1].split(".endif", 1)[0]

    def test_shadow_and_marker_discipline_in_head(self):
        head = self._head()
        self.assertIn("lda $2503", head)
        self.assertIn("cmp #$A5", head)
        self.assertIn("lda $2502", head)

    def test_mask_clears_bb_sb_only(self):
        head = self._head()
        self.assertIn("and #$3F", head)
        self.assertEqual(head.count("and #$3F"), 1)
        self.assertNotIn("ora ", head)

    def test_c_flag_tail_convention(self):
        text = SRC.read_text(encoding="utf-8")
        tail = text.split("cr_reject:", 1)[1]
        self.assertIn("sec", tail)
        self.assertIn("clc", tail)

    def test_head_is_exported_dev_only(self):
        self.assertIn(".export ex_dspoff, experimental_slot_33",
                      SRC.read_text(encoding="utf-8"))


class DevLedgerGapTests(unittest.TestCase):
    def test_ledger_entry_is_linked_but_not_ready(self):
        import json
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        entry = next(s for s in data["slots"]
                     if s.get("candidate_name") == "EX_DSPOFF")
        # #1193: the DEV-only override is linked, but nothing is promoted.
        self.assertEqual(entry["implementation"]["source"],
                         "src/overrides/slot_33.s")
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertIn("tests/host/test_ex_dspoff_wired.py", entry["host_evidence"])
        self.assertEqual(entry["real_core_evidence"],
                         ["tests/integration/test_ex_dspoff_real_core.py"])
        self.assertIsNone(entry["approval"]["approved_by"])
        self.assertEqual(entry["state"], "NOT_READY")


class ToolchainGateTests(unittest.TestCase):
    @requires_cc65
    def test_family_head_assembles_with_need_cr33(self):
        # Smoke only: the NEED_CR33 head assembles. SKIPs (never PASSes)
        # when the pinned cc65 toolchain is unavailable.
        ca65 = executable("ca65")
        with tempfile.TemporaryDirectory(prefix="pce-slot33-repro-") as td:
            obj = str(Path(td) / "ex_cr_family.o")
            subprocess.run([ca65, str(SRC), "-D", "NEED_CR33",
                            "-o", obj], check=True)
            self.assertTrue(Path(obj).is_file())


if __name__ == "__main__":
    unittest.main()
