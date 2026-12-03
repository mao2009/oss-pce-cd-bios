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


class DeferredRealCoreTests(unittest.TestCase):
    _COMMANDS = [{"make": "build"}, {"make": "test-real-core"},
                 {"make": "check"}]

    def _write_plan(self, tmp, commands=None, level="L1"):
        path = Path(tmp) / "plan.json"
        path.write_text(json.dumps(_plan(commands or self._COMMANDS)
                                   if level == "L1" else
                                   {"level": level,
                                    "commands": commands or self._COMMANDS}),
                        encoding="utf-8")
        return path

    def test_flag_defers_entry_runs_rest_and_records_unstarted_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = self._write_plan(tmp)
            out = Path(tmp) / "results.json"
            with mock.patch("subprocess.run") as run:
                run.side_effect = [
                    mock.Mock(returncode=0, stdout="", stderr=""),
                    mock.Mock(returncode=0, stdout="", stderr="")]
                code = exe.execute(str(plan), str(out), require_cc65=False,
                                   defer_realcore_to_split=True)
            self.assertEqual(code, 0)
            self.assertEqual([call.args[0] for call in run.call_args_list],
                             [["make", "build"], ["make", "check"]])
            results = json.loads(out.read_text(encoding="utf-8"))
            deferred = results["commands"][1]
            self.assertEqual(deferred["argv"], ["make", "test-real-core"])
            self.assertIsNone(deferred["exit_code"])
            self.assertIsNone(deferred["started_at"])
            self.assertIsNone(deferred["duration_s"])
            self.assertEqual(deferred["note"],
                             "deferred-to-split: test-real-core -> direct, "
                             "rc-0, rc-1, rc-2, rc-3")
            self.assertIn("GREEN:", exe.render(results))
            self.assertNotIn("FAILED:", exe.render(results))

    def test_flag_without_monolithic_entry_errors_before_spawn(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = self._write_plan(tmp, [{"make": "build"},
                                          {"make": "check"}])
            out = Path(tmp) / "results.json"
            with mock.patch("subprocess.run") as run:
                with self.assertRaisesRegex(ValueError, "no monolithic"):
                    exe.execute(str(plan), str(out), require_cc65=False,
                                defer_realcore_to_split=True)
            run.assert_not_called()
            self.assertFalse(out.exists())

    def test_serial_vs_deferred_results_match_non_realcore_subset(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = self._write_plan(tmp)
            serial_out = Path(tmp) / "serial.json"
            split_out = Path(tmp) / "split.json"
            with mock.patch("subprocess.run") as run:
                run.side_effect = [
                    mock.Mock(returncode=0, stdout="a", stderr=""),
                    mock.Mock(returncode=0, stdout="rc", stderr=""),
                    mock.Mock(returncode=0, stdout="b", stderr="")]
                serial_code = exe.execute(
                    str(plan), str(serial_out), require_cc65=False)
            with mock.patch("subprocess.run") as run:
                run.side_effect = [
                    mock.Mock(returncode=0, stdout="a", stderr=""),
                    mock.Mock(returncode=0, stdout="b", stderr="")]
                split_code = exe.execute(
                    str(plan), str(split_out), require_cc65=False,
                    defer_realcore_to_split=True)
            self.assertEqual(serial_code, split_code)
            serial = json.loads(serial_out.read_text(encoding="utf-8"))
            split = json.loads(split_out.read_text(encoding="utf-8"))
            serial_subset = [c for c in serial["commands"]
                             if c["argv"] != ["make", "test-real-core"]]
            split_subset = [c for c in split["commands"]
                            if c["argv"] != ["make", "test-real-core"]]
            self.assertEqual(
                [(c["argv"], c["exit_code"]) for c in serial_subset],
                [(c["argv"], c["exit_code"]) for c in split_subset])

    def test_deferral_does_not_relax_l3_coverage(self):
        from test_staging_select import FULL_L3_SEQUENCE
        for missing in ("test-real-core", "check"):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                commands = [dict(entry) for entry in FULL_L3_SEQUENCE
                            if entry["make"] != missing]
                plan = self._write_plan(tmp, commands, level="L3")
                out = Path(tmp) / "results.json"
                with mock.patch("subprocess.run") as run:
                    with self.assertRaisesRegex(ValueError, "declares L3"):
                        exe.execute(str(plan), str(out), require_cc65=False,
                                    defer_realcore_to_split=True)
                run.assert_not_called()

    def test_validate_only_accepts_flag_without_spawning(self):
        from test_staging_select import FULL_L3_SEQUENCE
        with tempfile.TemporaryDirectory() as tmp:
            plan = self._write_plan(
                tmp, [dict(entry) for entry in FULL_L3_SEQUENCE], level="L3")
            with mock.patch("subprocess.run") as run, \
                    mock.patch("subprocess.Popen") as popen:
                level, count = exe.validate_only(
                    str(plan), defer_realcore_to_split=True)
            self.assertEqual(level, "L3")
            self.assertEqual(count, len(FULL_L3_SEQUENCE))
            run.assert_not_called()
            popen.assert_not_called()

    def test_parallel_execution_also_defers_without_affecting_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = self._write_plan(tmp)
            out = Path(tmp) / "results.json"
            with mock.patch("subprocess.Popen") as popen, \
                    mock.patch("os.killpg"):
                popen.side_effect = [_Proc(0, "", ""), _Proc(0, "", "")]
                code = exe.execute(str(plan), str(out), require_cc65=False,
                                   jobs=2, defer_realcore_to_split=True)
            self.assertEqual(code, 0)
            self.assertEqual(popen.call_count, 2)
            self.assertNotIn(["make", "test-real-core"],
                             [call.args[0] for call in popen.call_args_list])
            deferred = json.loads(out.read_text(encoding="utf-8"))["commands"][1]
            self.assertIsNone(deferred["started_at"])
            self.assertIn("deferred-to-split", deferred["note"])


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


# R2-2 T1: fail-stop in wave (deterministic; threading.Event/Barrier only).
# Forces waves [[0,1,2],[3]] over canonical triples [check,
# verify-build-diff, rom-provenance, build]: idx0 fails only after idx1 has
# started, idx2 must never spawn (lazy top-up), idx3 never runs.
class FailStopWaveTests(unittest.TestCase):
    def test_fail_stop_freezes_popen_and_skips_pending(self):
        commands = [{"make": "check"}, {"make": "verify-build-diff"},
                    {"make": "rom-provenance"}, {"make": "build"}]
        plan = _plan(commands)
        vbd_started = threading.Event()
        popen_argvs = []
        popen_lock = threading.Lock()

        class _SpinProc:
            def __init__(self):
                self.returncode = None
                self.pid = 1001
                self.calls = 0

            def communicate(self, timeout=None):
                self.calls += 1
                if self.calls > 20000:
                    # Failsafe: never hang the suite if stop is broken.
                    self.returncode = 0
                    return "", ""
                # Pacing (1ms): prompt cancel delivery (ms-scale) always
                # wins over the failsafe limit (~20s), so the spinner is
                # cancelled deterministically instead of racing into
                # failsafe success on loaded CI runners.
                time.sleep(0.001)
                raise subprocess.TimeoutExpired(cmd="x", timeout=timeout)

        def fake_popen(argv, **kwargs):
            with popen_lock:
                popen_argvs.append(list(argv))
            if argv == ["make", "verify-build-diff"]:
                vbd_started.set()
                return _SpinProc()
            if argv == ["make", "check"]:
                # idx0 fails only after idx1 is provably running.
                self.assertTrue(vbd_started.wait(timeout=10))
                proc = _Proc(1, "", "fail")
                proc.pid = 1000
                return proc
            # Idx2/idx3 must never spawn post-fix; return quick success
            # so a pre-fix eager run still terminates (and goes RED).
            proc = _Proc(0, "", "")
            proc.pid = 1002
            return proc

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1, 2], [3]]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    with mock.patch("os.killpg") as killpg:
                        code = exe.execute(str(p), str(r), require_cc65=False,
                                           jobs=2)
            self.assertNotEqual(code, 0)
            with popen_lock:
                frozen = len(popen_argvs)
            # Popen must freeze: idx2 pends, idx3 is in a later wave.
            self.assertEqual(frozen, 2)
            d = json.loads(r.read_text())
            self.assertEqual(len(d["commands"]), 4)
            # Plan order preserved.
            self.assertEqual([c["argv"] for c in d["commands"]],
                             [["make", "check"], ["make", "verify-build-diff"],
                              ["make", "rom-provenance"], ["make", "build"]])
            # idx0 failed; idx1 was cancelled mid-run.
            self.assertNotEqual(d["commands"][0]["exit_code"], 0)
            self.assertIsNone(d["commands"][1]["exit_code"])
            self.assertIn("cancelled", d["commands"][1]["note"])
            # Pending/later entries never attempted: no started_at, skip note.
            for i in (2, 3):
                self.assertIsNone(d["commands"][i]["started_at"])
                self.assertIn("stopp", d["commands"][i]["note"])
            killpg.assert_called()


