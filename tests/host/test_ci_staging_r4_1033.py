"""R4-1 RED regression tests (Issue #1033, PR #1041).

Terminal-failure publish order: a worker that recognizes timeout or
run_failed must publish fail-stop BEFORE its (possibly blocking)
kill/reap cleanup, so the supervisor cannot top up pending work while
cleanup is still in flight. Likewise the supervisor's unexpected
future.result() exception path must publish stop and cancel outstanding
futures instead of silently continuing admission.

Deterministic only: threading.Event and controlled exception injection.
No sleeps-as-proof (bounded waits only guard absence, never prove
presence). Synthetic fixtures only.
"""
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ci_staging_execute as exe


def _plan(commands):
    return {"level": "L1", "commands": [dict(c) for c in commands]}


class _OkProc:
    def __init__(self, pid=8001):
        self.returncode = None
        self.pid = pid

    def communicate(self, timeout=None):
        self.returncode = 0
        return "", ""

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return 0


class _BlockProc:
    """Failing proc whose reap blocks until the test releases it.

    communicate() waits for the sibling's `gate` (proving the sibling
    is parked past all cancel checks), then raises `err`; wait() parks
    on `release` so the worker stays inside _drain_after_kill while the
    supervisor observes the sibling completion."""

    def __init__(self, pid, err, gate, release, in_drain):
        self.returncode = None
        self.pid = pid
        self.err = err
        self.gate = gate
        self.release = release
        self.in_drain = in_drain

    def communicate(self, timeout=None):
        assert self.gate.wait(timeout=30)
        raise self.err

    def poll(self):
        return self.returncode

    def kill(self):
        pass

    def wait(self, timeout=None):
        self.in_drain.set()
        self.assert_release()
        self.returncode = -9
        return self.returncode

    def assert_release(self):
        self.release.wait(timeout=30)


