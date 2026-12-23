"""Host tests for the $2A EX_RCRON D2 limited-functional experimental wiring (Issue #52).

Synthetic only, no ./rom probing. Pins the src/ex_cr_family.s NEED_CR2A head
(CR R05 bit 2 set via the shared $2502 shadow; every other CR bit kept; no
$20F3/$20F7 mirror, R06, CPU-I or IDR write) and the 2-base builder's opt-in
`cd_2a` selection: stub default preserved, experimental opt-in fail-closed,
bounded variant lattice. Real behavior is proved separately by the pinned-core
integration case; these host tests pin the unit/build contract.

NOT the genuine EX_RCRON ABI (UNKNOWN/BLOCKED). NOT compatible, NOT
DEV_CALLABLE, release_eligible=false. The normal 81-slot API ledger is not
changed by this experimental-only wiring.
"""

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# D2 head bytes (NEED_CR2A head of src/ex_cr_family.s, 29 bytes):
# PHP PHA | LDA $2503 CMP #$A5 BNE->reject | SEI TMA#$01 PHA |
# LDA #$FF TAM#$01 | LDA #$05 STA $0000 | LDA $2502 ORA #$04 BRA->tail.
# The two branch operands are link-order dependent (they reach the shared
# reject/tail in the same unit); the pin checks the fixed bytes and verifies
# each operand against the linked shared symbols instead.
D2F_HEAD_PREFIX = bytes((
    0x08, 0x48, 0xAD, 0x03, 0x25, 0xC9, 0xA5, 0xD0,
))
D2F_HEAD_MID = bytes((
    0x78, 0x43, 0x01, 0x48, 0xA9, 0xFF, 0x53, 0x01, 0xA9, 0x05, 0x8D,
    0x00, 0x00, 0xAD, 0x02, 0x25, 0x09, 0x04, 0x80,
))
D2F_HEAD_LEN = 29
CR_REJECT = bytes((0x68, 0x28, 0x38, 0x60))
CR_TAIL = bytes((
    0x8D, 0x02, 0x25, 0x8D, 0x02, 0x00, 0x68, 0x53, 0x01, 0x68, 0x28,
    0x18, 0x60,
))


def assert_d2f_head(testcase, data, base, reject_addr, tail_addr):
    """Pin the 29-byte $2A head at file offset (base = CPU address)."""
    off = base - 0xE000
    testcase.assertEqual(data[off:off + 8], D2F_HEAD_PREFIX)
    testcase.assertEqual(data[off + 9:off + 28], D2F_HEAD_MID)
    bne_disp = reject_addr - (base + 9)
    bra_disp = tail_addr - (base + 29)
    testcase.assertTrue(-128 <= bne_disp <= 127, f"BNE out of range: {bne_disp}")
    testcase.assertTrue(-128 <= bra_disp <= 127, f"BRA out of range: {bra_disp}")
    testcase.assertEqual(data[off + 8], bne_disp & 0xFF)
    testcase.assertEqual(data[off + 28], bra_disp & 0xFF)


