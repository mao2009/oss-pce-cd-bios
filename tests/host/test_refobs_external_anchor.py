"""Host-only tests for the external generation anchor (Issue #1305).

Synthetic only: an in-process generation service and temporary SQLite files.
No test reads ``./rom``, touches real media, opens a network connection or
talks to an external service. The in-memory service models CAS semantics; it
is not an anchor and proves nothing about independence or durability.
"""
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import external_anchor, nonce_store  # noqa: E402
from refobs.contract import Refused  # noqa: E402

NAMESPACE = "test-approval-source"
NONCE = "1" * 64
NONCE_2 = "2" * 64
NONCE_3 = "3" * 64
NOT_AFTER = 1010.0


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class RefusalCase(unittest.TestCase):
    def assert_refused(self, code, call):
        with self.assertRaises(Refused) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)


class InMemoryGenerationServiceTests(unittest.TestCase):
    """The synthetic service honours the CAS contract it documents."""

    def setUp(self):
        self.service = external_anchor.InMemoryGenerationService()

    def test_an_empty_namespace_reads_zero(self):
        self.assertEqual(self.service.read_generation(NAMESPACE), 0)

    def test_cas_accepts_only_a_strictly_higher_value_from_the_current_one(self):
        self.assertIs(self.service.compare_and_set(NAMESPACE, 0, 2), True)
        self.assertIs(self.service.compare_and_set(NAMESPACE, 2, 3), True)
        for expected, new in ((3, 3), (3, 2), (2, 3), (0, 1)):
            with self.subTest(expected=expected, new=new):
                self.assertIs(
                    self.service.compare_and_set(NAMESPACE, expected, new),
                    False,
                )
        self.assertEqual(self.service.read_generation(NAMESPACE), 3)

    def test_cas_is_per_namespace(self):
        self.assertIs(self.service.compare_and_set("source-a", 0, 1), True)
        self.assertEqual(self.service.read_generation("source-b"), 0)
        self.assertIs(self.service.compare_and_set("source-b", 0, 1), True)
        self.assertEqual(self.service.read_generation("source-a"), 1)

    def test_invalid_generations_are_rejected(self):
        for expected, new in ((-1, 1), (0, -1), (1.0, 2), (0, "1"), (True, 2)):
            with self.subTest(expected=expected, new=new):
                with self.assertRaises(ValueError):
                    self.service.compare_and_set(NAMESPACE, expected, new)

    def test_a_stale_read_is_queued_once_and_never_affects_cas(self):
        self.assertIs(self.service.compare_and_set(NAMESPACE, 0, 5), True)
        self.service.stale_read(4)
        self.assertEqual(self.service.read_generation(NAMESPACE), 4)
        self.assertEqual(self.service.read_generation(NAMESPACE), 5)
        self.assertIs(self.service.compare_and_set(NAMESPACE, 5, 6), True)

    def test_an_unavailable_service_is_observable(self):
        self.service.fail_reads = True
        with self.assertRaises(OSError):
            self.service.read_generation(NAMESPACE)
        self.service.fail_reads = False
        self.service.fail_compare_and_set = True
        with self.assertRaises(OSError):
            self.service.compare_and_set(NAMESPACE, 0, 1)
        self.service.fail_compare_and_set = False
        self.assertEqual(self.service.read_generation(NAMESPACE), 0)


class ExternalAnchorConstructionTests(RefusalCase):
    def test_no_service_is_required(self):
        self.assert_refused(
            external_anchor.ANCHOR_SERVICE_REQUIRED,
            lambda: external_anchor.ExternalAnchor(None),
        )

    def test_an_incomplete_service_is_invalid(self):
        class ReadOnly:
            def read_generation(self, namespace):
                return 0

        class CasOnly:
            def compare_and_set(self, namespace, expected, new):
                return False

        for service in (object(), ReadOnly(), CasOnly()):
            with self.subTest(service=service):
                self.assert_refused(
                    external_anchor.ANCHOR_SERVICE_INVALID,
                    lambda service=service: external_anchor.ExternalAnchor(
                        service
                    ),
                )

    def test_a_complete_service_is_accepted(self):
        anchor = external_anchor.ExternalAnchor(
            external_anchor.InMemoryGenerationService()
        )
        self.assertEqual(anchor.read_generation(NAMESPACE), 0)

    def test_a_file_on_the_same_storage_is_not_an_anchor(self):
        # A path has neither a read nor a compare-and-set, and this module
        # deliberately ships no adapter that would treat a local file as an
        # anchor: the nonce database and that file roll back together.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "generation"
            path.write_text("0", encoding="ascii")
            for candidate in (str(path), path):
                with self.subTest(candidate=candidate):
                    self.assert_refused(
                        external_anchor.ANCHOR_SERVICE_INVALID,
                        lambda candidate=candidate: external_anchor.ExternalAnchor(
                            candidate
                        ),
                    )