# R2-2 T2: overlap proof (Barrier rendezvous, no sleeps).
class OverlapProofTests(unittest.TestCase):
    def test_wave_pair_truly_overlaps(self):
        commands = [{"make": "check"}, {"make": "verify-build-diff"}]
        plan = _plan(commands)
        barrier = threading.Barrier(2, timeout=30)
        broken = []
        active = 0
        peak = [0]
        lock = threading.Lock()

        class _RendezvousProc:
            def __init__(self):
                self.returncode = None
                self.pid = 2001

            def communicate(self, timeout=None):
                nonlocal active
                with lock:
                    active += 1
                    peak[0] = max(peak[0], active)
                try:
                    barrier.wait(timeout=30)
                except threading.BrokenBarrierError:
                    broken.append(True)
                with lock:
                    active -= 1
                self.returncode = 0
                return "", ""

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch("subprocess.Popen",
                             side_effect=lambda *a, **k: _RendezvousProc()):
                with mock.patch("os.killpg"):
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=2)
            self.assertEqual(code, 0)
            self.assertEqual(broken, [])
            self.assertGreaterEqual(peak[0], 2)
            d = json.loads(r.read_text())
            self.assertEqual([c["exit_code"] for c in d["commands"]], [0, 0])


# R2-2 T3: reverse-completion order still aligns argv.
class OrderPreservationTests(unittest.TestCase):
    def test_reverse_completion_keeps_argv_alignment(self):
        commands = [{"make": "check"}, {"make": "verify-build-diff"},
                    {"make": "rom-provenance"}]
        plan = _plan(commands)
        released = [threading.Event() for _ in range(3)]
        done = [threading.Event() for _ in range(3)]

        class _ChainProc:
            def __init__(self, idx):
                self.returncode = None
                self.pid = 3000 + idx
                self.idx = idx

            def communicate(self, timeout=None):
                if self.idx < 2:
                    # Idx1 waits for idx2, idx0 waits for idx1: strict
                    # reverse completion, no sleeps.
                    if not released[self.idx + 1].wait(timeout=30):
                        raise AssertionError("chain wait timed out")
                self.returncode = 0
                released[self.idx].set()
                done[self.idx].set()
                return "", ""

        def fake_popen(argv, **kwargs):
            idx = ["check", "verify-build-diff", "rom-provenance"].index(
                argv[1])
            return _ChainProc(idx)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1, 2]]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    with mock.patch("os.killpg"):
                        code = exe.execute(str(p), str(r), require_cc65=False,
                                           jobs=4)
            self.assertEqual(code, 0)
            self.assertTrue(all(e.is_set() for e in done))
            d = json.loads(r.read_text())
            self.assertEqual([c["argv"] for c in d["commands"]],
                             [["make", "check"], ["make", "verify-build-diff"],
                              ["make", "rom-provenance"]])
            self.assertEqual([c["exit_code"] for c in d["commands"]],
                             [0, 0, 0])


