"""Wave-13 H non-arithmetic diet (class G): -10 byte shrink, identical contracts.

Covers only the slots owned by this workstream:
  slot_3C.s (-3): entry falls through into the included EX_BINBCD body
                  (the JMP-to-next-instruction prefix is removed).
  slot_3D.s (-3): same fall-through for the included EX_BCDBIN body.
  slot_3F.s (-12): single `lsr $2102,x` replaces LDA/LSR-A/STA for the
                  pre-round multiplier bit extraction (-4), and single
                  `ror $2101,x` / `ror $2102,x` replace the two LDA/ROR-A/STA
                  round triples (-8). A is a dead conduit in all three sites;
                  P is restored by PLP, so N/Z/C/RAM end state is identical.

Surveyed NO-OPs (guarded below, must NOT be "dieted"):
  slot_22/slot_3E NOPs keep the OVERRIDES end odd so the even-rounded
  MA_MUL16S trampoline lands on the first free byte (see slot comments and
  tests/integration/geargrafx_dev_mul16s.py). Removing either NOP flips the
  end parity and breaks the MUL16S gate.
  slot_41 `lda $2102,x / lsr a` must stay a load: a store-backing RMW would
  corrupt the multiplier (double shift). I/O slots (21/23/2E/3A) keep their
  exact port sequences; STZ/SEC-reject idioms are already minimal.

Static checks always run (no toolchain). The linked-size/parity/floor check
rebuilds the DEV ROM (requires pinned cc65) and pins the diet: OVERRIDES
$E23D-$E7EB (0x5AF = 1473-18 bytes), odd end, below the $E800 probe overlay.
DEV ONLY; no System Card compatibility claim (release_eligible stays false).
"""
import re
import tempfile
import unittest
from pathlib import Path

from tools.build_rom import ROOT, build
from tools.environment import requires_cc65

OVERRIDES = ROOT / "src" / "overrides"


def _body_after_entry(source_text, label):
    """Source lines after `label:` up to (not including) the first `.include`."""
    body = source_text.split(label + ":", 1)[1]
    head, include, _ = body.partition(".include")
    assert include, f"{label} must include its body file"
    return head


def _code_lines(text):
    """Non-empty, non-comment source lines (labels and directives kept)."""
    lines = []
    for raw in text.splitlines():
        code = raw.split(";", 1)[0].strip()
        if code:
            lines.append(code)
    return lines