class _CleanupTopupRaceBase(unittest.TestCase):
    wave = [[0, 1, 2]]
    commands = [{"make": "check"}, {"make": "verify-build-diff"},
                {"make": "rom-provenance"}]

    def _run_race(self, worker_err, timeout_clock=False):
        gate = threading.Event()
        release = threading.Event()
        in_drain = threading.Event()
        b_proc_done = threading.Event()
        c_spawned = threading.Event()
        # Timeout only: clock gate. Until B parks in its communicate,
        # the mocked clock reads 0 (no deadline can expire, so neither
        # worker can recognize timeout early); afterwards it reads far
        # past 3600s (A deterministically times out). Victim forcing
        # without any thread-scheduling luck.
        b_parked = threading.Event() if timeout_clock else None
        popen_calls = []
        popen_lock = threading.Lock()
        outcome = {}

        def fake_popen(argv, **kwargs):
            with popen_lock:
                popen_calls.append(list(argv))
            if argv == ["make", "check"]:
                # A raises only after B is parked past all cancel
                # checks (gate): B's post-spawn admission is then
                # deterministically CLEAR, and B's success below is
                # structural, not a scheduling accident.
                return _BlockProc(8101, worker_err, gate,
                                  release, in_drain)
            if argv == ["make", "verify-build-diff"]:
                proc = _OkProc(pid=8102)
                orig = proc.communicate

                def done_comm(timeout=None):
                    # Park past all cancel checks, then complete only
                    # after A entered its (blocked) cleanup. In fixed
                    # code publish precedes drain entry, so stop is
                    # guaranteed visible before B can complete; in
                    # buggy code it is not. (Timeout mode also flips
                    # the gated clock here, letting A recognize its
                    # deadline only after this point.)
                    gate.set()
                    if b_parked is not None:
                        b_parked.set()
                    self.assertTrue(in_drain.wait(timeout=30))
                    out = orig(timeout)
                    b_proc_done.set()
                    return out

                proc.communicate = done_comm
                return proc
            c_spawned.set()
            return _OkProc(pid=8103)

        def target(pth, r):
            try:
                outcome["code"] = exe.execute(
                    str(pth), str(r), require_cc65=False, jobs=2)
            except Exception as error:  # noqa: BLE001
                outcome["error"] = error

        def fake_mono():
            # Gated clock (timeout mode only): 0 until B parks in its
            # communicate, far past the deadline afterwards. Threading
            # and executor internals bind the real monotonic at import,
            # so only product deadline observations are gated here.
            return 0 if not b_parked.is_set() else 10 ** 9

        with tempfile.TemporaryDirectory() as tmp:
            pth = Path(tmp) / "plan.json"
            pth.write_text(json.dumps(_plan(self.commands)),
                           encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[list(w) for w in self.wave]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    with mock.patch("os.killpg"):
                        if timeout_clock:
                            clock_ctx = mock.patch.object(
                                exe.time, "monotonic",
                                side_effect=fake_mono)
                        else:
                            clock_ctx = mock.patch.object(
                                exe.time, "monotonic",
                                wraps=exe.time.monotonic)
                        with clock_ctx:
                            t = threading.Thread(target=target,
                                                 args=(pth, r))
                            t.start()
                            try:
                                # A sits parked inside cleanup while B
                                # completes (in_drain implies A already
                                # recognized its terminal failure).
                                self.assertTrue(in_drain.wait(timeout=30))
                                self.assertTrue(b_proc_done.wait(timeout=30))
                                # While A is still blocked, a correct
                                # implementation must already have
                                # published stop, so C must never spawn.
                                spawned = c_spawned.wait(timeout=5)
                                outcome["spawned_while_blocked"] = spawned
                            finally:
                                release.set()
                                t.join(timeout=30)
            self.assertFalse(t.is_alive())
            self.assertNotIn("error", outcome)
            with popen_lock:
                calls = list(popen_calls)
            d = json.loads(r.read_text())
            return outcome, calls, d

    def _assert_race_green(self, outcome, calls, d, fail_mark):
        self.assertFalse(outcome.get("spawned_while_blocked"),
                         f"C spawned while A cleanup blocked: {calls}")
        self.assertEqual([c for c in calls].count(
            ["make", "rom-provenance"]), 0)
        self.assertNotEqual(outcome.get("code"), 0)
        self.assertEqual(len(d["commands"]), 3)
        self.assertEqual([c["argv"] for c in d["commands"]],
                         [["make", "check"], ["make", "verify-build-diff"],
                          ["make", "rom-provenance"]])
        # A: terminal failure preserved with admitted stamp.
        self.assertIsNotNone(d["commands"][0]["started_at"])
        self.assertIsNone(d["commands"][0]["exit_code"])
        self.assertIn(fail_mark, d["commands"][0]["note"])
        # B: genuine success preserved.
        self.assertEqual(d["commands"][1]["exit_code"], 0)
        self.assertIsNotNone(d["commands"][1]["started_at"])
        # C: never admitted (no stamp), unexecuted failure.
        self.assertIsNone(d["commands"][2]["started_at"])
        self.assertIsNone(d["commands"][2]["exit_code"])


class R41CommunicateRaceTests(_CleanupTopupRaceBase):
    def test_communicate_failure_publishes_before_cleanup(self):
        outcome, calls, d = self._run_race(RuntimeError("r4-boom"))
        self._assert_race_green(outcome, calls, d, "r4-boom")


class R41TimeoutRaceTests(_CleanupTopupRaceBase):
    def test_timeout_publishes_before_cleanup(self):
        # The gated clock lives inside _run_race (timeout_clock=True).
        outcome, calls, d = self._run_race(
            subprocess.TimeoutExpired(cmd="x", timeout=1),
            timeout_clock=True)
        self._assert_race_green(outcome, calls, d, "timed out")


class R41FutureResultExceptionTests(unittest.TestCase):
    def test_collect_exception_publishes_and_freezes_admission(self):
        commands = [{"make": "check"}, {"make": "verify-build-diff"},
                    {"make": "rom-provenance"}, {"make": "build"}]
        plan = _plan(commands)
        submitted_idx = []

        def _res(idx, argv, code):
            return {"argv": argv, "exit_code": code, "note": "",
                    "started_at": "2026-01-01T00:00:00+00:00",
                    "finished_at": "2026-01-01T00:00:01+00:00",
                    "duration_s": 0.1}

        futs = {}
        for i, cmd in ((0, {"argv": ["make", "check"]}),
                       (2, {"argv": ["make", "rom-provenance"]}),
                       (3, {"argv": ["make", "build"]})): 
            fut = mock.Mock()
            fut.cancelled.return_value = False
            fut.result.return_value = (
                i, _res(i, cmd["argv"] if isinstance(cmd, dict) else cmd,
                        0))
            futs[i] = fut
        # idx1: unexpected (non-CancelledError) collect exception.
        boom = mock.Mock()
        boom.cancelled.return_value = False
        boom.result.side_effect = RuntimeError("collect-boom")
        futs[1] = boom
        order = [futs[0], futs[1], futs[2], futs[3]]

        class _FakePool:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def submit(self, fn, *a, **k):
                idx = a[0]
                submitted_idx.append(idx)
                return futs[idx]

            def shutdown(self, *a, **k):
                return None

        def fake_wait(in_flight, **k):
            for fut in order:
                if fut in in_flight:
                    return ({fut}, set())
            return (set(), set())

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1, 2], [3]]):
                with mock.patch("concurrent.futures.ThreadPoolExecutor",
                                 _FakePool):
                    with mock.patch("concurrent.futures.wait",
                                     side_effect=fake_wait):
                        code = exe.execute(str(p), str(r),
                                           require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            self.assertTrue(r.exists())
            # No wave-2 admission after the collect exception.
            self.assertEqual(submitted_idx, [0, 1, 2])
            d = json.loads(r.read_text())
            self.assertEqual(len(d["commands"]), 4)
            self.assertEqual([c["argv"] for c in d["commands"]],
                             [["make", "check"], ["make", "verify-build-diff"],
                              ["make", "rom-provenance"], ["make", "build"]])
            # Recoverable results preserved; boom slot failed, not lost.
            self.assertEqual(d["commands"][0]["exit_code"], 0)
            self.assertIsNotNone(d["commands"][0]["started_at"])
            self.assertIsNone(d["commands"][1]["exit_code"])
            self.assertIn("collect-boom", d["commands"][1]["note"])
            self.assertEqual(d["commands"][2]["exit_code"], 0)
            # Wave 2 never admitted: no stamp, unexecuted failure.
            self.assertIsNone(d["commands"][3]["started_at"])
            self.assertIsNone(d["commands"][3]["exit_code"])
            # Outstanding future was cancelled at recognition.
            self.assertTrue(futs[2].cancel.called)


if __name__ == "__main__":
    unittest.main()
