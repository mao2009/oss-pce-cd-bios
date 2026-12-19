"""Issue #1248 Lane A: R2 safety confirmation for first live code_data use (bank7).

Focused host tests. The real bank7 logo unit is a code_data bank (Issue #1266).
R2 requires single-output, identity-mapped placement (ooffs == start - window_start)
and rejection of split-output / different-output-file / mismatched-oname layouts.

No ./rom/ access. No Geargrafx. No ROM pin/manifest update.
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import executable, requires_cc65  # noqa: E402
from build_rom import parse_dbg  # noqa: E402


def _run_real_build(out_dir: Path):
    from build_multibank_experimental import run_profile
    return run_profile(out_dir, "debug", root=ROOT,
                       map_path=ROOT / "spec" / "multibank_map.json")


class LogoBank7R2Tests(unittest.TestCase):
    @requires_cc65
    def test_real_bank7_build_is_single_output_identity_mapped(self):
        # Builds the real bank7 code_data unit through the actual builder/verifier.
        with tempfile.TemporaryDirectory(prefix="logo-r2-") as tmp:
            out = Path(tmp) / "out"
            target = _run_real_build(out)
            data = Path(target).read_bytes()
            bank7 = data[7 * 8192:(7 + 1) * 8192]
            # Real linked content is present (not padding).
            self.assertNotEqual(bank7, b"\xFF" * 8192)
            # Entry at window base is logo_display_main first opcode (PHP = $08).
            self.assertEqual(bank7[0], 0x08)

            dbg = parse_dbg((out / "bank7.dbg").read_text(encoding="utf-8"))
            segs = {}
            for seg in dbg.get("seg", []):
                try:
                    size = int(seg.get("size", "0"), 0)
                except (TypeError, ValueError):
                    continue
                if size == 0:
                    continue
                segs[seg["name"]] = {
                    "start": int(seg["start"], 0),
                    "size": size,
                    "ooffs": int(seg["ooffs"], 0),
                    "oname": seg.get("oname", ""),
                }

            self.assertIn("LOGO_MAIN", segs)
            self.assertIn("LOGO_DATA", segs)
            # Identity-mapped (ooffs == start - window_start).
            self.assertEqual(segs["LOGO_MAIN"]["start"], 0xC000)
            self.assertEqual(segs["LOGO_MAIN"]["ooffs"], 0x0000)
            self.assertEqual(segs["LOGO_DATA"]["start"], 0xD000)
            self.assertEqual(segs["LOGO_DATA"]["ooffs"], 0x1000)
            # Single output file correspondence: both segments map to bank7.bin.
            self.assertEqual(Path(segs["LOGO_MAIN"]["oname"]).name, "bank7.bin")
            self.assertEqual(Path(segs["LOGO_DATA"]["oname"]).name, "bank7.bin")
            self.assertEqual(segs["LOGO_MAIN"]["oname"], segs["LOGO_DATA"]["oname"])

            # Bank image bytes at ooffs match the linked segment addresses.
            # LOGO_MAIN is at file offset 0 (window base).
            self.assertEqual(segs["LOGO_MAIN"]["ooffs"], 0)
            # LOGO_DATA begins at file offset $1000 and contains non-fill bytes.
            data_off = segs["LOGO_DATA"]["ooffs"]
            self.assertEqual(data_off, 0x1000)
            self.assertNotEqual(bank7[data_off:data_off + 4], b"\xFF\xFF\xFF\xFF")

            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertIn("bank7_sha256", manifest)

    @requires_cc65
    def test_split_output_different_file_rejected(self):
        # Negative: CODE at window base routed to a different output file while DATA
        # goes to %O. ooffs==start-window would pass for CODE at base, so the
        # builder/verifier must reject on split-output/different-output-file.
        with tempfile.TemporaryDirectory(prefix="logo-r2-neg-") as tmp:
            root = Path(tmp) / "root"
            shutil.copytree(ROOT / "src", root / "src")
            (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                        root / "tests" / "integration" / "ipl_loader_rom.s")
            shutil.copytree(ROOT / "spec", root / "spec")
            # Malicious split-output cfg: CODE goes to a different file, DATA to %O.
            (root / "src" / "bank7.cfg").write_text(
                "MEMORY {\n"
                f"    SIDE: start = $C000, size = $1000, file = \"{root / 'side.bin'}\", fill = yes, fillval = $FF;\n"
                "    ROM7: start = $C000, size = $2000, file = %O, fill = yes, fillval = $FF;\n"
                "}\n"
                "SEGMENTS {\n"
                "    LOGO_MAIN: load = SIDE, type = ro, start = $C000;\n"
                "    LOGO_DATA: load = ROM7, type = ro, start = $D000;\n"
                "}\n", encoding="utf-8")
            from build_multibank_experimental import run_profile
            with self.assertRaisesRegex(ValueError,
                                        r"split-output|different-output-file|mismatched oname"):
                run_profile(Path(tmp) / "out", "debug", root=root,
                            map_path=root / "spec" / "multibank_map.json")

    @requires_cc65
    def test_mismatched_oname_same_file_not_enough_rejected(self):
        # Negative: two different output file names (mismatched oname) must be rejected.
        with tempfile.TemporaryDirectory(prefix="logo-r2-neg2-") as tmp:
            root = Path(tmp) / "root"
            shutil.copytree(ROOT / "src", root / "src")
            (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                        root / "tests" / "integration" / "ipl_loader_rom.s")
            shutil.copytree(ROOT / "spec", root / "spec")
            # Both segments go to different explicit files (split output).
            (root / "src" / "bank7.cfg").write_text(
                "MEMORY {\n"
                f"    A: start = $C000, size = $1000, file = \"{root / 'a.bin'}\", fill = yes, fillval = $FF;\n"
                f"    B: start = $D000, size = $1000, file = \"{root / 'b.bin'}\", fill = yes, fillval = $FF;\n"
                "}\n"
                "SEGMENTS {\n"
                "    LOGO_MAIN: load = A, type = ro, start = $C000;\n"
                "    LOGO_DATA: load = B, type = ro, start = $D000;\n"
                "}\n", encoding="utf-8")
            from build_multibank_experimental import run_profile
            with self.assertRaisesRegex(ValueError,
                                        r"split-output|different-output-file|mismatched oname|logical-physical mapping"):
                run_profile(Path(tmp) / "out", "debug", root=root,
                            map_path=root / "spec" / "multibank_map.json")


    def test_different_dir_same_basename_rejected(self):
        # CR-01: basename-only fallback must not accept a different file.
        from build_multibank_experimental import _verify_single_output_file
        with tempfile.TemporaryDirectory(prefix="cr01-") as tmp:
            root = Path(tmp)
            (root / "output").mkdir()
            (root / "other").mkdir()
            expected = root / "output" / "bank7.bin"
            actual = root / "other" / "bank7.bin"
            expected.write_bytes(b"\x00" * 8)
            actual.write_bytes(b"\xFF" * 8)  # different content
            dbg = {"seg": [{"name": "LOGO_MAIN", "start": "0xC000", "size": "0x10",
                            "ooffs": "0", "oname": str(actual)}]}
            with self.assertRaisesRegex(ValueError,
                                        r"different-output-file|cannot establish output file identity"):
                _verify_single_output_file(7, dbg, expected, "code+data bank7",
                                           linker_cwd=root)

    def test_relative_oname_resolved_against_linker_cwd(self):
        # CR-01: relative oname is resolved against linker cwd, not basename-compared.
        from build_multibank_experimental import _verify_single_output_file
        with tempfile.TemporaryDirectory(prefix="cr01-rel-") as tmp:
            root = Path(tmp)
            (root / "output").mkdir()
            expected = root / "output" / "bank7.bin"
            expected.write_bytes(b"\x00" * 8)
            # oname is relative to linker cwd -> resolves to the same file.
            dbg = {"seg": [{"name": "LOGO_MAIN", "start": "0xC000", "size": "0x10",
                            "ooffs": "0", "oname": "output/bank7.bin"}]}
            _verify_single_output_file(7, dbg, expected, "code+data bank7",
                                       linker_cwd=root)

    def test_relative_oname_wrong_dir_rejected(self):
        # CR-01: relative oname pointing to same basename in wrong dir is rejected.
        from build_multibank_experimental import _verify_single_output_file
        with tempfile.TemporaryDirectory(prefix="cr01-relbad-") as tmp:
            root = Path(tmp)
            (root / "output").mkdir()
            (root / "other").mkdir()
            expected = root / "output" / "bank7.bin"
            actual = root / "other" / "bank7.bin"
            expected.write_bytes(b"\x00" * 8)
            actual.write_bytes(b"\xFF" * 8)
            dbg = {"seg": [{"name": "LOGO_MAIN", "start": "0xC000", "size": "0x10",
                            "ooffs": "0", "oname": "other/bank7.bin"}]}
            with self.assertRaisesRegex(ValueError,
                                        r"different-output-file|cannot establish output file identity"):
                _verify_single_output_file(7, dbg, expected, "code+data bank7",
                                           linker_cwd=root)


if __name__ == "__main__":
    unittest.main()
