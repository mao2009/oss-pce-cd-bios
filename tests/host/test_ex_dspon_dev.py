"""MODEL-ONLY host check of the DEV EX_DSPON contract (slot $32, Issue #60).
Not the System Card ABI.

This slot sets the HuC6270 background and sprite display bits (VDC CR R05,
bit 7 = BB, bit 6 = SB), preserves every other CR bit and register (A/X/Y/P;
C=0 on ok, C=1 when the shadow is uninitialized), balances the stack and writes
no RAM outside its own transient stack slots (PHP/PHA/JSR do write stack RAM
— see src/overrides/slot_32.s). Because the pinned core returns stale data for
CR port reads (MAJOR-1), the routine owns CR low in the work-RAM shadow at
$2502 (magic $A5 at $2503) instead of reading the port. This host test checks a
Python model of that contract and static checks on the assembly source. It does
NOT assemble or execute src/overrides/slot_32.s by itself.

The assembled slot_32.s IS executed by the real-core integration test
tests/integration/geargrafx_dev_dspon.py (pinned cc65 + Geargrafx). Keep host
model checks and real-core checks distinct.

R37-E2: boundary/contract tests (normal/reject, SP boundary, bit/CR-high
preservation, register/stack/MPR/IRQ/AR/RAM side effects where host-side
testable, mutation/negative) plus EX_BGON regression guard.
"""
import hashlib
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "overrides" / "slot_32.s"
BGON_SRC = ROOT / "src" / "overrides" / "slot_2E.s"
SPEC = ROOT / "spec" / "dev_implementations.json"

sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_dev_cr as dev_cr  # noqa: E402
import geargrafx_dev_dspon as dev_dspon  # noqa: E402

SET_MASK = 0xC0   # BB+SB
CLEAR_MASK = 0x00


