"""Host-only tests for the persistent nonce store (Issue #1305).

Synthetic only: temporary SQLite files, a fake clock and ephemeral nonces. No
test reads ``./rom``, touches real media or runs a reference callee. A nonce
here is fabricated test data, never an Owner approval.
"""
import multiprocessing
import os
import signal
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import nonce_store  # noqa: E402
from refobs.contract import Refused  # noqa: E402

NAMESPACE = "test-approval-source"
NONCE = "1" * 64
NONCE_2 = "2" * 64
NOT_AFTER = 1010.0


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class _FixedClock:
    """Picklable clock for child processes."""

    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def _consume_worker(path, namespace, nonce, not_after, start, results):
    store = nonce_store.NonceStore(
        path, namespace=namespace, clock=_FixedClock(1000.0)
    )
    start.wait()
    try:
        outcome = store.consume(nonce, not_after=not_after)
    except BaseException as exc:  # reported as a class name, never a message
        outcome = type(exc).__name__
    results.put(outcome)


def _consume_then_kill(path, namespace, nonce, not_after):
    store = nonce_store.NonceStore(
        path, namespace=namespace, clock=_FixedClock(1000.0)
    )
    if store.consume(nonce, not_after=not_after) is not True:
        raise SystemExit(1)
    os.kill(os.getpid(), signal.SIGKILL)


class NonceStoreCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "nonces.sqlite3"
        self.clock = FakeClock()

    def store(self, **overrides):
        values = dict(namespace=NAMESPACE, clock=self.clock)
        values.update(overrides)
        return nonce_store.NonceStore(self.path, **values)

    def assert_refused(self, code, call):
        with self.assertRaises(Refused) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)


class ConsumptionTests(NonceStoreCase):
    def test_first_consumption_wins_and_duplicates_lose(self):
        store = self.store()
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), False)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER + 100), False)

    def test_consumption_survives_a_process_restart(self):
        self.store().consume(NONCE, not_after=NOT_AFTER)
        restarted = self.store()
        self.assertIs(restarted.consume(NONCE, not_after=NOT_AFTER), False)
        self.assertIs(restarted.consume(NONCE_2, not_after=NOT_AFTER), True)

    def test_another_namespace_cannot_consume_this_sources_nonce(self):
        first = self.store(namespace="source-a")
        second = self.store(namespace="source-b")
        self.assertIs(first.consume(NONCE, not_after=NOT_AFTER), True)
        self.assertIs(second.consume(NONCE, not_after=NOT_AFTER), True)
        self.assertIs(first.consume(NONCE, not_after=NOT_AFTER), False)
        self.assertIs(second.consume(NONCE, not_after=NOT_AFTER), False)

    def test_unconfigured_store_refuses(self):
        for store in (
            nonce_store.NonceStore.unconfigured(),
            nonce_store.NonceStore(self.path),
            nonce_store.NonceStore(namespace=NAMESPACE),
        ):
            with self.subTest(store=store):
                self.assert_refused(
                    "NONCE_STORE_UNAVAILABLE",
                    lambda store=store: store.consume(NONCE, not_after=NOT_AFTER),
                )

    def test_invalid_inputs_refuse_without_touching_the_store(self):
        store = self.store()
        cases = (
            ("NONCE_STORE_NONCE_INVALID", lambda: store.consume("xyz", not_after=NOT_AFTER)),
            ("NONCE_STORE_EXPIRY_INVALID", lambda: store.consume(NONCE, not_after=1000.0)),
            ("NONCE_STORE_EXPIRY_INVALID", lambda: store.consume(NONCE, not_after=float("nan"))),
        )
        for code, call in cases:
            with self.subTest(code=code):
                self.assert_refused(code, call)
        self.assertFalse(self.path.exists())

    def test_a_non_finite_clock_refuses(self):
        store = self.store(clock=lambda: float("inf"))
        self.assert_refused(
            "NONCE_STORE_CLOCK_INVALID",
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )

    def test_constructor_validates_its_configuration(self):
        cases = {
            "NONCE_STORE_NAMESPACE_INVALID": lambda: nonce_store.NonceStore(
                self.path, namespace="../escape"
            ),
            "NONCE_STORE_CLOCK_INVALID": lambda: nonce_store.NonceStore(
                self.path, namespace=NAMESPACE, clock=None
            ),
            "NONCE_STORE_RETENTION_INVALID": lambda: nonce_store.NonceStore(
                self.path, namespace=NAMESPACE, retention_seconds=-1
            ),
            "NONCE_STORE_TIMEOUT_INVALID": lambda: nonce_store.NonceStore(
                self.path, namespace=NAMESPACE, busy_timeout_ms=True
            ),
            "NONCE_STORE_PATH_INVALID": lambda: nonce_store.NonceStore(
                "", namespace=NAMESPACE
            ),
        }
        for code, call in cases.items():
            with self.subTest(code=code):
                self.assert_refused(code, call)

    def test_errors_never_include_the_nonce_or_path(self):
        store = self.store(clock=lambda: float("nan"))
        try:
            store.consume(NONCE, not_after=NOT_AFTER)
        except Refused as exc:
            text = str(exc)
        else:  # pragma: no cover - the call must refuse
            self.fail("expected a refusal")
        self.assertNotIn(NONCE, text)
        self.assertNotIn(str(self.path), text)