class ExternalAnchorReadTests(RefusalCase):
    def test_a_service_failure_is_unavailable(self):
        service = external_anchor.InMemoryGenerationService()
        service.fail_reads = True
        anchor = external_anchor.ExternalAnchor(service)
        self.assert_refused(
            external_anchor.ANCHOR_SERVICE_UNAVAILABLE,
            lambda: anchor.read_generation(NAMESPACE),
        )

    def test_a_non_generation_read_is_unavailable(self):
        for value in (-1, 1.0, "1", True):
            with self.subTest(value=value):
                class BadRead:
                    def read_generation(self, namespace):
                        return value

                    def compare_and_set(self, namespace, expected, new):
                        return False

                anchor = external_anchor.ExternalAnchor(BadRead())
                self.assert_refused(
                    external_anchor.ANCHOR_SERVICE_UNAVAILABLE,
                    lambda anchor=anchor: anchor.read_generation(NAMESPACE),
                )


class ExternalAnchorAdvanceTests(RefusalCase):
    def setUp(self):
        self.service = external_anchor.InMemoryGenerationService()
        self.anchor = external_anchor.ExternalAnchor(self.service)

    def test_a_successful_advance_is_durable_and_confirmed(self):
        self.anchor.advance_generation(NAMESPACE, 3)
        self.assertEqual(self.service.read_generation(NAMESPACE), 3)
        self.assertEqual(self.anchor.read_generation(NAMESPACE), 3)

    def test_an_equal_or_lower_advance_is_refused(self):
        self.anchor.advance_generation(NAMESPACE, 3)
        for generation in (3, 2, 0):
            with self.subTest(generation=generation):
                self.assert_refused(
                    external_anchor.ANCHOR_NOT_MONOTONIC,
                    lambda generation=generation: self.anchor.advance_generation(
                        NAMESPACE, generation
                    ),
                )
        self.assertEqual(self.service.read_generation(NAMESPACE), 3)

    def test_invalid_generations_are_refused(self):
        for value in (-1, 1.0, "1", True):
            with self.subTest(value=value):
                self.assert_refused(
                    external_anchor.ANCHOR_SERVICE_INVALID,
                    lambda value=value: self.anchor.advance_generation(
                        NAMESPACE, value
                    ),
                )
        self.assertEqual(self.service.read_generation(NAMESPACE), 0)

    def test_a_concurrent_writer_makes_the_cas_fail(self):
        self.assertTrue(self.service.compare_and_set(NAMESPACE, 0, 5))
        # Our read observes an old replica while the primary is already at 5.
        self.service.stale_read(4)
        self.assert_refused(
            external_anchor.ANCHOR_CAS_CONFLICT,
            lambda: self.anchor.advance_generation(NAMESPACE, 6),
        )
        self.assertEqual(self.service.read_generation(NAMESPACE), 5)

    def test_an_unavailable_service_fails_closed(self):
        self.service.fail_compare_and_set = True
        self.assert_refused(
            external_anchor.ANCHOR_SERVICE_UNAVAILABLE,
            lambda: self.anchor.advance_generation(NAMESPACE, 1),
        )
        self.service.fail_compare_and_set = False
        self.service.fail_reads = True
        self.assert_refused(
            external_anchor.ANCHOR_SERVICE_UNAVAILABLE,
            lambda: self.anchor.advance_generation(NAMESPACE, 1),
        )
        self.service.fail_reads = False
        self.assertEqual(self.service.read_generation(NAMESPACE), 0)

    def test_a_write_the_service_does_not_show_is_refused(self):
        class UnconfirmedService:
            """Acknowledges the CAS but a re-read still shows the old value."""

            def __init__(self):
                self.value = 0
                self.reads = 0

            def read_generation(self, namespace):
                self.reads += 1
                return self.value if self.reads == 1 else 0

            def compare_and_set(self, namespace, expected, new):
                self.value = new
                return True

        anchor = external_anchor.ExternalAnchor(UnconfirmedService())
        self.assert_refused(
            external_anchor.ANCHOR_SERVICE_UNAVAILABLE,
            lambda: anchor.advance_generation(NAMESPACE, 1),
        )

    def test_two_concurrent_advances_have_exactly_one_winner(self):
        service = _RendezvousService(self.service)
        anchor = external_anchor.ExternalAnchor(service)
        outcomes = []
        outcomes_lock = threading.Lock()

        def worker():
            try:
                anchor.advance_generation(NAMESPACE, 1)
                outcome = "advanced"
            except Refused as exc:
                outcome = exc.code
            with outcomes_lock:
                outcomes.append(outcome)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
            self.assertFalse(thread.is_alive())
        self.assertEqual(outcomes.count("advanced"), 1, outcomes)
        self.assertEqual(
            outcomes.count(external_anchor.ANCHOR_CAS_CONFLICT), 1, outcomes
        )
        self.assertEqual(self.service.read_generation(NAMESPACE), 1)


