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

    def stored_nonces(self, namespace=NAMESPACE):
        import sqlite3

        with sqlite3.connect(str(self.path)) as connection:
            return {
                row[0]
                for row in connection.execute(
                    "SELECT nonce FROM consumed_nonces WHERE namespace = ?",
                    (namespace,),
                )
            }

    def clock_mark(self, namespace=NAMESPACE):
        import sqlite3

        with sqlite3.connect(str(self.path)) as connection:
            row = connection.execute(
                "SELECT last_now FROM namespace_clock WHERE namespace = ?",
                (namespace,),
            ).fetchone()
        return None if row is None else row[0]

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
            "NONCE_STORE_SKEW_INVALID": lambda: nonce_store.NonceStore(
                self.path, namespace=NAMESPACE, clock_skew_seconds=-1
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
    def test_a_nonce_is_never_revived_by_a_later_expiry(self):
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
        self.clock.now = NOT_AFTER + 90
        # The later, longer-lived approval must not get a second use: the row
        # is selected before any pruning and its expiry only grows.
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER + 190), False)
        self.assertIn(NONCE, self.stored_nonces())

    def test_pruning_happens_only_after_expiry_and_never_for_a_replayed_nonce(self):
        store = self.store()
        store.consume(NONCE, not_after=NOT_AFTER)
        self.clock.now = NOT_AFTER + 1000
        # A different nonce's attempt prunes the expired row.
        self.assertIs(store.consume(NONCE_2, not_after=NOT_AFTER + 2000), True)
        self.assertNotIn(NONCE, self.stored_nonces())
        self.assertIn(NONCE_2, self.stored_nonces())

    def test_retention_grace_delays_pruning(self):
        store = self.store(retention_seconds=100.0)
        store.consume(NONCE, not_after=NOT_AFTER)
        self.clock.now = NOT_AFTER + 50
        store.consume(NONCE_2, not_after=NOT_AFTER + 500)
        self.assertIn(NONCE, self.stored_nonces())
        self.clock.now = NOT_AFTER + 101
        store.consume("3" * 64, not_after=NOT_AFTER + 500)
        self.assertNotIn(NONCE, self.stored_nonces())

    def test_after_pruning_a_reused_nonce_is_governed_by_owner_uniqueness(self):
        # Documented limit (Issue #1305 re-review): no tombstone survives
        # pruning, so a DIFFERENT approval that reuses the nonce is
        # indistinguishable from a first use. The Owner-side invariant that a
        # nonce is signed at most once is the outer guarantee.
        store = self.store()
        store.consume(NONCE, not_after=NOT_AFTER)
        self.clock.now = NOT_AFTER + 1000
        store.consume(NONCE_2, not_after=NOT_AFTER + 2000)
        self.assertNotIn(NONCE, self.stored_nonces())
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER + 2000), True)

    def test_reverse_commit_order_within_skew_is_accepted(self):
        slow = self.store(clock=lambda: 1000.0)
        fast = self.store(clock=lambda: 1000.5)
        # The faster clock commits first; the slower caller captured now earlier.
        self.assertIs(fast.consume(NONCE, not_after=2000.0), True)
        self.assertIs(slow.consume(NONCE_2, not_after=2000.0), True)
        # Beyond the bounded tolerance is still a rollback.
        self.assert_refused(
            "NONCE_STORE_CLOCK_ROLLBACK",
            lambda: slow.consume("3" * 64, not_after=2000.0, now=990.0),
        )

    def test_clock_floor_is_per_namespace(self):
        first = self.store(namespace="source-a")
        second = self.store(namespace="source-b")
        first.consume(NONCE, not_after=3000.0, now=2000.0)
        # A file-global mark would refuse this; namespaces are independent.
        self.assertIs(second.consume(NONCE, not_after=2000.0), True)

    def test_pruning_is_scoped_to_the_namespace(self):
        first = self.store(namespace="source-a")
        second = self.store(namespace="source-b")
        first.consume(NONCE, not_after=NOT_AFTER)
        self.clock.now = NOT_AFTER + 1000
        second.consume(NONCE_2, not_after=NOT_AFTER + 2000)
        self.assertIn(NONCE, self.stored_nonces("source-a"))

    def test_clock_rollback_is_refused(self):
        store = self.store()
        store.consume(NONCE, not_after=NOT_AFTER)
        self.clock.now = 900
        self.assert_refused(
            "NONCE_STORE_CLOCK_ROLLBACK",
            lambda: store.consume(NONCE_2, not_after=NOT_AFTER),
        )
        # An explicit caller clock is subject to the same high-water mark.
        self.assert_refused(
            "NONCE_STORE_CLOCK_ROLLBACK",
            lambda: store.consume(NONCE_2, not_after=NOT_AFTER, now=900),
        )
        # The caller's clock wins over the store's when it is passed: the
        # authority and the store share one source.
        self.assertIs(store.consume(NONCE_2, not_after=NOT_AFTER, now=1000), True)