class RetentionTests(NonceStoreCase):
    def test_a_nonce_is_kept_until_its_approval_expires(self):
        store = self.store()
        store.consume(NONCE, not_after=NOT_AFTER)
        self.clock.advance(5)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), False)
        self.clock.now = NOT_AFTER
        # At the boundary the approval is already invalid, so the store refuses
        # to record (or re-record) it instead of pruning it immediately.
        self.assert_refused(
            "NONCE_STORE_EXPIRY_INVALID",
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )
        self.clock.advance(1)
        # The approval can no longer be valid, so pruning is safe; the row is
        # gone and a fresh use is possible (the authority refuses the expired
        # approval before it ever reaches the store).
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER + 190), True)

    def test_retention_grace_delays_pruning(self):
        store = self.store(retention_seconds=100.0)
        store.consume(NONCE, not_after=NOT_AFTER)
        self.clock.now = NOT_AFTER + 50
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER + 100), False)
        self.clock.now = NOT_AFTER + 101
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER + 190), True)


class FailureTests(NonceStoreCase):
    def test_corrupted_store_fails_closed(self):
        self.path.write_bytes(b"this is not a sqlite database")
        self.assert_refused(
            "NONCE_STORE_CORRUPT",
            lambda: self.store().consume(NONCE, not_after=NOT_AFTER),
        )

    def test_write_failure_fails_closed(self):
        if os.geteuid() == 0:
            self.skipTest("root ignores directory permissions")
        store = self.store()
        store.consume(NONCE, not_after=NOT_AFTER)
        os.chmod(self._tmp.name, 0o500)
        self.addCleanup(os.chmod, self._tmp.name, 0o700)
        self.assert_refused(
            "NONCE_STORE_UNAVAILABLE",
            lambda: self.store().consume(NONCE_2, not_after=NOT_AFTER),
        )

    def test_missing_parent_directory_fails_closed(self):
        path = Path(self._tmp.name) / "missing" / "nonces.sqlite3"
        store = nonce_store.NonceStore(
            path, namespace=NAMESPACE, clock=self.clock
        )
        self.assert_refused(
            "NONCE_STORE_UNAVAILABLE",
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )


class ConcurrencyTests(NonceStoreCase):
    def setUp(self):
        super().setUp()
        try:
            self._ctx = multiprocessing.get_context("fork")
        except ValueError:  # pragma: no cover - non-Linux host
            self.skipTest("fork start method is required for the process tests")

    def test_concurrent_processes_yield_exactly_one_winner(self):
        for round_index in range(3):
            with self.subTest(round=round_index):
                path = Path(self._tmp.name) / ("round-%d.sqlite3" % round_index)
                start = self._ctx.Event()
                results = self._ctx.Queue()
                processes = [
                    self._ctx.Process(
                        target=_consume_worker,
                        args=(str(path), NAMESPACE, NONCE, NOT_AFTER, start, results),
                    )
                    for _ in range(8)
                ]
                for process in processes:
                    process.start()
                start.set()
                for process in processes:
                    process.join(timeout=20)
                    self.assertEqual(process.exitcode, 0)
                outcomes = [results.get(timeout=5) for _ in processes]
                self.assertEqual(outcomes.count(True), 1, outcomes)
                self.assertEqual(outcomes.count(False), 7, outcomes)

    def test_kill_9_after_commit_keeps_the_nonce_consumed(self):
        process = self._ctx.Process(
            target=_consume_then_kill,
            args=(str(self.path), NAMESPACE, NONCE, NOT_AFTER),
        )
        process.start()
        process.join(timeout=20)
        self.assertEqual(process.exitcode, -signal.SIGKILL)
        self.assertIs(self.store().consume(NONCE, not_after=NOT_AFTER), False)

    def test_concurrent_threads_yield_exactly_one_winner(self):
        store = self.store()
        barrier = threading.Barrier(8)
        results = []
        results_lock = threading.Lock()

        def worker():
            barrier.wait()
            outcome = store.consume(NONCE, not_after=NOT_AFTER)
            with results_lock:
                results.append(outcome)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        self.assertEqual(results.count(True), 1, results)
        self.assertEqual(results.count(False), 7, results)


if __name__ == "__main__":
    unittest.main()
