"""Host-only tests for the monotonic generation anchor (Issue #1305).

Synthetic only: in-memory test doubles. No test reads ``./rom``, touches real
media or talks to any external service. The in-memory anchor is test support,
never a production anchor.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import generation_anchor  # noqa: E402
from refobs.contract import Refused  # noqa: E402

NAMESPACE = "test-approval-source"


class AnchorCase(unittest.TestCase):
    def assert_refused(self, code, call):
        with self.assertRaises(Refused) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)


class RequireAnchorTests(AnchorCase):
    def test_no_anchor_is_refused(self):
        self.assert_refused(
            "NONCE_STORE_ANCHOR_REQUIRED",
            lambda: generation_anchor.require_anchor(None),
        )

    def test_an_incomplete_object_is_refused(self):
        class ReadOnly:
            def read_generation(self, namespace):
                return 0

        class AdvanceOnly:
            def advance_generation(self, namespace, generation):
                pass

        for anchor in (object(), ReadOnly(), AdvanceOnly()):
            with self.subTest(anchor=anchor):
                self.assert_refused(
                    "NONCE_STORE_ANCHOR_INVALID",
                    lambda anchor=anchor: generation_anchor.require_anchor(anchor),
                )

    def test_a_valid_anchor_is_returned_unchanged(self):
        anchor = generation_anchor.InMemoryAnchor()
        self.assertIs(generation_anchor.require_anchor(anchor), anchor)


class ProductionGateTests(AnchorCase):
    def test_development_keeps_the_anchor_optional(self):
        self.assertIsNone(
            generation_anchor.production_gate(None, production=False)
        )

    def test_production_without_an_anchor_is_refused(self):
        self.assert_refused(
            "NONCE_STORE_ANCHOR_REQUIRED",
            lambda: generation_anchor.production_gate(None, production=True),
        )

    def test_production_with_an_anchor_passes(self):
        anchor = generation_anchor.InMemoryAnchor()
        self.assertIs(
            generation_anchor.production_gate(anchor, production=True), anchor
        )


class InMemoryAnchorTests(unittest.TestCase):
    def test_it_is_per_namespace(self):
        anchor = generation_anchor.InMemoryAnchor()
        anchor.advance_generation("source-a", 2)
        self.assertEqual(anchor.read_generation("source-a"), 2)
        self.assertEqual(anchor.read_generation("source-b"), 0)

    def test_it_never_moves_backwards(self):
        anchor = generation_anchor.InMemoryAnchor(2)
        for generation in (2, 1):
            with self.subTest(generation=generation):
                with self.assertRaises(ValueError):
                    anchor.advance_generation(NAMESPACE, generation)
        self.assertEqual(anchor.read_generation(NAMESPACE), 2)

    def test_it_rejects_invalid_generations(self):
        for value in (-1, 1.0, "1", True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    generation_anchor.InMemoryAnchor(value)


class MonotonicAnchorTests(AnchorCase):
    def test_a_strictly_higher_generation_is_forwarded(self):
        inner = generation_anchor.InMemoryAnchor()
        anchor = generation_anchor.MonotonicAnchor(inner)
        anchor.advance_generation(NAMESPACE, 1)
        self.assertEqual(inner.read_generation(NAMESPACE), 1)

    def test_an_equal_generation_is_refused(self):
        inner = generation_anchor.InMemoryAnchor(3)
        anchor = generation_anchor.MonotonicAnchor(inner)
        self.assert_refused(
            "NONCE_STORE_ANCHOR_NOT_MONOTONIC",
            lambda: anchor.advance_generation(NAMESPACE, 3),
        )

    def test_a_lower_generation_is_refused_before_it_reaches_the_inner_anchor(self):
        class Permissive:
            """Accepts anything: the wrapper must still refuse a rewind."""

            def __init__(self):
                self.generation = 3
                self.calls = []

            def read_generation(self, namespace):
                return self.generation

            def advance_generation(self, namespace, generation):
                self.calls.append(generation)
                self.generation = generation

        inner = Permissive()
        anchor = generation_anchor.MonotonicAnchor(inner)
        self.assert_refused(
            "NONCE_STORE_ANCHOR_NOT_MONOTONIC",
            lambda: anchor.advance_generation(NAMESPACE, 2),
        )
        self.assertEqual(inner.calls, [])
        self.assertEqual(inner.generation, 3)

    def test_invalid_generations_are_refused(self):
        anchor = generation_anchor.MonotonicAnchor(
            generation_anchor.InMemoryAnchor()
        )
        for value in (-1, 1.0, "1", True):
            with self.subTest(value=value):
                self.assert_refused(
                    "NONCE_STORE_ANCHOR_INVALID",
                    lambda value=value: anchor.advance_generation(NAMESPACE, value),
                )

    def test_a_read_failure_is_unavailable(self):
        class BrokenRead:
            def read_generation(self, namespace):
                raise OSError("trusted state unavailable")

            def advance_generation(self, namespace, generation):
                raise AssertionError("must not advance after a failed read")

        anchor = generation_anchor.MonotonicAnchor(BrokenRead())
        self.assert_refused(
            "NONCE_STORE_ANCHOR_UNAVAILABLE",
            lambda: anchor.read_generation(NAMESPACE),
        )
        self.assert_refused(
            "NONCE_STORE_ANCHOR_UNAVAILABLE",
            lambda: anchor.advance_generation(NAMESPACE, 1),
        )

    def test_a_non_integer_read_is_unavailable(self):
        for value in (-1, 1.0, "1", True):
            with self.subTest(value=value):
                class BadRead:
                    def read_generation(self, namespace):
                        return value

                    def advance_generation(self, namespace, generation):
                        pass

                anchor = generation_anchor.MonotonicAnchor(BadRead())
                self.assert_refused(
                    "NONCE_STORE_ANCHOR_UNAVAILABLE",
                    lambda anchor=anchor: anchor.read_generation(NAMESPACE),
                )

    def test_an_advance_failure_is_unavailable(self):
        class BrokenAdvance(generation_anchor.InMemoryAnchor):
            def advance_generation(self, namespace, generation):
                raise OSError("trusted state unavailable")

        anchor = generation_anchor.MonotonicAnchor(BrokenAdvance())
        self.assert_refused(
            "NONCE_STORE_ANCHOR_UNAVAILABLE",
            lambda: anchor.advance_generation(NAMESPACE, 1),
        )

    def test_refusals_never_repeat_the_inner_message(self):
        class BrokenRead:
            def read_generation(self, namespace):
                raise OSError("/secret/path is unavailable")

            def advance_generation(self, namespace, generation):
                pass

        anchor = generation_anchor.MonotonicAnchor(BrokenRead())
        with self.assertRaises(Refused) as caught:
            anchor.read_generation(NAMESPACE)
        self.assertEqual(str(caught.exception), "NONCE_STORE_ANCHOR_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