class RollbackReplayTests(NonceStoreCase):
    """R-01: a clock rollback must never replay the same signed approval."""

    def assert_replay_refused(self, store, nonce=NONCE, not_after=100.0, now=99.0):
        try:
            outcome = store.consume(nonce, not_after=not_after, now=now)
        except Refused as exc:
            self.assertIn(
                exc.code,
                ("NONCE_STORE_EXPIRY_INVALID", "NONCE_STORE_CLOCK_ROLLBACK"),
            )
        else:
            self.assertIs(outcome, False)

    def reproduce(self, *, pruned=True, **store_options):
        store = self.store(**store_options)
        # A is consumed at t=90 and expires at 100.
        self.assertIs(store.consume(NONCE, not_after=100.0, now=90.0), True)
        # B at t=101 prunes A's row; the high-water mark becomes 101.
        self.assertIs(store.consume(NONCE_2, not_after=200.0, now=101.0), True)
        if pruned:
            self.assertNotIn(NONCE, self.stored_nonces())
        # The clock rolls back to 99: inside the 5s skew window.
        return store

    def test_exact_reproduction_same_signed_approval_is_refused(self):
        store = self.reproduce()
        self.assert_replay_refused(store)

    def test_same_signed_approval_reuse_is_refused(self):
        store = self.store()
        self.assertIs(store.consume(NONCE, not_after=100.0, now=90.0), True)
        self.assertIs(store.consume(NONCE, not_after=100.0, now=90.0), False)

    def test_boundary_just_before_exactly_at_and_just_after_the_skew(self):
        store = self.reproduce()
        # High-water is 101, skew 5: the accepted floor is 96.
        self.assert_refused(
            "NONCE_STORE_CLOCK_ROLLBACK",
            lambda: store.consume("4" * 64, not_after=300.0, now=95.999),
        )
        self.assertIs(store.consume("5" * 64, not_after=300.0, now=96.0), True)
        self.assertIs(store.consume("6" * 64, not_after=300.0, now=96.001), True)

    def test_reproduction_with_retention_zero(self):
        store = self.reproduce(retention_seconds=0.0)
        self.assert_replay_refused(store)

    def test_reproduction_with_non_default_retention(self):
        store = self.reproduce(pruned=False, retention_seconds=100.0)
        # The row is still retained, so the existing replay path refuses it.
        self.assert_replay_refused(store)

    def test_reproduction_with_skew_zero(self):
        store = self.reproduce(clock_skew_seconds=0.0)
        self.assert_replay_refused(store)

    def test_reproduction_after_process_restart(self):
        self.reproduce()
        self.clock.now = 99.0
        restarted = self.store()
        self.assert_replay_refused(restarted)

    def test_forward_clock_jump_then_rollback_cannot_replay(self):
        store = self.store()
        store.consume(NONCE, not_after=100.0, now=90.0)
        # A big forward jump prunes A; the mark now blocks any replay even
        # though the approval's own record would look unexpired at t=99.
        store.consume(NONCE_2, not_after=500.0, now=300.0)
        self.assert_replay_refused(store, now=99.0)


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

    def test_busy_store_fails_closed(self):
        import sqlite3

        store = self.store()
        store.consume(NONCE, not_after=NOT_AFTER)
        blocker = sqlite3.connect(str(self.path), isolation_level=None, timeout=0)
        self.addCleanup(blocker.close)
        blocker.execute("BEGIN EXCLUSIVE")
        self.addCleanup(
            lambda: blocker.execute("ROLLBACK") if blocker.in_transaction else None
        )
        self.assert_refused(
            "NONCE_STORE_BUSY",
            lambda: self.store(busy_timeout_ms=0).consume(
                NONCE_2, not_after=NOT_AFTER
            ),
        )

    def test_connect_applies_full_synchronous(self):
        import sqlite3
        from unittest import mock

        class RecordingConnection:
            def __init__(self, connection):
                self._connection = connection
                self.statements = []

            def execute(self, statement, *args):
                self.statements.append(statement)
                return self._connection.execute(statement, *args)

            def close(self):
                return self._connection.close()

        real_connect = sqlite3.connect

        def connect(*args, **kwargs):
            return RecordingConnection(real_connect(*args, **kwargs))

        with mock.patch.object(sqlite3, "connect", side_effect=connect):
            connection = self.store()._connect(sqlite3)
        self.addCleanup(connection.close)
        self.assertIn("PRAGMA synchronous = FULL", connection.statements)
        self.assertIn("PRAGMA busy_timeout = 5000", connection.statements)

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


