"""R3-1/R3-2 RED regression tests (Issue #1033, PR #1041).

Deterministic only: threading.Event/Barrier and controlled exception
injection. Synthetic fixtures only; no commercial inputs, no ./rom access.
"""
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ci_staging_execute as exe


def _plan(commands):
    return {"level": "L1", "commands": [dict(c) for c in commands]}


class _OkProc:
    def __init__(self, pid=7001):
        self.returncode = None
        self.pid = pid

    def communicate(self, timeout=None):
        self.returncode = 0
        return "", ""

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return 0


class _FailProc:
    def __init__(self, pid=7002):
        self.returncode = None
        self.pid = pid

    def communicate(self, timeout=None):
        self.returncode = 1
        return "", "fail"

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return 1


class _SpinProc:
    """Spins until cancelled; failsafe returns after many spins.

    communicate raises TimeoutExpired immediately (no sleep), so the
    worker loop spins fast until cancel_event is set, then takes the
    cancelled-kill path. Failsafe (20000 spins) returns success so a
    missing fail-stop cannot hang the suite; the assertions still go
    RED via lost started_at / wrong notes."""

    def __init__(self, pid=7003, limit=20000):
        self.returncode = None
        self.pid = pid
        self.calls = 0
        self.limit = limit

    def communicate(self, timeout=None):
        self.calls += 1
        if self.calls > self.limit:
            self.returncode = 0
            return "", ""
        # Pacing (1ms): prompt cancel delivery (ms-scale) always wins
        # over the failsafe limit (~20s), so the spinner is cancelled
        # deterministically instead of racing into failsafe success.
        time.sleep(0.001)
        raise subprocess.TimeoutExpired(cmd="x", timeout=timeout)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = -9
        return self.returncode

    def kill(self):
        pass