# R2-2 T4: real _kill path against a real `sleep` child (killpg + reap,
# orphan check via killpg(pid, 0); fallback branch with mocked killpg).
class RealKillTests(unittest.TestCase):
    def _run_pair(self, killpg_patch):
        commands = [{"make": "check"}, {"make": "verify-build-diff"}]
        plan = _plan(commands)
        real_popen = subprocess.Popen
        sleep_started = threading.Event()
        made = []
        self.addCleanup(self._reap_all, made)

        def fake_popen(argv, **kwargs):
            if argv == ["make", "verify-build-diff"]:
                proc = real_popen(["sleep", "10"],
                                  stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  start_new_session=True)
                made.append(proc)
                sleep_started.set()
                return proc
            self.assertTrue(sleep_started.wait(timeout=30))
            proc = _Proc(1, "", "fail")
            proc.pid = 4000
            return proc

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1]]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    if killpg_patch is None:
                        code = exe.execute(str(p), str(r),
                                           require_cc65=False, jobs=2)
                    else:
                        with killpg_patch:
                            code = exe.execute(str(p), str(r),
                                               require_cc65=False, jobs=2)
            d = json.loads(r.read_text())
        return code, d, made

    @staticmethod
    def _reap_all(made):
        for proc in made:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass

    def test_real_killpg_reaps_sleep(self):
        real_killpg = os.killpg
        code, d, made = self._run_pair(None)
        self.assertNotEqual(code, 0)
        self.assertEqual(len(made), 1)
        proc = made[0]
        # Cancelled sleeper, reaped: no orphan survives.
        self.assertIsNone(d["commands"][1]["exit_code"])
        self.assertIn("cancelled", d["commands"][1]["note"])
        self.assertIsNotNone(proc.poll())
        with self.assertRaises(OSError):
            real_killpg(proc.pid, 0)

    def test_fallback_kill_when_killpg_fails(self):
        real_killpg = os.killpg
        code, d, made = self._run_pair(
            mock.patch("os.killpg", side_effect=OSError("boom")))
        self.assertNotEqual(code, 0)
        self.assertEqual(len(made), 1)
        proc = made[0]
        self.assertIsNone(d["commands"][1]["exit_code"])
        self.assertIn("kill_failed", d["commands"][1]["note"])
        self.assertIsNotNone(proc.poll())
        with self.assertRaises(OSError):
            real_killpg(proc.pid, 0)


