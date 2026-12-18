"""Contract tests for tools/ci_perf_report.py (CI timing measurement, #853/#855).

The reporter is measurement-only: it must never gate. Missing or invalid
evidence degrades to a loud MISSING/INVALID row with exit 0 (a gap row, not
a test result), so a collection failure can never RED a Required check.
"""
import io
import json
import re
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
        # R2-1: the direct fixture carries NO root duration_s (the real
        # producer _run_unit_list never writes one); the row must still
        # measure as the sum of its complete per-unit durations.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            host = _evidence(tmp_path, "host.json", duration_s=599.5,
                             planned_ids=["a", "b"], failures=0, errors=0,
                             executed=[{"id": "a", "result": "ok"},
                                       {"id": "b", "result": "ok"}])
            direct = _evidence(
                tmp_path, "direct.json", kind="integration-direct",
                shard_id="direct",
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
            self.assertIn("sum-of-units", text)
            self.assertIn("shard-wall", text)
            summary = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(summary["shards_with_evidence"], 2)
            self.assertEqual(summary["shards_total"], 2)
            self.assertAlmostEqual(summary["sum_duration_s"], 719.75)
            self.assertAlmostEqual(summary["max_duration_s"], 599.5)
            by_path = {s["path"]: s for s in summary["shards"]}
            self.assertEqual(by_path[host]["method"], "shard-wall")
            self.assertEqual(by_path[direct]["method"], "sum-of-units")
            self.assertAlmostEqual(by_path[direct]["duration_s"], 120.25)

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

    def test_bad_durations_are_invalid_gaps_not_measurements(self):
        # B3: missing, mistyped, non-finite, or negative duration_s (and
        # non-int failures/errors, bad unit durations) degrade to INVALID
        # gap rows with exit 0 -- never a valid measurement.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cases = {
                "string.json": {"duration_s": "fast"},
                "negative.json": {"duration_s": -1.5},
                "bool.json": {"duration_s": True},
                "badcounts.json": {"duration_s": 2.0,
                                     "failures": "zero",
                                     "errors": 0},
                "badunit.json": {
                    "duration_s": 3.0, "failures": 0, "errors": 0,
                    "kind": "integration-direct", "shard_id": "direct",
                    "planned_units": ["direct:smoke"],
                    "executed": [{"unit": "direct:smoke",
                                   "exit_code": 0,
                                   "duration_s": "soon"}]},
                "incomplete.json": {
                    "failures": 0, "errors": 0,
                    "kind": "integration-direct", "shard_id": "direct",
                    "planned_units": ["direct:smoke", "direct:bcdbin"],
                    "executed": [{"unit": "direct:smoke",
                                   "exit_code": 0,
                                   "duration_s": 1.0}]},
                "duplicate.json": {
                    "failures": 0, "errors": 0,
                    "kind": "static", "shard_id": "static",
                    "planned_units": ["static:check"],
                    "executed": [{"unit": "static:check",
                                   "exit_code": 0, "duration_s": 1.0},
                                  {"unit": "static:check",
                                   "exit_code": 0, "duration_s": 1.0}]},
                "extra.json": {
                    "failures": 0, "errors": 0,
                    "kind": "static", "shard_id": "static",
                    "planned_units": ["static:check"],
                    "executed": [{"unit": "static:check",
                                   "exit_code": 0, "duration_s": 1.0},
                                  {"unit": "static:other",
                                   "exit_code": 0, "duration_s": 1.0}]},
                "emptyunits.json": {
                    "failures": 0, "errors": 0,
                    "kind": "integration-direct", "shard_id": "direct",
                    "planned_units": ["direct:smoke"],
                    "executed": []},
                "noplanned.json": {
                    "failures": 0, "errors": 0,
                    "kind": "integration-direct", "shard_id": "direct",
                    "executed": [{"unit": "direct:smoke",
                                   "exit_code": 0,
                                   "duration_s": 1.0}]},
            }
            paths = []
            for name, fields in cases.items():
                base = {"kind": "host-unittest", "shard_id": "host",
                        "failures": 0, "errors": 0, "executed": []}
                base.update(fields)
                path = tmp_path / name
                path.write_text(json.dumps(base), encoding="utf-8")
                paths.append(str(path))
            for name, duration in (("missing.json", None),
                                   ("nan.json", float("nan")),
                                   ("inf.json", float("inf"))):
                base = {"kind": "host-unittest", "shard_id": "host",
                        "failures": 0, "errors": 0, "executed": []}
                if duration is not None:
                    base["duration_s"] = duration
                path = tmp_path / name
                path.write_text(json.dumps(base, allow_nan=True),
                                encoding="utf-8")
                paths.append(str(path))
            out = tmp_path / "timings.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = report.main(paths + ["--out", str(out)])
            self.assertEqual(code, 0)
            summary = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(summary["shards_with_evidence"], 0)
            self.assertIsNone(summary["sum_duration_s"])
            for shard in summary["shards"]:
                with self.subTest(shard=shard["path"]):
                    self.assertTrue(shard["status"].startswith("INVALID"),
                                    shard)
            text = buf.getvalue()
            self.assertIn("measurement gap", text)
            self.assertIn("status", text)  # status column is rendered

    def test_valid_row_keeps_ok_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            host = _evidence(tmp_path, "host.json", duration_s=10.0,
                             failures=0, errors=0, executed=[])
            out = tmp_path / "timings.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = report.main([host, "--out", str(out)])
            self.assertEqual(code, 0)
            summary = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(summary["shards"][0]["status"], "ok")
            self.assertIn("| ok |", buf.getvalue())


