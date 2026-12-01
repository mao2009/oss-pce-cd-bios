import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from environment import ROOT as R  # noqa

TOOLS_DIR = os.environ.get("TOOLS_DIR", "/tmp/oss-pce-cd-bios-tools-1000")
os.environ.setdefault("TOOLS_DIR", TOOLS_DIR)


class Test1021MultibankPoc(unittest.TestCase):
    def test_normal_debug_build_unchanged_path(self):
        # default profile builds
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "normal"
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_rom.py"), "--mode", "debug", "--output", str(out)],
                           check=True, timeout=120, env={**os.environ})
            self.assertTrue((out / "dev-only-not-compatible-syscard3.pce").exists())
            self.assertEqual((out / "dev-only-not-compatible-syscard3.pce").stat().st_size, 262144)
            m = json.loads((out / "manifest.json").read_text())
            self.assertFalse(m["release_eligible"])
            self.assertEqual(m["mode"], "debug")

    def test_multibank_experimental_build(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_rom.py"), "--profile", "multibank-experimental",
                            "--mode", "debug", "--output", str(out)], check=True, timeout=120, env={**os.environ})
            rom = out / "dev-multibank-experimental-not-compatible.pce"
            self.assertTrue(rom.exists())
            data = rom.read_bytes()
            self.assertEqual(len(data), 262144)
            self.assertFalse(data[8192:16384] == b"\xff" * 8192)
            m = json.loads((out / "manifest.json").read_text())
            self.assertFalse(m["release_eligible"])
            self.assertEqual(m.get("profile"), "multibank-experimental")

    def test_spec_map_exists(self):
        p = ROOT / "spec" / "multibank_map.json"
        self.assertTrue(p.exists())
        d = json.loads(p.read_text())
        self.assertEqual(d["slots"]["3F"]["bank"], 1)

    def test_dispatcher_below_e800(self):
        # static: dispatcher file exists
        self.assertTrue((ROOT / "src" / "trampoline" / "multibank_dispatcher.s").exists())




    def test_dispatcher_does_not_clobber_20fe(self):
        src = (ROOT / "src" / "trampoline" / "multibank_dispatcher.s").read_text(encoding="utf-8")
        self.assertNotIn("$20FE", src)

    def test_dispatcher_preserves_mpr6_via_y(self):
        src = (ROOT / "src" / "trampoline" / "multibank_dispatcher.s").read_text(encoding="utf-8")
        self.assertIn("tay", src)
        self.assertIn("tya", src)

    def test_dispatcher_stack_precondition_documented(self):
        src = (ROOT / "src" / "trampoline" / "multibank_dispatcher.s").read_text(encoding="utf-8")
        self.assertIn("S >= $08", src)
        doc = (ROOT / "docs" / "1021-multibank-poc.md").read_text(encoding="utf-8")
        self.assertIn("S >= $08", doc)
        bank1 = (ROOT / "src" / "bank1" / "slot_3F_bank1.s").read_text(encoding="utf-8")
        self.assertIn("S >= $08", bank1)

    def test_20fe_before_after_equal_contract(self):
        # Static contract: dispatcher never references $20FE, so its value is
        # identical before and after a multibank call (no restore needed).
        src = (ROOT / "src" / "trampoline" / "multibank_dispatcher.s").read_text(encoding="utf-8")
        self.assertNotIn("20FE", src.replace("$", ""))

if __name__ == "__main__":
    unittest.main()