class _RendezvousService:
    """Hold both first reads until each thread has one, forcing a CAS race."""

    def __init__(self, inner):
        self._inner = inner
        self._lock = threading.Lock()
        self._reads = 0
        self._barrier = threading.Barrier(2)

    def read_generation(self, namespace):
        value = self._inner.read_generation(namespace)
        with self._lock:
            self._reads += 1
            first_reads = self._reads <= 2
        if first_reads:
            self._barrier.wait(timeout=10)
        return value

    def compare_and_set(self, namespace, expected, new):
        return self._inner.compare_and_set(namespace, expected, new)


class RefusalLeakTests(RefusalCase):
    def test_no_service_detail_is_repeated(self):
        class Secretive:
            def read_generation(self, namespace):
                raise OSError("/owner/secret/replica is unavailable")

            def compare_and_set(self, namespace, expected, new):
                raise OSError("/owner/secret/replica is unavailable")

        anchor = external_anchor.ExternalAnchor(Secretive())
        for call in (
            lambda: anchor.read_generation(NAMESPACE),
            lambda: anchor.advance_generation(NAMESPACE, 1),
        ):
            with self.assertRaises(Refused) as caught:
                call()
            self.assertEqual(
                str(caught.exception),
                external_anchor.ANCHOR_SERVICE_UNAVAILABLE,
            )
            self.assertNotIn("secret", str(caught.exception))
            self.assertNotIn("/owner", str(caught.exception))


class NonceStoreIntegrationTests(RefusalCase):
    """The ExternalAnchor is the anchor the NonceStore already supports."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "nonces.sqlite3"
        self.clock = FakeClock()
        self.service = external_anchor.InMemoryGenerationService()
        self.anchor = external_anchor.ExternalAnchor(self.service)

    def store(self, **overrides):
        values = dict(
            namespace=NAMESPACE, clock=self.clock, anchor=self.anchor
        )
        values.update(overrides)
        return nonce_store.NonceStore(self.path, **values)

    def stored_nonces(self):
        with sqlite3.connect(str(self.path)) as connection:
            return {
                row[0]
                for row in connection.execute(
                    "SELECT nonce FROM consumed_nonces WHERE namespace = ?",
                    (NAMESPACE,),
                )
            }

    def test_a_confirmed_advance_is_visible_to_the_nonce_store(self):
        store = self.store()
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        self.assertEqual(self.anchor.read_generation(NAMESPACE), 1)
        restarted = self.store()
        self.assertIs(restarted.consume(NONCE, not_after=NOT_AFTER), False)
        self.assertEqual(self.anchor.read_generation(NAMESPACE), 2)
        self.assertIs(restarted.consume(NONCE_2, not_after=NOT_AFTER), True)
        self.assertEqual(self.anchor.read_generation(NAMESPACE), 3)

    def test_a_restored_database_is_refused_through_the_anchor(self):
        store = self.store()
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        older = self.path.read_bytes()
        self.assertIs(store.consume(NONCE_2, not_after=NOT_AFTER), True)
        self.path.write_bytes(older)
        restarted = self.store()
        self.assert_refused(
            "NONCE_STORE_ROLLED_BACK",
            lambda: restarted.consume(NONCE_3, not_after=NOT_AFTER),
        )
        self.assertEqual(self.anchor.read_generation(NAMESPACE), 2)

    def test_a_failed_advance_keeps_the_nonce_and_requires_reconciliation(self):
        self.service.fail_compare_and_set = True
        store = self.store()
        self.assert_refused(
            external_anchor.ANCHOR_SERVICE_UNAVAILABLE,
            lambda: store.consume(NONCE, not_after=NOT_AFTER),
        )
        self.assertIn(NONCE, self.stored_nonces())
        self.assertEqual(self.service.read_generation(NAMESPACE), 0)
        self.service.fail_compare_and_set = False
        # The database is ahead of the anchor, so later runs refuse instead of
        # replaying the consumed nonce.
        self.assert_refused(
            "NONCE_STORE_ANCHOR_MISMATCH",
            lambda: store.consume(NONCE_2, not_after=NOT_AFTER),
        )
        self.assert_refused(
            "NONCE_STORE_ANCHOR_CONFIRMATION_REQUIRED",
            lambda: store.reconcile_anchor(),
        )
        self.assertEqual(store.reconcile_anchor(operator_confirmed=True), 1)
        self.assertEqual(self.service.read_generation(NAMESPACE), 1)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), False)
        self.assertIs(store.consume(NONCE_2, not_after=NOT_AFTER), True)

    def test_production_accepts_the_external_anchor(self):
        store = self.store(production=True)
        self.assertIs(store.consume(NONCE, not_after=NOT_AFTER), True)
        self.assertEqual(self.anchor.read_generation(NAMESPACE), 1)


if __name__ == "__main__":
    unittest.main()
