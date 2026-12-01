import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ci_staging_execute as exe
import ci_staging_dag as dag


def _plan(commands):
    return {"level": "L1", "commands": [dict(c) for c in commands]}


class _Proc:
    def __init__(self, rc=0, stdout="", stderr="", delay=0):
        self.returncode = None
        self._rc = rc
        self._out = stdout
        self._err = stderr
        self._delay = delay
        self.pid = 12345

    def communicate(self, timeout=None):
        if self._delay:
            time.sleep(self._delay)
        self.returncode = self._rc
        return self._out, self._err


class ParallelTests(unittest.TestCase):
    def test_serial_parallel_result_equality(self):
        plan = _plan([{"make": "build"}, {"make": "check"}])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            # serial
            r1 = Path(tmp) / "r1.json"
            with mock.patch("subprocess.run") as run:
                run.side_effect = [mock.Mock(returncode=0, stdout="a", stderr=""),
                                   mock.Mock(returncode=0, stdout="b", stderr="")]
                exe.execute(str(p), str(r1), require_cc65=False, jobs=1)
            # parallel
            r2 = Path(tmp) / "r2.json"
            procs = [_Proc(0, "a", ""), _Proc(0, "b", "")]
            with mock.patch("subprocess.Popen", side_effect=procs):
                with mock.patch("os.killpg"):
                    exe.execute(str(p), str(r2), require_cc65=False, jobs=2)
            d1 = json.loads(r1.read_text())
            d2 = json.loads(r2.read_text())
            self.assertEqual([c["exit_code"] for c in d1["commands"]],
                             [c["exit_code"] for c in d2["commands"]])
            self.assertEqual(len(d1["commands"]), len(d2["commands"]))

    def test_fail_stop_parallel(self):
        plan = _plan([{"make": "build"}, {"make": "check"}])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            procs = [_Proc(1, "", "fail"), _Proc(0, "", "")]
            with mock.patch("subprocess.Popen", side_effect=procs):
                with mock.patch("os.killpg"):
                    code = exe.execute(str(p), str(r), require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            d = json.loads(r.read_text())
            # unexecuted recorded as failure
            self.assertEqual(len(d["commands"]), 2)
            self.assertTrue(any(c["exit_code"] != 0 for c in d["commands"]))

    def test_timeout_kill(self):
        plan = _plan([{"make": "build"}])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            proc = mock.Mock()
            proc.pid = 999
            proc.returncode = None
            proc.communicate = mock.Mock(return_value=("", ""))
            with mock.patch("subprocess.Popen", return_value=proc):
                with mock.patch("os.killpg") as killpg:
                    with mock.patch("time.monotonic", side_effect=[0]+[10**9]*100):
                        code = exe.execute(str(p), str(r), require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            killpg.assert_called()
            d = json.loads(r.read_text())
            self.assertIn("timed out", d["commands"][0]["note"])

    def test_l4_without_optin_refusal(self):
        plan = {"level": "L1", "commands": [{"make": "build"},
                 {"make": "dev-mul16s-sweep"}], "l4_opt_in": False}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with self.assertRaises(ValueError):
                exe.execute(str(p), str(r), require_cc65=False, jobs=2)

    def test_unknown_command_refusal(self):
        plan = _plan([{"make": "no-such-target"}])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            code = exe.execute(str(p), str(r), require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)

    def test_dag_disjointness(self):
        self.assertTrue(dag.validate_disjointness())


class IsolationTests(unittest.TestCase):
    def test_test_real_core_alone_in_wave(self):
        from test_staging_select import FULL_L3_SEQUENCE
        ws = dag.waves(FULL_L3_SEQUENCE)
        for wave in ws:
            targets = [FULL_L3_SEQUENCE[i]["make"] for i in wave]
            if "test-real-core" in targets:
                self.assertEqual(targets, ["test-real-core"],
                                "test-real-core must be isolated in its own wave")

class ExceptionSafetyTests(unittest.TestCase):
    def test_unhandled_exception_writes_results(self):
        plan = {"level": "L1", "commands": [{"make": "build"}]}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            proc = mock.Mock()
            proc.pid = 1
            proc.returncode = 0
            def boom(timeout=None):
                raise RuntimeError("boom")
            proc.communicate = boom
            with mock.patch("subprocess.Popen", return_value=proc):
                with mock.patch("os.killpg"):
                    code = exe.execute(str(p), str(r), require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            self.assertTrue(r.exists())
            d = json.loads(r.read_text())
            self.assertTrue(any("unhandled exception" in (c.get("note") or "") or "could not run" in (c.get("note") or "") for c in d["commands"]))

    def test_killpg_oserror_recorded(self):
        plan = {"level": "L1", "commands": [{"make": "build"}]}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            proc = mock.Mock()
            proc.pid = 1
            proc.returncode = None
            proc.communicate = mock.Mock(side_effect=subprocess.TimeoutExpired(cmd="x", timeout=1))
            with mock.patch("subprocess.Popen", return_value=proc):
                with mock.patch("os.killpg", side_effect=OSError("EINTR")):
                    with mock.patch("time.monotonic", side_effect=[0]+[10**9]*100):
                        code = exe.execute(str(p), str(r), require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            d = json.loads(r.read_text())
            self.assertIn("kill_failed", d["commands"][0]["note"])

class DagTests(unittest.TestCase):
    def test_jobs_choices(self):
        import argparse
        # just ensure module imports
        self.assertIsNotNone(dag.waves)


if __name__ == "__main__":
    unittest.main()