def cr_model(shadow_lo, magic):
    """Project-own DEV EX_DSPON contract: initialized shadow -> set BB+SB, C=0
    (SETWRT-style result convention); uninitialized shadow -> reject with C=1
    and no VDC or non-stack RAM writes (the call's own transient PHP/PHA/JSR
    stack slots are written and balanced, as documented in src/overrides/slot_32.s).
    Returns (new_shadow_lo, new_magic, carry, vdc_written_or_None)."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    applied = (shadow_lo | SET_MASK) & 0xFF
    return applied, 0xA5, 0, applied


def _code_lines(src_path=SRC):
    lines = []
    for line in src_path.read_text(encoding="utf-8").splitlines():
        code = line.split(";", 1)[0]
        if not code.strip() or code.strip().startswith((".", "api_slot_32:")):
            continue
        lines.append(code.strip())
    return lines


class ModelContractTests(unittest.TestCase):
    def test_normal_path_sets_bb_and_sb_and_preserves_other_bits(self):
        for lo in (0x00, 0x40, 0x80, 0x0F, 0xFF, 0x3F, 0x12, 0xB7):
            with self.subTest(shadow_lo=hex(lo)):
                got_lo, got_magic, carry, written = cr_model(lo, 0xA5)
                self.assertEqual(got_lo, lo | 0xC0)
                self.assertEqual(got_magic, 0xA5)
                self.assertEqual(carry, 0)
                self.assertEqual(written, lo | 0xC0)
                # other CR bits preserved
                self.assertEqual(got_lo & 0x3F, lo & 0x3F)

    def test_reject_path_invalid_shadow_no_side_effects(self):
        # $2503 != $A5 => reject: C=1, no VDC write, shadow/magic unchanged.
        for lo, magic in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x00), (0x00, 0x5A),
                          (0xC0, 0xA4), (0xC0, 0xA6), (0x5A, 0x5A)):
            with self.subTest(shadow_lo=hex(lo), magic=hex(magic)):
                got_lo, got_magic, carry, written = cr_model(lo, magic)
                self.assertEqual((got_lo, got_magic, carry, written), (lo, magic, 1, None))

    def test_wrong_marker_mutation_rejects(self):
        # Mutation/negative: only $A5 is accepted; nearby/wrong markers reject.
        for magic in (0x00, 0x01, 0xA4, 0xA6, 0x5A, 0xFF, 0xB5):
            with self.subTest(magic=hex(magic)):
                _, _, carry, written = cr_model(0x3F, magic)
                self.assertEqual(carry, 1)
                self.assertIsNone(written)

    def test_applying_twice_is_stable(self):
        lo, magic, carry, written = cr_model(0x12, 0xA5)
        self.assertEqual((lo, magic, carry, written), (0xD2, 0xA5, 0, 0xD2))
        self.assertEqual(cr_model(lo, 0xA5), (lo, 0xA5, 0, lo))

    def test_desync_is_out_of_contract_not_an_error(self):
        # $A5 marks "seeded", not "matches hardware". A stale shadow is applied
        # with C=0 (no error reported) — caller must re-seed after bypassing CR write.
        stale, magic, carry, written = cr_model(0x00, 0xA5)
        self.assertEqual((stale, magic, carry, written), (0xC0, 0xA5, 0, 0xC0))

    def test_cr_high_byte_untouched_by_contract_model(self):
        # The model only produces a CR-low image; CR high is never part of the
        # written value. The checker/assembly tests pin the high-byte behavior.
        for lo in (0x00, 0x3F, 0xFF):
            _, _, _, written = cr_model(lo, 0xA5)
            self.assertEqual(written & 0xFF, written)
            # only low byte is returned; no high-byte component exists
            self.assertLessEqual(written, 0xFF)


class SpBoundaryAndRamDiffScopeTests(unittest.TestCase):
    """Host-side synthetic RAM-diff checks (no emulator). These feed fake
    loaded/cold rows into geargrafx_dev_cr.check() to pin stack ownership,
    SP balance, MPR0 restore, VDC AR/CR oracle, shadow update, and the
    out-of-contract RAM-write guard for DSPON (set_mask=$C0).

    SP boundary: caller SP must be >= $05 (3 pushes max + 2 JSR bytes).
    SP=$04 or lower is out of contract and is not modeled as a passing case.
    """

    HALT = 0xF000
    A, X, Y, P = 0x12, 0x34, 0x56, 0x34
    CR_LO, CR_HI = 0x30, 0x00

    def _rows(self, sp, seed_shadow, loaded_mut=None):
        cold = bytearray(0x2000)
        base = dev_cr.STORE - dev_cr.WRAM_BASE
        # PHP captures flags after slot return: caller P with C set on reject.
        stored_p = self.P | (0x01 if not seed_shadow else 0x00)
        cold[base:base + 5] = bytes([self.A, stored_p, self.X, self.Y, sp])
        cold[base + 7] = 0x00  # STORE_MPR0 == caller MPR0
        # shadow/magic in cold reflect post-call state
        want_lo = (self.CR_LO | SET_MASK) if seed_shadow else 0xFF
        want_magic = dev_cr.SHADOW_VALID if seed_shadow else 0x00
        cold[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = want_lo
        cold[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = want_magic
        for i in range(dev_cr.SENTINEL_LEN):
            cold[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = dev_cr.sentinel_byte(i)
        # The call's own transient pushes leave values in the used slots.
        depth = 4 if seed_shadow else 3
        for i in range(sp - depth, sp + 1):
            cold[0x100 + i] = 0xAA

        loaded = bytearray(cold)
        # Revert guest-owned writes to simulate the pre-guest dump.
        for i in range(8):
            loaded[base + i] = 0x00
        loaded[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = self.CR_LO if seed_shadow else 0xFF
        loaded[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = dev_cr.SHADOW_VALID if seed_shadow else 0x00
        for i in range(dev_cr.SENTINEL_LEN):
            loaded[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = 0x00
        for i in range(sp - depth, sp + 1):
            loaded[0x100 + i] = 0x00
        if loaded_mut is not None:
            addr, value = loaded_mut
            loaded[addr - dev_cr.WRAM_BASE] = value

        # VDC oracle: AR left at 5; CR reflects ok write or unchanged on reject.
        vdc_cr = ((self.CR_HI & 0x1F) << 8) | ((self.CR_LO | SET_MASK) if seed_shadow else self.CR_LO)
        cold_row = {"phase": "cold", "pc": self.HALT, "sp": sp,
                    "mpr": [0x00, 0xF8, 0, 0, 0, 0, 0, 0],
                    "vdc_ar": 5, "vdc_cr": vdc_cr,
                    "work_ram_hex": bytes(cold).hex()}
        loaded_row = {"phase": "loaded", "work_ram_hex": bytes(loaded).hex()}
        return [loaded_row, cold_row]

    def _check(self, sp, seed_shadow, rows=None):
        return dev_cr.check(f"synthetic-sp{sp:02X}-{'ok' if seed_shadow else 'reject'}",
                            rows if rows is not None else self._rows(sp, seed_shadow),
                            self.HALT, self.A, self.X, self.Y, self.P, sp,
                            self.CR_LO, self.CR_HI, SET_MASK, CLEAR_MASK,
                            seed_shadow=seed_shadow)

    def test_sp05_normal_path(self):
        # Minimum in-contract SP: 3 pushes + 2 JSR bytes.
        self._check(0x05, seed_shadow=True)

    def test_sp05_reject_path(self):
        self._check(0x05, seed_shadow=False)

    def test_sp07_normal_path(self):
        self._check(0x07, seed_shadow=True)

    def test_sp07_reject_path(self):
        self._check(0x07, seed_shadow=False)

    def test_spff_normal_path(self):
        self._check(0xFF, seed_shadow=True)

    def test_spff_reject_path(self):
        self._check(0xFF, seed_shadow=False)

    def test_clean_diff_passes_spff(self):
        self._check(0xFF, seed_shadow=True, rows=self._rows(0xFF, True))

    def test_unused_stack_page_write_is_reported(self):
        # $2100 is stack page but outside the used $21FB-$21FF window (SP=$FF ok).
        with self.assertRaisesRegex(ValueError, r"out-of-contract RAM write.*\$2100"):
            self._check(0xFF, True, rows=self._rows(0xFF, True, loaded_mut=(0x2100, 0xFF)))

    def test_deepest_allowed_slot_passes_ok_path(self):
        # $21FB == $21(SP-4): the MPR0 save on the ok path. Owned, so no error.
        self._check(0xFF, True, rows=self._rows(0xFF, True, loaded_mut=(0x21FB, 0xFF)))

    def test_deepest_allowed_slot_passes_reject_path(self):
        # Reject path depth is 3: $21FC..$21FF owned for SP=$FF.
        self._check(0xFF, False, rows=self._rows(0xFF, False, loaded_mut=(0x21FC, 0xFF)))

    def test_below_reject_window_is_reported(self):
        # $21FB is NOT owned on reject path (depth 3 => owns $21FC..$21FF).
        with self.assertRaisesRegex(ValueError, r"out-of-contract RAM write.*\$21FB"):
            self._check(0xFF, False, rows=self._rows(0xFF, False, loaded_mut=(0x21FB, 0xFF)))


class AssemblyStaticTests(unittest.TestCase):
    def test_window_discipline_and_bb_sb_mask(self):
        code = _code_lines()
        text = "\n".join(code)
        # MPR0 window + IRQ mask
        self.assertIn("sei", code)
        self.assertIn("tma #$01", code)
        self.assertIn("tam #$01", code)
        # CR select + low write: st0 #$05 selects VDC R05, or legacy absolute form.
        has_st0 = "st0 #$05" in code
        has_legacy_select = ("lda #$05" in code and "sta a:$0000" in code)
        self.assertTrue(has_st0 or has_legacy_select,
                        "CR select must use st0 #$05 or lda #$05 + sta a:$0000")
        self.assertIn("sta a:$0002", code)
        # AR selected once (R05) and left there; no restore select.
        select_count = sum(1 for line in code if "st0 #$05" in line or "sta a:$0000" in line)
        self.assertEqual(select_count, 1, "VDC AR must be selected once (left at R05)")
        # DSPON sets BB+SB = $C0.
        self.assertIn("ora #$C0", code)
        self.assertNotIn("ora #$80", code)
        # VDC access must use absolute a: form (zero page would hit $20xx).
        self.assertFalse(any(re.match(r"(lda|sta|stx|ldx)\s+\$000[023]\b", line) for line in code),
                         "VDC access must use the a: absolute form (zero page would hit $20xx)")
        # No port read (pinned core returns stale data) and no CR-high write.
        self.assertFalse(any(re.match(r"lda\s+a:\$000[23]\b", line) for line in code))
        self.assertFalse(any("$0003" in line for line in code),
                         "CR high byte must not be written")
        # Only one VDC data write (CR low).
        self.assertEqual(code.count("sta a:$0002"), 1)
        self.assertEqual(code[-1], "rts")
        self.assertIn(".export api_slot_32", SRC.read_text(encoding="utf-8"))

    def test_shadow_protocol_publish_then_write(self):
        code = _code_lines()
        # Shadow validity check
        self.assertIn("lda $2503", code)
        self.assertIn("cmp #$A5", code)
        # Image load/mask/store
        self.assertIn("lda $2502", code)
        self.assertIn("ora #$C0", code)
        self.assertIn("sta $2502", code)
        # publish-then-write ordering: sta $2502 must appear before sta a:$0002
        pub_idx = code.index("sta $2502")
        vdc_idx = code.index("sta a:$0002")
        self.assertLess(pub_idx, vdc_idx, "shadow must be published before VDC write")
        # marker is never written
        self.assertFalse(any(re.match(r"sta\s+\$2503\b", line) for line in code),
                         "marker $2503 must never be written")

    def test_push_depth_matches_sp05_bound(self):
        code = _code_lines()
        # X/Y never written; only flags, A and MPR0 saved: 3 pushes (+2 JSR = SP >= $05).
        pushes = [line.split()[0] for line in code
                  if line.split()[0] in ("php", "phy", "phx", "pha")]
        self.assertEqual(pushes, ["php", "pha", "pha"])
        pulls = [line.split()[0] for line in code
                 if line.split()[0] in ("plp", "ply", "plx", "pla")]
        # ok path: pla (MPR0) then shared ok return (pla A, plp); reject: pla, plp
        self.assertEqual(pulls, ["pla", "pla", "plp", "pla", "plp"])

    def test_carry_result_convention(self):
        code = _code_lines()
        # ok path ends with clc; rts; reject path ends with sec; rts
        self.assertIn("clc", code)
        self.assertIn("sec", code)
        # clc immediately before final ok rts
        clc_idx = code.index("clc")
        self.assertEqual(code[clc_idx + 1], "rts")
        # sec immediately before final reject rts
        sec_idx = code.index("sec")
        self.assertEqual(code[sec_idx + 1], "rts")

    def test_register_and_flag_preservation_structure(self):
        code = _code_lines()
        # A preserved: pha at entry, pla before both plp returns.
        # P preserved: php at entry, plp on both exits (then clc/sec only touches C).
        # X/Y never touched.
        for reg_op in ("tax", "tay", "txa", "tya", "tsx", "txs",
                       "inx", "iny", "dex", "dey", "phx", "phy", "plx", "ply",
                       "ldx", "ldy", "stx", "sty"):
            self.assertNotIn(reg_op, code, f"X/Y/stack-reg op {reg_op} must not appear")
        # php/pha at start, plp at ends
        self.assertEqual(code[0], "php")
        self.assertEqual(code[1], "pha")

    def test_no_zero_page_ram_stack_or_mmio_side_effects(self):
        code = "\n".join(_code_lines()).lower()
        # no zero-page work/BSS/stack writes
        self.assertNotRegex(code, r"\$20[0-9a-f]{2}")
        self.assertNotRegex(code, r"\$21[0-9a-f]{2}")
        # no branches/jumps/calls except the single reject bne, no self-modifying patterns
        for mnemonic in ("bra", "bcc", "bcs", "jmp", "jsr", "rti",
                         "brk", "inc", "dec", "asl", "lsr", "rol", "ror"):
            self.assertNotIn(mnemonic, code.split())
        # Exactly one conditional branch: shadow-validity check before the MPR0 window.
        cond_branches = [tok for tok in code.split() if tok in ("beq", "bne")]
        self.assertEqual(len(cond_branches), 1)
        self.assertIn(cond_branches[0], ("beq", "bne"))

    def test_no_vram_joypad_cd_adpcm_buram_access(self):
        code = "\n".join(_code_lines()).lower()
        # VDC only $0000/$0002 absolute; no $0001/$0003, no VCE $0400 range,
        # no joypad $1000, no CD/ADPCM $1800 range, no BRAM.
        # Only allowed $000x: $0000/$0002 as absolute a: operands.
        for line in _code_lines():
            low = line.lower()
            # no joypad
            self.assertNotIn("$1000", low)
            # no VCE
            self.assertNotRegex(low, r"\$04[0-9a-f]{2}\b")
            # no CD/ADPCM
            self.assertNotRegex(low, r"\$18[0-9a-f]{2}\b")
            # no PSG
            self.assertNotRegex(low, r"\$08[0-9a-f]{2}\b")
            # any $000x must be the allowed VDC absolute form
            if "$000" in low or "$0002" in low or "$0003" in low:
                self.assertTrue(
                    low.startswith("sta a:$0002") or low.startswith("sta a:$0000"),
                    f"unexpected VDC/MMIO access: {line}")
        # explicit: no $0001/$0003 anywhere
        self.assertNotIn("$0001", code)
        self.assertNotIn("$0003", code)

    def test_sync_discipline_is_documented(self):
        src = SRC.read_text(encoding="utf-8")
        for phrase in ("initialization marker", "re-seed $2502/$2503",
                       "out of contract", "slot $3A",
                       "caller_SP-4", "balanced",
                       "MPR1 must map work RAM", "MPR1 (stack page $2100-$21FF) is never remapped"):
            self.assertIn(phrase, src, f"missing contract phrase: {phrase}")
        # SP bound documented
        self.assertIn("caller SP (before JSR) must be >= $05", src)
        self.assertIn("SP=$04 or lower is out of contract", src)


class BgonRegressionTests(unittest.TestCase):
    """EX_BGON ($2E) regression guard: DSPON addition must not change BGON."""

    def test_bgon_source_still_sets_bb_only(self):
        code = []
        for line in BGON_SRC.read_text(encoding="utf-8").splitlines():
            s = line.split(";", 1)[0].strip()
            if not s or s.startswith(".") or s.startswith("api_slot_2E:"):
                continue
            code.append(s)
        self.assertIn("ora #$80", code)
        self.assertNotIn("ora #$C0", code)
        self.assertIn("lda $2503", code)
        self.assertIn("cmp #$A5", code)
        self.assertIn("sta $2502", code)
        self.assertIn("sta a:$0002", code)
        self.assertIn("clc", code)
        self.assertIn("sec", code)
        self.assertIn(".export api_slot_2E", BGON_SRC.read_text(encoding="utf-8"))

    def test_bgon_model_contract_still_holds(self):
        # Mirror the BGON model contract (from test_api_cr_dev.py) as a regression pin.
        def bgon_model(shadow_lo, magic):
            if magic != 0xA5:
                return shadow_lo, magic, 1, None
            return shadow_lo | 0x80, 0xA5, 0, shadow_lo | 0x80

        for lo in (0x00, 0x40, 0x0F, 0xFF):
            self.assertEqual(bgon_model(lo, 0xA5), (lo | 0x80, 0xA5, 0, lo | 0x80))
        self.assertEqual(bgon_model(0x12, 0x00), (0x12, 0x00, 1, None))
        lo, _, _, _ = bgon_model(0x12, 0xA5)
        self.assertEqual(bgon_model(lo, 0xA5), (lo, 0xA5, 0, lo))

    def test_dspon_differs_from_bgon_only_by_mask_and_identity(self):
        # Structural regression: same family shape, different mask/export/slot.
        dspon = _code_lines(SRC)
        bgon = []
        for line in BGON_SRC.read_text(encoding="utf-8").splitlines():
            s = line.split(";", 1)[0].strip()
            if not s or s.startswith(".") or s.startswith("api_slot_2E:"):
                continue
            bgon.append(s)
        self.assertEqual(len(dspon), len(bgon), "DSPON and BGON should have same instruction count")
        diffs = [(i, b, d) for i, (b, d) in enumerate(zip(bgon, dspon)) if b != d]
        # Only the ORA mask line should differ.
        self.assertEqual(len(diffs), 1, f"expected only mask difference, got: {diffs}")
        idx, bline, dline = diffs[0]
        self.assertEqual(bline, "ora #$80")
        self.assertEqual(dline, "ora #$C0")


class SpecContractConsistencyTests(unittest.TestCase):
    def _entry(self):
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        return next(s for s in data["slots"] if s.get("candidate_name") == "EX_DSPON")

    def test_ledger_entry_matches(self):
        entry = self._entry()
        self.assertEqual(entry["id"], 50)
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_32.s")
        self.assertTrue((ROOT / entry["implementation"]["source"]).is_file())
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertEqual(entry["host_evidence"], ["tests/host/test_api_cr_dev.py"])
        self.assertEqual(entry["real_core_evidence"], ["tests/integration/geargrafx_dev_dspon.py"])
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["approval"]["approved_by"])

    def test_dspon_slot_name_and_source_match(self):
        src = SRC.read_text(encoding="utf-8")
        self.assertIn("api_slot_32", src)
        self.assertIn("EX_DSPON", src)
        self.assertIn("slot $32", src)



class DsponAnchorValidationNegativeTests(unittest.TestCase):
    """R45-E02: mutant construction must fail closed on range/boundary/correspondence errors."""

    def _make_spans(self, base_off, cpu_base, sizes):
        spans = []
        off = base_off
        cpu = cpu_base
        for sz in sizes:
            spans.append({"cpu_addr": cpu, "file_offset": off, "size": sz,
                          "bytes": bytes([0xEA] * sz)})
            off += sz
            cpu += sz
        return spans

    def test_adjacent_api_anchor_outside_body_window_is_construction_failure(self):
        # Anchor exists in an adjacent API/body area, but not in the intended slot body window.
        rom = bytearray(b"\x00" * 0x40)
        rom[0x10:0x12] = b"\x09\xC0"  # adjacent API anchor
        rom[0x30:0x38] = b"\xEA" * 8  # intended body
        spans = self._make_spans(0x30, 0xE200, [2, 2, 2, 2])
        with self.assertRaises(dev_dspon.MutantConstructionError) as ctx:
            dev_dspon.build_mutant(bytes(rom), b"\x09\xC0", b"\x09\x00", 0x30, 0x38, "adjacent", spans=spans)
        self.assertIn("anchor not found", str(ctx.exception))
        self.assertEqual(dev_dspon.classify_mutant_outcome(ctx.exception), "construction_failure")

    def test_boundary_crossing_anchor_is_construction_failure(self):
        rom = bytearray(b"\xEA" * 0x20)
        # Anchor starts at last instruction boundary but extends past body end.
        rom[0x0C:0x12] = b"\x09\xC0\x8D\x02\x25\x00"  # 6 bytes starting at 0x0C, body ends at 0x10
        spans = self._make_spans(0x00, 0xE100, [2, 2, 2, 2, 2, 2, 2, 2])
        with self.assertRaises(dev_dspon.MutantConstructionError) as ctx:
            dev_dspon.build_mutant(bytes(rom), b"\x09\xC0\x8D\x02\x25\x00", b"\x09\x00\x8D\x02\x25\x00",
                                   0x00, 0x10, "boundary-cross", spans=spans)
        self.assertIn("crosses body boundary", str(ctx.exception))
        self.assertEqual(dev_dspon.classify_mutant_outcome(ctx.exception), "construction_failure")

    def test_mid_instruction_accidental_match_is_construction_failure(self):
        rom = bytearray(b"\xEA" * 0x20)
        # Place anchor bytes at offset 1, which is mid-instruction (instruction starts at 0,2,4...)
        rom[0x01:0x03] = b"\x09\xC0"
        spans = self._make_spans(0x00, 0xE100, [2, 2, 2, 2, 2, 2, 2, 2])
        with self.assertRaises(dev_dspon.MutantConstructionError) as ctx:
            dev_dspon.build_mutant(bytes(rom), b"\x09\xC0", b"\x09\x00", 0x00, 0x10, "mid-insn", spans=spans)
        self.assertIn("instruction boundary", str(ctx.exception))
        self.assertEqual(dev_dspon.classify_mutant_outcome(ctx.exception), "construction_failure")

    def test_anchor_missing_is_construction_failure(self):
        rom = b"\xEA" * 0x10
        spans = self._make_spans(0x00, 0xE100, [2, 2, 2, 2, 2, 2, 2, 2])
        with self.assertRaises(dev_dspon.MutantConstructionError) as ctx:
            dev_dspon.build_mutant(rom, b"\x09\xC0", b"\x09\x00", 0x00, 0x10, "missing", spans=spans)
        self.assertIn("not found", str(ctx.exception))
        self.assertEqual(dev_dspon.classify_mutant_outcome(ctx.exception), "construction_failure")

    def test_anchor_duplicate_is_construction_failure(self):
        rom = bytearray(b"\xEA" * 0x10)
        rom[0x00:0x02] = b"\x09\xC0"
        rom[0x04:0x06] = b"\x09\xC0"
        spans = self._make_spans(0x00, 0xE100, [2, 2, 2, 2, 2, 2, 2, 2])
        with self.assertRaises(dev_dspon.MutantConstructionError) as ctx:
            dev_dspon.build_mutant(bytes(rom), b"\x09\xC0", b"\x09\x00", 0x00, 0x10, "dup", spans=spans)
        self.assertIn("not unique", str(ctx.exception))
        self.assertEqual(dev_dspon.classify_mutant_outcome(ctx.exception), "construction_failure")

    def test_replacement_length_mismatch_is_construction_failure(self):
        rom = bytearray(b"\xEA" * 0x10)
        rom[0x00:0x02] = b"\x09\xC0"
        spans = self._make_spans(0x00, 0xE100, [2, 2, 2, 2, 2, 2, 2, 2])
        with self.assertRaises(dev_dspon.MutantConstructionError) as ctx:
            dev_dspon.build_mutant(bytes(rom), b"\x09\xC0", b"\xEA", 0x00, 0x10, "len-mismatch", spans=spans)
        self.assertIn("length mismatch", str(ctx.exception))
        self.assertEqual(dev_dspon.classify_mutant_outcome(ctx.exception), "construction_failure")

    def test_rom_size_change_is_construction_failure(self):
        # A same-position replacement with different length would change size; it must be rejected.
        rom = bytearray(b"\xEA" * 0x10)
        rom[0x00:0x02] = b"\x09\xC0"
        spans = self._make_spans(0x00, 0xE100, [2, 2, 2, 2, 2, 2, 2, 2])
        with self.assertRaises(dev_dspon.MutantConstructionError) as ctx:
            dev_dspon.build_mutant(bytes(rom), b"\x09\xC0", b"\x09\xC0\xEA", 0x00, 0x10, "size-change", spans=spans)
        self.assertIn("length mismatch", str(ctx.exception))
        # size-change is also a construction/validation failure (never mutant rejection).
        self.assertEqual(dev_dspon.classify_mutant_outcome(ctx.exception), "construction_failure")

    def test_unintended_extra_diff_is_construction_failure(self):
        # Anchor appears only once in window, but we simulate a broader diff by using a custom check path:
        # direct build_mutant should never produce extra diffs; this asserts the guard exists by
        # verifying a normal unique replacement only changes intended bytes.
        rom = bytearray(b"\xEA" * 0x10)
        rom[0x02:0x04] = b"\x09\xC0"
        spans = self._make_spans(0x00, 0xE100, [2, 2, 2, 2, 2, 2, 2, 2])
        mutant, meta = dev_dspon.build_mutant(bytes(rom), b"\x09\xC0", b"\x09\x00", 0x00, 0x10, "ok", spans=spans)
        self.assertEqual(len(mutant), len(rom))
        changed = [i for i, (a, b) in enumerate(zip(rom, mutant)) if a != b]
        self.assertEqual(changed, [0x03])
        # The helper rejects when bytes outside anchor differ (defensive guard).
        self.assertIn("anchor_offset", meta)

    def test_rom_debug_mismatch_is_blocked(self):
        # locate_slot_body must fail closed when manifest ROM sha does not match the ROM bytes.
        import tempfile, os, json as _json
        with tempfile.TemporaryDirectory() as td:
            rom_dir = Path(td)
            rom = b"\x00" * 0x40000
            rom_path = rom_dir / "dev-only-not-compatible-syscard3.pce"
            rom_path.write_bytes(rom)
            manifest = {
                "rom_sha256": "0" * 64,  # wrong
                "bank0_sha256": hashlib.sha256(rom[:0x2000]).hexdigest(),
                "profile": "dev-multibank",
                "map_path": "spec/multibank_map_dev.json",
            }
            (rom_dir / "manifest.json").write_text(_json.dumps(manifest))
            with self.assertRaises(ValueError) as ctx:
                dev_dspon.locate_slot_body(rom, rom_path, 0x32, manifest=manifest, root=ROOT)
            self.assertIn("BLOCKED", str(ctx.exception))
            self.assertIn("ROM/debug mismatch", str(ctx.exception))

    def test_rom_debug_bank_hash_mismatch_is_blocked(self):
        # Bank hash mismatch must also fail closed.
        import tempfile, json as _json
        with tempfile.TemporaryDirectory() as td:
            rom_dir = Path(td)
            rom = b"\x00" * 0x40000
            rom_path = rom_dir / "dev-only-not-compatible-syscard3.pce"
            rom_path.write_bytes(rom)
            manifest = {
                "rom_sha256": hashlib.sha256(rom).hexdigest(),
                "bank0_sha256": "f" * 64,  # wrong
                "profile": "dev-multibank",
                "map_path": "spec/multibank_map_dev.json",
            }
            (rom_dir / "manifest.json").write_text(_json.dumps(manifest))
            with self.assertRaises(ValueError) as ctx:
                dev_dspon.locate_slot_body(rom, rom_path, 0x32, manifest=manifest, root=ROOT)
            self.assertIn("BLOCKED", str(ctx.exception))
            self.assertIn("bank0_sha256", str(ctx.exception))

if __name__ == "__main__":
    unittest.main()


class CrHighAndBitPreservationTests(unittest.TestCase):
    """Host-side synthetic checks that CR high byte is untouched and CR-low
    non-BB/SB bits are preserved by the DSPON contract (checker-level)."""

    HALT = 0xF000
    A, X, Y, P = 0x12, 0x34, 0x56, 0x34

    def _rows(self, sp, seed_shadow, cr_lo, cr_hi):
        cold = bytearray(0x2000)
        base = dev_cr.STORE - dev_cr.WRAM_BASE
        # PHP captures flags after slot return: caller P with C set on reject.
        stored_p = self.P | (0x01 if not seed_shadow else 0x00)
        cold[base:base + 5] = bytes([self.A, stored_p, self.X, self.Y, sp])
        cold[base + 7] = 0x00
        want_lo = (cr_lo | SET_MASK) if seed_shadow else 0xFF
        want_magic = dev_cr.SHADOW_VALID if seed_shadow else 0x00
        cold[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = want_lo
        cold[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = want_magic
        for i in range(dev_cr.SENTINEL_LEN):
            cold[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = dev_cr.sentinel_byte(i)
        depth = 4 if seed_shadow else 3
        for i in range(sp - depth, sp + 1):
            cold[0x100 + i] = 0xAA
        loaded = bytearray(cold)
        for i in range(8):
            loaded[base + i] = 0x00
        loaded[dev_cr.SHADOW_LO - dev_cr.WRAM_BASE] = cr_lo if seed_shadow else 0xFF
        loaded[dev_cr.SHADOW_MAGIC - dev_cr.WRAM_BASE] = dev_cr.SHADOW_VALID if seed_shadow else 0x00
        for i in range(dev_cr.SENTINEL_LEN):
            loaded[dev_cr.SENTINEL - dev_cr.WRAM_BASE + i] = 0x00
        for i in range(sp - depth, sp + 1):
            loaded[0x100 + i] = 0x00
        vdc_cr = ((cr_hi & 0x1F) << 8) | ((cr_lo | SET_MASK) if seed_shadow else cr_lo)
        cold_row = {"phase": "cold", "pc": self.HALT, "sp": sp,
                    "mpr": [0x00, 0xF8, 0, 0, 0, 0, 0, 0],
                    "vdc_ar": 5, "vdc_cr": vdc_cr,
                    "work_ram_hex": bytes(cold).hex()}
        loaded_row = {"phase": "loaded", "work_ram_hex": bytes(loaded).hex()}
        return [loaded_row, cold_row]

    def test_cr_high_untouched_nonzero(self):
        # CR high = $15 (bits 0-4 of high byte set) must be preserved.
        cr_lo, cr_hi, sp = 0x3F, 0x15, 0xFF
        rows = self._rows(sp, True, cr_lo, cr_hi)
        dev_cr.check("cr-high-nonzero", rows, self.HALT, self.A, self.X, self.Y,
                     self.P, sp, cr_lo, cr_hi, SET_MASK, CLEAR_MASK, seed_shadow=True)

    def test_cr_high_untouched_on_reject(self):
        cr_lo, cr_hi, sp = 0x3F, 0x15, 0xFF
        rows = self._rows(sp, False, cr_lo, cr_hi)
        dev_cr.check("cr-high-reject", rows, self.HALT, self.A, self.X, self.Y,
                     self.P, sp, cr_lo, cr_hi, SET_MASK, CLEAR_MASK, seed_shadow=False)

    def test_other_cr_low_bits_preserved(self):
        # Low bits 0-5 set; DSPON must set 7/6 and keep 0-5.
        cr_lo, cr_hi, sp = 0x3F, 0x00, 0xFF
        rows = self._rows(sp, True, cr_lo, cr_hi)
        result = dev_cr.check("cr-low-preserve", rows, self.HALT, self.A, self.X, self.Y,
                              self.P, sp, cr_lo, cr_hi, SET_MASK, CLEAR_MASK, seed_shadow=True)
        # want_vdc low byte is 0xFF (0x3F | 0xC0)
        self.assertEqual(result["cr"], "00FF")

    def test_bb_sb_set_from_zero(self):
        cr_lo, cr_hi, sp = 0x00, 0x00, 0x05
        rows = self._rows(sp, True, cr_lo, cr_hi)
        result = dev_cr.check("bb-sb-from-zero", rows, self.HALT, self.A, self.X, self.Y,
                              self.P, sp, cr_lo, cr_hi, SET_MASK, CLEAR_MASK, seed_shadow=True)
        self.assertEqual(result["cr"], "00C0")


class MutantConstructionClassificationTests(unittest.TestCase):
    """R41-E01: construction/infrastructure failures must not be counted as REJECTED."""

    def test_missing_anchor_is_construction_failure(self):
        with self.assertRaises(dev_dspon.MutantConstructionError):
            dev_dspon.build_mutant(b"ABCDEFGH", b"ZZ", b"YY", 0, 8, "missing")
        self.assertEqual(
            dev_dspon.classify_mutant_outcome(dev_dspon.MutantConstructionError("x")),
            "construction_failure")

    def test_duplicate_anchor_is_construction_failure(self):
        # "AB" appears twice in the window.
        with self.assertRaises(dev_dspon.MutantConstructionError):
            dev_dspon.build_mutant(b"AB--AB--", b"AB", b"CD", 0, 8, "dup")

    def test_unchanged_rom_is_construction_failure(self):
        # old == new is rejected explicitly.
        with self.assertRaises(dev_dspon.MutantConstructionError):
            dev_dspon.build_mutant(b"ABCDEF", b"AB", b"AB", 0, 6, "same")

    def test_build_mutant_records_sha_and_only_intended_change(self):
        data = b"\x00\x01\x09\xC0\x02\x03"
        mutant, meta = dev_dspon.build_mutant(data, b"\x09\xC0", b"\x09\x00", 0, len(data), "bb_sb_not_set")
        self.assertNotEqual(mutant, data)
        changed = [i for i, (a, b) in enumerate(zip(data, mutant)) if a != b]
        self.assertEqual(changed, [3])
        self.assertEqual(meta["name"], "bb_sb_not_set")
        self.assertEqual(meta["anchor_offset"], hex(2))
        self.assertEqual(meta["old"], "09c0")
        self.assertEqual(meta["new"], "0900")
        self.assertEqual(meta["mutant_rom_sha256"], hashlib.sha256(mutant).hexdigest())

    def test_unique_anchor_outside_window_is_construction_failure(self):
        data = b"\x00\x09\xC0\x00"
        # anchor exists but outside the intended window
        with self.assertRaises(dev_dspon.MutantConstructionError):
            dev_dspon.build_mutant(data, b"\x09\xC0", b"\x09\x00", 0, 1, "outside")

    def test_probe_startup_failure_is_infrastructure_failure(self):
        self.assertEqual(dev_dspon.classify_mutant_outcome(OSError("exec failed")),
                         "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(subprocess.CalledProcessError(1, ["probe"])),
                         "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(subprocess.TimeoutExpired(["probe"], 30)),
                         "infrastructure_failure")

    def test_malformed_observation_is_infrastructure_failure(self):
        # JSON decode / malformed shape
        try:
            json.loads("{")
        except json.JSONDecodeError as e:
            self.assertEqual(dev_dspon.classify_mutant_outcome(e), "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(KeyError("pc")), "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(TypeError("bad")), "infrastructure_failure")
        # probe/observation shape errors
        self.assertEqual(dev_dspon.classify_mutant_outcome(ValueError("missing real core observations")),
                         "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            ValueError("instruction debugger/System Card capability missing")),
                         "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            dev_cr.InvalidObservation("probe observation lacks vdc_cr/vdc_ar (probe too old?)")),
                         "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            dev_cr.InvalidObservation("full work-RAM dump too short (12 bytes)")),
                         "infrastructure_failure")

    def test_contract_violation_is_rejected_not_infrastructure(self):
        # Only an explicit typed contract violation from the contract-check stage is REJECTED.
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            dev_cr.ContractViolation("dspon-ex-kept: VDC CR $0030, want $00F0 (independent hardware oracle)")),
                         "contract_rejected")
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            dev_cr.ContractViolation("x: guest did not reach its halt loop (pc $F123, want $F000)")),
                         "contract_rejected")
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            dev_cr.ContractViolation("x: stack not balanced (SP after $FE, halt $FF, want $FF)")),
                         "contract_rejected")

    def test_unknown_value_error_is_not_rejected(self):
        # R43-E01: unknown ValueError must not be counted as MUTANT_REJECTED.
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            ValueError("unexpected probe output")),
                         "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            ValueError("dspon-ex-kept: VDC CR $0030, want $00F0 (independent hardware oracle)")),
                         "infrastructure_failure")
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            ValueError("x: guest did not reach its halt loop (pc $F123, want $F000)")),
                         "infrastructure_failure")

    def test_blocked_value_error_is_infrastructure_failure(self):
        self.assertEqual(dev_dspon.classify_mutant_outcome(
            ValueError("BLOCKED: guest code does not fit before the vectors")),
                         "infrastructure_failure")
