"""MODEL-ONLY host check of the DEV EX_BGON contract (slot $2E, Issue #56).
Not the System Card ABI.

This slot sets the HuC6270 background-blanking bit (VDC CR R05, bit 7),
preserves every other CR bit and register (A/X/Y/P; C=0 on ok, C=1 when the
shadow is uninitialized), balances the stack and writes no RAM outside its own
transient stack slots (PHP/PHA/JSR do write stack RAM — see src/overrides/slot_2E.s).
Because the pinned core returns stale data for CR port reads (MAJOR-1), the
routine owns CR low in the work-RAM shadow at $2502 (magic $A5 at $2503)
instead of reading the port. This host test checks a Python model of that
contract and static checks on the assembly source. It does NOT assemble or
execute src/overrides/slot_2E.s by itself.

The assembled slot_2E.s IS executed by the real-core integration test
tests/integration/geargrafx_dev_bgon.py (pinned cc65 + Geargrafx), registered in
the `dev-integration` target and judged against the independent vdc_cr probe
observation. Keep host model checks and real-core checks distinct.
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "overrides" / "slot_2E.s"
SPEC = ROOT / "spec" / "dev_implementations.json"

sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_dev_cr as dev_cr  # noqa: E402


def cr_model(shadow_lo, magic):
    """Project-own DEV contract: initialized shadow -> set BB, C=0 (SETWRT-style
    result convention); uninitialized shadow -> reject with C=1 and no VDC or
    non-stack RAM writes (the call's own transient PHP/PHA/JSR stack slots are
    written and balanced, as documented in src/overrides/slot_2E.s).
    Returns (new_shadow_lo, new_magic, carry, vdc_written_or_None)."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    return shadow_lo | 0x80, 0xA5, 0, shadow_lo | 0x80


class ModelContractTests(unittest.TestCase):
    def test_bb_is_set_and_nothing_changes(self):
        for lo in (0x00, 0x40, 0x0F, 0xFF):
            got_lo, got_magic, carry, written = cr_model(lo, 0xA5)
            self.assertEqual((got_lo, got_magic, carry, written), (lo | 0x80, 0xA5, 0, lo | 0x80))
            self.assertEqual(got_lo & 0x7F, lo & 0x7F)

    def test_uninitialized_shadow_is_rejected_without_side_effects(self):
        for lo, magic in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x00), (0x00, 0x5A)):
            got_lo, got_magic, carry, written = cr_model(lo, magic)
            self.assertEqual((got_lo, got_magic, carry, written), (lo, magic, 1, None))

    def test_applying_twice_is_stable(self):
        lo, _, _, _ = cr_model(0x12, 0xA5)
        self.assertEqual(cr_model(lo, 0xA5), (lo, 0xA5, 0, lo))

    def test_desync_is_out_of_contract_not_an_error(self):
        # MEDIUM-2: $A5 marks "seeded", not "matches hardware". A caller that
        # writes CR directly and re-calls gets the stale shadow applied with
        # C=0 (no error reported) — hence the re-seed discipline.
        stale, magic, carry, written = cr_model(0x00, 0xA5)
        self.assertEqual((carry, written), (0, 0x80))