class NonarithDietStaticTests(unittest.TestCase):
    def test_3c_entry_falls_through_to_included_body(self):
        source = (OVERRIDES / "slot_3C.s").read_text(encoding="utf-8")
        self.assertIn('api_slot_3C:', source)
        self.assertIn('.include "../ex_binbcd.s"', source)
        head = _body_after_entry(source, "api_slot_3C")
        self.assertEqual(_code_lines(head), [],
                         "entry must fall straight into the include (no JMP prefix)")
        self.assertIsNone(re.search(r'(?m)^\s*(jmp|jsr|bra|bne|beq|bcc|bcs)\b', source),
                          "slot_3C.s carries no branch: the -3B diet removed the only JMP")

    def test_3d_entry_falls_through_to_included_body(self):
        source = (OVERRIDES / "slot_3D.s").read_text(encoding="utf-8")
        self.assertIn('api_slot_3D:', source)
        self.assertIn('.include "../ex_bcdbin.s"', source)
        head = _body_after_entry(source, "api_slot_3D")
        self.assertEqual(_code_lines(head), [],
                         "entry must fall straight into the include (no JMP prefix)")
        self.assertIsNone(re.search(r'(?m)^\s*(jmp|jsr|bra|bne|beq|bcc|bcs)\b', source),
                          "slot_3D.s carries no branch: the -3B diet removed the only JMP")

    def test_3f_uses_single_memory_lsr(self):
        source = (OVERRIDES / "slot_3F.s").read_text(encoding="utf-8")
        body = source.split("api_slot_3F:", 1)[1]
        code = [line.split(";", 1)[0].strip() for line in body.splitlines()
                if line.split(";", 1)[0].strip()]
        self.assertIn("lsr $2102,x", code)
        self.assertIn("ror $2101,x", code)
        self.assertIn("ror $2102,x", code)
        self.assertNotIn("lsr a", code,
                         "the dead LDA/LSR-A/STA triple is gone (A is reloaded every round)")
        self.assertNotIn("ror a", code,
                         "the dead LDA/ROR-A/STA triples are gone (A is a dead conduit)")
        # The add path (lda $2101,x / adc $2103,x / sta $2101,x) stays: ADC has
        # no memory-memory form on the HuC6280, so A is live there.
        self.assertNotIn("lda $2102,x", code)
        self.assertNotIn("sta $2102,x", code)
        # Stack discipline unchanged: 5 pushes (P, Y, m, lo, hi), 5 pulls.
        pushes = sum(1 for op in code if op.split()[0] in ("php", "phy", "pha"))
        pulls = sum(1 for op in code if op.split()[0] in ("plp", "ply", "pla", "plx"))
        self.assertEqual(5, pushes)
        self.assertEqual(pushes, pulls)
        # Addressing window unchanged: hi/lo/m stay at $2101/$2102/$2103,X.
        offsets = {int(off, 16) for off in re.findall(r"\$21([0-9A-Fa-f]{2}),x", source)}
        self.assertEqual({0x01, 0x02, 0x03}, offsets)

    def test_parity_nops_are_kept(self):
        """slot_22/slot_3E NOPs are layout parity for the MUL16S window, not diet."""
        for name in ("slot_22.s", "slot_3E.s"):
            source = (OVERRIDES / name).read_text(encoding="utf-8")
            self.assertTrue(re.search(r'(?m)^\s*nop\b', source) is not None,
                            f"{name} must keep its parity NOP (OVERRIDES end must stay odd)")

    def test_untouched_slots_have_no_diet_markers(self):
        """Only slot_3C/3D/3F carry the class-G diet comment in this workstream."""
        for name in ("slot_1E.s", "slot_21.s", "slot_22.s", "slot_23.s", "slot_2E.s",
                     "slot_3A.s", "slot_3E.s", "slot_40.s", "slot_41.s"):
            source = (OVERRIDES / name).read_text(encoding="utf-8")
            self.assertNotIn("class G", source, name)


@requires_cc65
class NonarithDietBuildTests(unittest.TestCase):
    def test_linked_diet_size_parity_and_floor(self):
        """Linked OVERRIDES pins the diet: 1463 bytes, odd end, below $E800.

        build() runs the structural verifier (unique table targets, valid
        instruction lengths, no fall-through into data), so this also proves
        the slot_3C/3D fall-through entries link cleanly.
        """
        with tempfile.TemporaryDirectory(prefix="pce-w13h-diet-") as directory:
            out = Path(directory) / "diet"
            build(out, mode="debug", root=ROOT)
            map_text = (out / "dev.map").read_text(encoding="utf-8")
        match = re.search(r'OVERRIDES\s+([0-9A-F]+)\s+([0-9A-F]+)\s+([0-9A-F]+)', map_text)
        self.assertIsNotNone(match, "OVERRIDES segment missing from dev.map")
        start, end, size = (int(group, 16) for group in match.groups())
        self.assertEqual((start, size), (0xE23D, 0x5AF),
                         "diet pins OVERRIDES at $E23D, 0x5AF bytes (1473-18)")
        self.assertEqual(end, 0xE7EB)
        self.assertEqual(end % 2, 1, "OVERRIDES end must stay odd (MUL16S trampoline parity)")
        self.assertLess(end, 0xE800, "$E800 probe-overlay floor intact")


if __name__ == "__main__":
    unittest.main()