# R2-2 T5: exception mid-run still writes results.
class MidRunExceptionTests(unittest.TestCase):
    def test_exception_mid_run_writes_results(self):
        commands = [{"make": "check"}, {"make": "verify-build-diff"},
                    {"make": "rom-provenance"}]
        plan = _plan(commands)

        class _BoomProc:
            def __init__(self):
                self.returncode = None
                self.pid = 5001

            def communicate(self, timeout=None):
                raise RuntimeError("boom")

        def fake_popen(argv, **kwargs):
            if argv == ["make", "verify-build-diff"]:
                return _BoomProc()
            proc = _Proc(0, "", "")
            proc.pid = 5000
            return proc

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1, 2]]):
                with mock.patch("subprocess.Popen",
                                 side_effect=fake_popen):
                    with mock.patch("os.killpg"):
                        code = exe.execute(str(p), str(r), require_cc65=False,
                                           jobs=4)
            self.assertNotEqual(code, 0)
            self.assertTrue(r.exists())
            d = json.loads(r.read_text())
            self.assertEqual(len(d["commands"]), 3)
            notes = " ".join(c.get("note") or "" for c in d["commands"])
            self.assertTrue("boom" in notes or "unhandled exception" in notes)


# Non-injected: real dag.waves() still co-groups [check, verify-build-diff]
# and the FULL_L3 schedule is unchanged (never asserts test co-grouping).
class SchedulePinTests(unittest.TestCase):
    def test_full_l3_schedule_unchanged(self):
        from test_staging_select import FULL_L3_SEQUENCE
        self.assertEqual(dag.waves(FULL_L3_SEQUENCE),
                         [[0], [1], [2], [3, 4], [5], [6], [7]])


