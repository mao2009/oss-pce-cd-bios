"""Contract tests for tools/ci_perf_report.py (CI timing measurement, #853/#855).

The reporter is measurement-only: it must never gate. Missing or invalid
evidence degrades to a loud MISSING/INVALID row with exit 0 (a gap row, not
a test result), so a collection failure can never RED a Required check.
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ci_perf_report as report  # noqa: E402


def _evidence(tmp, name, **fields):
    base = {"schema": 1, "manifest_version": 1, "sha": "abc",
            "run_id": "1", "run_attempt": "1", "kind": "host-unittest",
            "shard_id": "host", "toolchain": {}, "started": "t"}
    base.update(fields)
    path = tmp / name
    path.write_text(json.dumps(base), encoding="utf-8")
    return str(path)


class PerfReportTests(unittest.TestCase):
    def test_full_evidence_renders_table_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            host = _evidence(tmp_path, "host.json", duration_s=599.5,
                             planned_ids=["a", "b"], failures=0, errors=0,
                             executed=[{"id": "a", "result": "ok"},
                                       {"id": "b", "result": "ok"}])
            direct = _evidence(
                tmp_path, "direct.json", kind="integration-direct",
                shard_id="direct", duration_s=120.25,
                planned_units=["direct:smoke", "direct:bcdbin"],
                failures=0, errors=0,
                executed=[{"unit": "direct:smoke", "exit_code": 0,
                           "duration_s": 100.0},
                          {"unit": "direct:bcdbin", "exit_code": 0,
                           "duration_s": 20.25}])
            out = tmp_path / "timings.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = report.main([host, direct, "--out", str(out)])
            self.assertEqual(code, 0)
            text = buf.getvalue()
            self.assertIn("sum of shard durations", text)
            self.assertIn("max shard duration", text)
            self.assertIn("direct:smoke", text)  # slowest-unit section
            summary = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(summary["shards_with_evidence"], 2)
            self.assertEqual(summary["shards_total"], 2)
            self.assertAlmostEqual(summary["sum_duration_s"], 719.75)
            self.assertAlmostEqual(summary["max_duration_s"], 599.5)

    def test_missing_and_invalid_evidence_are_loud_gaps_with_exit_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            missing = str(tmp_path / "no-such.json")
            broken = tmp_path / "broken.json"
            broken.write_text("{not json", encoding="utf-8")
            scalar = tmp_path / "scalar.json"
            scalar.write_text("[]", encoding="utf-8")
            out = tmp_path / "timings.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = report.main(
                    [missing, str(broken), str(scalar), "--out", str(out)])
            self.assertEqual(code, 0)
            text = buf.getvalue()
            self.assertIn("measurement gap", text)
            self.assertIn("no-such.json", text)
            summary = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(summary["shards_with_evidence"], 0)
            self.assertIsNone(summary["sum_duration_s"])
            self.assertIsNone(summary["max_duration_s"])
            self.assertTrue(all(s["status"] != "ok"
                                for s in summary["shards"]))

    def test_unwritable_out_fails_the_tool_not_the_gate_contract(self):
        # The tool reports exit 1 only when its own output cannot be
        # written; CI callers still must not gate on it (workflow comment).
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            host = _evidence(tmp_path, "host.json", duration_s=1.0,
                             failures=0, errors=0, executed=[])
            code = report.main([host, "--out",
                                str(tmp_path / "no-dir" / "t.json")])
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