class ProducerConsumerContractTests(unittest.TestCase):
    """R2-1: real producer output must be measurable by the reporter.

    Runs the real _run_unit_list producer with a stub runner (no Geargrafx,
    no make) for the full direct and static unit sets, then feeds the
    generated evidence to the reporter. Hand-written fixtures alone masked
    the missing root duration_s; this test uses producer-shaped data.
    """

    def _producer_evidence(self, tmp_path):
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import ci_sharding as shard
        finally:
            sys.path.remove(str(ROOT / "tools"))
        timings = {}
        def stub_direct(unit):
            durations = {u: 1.0 + i * 0.5
                         for i, u in enumerate(shard.DIRECT_UNITS)}
            timings[unit] = durations[unit]
            return 0, durations[unit], ""
        def stub_static(unit):
            timings[unit] = 2.0
            return 0, 2.0, ""
        direct = str(tmp_path / "direct.json")
        static = str(tmp_path / "static.json")
        shard._run_unit_list(list(shard.DIRECT_UNITS), shard.DIRECT_UNITS,
                             stub_direct, "integration-direct", "direct",
                             direct)
        shard._run_unit_list(list(shard.STATIC_UNITS), shard.STATIC_UNITS,
                             stub_static, "static", "static", static)
        return direct, static, timings

    def test_producer_output_has_no_root_duration(self):
        # Pins the producer shape the reporter must accept: per-unit
        # durations, no shard root duration_s.
        with tempfile.TemporaryDirectory() as tmp:
            direct, static, _ = self._producer_evidence(Path(tmp))
            for path in (direct, static):
                evidence = json.loads(Path(path).read_text(
                    encoding="utf-8"))
                self.assertNotIn("duration_s", evidence)
                self.assertTrue(evidence["executed"])

    def test_producer_evidence_is_fully_measured(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            direct, static, timings = self._producer_evidence(tmp_path)
            out = tmp_path / "timings.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = report.main([direct, static, "--out", str(out)])
            self.assertEqual(code, 0)
            summary = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(summary["shards_with_evidence"], 2)
            by_kind = {s["kind"]: s for s in summary["shards"]}
            direct_row = by_kind["integration-direct"]
            static_row = by_kind["static"]
            self.assertEqual(direct_row["status"], "ok")
            self.assertEqual(static_row["status"], "ok")
            self.assertEqual(direct_row["method"], "sum-of-units")
            self.assertEqual(static_row["method"], "sum-of-units")
            self.assertAlmostEqual(direct_row["duration_s"], 137.5)  # sum of the 22 stub unit durations
            self.assertAlmostEqual(static_row["duration_s"], 6.0)
            text = buf.getvalue()
            slowest = [line for line in text.splitlines()
                       if line.startswith("- ")]
            self.assertTrue(slowest)
            # JSON and Markdown agree on status/method/duration.
            for shard in summary["shards"]:
                with self.subTest(shard=shard["kind"]):
                    self.assertIn(shard["status"], text)
                    self.assertIn(shard["method"], text)


class PerfStepIsolationTests(unittest.TestCase):
    """B3: only the measurement command is non-gating in ci.yml verify-full.

    Infra failures of the timing report are isolated by a scoped `||` on
    that command alone (with a ::warning:: annotation). No
    continue-on-error may appear between static-release and the handoff
    (reproducibility-before-handoff contract), and the mandatory
    aggregate, ROM/manifest verification, and handoff steps must not
    carry any error suppression (a failure there still fails the Required
    check)."""

    def _verify_full_block(self):
        text = (ROOT / ".github/workflows/ci.yml").read_text(
            encoding="utf-8")
        start = text.index("  verify-full:")
        end = text.index("  verify:\n")
        return text[start:end]

    def test_timing_step_is_isolated(self):
        block = self._verify_full_block()
        step = re.search(
            r"(?m)^      - name: CI timing report.*?(?=^      - name: )",
            block, re.DOTALL).group(0)
        self.assertNotIn("continue-on-error", step)
        self.assertIn("ci_perf_report.py", step)
        perf_lines = [line for line in step.splitlines()
                      if "ci_perf_report.py" in line]
        self.assertEqual(len(perf_lines), 1)
        self.assertIn("||", perf_lines[0])
        self.assertIn("::warning::", perf_lines[0])

    def test_mandatory_steps_still_fail_closed(self):
        block = self._verify_full_block()
        static_job = (ROOT / ".github/workflows/ci.yml").read_text(
            encoding="utf-8").index("  static-release:")
        handoff = (ROOT / ".github/workflows/ci.yml").read_text(
            encoding="utf-8").index("Hand off the test fixture")
        repro_range = (ROOT / ".github/workflows/ci.yml").read_text(
            encoding="utf-8")[static_job:handoff]
        self.assertNotIn("continue-on-error", repro_range)
        for name in ("Aggregate shard evidence",
                     "Verify the exact handoff ROM and manifest",
                     "Hand off the test fixture"):
            step = re.search(
                r"(?m)^      - name: " + re.escape(name) +
                r".*?(?=^      - name: |\Z)",
                block, re.DOTALL).group(0)
            with self.subTest(step=name):
                self.assertNotIn("continue-on-error", step)
                executable = [line for line in step.splitlines()
                              if line.strip()
                              and not line.strip().startswith("#")]
                self.assertFalse(any("||" in line for line in executable),
                                 f"error suppression in mandatory step {name}")


if __name__ == "__main__":
    unittest.main()