class R31SupervisorWaitExceptionTests(unittest.TestCase):
    def test_wait_exception_preserves_results(self):
        # No worker failure here: the ONLY fail-stop source is the
        # supervisor wait() exception. Prompt publication is observed
        # via its consequences: the spinning sibling must be cancelled
        # (not failsafe-completed, not discarded) with its admitted
        # started_at preserved.
        commands = [{"make": "check"}, {"make": "verify-build-diff"}]
        plan = _plan(commands)

        spin_started = threading.Event()

        def fake_popen(argv, **kwargs):
            if argv == ["make", "check"]:
                # Complete only after the sibling provably started.
                self.assertTrue(spin_started.wait(timeout=30))
                return _OkProc(pid=7011)
            spin_started.set()
            return _SpinProc(pid=7012)

        real_wait = cf.wait

        def boom_wait(*a, **k):
            # First wait collects the fast success; the boom hits while
            # the spinner is provably running (mixed completed+running).
            if not hasattr(boom_wait, "n"):
                boom_wait.n = 0
            boom_wait.n += 1
            if boom_wait.n == 1:
                return real_wait(*a, **k)
            self.assertTrue(spin_started.wait(timeout=30))
            raise RuntimeError("wait-boom")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1]]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    with mock.patch("concurrent.futures.wait",
                                     side_effect=boom_wait):
                        with mock.patch("os.killpg"):
                            code = exe.execute(str(p), str(r),
                                               require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            self.assertTrue(r.exists())
            d = json.loads(r.read_text())
            self.assertEqual(len(d["commands"]), 2)
            self.assertEqual([c["argv"] for c in d["commands"]],
                             [["make", "check"], ["make", "verify-build-diff"]])
            # Both admitted: started_at preserved (not None), no success.
            # The spinner must show prompt cancellation (publish reached it
            # before shutdown waited it out), not a failsafe success.
            self.assertIsNotNone(d["commands"][0]["started_at"])
            self.assertIsNotNone(d["commands"][1]["started_at"])
            self.assertIn("cancell", d["commands"][1]["note"])
            # Completed success preserved; spinner cancelled (no success
            # masquerade); the supervisor exception fails the run.
            self.assertEqual(d["commands"][0]["exit_code"], 0)
            self.assertIsNone(d["commands"][1]["exit_code"])


class R31SubmitExceptionTests(unittest.TestCase):
    def test_submit_exception_no_new_spawn(self):
        commands = [{"make": "check"}, {"make": "verify-build-diff"},
                    {"make": "rom-provenance"}]
        plan = _plan(commands)
        popen_count = [0]
        popen_lock = threading.Lock()

        def fake_popen(argv, **kwargs):
            with popen_lock:
                popen_count[0] += 1
            return _FailProc(pid=7110 + popen_count[0])

        orig_pool = cf.ThreadPoolExecutor

        class _BoomSubmitPool(orig_pool):
            def submit(self, fn, *a, **k):
                if not hasattr(self, "_n"):
                    self._n = 0
                self._n += 1
                if self._n == 2:
                    raise RuntimeError("submit-boom")
                return super().submit(fn, *a, **k)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1, 2]]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    with mock.patch("concurrent.futures.ThreadPoolExecutor",
                                     _BoomSubmitPool):
                        with mock.patch("os.killpg"):
                            code = exe.execute(str(p), str(r),
                                               require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            self.assertTrue(r.exists())
            d = json.loads(r.read_text())
            self.assertEqual(len(d["commands"]), 3)
            with popen_lock:
                self.assertLessEqual(popen_count[0], 1)
            for c in d["commands"]:
                self.assertNotEqual(c["exit_code"], 0)
            # Admitted idx0 result must survive the supervisor exception.
            self.assertIsNotNone(d["commands"][0]["started_at"])


class R31MixedCompletedRunningTests(unittest.TestCase):
    def test_mixed_completed_and_running_on_abnormal(self):
        commands = [{"make": "check"}, {"make": "verify-build-diff"},
                    {"make": "rom-provenance"}]
        plan = _plan(commands)

        spin_started = threading.Event()
        third_started = threading.Event()

        def fake_popen(argv, **kwargs):
            if argv == ["make", "check"]:
                # Complete only after the spinner provably started.
                self.assertTrue(spin_started.wait(timeout=30))
                return _OkProc(pid=7201)
            if argv == ["make", "verify-build-diff"]:
                spin_started.set()
                return _SpinProc(pid=7202)
            third_started.set()
            return _OkProc(pid=7203)

        real_wait = cf.wait

        def boom_second_wait(fs, **k):
            if not hasattr(boom_second_wait, "n"):
                boom_second_wait.n = 0
            boom_second_wait.n += 1
            if boom_second_wait.n == 1:
                return real_wait(fs, **k)
            # Boom only after both the spinner and the topped-up third
            # entry provably started (mixed completed+running).
            self.assertTrue(spin_started.wait(timeout=30))
            self.assertTrue(third_started.wait(timeout=30))
            raise RuntimeError("wait-boom-mixed")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1, 2]]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    with mock.patch("concurrent.futures.wait",
                                     side_effect=boom_second_wait):
                        with mock.patch("os.killpg"):
                            code = exe.execute(str(p), str(r),
                                               require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            d = json.loads(r.read_text())
            self.assertEqual([c["argv"] for c in d["commands"]],
                             [["make", "check"], ["make", "verify-build-diff"],
                              ["make", "rom-provenance"]])
            self.assertEqual(d["commands"][0]["exit_code"], 0)
            # Completed + running worker results must survive the
            # supervisor exception (admitted started_at preserved).
            self.assertIsNotNone(d["commands"][0]["started_at"])
            self.assertIsNotNone(d["commands"][1]["started_at"])
            self.assertIsNotNone(d["commands"][2]["started_at"])
            self.assertNotEqual(code, 0)


class R31AdmittedNoSpawnTests(unittest.TestCase):
    def test_admitted_worker_does_not_popen_after_stop(self):
        commands = [{"make": "check"}, {"make": "verify-build-diff"}]
        plan = _plan(commands)
        release = threading.Event()
        reached = threading.Event()
        popen_calls = []
        import builtins
        orig_print = builtins.print

        def fake_print(*a, **k):
            txt = " ".join(str(x) for x in a)
            if "verify-build-diff" in txt and not reached.is_set():
                reached.set()
                self.assertTrue(release.wait(timeout=30))
            return orig_print(*a, **k)

        def fake_popen(argv, **kwargs):
            popen_calls.append(list(argv))
            if argv == ["make", "check"]:
                # Fail only after the sibling provably reached pre-spawn.
                self.assertTrue(reached.wait(timeout=30))
                return _FailProc(pid=7301)
            return _OkProc(pid=7302)

        with tempfile.TemporaryDirectory() as tmp:
            pth = Path(tmp) / "plan.json"
            pth.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1]]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    with mock.patch("os.killpg"):
                        with mock.patch.object(builtins, "print",
                                               side_effect=fake_print):
                            t = threading.Timer(2.0, release.set)
                            t.start()
                            try:
                                code = exe.execute(str(pth), str(r),
                                                   require_cc65=False, jobs=2)
                            finally:
                                t.cancel()
                                release.set()
            self.assertNotEqual(code, 0)
            self.assertEqual(popen_calls, [["make", "check"]])


