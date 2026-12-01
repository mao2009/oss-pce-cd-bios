"""HOST-ONLY repro for slot $33 EX_DSPOFF DEV contract gap (Lane F).

Dedicated host coverage for the DEV-only experimental $33 behaviour:
work-RAM shadow at $2502, initialization marker $A5 at $2503, C-flag
discipline (C=0 ok / C=1 reject). This is a project-own DEV contract only.

NOT a System Card BIOS. NOT a genuine ABI claim. NOT game compatibility.
No reference JSR ($E099) is executed or asserted. No ROM is built, linked,
or modified. No ./rom media is accessed (host synthetic model + static
source checks only). Real-core execution stays BLOCKED (no $33 override is
wired into the DEV ROM on this branch); the assemble smoke below SKIPs
(not PASSes) when the pinned cc65 toolchain is unavailable.

Test-organization note: DevModelTests is a SPEC EXAMPLE ONLY (a labelled
Python illustration of the DEV contract, disconnected from the assembled
bytes). DevImplementationRegressionTests is the IMPLEMENTATION REGRESSION
suite: every check there is bound to the actual bytes/mnemonics/branch
targets of src/ex_cr_family.s (NEED_CR33 head plus the shared reject/tail
it branches to). Only the regression suite may be cited as evidence that
the source implements the contract.
"""
import re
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
    """Strip comments/directives/labels; return lower-cased code lines."""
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
        lines.append(code.strip().lower())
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

    Host-only static control-flow checks (no emulator, no HuC6280
    interpreter, no $33 BIOS wiring, no ROM build). Scope is the NEED_CR33
    head plus the shared reject/tail it branches to; sibling $2C/$2B heads
    are out of scope. Each test resolves the head's real branch targets
    (bne -> cr_reject, bra -> cr_tail_publish) and then asserts the content
    of the targeted block, so a moved/retargeted label is caught.
    """

    def _scope(self, text=None):
        src = text if text is not None else SRC.read_text(encoding="utf-8")
        return _scope(src)

    def test_marker_read_before_compare(self):
        head, _, _ = self._scope()
        self.assertIn("lda $2503", head,
                      "head must read the $2503 init marker from work RAM")
        self.assertIn("cmp #$a5", head,
                      "head must compare the marker against $A5")
        self.assertLess(head.index("lda $2503"), head.index("cmp #$a5"),
                        "marker read must precede the CMP")

    def test_reject_branch_direction_targets_shared_reject(self):
        # Catches mutant (1): inverted marker branch (bne -> beq).
        head, _, _ = self._scope()
        cmp_idx = head.index("cmp #$a5")
        tail_after_cmp = head[cmp_idx + 1:]
        bne = [ln for ln in tail_after_cmp if ln.split() and ln.split()[0] == "bne"]
        self.assertEqual(len([ln for ln in head if ln.split()[0] == "bne"]), 1,
                         "head must have exactly one BNE (unseeded -> reject)")
        self.assertTrue(bne and bne[0] == "bne cr_reject",
                        f"CMP must be followed by 'bne cr_reject', got {bne}")
        for bad in ("beq", "bcc", "bcs"):
            self.assertNotIn(bad, [ln.split()[0] for ln in head],
                             f"head must not use {bad.upper()} for the validity check")
        src = SRC.read_text(encoding="utf-8")
        self.assertIn("cr_reject:", src)
        self.assertIn("bne cr_reject", src.split(".ifdef NEED_CR33", 1)[1].split(".endif", 1)[0])

    def test_success_branch_targets_shared_publish_tail(self):
        head, _, _ = self._scope()
        bras = [ln for ln in head if ln.split() and ln.split()[0] == "bra"]
        self.assertEqual(len(bras), 1,
                         "head ok path must have exactly one BRA to the shared tail")
        self.assertEqual(bras[0], "bra cr_tail_publish",
                         f"ok path must BRA to cr_tail_publish, got {bras}")
        src = SRC.read_text(encoding="utf-8")
        self.assertIn("cr_tail_publish:", src)
        self.assertNotIn("jmp", head)
        self.assertNotIn("jsr", head)

    def test_shadow_read_and_bb_sb_clear_mask(self):
        # Catches mutant (2): changed clear mask (e.g. AND #$7F keeps BB).
        head, _, tail = self._scope()
        self.assertIn("lda $2502", head,
                      "head must read the $2502 CR-low shadow image")
        self.assertIn("and #$3f", head,
                      "head must AND #$3F to clear BB+SB")
        self.assertEqual(sum(1 for ln in head if "and #$3f" in ln), 1,
                         "exactly one AND #$3F in the $33 head")
        self.assertLess(head.index("lda $2502"), head.index("and #$3f"),
                        "shadow read must precede the mask")
        m = re.search(r"and\s+#\$([0-9a-fA-F]{2})", " ".join(head))
        self.assertIsNotNone(m)
        mask = int(m.group(1), 16)
        self.assertEqual(mask, 0x3F)
        self.assertEqual((~mask) & 0xFF, 0xC0,
                         "clear mask must clear exactly BB+SB ($C0)")
        scope = head + tail
        self.assertFalse(any("ora " in ln for ln in scope),
                         "$33 ok path must clear bits (AND), never set them (ORA)")

    def test_success_path_writes_shadow_then_vdc_and_preserves_marker(self):
        head, _, tail = self._scope()
        # Resolve the real BRA target and check THAT block.
        self.assertIn("bra cr_tail_publish", head)
        self.assertIn("sta $2502", tail,
                      "success tail must publish the new CR-low shadow image")
        self.assertIn("sta a:$0002", tail,
                      "success tail must write the new CR low to the VDC (ST1)")
        self.assertEqual(sum(1 for ln in tail if ln == "sta $2502"), 1)
        self.assertEqual(sum(1 for ln in tail if ln == "sta a:$0002"), 1)
        self.assertLess(tail.index("sta $2502"), tail.index("sta a:$0002"),
                        "shadow publish must precede the VDC write")
        for ln in head + tail:
            self.assertNotIn("$2503", ln.replace("lda $2503", ""),
                             "success path must never write the $2503 marker")
        self.assertFalse(any(re.match(r"(stx|sty)\s+", ln) for ln in tail),
                         "success tail must not use STX/STY")

    def test_reject_path_has_no_writes(self):
        # Catches mutant (4): illicit reject-path write (e.g. STA $2502).
        head, reject, _ = self._scope()
        self.assertIn("bne cr_reject", head)
        for ln in reject:
            op = ln.split()[0] if ln.split() else ""
            self.assertNotIn(op, ("sta", "stx", "sty"),
                             f"reject path must execute no store, got '{ln}'")
        blob = "\n".join(reject)
        for addr in ("$2502", "$2503", "$2504", "$0000", "$0002", "$0003"):
            self.assertNotIn(addr, blob,
                             f"reject path must not touch {addr}")
        self.assertNotIn("and ", blob)
        self.assertNotIn("ora ", blob)

    def test_carry_discipline_per_path(self):
        # Catches mutant (3): changed success Carry (CLC -> SEC).
        _, reject, tail = self._scope()
        self.assertIn("sec", reject, "reject path must set C=1")
        self.assertNotIn("clc", reject, "reject path must not clear Carry")
        self.assertIn("clc", tail, "success path must clear C=0")
        self.assertNotIn("sec", tail, "success path must not set Carry")
        self.assertEqual(reject[-2:], ["sec", "rts"],
                         "reject must end with SEC/RTS (C=1 on return)")
        self.assertEqual(tail[-2:], ["clc", "rts"],
                         "success tail must end with CLC/RTS (C=0 on return)")

    def test_proper_return_paths(self):
        head, reject, tail = self._scope()
        self.assertEqual(reject[-1], "rts")
        self.assertEqual(tail[-1], "rts")
        for ln in head:
            op = ln.split()[0] if ln.split() else ""
            self.assertNotIn(op, ("rts", "rti", "jmp", "jsr", "brk"),
                             f"head must exit only via branches, got '{ln}'")
        src = SRC.read_text(encoding="utf-8")
        self.assertIn(".export ex_dspoff, experimental_slot_33", src)
        self.assertIn("cr_reject", src)
        self.assertIn("cr_tail_publish", src)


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
    def test_ledger_stays_unwired_dev_only(self):
        import json
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        entry = next(s for s in data["slots"]
                     if s.get("candidate_name") == "EX_DSPOFF")
        self.assertIsNone(entry["implementation"])
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(entry["host_evidence"], [])
        self.assertEqual(entry["real_core_evidence"], [])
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
