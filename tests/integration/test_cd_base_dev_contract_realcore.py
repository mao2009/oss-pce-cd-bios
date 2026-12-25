"""CR62-03: real-core verification of the DEV $02 CD_BASE contract paths.

Synthetic media only, pinned Geargrafx. RETURN alone is not success: each
case asserts A/C/N/Z, X/Y preservation, SP/MPR6 restoration, and recbase
state writes (normal path) or non-writes (error paths). Genuine ABI and
Stage 6 are out of scope.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))

import geargrafx_1279_ipl_connect as T  # noqa: E402
import geargrafx_1274_boot_transition as t  # noqa: E402
from build_cdload_exec import parse_labels  # noqa: E402
from environment import executable  # noqa: E402

PRES = 0x2F80
# bank2 window $C000-$DFFF is file $04000 in the multibank DEV image;
# $D000 (CD_BASE signature) is window offset $1000 -> file $05000.
SIG_OFFSET = 0x4000 + 0x1000


def _assemble(out: Path, defines: list) -> tuple:
    out.mkdir(parents=True, exist_ok=True)
    obj, rom, lbl, cfg = out / "p.o", out / "p.bin", out / "p.lbl", out / "p.cfg"
    cfg.write_text("MEMORY {\n    RAM: start = $3000, size = $0F00, file = %O;\n}\n"
                   "SEGMENTS {\n    CODE: load = RAM, type = ro, start = $3000;\n}\n",
                   encoding="ascii")
    subprocess.run([executable("ca65"), str(HERE / "ipl_cd_base_probe_payload.s"),
                    *defines, "-o", str(obj), "-g"], check=True)
    subprocess.run([executable("ld65"), "-C", str(cfg), "-o", str(rom),
                    "-Ln", str(lbl), str(obj)], check=True)
    labels = parse_labels(lbl)
    return rom.read_bytes(), labels["payload_halt"]


@unittest.skipUnless((ROOT / "build" / "debug" / "bios-dev" /
                      "dev-only-not-compatible-syscard3.pce").is_file(),
                     "DEV ROM absent (run make dev-rom)")
class CdBaseDevContractRealCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rom_bytes = (ROOT / "build" / "debug" / "bios-dev" /
                         "dev-only-not-compatible-syscard3.pce").read_bytes()
        cls.symbols = t.parse_needed_labels(
            ROOT / "build" / "debug" / "bios-dev" / "dev.lbl",
            T.NEEDED + ("api_unimplemented",))
        cls._td = tempfile.TemporaryDirectory(prefix="pce-cdbase62-")
        cls.work = Path(cls._td.name)
        cls.addClassCleanup(cls._td.cleanup)
        cls.out = ROOT / "build" / "debug" / "cd-base-contract62"
        cls.out.mkdir(parents=True, exist_ok=True)
        cls.probe = t.compile_probe(cls.out, "geargrafx_cdread_probe.cpp",
                                    "cd-base-contract62-probe")

    def _run(self, name, defines, rom_bytes=None):
        code, halt = _assemble(self.work / name, defines)
        labels = self.work / f"{name}.labels"
        labels.write_text("".join(f"{k} {v:04x}\n" for k, v in self.symbols.items())
                          + f"ipl_payload_halt {halt:04x}\n", encoding="ascii")
        disc = T.build_ipl_disc(self.work / name, T.INDEX01, payload=code)
        variant = self.work / f"{name}.pce"
        variant.write_bytes(rom_bytes if rom_bytes is not None else self.rom_bytes)
        records = t.execute(self.probe, variant, disc, labels, t.STEP_BUDGET)
        self.assertEqual([r["cycle"] for r in records["RUN"]], ["cold", "warm"])
        recs = []
        for run in records["RUN"]:
            self.assertEqual(run["reason"], "ipl_payload_halt", run)
            self.assertTrue(run["halt_confirmed"], run)
            buf = bytes.fromhex(run["buffer_hex"])
            at = PRES - t.BUFFER_BASE
            recs.append(buf[at:at + 16])
        self.assertEqual(recs[0], recs[1], "cold/warm records differ")
        return recs[0]

    def _assert_common(self, rec, a_expected, c_expected):
        a, p, x, y, sp, mpr6 = rec[0], rec[1], rec[2], rec[3], rec[4], rec[5]
        self.assertEqual(a, a_expected)
        self.assertEqual(p & 0x01, c_expected, f"C flag in P=${p:02X}")
        self.assertEqual(bool(p & 0x80), bool(a_expected & 0x80), f"N flag in P=${p:02X}")
        self.assertEqual(bool(p & 0x02), a_expected == 0, f"Z flag in P=${p:02X}")
        self.assertEqual(x, 0x11, "X not preserved")
        self.assertEqual(y, 0x22, "Y not preserved")
        self.assertEqual(mpr6, rec[11], "MPR6 not restored to pre-call value")
        self.assertEqual(sp, 0xFF, "SP not balanced to payload halt value")
        self.assertEqual(rec[15], 0xAB, "return marker missing")

    def test_normal_path_seeds_recbase(self):
        rec = self._run("normal", ["-DTOC_STATE=0", "-DLBA_HI=1", "-DLBA_MID=0x23",
                                   "-DLBA_LO=0x45"])
        self._assert_common(rec, 0x00, 0)
        self.assertEqual(rec[6:11], bytes((0x01, 0x23, 0x45, 0xA5, 0x01)),
                         "recbase0 not seeded as contracted")

    def test_toc_abnormal_refuses_without_writes(self):
        rec = self._run("tocbad", ["-DTOC_STATE=0x91", "-DLBA_HI=1", "-DLBA_MID=0x23",
                                   "-DLBA_LO=0x45"])
        self._assert_common(rec, 0x82, 1)
        self.assertEqual(rec[6:11], bytes((0xC0, 0xC1, 0xC2, 0x00, 0x00)),
                         "error path wrote recbase state")

    def test_lba_range_refuses_without_writes(self):
        rec = self._run("range", ["-DTOC_STATE=0", "-DLBA_HI=0x20", "-DLBA_MID=0x23",
                                  "-DLBA_LO=0x45"])
        self._assert_common(rec, 0x83, 1)
        self.assertEqual(rec[6:11], bytes((0xC0, 0xC1, 0xC2, 0x00, 0x00)),
                         "error path wrote recbase state")

    def test_t1_characterization_only(self):
        # CR62-01: T=1 is OUT OF CONTRACT. Characterization only: record what
        # the pinned core actually does (HuC6280 memory-to-memory mode may
        # redirect accumulator immediates after PLP to zero-page). No
        # contract values are asserted beyond reaching the payload halt.
        rec = self._run("t1", ["-DTOC_STATE=0", "-DLBA_HI=1", "-DLBA_MID=0x23",
                               "-DLBA_LO=0x45", "-DT1"])
        print(f"T1_CHARACTERIZATION A=${rec[0]:02X} P=${rec[1]:02X} "
              f"X=${rec[2]:02X} Y=${rec[3]:02X} recbase={rec[6:11].hex()}")
        # Pinned-core characterization: PLP-set T=1 survives to API entry
        # (rec[12] = P recorded immediately before JSR $E006; CR67-02
        # measured $55: T=1, I=1, Z=1, C=1 on the pinned core at entry).
        # The wrapper/body completed this path correctly on the pinned
        # core; caller T=1 is restored by PLP ($56: T=1, I=1, Z=1, C=0).
        # This does NOT make T=1 supported: T=0 remains the hard caller
        # precondition (docs/10-ad-reset-contract.md); this is a single
        # pinned-core path characterization only.
        self.assertEqual(rec[0], 0x00)
        self.assertEqual(rec[12] & 0x40, 0x40, "T=1 not present at API entry")
        self.assertEqual(rec[1] & 0x40, 0x40, "caller T=1 not restored by PLP")
        self.assertEqual(rec[6:11], bytes((0x01, 0x23, 0x45, 0xA5, 0x01)))

    def test_bank2_absent_refuses_with_error9(self):
        rom = bytearray(self.rom_bytes)
        self.assertEqual(rom[SIG_OFFSET], 0x5A, "signature offset assumption wrong")
        rom[SIG_OFFSET] = 0xFF
        rec = self._run("absent", ["-DTOC_STATE=0", "-DLBA_HI=1", "-DLBA_MID=0x23",
                                   "-DLBA_LO=0x45"], rom_bytes=bytes(rom))
        self._assert_common(rec, 0x09, 1)
        self.assertEqual(rec[6:11], bytes((0xC0, 0xC1, 0xC2, 0x00, 0x00)),
                         "absent-bank path wrote recbase state")


if __name__ == "__main__":
    unittest.main()
