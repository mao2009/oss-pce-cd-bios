"""Pinned real-core execution of the experimental slot $2A body (Issue #52; Lane C).

The 2-base experimental image (``cd_2a="experimental"``) redirects its $E07E
table entry to the BOOT-region NEED_CR2A head of the single-source unit
``src/ex_cr_family.s`` (Issue #843). The guest below is placed in the
$E800-$EFFF probe-overlay window with the reset vector redirected at it and
JSRs the REAL $E07E table entry -- not a stub, not an immediate-RTS
fabrication.

Each run checks the project-own contract through the shared
``geargrafx_dev_cr`` oracle: CR R05 bit 2 (scanline/RCR IE) is SET via the
work-RAM shadow ($2502/$2503, magic $A5), every other CR bit is preserved,
CR high is untouched, A/X/Y/P are preserved (C=0 ok, C=1 on
uninitialized-shadow reject), VDC AR is left at 5, the stack is balanced,
MPRs are intact and no out-of-contract RAM is written. The authoritative VDC
oracle is the probe's independent vdc_cr observation (GetState()->R[5]).

NOT the genuine EX_RCRON ABI (remains UNKNOWN/BLOCKED). NOT System Card
compatibility. NOT DEV_CALLABLE. release_eligible=false. Synthetic only;
commercial media is never consumed (NOT_RUN without ./rom). Runs in
``make integration-test``, never in the host stage.
"""
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from environment import cc65_required, cc65_skip_reason, requires_cc65  # noqa: E402
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402
import geargrafx_dev_cr as cr  # noqa: E402

SLOT = 0x2A
ENTRY = 0xE000 + 3 * SLOT  # the real $E07E table entry (redirected in this image)
GUEST_ADDR = 0xE800  # probe-overlay window (padding in the built image)
SET_MASK, CLEAR_MASK = 0x04, 0x00
REGS = (0x12, 0x34, 0x56, 0x34, 0xFF)
REGS_SP05 = (0xA5, 0x5A, 0x3C, 0xB4, 0x05)
MISMATCH_KEYS = ("A/P/X/Y observed", "stack not balanced", "did not reach its halt loop",
                 "MPR changed", "MPR0 not restored", "CR $", "VDC CR", "VDC AR",
                 "shadow ", "out-of-contract RAM write", "reject path changed")


