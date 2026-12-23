"""Host-only tests for the process-isolation boundary (Issue #173).

Synthetic only: closures, a temporary disposable-BRAM pair and short
deadlines. No test reads ``./rom``, runs an emulator, executes a reference
callee or touches real save data.

An executor here is a plain Python callable run in the child as
``executor(context, state, limits)``. Every executor carries the explicit
synthetic marker (``runner.SYNTHETIC_EXECUTOR``): the isolation path classifies
it exactly like the runner and the envelope, so an unmarked callable is never
accepted. Because the process boundary is the subject, every test that starts a
process also confirms afterwards that the child's process group no longer
exists.
"""
import itertools
import json
import os
import signal
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import mmio  # noqa: E402
from refobs import preflight  # noqa: E402
from refobs import process_isolation as pi  # noqa: E402
from refobs import runner  # noqa: E402
from refobs.contract import EntryState, Limits, Observation, Permit, Refused  # noqa: E402
from refobs.isolation import BramIsolation, sha256_file  # noqa: E402
from refobs.preflight import IRQ_MASK_BIT  # noqa: E402

SLOT = 2
ENTRY = 0xE006
# Short deadlines keep the suite fast; every run is bounded by them.
SHORT = 0.3
LONG = 2.0
# A fenced survivor self-terminates: bounded, so a failed group stop cannot
# leave it running forever.
SURVIVOR_LIFETIME = 5.0
# The finally path may only observe a survivor's exit, never signal it.
EXIT_OBSERVE_SECONDS = 3.0
EXIT_POLL_SECONDS = 0.01
ALLOWED_MMIO = 0x1F00
PERMIT = Permit(
    permit_id="permit-test",
    slot=SLOT,
    entry=ENTRY,
    run_id="run-1",
    not_after=1e18,
    limits=Limits(),
    rom_sha256="a" * 64,
    bram_image_sha256="b" * 64,
    save_data_protected=True,
    environment_id="host-test-environment",
)


def synthetic(executor):
    """Mark a test callable as an explicitly synthetic executor."""
    executor._refobs_executor_kind = runner.SYNTHETIC_EXECUTOR
    return executor


def entry_state(**overrides):
    values = dict(
        slot=SLOT,
        entry=ENTRY,
        a=0,
        x=0,
        y=0,
        p=IRQ_MASK_BIT,
        sp=0x2100,
        mpr=(0x00, 0xF8, 0, 0, 0, 0, 0, 0),
    )
    values.update(overrides)
    return EntryState(**values)


def observation(entry, *, exit_state=None, instructions=0, mmio_writes=(),
                returned=False, return_proven=False, abort=None):
    return Observation(
        entry=entry,
        exit=exit_state,
        instructions=instructions,
        mmio_writes=mmio_writes,
        ram_delta={},
        bram_delta={},
        returned=returned,
        return_proven=return_proven,
        abort=abort,
    )


def returned_observation(entry, **overrides):
    values = dict(
        exit_state=replace(entry, sp=0x2102),
        returned=True,
    )
    values.update(overrides)
    return observation(entry, **values)


class MediatingPolicy:
    """Minimal mediated policy: real preflight, real MMIO pre-block, a cap."""

    def __init__(self, *, allowlist=frozenset({ALLOWED_MMIO}), limit=1000):
        self.allowlist = allowlist
        self.limit = limit
        self.charged = 0

    def check_entry(self, state):
        preflight.check_entry(state, PERMIT)

    def check_mmio_write(self, addr, width):
        mmio.check_mmio_write(addr, width, self.allowlist)

    def charge(self, instructions=1):
        if self.charged + instructions > self.limit:
            raise Refused("BUDGET_INSTRUCTIONS")
        self.charged += instructions


def busy_forever():
    while True:
        pass