class MemoryAnchor:
    """A test double for trusted state kept outside the SQLite file.

    It is deliberately in memory: it stands in for an Owner-controlled anchor
    (another durable system), never for a second file next to the database.
    """

    def __init__(self, generation=0):
        self.default = generation
        self.values = {}
        self.advanced = []

    def read_generation(self, namespace):
        return self.values.get(namespace, self.default)

    def advance_generation(self, namespace, generation):
        current = self.values.get(namespace, self.default)
        if generation <= current:
            raise ValueError("an anchor only moves forward")
        self.values[namespace] = generation
        self.advanced.append((namespace, generation))


class _FailingReadAnchor:
    def read_generation(self, namespace):
        raise OSError("trusted state unavailable")

    def advance_generation(self, namespace, generation):
        raise AssertionError("must not advance after a failed read")


class _FailingAdvanceAnchor(MemoryAnchor):
    def advance_generation(self, namespace, generation):
        raise OSError("trusted state unavailable")


class _ReadOnlyAnchor:
    def read_generation(self, namespace):
        return 0


class GenerationAnchorTests(NonceStoreCase):
    """Storage-rollback detection through an independent trusted anchor."""

    def test_a_restored_older_database_is_refused(self):
        anchor = MemoryAnchor()
        store = self.store(anchor=anchor)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        older = self.path.read_bytes()
        self.assertIs(store.consume(NONCE_2, not_after=NOT_AFTER), True)
        self.path.write_bytes(older)
        # A fresh object: detection comes from the anchor, not process memory.
        restarted = self.store(anchor=anchor)
        self.assert_refused(
            "NONCE_STORE_ROLLED_BACK",
            lambda: restarted.consume("3" * 64, not_after=NOT_AFTER),
        )
        self.assertEqual(anchor.read_generation(NAMESPACE), 2)
        self.assertNotIn("3" * 64, self.stored_nonces())

    def test_a_deleted_and_recreated_database_is_refused(self):
        anchor = MemoryAnchor()
        store = self.store(anchor=anchor)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        self.path.unlink()
        self.assert_refused(
            "NONCE_STORE_ROLLED_BACK",
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )
        self.assertNotIn(NONCE, self.stored_nonces())

    def test_without_an_anchor_rollback_is_not_detected(self):
        store = self.store()
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        older = self.path.read_bytes()
        self.assertIs(store.consume(NONCE_2, not_after=NOT_AFTER), True)
        self.path.write_bytes(older)
        # Documented limit: the same storage cannot tell this from a first use.
        # This is an assertion of the limit, not of any detection.
        self.assertIs(store.consume(NONCE_2, not_after=NOT_AFTER), True)

    def test_anchor_read_failure_fails_closed(self):
        store = self.store(anchor=_FailingReadAnchor())
        self.assert_refused(
            "NONCE_STORE_ANCHOR_UNAVAILABLE",
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )
        self.assertNotIn(NONCE, self.stored_nonces())

    def test_anchor_generation_must_be_a_non_negative_int(self):
        for value in (-1, 1.0, "1", True):
            with self.subTest(value=value):
                anchor = MemoryAnchor()
                anchor.values[NAMESPACE] = value
                store = self.store(anchor=anchor)
                self.assert_refused(
                    "NONCE_STORE_ANCHOR_UNAVAILABLE",
                    lambda store=store: store.consume(NONCE, not_after=NOT_AFTER),
                )

    def test_anchor_advance_failure_fails_closed_and_keeps_the_nonce_consumed(self):
        store = self.store(anchor=_FailingAdvanceAnchor())
        self.assert_refused(
            "NONCE_STORE_ANCHOR_UNAVAILABLE",
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )
        self.assertIn(NONCE, self.stored_nonces())
        # The anchor stayed behind, so later attempts refuse instead of replaying.
        self.assert_refused(
            "NONCE_STORE_ANCHOR_MISMATCH",
            lambda: store.consume(NONCE_2, not_after=NOT_AFTER),
        )

    def test_a_database_ahead_of_the_anchor_is_refused(self):
        anchor = MemoryAnchor()
        store = self.store(anchor=anchor)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        anchor.values[NAMESPACE] = 0
        self.assert_refused(
            "NONCE_STORE_ANCHOR_MISMATCH",
            lambda: store.consume(NONCE_2, not_after=NOT_AFTER),
        )

    def test_the_anchor_tracks_each_namespace_across_restarts(self):
        anchor = MemoryAnchor()
        first = self.store(namespace="source-a", anchor=anchor)
        second = self.store(namespace="source-b", anchor=anchor)
        self.assertIs(first.consume(NONCE, not_after=NOT_AFTER), True)
        self.assertIs(second.consume(NONCE, not_after=NOT_AFTER), True)
        self.assertEqual(anchor.read_generation("source-a"), 1)
        self.assertEqual(anchor.read_generation("source-b"), 1)
        restarted = self.store(namespace="source-a", anchor=anchor)
        self.assertIs(restarted.consume(NONCE, not_after=NOT_AFTER), False)

    def test_constructor_rejects_an_invalid_anchor(self):
        for anchor in (object(), _ReadOnlyAnchor()):
            with self.subTest(anchor=anchor):
                self.assert_refused(
                    "NONCE_STORE_ANCHOR_INVALID",
                    lambda anchor=anchor: nonce_store.NonceStore(
                        self.path, namespace=NAMESPACE, anchor=anchor
                    ),
                )


