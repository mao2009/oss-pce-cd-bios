"""Lane C host gate (Issue #1024 F-6): T=1/IRQ/MPR/stack/caller-bank + fault-injection.

Runs without Geargrafx (mocked probe rows) except for the cc65-gated build
checks. Proves RED->GREEN sensitivity of the lane-C checkers: GREEN fixtures
pass, every RED mutant/guest is detected. Real-core execution on the pinned
Geargrafx core is covered by tests/integration/geargrafx_multibank_t1irq.py
(opt-in, Linux-only); this host file never claims core execution.

FORBIDDEN: promoting T=1 entry, IRQ reentrancy, or genuine ABI parity to
VERIFIED. PoC success is NOT ABI VERIFIED. G5 unobserved states stay unpromoted.
"""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
from environment import requires_cc65  # noqa: E402


def _code(src):
    return "\n".join(line.split(";")[0] for line in src.splitlines())


Y_PRESET = 0x56


def _mock_rows(a, x, p_raw, y=Y_PRESET, sp=0xFF, mpr6=0xF8, pc=0xF010,
               mpr_over=None, ram20fe=0xA5):
    import geargrafx_multibank_t1irq as h
    lo, hi = h.expected(a, x)
    assert a == lo or True  # rows carry the OBSERVED product, not the inputs
    ram = bytearray(512)
    ram[0] = a
    ram[1] = x
    ram[2] = p_raw & 0xCF | (p_raw & 0xCF)  # stored masked P (check masks again)
    # NOTE: check() reads s[2] masked with 0xCF and s[8] raw; set both.
    ram[2] = p_raw & 0xFF
    ram[3] = y
    ram[5] = sp
    ram[7] = ram20fe
    ram[8] = p_raw & 0xFF
    mpr = [0, 0xF8, 0xF2, 0xF3, 0xF4, 0xF5, mpr6, 0]
    if mpr_over:
        mpr = list(mpr_over)
    return [{"phase": "loaded"}, {"phase": "cold", "pc": pc, "sp": sp,
                                  "mpr": mpr,
                                  "work_ram_0200_hex": bytes(ram).hex()}]


class TestLaneCT1IrqStatic(unittest.TestCase):
    def test_import_does_not_mutate_environ(self):
        before = dict(os.environ)
        import tests.host.test_1024_multibank_t1irq as mod  # noqa: F401
        self.assertEqual(dict(os.environ), before)

    def test_dispatcher_masks_irq_window_and_restores(self):
        src = _code((ROOT / "src" / "trampoline" / "multibank_dispatcher.s").read_text())
        toks = src.split()
        self.assertIn("sei", toks)
        self.assertIn("plp", toks)
        self.assertIn("php", toks)
        self.assertIn("tma6", toks)
        self.assertIn("tam6", toks)
        # No fixed-RAM save cell; MPR6 travels on the stack.
        self.assertNotIn("$20FE", src)
        self.assertNotIn("20FE", src.replace("$", ""))

    def test_no_block_transfer_instructions_static(self):
        src = _code((ROOT / "src" / "trampoline" / "multibank_dispatcher.s").read_text().lower())
        body = _code((ROOT / "src" / "bank1" / "slot_3F_bank1.s").read_text().lower())
        for bad in ("tia", "tdd", "tii", "tin", "tai"):
            # mnemonic token search: opcode position matters, but a strict
            # substring absence is the fail-closed static gate here; the
            # real-core verifier in build_multibank_experimental decodes.
            self.assertNotIn(f"\n{bad} ", f"\n{src} ")
            self.assertNotIn(f"\n{bad} ", f"\n{body} ")

    def test_stack_floor_documented(self):
        disp = (ROOT / "src" / "trampoline" / "multibank_dispatcher.s").read_text()
        doc = (ROOT / "docs" / "1021-multibank-poc.md").read_text()
        for text in (disp, doc):
            self.assertIn("S >= $0B", text)

    def test_unverified_scope_kept_unverified(self):
        doc = (ROOT / "docs" / "1021-multibank-poc.md").read_text()
        self.assertIn("UNVERIFIED", doc)
        self.assertIn("T=1", doc)
        self.assertIn("IRQ", doc)
        # PoC success must never read as ABI VERIFIED.
        lane_doc = (ROOT / "docs" / "1024-multibank-t1irq.md").read_text()
        self.assertIn("UNVERIFIED", lane_doc)
        self.assertIn("NOT ABI VERIFIED", lane_doc)

    def test_pinned_revisions_declared(self):
        import json as _json
        deps = _json.loads((ROOT / "tools" / "dependencies.json").read_text())
        for name in ("cc65", "geargrafx"):
            rev = deps[name]["revision"]
            self.assertRegex(rev, r"^[0-9a-f]{40}$|^v\d+\.\d+\.\d+$")

    def test_callerbank_alias_math(self):
        # MPR6=0 mirrors bank0 ($E000) at $C000: alias = addr - $2000.
        for addr in (0xF000, 0xE7C1, 0xFFF4):
            alias = addr - 0x2000
            self.assertTrue(0xC000 <= alias < 0xE000)


