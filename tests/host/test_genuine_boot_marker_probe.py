import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "tests" / "integration" / "genuine_boot_marker_probe.cpp"
HEADER = ROOT / "tests" / "integration" / "genuine_boot_marker_probe_validate.h"
CPP_TEST = Path(__file__).with_name("geargrafx_genuine_boot_marker_probe_validate_test.cpp")


class GenuineBootMarkerProbeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("c++"), "C++ compiler unavailable")
    def test_validation_header_is_executed_in_cpp(self):
        include = PROBE.parent
        with tempfile.TemporaryDirectory() as td:
            binary = Path(td) / "validate-test"
            subprocess.run(
                ["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(include),
                 str(CPP_TEST), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_probe_distinguishes_value_match_from_execution_confirmation(self):
        source = PROBE.read_text(encoding="utf-8")
        # Must report execution as not confirmed (value-match only).
        self.assertIn('payload_execution_confirmed', source)
        self.assertIn('execution_evidence', source)
        self.assertIn('none_value_match_only', source)
        # Must not contain any path that claims execution confirmed.
        self.assertNotIn('payload_execution_confirmed\":true', source)
        self.assertNotIn('execution_confirmed = true', source)
        # Must report value match separately.
        self.assertIn('marker_value_match', source)
        self.assertIn('marker_observable', source)

    def test_probe_fails_closed_on_invalid_input(self):
        source = PROBE.read_text(encoding="utf-8")
        header = HEADER.read_text(encoding="utf-8")
        # Strict parse/validation must be used.
        self.assertIn("gbmp_validate_args", source)
        self.assertIn("gbmp_parse_long_strict", header)
        # Must not use sentinel match when not observable.
        self.assertIn("marker_observable", source)
        self.assertIn("marker_value_match = false;", source)
        # marker_got is sentinel -1 but must not be compared as success.
        self.assertNotIn("marker_got == marker_value", source.replace("marker_got == (int)args.marker_value", ""))

    def test_probe_has_no_private_dump_or_jsr(self):
        source = PROBE.read_text(encoding="utf-8")
        self.assertNotIn("DumpMemory", source)
        self.assertNotIn("SetPC", source)
        # No raw boot-sector bytes printed.
        self.assertNotIn("wram_0x800", source)
        self.assertNotIn("wram_0x1000", source)
        # No JSR/call injection API usage (comment mentioning JSR is harmless context).
        self.assertNotIn("Call(", source)
        self.assertNotIn("JSR(", source)

    def test_header_exists_and_is_local_only(self):
        self.assertTrue(HEADER.exists())
        text = HEADER.read_text(encoding="utf-8")
        self.assertIn("gbmp_validate_args", text)
        self.assertIn("gbmp_parse_long_strict", text)
        # No ROM / Geargrafx dependency in validation header.
        self.assertNotIn("geargrafx", text.lower())
        self.assertNotIn("rom", text.lower())