class ProductionTests(NonceStoreCase):
    """The production-mode gate: an anchor is required, never relaxed."""

    def test_production_without_an_anchor_is_refused_at_construction(self):
        self.assert_refused(
            "NONCE_STORE_ANCHOR_REQUIRED",
            lambda: nonce_store.NonceStore(
                self.path, namespace=NAMESPACE, clock=self.clock, production=True
            ),
        )
        self.assertFalse(self.path.exists())

    def test_production_with_an_anchor_is_usable(self):
        anchor = MemoryAnchor()
        store = nonce_store.NonceStore(
            self.path,
            namespace=NAMESPACE,
            clock=self.clock,
            anchor=anchor,
            production=True,
        )
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        self.assertEqual(anchor.read_generation(NAMESPACE), 1)
        self.assertIs(store.production, True)

    def test_production_still_rejects_an_invalid_anchor(self):
        self.assert_refused(
            "NONCE_STORE_ANCHOR_INVALID",
            lambda: nonce_store.NonceStore(
                self.path,
                namespace=NAMESPACE,
                anchor=object(),
                production=True,
            ),
        )

    def test_the_default_is_not_production(self):
        store = self.store()
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)


class ReconcileTests(NonceStoreCase):
    """Explicit recovery after a failed post-commit anchor advance."""

    def lagging_anchor(self):
        anchor = MemoryAnchor()
        store = self.store(anchor=anchor)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        # Simulate a post-commit advance failure: the database is ahead.
        anchor.values[NAMESPACE] = 0
        return store, anchor

    def test_reconcile_forward_requires_explicit_confirmation(self):
        store, anchor = self.lagging_anchor()
        self.assert_refused(
            "NONCE_STORE_ANCHOR_CONFIRMATION_REQUIRED",
            lambda: store.reconcile_anchor(),
        )
        self.assert_refused(
            "NONCE_STORE_ANCHOR_CONFIRMATION_REQUIRED",
            lambda: store.reconcile_anchor(operator_confirmed=1),
        )
        self.assertEqual(anchor.read_generation(NAMESPACE), 0)

    def test_reconcile_forward_with_confirmation_never_resurrects_a_nonce(self):
        store, anchor = self.lagging_anchor()
        mark_before = self.clock_mark()
        self.assertEqual(store.reconcile_anchor(operator_confirmed=True), 1)
        self.assertEqual(anchor.read_generation(NAMESPACE), 1)
        # The database was only read: the row and the clock mark are intact.
        self.assertIn(NONCE, self.stored_nonces())
        self.assertEqual(self.clock_mark(), mark_before)
        # The nonce stays consumed and the store is usable again.
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), False)
        self.assertIs(store.consume(NONCE_2, not_after=NOT_AFTER), True)

    def test_reconcile_with_an_equal_generation_is_a_no_op(self):
        anchor = MemoryAnchor()
        store = self.store(anchor=anchor)
        store.consume(NONCE, not_after=NOT_AFTER)
        self.assertEqual(store.reconcile_anchor(), 1)
        self.assertEqual(anchor.read_generation(NAMESPACE), 1)

    def test_reconcile_backward_is_refused_and_never_moves_the_anchor(self):
        anchor = MemoryAnchor(generation=5)
        store = self.store(anchor=anchor)
        self.assert_refused(
            "NONCE_STORE_ROLLED_BACK",
            lambda: store.reconcile_anchor(operator_confirmed=True),
        )
        self.assertEqual(anchor.read_generation(NAMESPACE), 5)

    def test_reconcile_without_an_anchor_is_refused(self):
        self.assert_refused(
            "NONCE_STORE_ANCHOR_REQUIRED",
            lambda: self.store().reconcile_anchor(operator_confirmed=True),
        )

    def test_reconcile_advance_failure_is_refused(self):
        store = self.store(anchor=_FailingAdvanceAnchor())
        # The consume commits but cannot publish to the anchor.
        self.assert_refused(
            "NONCE_STORE_ANCHOR_UNAVAILABLE",
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )
        self.assert_refused(
            "NONCE_STORE_ANCHOR_UNAVAILABLE",
            lambda: store.reconcile_anchor(operator_confirmed=True),
        )
        self.assert_refused(
            "NONCE_STORE_ANCHOR_MISMATCH",
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )


if __name__ == "__main__":
    unittest.main()