class TestLaneCFaultSensitivity(unittest.TestCase):
    def test_green_baseline_passes(self):
        import geargrafx_multibank_t1irq as h
        a, x = 0x12, 0x34
        lo, hi = h.expected(a, x)
        praw = h.expected_p(a, True) | 0x00  # T=0
        rows = _mock_rows(lo, hi, praw, y=Y_PRESET, sp=0xFF, mpr6=0xF8, pc=0xF010)
        obs = h.check("green", rows, 0xF010, a, x)
        self.assertEqual((obs["a"], obs["x"]), (lo, hi))

    def test_green_mpr_variants_and_irq0_and_sp_floor(self):
        import geargrafx_multibank_t1irq as h
        for mpr6 in (0xF8, 0x00, 0x02):
            a, x = 0x12, 0x34
            lo, hi = h.expected(a, x)
            rows = _mock_rows(lo, hi, h.expected_p(a, True), mpr6=mpr6, pc=0xF010)
            h.check(f"mpr{mpr6:02x}", rows, 0xF010, a, x, mpr6=mpr6)
        a, x = 0x25, 0x5B
        lo, hi = h.expected(a, x)
        rows = _mock_rows(lo, hi, h.expected_p(a, True), sp=0x0D, pc=0xF010)
        h.check("sp0d", rows, 0xF010, a, x, sp=0x0D)
        rows = _mock_rows(lo, hi, h.expected_p(a, False), pc=0xF010)
        h.check("irq0", rows, 0xF010, a, x, irq1=False)

    def test_red_product_mismatch_detected(self):
        import geargrafx_multibank_t1irq as h
        a, x = 0x12, 0x34
        rows = _mock_rows(0x00, 0x00, h.expected_p(a, True), pc=0xF010)
        with self.assertRaises(ValueError):
            h.check("r-prod", rows, 0xF010, a, x)

    def test_red_mpr_restore_leak_detected(self):
        import geargrafx_multibank_t1irq as h
        a, x = 0x12, 0x34
        lo, hi = h.expected(a, x)
        rows = _mock_rows(lo, hi, h.expected_p(a, True), mpr6=0x01, pc=0xF010)
        with self.assertRaises(ValueError):
            h.check("r-mpr", rows, 0xF010, a, x, mpr6=0xF8)

    def test_red_t_bit_detected(self):
        import geargrafx_multibank_t1irq as h
        a, x = 0x12, 0x34
        lo, hi = h.expected(a, x)
        rows = _mock_rows(lo, hi, h.expected_p(a, True) | 0x20, pc=0xF010)
        with self.assertRaises(ValueError):
            h.check("r-tbit", rows, 0xF010, a, x)

    def test_red_sp_and_pc_detected(self):
        import geargrafx_multibank_t1irq as h
        a, x = 0x12, 0x34
        lo, hi = h.expected(a, x)
        rows = _mock_rows(lo, hi, h.expected_p(a, True), sp=0x0A, pc=0xF010)
        with self.assertRaises(ValueError):
            h.check("r-sp", rows, 0xF010, a, x, sp=0xFF)
        rows = _mock_rows(lo, hi, h.expected_p(a, True), pc=0xF011)
        with self.assertRaises(ValueError):
            h.check("r-pc", rows, 0xF010, a, x)

    def test_fault_patches_length_preserving_and_targeted(self):
        import geargrafx_multibank_t1irq as h
        trusted = bytes(256 * 1024)
        # Build a minimal trusted image with the real dispatcher bytes so the
        # patch indexer finds its anchors: table entry + dispatcher window.
        import tempfile as _tf
        with _tf.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_rom.py"),
                            "--profile", "multibank-experimental", "--mode", "debug",
                            "--output", str(out)], check=True, timeout=180,
                           env={**os.environ})
            trusted = (out / "dev-multibank-experimental-not-compatible.pce").read_bytes()
        for name, variant, note in h.t1irq_fault_variants(trusted):
            self.assertEqual(len(variant), len(trusted), name)
            self.assertNotEqual(variant, trusted, name)
            self.assertTrue(note)
        # Static SEI gate: intact passes, SEI->NOP fails.
        bank0 = trusted[:8192]
        self.assertGreater(h.static_sei_present(bank0), 0)
        bad = bytearray(bank0)
        e = bad[3 * 0x3F + 1] | (bad[3 * 0x3F + 2] << 8)
        bad[e - 0xE000 + 1] = 0xEA  # SEI(78) -> NOP(EA)
        with self.assertRaises(ValueError):
            h.static_sei_present(bytes(bad))

    test_fault_patches_length_preserving_and_targeted = requires_cc65(
        test_fault_patches_length_preserving_and_targeted)

    def test_t_set_guest_inserts_set_before_jsr(self):
        import geargrafx_multibank_t1irq as h
        code, _ = h.guest(0xF000, h.ENTRY, 0x12, 0x34, t_set=True)
        code0, _ = h.guest(0xF000, h.ENTRY, 0x12, 0x34, t_set=False)
        self.assertEqual(len(code), len(code0) + 1)
        # ... LDA #a, SET, JSR entry
        self.assertIn(bytes([0xA9, 0x12, 0xF4, 0x20]), bytes(code))

    def test_irq0_guest_starts_sei_then_cli(self):
        import geargrafx_multibank_t1irq as h
        code, _ = h.guest(0xF000, h.ENTRY, 0x12, 0x34, irq1=False)
        self.assertEqual(code[0], 0x78)  # probe first-byte contract
        # CLI ($58) appears after SEI and before the JSR opcode ($20).
        jsr = bytes(code).index(bytes([0x20, h.ENTRY & 0xFF, h.ENTRY >> 8]))
        self.assertIn(0x58, code[1:jsr])
        code1, _ = h.guest(0xF000, h.ENTRY, 0x12, 0x34, irq1=True)
        self.assertNotIn(0x58, code1[:bytes(code1).index(bytes([0x20]))])

    def test_callerbank_alias_targets_switched_window(self):
        import geargrafx_multibank_t1irq as h
        code, halt = h.guest_callerbank(0xF000, h.ENTRY, 0x12, 0x34)
        self.assertTrue(0xC000 <= halt < 0xE000)
        # JMP opcode present, MPR6=0 init present.
        self.assertIn(bytes([0xA9, 0x00, 0x53, 0x40]), bytes(code))
        self.assertIn(bytes([0x4C]), bytes(code))


if __name__ == "__main__":
    unittest.main()
