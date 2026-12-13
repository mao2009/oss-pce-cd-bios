"""Serial-path TimeoutExpired partial output (Issue #1195, parent #1187).

The serial executor runs ``subprocess.run(timeout=3600)``. On
``TimeoutExpired`` the exception carries the partial stdout/stderr already
captured; the record must retain it instead of discarding it behind a
generic "could not start" note. The parallel path already does this.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ci_staging_execute as exe


class SerialTimeoutPartialTests(unittest.TestCase):
    def _run(self, plan):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            results_path = Path(tmp) / "results.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            code = exe.execute(str(plan_path), str(results_path),
                               require_cc65=False, jobs=1)
            return code, json.loads(results_path.read_text(encoding="utf-8"))

    def test_serial_timeout_retains_partial_output(self):
        plan = {"level": "L0", "commands": [{"make": "build"}]}
        timeout = subprocess.TimeoutExpired(
            cmd=["make", "build"], timeout=3600,
            output=b"partial-out\n", stderr=b"partial-err\n")
        with mock.patch("subprocess.run", side_effect=timeout):
            code, results = self._run(plan)
        self.assertNotEqual(code, 0)
        record = results["commands"][0]
        self.assertIsNone(record["exit_code"])
        self.assertIn("timed out", record["note"])
        self.assertIn("partial-out", record["note"])
        self.assertIn("partial-err", record["note"])

    def test_serial_timeout_without_partial_output_still_reports_timeout(self):
        plan = {"level": "L0", "commands": [{"make": "build"}]}
        timeout = subprocess.TimeoutExpired(cmd=["make", "build"],
                                            timeout=3600)
        with mock.patch("subprocess.run", side_effect=timeout):
            code, results = self._run(plan)
        self.assertNotEqual(code, 0)
        record = results["commands"][0]
        self.assertIsNone(record["exit_code"])
        self.assertIn("timed out", record["note"])
        self.assertNotIn("could not start", record["note"])

    def test_serial_spawn_failure_keeps_could_not_start_note(self):
        plan = {"level": "L0", "commands": [{"make": "build"}]}
        with mock.patch("subprocess.run", side_effect=OSError("spawn-boom")):
            code, results = self._run(plan)
        self.assertNotEqual(code, 0)
        record = results["commands"][0]
        self.assertIsNone(record["exit_code"])
        self.assertIn("could not start", record["note"])
        self.assertIn("spawn-boom", record["note"])


if __name__ == "__main__":
    unittest.main()