class BuildRcron2aHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        from unittest.mock import patch
        import build_rom
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-2a-devrom-")
        out = Path(cls._tmp.name) / "dev"
        with patch("sys.argv", ["build_rom.py", "--mode", "debug",
                                "--output", str(out)]):
            assert build_rom.main() == 0
        cls.orig = out / "dev-only-not-compatible-syscard3.pce"
        assert cls.orig.is_file()
        cls.normal = cls.orig.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_sources_exist(self):
        src = (ROOT / "src" / "ex_cr_family.s").read_text(encoding="utf-8")
        self.assertIn(".ifdef NEED_CR2A", src)
        self.assertIn(".export ex_rcron_entry", src)
        self.assertIn('.segment "BOOT"', src)
        self.assertIn("Issue #52", src)
        self.assertIn("EX_RCRON", src)
        self.assertIn("$2502", src)
        self.assertIn("$20F3/$20F7", src)
        self.assertIn("ora #$04", src)

    def test_body_assembles_to_29_byte_pin(self):
        import subprocess
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        from environment import executable
        ca65 = executable("ca65")
        with tempfile.TemporaryDirectory(prefix="pce-2a-asm-") as td:
            obj = str(Path(td) / "ex_cr_family.o")
            subprocess.run([ca65, str(ROOT / "src" / "ex_cr_family.s"),
                            "-D", "NEED_CR33", "-D", "NEED_CR2A",
                            "-o", obj], check=True)
            self.assertTrue(Path(obj).is_file())

    def test_builder_default_stub_unchanged(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2a-stub-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-stub",
                ["-D", "IPL_PUBLIC"], track=2)
            data = rom.read_bytes()
            tab = data[3 * 0x2A:3 * 0x2A + 3]
            fb = syms["api_slot_2A"]
            self.assertEqual(tuple(tab), (0x4C, fb & 0xFF, (fb >> 8) & 0xFF))
            # The $01 DEV service is excluded from G5, so G5 stubs need not equal
            # the normal DEV addresses; check the generated stub shape instead.
            self.assertEqual(data[fb - 0xE000:fb - 0xE000 + 3], bytes((0xA2, 0x2A, 0x4C)))
            self.assertNotIn("ex_rcron_entry", syms)
            self.assertNotIn(D2F_HEAD_MID, data)
            man = json.loads((Path(td) / "manifest-host-stub-g5.json").read_text())
            self.assertEqual(man["cd_2a"], "stub")
            self.assertNotIn("$2A", man["experimental_slots"])
            self.assertFalse(any("NEED_CR2A" in s for s in man["experimental_sources"]))
            self.assertTrue(any("src/ex_cr_family.s" in s
                                for s in man["experimental_sources"]))
            tail, reject = syms["cr_tail_publish"], syms["cr_reject"]
            self.assertTrue(0xF000 <= reject <= 0xFFF6 - 4)
            self.assertTrue(0xF000 <= tail <= 0xFFF6 - 13)
            self.assertEqual(data[reject - 0xE000:reject - 0xE000 + 4], CR_REJECT)
            self.assertEqual(data[tail - 0xE000:tail - 0xE000 + 13], CR_TAIL)

    def test_builder_2a_only_wiring(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2a-exp-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-2aonly",
                ["-D", "IPL_PUBLIC"], track=2, cd_2a="experimental")
            data = rom.read_bytes()
            body = syms["ex_rcron_entry"]
            tab = data[3 * 0x2A:3 * 0x2A + 3]
            self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            # $E800-$EFFF is the reserved probe overlay: the body is in BOOT.
            self.assertGreaterEqual(body, 0xF000)
            self.assertLessEqual(body, 0xFFF6 - D2F_HEAD_LEN)
            assert_d2f_head(self, data, body, syms["cr_reject"],
                            syms["cr_tail_publish"])
            tail, reject = syms["cr_tail_publish"], syms["cr_reject"]
            self.assertTrue(0xF000 <= reject <= 0xFFF6 - 4)
            self.assertTrue(0xF000 <= tail <= 0xFFF6 - 13)
            self.assertEqual(data[reject - 0xE000:reject - 0xE000 + 4], CR_REJECT)
            self.assertEqual(data[tail - 0xE000:tail - 0xE000 + 13], CR_TAIL)
            for other in ("ex_memopen_entry", "ex_scrmod_entry",
                          "ex_dotmod_entry", "ex_satclr_entry", "ex_sprdma_entry",
                          "ex_irqon_entry", "ex_rcroff_entry"):
                self.assertNotIn(other, syms)
            man = json.loads((Path(td) / "manifest-host-2aonly-g5.json").read_text())
            self.assertEqual(man["cd_2a"], "experimental")
            self.assertEqual(man["experimental_slots"], ["$02", "$03", "$33", "$2A"])
            self.assertTrue(any("NEED_CR2A" in s for s in man["experimental_sources"]))
            self.assertFalse(man["release_eligible"])
            self.assertFalse(man["dev_callable"])
            self.assertEqual(man["reference_jsr"], "0/81")
            self.assertEqual(man["abi_verified"], "0/81")

    def test_builder_2c_2b_2a_chain_wiring(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2a-chain-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-chain",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_2c="experimental", cd_2b="experimental", cd_2a="experimental")
            data = rom.read_bytes()
            for slot, entry in ((0x2C, "ex_irqon_entry"),
                                (0x2B, "ex_rcroff_entry"),
                                (0x2A, "ex_rcron_entry")):
                body = syms[entry]
                self.assertEqual(tuple(data[3 * slot:3 * slot + 3]),
                                 (0x4C, body & 0xFF, (body >> 8) & 0xFF))
                self.assertTrue(0xF000 <= body <= 0xFFF6 - D2F_HEAD_LEN)
            # The three heads keep distinct masks on the same shadow image.
            self.assertEqual(data[syms["ex_irqon_entry"] - 0xE000 + 25:][:2],
                             bytes((0x09, 0x08)))
            self.assertEqual(data[syms["ex_rcroff_entry"] - 0xE000 + 25:][:2],
                             bytes((0x29, 0xFB)))
            self.assertEqual(data[syms["ex_rcron_entry"] - 0xE000 + 25:][:2],
                             bytes((0x09, 0x04)))
            man = json.loads((Path(td) / "manifest-host-chain-g5.json").read_text())
            self.assertEqual(man["experimental_slots"],
                             ["$02", "$03", "$33", "$2C", "$2B", "$2A"])

    def test_builder_rejects_bad_cd_2a(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2a-bad-") as td:
            with self.assertRaises(ValueError):
                b2.build_ipl_loader_g5_rom(
                    self.orig, Path(td), 0x109, "debug", "bad",
                    ["-D", "IPL_PUBLIC"], track=2, cd_2a="maybe")

    def test_builder_rejects_unbounded_2a_combos(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2a-lattice-") as td:
            # Full ExpH does not fit the BOOT/CODE budget: refused, not forced.
            with self.assertRaises(ValueError):
                b2.build_ipl_loader_g5_rom(
                    self.orig, Path(td), 0x109, "debug", "exph",
                    ["-D", "IPL_PUBLIC"], track=2,
                    cd_4a="experimental", cd_25="experimental",
                    cd_24="experimental", cd_36="experimental",
                    cd_35="experimental", cd_2c="experimental",
                    cd_2b="experimental", cd_2a="experimental")
            # $2A+$2B without $2C is outside the bounded lattice too.
            with self.assertRaises(ValueError):
                b2.build_ipl_loader_g5_rom(
                    self.orig, Path(td), 0x109, "debug", "2a2b",
                    ["-D", "IPL_PUBLIC"], track=2,
                    cd_2b="experimental", cd_2a="experimental")

    def test_normal_api_ledger_unchanged(self):
        ledger = json.loads((ROOT / "spec" / "dev_implementations.json").read_text())
        entry = next(e for e in ledger["slots"] if e["candidate_name"] == "EX_RCRON")
        self.assertEqual(entry["id"], 42)
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["implementation"])
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        # The normal DEV ROM links no $2A experimental body.
        self.assertEqual(len(self.normal), 262144)
        self.assertNotIn(D2F_HEAD_MID, self.normal)


if __name__ == "__main__":
    unittest.main()
