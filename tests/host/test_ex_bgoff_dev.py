"""MODEL-ONLY host check of the DEV EX_BGOFF contract (slot $2F, Issue #57).
Not the System Card ABI.

This slot clears the HuC6270 background-blanking bit (VDC CR R05, bit 7),
preserves every other CR bit and register (A/X/Y/P; C=0 on ok, C=1 when the
shadow is uninitialized), balances the stack and writes no RAM outside its own
transient stack slots (PHP/PHA/JSR do write stack RAM — see src/overrides/slot_2F.s).
Because the pinned core returns stale data for CR port reads (MAJOR-1), the
routine owns CR low in the work-RAM shadow at $2502 (magic $A5 at $2503)
instead of reading the port. This host test checks a Python model of that
contract and static checks on the assembly source. It does NOT assemble or
execute src/overrides/slot_2F.s by itself.

The assembled slot_2F.s IS executed by the real-core integration test
tests/integration/geargrafx_dev_bgoff.py (pinned cc65 + Geargrafx), registered in
the `dev-integration` target and judged against the independent vdc_cr probe
observation. Keep host model checks and real-core checks distinct.
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "overrides" / "slot_2F.s"
SPEC = ROOT / "spec" / "dev_implementations.json"
CONTRACT = ROOT / "docs" / "57-ex-bgoff-contract.md"

sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_dev_cr as dev_cr  # noqa: E402


def cr_model(shadow_lo, magic):
    """Project-own DEV contract: initialized shadow -> clear BB, C=0 (SETWRT-style
    result convention); uninitialized shadow -> reject with C=1 and no VDC or
    non-stack RAM writes (the call's own transient PHP/PHA/JSR stack slots are
    written and balanced, as documented in src/overrides/slot_2F.s).
    Returns (new_shadow_lo, new_magic, carry, vdc_written_or_None)."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    return shadow_lo & 0x7F, 0xA5, 0, shadow_lo & 0x7F


class ModelContractTests(unittest.TestCase):
    def test_bb_is_cleared_and_other_bits_kept(self):
        for lo in (0x00, 0x40, 0x80, 0xFF, 0xB0):
            got_lo, got_magic, carry, written = cr_model(lo, 0xA5)
            self.assertEqual((got_lo, got_magic, carry, written), (lo & 0x7F, 0xA5, 0, lo & 0x7F))
            self.assertEqual(got_lo & 0x7F, lo & 0x7F)

    def test_uninitialized_shadow_is_rejected_without_side_effects(self):
        for lo, magic in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x00), (0x80, 0x5A)):
            got_lo, got_magic, carry, written = cr_model(lo, magic)
            self.assertEqual((got_lo, got_magic, carry, written), (lo, magic, 1, None))

    def test_applying_twice_is_stable(self):
        lo, _, _, _ = cr_model(0x92, 0xA5)
        self.assertEqual(cr_model(lo, 0xA5), (lo, 0xA5, 0, lo))

    def test_desync_is_out_of_contract_not_an_error(self):
        # $A5 marks "seeded", not "matches hardware": a caller that writes CR
        # directly and re-calls gets the stale shadow applied with C=0.
        stale, magic, carry, written = cr_model(0x80, 0xA5)
        self.assertEqual((carry, written), (0, 0x00))