# R2-3 resource vocabulary (rewritten post-port spellings): R/W tokens,
# prefix-aware conflict, universal serialisation.
class ResourceVocabularyTests(unittest.TestCase):
    def test_vbd_holds_tmpdir_write_and_shared_reads(self):
        rs = dag.resource_set({"make": "verify-build-diff"})
        self.assertIn("W:tmpdir:verify-build-diff", rs)
        self.assertTrue(any(str(t).startswith("R:") for t in rs))
        self.assertNotIn("*", rs)

    def test_check_holds_build_check_and_tmpdir_writes(self):
        rs = dag.resource_set({"make": "check"})
        self.assertIn("W:build/check", rs)
        self.assertIn("W:tmpdir:check", rs)

    def test_universal_target_never_shares_a_wave(self):
        self.assertEqual(dag.waves([{"make": "build"}, {"make": "check"}]),
                         [[0], [1]])
        self.assertEqual(dag.resource_set({"make": "test"}), {"*"})

    def test_prefix_write_conflicts_but_read_read_does_not(self):
        self.assertTrue(dag.resources_conflict({"W:build/debug/bios-dev"},
                                                {"R:build/debug"}))
        self.assertFalse(dag.resources_conflict({"R:cc65"},
                                                 {"R:cc65", "R:git"}))

    def test_shared_reads_cogroup_but_shared_tmpdir_serialises(self):
        self.assertFalse(dag.resources_conflict(
            dag.resource_set({"make": "check"}),
            dag.resource_set({"make": "verify-build-diff"})))
        self.assertTrue(dag.resources_conflict(
            dag.resource_set({"make": "verify-build-diff"}),
            dag.resource_set({"make": "verify-build-diff"})))