class R32CommunicateExceptionTests(unittest.TestCase):
    def test_communicate_runtime_error_kills_and_reaps(self):
        plan = _plan([{"make": "build"}])

        class _BoomProc:
            def __init__(self):
                self.pid = 7401
                self.returncode = None
                self.wait_called = False

            def communicate(self, timeout=None):
                raise RuntimeError("comm-boom")

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                self.wait_called = True
                self.returncode = -9
                return self.returncode

            def kill(self):
                pass

        proc = _BoomProc()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0]]):
                with mock.patch("subprocess.Popen", return_value=proc):
                    with mock.patch("os.killpg") as killpg:
                        code = exe.execute(str(p), str(r),
                                           require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            self.assertTrue(r.exists())
            killpg.assert_called()
            self.assertTrue(proc.wait_called)
            d = json.loads(r.read_text())
            rec = d["commands"][0]
            self.assertIsNone(rec["exit_code"])
            self.assertIsNotNone(rec["started_at"])
            self.assertIn("comm-boom", rec["note"])

    def test_killpg_fallback_on_communicate_error(self):
        plan = _plan([{"make": "build"}])

        class _BoomProc2:
            def __init__(self):
                self.pid = 7402
                self.returncode = None
                self.kill_called = False
                self.wait_called = False

            def communicate(self, timeout=None):
                raise RuntimeError("comm-boom-2")

            def poll(self):
                return self.returncode

            def kill(self):
                self.kill_called = True

            def wait(self, timeout=None):
                self.wait_called = True
                self.returncode = -9
                return self.returncode

        proc = _BoomProc2()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0]]):
                with mock.patch("subprocess.Popen", return_value=proc):
                    with mock.patch("os.killpg",
                                     side_effect=OSError("killpg-boom")):
                        code = exe.execute(str(p), str(r),
                                           require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            self.assertTrue(proc.kill_called)
            self.assertTrue(proc.wait_called)
            d = json.loads(r.read_text())
            self.assertIn("kill_failed", d["commands"][0]["note"])

    def test_unreaped_is_explicit_failure(self):
        plan = _plan([{"make": "build"}])

        class _UnreapProc:
            def __init__(self):
                self.pid = 7403
                self.returncode = None

            def communicate(self, timeout=None):
                raise RuntimeError("comm-boom-3")

            def poll(self):
                return None

            def kill(self):
                pass

            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired(cmd="x", timeout=timeout)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0]]):
                with mock.patch("subprocess.Popen",
                                 return_value=_UnreapProc()):
                    with mock.patch("os.killpg"):
                        code = exe.execute(str(p), str(r),
                                           require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            d = json.loads(r.read_text())
            rec = d["commands"][0]
            self.assertIsNone(rec["exit_code"])
            note = rec["note"] or ""
            self.assertTrue("reap" in note.lower() or "wait" in note.lower(),
                            f"reap failure not explicit: {note!r}")


class R32RealGroupReapTests(unittest.TestCase):
    def test_real_sleep_group_killed_and_reaped(self):
        plan = _plan([{"make": "build"}])
        real_popen = subprocess.Popen

        class _BoomAfterSpawn:
            def __init__(self, real):
                self._real = real
                self.pid = real.pid
                self.returncode = None

            def communicate(self, timeout=None):
                raise RuntimeError("real-comm-boom")

            def poll(self):
                return self._real.poll()

            def kill(self):
                return self._real.kill()

            def wait(self, timeout=None):
                return self._real.wait(timeout=timeout)

        made = []

        def fake_popen(argv, **kwargs):
            real = real_popen(["sleep", "15"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True,
                              start_new_session=True)
            made.append(real)
            return _BoomAfterSpawn(real)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            try:
                with mock.patch.object(exe, "_dag_waves",
                                         return_value=[[0]]):
                    with mock.patch("subprocess.Popen",
                                     side_effect=fake_popen):
                        code = exe.execute(str(p), str(r),
                                           require_cc65=False, jobs=2)
            finally:
                for pr in made:
                    try:
                        pr.kill()
                    except Exception:
                        pass
                    try:
                        pr.wait(timeout=5)
                    except Exception:
                        pass
            self.assertNotEqual(code, 0)
            d = json.loads(r.read_text())
            self.assertIsNone(d["commands"][0]["exit_code"])
            self.assertIsNotNone(d["commands"][0]["started_at"])
            proc = made[0]
            # Reaped by the worker: group gone before test cleanup.
            try:
                os.killpg(proc.pid, 0)
                alive = True
            except OSError:
                alive = False
            self.assertFalse(alive)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            self.assertIsNotNone(proc.poll())


if __name__ == "__main__":
    unittest.main()
