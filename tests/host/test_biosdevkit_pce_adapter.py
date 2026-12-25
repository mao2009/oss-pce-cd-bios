"""Host tests for PCE BiosDevKit adapter (Round 62)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import biosdevkit_pce_adapter as adapter

SYNTHETIC_EVIDENCE = {
    "mode": "debug",
    "rom_sha256": "a" * 64,
    "geargrafx_revision": "deadbeef" * 5,
    "cases": {
        "cd_base": {"slot": "$02", "entry": "$E006", "expected": "TRAP",
                    "reason": "ipl_payload_halt", "pc": 0x3010, "x": 0x02,
                    "sentinels": [0, 0], "ipl": {"code": 0, "stage": 8}},
        "ex_getver": {"slot": "$1E", "entry": "$E05A", "expected": "RETURN",
                      "reason": "ipl_payload_halt", "pc": 0x3010, "x": 0x03,
                      "sentinels": [171, 205], "ipl": {"code": 0, "stage": 8}},
        "key_bios_ex_memopen": {"slot": "$4A", "entry": "$E0DE", "expected": "TRAP",
                                "reason": "ipl_payload_halt", "pc": 0x3010, "x": 0x4A,
                                "sentinels": [0, 0], "ipl": {"code": 0, "stage": 8}},
        "bm_files": {"slot": "$1D", "entry": "$E057", "expected": "TRAP",
                     "reason": "ipl_payload_halt", "pc": 0x3010, "x": 0x1D,
                     "sentinels": [0, 0], "ipl": {"code": 0, "stage": 8}},
    },
}


class TestBuildTraceEvents(unittest.TestCase):
    def test_single_run_id_monotonic(self):
        run_id = "abc123"
        events = adapter.build_trace_events(SYNTHETIC_EVIDENCE, "a" * 64, "b" * 40, run_id)
        run_ids = {e["run_id"] for e in events}
        self.assertEqual(run_ids, {run_id})
        seqs = [e["sequence"] for e in events]
        self.assertEqual(seqs, list(range(len(events))))

    def test_return_produces_bios_return(self):
        events = adapter.build_trace_events(SYNTHETIC_EVIDENCE, "a" * 64, "b" * 40, "r")
        returns = [e for e in events if e["event"] == "bios_return"]
        self.assertEqual(len(returns), 1)
        self.assertIn("pc", returns[0]["registers"])
        self.assertIn("x", returns[0]["registers"])

    def test_trap_produces_device_event_halt(self):
        events = adapter.build_trace_events(SYNTHETIC_EVIDENCE, "a" * 64, "b" * 40, "r")
        halts = [e for e in events if e.get("details", {}).get("name") == "api_unimplemented_halt"]
        self.assertEqual(len(halts), 3)


class TestCheckRomMatch(unittest.TestCase):
    def test_mismatch_detected(self):
        self.assertFalse(adapter.check_rom_match(SYNTHETIC_EVIDENCE, "b" * 64))
        self.assertTrue(adapter.check_rom_match(SYNTHETIC_EVIDENCE, "a" * 64))


class TestManifestLines(unittest.TestCase):
    def test_format(self):
        lines = adapter.manifest_lines([("1" * 64, "trace.jsonl"), ("2" * 64, "test-evidence-v3.json")])
        self.assertEqual(lines[0], "1" * 64 + "  trace.jsonl")
        self.assertEqual(lines[1], "2" * 64 + "  test-evidence-v3.json")


class TestV3NotRun(unittest.TestCase):
    def test_valid_reason_and_revision(self):
        v3 = adapter.build_test_evidence_v3(
            "NOT_RUN", "DISABLED",
            rom_sha256="a" * 64, source_revision="0" * 40,
            run_id="r", biosdevkit_validation="NOT_RUN",
        )
        self.assertEqual(v3["result"], "NOT_RUN")
        self.assertEqual(v3["reason"], "DISABLED")
        self.assertIn(v3["reason"], adapter.NOT_RUN_REASONS)
        self.assertEqual(len(v3["source_revision"]), 40)
        self.assertTrue(all(c in "0123456789abcdef" for c in v3["source_revision"]))


class TestMissingRomPath(unittest.TestCase):
    def test_returns_blocked_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            rom = tdp / "missing.pce"
            out = tdp / "out"
            old_argv = sys.argv
            sys.argv = ["x", "--rom", str(rom), "--out-dir", str(out), "--source-revision", "0" * 40]
            try:
                rc = adapter.main()
            finally:
                sys.argv = old_argv
            self.assertEqual(rc, 2)
            v3 = json.loads((out / "test-evidence-v3.json").read_text())
            self.assertEqual(v3["result"], "BLOCKED")
            self.assertEqual(v3["reason"], "INPUT_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