class RamDiffScopeTests(unittest.TestCase):
    """LOW-2/MEDIUM-1: the loaded/cold RAM diff owns exactly STORE, shadow,
    sentinel and the used stack slots — an unused stack-page byte changing
    must be reported, while the deepest allowed slot ($21(SP-4)) must pass."""

    HALT = 0xF000
    A, X, Y, P, SP = 0x12, 0x34, 0x56, 0x34, 0xFF

    def _rows(self, loaded_mut=None):
        cold = bytearray(0x2000)
        base = dev_cr.STORE - dev_cr.WRAM_BASE
        cold[base:base + 5] = bytes([self.A, self.P, self.X, self.Y, self.SP])
        cold[base + 7] = 0x00  # STORE_MPR0 == caller MPR0
        cold[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = 0xB0
        cold[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = dev_cr.SHADOW_VALID
        for i in range(dev_cr.SENTINEL_LEN):
            cold[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = dev_cr.sentinel_byte(i)
        # The call's own transient pushes leave values in the used slots.
        for i in range(self.SP - 4, self.SP + 1):
            cold[0x100 + i] = 0xAA
        loaded = bytearray(cold)
        # Revert the guest's own writes to simulate the pre-guest dump.
        for i in range(8):
            loaded[base + i] = 0x00
        loaded[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = 0x00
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
                    "vdc_ar": 5, "vdc_cr": 0x00B0,
                    "work_ram_hex": bytes(cold).hex()}
        loaded_row = {"phase": "loaded", "work_ram_hex": bytes(loaded).hex()}
        return [loaded_row, cold_row]

    def _check(self, rows):
        return dev_cr.check("synthetic", rows, self.HALT, self.A, self.X,
                            self.Y, self.P, self.SP, 0x30, 0x00, 0x80, 0x00,
                            seed_shadow=True)

    def test_clean_diff_passes(self):
        self._check(self._rows())

    def test_unused_stack_page_write_is_reported(self):
        # $2100 is stack page but outside the used $21FB-$21FF window.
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
            if not code.strip() or code.strip().startswith((".", "api_slot_2E:")):
                continue
            lines.append(code.strip())
        return lines

    def test_window_discipline_and_mask(self):
        code = self._code()
        text = "\n".join(code)
        self.assertIn("sei", code)
        self.assertIn("tam #$01", code)
        self.assertIn("tma #$01", code)
        # CR select + low write: st0 #$05 selects VDC R05 (dedicated I/O instruction),
        # or legacy absolute-form lda #$05 / sta a:$0000. Never zero page.
        has_st0 = "st0 #$05" in code
        has_legacy_select = ("lda #$05" in code and "sta a:$0000" in code)
        self.assertTrue(has_st0 or has_legacy_select,
                        "CR select must use st0 #$05 or lda #$05 + sta a:$0000")
        self.assertIn("sta a:$0002", code)
        # MEDIUM-1: AR is selected once (R05) and left there; no restore select.
        select_count = sum(1 for line in code if "st0 #$05" in line or "sta a:$0000" in line)
        self.assertEqual(select_count, 1)
        self.assertFalse(any(re.match(r"(lda|sta|stx|ldx)\s+\$000[023]\b", line) for line in code),
                         "VDC access must use the a: absolute form (zero page would hit $20xx)")
        # MAJOR-1: the port is never READ (pinned core returns stale data); the
        # shadow is. No read of $0002/$0003 anywhere; no write of $0003 either.
        self.assertFalse(any(re.match(r"lda\s+a:\$000[23]\b", line) for line in code))
        self.assertFalse(any("$0003" in line for line in code))
        # Shadow protocol: magic check, BB set, publish-then-write ordering.
        self.assertIn("lda $2502", code)
        self.assertIn("lda $2503", code)
        self.assertIn("cmp #$A5", code)
        self.assertIn("sta $2502", code)
        self.assertIn("ora #$80", code)
        self.assertEqual(code.count("sta a:$0002"), 1)
        self.assertEqual(code[-1], "rts")
        self.assertIn(".export api_slot_2E", SRC.read_text(encoding="utf-8"))

    def test_push_depth_matches_the_sp05_bound(self):
        code = self._code()
        # X/Y are never written, so only flags, A and MPR0 are saved: 3 pushes
        # (+2 JSR bytes = SP >= $05). No phy/phx/ply/plx may appear.
        pushes = [line.split()[0] for line in code if line.split()[0] in ("php", "phy", "phx", "pha")]
        self.assertEqual(pushes, ["php", "pha", "pha"])
        pulls = [line.split()[0] for line in code if line.split()[0] in ("plp", "ply", "plx", "pla")]
        # ok path: pla (MPR0) then shared ok return (pla A, plp); reject: pla, plp
        self.assertEqual(pulls, ["pla", "pla", "plp", "pla", "plp"])

    def test_sync_discipline_is_documented(self):
        src = SRC.read_text(encoding="utf-8")
        # MEDIUM-2: the marker/match distinction, caller re-seed duty,
        # out-of-contract desync behavior, competing-VDC-user audit and the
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
        self.assertIn(cond_branches[0], ("beq", "bne"))


class SpecContractConsistencyTests(unittest.TestCase):
    def _entry(self):
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        return next(s for s in data["slots"] if s.get("candidate_name") == "EX_BGON")

    def test_ledger_entry_matches(self):
        entry = self._entry()
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_2E.s")
        self.assertTrue((ROOT / entry["implementation"]["source"]).is_file())
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertEqual(entry["host_evidence"], ["tests/host/test_api_cr_dev.py"])
        self.assertEqual(entry["real_core_evidence"], ["tests/integration/geargrafx_dev_bgon.py"])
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



class MalformedObservationPrecedenceTests(unittest.TestCase):
    """R45-E03: malformed observation must be InvalidObservation even when
    contract fields would also fail. Observation validity is checked before
    contract verdicts (PC/MPR/stack/register/CR)."""

    HALT = 0xF000
    A, X, Y, P, SP = 0x12, 0x34, 0x56, 0x34, 0xFF

    def _rows(self):
        cold = bytearray(0x2000)
        base = dev_cr.STORE - dev_cr.WRAM_BASE
        cold[base:base + 5] = bytes([self.A, self.P, self.X, self.Y, self.SP])
        cold[base + 7] = 0x00
        cold[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = 0xB0
        cold[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = dev_cr.SHADOW_VALID
        for i in range(dev_cr.SENTINEL_LEN):
            cold[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = dev_cr.sentinel_byte(i)
        for i in range(self.SP - 4, self.SP + 1):
            cold[0x100 + i] = 0xAA
        loaded = bytearray(cold)
        for i in range(8):
            loaded[base + i] = 0x00
        loaded[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = 0x00
        loaded[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = 0x00
        for i in range(dev_cr.SENTINEL_LEN):
            loaded[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = 0x00
        for i in range(self.SP - 4, self.SP + 1):
            loaded[0x100 + i] = 0x00
        cold_row = {"phase": "cold", "pc": self.HALT, "sp": self.SP,
                    "mpr": [0x00, 0xF8, 0, 0, 0, 0, 0, 0],
                    "vdc_ar": 5, "vdc_cr": 0x00B0,
                    "work_ram_hex": bytes(cold).hex()}
        loaded_row = {"phase": "loaded", "work_ram_hex": bytes(loaded).hex()}
        return [loaded_row, cold_row]

    def _check(self, rows):
        return dev_cr.check("synthetic", rows, self.HALT, self.A, self.X,
                            self.Y, self.P, self.SP, 0x30, 0x00, 0x80, 0x00,
                            seed_shadow=True)

    def _assert_invalid_not_contract(self, rows):
        with self.assertRaises(dev_cr.InvalidObservation):
            self._check(rows)
        try:
            self._check(rows)
        except dev_cr.ContractViolation as err:
            self.fail(f"must not be ContractViolation: {err}")
        except dev_cr.InvalidObservation:
            pass

    def test_wrong_pc_and_bad_ram_hex(self):
        rows = self._rows()
        rows[1]["pc"] = 0xDEAD  # contract-violating
        rows[1]["work_ram_hex"] = "ZZ-not-hex"  # malformed
        self._assert_invalid_not_contract(rows)

    def test_wrong_pc_and_missing_field(self):
        rows = self._rows()
        rows[1]["pc"] = 0xDEAD
        del rows[1]["vdc_cr"]
        self._assert_invalid_not_contract(rows)

    def test_wrong_mpr_and_short_ram(self):
        rows = self._rows()
        rows[1]["mpr"] = [0x00, 0x00, 0, 0, 0, 0, 0, 0]  # contract-violating
        rows[1]["work_ram_hex"] = "00" * 12  # malformed/short
        self._assert_invalid_not_contract(rows)

    def test_wrong_sp_and_missing_vdc_observation(self):
        rows = self._rows()
        rows[1]["sp"] = 0x00  # contract-violating
        del rows[1]["vdc_ar"]
        self._assert_invalid_not_contract(rows)

    def test_contract_violating_value_and_bad_field_type(self):
        rows = self._rows()
        rows[1]["pc"] = "not-an-int"  # bad type and would be contract-violating
        rows[1]["mpr"] = "bad"          # bad type
        self._assert_invalid_not_contract(rows)

    def test_phase_missing(self):
        rows = self._rows()
        del rows[1]["phase"]
        self._assert_invalid_not_contract(rows)

    def test_bad_observation_array_length(self):
        self._assert_invalid_not_contract([])

    def test_wrong_pc_and_bad_loaded_ram_hex(self):
        rows = self._rows()
        rows[1]["pc"] = 0xDEAD
        rows[0]["work_ram_hex"] = "not-hex"
        self._assert_invalid_not_contract(rows)

    def test_bad_rows_type(self):
        self._assert_invalid_not_contract({"phase": "cold"})

if __name__ == "__main__":
    unittest.main()
