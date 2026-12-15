"""R2 #1236: real-core verification of the normal-DEV DIRECT $34 EX_DMAMOD entry $E09C.

The direct path is the bank0 OVERRIDES body reached by the public $E09C JMP in the
normal DEV ROM: no multibank dispatcher, no MPR6 switch. A multibank-experimental
dispatcher success is NOT evidence for this path, so this test builds the normal
DEV ROM and reuses only the guest/observation helpers of
test_multibank_ex_dmamod_carry.py.

R1 (RED before the fix): the body executes CMP #$02 before PHP, so the saved flags
are the CMP result, not the caller's. On the normal path PLP then restores those
wrong flags (caller Z is lost); on the reject path no PLP runs at all (caller Z/N
are the CMP result). Expected after the fix: every caller flag except Carry is
preserved; Carry is the documented result (C=0 success, C=1 reject).

Pinned-core limitation: Geargrafx masks VDC DCR (R15) to 0x001F, so ST2 (high
byte) writes are not observable. Only the DCR low byte is evidence; the high
byte is asserted to stay 0 in the model, which is weaker than hardware proof.
"""
import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from environment import requires_cc65  # noqa: E402
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402
from test_multibank_ex_dmamod_carry import (  # noqa: E402
    CANARY_BASE, CANARY_BYTE, CANARY_LEN, DCR_MASK, DCR_SENTINEL,
    ENTRY, P_MASK_CONTRACT, _p_byte, build_guest,
)

EVIDENCE = ROOT / "build" / "debug" / "direct-ex-dmamod-carry"


