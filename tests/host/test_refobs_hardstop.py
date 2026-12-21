"""Host tests for the reference-observation hard deadline (Lane A, #173/#1289).

Synthetic only: a busy loop and sub-second timers on the main thread. No test
reads ``./rom``, runs an emulator or executes a reference BIOS.
"""
import signal
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import hardstop  # noqa: E402
from refobs.contract import Refused  # noqa: E402
from refobs.hardstop import HardDeadline  # noqa: E402


def previous_handler(signum, frame):
    """Stand-in for a handler installed by the caller."""


class HardDeadlineTests(unittest.TestCase):
    def setUp(self):
        self._saved_handler = signal.getsignal(signal.SIGALRM)
        self._saved_timer = signal.setitimer(signal.ITIMER_REAL, 0)

    def tearDown(self):
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, self._saved_handler)
        if self._saved_timer[0] > 0 or self._saved_timer[1] > 0:
            signal.setitimer(signal.ITIMER_REAL, *self._saved_timer)

    def busy_wait(self, ceiling=1.0):
        """Non-cooperating loop; the ceiling only keeps a broken run from hanging."""
        start = time.monotonic()
        while time.monotonic() - start < ceiling:
            pass

    def test_busy_loop_is_interrupted_and_expired(self):
        deadline = HardDeadline(0.05)
        with self.assertRaises(hardstop.HardStopTimeout):
            with deadline:
                self.busy_wait()
        self.assertTrue(deadline.expired)

    def test_hard_stop_timeout_is_a_base_exception(self):
        self.assertTrue(issubclass(hardstop.HardStopTimeout, BaseException))
        self.assertFalse(issubclass(hardstop.HardStopTimeout, Exception))

    def test_a_swallowed_timeout_is_raised_again(self):
        deadline = HardDeadline(0.05)
        caught = []

        def swallow_once():
            try:
                self.busy_wait()
            except BaseException:
                caught.append(True)
                self.busy_wait(ceiling=0.3)

        with self.assertRaises(hardstop.HardStopTimeout):
            with deadline:
                swallow_once()
        self.assertEqual(caught, [True])
        self.assertTrue(deadline.expired)

    def test_normal_block_completes_without_expiry_or_timer(self):
        deadline = HardDeadline(5)
        with deadline as entered:
            self.assertIs(entered, deadline)
            self.assertFalse(deadline.expired)
        self.assertFalse(deadline.expired)
        self.assertEqual(signal.setitimer(signal.ITIMER_REAL, 0), (0.0, 0.0))
        self.assertIs(signal.getsignal(signal.SIGALRM), self._saved_handler)

    def test_previous_handler_and_pending_timer_are_restored(self):
        signal.signal(signal.SIGALRM, previous_handler)
        signal.setitimer(signal.ITIMER_REAL, 10.0)
        with HardDeadline(0.05):
            pass
        self.assertIs(signal.getsignal(signal.SIGALRM), previous_handler)
        remaining, interval = signal.setitimer(signal.ITIMER_REAL, 0)
        self.assertGreater(remaining, 0)
        self.assertLessEqual(remaining, 10.0)
        self.assertEqual(interval, 0.0)

    def test_timeout_restores_handler_and_cancels_timer(self):
        signal.signal(signal.SIGALRM, previous_handler)
        with self.assertRaises(hardstop.HardStopTimeout):
            with HardDeadline(0.05):
                self.busy_wait()
        self.assertIs(signal.getsignal(signal.SIGALRM), previous_handler)
        self.assertEqual(signal.setitimer(signal.ITIMER_REAL, 0), (0.0, 0.0))

    def test_elapsed_and_exceeded_from_the_clock_before_the_signal(self):
        now = [100.0]
        deadline = HardDeadline(0.5, clock=lambda: now[0])
        # 0 before enter, and not exceeded merely because the object exists.
        self.assertEqual(deadline.elapsed, 0.0)
        self.assertFalse(deadline.exceeded)
        with deadline:
            now[0] += 0.25
            self.assertAlmostEqual(deadline.elapsed, 0.25)
            self.assertFalse(deadline.exceeded)
            # The clock passes the limit while no SIGALRM has fired yet.
            now[0] += 0.30
            self.assertGreaterEqual(deadline.elapsed, 0.5)
            self.assertTrue(deadline.exceeded)
            self.assertFalse(deadline.expired)

    def test_elapsed_is_frozen_when_the_block_ends(self):
        # R-post-01: post-block work must not be charged to the deadline.
        now = [100.0]
        deadline = HardDeadline(1.0, clock=lambda: now[0])
        with deadline:
            now[0] += 0.4
        now[0] += 10.0
        self.assertAlmostEqual(deadline.elapsed, 0.4)
        self.assertFalse(deadline.exceeded)
        self.assertFalse(deadline.expired)

    def test_reentering_the_same_deadline_restarts_the_clock(self):
        now = [100.0]
        deadline = HardDeadline(1.0, clock=lambda: now[0])
        with deadline:
            now[0] += 0.4
        with deadline:
            now[0] += 2.0
            self.assertAlmostEqual(deadline.elapsed, 2.0)
            self.assertTrue(deadline.exceeded)

    def test_late_handler_call_after_exit_is_inert(self):
        signal.signal(signal.SIGALRM, previous_handler)
        deadline = HardDeadline(5)
        with deadline:
            pass
        self.assertFalse(deadline.expired)
        self.assertFalse(hardstop._ACTIVE)
        # A signal that arrives late must neither re-arm the timer nor raise.
        self.assertIsNone(deadline._handle(signal.SIGALRM, None))
        self.assertFalse(deadline.expired)
        self.assertFalse(hardstop._ACTIVE)
        self.assertIs(signal.getsignal(signal.SIGALRM), previous_handler)
        self.assertEqual(signal.setitimer(signal.ITIMER_REAL, 0), (0.0, 0.0))

    def test_a_signal_delivered_during_teardown_is_inert(self):
        # A pending SIGALRM can arrive after the timer is cancelled but before
        # the previous handler is restored. It must not re-arm the timer, raise
        # into the teardown, or leave the process-wide flag set.
        deadline = HardDeadline(5)
        real_setitimer = signal.setitimer
        zero_calls = []

        def deliver_during_teardown(which, seconds, interval=0.0):
            if seconds == 0:
                zero_calls.append(which)
                if len(zero_calls) == 2:  # the teardown cancel, not __enter__'s probe
                    signal.getsignal(signal.SIGALRM)(signal.SIGALRM, None)
            return real_setitimer(which, seconds, interval)

        try:
            with mock.patch.object(hardstop.signal, "setitimer",
                                   side_effect=deliver_during_teardown):
                with deadline:
                    pass
            leaked = hardstop._ACTIVE
        finally:
            hardstop._ACTIVE = False
        self.assertFalse(deadline.expired)
        self.assertFalse(deadline._active)
        self.assertFalse(leaked)

    def test_non_main_thread_refuses_unavailable(self):
        outcome = []

        def worker():
            try:
                with HardDeadline(5):
                    outcome.append("entered")
            except Refused as exc:
                outcome.append(exc.code)
            except BaseException as exc:  # pragma: no cover - diagnostic only
                outcome.append(type(exc).__name__)

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcome, ["HARD_STOP_UNAVAILABLE"])
        self.assertIs(signal.getsignal(signal.SIGALRM), self._saved_handler)

    def test_unavailable_setitimer_refuses_without_installing(self):
        with mock.patch.object(hardstop.signal, "setitimer", None):
            with self.assertRaises(Refused) as caught:
                with HardDeadline(5):
                    pass
        self.assertEqual(caught.exception.code, "HARD_STOP_UNAVAILABLE")
        self.assertIs(signal.getsignal(signal.SIGALRM), self._saved_handler)

    def test_invalid_seconds_raise_value_error(self):
        for seconds in (0, -1, -0.5, float("nan"), float("inf"), float("-inf"), "1", None, True):
            with self.subTest(seconds=seconds):
                with self.assertRaises(ValueError):
                    HardDeadline(seconds)

    def test_invalid_clock_raises_value_error(self):
        with self.assertRaises(ValueError):
            HardDeadline(1, clock=None)

    def test_nested_deadline_refuses(self):
        with HardDeadline(5):
            with self.assertRaises(Refused) as caught:
                with HardDeadline(5):
                    pass
        self.assertEqual(caught.exception.code, "HARD_STOP_NESTED")
        self.assertIs(signal.getsignal(signal.SIGALRM), self._saved_handler)

    def test_reentering_the_same_object_refuses(self):
        deadline = HardDeadline(5)
        with deadline:
            with self.assertRaises(Refused) as caught:
                deadline.__enter__()
        self.assertEqual(caught.exception.code, "HARD_STOP_NESTED")
        self.assertIs(signal.getsignal(signal.SIGALRM), self._saved_handler)


if __name__ == "__main__":
    unittest.main()