# Wave 7 independent-review MERGE_BLOCKERs F-001/F-002 (deterministic;
# threading.Event only, no sleeps).
class F001aCleanupExceptionTests(unittest.TestCase):
    def test_post_loop_iso_failure_keeps_admitted_stamp(self):
        plan = _plan([{"make": "build"}])
        communicated = threading.Event()

        class _DoneProc:
            def __init__(self):
                self.pid = 6001
                self.returncode = None

            def communicate(self, timeout=None):
                self.returncode = 0
                communicated.set()
                return "out", ""

            def poll(self):
                return self.returncode

            def kill(self):
                pass

            def wait(self, timeout=None):
                return self.returncode

        proc = _DoneProc()
        real_now = exe.datetime.now
        calls = {"n": 0}

        def fake_now(tz=None):
            calls["n"] += 1
            # 1st call stamps started_at; 2nd (post-loop finished_at)
            # raises only after communicate provably completed.
            if calls["n"] == 2:
                self.assertTrue(communicated.is_set())
                raise RuntimeError("iso-boom")
            return real_now(tz)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0]]):
                with mock.patch("subprocess.Popen",
                                 return_value=proc):
                    with mock.patch("os.killpg"):
                        with mock.patch.object(exe, "datetime") as mock_dt:
                            mock_dt.now.side_effect = fake_now
                            code = exe.execute(str(p), str(r),
                                               require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            self.assertTrue(r.exists())
            d = json.loads(r.read_text())
            self.assertEqual(len(d["commands"]), 1)
            rec = d["commands"][0]
            # Admitted stamp preserved (not None) with explicit mark.
            self.assertIsNotNone(rec["started_at"])
            self.assertIn("attempted, cleanup exception", rec["note"])
            self.assertIn("iso-boom", rec["note"])
            self.assertIsNone(rec["exit_code"])
            # Already-completed child reaped.
            self.assertIsNotNone(proc.poll())


class F001bUnreapedKillTests(unittest.TestCase):
    def test_unreaped_proc_best_effort_kill(self):
        plan = _plan([{"make": "build"}])

        class _HungProc:
            def __init__(self):
                self.pid = 6002
                self.returncode = None

            def communicate(self, timeout=None):
                # Never reaps, including the after-kill reap attempt.
                return "", ""

            def poll(self):
                return None

            def kill(self):
                pass

            def wait(self, timeout=None):
                return None

        proc = _HungProc()
        real_now = exe.datetime.now
        calls = {"n": 0}

        def fake_now(tz=None):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("iso-boom-unreaped")
            return real_now(tz)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0]]):
                with mock.patch("subprocess.Popen",
                                 return_value=proc):
                    with mock.patch("os.killpg") as killpg:
                        with mock.patch.object(exe, "datetime") as mock_dt:
                            mock_dt.now.side_effect = fake_now
                            code = exe.execute(str(p), str(r),
                                               require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            killpg.assert_called()
            self.assertTrue(r.exists())
            d = json.loads(r.read_text())
            self.assertEqual(len(d["commands"]), 1)
            rec = d["commands"][0]
            self.assertIsNone(rec["exit_code"])
            self.assertIsNotNone(rec["started_at"])
            self.assertIn("attempted, cleanup exception", rec["note"])


class F002CancelledFutureTests(unittest.TestCase):
    def test_cancelled_result_is_clean_skip(self):
        import concurrent.futures as cf
        plan = _plan([{"make": "check"}, {"make": "verify-build-diff"}])
        fail_record = {"argv": ["make", "check"], "exit_code": 1,
                       "note": "fail", "started_at": "2026-01-01T00:00:00+00:00",
                       "finished_at": "2026-01-01T00:00:01+00:00",
                       "duration_s": 0.1}
        fut_fail = mock.Mock()
        fut_fail.cancelled.return_value = False
        fut_fail.result.return_value = (0, fail_record)
        fut_fail.cancel.return_value = False
        fut_cancelled = mock.Mock()
        fut_cancelled.cancelled.return_value = False
        fut_cancelled.result.side_effect = cf.CancelledError("CancelledError")
        fut_cancelled.cancel.return_value = True

        class _FakePool:
            def __init__(self, *a, **k):
                self._futs = [fut_fail, fut_cancelled]
                self._i = 0

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def submit(self, fn, *a, **k):
                fut = self._futs[self._i]
                self._i += 1
                return fut

        def fake_wait(in_flight, **k):
            # Deterministic plan order: fail first, cancelled second.
            for fut in (fut_fail, fut_cancelled):
                if fut in in_flight:
                    return ({fut}, set())
            return (set(), set())

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(exe, "_dag_waves",
                                     return_value=[[0, 1]]):
                with mock.patch("concurrent.futures.ThreadPoolExecutor",
                                 _FakePool):
                    with mock.patch("concurrent.futures.wait",
                                     side_effect=fake_wait):
                        code = exe.execute(str(p), str(r),
                                           require_cc65=False, jobs=2)
            self.assertNotEqual(code, 0)
            # Early cancelled() probe must run before result().
            self.assertTrue(fut_cancelled.cancelled.called)
            self.assertTrue(r.exists())
            d = json.loads(r.read_text())
            self.assertEqual(len(d["commands"]), 2)
            self.assertEqual([c["argv"] for c in d["commands"]],
                             [["make", "check"], ["make", "verify-build-diff"]])
            notes = " ".join((c.get("note") or "") for c in d["commands"])
            self.assertNotIn("unhandled exception: CancelledError", notes)
            self.assertNotIn("unhandled exception", notes)
            # Cancelled-not-started slot keeps None stamp via end-fill.
            self.assertIsNone(d["commands"][1]["started_at"])


if __name__ == "__main__":
    unittest.main()