class ProcessIsolationTests(unittest.TestCase):
    def setUp(self):
        if not pi.process_isolation_supported():
            self.skipTest("process isolation is unavailable in this environment")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.info = self.tmp / "child-group.txt"

    # -- helpers ------------------------------------------------------------

    def run_isolated(self, executor, *, state=None, limits=None, isolation=None,
                     working_path=None):
        return pi.ProcessIsolation().run(
            executor=synthetic(executor),
            state=entry_state() if state is None else state,
            limits=Limits(max_seconds=LONG) if limits is None else limits,
            isolation=isolation,
            working_path=working_path,
        )

    def run_mediated(self, executor, *, state=None, limits=None, policy=None,
                     permit=PERMIT):
        return pi.ProcessIsolation().run(
            executor=synthetic(executor),
            state=entry_state() if state is None else state,
            limits=Limits(max_seconds=LONG) if limits is None else limits,
            policy=MediatingPolicy() if policy is None else policy,
            permit=permit,
        )

    def record_payload(self, state, *, instructions=0, charged=None,
                       mmio_writes=(), abort=None):
        result = observation(
            state, instructions=instructions, mmio_writes=mmio_writes, abort=abort
        )
        record = pi._encode_result(result, charged)
        return pi._HEADER + json.dumps(record).encode("utf-8")

    def assert_group_gone(self, outcome):
        self.assertTrue(outcome.group_gone)
        self.assertIsNotNone(outcome.process_group)
        with self.assertRaises(ProcessLookupError):
            os.killpg(outcome.process_group, 0)

    def bram_pair(self):
        original = self.tmp / "save.bram"
        working = self.tmp / "run.bram"
        original.write_bytes(b"0123456789")
        working.write_bytes(b"0123456789")
        digest = sha256_file(working)
        return original, working, digest

    def bram_guard(self, original, working, digest):
        return BramIsolation(
            original,
            working,
            expected_original_sha256=digest,
            expected_image_sha256=digest,
        )

    # -- the parent deadline owns a non-cooperating child ------------------

    def test_busy_child_is_killed_at_the_deadline_and_its_group_is_gone(self):
        def executor(context, state, limits):
            self.info.write_text(
                "%d %d %d" % (os.getpid(), os.getpgrp(), os.getsid(0))
            )
            busy_forever()

        started = time.monotonic()
        outcome = self.run_isolated(executor, limits=Limits(max_seconds=SHORT))
        elapsed = time.monotonic() - started

        self.assertEqual(outcome.abort, pi.ABORT_DEADLINE)
        self.assertLess(elapsed, 5.0)  # bounded teardown, generous under load
        self.assertFalse(outcome.returned)
        self.assertFalse(outcome.return_proven)
        self.assertIsNone(outcome.observation)
        self.assert_group_gone(outcome)

        pid, pgid, sid = (int(value) for value in self.info.read_text().split())
        # The child leads its own group in its own session, not ours.
        self.assertEqual(pgid, pid)
        self.assertEqual(sid, pid)
        self.assertEqual(pgid, outcome.process_group)
        self.assertNotEqual(pgid, os.getpgid(0))

    def test_child_that_ignores_sigterm_is_still_killed(self):
        def executor(context, state, limits):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            busy_forever()

        outcome = self.run_isolated(executor, limits=Limits(max_seconds=SHORT))
        self.assertEqual(outcome.abort, pi.ABORT_DEADLINE)
        self.assert_group_gone(outcome)

    def test_child_cannot_extend_the_deadline_by_catching_signals(self):
        def executor(context, state, limits):
            for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                signal.signal(signum, signal.SIG_IGN)
            busy_forever()

        outcome = self.run_isolated(executor, limits=Limits(max_seconds=SHORT))
        self.assertEqual(outcome.abort, pi.ABORT_DEADLINE)
        self.assert_group_gone(outcome)

    # -- the accepted path --------------------------------------------------

    def test_normal_exit_with_valid_result_is_accepted(self):
        state = entry_state()

        def executor(context, state, limits):
            return returned_observation(state)

        outcome = self.run_isolated(executor, state=state)
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        self.assertFalse(outcome.return_proven)
        self.assertIsNotNone(outcome.observation)
        self.assertIsNotNone(outcome.observation.exit)
        self.assertEqual(outcome.report()["abort"], None)
        self.assert_group_gone(outcome)

    def test_child_receives_only_the_disposable_working_path(self):
        original, working, digest = self.bram_pair()
        guard = self.bram_guard(original, working, digest)

        def executor(context, state, limits):
            # The child reports what it was handed through a file: a child's
            # in-memory mutation is never visible to the parent.
            self.info.write_text(repr(context.working_path))
            return returned_observation(state)

        outcome = self.run_isolated(
            executor, isolation=guard, working_path=working
        )
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        seen = self.info.read_text()
        self.assertEqual(seen, repr(str(working)))
        self.assertNotIn(str(original), seen)

    # -- malformed and unproven child claims --------------------------------

    def test_malformed_child_result_is_a_fixed_abort_not_an_exception(self):
        state = entry_state()

        def not_an_observation(context, state, limits):
            return "not an observation"

        def bad_instruction_type(context, state, limits):
            return observation(state, instructions="many")

        def unserializable(context, state, limits):
            return observation(state, mmio_writes=(object(),))

        def raises(context, state, limits):
            raise RuntimeError("child failure")

        cases = (
            (not_an_observation, pi.ABORT_MALFORMED),
            (bad_instruction_type, pi.ABORT_MALFORMED),
            (unserializable, pi.ABORT_MALFORMED),
            (raises, pi.ABORT_EXCEPTION),
        )
        for executor, expected in cases:
            with self.subTest(expected=expected, executor=executor.__name__):
                outcome = self.run_isolated(executor, state=state)
                self.assertEqual(outcome.abort, expected)
                self.assertFalse(outcome.returned)
                self.assertFalse(outcome.return_proven)
                self.assert_group_gone(outcome)

    def test_return_claims_without_an_exit_record_are_cleared(self):
        state = entry_state()
        cases = (
            (dict(returned=True, return_proven=False), pi.ABORT_RETURN_WITHOUT_EXIT),
            (dict(returned=True, return_proven=True), pi.ABORT_PROVEN_WITHOUT_EXIT),
            (dict(returned=False, return_proven=True), pi.ABORT_PROVEN_WITHOUT_RETURN),
        )
        for overrides, expected in cases:
            def executor(context, state, limits, overrides=overrides):
                return observation(state, exit_state=None, **overrides)

            with self.subTest(overrides=overrides):
                outcome = self.run_isolated(executor, state=state)
                self.assertEqual(outcome.abort, expected)
                self.assertFalse(outcome.returned)
                self.assertFalse(outcome.return_proven)
                self.assert_group_gone(outcome)

    def test_child_cannot_rewrite_the_submitted_entry(self):
        state = entry_state()

        def executor(context, state, limits):
            return returned_observation(replace(state, a=0x42))

        outcome = self.run_isolated(executor, state=state)
        self.assertEqual(outcome.abort, pi.ABORT_ENTRY_MISMATCH)
        self.assertFalse(outcome.returned)
        self.assert_group_gone(outcome)

    def test_unmasked_exit_irq_is_refused(self):
        state = entry_state()

        def executor(context, state, limits):
            return returned_observation(state, exit_state=replace(state, p=0x00))

        outcome = self.run_isolated(executor, state=state)
        self.assertEqual(outcome.abort, pi.ABORT_IRQ_UNMASKED)
        self.assertFalse(outcome.returned)
        self.assert_group_gone(outcome)

    def test_instruction_count_over_the_limit_is_refused(self):
        state = entry_state()

        def executor(context, state, limits):
            return returned_observation(state, instructions=limits.max_instructions + 1)

        outcome = self.run_isolated(executor, state=state)
        self.assertEqual(outcome.abort, pi.ABORT_INSTRUCTION_LIMIT)
        self.assert_group_gone(outcome)

    def test_abnormal_child_exit_is_a_fixed_abort(self):
        def exits_nonzero(context, state, limits):
            os._exit(3)

        def dies_by_signal(context, state, limits):
            os.kill(os.getpid(), signal.SIGKILL)

        for executor, expected in (
            (exits_nonzero, pi.ABORT_EXIT_STATUS),
            (dies_by_signal, pi.ABORT_SIGNALED),
        ):
            with self.subTest(executor=executor.__name__):
                outcome = self.run_isolated(executor)
                self.assertEqual(outcome.abort, expected)
                self.assert_group_gone(outcome)

    # -- BRAM protection wins over executor-derived aborts -----------------

    def test_changed_original_bram_is_not_hidden_by_a_timeout(self):
        original, working, digest = self.bram_pair()
        guard = self.bram_guard(original, working, digest)

        def executor(context, state, limits):
            Path(original).write_bytes(b"XXXXXXXXXX")
            busy_forever()

        outcome = self.run_isolated(
            executor,
            isolation=guard,
            working_path=working,
            limits=Limits(max_seconds=SHORT),
        )
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_ORIGINAL_CHANGED)
        self.assertFalse(outcome.returned)
        self.assert_group_gone(outcome)

    def test_changed_image_reports_only_region_lengths(self):
        original, working, digest = self.bram_pair()
        guard = self.bram_guard(original, working, digest)

        def executor(context, state, limits):
            Path(working).write_bytes(b"012345678X")
            busy_forever()

        outcome = self.run_isolated(
            executor,
            isolation=guard,
            working_path=working,
            limits=Limits(max_seconds=SHORT),
        )
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_CHANGED)
        self.assertEqual(outcome.changed_region_lengths, (1,))
        self.assertEqual(outcome.report()["changed_region_lengths"], [1])
        self.assert_group_gone(outcome)

    def test_malformed_isolation_report_is_a_fixed_abort(self):
        original, working, digest = self.bram_pair()
        guard = self.bram_guard(original, working, digest)

        def executor(context, state, limits):
            return observation(state, exit_state=replace(state, sp=0x2102))

        with mock.patch.object(guard, "verify_after", return_value=None):
            outcome = self.run_isolated(executor, isolation=guard, working_path=working)
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_MALFORMED)
        self.assertFalse(outcome.returned)
        self.assert_group_gone(outcome)

    def test_isolation_report_whose_attribute_raises_is_a_fixed_abort(self):
        original, working, digest = self.bram_pair()
        guard = self.bram_guard(original, working, digest)

        class RaisingReport:
            @property
            def original_unchanged(self):
                raise RuntimeError("boom")

        def executor(context, state, limits):
            return observation(state, exit_state=replace(state, sp=0x2102))

        with mock.patch.object(guard, "verify_after", return_value=RaisingReport()):
            outcome = self.run_isolated(executor, isolation=guard, working_path=working)
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_CHECK_EXCEPTION)
        self.assert_group_gone(outcome)

    # -- R1: the verified image is the executed image ----------------------

    def test_guard_and_a_different_working_path_refuses_before_fork(self):
        original, working, digest = self.bram_pair()
        other = self.tmp / "other.bram"
        other.write_bytes(b"0123456789")
        guard = self.bram_guard(original, working, digest)

        def executor(context, state, limits):
            self.info.write_text("ran")
            return returned_observation(state)

        outcome = self.run_isolated(
            executor, isolation=guard, working_path=other
        )
        self.assertEqual(outcome.abort, "BRAM_ISOLATION_MISMATCH")
        self.assertFalse(self.info.exists())
        self.assertIsNone(outcome.process_group)

    def test_working_path_without_a_guard_refuses_before_fork(self):
        _original, working, _digest = self.bram_pair()

        def executor(context, state, limits):
            self.info.write_text("ran")
            return returned_observation(state)

        outcome = self.run_isolated(executor, working_path=working)
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_MISSING)
        self.assertFalse(self.info.exists())
        self.assertIsNone(outcome.process_group)

    def test_guard_without_an_exposed_working_path_refuses(self):
        class GuardWithoutPath:
            def begin(self):
                return None

            def verify_after(self):
                return None

        def executor(context, state, limits):
            self.info.write_text("ran")
            return returned_observation(state)

        outcome = self.run_isolated(executor, isolation=GuardWithoutPath())
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_MISSING)
        self.assertFalse(self.info.exists())

    def test_the_guard_path_is_used_when_the_caller_passes_none(self):
        original, working, digest = self.bram_pair()
        guard = self.bram_guard(original, working, digest)

        def executor(context, state, limits):
            self.info.write_text("" if context.working_path is None else context.working_path)
            return returned_observation(state)

        outcome = self.run_isolated(executor, isolation=guard)
        self.assertIsNone(outcome.abort)
        # The child is handed exactly the image the guard verified.
        self.assertEqual(self.info.read_text(), os.fspath(working))
        self.assert_group_gone(outcome)

    # -- R2: a result observed after the deadline is not accepted ----------

    def test_eof_after_the_deadline_is_rejected(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        os.write(write_fd, b"payload")
        os.close(write_fd)
        ticks = iter([0.5, 0.9, 1.5])

        payload, expired, too_large = pi._read_payload(
            read_fd, deadline=1.0, clock=lambda: next(ticks, 1.5)
        )
        self.assertEqual(payload, b"payload")
        self.assertTrue(expired)
        self.assertFalse(too_large)

    def test_peek_reports_an_exited_child_without_reaping_it(self):
        with mock.patch.object(pi.os, "waitid", return_value=object()) as waitid, \
                mock.patch.object(pi.os, "waitpid") as waitpid:
            self.assertEqual(pi._peek_child_exit(4242, 1.0, lambda: 0.5), "exited")
        waitid.assert_called_once()
        waitpid.assert_not_called()

    def test_peek_after_the_deadline_is_a_timeout(self):
        with mock.patch.object(pi.os, "waitid", return_value=None):
            self.assertEqual(pi._peek_child_exit(4242, 1.0, lambda: 2.0), "timeout")

    def test_peek_with_a_raising_clock_is_a_timeout(self):
        def raising_clock():
            raise RuntimeError("clock")

        with mock.patch.object(pi.os, "waitid", return_value=None):
            self.assertEqual(pi._peek_child_exit(4242, 1.0, raising_clock), "timeout")

    def test_peek_of_an_absent_child_is_gone(self):
        with mock.patch.object(pi.os, "waitid", side_effect=ChildProcessError):
            self.assertEqual(pi._peek_child_exit(4242, 1.0, lambda: 0.5), "gone")

    def test_a_result_observed_after_the_deadline_is_not_accepted(self):
        # The clock is still inside the limit when the parent starts waiting,
        # and past it when the already-written result is observed.
        ticks = iter([0.0, 0.5, 0.9, 1.5, 1.5, 1.5])

        def executor(context, state, limits):
            return returned_observation(state)

        outcome = pi.ProcessIsolation(clock=lambda: next(ticks, 1.5)).run(
            executor=synthetic(executor),
            state=entry_state(),
            limits=Limits(max_seconds=1.0),
        )
        self.assertEqual(outcome.abort, pi.ABORT_DEADLINE)
        self.assertFalse(outcome.returned)
        self.assertFalse(outcome.return_proven)
        self.assert_group_gone(outcome)

    # -- the boundary itself ------------------------------------------------

    def test_child_does_not_inherit_parent_file_handles(self):
        handle = open(self.tmp / "parent-only.bin", "wb")
        self.addCleanup(handle.close)
        inherited_fd = handle.fileno()

        def executor(context, state, limits):
            try:
                os.fstat(inherited_fd)
            except OSError:
                return returned_observation(state)
            # The parent's descriptor leaked into the child.
            return returned_observation(state, abort="MMIO_FORBIDDEN")

        outcome = self.run_isolated(executor)
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        self.assert_group_gone(outcome)

    def test_the_child_inherits_no_bram_or_unrelated_descriptor(self):
        # The working image crosses the boundary as a path, so the child needs
        # no BRAM descriptor: the parent's pinned descriptor is closed with
        # every other inherited descriptor. Direct child-side evidence, not a
        # parent-side list (the executor runs in the forked child).
        original, working, digest = self.bram_pair()
        pinned = {}

        class RecordingGuard(BramIsolation):
            def begin(inner):
                super().begin()
                pinned["fd"] = inner._pinned_fd

        guard = RecordingGuard(
            original,
            working,
            expected_original_sha256=digest,
            expected_image_sha256=digest,
        )
        handle = open(self.tmp / "parent-only.bin", "wb")
        self.addCleanup(handle.close)
        inherited_fd = handle.fileno()

        def executor(context, state, limits):
            seen = []
            for name, fd in (("bram", pinned["fd"]), ("parent", inherited_fd)):
                try:
                    os.fstat(fd)
                except OSError:
                    seen.append(name + ":closed")
                else:
                    seen.append(name + ":open")
            self.info.write_text(",".join(seen))
            return returned_observation(state)

        outcome = self.run_isolated(
            executor, isolation=guard, working_path=working
        )
        self.assertIsNone(outcome.abort)
        self.assertEqual(self.info.read_text(), "bram:closed,parent:closed")
        self.assert_group_gone(outcome)

    def test_unavailable_environment_refuses_without_running_the_executor(self):
        marker = self.tmp / "executor-ran"

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        with mock.patch.object(
            pi, "process_isolation_supported", return_value=False
        ):
            outcome = self.run_isolated(executor)
        self.assertEqual(outcome.abort, pi.ABORT_UNAVAILABLE)
        # The executor runs in a forked child, so a parent-side list would stay
        # empty even if it ran; a file written by the child is real evidence.
        self.assertFalse(marker.exists())
        self.assertIsNone(outcome.process_group)

    def test_non_main_thread_refuses_without_forking(self):
        marker = self.tmp / "executor-ran"
        outcomes = []

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        def worker():
            outcomes.append(
                pi.ProcessIsolation().run(
                    executor=synthetic(executor),
                    state=entry_state(),
                    limits=Limits(max_seconds=SHORT),
                )
            )

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].abort, pi.ABORT_UNAVAILABLE)
        self.assertFalse(marker.exists())

    def test_interrupted_run_does_not_abandon_the_child(self):
        def executor(context, state, limits):
            self.info.write_text(str(os.getpid()))
            busy_forever()

        def interrupt_after_the_child_starts(read_fd, deadline, clock):
            end = time.monotonic() + 5.0
            while time.monotonic() < end and not self.info.exists():
                time.sleep(0.01)
            raise KeyboardInterrupt

        with mock.patch.object(
            pi, "_read_payload", side_effect=interrupt_after_the_child_starts
        ):
            with self.assertRaises(KeyboardInterrupt):
                self.run_isolated(executor, limits=Limits(max_seconds=LONG))
        pid = int(self.info.read_text())
        # Killed and reaped, so even a zombie does not answer.
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_malformed_child_records_are_fixed_aborts(self):
        state = entry_state()
        header = pi._HEADER
        cases = (
            (b"", pi.ABORT_RESULT_MALFORMED),
            (b"not a header", pi.ABORT_RESULT_MALFORMED),
            (header + b"not json", pi.ABORT_RESULT_MALFORMED),
            (header + b'{"v":1,"kind":"refused","code":5}', pi.ABORT_RESULT_MALFORMED),
            (header + b'{"v":1,"kind":"result"}', pi.ABORT_MALFORMED),
        )
        for payload, expected in cases:
            with self.subTest(payload=payload):
                observation, abort = pi._decode_payload(payload, state, Limits())
                self.assertIsNone(observation)
                self.assertEqual(abort, expected)

    # -- residual-ledger hardening (#1295 F-1..F-5) ------------------------

    def test_no_signal_is_sent_after_the_child_was_reaped(self):
        # F-1: after reap the PID may be reused, so teardown may only query.
        with mock.patch.object(pi, "_group_exists", side_effect=[True, True, False]), \
                mock.patch.object(pi.os, "killpg") as killpg, \
                mock.patch.object(pi.os, "kill") as kill:
            self.assertTrue(pi._await_group_gone(123456))
        killpg.assert_not_called()
        kill.assert_not_called()

    def test_parent_write_end_close_failure_reaps_the_child(self):
        # F-2: a failing close of the parent's write end must not leave the
        # child running without a deadline owner, and must not accept a result.
        real_close = os.close
        calls = []

        def flaky_close(fd):
            calls.append(fd)
            if len(calls) == 1:
                raise OSError(9, "injected close failure")
            return real_close(fd)

        def executor(context, state, limits):
            return returned_observation(state)

        with mock.patch.object(pi.os, "close", flaky_close):
            outcome = self.run_isolated(executor)
        self.assertEqual(outcome.abort, pi.ABORT_SPAWN_FAILED)
        self.assertFalse(outcome.returned)
        self.assertFalse(outcome.return_proven)
        self.assert_group_gone(outcome)

    def test_descriptor_above_the_soft_limit_is_closed(self):
        # F-3: an fd opened before the soft limit was lowered is still open.
        try:
            import resource
        except ImportError:  # pragma: no cover - non-POSIX
            self.skipTest("resource is unavailable")
        target = 700
        try:
            soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        except OSError:  # pragma: no cover - defensive
            self.skipTest("RLIMIT_NOFILE is unavailable")
        if soft != resource.RLIM_INFINITY and soft <= target + 1:
            self.skipTest("the soft descriptor limit is too low for this test")
        read_fd, write_fd = os.pipe()
        if write_fd > 200:
            os.close(read_fd)
            os.close(write_fd)
            self.skipTest("the test process already holds too many descriptors")
        pid = os.fork()
        if pid == 0:  # pragma: no cover - the child never returns
            status = b"0"
            try:
                os.close(read_fd)
                source = os.open(os.devnull, os.O_RDONLY)
                os.dup2(source, target)
                os.close(source)
                lowered = min(256, hard) if hard != resource.RLIM_INFINITY else 256
                resource.setrlimit(resource.RLIMIT_NOFILE, (lowered, hard))
                pi._close_inherited_fds(write_fd)
                try:
                    os.fstat(target)
                except OSError:
                    status = b"1"
            except BaseException:
                status = b"0"
            finally:
                try:
                    os.write(write_fd, status)
                except OSError:
                    pass
                os._exit(0)
        os.close(write_fd)
        try:
            data = b""
            while True:
                chunk = os.read(read_fd, 1)
                if not chunk:
                    break
                data += chunk
        finally:
            os.close(read_fd)
            os.waitpid(pid, 0)
        self.assertEqual(data, b"1")

    def test_fd_sweep_without_proc_refuses(self):
        # CR-02: without enumeration the sweep cannot prove a high descriptor
        # is closed, so it reports failure and the executor must not run.
        with mock.patch.object(pi.os, "listdir", side_effect=OSError("no proc")):
            self.assertFalse(pi._close_inherited_fds(keep=99))

    def test_fd_sweep_with_a_real_close_failure_refuses(self):
        with mock.patch.object(pi.os, "listdir", return_value=["3"]), \
                mock.patch.object(pi.os, "close", side_effect=OSError(5, "io")):
            self.assertFalse(pi._close_inherited_fds(keep=99))

    def test_fd_sweep_treats_an_already_closed_descriptor_as_closed(self):
        with mock.patch.object(pi.os, "listdir", return_value=["3"]), \
                mock.patch.object(pi.os, "close", side_effect=OSError(9, "ebadf")):
            self.assertTrue(pi._close_inherited_fds(keep=99))

    def test_a_missing_proc_sweep_refuses_before_the_executor(self):
        marker = self.tmp / "executor-ran"

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        real_listdir = os.listdir

        def listdir(path="."):
            if path == "/proc/self/fd":
                raise OSError("no proc")
            return real_listdir(path)

        with mock.patch.object(pi.os, "listdir", listdir):
            outcome = self.run_isolated(executor)
        self.assertEqual(outcome.abort, pi.ABORT_FD_SWEEP)
        self.assertFalse(marker.exists())
        self.assertFalse(outcome.returned)
        self.assert_group_gone(outcome)

    def test_replaced_working_image_is_refused_before_the_executor(self):
        # F-4: a rename between begin() and execution is detected.
        original, working, digest = self.bram_pair()
        replacement = self.tmp / "replacement.bram"
        replacement.write_bytes(b"0123456789")
        marker = self.tmp / "executor-ran"

        class SwappingGuard(BramIsolation):
            def begin(inner):
                super().begin()
                os.replace(replacement, inner.working_path)

        guard = SwappingGuard(
            original,
            working,
            expected_original_sha256=digest,
            expected_image_sha256=digest,
        )

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        outcome = self.run_isolated(executor, isolation=guard, working_path=working)
        self.assertFalse(marker.exists())
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_REPLACED)
        self.assertFalse(outcome.returned)

    def test_symlinked_working_image_is_refused(self):
        # F-4: the working image is pinned without following a symlink.
        original, working, digest = self.bram_pair()
        target = self.tmp / "target.bram"
        target.write_bytes(b"0123456789")
        working.unlink()
        working.symlink_to(target)
        guard = self.bram_guard(original, working, digest)
        with self.assertRaises(Refused) as caught:
            guard.begin()
        self.assertIn(
            caught.exception.code,
            {"BRAM_IMAGE_MISSING", "BRAM_IMAGE_NOT_REGULAR"},
        )

    def test_guard_property_that_raises_is_a_fixed_abort(self):
        # F-5: an untrusted guard attribute never escapes as an exception.
        marker = self.tmp / "executor-ran"

        class RaisingGuard:
            @property
            def working_path(self):
                raise RuntimeError("untrusted guard")

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        outcome = self.run_isolated(executor, isolation=RaisingGuard())
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_MISSING)
        self.assertFalse(marker.exists())
        self.assertIsNone(outcome.process_group)

    def test_nul_byte_working_path_is_a_fixed_abort(self):
        # F-5: os.path.samefile raises ValueError on a NUL path.
        original, working, digest = self.bram_pair()
        guard = self.bram_guard(original, working, digest)
        marker = self.tmp / "executor-ran"

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        outcome = self.run_isolated(
            executor, isolation=guard, working_path="\0"
        )
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_MISSING)
        self.assertFalse(marker.exists())

    def test_child_state_probe_never_reaps(self):
        # N-01: the teardown probe must preserve a zombie's PID reservation.
        with mock.patch.object(pi.os, "waitid", side_effect=ChildProcessError):
            self.assertEqual(pi._child_state(4242), "gone")
        with mock.patch.object(pi.os, "waitid", return_value=None):
            self.assertEqual(pi._child_state(4242), "running")
        with mock.patch.object(pi.os, "waitid", return_value=object()):
            self.assertEqual(pi._child_state(4242), "exited")

    def test_peek_of_an_exit_after_the_deadline_is_a_timeout(self):
        # N-02: an exit observed late stays a timeout, as for a reaped wait.
        with mock.patch.object(pi.os, "waitid", return_value=object()):
            self.assertEqual(pi._peek_child_exit(4242, 1.0, lambda: 2.0), "timeout")
            self.assertEqual(pi._peek_child_exit(4242, 1.0, lambda: 0.5), "exited")

    def test_an_interrupt_after_exit_still_stops_the_group(self):
        # N-01: interrupt while the leader is an unreaped zombie and a
        # same-group survivor is alive: the survivor must be stopped, not
        # abandoned by a reaping probe.
        leader_pid = self.tmp / "leader.pid"
        survivor_pid = self.tmp / "survivor.pid"

        def executor(context, state, limits):
            leader_pid.write_text(str(os.getpid()))
            pid = os.fork()
            if pid == 0:  # pragma: no cover - survivor
                try:
                    with open(survivor_pid, "w") as handle:
                        handle.write(str(os.getpid()))
                    os.closerange(3, os.sysconf("SC_OPEN_MAX"))
                    time.sleep(30)
                finally:
                    os._exit(0)
            return returned_observation(state)

        real_read = pi._read_payload

        def interrupting(read_fd, deadline, clock):
            payload = real_read(read_fd, deadline, clock)
            pid = int(leader_pid.read_text())
            while True:
                info = os.waitid(
                    os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT
                )
                if info is not None:
                    break
                time.sleep(0.001)
            raise KeyboardInterrupt

        survivor = None
        try:
            with mock.patch.object(pi, "_read_payload", interrupting):
                with self.assertRaises(KeyboardInterrupt):
                    self.run_isolated(executor)
            survivor = int(survivor_pid.read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(survivor, 0)
        finally:
            if survivor is None and survivor_pid.exists():
                survivor = int(survivor_pid.read_text())
            if survivor is not None:
                try:
                    os.kill(survivor, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_a_guard_whose_begin_attribute_raises_is_a_fixed_abort(self):
        # REV-2: begin/verify_after fetch is inside the guard boundary.
        original, working, digest = self.bram_pair()
        marker = self.tmp / "executor-ran"

        class RaisingBegin:
            working_path = working

            @property
            def begin(self):
                raise RuntimeError("untrusted guard")

            def verify_after(self):
                raise AssertionError("never reached")

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        outcome = self.run_isolated(executor, isolation=RaisingBegin())
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_MISSING)
        self.assertFalse(marker.exists())

    def test_a_fifo_working_image_is_refused_promptly(self):
        # REV-3: pinning must not block on a non-regular image.
        original, working, digest = self.bram_pair()
        working.unlink()
        os.mkfifo(working)
        guard = self.bram_guard(original, working, digest)

        def alarm(_signum, _frame):
            raise AssertionError("begin() blocked on a FIFO")

        previous = signal.signal(signal.SIGALRM, alarm)
        signal.alarm(5)
        try:
            with self.assertRaises(Refused):
                guard.begin()
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)

    def test_a_raising_pinned_identity_releases_the_pin(self):
        # REV-4: a malformed guard must still run the post-check cleanup.
        original, working, digest = self.bram_pair()
        real = self.bram_guard(original, working, digest)

        class BadIdentity:
            working_path = working

            def begin(self):
                real.begin()

            def verify_after(self):
                return real.verify_after()

            @property
            def pinned_identity(self):
                raise RuntimeError("untrusted identity")

        outcome = self.run_isolated(
            lambda context, state, limits: returned_observation(state),
            isolation=BadIdentity(),
        )
        self.assertEqual(outcome.abort, pi.ABORT_BRAM_MALFORMED)
        self.assertIsNone(real._pinned_fd)

    def observe_exit(self, pid, *, seconds=EXIT_OBSERVE_SECONDS):
        """Observe ``pid``'s exit without signalling it.

        The PID is not owned here: it may already have been reused, so a
        query is the only safe operation. Returns True once the PID is gone
        and False when the bound expires (still alive, or not ours to see).
        """
        end = time.monotonic() + seconds
        while True:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                return False
            if time.monotonic() >= end:
                return False
            time.sleep(EXIT_POLL_SECONDS)

    def finish_survivor(self, survivor, confirmed_gone, *,
                        seconds=EXIT_OBSERVE_SECONDS):
        """Finally-path cleanup of a survivor: observe, never signal.

        A pidfd opened at this point would name whatever process holds the
        numeric PID now, not the survivor, so it cannot establish ownership
        retroactively. The survivor is bounded and self-terminating, so a
        failed proof leaves only an exit observation to do.
        """
        if survivor is None or confirmed_gone:
            return None
        return self.observe_exit(survivor, seconds=seconds)
    def test_a_timed_out_group_is_stopped_and_confirmed_gone(self):
        # The timeout path must stop the group before reaping the leader: a
        # same-group survivor forked by the executor has to die too, and the
        # group must be confirmed absent.
        survivor_pid = self.tmp / "survivor.pid"

        def executor(context, state, limits):
            pid = os.fork()
            if pid == 0:  # pragma: no cover - survivor
                try:
                    with open(survivor_pid, "w") as handle:
                        handle.write(str(os.getpid()))
                    os.closerange(3, os.sysconf("SC_OPEN_MAX"))
                    time.sleep(SURVIVOR_LIFETIME)
                finally:
                    os._exit(0)
            end = time.monotonic() + 5
            while not survivor_pid.exists() and time.monotonic() < end:
                time.sleep(0.001)
            busy_forever()

        survivor = None
        confirmed_gone = False
        try:
            outcome = self.run_isolated(executor, limits=Limits(max_seconds=SHORT))
            self.assertEqual(outcome.abort, pi.ABORT_DEADLINE)
            self.assert_group_gone(outcome)
            survivor = int(survivor_pid.read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(survivor, 0)
            confirmed_gone = True
        finally:
            if survivor is None and survivor_pid.exists():
                try:
                    survivor = int(survivor_pid.read_text())
                except ValueError:
                    survivor = None
            # Never signal on this path: the numeric PID (and a pidfd opened
            # only now) may already name a different process. The survivor is
            # bounded, so observing its exit is the whole cleanup.
            self.finish_survivor(survivor, confirmed_gone)

    def test_a_failed_group_proof_never_signals_the_survivor(self):
        # R-01 regression: assert_group_gone raises inside the try block, so
        # the finally path runs without a confirmed exit. No signal may be
        # sent to the survivor PID, and no pidfd may be opened or used.
        survivor = 4242
        kills = []
        observed = []

        def record_kill(pid, sig):
            kills.append((pid, sig))

        with mock.patch.object(os, "kill", side_effect=record_kill), \
                mock.patch.object(os, "killpg") as killpg, \
                mock.patch.object(os, "pidfd_open", create=True) as pidfd_open, \
                mock.patch.object(
                    signal, "pidfd_send_signal", create=True
                ) as pidfd_signal:
            with self.assertRaises(AssertionError):
                try:
                    self.assert_group_gone(
                        mock.Mock(group_gone=False, process_group=survivor)
                    )
                finally:
                    observed.append(
                        self.finish_survivor(survivor, False, seconds=0.05)
                    )

        # The survivor answered the query for the whole short bound.
        self.assertEqual(observed, [False])
        self.assertTrue(kills)
        # Every call was the non-signalling existence probe, never a signal.
        self.assertEqual({call for call in kills}, {(survivor, 0)})
        killpg.assert_not_called()
        pidfd_open.assert_not_called()
        pidfd_signal.assert_not_called()

    def test_a_confirmed_gone_survivor_gets_no_signal_or_query(self):
        with mock.patch.object(os, "kill") as kill, \
                mock.patch.object(os, "killpg") as killpg, \
                mock.patch.object(os, "pidfd_open", create=True) as pidfd_open, \
                mock.patch.object(
                    signal, "pidfd_send_signal", create=True
                ) as pidfd_signal:
            self.assertIsNone(self.finish_survivor(4242, True))
        kill.assert_not_called()
        killpg.assert_not_called()
        pidfd_open.assert_not_called()
        pidfd_signal.assert_not_called()
    def test_a_same_group_survivor_is_stopped_before_the_result_is_accepted(self):
        # CR-01: the executor spawns a child in the same process group that
        # closes its copy of the result pipe and stays alive. The leader then
        # exits normally. The parent must stop the survivor (with the leader's
        # PID still reserved) before reaping, not merely report the group.
        survivor_pid = self.tmp / "survivor.pid"

        def executor(context, state, limits):
            pid = os.fork()
            if pid == 0:  # pragma: no cover - survivor
                try:
                    with open(survivor_pid, "w") as handle:
                        handle.write(str(os.getpid()))
                    # Close the inherited result pipe (and everything else)
                    # so the parent sees EOF while this process lives on.
                    os.closerange(3, os.sysconf("SC_OPEN_MAX"))
                    time.sleep(30)
                finally:
                    os._exit(0)
            return returned_observation(state)

        outcome = self.run_isolated(executor)
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        self.assert_group_gone(outcome)
        survivor = int(survivor_pid.read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(survivor, 0)

    def test_interrupt_during_the_parent_close_still_tears_down(self):
        # R-01: a KeyboardInterrupt while the parent closes its write end must
        # not skip the child teardown, and a same-group survivor must die.
        survivor_pid = self.tmp / "survivor.pid"
        parent = os.getpid()
        real_close = os.close

        def executor(context, state, limits):
            pid = os.fork()
            if pid == 0:  # pragma: no cover - survivor
                try:
                    with open(survivor_pid, "w") as handle:
                        handle.write(str(os.getpid()))
                    os.closerange(3, os.sysconf("SC_OPEN_MAX"))
                    time.sleep(30)
                finally:
                    os._exit(0)
            return returned_observation(state)

        def interrupting_close(fd):
            if os.getpid() == parent:
                end = time.monotonic() + 5
                while not survivor_pid.exists() and time.monotonic() < end:
                    time.sleep(0.001)
                raise KeyboardInterrupt
            return real_close(fd)

        survivor = None
        try:
            with mock.patch.object(pi.os, "close", interrupting_close):
                with self.assertRaises(KeyboardInterrupt):
                    self.run_isolated(executor)
            survivor = int(survivor_pid.read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(survivor, 0)
        finally:
            if survivor is None and survivor_pid.exists():
                survivor = int(survivor_pid.read_text())
            if survivor is not None:
                try:
                    os.kill(survivor, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_the_fork_to_setsid_race_cannot_leave_a_group_behind(self):
        # R-02 with a real fork and a deterministic handoff: the first killpg
        # happens before setsid (ESRCH), the leader then creates its group and
        # a survivor, and only then is the leader directly killed.
        attempt = self.tmp / "killpg-attempt"
        group_created = self.tmp / "setsid-done"
        survivor_pid = self.tmp / "survivor.pid"
        real_setsid = os.setsid
        real_killpg = os.killpg
        real_kill = os.kill
        seen = {"leader": None}

        def delaying_setsid():
            end = time.monotonic() + 5
            while not attempt.exists() and time.monotonic() < end:
                time.sleep(0.001)
            real_setsid()
            group_created.write_text("done")
            pid = os.fork()
            if pid == 0:  # pragma: no cover - survivor
                try:
                    with open(survivor_pid, "w") as handle:
                        handle.write(str(os.getpid()))
                    os.closerange(3, os.sysconf("SC_OPEN_MAX"))
                    time.sleep(30)
                finally:
                    os._exit(0)

        def recording_killpg(pgid, sig):
            if sig == signal.SIGKILL:
                seen["leader"] = pgid
                real_killpg(pgid, sig)  # ESRCH: the group does not exist yet
                attempt.write_text("attempted")
                return None
            return real_killpg(pgid, sig)

        def recording_kill(pid, sig):
            if (sig == signal.SIGKILL and seen["leader"] == pid):
                end = time.monotonic() + 5
                while not group_created.exists() and time.monotonic() < end:
                    time.sleep(0.001)
            return real_kill(pid, sig)

        survivor = None
        try:
            with mock.patch.object(pi.os, "setsid", delaying_setsid), \
                    mock.patch.object(pi.os, "killpg", recording_killpg), \
                    mock.patch.object(pi.os, "kill", recording_kill):
                outcome = self.run_isolated(
                    lambda context, state, limits: returned_observation(state),
                    limits=Limits(max_seconds=0.2),
                )
            self.assertEqual(outcome.abort, pi.ABORT_DEADLINE)
            self.assertFalse(survivor_pid.exists())
        finally:
            if survivor_pid.exists():
                survivor = int(survivor_pid.read_text())
                try:
                    os.kill(survivor, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_group_stop_freezes_and_confirms_before_signalling_the_group(self):
        # R-02: the fork-to-setsid race is closed by confirming the leader
        # cannot run before the group id is trusted.
        events = []

        def record(kind, pid, sig):
            events.append((kind, pid, sig))

        def fake_getpgid(pid):
            events.append(("getpgid", pid, None))
            return pid

        def fake_state(pid):
            events.append(("state", pid, None))
            return "running"

        def fake_frozen(pid):
            events.append(("frozen", pid, None))
            return "frozen"

        with mock.patch.object(pi.os, "kill", side_effect=lambda p, s: record("kill", p, s)), \
                mock.patch.object(pi.os, "killpg", side_effect=lambda p, s: record("killpg", p, s)), \
                mock.patch.object(pi.os, "getpgid", side_effect=fake_getpgid), \
                mock.patch.object(pi, "_leader_state", side_effect=fake_state), \
                mock.patch.object(pi, "_leader_frozen", side_effect=fake_frozen), \
                mock.patch.object(pi, "_reap_bounded", return_value=0):
            self.assertEqual(pi._stop_group_and_reap(4242), (0, True))

        self.assertEqual(events[0], ("state", 4242, None))
        self.assertLess(
            events.index(("state", 4242, None)),
            events.index(("kill", 4242, signal.SIGSTOP)),
        )
        self.assertLess(
            events.index(("frozen", 4242, None)),
            events.index(("getpgid", 4242, None)),
        )
        self.assertLess(
            events.index(("killpg", 4242, signal.SIGKILL)),
            events.index(("kill", 4242, signal.SIGKILL)),
        )

    def test_an_unconfirmed_leader_is_never_safe_cleanup(self):
        # R-02: if the freeze cannot be confirmed, the teardown stays
        # fail-closed even when the group query looks empty.
        with mock.patch.object(pi.os, "kill"), \
                mock.patch.object(pi.os, "killpg"), \
                mock.patch.object(pi.os, "getpgid", return_value=os.getpgrp()), \
                mock.patch.object(pi, "_leader_state", return_value="running"), \
                mock.patch.object(pi, "_leader_frozen", return_value="running"), \
                mock.patch.object(pi, "_reap_bounded", return_value=0), \
                mock.patch.object(pi, "_child_state", return_value="running"), \
                mock.patch.object(pi, "_await_group_gone", return_value=True):
            status, confirmed = pi._stop_group_and_reap(4242)
            self.assertEqual(status, 0)
            self.assertFalse(confirmed)
            self.assertFalse(pi._teardown_after_fork(4242))

    def test_group_is_never_signalled_when_the_leader_leads_none(self):
        # R-02: before setsid the id names no group -- never fall back to the
        # parent's own group.
        with mock.patch.object(pi.os, "kill"), \
                mock.patch.object(pi.os, "killpg") as killpg, \
                mock.patch.object(pi.os, "getpgid", return_value=os.getpgrp()), \
                mock.patch.object(pi, "_leader_frozen", return_value=True), \
                mock.patch.object(pi, "_reap_bounded", return_value=0):
            pi._stop_group_and_reap(4242)
        killpg.assert_not_called()

    def test_leader_state_distinguishes_ownership_loss(self):
        with mock.patch.object(pi.os, "waitid", side_effect=ChildProcessError):
            self.assertEqual(pi._leader_state(4242), "lost")
        with mock.patch.object(pi.os, "waitid", return_value=None):
            self.assertEqual(pi._leader_state(4242), "running")
        with mock.patch.object(pi.os, "waitid", return_value=object()):
            self.assertEqual(pi._leader_state(4242), "done")
        with mock.patch.object(pi.os, "waitid", side_effect=OSError("probe")):
            self.assertEqual(pi._leader_state(4242), "unknown")

    def test_lost_pid_ownership_sends_no_signal(self):
        # R-03: ECHILD means the PID may be reused -- never touch it again.
        with mock.patch.object(pi.os, "waitid", side_effect=ChildProcessError), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "killpg") as killpg:
            self.assertEqual(pi._stop_group_and_reap(4242), (None, False))
        kill.assert_not_called()
        killpg.assert_not_called()

    def test_unknown_ownership_after_stop_sends_no_further_signal(self):
        # R-04: an ownership answer of "unknown" after SIGSTOP must not fall
        # through to getpgid/killpg/kill like a mere timeout does.
        signals = []

        def record_kill(pid, sig):
            signals.append(sig)

        with mock.patch.object(pi.os, "kill", side_effect=record_kill), \
                mock.patch.object(pi.os, "killpg") as killpg, \
                mock.patch.object(pi.os, "getpgid") as getpgid, \
                mock.patch.object(pi, "_leader_state", return_value="running"), \
                mock.patch.object(pi, "_leader_frozen", return_value="unknown"):
            self.assertEqual(pi._stop_group_and_reap(4242), (None, False))
        self.assertEqual(signals, [signal.SIGSTOP])
        killpg.assert_not_called()
        getpgid.assert_not_called()

    def test_leader_frozen_distinguishes_timeout_from_unknown(self):
        with mock.patch.object(pi, "_leader_state", side_effect=["running", "unknown"]):
            self.assertEqual(pi._leader_frozen(4242), "unknown")
        with mock.patch.object(pi, "_leader_state", return_value="running"), \
                mock.patch.object(pi, "_GROUP_GONE_SECONDS", -1):
            self.assertEqual(pi._leader_frozen(4242), "running")

    def test_ownership_probe_with_an_unreadable_state_sends_no_signal(self):
        # R-05: a generic waitid error proves nothing about ownership.
        with mock.patch.object(pi.os, "fork", return_value=4242), \
                mock.patch.object(pi.os, "waitid", side_effect=OSError("probe")), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "waitpid", return_value=(4242, 0)):
            self.assertFalse(pi._wait_ownership_available())
        kill.assert_not_called()

    def test_ownership_probe_timeout_is_bounded_and_never_successful(self):
        # R-05: a probe that cannot be reaped within the bound fails closed.
        with mock.patch.object(pi.os, "fork", return_value=4242), \
                mock.patch.object(pi.os, "waitid", return_value=None), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "killpg") as killpg, \
                mock.patch.object(pi.os, "waitpid", return_value=None) as waitpid, \
                mock.patch.object(pi, "_GROUP_GONE_SECONDS", -1):
            self.assertFalse(pi._wait_ownership_available())
        # R-06: the probe has not established ownership, so it must not
        # signal the numeric PID; only a bounded non-blocking reap is allowed.
        kill.assert_not_called()
        killpg.assert_not_called()
        for call in waitpid.call_args_list:
            self.assertEqual(call.args[1], os.WNOHANG)

    def test_ownership_probe_deadline_after_running_sends_no_signal(self):
        # R-07 / R-06: one real "running" observation must precede the
        # deadline, and the timeout must not become a SIGKILL. The monotonic
        # counter makes both the probe loop and the bounded reap terminate
        # deterministically (0,1 -> loop runs once; 2 -> deadline passed;
        # 3,4,5 -> the bounded WNOHANG reap gives up).
        ticks = itertools.count()

        with mock.patch.object(pi.os, "fork", return_value=4242), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "killpg") as killpg, \
                mock.patch.object(pi.os, "waitpid", return_value=(0, 0)) as waitpid, \
                mock.patch.object(
                    pi, "_leader_state", return_value="running"
                ) as leader_state, \
                mock.patch.object(
                    pi.time, "monotonic", side_effect=lambda: float(next(ticks))
                ):
            self.assertFalse(pi._wait_ownership_available())

        leader_state.assert_called_once_with(4242)
        kill.assert_not_called()
        killpg.assert_not_called()
        for call in waitpid.call_args_list:
            self.assertEqual(call.args[1], os.WNOHANG)

    def test_leader_state_retries_an_interrupted_probe(self):
        with mock.patch.object(
            pi.os, "waitid", side_effect=[InterruptedError, object()]
        ):
            self.assertEqual(pi._leader_state(4242), "done")

    def test_supported_requires_a_single_threaded_parent(self):
        release = threading.Event()
        worker = threading.Thread(target=release.wait)
        worker.start()
        try:
            self.assertFalse(pi.process_isolation_supported())
        finally:
            release.set()
            worker.join()

    def test_ownership_probe_refuses_a_sigchld_ignored_child(self):
        # R-03: an auto-reaping disposition is refused before any fork.
        with mock.patch.object(
            pi.signal, "getsignal", return_value=pi.signal.SIG_IGN
        ), mock.patch.object(pi.os, "fork") as fork:
            self.assertFalse(pi._wait_ownership_available())
        fork.assert_not_called()

    def test_ownership_probe_refuses_when_the_probe_was_reaped_elsewhere(self):
        # R-03: ECHILD on the probe means SA_NOCLDWAIT or another reaper.
        with mock.patch.object(pi.os, "fork", return_value=4242), \
                mock.patch.object(pi.os, "waitid", side_effect=ChildProcessError), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "waitpid", side_effect=ChildProcessError):
            self.assertFalse(pi._wait_ownership_available())
        kill.assert_not_called()

    def test_ownership_probe_accepts_an_owned_child(self):
        with mock.patch.object(pi.os, "fork", return_value=4242), \
                mock.patch.object(pi.os, "waitid", return_value=object()), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "waitpid", return_value=(4242, 0)) as waitpid:
            self.assertTrue(pi._wait_ownership_available())
        kill.assert_not_called()
        waitpid.assert_called_once_with(4242, os.WNOHANG)

    def test_ownership_refusal_prevents_execution(self):
        marker = self.tmp / "executor-ran"

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        with mock.patch.object(pi, "_wait_ownership_available", return_value=False):
            outcome = self.run_isolated(executor)
        self.assertEqual(outcome.abort, pi.ABORT_UNAVAILABLE)
        self.assertFalse(marker.exists())
        self.assertIsNone(outcome.process_group)

    def test_a_lost_child_is_never_signalled_during_teardown(self):
        # ECHILD means the PID may already be reused: the teardown may query
        # the group but must never send a signal to the numeric PID.
        with mock.patch.object(pi, "_child_state", return_value="running"), \
                mock.patch.object(pi, "_leader_state", return_value="lost"), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "killpg") as killpg, \
                mock.patch.object(pi, "_await_group_gone", return_value=True):
            self.assertFalse(pi._teardown_after_fork(4242))
        kill.assert_not_called()
        killpg.assert_not_called()

    def test_teardown_of_a_gone_child_signals_nothing(self):
        with mock.patch.object(pi, "_child_state", return_value="gone"), \
                mock.patch.object(pi, "_await_group_gone", return_value=True), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "killpg") as killpg:
            self.assertTrue(pi._teardown_after_fork(4242))
        kill.assert_not_called()
        killpg.assert_not_called()

    def test_an_esrch_from_the_stop_ends_the_teardown(self):
        # R-01: ESRCH on SIGSTOP confirms the PID is gone; nothing may be
        # sent to it afterwards (no freeze probe, no group probe, no kill).
        with mock.patch.object(pi, "_leader_state", return_value="running"), \
                mock.patch.object(pi.os, "kill",
                                  side_effect=ProcessLookupError) as kill, \
                mock.patch.object(pi, "_leader_frozen") as frozen, \
                mock.patch.object(pi.os, "getpgid") as getpgid, \
                mock.patch.object(pi.os, "killpg") as killpg, \
                mock.patch.object(pi, "_reap_bounded", return_value=None):
            self.assertEqual(pi._stop_group_and_reap(4242), (None, False))
        self.assertEqual(
            [call.args[1] for call in kill.call_args_list], [signal.SIGSTOP]
        )
        frozen.assert_not_called()
        getpgid.assert_not_called()
        killpg.assert_not_called()

    def test_an_esrch_from_the_group_probe_sends_no_leader_kill(self):
        # R-01: getpgid answering ESRCH means the leader disappeared; the
        # direct SIGKILL must not follow the confirmed answer.
        with mock.patch.object(pi, "_leader_state", return_value="running"), \
                mock.patch.object(pi, "_leader_frozen", return_value="frozen"), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "getpgid",
                                  side_effect=ProcessLookupError), \
                mock.patch.object(pi, "_reap_bounded", return_value=None):
            self.assertEqual(pi._stop_group_and_reap(4242), (None, True))
        self.assertEqual(
            [call.args[1] for call in kill.call_args_list], [signal.SIGSTOP]
        )

    def test_an_esrch_from_the_group_kill_sends_no_leader_kill(self):
        # R-01: killpg answering ESRCH confirms the group (and therefore its
        # unreaped leader) is gone; the direct SIGKILL must not follow.
        with mock.patch.object(pi, "_leader_state", return_value="running"), \
                mock.patch.object(pi, "_leader_frozen", return_value="frozen"), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "getpgid", return_value=4242), \
                mock.patch.object(pi.os, "killpg",
                                  side_effect=ProcessLookupError), \
                mock.patch.object(pi, "_reap_bounded", return_value=None):
            self.assertEqual(pi._stop_group_and_reap(4242), (None, True))
        self.assertEqual(
            [call.args[1] for call in kill.call_args_list], [signal.SIGSTOP]
        )

    def test_an_unreadable_group_reproves_ownership_before_the_leader_kill(self):
        # R-01: when getpgid cannot answer, ownership is queried again before
        # the direct kill; a lost/unknown answer sends nothing.
        with mock.patch.object(
                    pi, "_leader_state", side_effect=["running", "lost"]), \
                mock.patch.object(pi, "_leader_frozen", return_value="frozen"), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "getpgid", side_effect=OSError("probe")), \
                mock.patch.object(pi, "_reap_bounded", return_value=None):
            self.assertEqual(pi._stop_group_and_reap(4242), (None, True))
        self.assertEqual(
            [call.args[1] for call in kill.call_args_list], [signal.SIGSTOP]
        )

    def test_an_already_done_leader_is_not_stopped_again(self):
        # R-01: a stopped/exited leader cannot run, so SIGSTOP is redundant;
        # the group is still cleaned up for same-group survivors.
        with mock.patch.object(pi, "_leader_state", return_value="done"), \
                mock.patch.object(pi.os, "kill") as kill, \
                mock.patch.object(pi.os, "getpgid", return_value=4242), \
                mock.patch.object(pi.os, "killpg") as killpg, \
                mock.patch.object(pi, "_reap_bounded", return_value=0):
            self.assertEqual(pi._stop_group_and_reap(4242), (0, True))
        self.assertEqual(
            [call.args[1] for call in kill.call_args_list], [signal.SIGKILL]
        )
        killpg.assert_called_once_with(4242, signal.SIGKILL)

    # -- mediated enforcement on the formal call path (R-01/R-02/R-03) -----

    def test_isolation_path_refuses_an_unmarked_executor(self):
        outcome = pi.ProcessIsolation().run(
            executor=lambda context, state, limits: returned_observation(state),
            state=entry_state(),
            limits=Limits(max_seconds=SHORT),
        )
        self.assertEqual(outcome.abort, pi.ABORT_EXECUTOR_UNMARKED)
        self.assertIsNone(outcome.process_group)

    def test_isolation_path_refuses_genuine_execution(self):
        executor = runner.GenuineExecutor(
            lambda state, limits: observation(state),
            charge_hook=object(),
            mmio_guard=object(),
        )
        outcome = pi.ProcessIsolation().run(
            executor=executor,
            state=entry_state(),
            limits=Limits(max_seconds=SHORT),
        )
        self.assertEqual(outcome.abort, pi.ABORT_GENUINE_DISABLED)
        self.assertIsNone(outcome.process_group)

    def test_mediated_child_applies_entry_preflight(self):
        marker = self.tmp / "executor-ran"

        def executor(machine, charge, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        outcome = self.run_mediated(
            executor, state=entry_state(mpr=(0, 0, 0, 0, 0, 0, 0, 0))
        )
        self.assertEqual(outcome.abort, "MPR1_NOT_WORK_RAM")
        # The refusal precedes the call: a child-side file is real evidence.
        self.assertFalse(marker.exists())
        self.assert_group_gone(outcome)

    def test_mediated_child_blocks_forbidden_mmio(self):
        def executor(machine, charge, state, limits):
            machine.write(0x1802, 0xFF)
            return returned_observation(state)

        outcome = self.run_mediated(executor)
        self.assertEqual(outcome.abort, "MMIO_FORBIDDEN")
        self.assert_group_gone(outcome)

    def test_mediated_child_enforces_the_budget(self):
        policy = MediatingPolicy(limit=5)

        def executor(machine, charge, state, limits):
            total = 0
            for index in range(100000):
                total += index
            return returned_observation(state, instructions=total)

        outcome = self.run_mediated(executor, policy=policy)
        self.assertEqual(outcome.abort, "BUDGET_INSTRUCTIONS")
        self.assert_group_gone(outcome)

    def test_mediated_child_refuses_a_lost_trace(self):
        def executor(machine, charge, state, limits):
            sys.settrace(None)
            total = sum(range(10))
            return returned_observation(state, instructions=total)

        outcome = self.run_mediated(executor)
        self.assertEqual(outcome.abort, "INSTRUCTION_TRACE_LOST")
        self.assert_group_gone(outcome)

    def test_mediated_child_uses_the_meter_count_not_the_self_report(self):
        def executor(machine, charge, state, limits):
            return returned_observation(state, instructions=1_000_000)

        outcome = self.run_mediated(executor)
        self.assertIsNone(outcome.abort)
        self.assertLess(outcome.observation.instructions, 1_000_000)
        self.assertEqual(
            outcome.report()["instructions"], outcome.observation.instructions
        )
        self.assert_group_gone(outcome)

    def test_parent_rechecks_every_reported_mmio_write(self):
        state = entry_state()
        payload = self.record_payload(
            state, mmio_writes=((0x1802, 1),), charged=0
        )
        observation_value, abort = pi._decode_payload(
            payload, state, Limits(), MediatingPolicy(), PERMIT
        )
        self.assertIsNotNone(observation_value)
        self.assertEqual(abort, "MMIO_FORBIDDEN")

    def test_parent_refuses_a_charge_that_disagrees_with_the_report(self):
        state = entry_state()
        payload = self.record_payload(state, instructions=0, charged=5)
        _observation, abort = pi._decode_payload(
            payload, state, Limits(), MediatingPolicy(), PERMIT
        )
        self.assertEqual(abort, pi.ABORT_INSTRUCTION_MISMATCH)

    def test_parent_refuses_a_charge_over_the_limit(self):
        state = entry_state()
        limits = Limits(max_instructions=10)
        payload = self.record_payload(state, instructions=11, charged=11)
        _observation, abort = pi._decode_payload(
            payload, state, limits, MediatingPolicy(), PERMIT
        )
        self.assertEqual(abort, pi.ABORT_INSTRUCTION_LIMIT)

    def test_parent_refuses_a_missing_charge_in_mediated_mode(self):
        state = entry_state()
        payload = self.record_payload(state, instructions=0, charged=None)
        _observation, abort = pi._decode_payload(
            payload, state, Limits(), MediatingPolicy(), PERMIT
        )
        self.assertEqual(abort, pi.ABORT_MALFORMED)

    def test_parent_refuses_an_entry_that_does_not_match_the_permit(self):
        state = entry_state()
        other = replace(PERMIT, slot=SLOT + 1)
        payload = self.record_payload(state, charged=0)
        _observation, abort = pi._decode_payload(
            payload, state, Limits(), MediatingPolicy(), other
        )
        self.assertEqual(abort, pi.ABORT_ENTRY_MISMATCH)

    def test_parent_maps_an_unknown_child_code_to_a_fixed_token(self):
        state = entry_state()
        payload = self.record_payload(state, charged=0, abort="NOT_A_REAL_CODE")
        observation_value, abort = pi._decode_payload(
            payload, state, Limits(), MediatingPolicy(), PERMIT
        )
        self.assertIsNone(abort)
        self.assertEqual(observation_value.abort, "ABORT")

    def test_parent_refuses_an_incomplete_mediated_record(self):
        state = entry_state()
        header = pi._HEADER
        # A result with no charged field is incomplete in mediated mode.
        record = pi._encode_result(observation(state))
        record.pop("charged", None)
        payload = header + json.dumps(record).encode("utf-8")
        _observation, abort = pi._decode_payload(
            payload, state, Limits(), MediatingPolicy(), PERMIT
        )
        self.assertEqual(abort, pi.ABORT_MALFORMED)

    def test_report_has_fixed_keys_only(self):
        outcome = self.run_isolated(
            lambda context, state, limits: returned_observation(state)
        )
        report = outcome.report()
        self.assertEqual(
            set(report),
            {
                "abort",
                "returned",
                "return_proven",
                "exit_recorded",
                "instructions",
                "mmio_writes",
                "changed_region_lengths",
            },
        )
        self.assertNotIn(str(self.tmp), repr(report))

    def test_report_sanitizes_an_unknown_abort_code(self):
        outcome = pi.ProcessOutcome(
            abort="NOT_A_CODE",
            observation=None,
            returned=False,
            return_proven=False,
            changed_region_lengths=(),
            process_group=None,
            group_gone=True,
        )
        self.assertEqual(outcome.report()["abort"], "ABORT")

    # -- daemon/reaper ownership declaration (#1306) -----------------------

    def test_a_daemon_thread_is_accepted_by_default(self):
        # The default is the pre-existing documented assumption: a daemon
        # thread is background I/O, and the kernel task table is not read.
        release = threading.Event()
        worker = threading.Thread(target=release.wait, daemon=True)
        worker.start()
        try:
            with mock.patch.object(
                pi, "_unseen_kernel_tasks",
                side_effect=AssertionError("must not be consulted"),
            ):
                self.assertTrue(pi.process_isolation_supported(
                    daemon_reaper_ownership="yes"
                ))
        finally:
            release.set()
            worker.join()

    def test_a_daemon_thread_requires_the_explicit_declaration_in_strict_mode(self):
        release = threading.Event()
        worker = threading.Thread(target=release.wait, daemon=True)
        worker.start()
        try:
            self.assertFalse(pi.process_isolation_supported(strict=True))
            self.assertFalse(pi.process_isolation_supported(
                daemon_reaper_ownership="yes", strict=True
            ))
            with mock.patch.object(pi, "_unseen_kernel_tasks", return_value=0):
                self.assertTrue(pi.process_isolation_supported(
                    daemon_reaper_ownership=pi.DAEMON_REAPER_OWNERSHIP,
                    strict=True,
                ))
        finally:
            release.set()
            worker.join()

    def test_a_non_daemon_thread_refuses_in_both_modes(self):
        release = threading.Event()
        worker = threading.Thread(target=release.wait)
        worker.start()
        try:
            self.assertFalse(pi.process_isolation_supported())
            self.assertFalse(pi.process_isolation_supported(
                daemon_reaper_ownership=pi.DAEMON_REAPER_OWNERSHIP,
                strict=True,
            ))
        finally:
            release.set()
            worker.join()

    def test_an_undeclared_daemon_thread_refuses_before_the_executor_in_strict_mode(self):
        marker = self.tmp / "executor-ran"
        release = threading.Event()
        worker = threading.Thread(target=release.wait, daemon=True)
        worker.start()
        try:
            outcome = pi.ProcessIsolation(strict=True).run(
                executor=synthetic(
                    lambda context, state, limits: marker.write_text("ran")
                ),
                state=entry_state(),
                limits=Limits(max_seconds=LONG),
            )
        finally:
            release.set()
            worker.join()
        self.assertEqual(outcome.abort, pi.ABORT_UNAVAILABLE)
        self.assertFalse(marker.exists())
        self.assertIsNone(outcome.process_group)

    def test_a_declared_daemon_thread_is_accepted_in_strict_mode(self):
        release = threading.Event()
        worker = threading.Thread(target=release.wait, daemon=True)
        worker.start()
        try:
            outcome = pi.ProcessIsolation(
                daemon_reaper_ownership=pi.DAEMON_REAPER_OWNERSHIP,
                strict=True,
            ).run(
                executor=synthetic(
                    lambda context, state, limits: returned_observation(state)
                ),
                state=entry_state(),
                limits=Limits(max_seconds=LONG),
            )
        finally:
            release.set()
            worker.join()
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        self.assert_group_gone(outcome)

    def test_the_default_run_keeps_the_background_io_assumption(self):
        # Regression for the CI failure: a live daemon thread in the host
        # process must not refuse the default boundary.
        release = threading.Event()
        worker = threading.Thread(target=release.wait, daemon=True)
        worker.start()
        try:
            outcome = pi.ProcessIsolation().run(
                executor=synthetic(
                    lambda context, state, limits: returned_observation(state)
                ),
                state=entry_state(),
                limits=Limits(max_seconds=LONG),
            )
        finally:
            release.set()
            worker.join()
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        self.assert_group_gone(outcome)

    def test_the_native_ownership_primitive_keeps_the_background_io_assumption(self):
        release = threading.Event()
        worker = threading.Thread(target=release.wait, daemon=True)
        worker.start()
        try:
            with mock.patch.object(pi, "_wait_ownership_available", return_value=True):
                self.assertTrue(pi.exclusive_wait_ownership())
                self.assertTrue(pi.process_isolation_supported())
                self.assertFalse(pi.process_isolation_supported(strict=True))
        finally:
            release.set()
            worker.join()

    def test_an_invalid_declaration_is_rejected(self):
        for bad in ("", "yes", 1, object()):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    pi.ProcessIsolation(daemon_reaper_ownership=bad)

    def test_an_invalid_strict_flag_is_rejected(self):
        for bad in (None, 1, "yes", object()):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    pi.ProcessIsolation(strict=bad)

    def test_an_unrepresented_kernel_task_refuses_in_strict_mode(self):
        main = threading.main_thread()
        with mock.patch.object(pi.os, "listdir", return_value=["1", "2", "3"]), \
                mock.patch.object(pi.threading, "enumerate", return_value=[main]):
            self.assertEqual(pi._unseen_kernel_tasks(), 2)
            self.assertTrue(pi._no_competing_reaper_thread())
            self.assertFalse(pi._no_competing_reaper_thread(strict=True))

    def test_an_unrepresented_kernel_task_refuses_the_strict_run_path(self):
        marker = self.tmp / "executor-ran"

        def executor(context, state, limits):
            marker.write_text("ran")
            return returned_observation(state)

        with mock.patch.object(pi, "_unseen_kernel_tasks", return_value=1):
            refused = pi.ProcessIsolation(strict=True).run(
                executor=synthetic(executor),
                state=entry_state(),
                limits=Limits(max_seconds=LONG),
            )
        self.assertEqual(refused.abort, pi.ABORT_UNAVAILABLE)
        self.assertFalse(marker.exists())
        self.assertIsNone(refused.process_group)

        # The default contract is unchanged: the task table is not consulted.
        with mock.patch.object(
            pi, "_unseen_kernel_tasks",
            side_effect=AssertionError("must not be consulted"),
        ):
            accepted = pi.ProcessIsolation().run(
                executor=synthetic(executor),
                state=entry_state(),
                limits=Limits(max_seconds=LONG),
            )
        self.assertIsNone(accepted.abort)
        self.assertTrue(accepted.returned)
        self.assert_group_gone(accepted)

    def test_an_inconsistent_task_snapshot_refuses_in_strict_mode(self):
        # /proc listed one task but enumerate() reports two live threads: the
        # snapshot disagrees, which is not evidence that no unseen task exists.
        main = threading.main_thread()
        other = mock.Mock(is_alive=lambda: True, daemon=True)
        with mock.patch.object(pi.os, "listdir", return_value=["1"]), \
                mock.patch.object(pi.threading, "enumerate",
                                  return_value=[main, other]):
            self.assertEqual(pi._unseen_kernel_tasks(), -1)
            self.assertFalse(pi._no_competing_reaper_thread(strict=True))

    def test_an_unavailable_task_table_is_a_documented_limitation(self):
        with mock.patch.object(pi.os, "listdir", side_effect=OSError("no proc")):
            self.assertIsNone(pi._unseen_kernel_tasks())
        with mock.patch.object(pi.os, "listdir", side_effect=OSError("no proc")), \
                mock.patch.object(pi.threading, "enumerate",
                                  return_value=[threading.main_thread()]):
            self.assertTrue(pi._no_competing_reaper_thread(strict=True))


if __name__ == "__main__":
    unittest.main()