class RamDiffScopeTests(unittest.TestCase):
    """The loaded/cold RAM diff owns exactly STORE, shadow, sentinel and the
    used stack slots — an unused stack-page byte changing must be reported,
    while the deepest allowed slot ($21(SP-4)) must pass."""

    HALT = 0xF000
    A, X, Y, P, SP = 0x12, 0x34, 0x56, 0x34, 0xFF

    def _rows(self, loaded_mut=None):
        cold = bytearray(0x2000)
        base = dev_cr.STORE - dev_cr.WRAM_BASE
        cold[base:base + 5] = bytes([self.A, self.P, self.X, self.Y, self.SP])
        cold[base + 7] = 0x00  # STORE_MPR0 == caller MPR0
        cold[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = 0x30
        cold[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = dev_cr.SHADOW_VALID
        for i in range(dev_cr.SENTINEL_LEN):
            cold[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = dev_cr.sentinel_byte(i)
        for i in range(self.SP - 4, self.SP + 1):
            cold[0x100 + i] = 0xAA
        loaded = bytearray(cold)
        for i in range(8):
            loaded[base + i] = 0x00
        loaded[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = 0xB0
        loaded[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = 0x00
        for i in range(dev_cr.SENTINEL_LEN):
            loaded[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = 0x00
        for i in range(self.SP - 4, self.SP + 1):
            loaded[0x100 + i] = 0x00
        if loaded_mut is not None:
            addr, value = loaded_mut
            loaded[addr - dev_cr.WRAM_BASE] = value
        cold_row = {"phase": "cold", "pc": self.HALT, "sp": self.SP,
                    "mpr": [0x00, 0xF8, 0, 0, 0, 0, 0, 0],
                    "vdc_ar": 5, "vdc_cr": 0x0030,
                    "work_ram_hex": bytes(cold).hex()}
        loaded_row = {"phase": "loaded", "work_ram_hex": bytes(loaded).hex()}
        return [loaded_row, cold_row]

    def _check(self, rows):
        return dev_cr.check("synthetic", rows, self.HALT, self.A, self.X,
                            self.Y, self.P, self.SP, 0xB0, 0x00, 0x00, 0x80,
                            seed_shadow=True)

    def test_clean_diff_passes(self):
        self._check(self._rows())

    def test_unused_stack_page_write_is_reported(self):
        with self.assertRaisesRegex(ValueError, r"out-of-contract RAM write.*\$2100"):
            self._check(self._rows(loaded_mut=(0x2100, 0xFF)))

    def test_deepest_allowed_slot_passes(self):
        # $21FB == $21(SP-4): the MPR0 save on the ok path. Owned, so no error.
        self._check(self._rows(loaded_mut=(0x21FB, 0xFF)))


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
        has_st0 = "st0 #$05" in code
        has_legacy_select = ("lda #$05" in code and "sta a:$0000" in code)
        self.assertTrue(has_st0 or has_legacy_select,
                        "CR select must use st0 #$05 or lda #$05 + sta a:$0000")
        self.assertIn("sta a:$0002", code)
        select_count = sum(1 for line in code if "st0 #$05" in line or "sta a:$0000" in line)
        self.assertEqual(select_count, 1)
        self.assertFalse(any(re.match(r"(lda|sta|stx|ldx)\s+\$000[023]\b", line) for line in code),
                         "VDC access must use the a: absolute form (zero page would hit $20xx)")
        self.assertFalse(any(re.match(r"lda\s+a:\$000[23]\b", line) for line in code))
        self.assertFalse(any("$0003" in line for line in code))
        self.assertIn("lda $2502", code)
        self.assertIn("lda $2503", code)
        self.assertIn("cmp #$A5", code)
        self.assertIn("sta $2502", code)
        self.assertIn("and #$7F", code)
        self.assertNotIn("ora #$80", code)
        self.assertEqual(code.count("sta a:$0002"), 1)
        self.assertEqual(code[-1], "rts")
        self.assertIn(".export api_slot_2F", SRC.read_text(encoding="utf-8"))

    def test_push_depth_matches_the_sp05_bound(self):
        code = self._code()
        pushes = [line.split()[0] for line in code if line.split()[0] in ("php", "phy", "phx", "pha")]
        self.assertEqual(pushes, ["php", "pha", "pha"])
        pulls = [line.split()[0] for line in code if line.split()[0] in ("plp", "ply", "plx", "pla")]
        self.assertEqual(pulls, ["pla", "pla", "plp", "pla", "plp"])

    def test_sync_discipline_is_documented(self):
        src = SRC.read_text(encoding="utf-8")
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
        cond_branches = [tok for tok in code.split() if tok in ("beq", "bne")]
        self.assertEqual(len(cond_branches), 1)


class SpecContractConsistencyTests(unittest.TestCase):
    def _entry(self):
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        return next(s for s in data["slots"] if s.get("candidate_name") == "EX_BGOFF")

    def test_ledger_entry_matches(self):
        entry = self._entry()
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_2F.s")
        self.assertTrue((ROOT / entry["implementation"]["source"]).is_file())
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertEqual(entry["host_evidence"], ["tests/host/test_ex_bgoff_dev.py"])
        self.assertEqual(entry["real_core_evidence"], ["tests/integration/geargrafx_dev_bgoff.py"])
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["approval"]["approved_by"])

    def test_sibling_display_slots_are_dev_only_implementations(self):
        # $30/$31/$33 are now project-own DEV implementations (shared body in
        # src/overrides/slot_33.s). The reference ABI stays UNVERIFIED: the
        # ledger status is PROJECT_SPEC_ONLY, never VERIFIED.
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        by_name = {s["candidate_name"]: s for s in data["slots"]}
        for name in ("EX_SPRON", "EX_SPROFF", "EX_DSPOFF"):
            with self.subTest(name=name):
                entry = by_name[name]
                self.assertIsNotNone(entry["implementation"])
                self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
                self.assertNotEqual(entry["abi_contract"]["status"], "VERIFIED")
                self.assertEqual(entry["state"], "NOT_READY")
                self.assertIsNone(entry["approval"]["approved_by"])

    def test_contract_doc_records_dev_only_status(self):
        text = CONTRACT.read_text(encoding="utf-8")
        for phrase in ("UNVERIFIED", "DEV ONLY", "release_eligible", "$7F",
                       "SP", "mutants", "$E800"):
            self.assertIn(phrase, text)


class IntegrationJudgeTests(unittest.TestCase):
    """The real-core judge's pure helpers, exercised without a core run.

    The mutant reasons and the exact 8 KiB work-RAM length are what stop an
    unrelated halt/SP/MPR failure (or a malformed dump) from being counted as
    detection of a specific EX_BGOFF mutant.
    """

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tests" / "integration"))
        import geargrafx_dev_bgoff as judge
        cls.judge = judge

    def test_full_wram_accepts_exactly_8192_hex_bytes(self):
        rows = [{"phase": "cold", "work_ram_hex": "00" * 0x2000},
                {"phase": "loaded", "work_ram_hex": "AA" * 0x2000}]
        self.judge.require_full_wram("ok", rows)

    def test_full_wram_rejects_wrong_length_and_bad_values(self):
        bad = ["00" * 0x1FFF, "00" * 0x2001, "zz", True, None, 8192]
        for value in bad:
            with self.subTest(value=repr(value)[:20]):
                with self.assertRaises(self.judge.cr.InvalidObservation):
                    self.judge.require_full_wram("bad", [{"phase": "cold", "work_ram_hex": value}])
        # A loaded row is judged too, not only the cold one.
        with self.assertRaises(self.judge.cr.InvalidObservation):
            self.judge.require_full_wram(
                "bad", [{"phase": "cold", "work_ram_hex": "00" * 0x2000},
                        {"phase": "loaded", "work_ram_hex": "00" * 0x1FFF}])

    def test_every_mutant_names_its_own_expected_reason(self):
        names = {name for name, _find, _replace in self.judge.MUTANTS}
        names |= {name for name, _find, _replace in self.judge.REJECT_MUTANTS}
        self.assertEqual(set(self.judge.MUTANT_REASONS), names)
        for name, reasons in self.judge.MUTANT_REASONS.items():
            with self.subTest(mutant=name):
                self.assertTrue(reasons)
                for unrelated in self.judge.UNRELATED_REASONS:
                    self.assertNotIn(unrelated, reasons)

    def test_kept_case_and_mutant_coverage(self):
        # Issue #1168: recover #1161's coverage without dropping main's cases.
        self.assertEqual(len(self.judge.CASES), 8)
        self.assertEqual(len(self.judge.MUTANTS) + len(self.judge.REJECT_MUTANTS), 8)

    def test_judge_accepts_only_the_matching_reason(self):
        for name, reasons in self.judge.MUTANT_REASONS.items():
            with self.subTest(mutant=name):
                self.assertEqual(self.judge.judge_mutant_rejection(name, f"{name}: {reasons[0]} observed"),
                                 reasons[0])

    def test_judge_rejects_unrelated_halt_sp_mpr_reasons(self):
        for name in self.judge.MUTANT_REASONS:
            for unrelated in self.judge.UNRELATED_REASONS:
                with self.subTest(mutant=name, reason=unrelated):
                    with self.assertRaises(ValueError):
                        self.judge.judge_mutant_rejection(name, f"{name}: {unrelated}")

    def test_judge_rejects_another_mutants_reason(self):
        with self.assertRaises(ValueError):
            self.judge.judge_mutant_rejection("bb_not_cleared", "mut: shadow $A5F0, want $A570")

    def test_patch_anchor_requires_a_unique_match(self):
        rom = bytes([0x00, 0x01, 0x02, 0x03, 0x04])
        mutant, at = self.judge.patch_anchor(rom, 1, 3, "m", bytes([0x02, 0x03]), bytes([0x09, 0x09]))
        self.assertEqual(at, 2)
        self.assertEqual(mutant, bytes([0x00, 0x01, 0x09, 0x09, 0x04]))
        with self.assertRaisesRegex(ValueError, "not unique"):
            self.judge.patch_anchor(bytes([0x01, 0x02, 0x01, 0x02]), 0, 4, "m", bytes([0x01, 0x02]), bytes([0, 0]))
        with self.assertRaisesRegex(ValueError, "not found"):
            self.judge.patch_anchor(rom, 0, 5, "m", bytes([0x09]), bytes([0x08]))
        with self.assertRaisesRegex(ValueError, "unchanged ROM"):
            self.judge.patch_anchor(rom, 0, 5, "m", bytes([0x01, 0x02]), bytes([0x01, 0x02]))

    def test_slot_body_size_reads_the_ld65_module_extent(self):
        map_text = "\n".join([
            "Modules list:",
            "-------------",
            "slot_2F.o:",
            "    OVERRIDES         Offs=000000  Size=000029  Align=00001  Fill=0000",
            "slot_32.o:",
            "    OVERRIDES         Offs=000029  Size=000005  Align=00001  Fill=0000",
        ])
        self.assertEqual(self.judge.slot_body_size(map_text, 0x2F), 0x29)
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            self.judge.slot_body_size(map_text, 0x30)


if __name__ == "__main__":
    unittest.main()
