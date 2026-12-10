"""MODEL-ONLY host check of the DEV EX_BGOFF contract (slot $2F, Issue #57).
Not the System Card ABI.

This slot clears the HuC6270 background-display bit (VDC CR R05, bit 7 BB),
preserves every other CR bit and register (A/X/Y/P; C=0 on ok, C=1 when the
shadow is uninitialized), balances the stack and writes no RAM outside its own
transient stack slots (PHP/PHA/JSR do write stack RAM — see
src/overrides/slot_2F.s). Because the pinned core returns stale data for CR port
reads (MAJOR-1), the routine owns CR low in the work-RAM shadow at $2502
(magic $A5 at $2503) instead of reading the port. This host test checks a Python
model of that contract and static checks on the assembly source. It does NOT
assemble or execute src/overrides/slot_2F.s by itself.

The assembled slot_2F.s IS executed by the real-core integration test
tests/integration/geargrafx_dev_bgoff.py (pinned cc65 + Geargrafx), registered
in the `dev-integration` target and judged against the independent vdc_cr probe
observation. Keep host model checks and real-core checks distinct.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "overrides" / "slot_2F.s"
SPEC = ROOT / "spec" / "dev_implementations.json"


def bgoff_model(shadow_lo, magic):
    """Project-own DEV contract: initialized shadow -> clear BB, C=0
    (SETWRT-style result convention); uninitialized shadow -> reject with C=1
    and no VDC or non-stack RAM writes (the call's own transient PHP/PHA/JSR
    stack slots are written and balanced, as documented in slot_2F.s).
    Returns (new_shadow_lo, new_magic, carry, vdc_written_or_None)."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    cleared = shadow_lo & 0x7F
    return cleared, 0xA5, 0, cleared


class ModelContractTests(unittest.TestCase):
    def test_bb_is_cleared_and_nothing_else_changes(self):
        for lo in (0x00, 0x80, 0xFF, 0xB5, 0x40):
            got_lo, got_magic, carry, written = bgoff_model(lo, 0xA5)
            self.assertEqual((got_lo, got_magic, carry, written), (lo & 0x7F, 0xA5, 0, lo & 0x7F))
            self.assertEqual(got_lo & 0x80, 0)

    def test_uninitialized_shadow_is_rejected_without_side_effects(self):
        for lo, magic in ((0x00, 0x00), (0xFF, 0x00), (0x80, 0x5A), (0x40, 0xFF)):
            got_lo, got_magic, carry, written = bgoff_model(lo, magic)
            self.assertEqual((got_lo, got_magic, carry, written), (lo, magic, 1, None))

    def test_applying_twice_is_stable(self):
        lo, _, _, _ = bgoff_model(0xB0, 0xA5)
        self.assertEqual(bgoff_model(lo, 0xA5), (lo, 0xA5, 0, lo))

    def test_desync_is_out_of_contract_not_an_error(self):
        # $A5 marks "seeded", not "matches hardware": a caller that wrote CR
        # directly and re-calls gets the stale shadow applied with C=0.
        stale, magic, carry, written = bgoff_model(0x80, 0xA5)
        self.assertEqual((carry, written), (0, 0x00))


