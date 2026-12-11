"""Wave 8 review minors F3/F7/F8 (Issue #1039, parent #1033/#895).

F3: TimeoutExpired partial stdout/stderr is retained, never discarded.
F7: a bounded real ``--jobs 4`` executor run with an orphan-process check.
F8: Popen failures cover (OSError, ValueError, SubprocessError).

The F7 check is real process work but a bounded one: a stand-in ``make``
on PATH only rendezvouses, so no ROM build or test suite runs. The
parallel mode with real L3 commands is still experimental; this pins
the executor's pool concurrency and child reaping only.
"""
import json
import os
import signal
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


def _plan(commands):
    return {"level": "L1", "commands": [dict(c) for c in commands]}


class _PartialTimeoutProc:
    """communicate: TimeoutExpired with partial text, then final result."""

    def __init__(self, partial_out=b"", partial_err=b"", final=None):
        self.returncode = None
        self.pid = 9101
        self._partial_out = partial_out
        self._partial_err = partial_err
        self._final = final
        self.calls = 0

    def communicate(self, timeout=None):
        self.calls += 1
        if self.calls == 1:
            raise subprocess.TimeoutExpired(
                cmd="x", timeout=timeout,
                output=self._partial_out, stderr=self._partial_err)
        if self._final is not None:
            self.returncode = 0
            return self._final
        raise RuntimeError("drain-boom")

    def poll(self):
        return None

    def wait(self, timeout=None):
        raise OSError("wait-boom")

    def kill(self):
        pass


class F3PartialOutputTests(unittest.TestCase):
    def _run(self, proc, tmp):
        plan = _plan([{"make": "build"}])
        p = Path(tmp) / "plan.json"
        p.write_text(json.dumps(plan), encoding="utf-8")
        r = Path(tmp) / "r.json"
        with mock.patch("subprocess.Popen", return_value=proc):
            with mock.patch("os.killpg"):
                # start=0, first loop check=0 (communicate times out),
                # second loop check past the 3600s deadline -> timed_out.
                with mock.patch("time.monotonic",
                                side_effect=[0, 0, 10**9] + [10**9] * 20):
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=2)
        return code, json.loads(r.read_text(encoding="utf-8"))

    def test_timeout_partial_output_retained_when_drain_fails(self):
        proc = _PartialTimeoutProc(partial_out=b"partial-out\n",
                                   partial_err=b"partial-err\n")
        with tempfile.TemporaryDirectory() as tmp:
            code, results = self._run(proc, tmp)
        self.assertNotEqual(code, 0)
        note = results["commands"][0]["note"]
        self.assertIn("timed out", note)
        self.assertIn("partial-out", note)
        self.assertIn("partial-err", note)

    def test_timeout_partial_is_replaced_by_full_final_output(self):
        # communicate's buffer is cumulative: a successful retry returns
        # the full text, so the retained partial must not be duplicated.
        proc = _PartialTimeoutProc(partial_out=b"part",
                                   final=("part-full", ""))
        plan = _plan([{"make": "build"}])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch("subprocess.Popen", return_value=proc):
                with mock.patch("time.monotonic", return_value=0):
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=2)
            results = json.loads(r.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(results["commands"][0]["note"], "part-full")


class F8PopenExceptionTests(unittest.TestCase):
    def test_popen_value_error_and_subprocess_error_are_recorded(self):
        for error in (ValueError("bad-argv"),
                      subprocess.SubprocessError("spawn-boom")):
            with self.subTest(error=repr(error)), \
                    tempfile.TemporaryDirectory() as tmp:
                plan = _plan([{"make": "build"}])
                p = Path(tmp) / "plan.json"
                p.write_text(json.dumps(plan), encoding="utf-8")
                r = Path(tmp) / "r.json"
                with mock.patch("subprocess.Popen", side_effect=error):
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=2)
                self.assertNotEqual(code, 0)
                rec = json.loads(r.read_text(encoding="utf-8"))["commands"][0]
                self.assertIn("could not start", rec["note"])
                self.assertIn(str(error), rec["note"])
                self.assertIsNone(rec["exit_code"])


class F7RealParallelRunTests(unittest.TestCase):
    """Real Popen/threads/process-group run at jobs=4, bounded.

    The stand-in make rendezvouses on two started markers: a serial
    executor would time out (the first command waits for a second that
    can never start) and exit nonzero. After the run every recorded
    process group must be gone (orphan check).
    """

    SCRIPT = """#!/bin/sh
dir="$FAKE_MAKE_DIR"
echo "$$" >> "$dir/pids"
: > "$dir/started.$$"
i=0
while :; do
  count=0
  for f in "$dir"/started.*; do
    [ -e "$f" ] && count=$((count+1))
  done
  [ "$count" -ge 2 ] && exit 0
  i=$((i+1))
  if [ "$i" -ge 500 ]; then
    echo "rendezvous timeout: $count started" >&2
    exit 3
  fi
  sleep 0.01
done
"""

    def _pid_gone(self, pid, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.01)
        return False

    def test_jobs4_real_run_leaves_no_orphans(self):
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp) / "bin"
            bindir.mkdir()
            make = bindir / "make"
            make.write_text(self.SCRIPT, encoding="utf-8")
            make.chmod(0o755)
            plan = _plan([{"make": "check"},
                          {"make": "verify-build-diff"}])
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            env = {"PATH": str(bindir) + os.pathsep + os.environ["PATH"],
                   "FAKE_MAKE_DIR": tmp}
            pids = []
            try:
                with mock.patch.dict(os.environ, env):
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=4)
                self.assertEqual(code, 0)
                results = json.loads(r.read_text(encoding="utf-8"))
                self.assertEqual([c["exit_code"] for c in results["commands"]],
                                 [0, 0])
                pids = [int(line) for line in
                        (Path(tmp) / "pids").read_text().split()]
                self.assertEqual(len(pids), 2,
                                 "both wave commands must really start")
                for pid in pids:
                    self.assertTrue(self._pid_gone(pid),
                                    f"orphan process left: {pid}")
                    with self.assertRaises(OSError):
                        os.killpg(pid, 0)
            finally:
                for pid in pids:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except OSError:
                        pass


if __name__ == "__main__":
    unittest.main()