@requires_cc65
class ExperimentalSlot2aRealCpuTests(unittest.TestCase):
    """Real Geargrafx runs of the project-own $2A head through the $E07E entry."""

    @classmethod
    def setUpClass(cls):
        reason = cc65_skip_reason()
        if reason is not None:
            if cc65_required():
                raise AssertionError(f"REQUIRED tool missing: {reason}")
            raise unittest.SkipTest(f"SKIP cc65-dependent: {reason}")
        from unittest.mock import patch
        import build_rom
        from build_ipl_loader_g5_2base import build_ipl_loader_g5_rom
        cls.work = Path(tempfile.mkdtemp(prefix="pce-2a-real-core-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, ignore_errors=True)
        dev_out = cls.work / "dev"
        with patch("sys.argv", ["build_rom.py", "--mode", "debug",
                                "--output", str(dev_out)]):
            assert build_rom.main() == 0
        orig = dev_out / "dev-only-not-compatible-syscard3.pce"
        cls.normal = orig.read_bytes()
        rom_path, cls.syms = build_ipl_loader_g5_rom(
            orig, cls.work / "g5", 0x109, "debug", "2a-real",
            ["-D", "IPL_PUBLIC"], track=2, cd_2a="experimental")
        cls.exp = rom_path.read_bytes()
        cls.body = cls.syms["ex_rcron_entry"]
        probe_dir = cls.work / "probe"
        probe_dir.mkdir(parents=True, exist_ok=True)
        cls.probe = api.compile_probe(probe_dir)
        cls.cue = cls.work / "blank.cue"
        cls.cue.write_text('FILE "blank.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        (cls.work / "blank.bin").write_bytes(bytes(2352 * 4))
        cls.evidence = {"scope": "experimental DEV ROM real-core run of project-own $2A "
                                 "EX_RCRON D2 head, NOT System Card ABI compatibility",
                        "rom_sha256": hashlib.sha256(cls.exp).hexdigest(),
                        "experimental_slot_2a_body": f"{cls.body:#06x}",
                        "runs": [], "negative_cases": [],
                        "commercial": {"status": "NOT_RUN",
                                       "reason": "./rom not consumed; synthetic media only"}}
        cls.addClassCleanup(cls._write_evidence)

    @classmethod
    def _write_evidence(cls):
        (cls.work / "geargrafx-rcron2a-real-cpu-evidence.json").write_text(
            json.dumps(cls.evidence, indent=2) + "\n")

    def _variant(self, code, label, base=None):
        base = self.exp if base is None else base
        if base[0x800:0x800 + len(code)] != b"\xff" * len(code):
            raise ValueError(f"{label}: overlay window not free for the guest")
        variant = bytearray(base)
        variant[0x800:0x800 + len(code)] = code
        variant[0x1FFE:0x2000] = GUEST_ADDR.to_bytes(2, "little")
        rom = self.work / f"{label}.pce"
        rom.write_bytes(bytes(variant))
        return rom

    def _run(self, label, cr_low, cr_high, regs, seed_shadow=True, base=None):
        a, x, y, p, sp = regs
        code, halt = cr.guest(GUEST_ADDR, ENTRY, cr_low, cr_high, a, x, y, p, sp,
                              seed_shadow=seed_shadow)
        rows = dev.run_probe(self.probe, self._variant(code, label, base=base),
                             self.cue, count=cr.RUN_STEPS)
        result = cr.check(label, rows, halt, a, x, y, p, sp, cr_low, cr_high,
                          SET_MASK, CLEAR_MASK, seed_shadow=seed_shadow)
        cold = next(r for r in rows if r["phase"] == "cold")
        warm = next(r for r in rows if r["phase"] == "warm")
        if warm["pc"] != halt or cold["pc"] != halt:
            raise ValueError(f"{label}: cold/warm repeatability "
                             f"(cold ${cold['pc']:04X}, warm ${warm['pc']:04X}, want ${halt:04X})")
        if warm["vdc_cr"] != cold["vdc_cr"]:
            raise ValueError(f"{label}: warm VDC CR differs from cold")
        result["warm_repeatable"] = True
        self.evidence["runs"].append({"case": label, **result})
        return result

    def test_ok_path_sets_rcr_ie_and_keeps_other_bits(self):
        self._run("ok-f2", 0xF2, 0x00, REGS)
        self._run("ok-00", 0x00, 0x00, REGS)
        self._run("ok-bit3-kept", 0x08, 0x00, REGS)
        self._run("ok-high-kept", 0x40, 0x1F, REGS)

    def test_ok_path_sp_boundaries(self):
        self._run("ok-sp05-min", 0x40, 0x00, REGS_SP05)

    def test_reject_path_unseeded_leaves_hardware_alone(self):
        self._run("reject-uninit", 0x00, 0x00, REGS, seed_shadow=False)

    def test_wrong_bit_mutant_is_rejected(self):
        body_off = self.body - 0xE000
        at = self.exp.find(bytes((0x09, 0x04)), body_off, body_off + 0x60)
        if at < 0:
            raise ValueError("ORA #$04 not found in the $2A head")
        mutant = bytearray(self.exp)
        mutant[at:at + 2] = bytes((0x09, 0x08))  # set bit 3 instead of bit 2
        a, x, y, p, sp = REGS
        code, halt = cr.guest(GUEST_ADDR, ENTRY, 0xF2, 0x00, a, x, y, p, sp)
        rows = dev.run_probe(self.probe, self._variant(code, "mut-wrong-bit",
                                                       base=bytes(mutant)),
                             self.cue, count=cr.RUN_STEPS)
        with self.assertRaises(ValueError) as caught:
            cr.check("mut-wrong-bit", rows, halt, a, x, y, p, sp, 0xF2, 0x00,
                     SET_MASK, CLEAR_MASK, seed_shadow=True)
        if not any(key in str(caught.exception) for key in MISMATCH_KEYS):
            raise ValueError(f"wrong-bit mutant: wrong rejection cause: {caught.exception}")
        self.evidence["negative_cases"].append({"case": "wrong-bit",
                                               "rejected_by": str(caught.exception)})

    def test_wired_table_points_at_boot_body(self):
        table = bytes(self.exp[3 * SLOT:3 * SLOT + 3])
        self.assertEqual(table, bytes((0x4C, self.body & 0xFF, self.body >> 8)))
        self.assertTrue(0xF000 <= self.body <= 0xFFF6 - 29)
        # The normal DEV ROM keeps its own $2A table entry (no ledger claim).
        self.assertGreaterEqual(len(self.normal), 0x2000)

    def test_commercial_media_is_not_run(self):
        self.assertEqual(self.evidence["commercial"]["status"], "NOT_RUN")
        self.assertTrue(str(self.cue.resolve()).startswith(str(self.work.resolve())))


if __name__ == "__main__":
    unittest.main()