class DirectExDmamodRealCore(unittest.TestCase):
    @classmethod
    @requires_cc65
    def setUpClass(cls):
        from build_rom import build
        cls.td = tempfile.TemporaryDirectory()
        td = Path(cls.td.name)
        cls.rom_path = build(td / "dev", "debug")
        cls.base = bytearray(cls.rom_path.read_bytes())
        cls.reset = int.from_bytes(cls.base[0x1FFE:0x2000], "little")
        cls.folder = td / "runs"
        cls.folder.mkdir()
        (cls.folder / "original.bin").write_bytes(bytes(2352 * 32))
        cls.cue = cls.folder / "original.cue"
        cls.cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        cls.probe = api.compile_probe(cls.folder)
        cls.rom_sha256 = hashlib.sha256(bytes(cls.base)).hexdigest()
        # Direct-path identity: the public $E09C table entry must JMP straight at the
        # bank0 OVERRIDES body, never at a multibank dispatcher.
        labels = dict((name, int(addr, 16)) for addr, name in
                      re.findall(r"^al ([0-9A-Fa-f]{6}) \.(\w+)$",
                                 (td / "dev" / "dev.lbl").read_text(), re.M))
        table = ENTRY - 0xE000
        assert cls.base[table] == 0x4C, "public entry is not a JMP"
        cls.entry_target = cls.base[table + 1] | cls.base[table + 2] << 8
        if cls.entry_target != labels["api_slot_34"]:
            raise AssertionError(f"$E09C -> ${cls.entry_target:04X} is not the direct "
                                 f"api_slot_34 body ${labels['api_slot_34']:04X} (dispatcher?)")
        cls.rows = []
        cls.vdc_baseline = None
        EVIDENCE.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def _run(self, name, **kw):
        code, halt = build_guest(self.reset, **kw)
        variant = bytearray(self.base)
        off = self.reset - 0xE000
        variant[off:off + len(code)] = code
        rom = self.folder / f"{name}.pce"
        rom.write_bytes(variant)
        rows = dev.run_probe(self.probe, rom.resolve(), self.cue)
        cold_rows = [r for r in rows if isinstance(r, dict) and r.get("phase") == "cold"]
        if len(cold_rows) != 1:
            raise ValueError(f"{name}: expected exactly 1 cold observation, got {len(cold_rows)}")
        rom_sha = hashlib.sha256(bytes(variant)).hexdigest()
        self.rows.append({"name": name, "base_rom_sha256": self.rom_sha256,
                          "variant_rom_sha256": rom_sha, "halt": halt,
                          "inputs": {k: v for k, v in kw.items()},
                          "observed": {k: cold_rows[0].get(k) for k in
                                       ("pc", "a", "x", "y", "p", "sp", "mpr", "vdc_ar",
                                        "vdc_dcr", "vdc_r0", "vdc_r1", "vdc_r6",
                                        "vdc_r17", "vdc_cr")},
                          "work_ram_0200_hex": cold_rows[0]["work_ram_0200_hex"]})
        (EVIDENCE / f"{name}.json").write_text(json.dumps(self.rows[-1], indent=2) + "\n")
        # I/O side-effect evidence: the probe exposes these VDC registers besides AR/DCR.
        # The API must not change any of them; the first run is the pristine baseline.
        vdc_now = tuple(cold_rows[0].get(k) for k in
                        ("vdc_r0", "vdc_r1", "vdc_r6", "vdc_r17", "vdc_cr"))
        if self.vdc_baseline is None:
            self.vdc_baseline = vdc_now
        self.assertEqual(vdc_now, self.vdc_baseline, f"{name}: unexpected VDC register write")
        return cold_rows[0], halt

    def _check_common(self, name, cold, halt, a, x, y, sp, p_intended, mpr0, mpr6,
                      success, depth):
        self.assertEqual(cold["pc"], halt, f"{name}: return PC")
        s = bytes.fromhex(cold["work_ram_0200_hex"])
        got_a, got_x, got_y, got_p, got_sp = s[0], s[1], s[2], s[3], s[4]
        got_mpr = [s[5], s[7], s[8], s[9], s[10], s[11], s[6], s[12]]
        got_2243 = s[13]
        self.assertEqual(s[14], p_intended & 0xFF, f"{name}: intended P construction")
        self.assertEqual(got_a, a & 0xFF, f"{name}: A preserved")
        self.assertEqual(got_x, x & 0xFF, f"{name}: X preserved")
        self.assertEqual(got_y, y & 0xFF, f"{name}: Y preserved")
        self.assertEqual(got_sp, sp & 0xFF, f"{name}: SP restored")
        exp_mprs = [mpr0 & 0xFF, 0xF8, 0xF2, 0xF3, 0xF4, 0xF5, mpr6 & 0xFF, 0x00]
        self.assertEqual(got_mpr, exp_mprs, f"{name}: MPRs restored")
        self.assertEqual(cold["mpr"], exp_mprs, f"{name}: live MPRs restored")
        canary = s[0x10:0x10 + CANARY_LEN]
        self.assertEqual(canary, bytes([CANARY_BYTE]) * CANARY_LEN, f"{name}: canary corrupted")
        # Caller P: every bit except B/T and Carry must survive.
        self.assertEqual(got_p & 0xCE, p_intended & 0xCE,
                         f"{name}: caller P not preserved (got {got_p:#04x}, intended {p_intended:#04x})")
        self.assertEqual(got_p & 0x01, 0 if success else 1, f"{name}: Carry result")
        # Stack: JSR (2) + at most 4 body pushes on success, none on reject.
        full = bytes.fromhex(cold["work_ram_hex"])
        # Full 8 KiB work-RAM diff against the zeroed reset state: only the guest's
        # result/canary/mirror cells and the documented stack footprint may change.
        allowed = set(range(0x2200, 0x220F)) | set(range(0x2210, 0x2240)) | {0x2243}
        allowed |= set(range(0x2100 + sp - depth, 0x2100 + sp + 1))
        for addr in range(0x2000, 0x4000):
            if addr in allowed:
                continue
            self.assertEqual(full[addr - 0x2000], 0x00,
                             f"{name}: unexpected work-RAM write at ${addr:04X}")
        return got_p, got_2243

    def _check_vdc(self, name, cold, expected_dcr, expected_ar):
        self.assertEqual(cold["vdc_ar"], expected_ar, f"{name}: VDC AR")
        self.assertEqual(cold["vdc_dcr"], expected_dcr & DCR_MASK, f"{name}: VDC DCR")
        # Model masks R15 to 0x1F: the high byte can never be observed as written.
        self.assertEqual(cold["vdc_dcr"] & ~DCR_MASK, 0, f"{name}: VDC DCR high byte in model")

    # ---- R1 RED cases: caller P (except Carry) must be preserved ----
    def test_r1_caller_p_preservation_red(self):
        # (a, C_in, N, V, Z); the pre-fix CMP #$02 result differs from these in Z/N.
        cases = [
            (0x00, 0, 0, 0, 1),  # success; CMP Z=0 -> pre-fix loses caller Z=1
            (0x00, 1, 0, 0, 1),  # success; same Z loss with C_in=1
            (0x02, 0, 0, 0, 0),  # reject; CMP Z=1 -> pre-fix invents Z=1
            (0x02, 1, 0, 0, 0),  # reject; same Z clobber with C_in=1
            (0x01, 1, 1, 1, 0),  # success; CMP result N=1 matches caller N=1
            (0xFF, 0, 0, 1, 1),  # reject; CMP N=1,Z=0 -> pre-fix loses caller N=0,Z=1
            (0x02, 1, 1, 0, 1),  # reject; CMP N=0,Z=1 -> pre-fix loses caller N=1
            (0x00, 1, 1, 0, 0),  # success; CMP N=1,Z=0 matches caller by accident
        ]
        for a, cin, n, v, z in cases:
            with self.subTest(a=a, cin=cin, n=n, v=v, z=z):
                p = _p_byte(carry=cin, i=1, d=0, t=0, n=n, v=v, z=z)
                name = f"r1-a{a:02x}-c{cin}-n{n}-v{v}-z{z}"
                cold, halt = self._run(name, a=a, x=0x34, y=0x56, sp=0xFF,
                                       p_intended=p, mpr0=0xF8, mpr6=0xF8,
                                       dcr_sentinel=DCR_SENTINEL, pre_ar=0x00)
                success = a <= 0x01
                self._check_common(name, cold, halt, a=a, x=0x34, y=0x56, sp=0xFF,
                                   p_intended=p, mpr0=0xF8, mpr6=0xF8,
                                   success=success, depth=6 if success else 2)

    # ---- normal path ----
    def test_normal_path_all_contract_checks(self):
        for a in (0x00, 0x01):
            for cin in (0, 1):
                for sp in (0xFF, 0x06):
                    with self.subTest(a=a, cin=cin, sp=sp):
                        p = _p_byte(carry=cin, i=1, d=0, t=0, n=0, v=0, z=1)
                        name = f"ok-a{a:02x}-c{cin}-sp{sp:02x}"
                        cold, halt = self._run(name, a=a, x=0x11, y=0x22, sp=sp,
                                               p_intended=p, mpr0=0xF8, mpr6=0xF8,
                                               dcr_sentinel=DCR_SENTINEL, pre_ar=0x00)
                        got_p, got_2243 = self._check_common(
                            name, cold, halt, a=a, x=0x11, y=0x22, sp=sp,
                            p_intended=p, mpr0=0xF8, mpr6=0xF8, success=True, depth=6)
                        self.assertEqual(got_2243, a, f"{name}: $2243 mirror")
                        self._check_vdc(name, cold, expected_dcr=a, expected_ar=15)

    # ---- reject path ----
    def test_reject_path_all_contract_checks(self):
        for a in (0x02, 0xFF):
            for cin in (0, 1):
                for sp in (0xFF, 0x06):
                    with self.subTest(a=a, cin=cin, sp=sp):
                        p = _p_byte(carry=cin, i=1, d=0, t=0, n=1, v=1, z=0)
                        name = f"ng-a{a:02x}-c{cin}-sp{sp:02x}"
                        cold, halt = self._run(name, a=a, x=0xA1, y=0xB2, sp=sp,
                                               p_intended=p, mpr0=0xF8, mpr6=0xF8,
                                               dcr_sentinel=DCR_SENTINEL, pre_ar=0x00)
                        # depth 3 = JSR + at most one transient push a flag-preserving
                        # fix may need; deeper writes stay outside the footprint.
                        got_p, got_2243 = self._check_common(
                            name, cold, halt, a=a, x=0xA1, y=0xB2, sp=sp,
                            p_intended=p, mpr0=0xF8, mpr6=0xF8, success=False, depth=3)
                        self.assertEqual(got_2243, 0xA5, f"{name}: $2243 must be unchanged")
                        self._check_vdc(name, cold, expected_dcr=DCR_SENTINEL, expected_ar=0x00)

    # ---- preservation of MPR0/MPR1/MPR6/MPR7 across representative values ----
    def test_mpr_preservation_representatives(self):
        for mpr0, mpr6 in ((0xF8, 0xF8), (0x00, 0x02), (0x01, 0xF8)):
            with self.subTest(mpr0=mpr0, mpr6=mpr6):
                p = _p_byte(carry=0, i=1)
                name = f"mpr-{mpr0:02x}-{mpr6:02x}"
                cold, halt = self._run(name, a=0x01, x=0x5A, y=0x5B, sp=0xFF,
                                       p_intended=p, mpr0=mpr0, mpr6=mpr6,
                                       dcr_sentinel=DCR_SENTINEL, pre_ar=0x00)
                got_p, got_2243 = self._check_common(
                    name, cold, halt, a=0x01, x=0x5A, y=0x5B, sp=0xFF,
                    p_intended=p, mpr0=mpr0, mpr6=mpr6, success=True, depth=6)
                self.assertEqual(got_2243, 0x01)
                self._check_vdc(name, cold, expected_dcr=0x01, expected_ar=15)


if __name__ == "__main__":
    unittest.main()