class AssemblyStaticTests(unittest.TestCase):
    def _code(self):
        lines = []
        for line in SRC.read_text(encoding="utf-8").splitlines():
            code = line.split(";", 1)[0]
            if not code.strip() or code.strip().startswith((".", "api_slot_2F:")):
                continue
            lines.append(code.strip())
        return lines

    def test_window_discipline_and_mask(self):
        code = self._code()
        self.assertIn("sei", code)
        self.assertIn("tam #$01", code)
        self.assertIn("tma #$01", code)
        # CR select + low write: st0 #$05 selects VDC R05; the data write is
        # always the a: absolute form (zero page would hit $20xx work RAM).
        self.assertIn("st0 #$05", code)
        self.assertEqual(sum(1 for line in code if "st0 #$05" in line), 1)
        self.assertIn("sta a:$0002", code)
        self.assertEqual(code.count("sta a:$0002"), 1)
        self.assertFalse(any(re.match(r"(lda|sta|stx|ldx)\s+\$000[023]\b", line) for line in code))
        # The port is never READ; CR high ($0003) is never touched.
        self.assertFalse(any(re.match(r"lda\s+a:\$000[23]\b", line) for line in code))
        self.assertFalse(any("$0003" in line for line in code))
        # Shadow protocol: magic check, exactly one BB clear, publish before write.
        self.assertIn("lda $2502", code)
        self.assertIn("lda $2503", code)
        self.assertIn("cmp #$A5", code)
        self.assertEqual(sum(1 for line in code if line == "and #$7F"), 1)
        self.assertEqual(sum(1 for line in code if line == "sta $2502"), 1)
        self.assertLess(code.index("sta $2502"), code.index("sta a:$0002"))
        self.assertEqual(code[-1], "rts")
        self.assertIn(".export api_slot_2F", SRC.read_text(encoding="utf-8"))

    def test_push_depth_matches_the_sp05_bound(self):
        code = self._code()
        # X/Y are never written, so only flags, A and MPR0 are saved: 3 pushes
        # (+2 JSR bytes = SP >= $05).
        pushes = [line.split()[0] for line in code if line.split()[0] in ("php", "phy", "phx", "pha")]
        self.assertEqual(pushes, ["php", "pha", "pha"])
        pulls = [line.split()[0] for line in code if line.split()[0] in ("plp", "ply", "plx", "pla")]
        self.assertEqual(pulls, ["pla", "pla", "plp", "pla", "plp"])

    def test_sync_discipline_is_documented(self):
        src = SRC.read_text(encoding="utf-8")
        # MEDIUM-2 family discipline: marker/match distinction, caller re-seed
        # duty, out-of-contract desync, competing-VDC-user audit and the
        # conditional-callability limit must all be stated in the source.
        for phrase in ("initialization marker", "re-seed $2502/$2503",
                       "out of contract", "slot $3A",
                       "generally callable ONLY",
                       "caller_SP-4", "balanced before RTS"):
            self.assertIn(phrase, src)

    def test_no_zero_page_ram_stack_or_branch_side_effects(self):
        code = "\n".join(self._code()).lower()
        self.assertNotRegex(code, r"\$20[0-9a-f]{2}")
        self.assertNotRegex(code, r"\$21[0-9a-f]{2}")
        for mnemonic in ("bra", "bcc", "bcs", "jmp", "jsr", "rti",
                         "brk", "inc", "dec", "asl", "lsr", "rol", "ror"):
            self.assertNotIn(mnemonic, code.split())
        # Exactly one conditional branch: shadow-validity check before the MPR0 window.
        cond_branches = [tok for tok in code.split() if tok in ("beq", "bne")]
        self.assertEqual(len(cond_branches), 1)


class SpecContractConsistencyTests(unittest.TestCase):
    def _entry(self):
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        return next(s for s in data["slots"] if s.get("candidate_name") == "EX_BGOFF")

    def test_ledger_entry_matches(self):
        entry = self._entry()
        self.assertEqual(entry["id"], 0x2F)
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_2F.s")
        self.assertTrue((ROOT / entry["implementation"]["source"]).is_file())
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertEqual(entry["host_evidence"], ["tests/host/test_ex_bgoff_dev.py"])
        self.assertEqual(entry["real_core_evidence"], ["tests/integration/geargrafx_dev_bgoff.py"])
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["approval"]["approved_by"])
        self.assertIsNone(entry["approval"]["review_ref"])

    def test_real_core_evidence_file_exists(self):
        entry = self._entry()
        for path in entry["real_core_evidence"]:
            self.assertTrue((ROOT / path).is_file(), path)


if __name__ == "__main__":
    unittest.main()
