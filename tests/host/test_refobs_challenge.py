"""Host-only tests for environment challenge/response (Issue #1297, Lane F).

Synthetic only: fabricated nonces, ephemeral test secrets, a fake clock and
in-memory replay doubles (plus one temporary SQLite ``NonceStore``). No test
reads ``./rom``, touches real media or executes a reference callee. A valid
response here proves possession of a test secret: it is not hardware
attestation and not an Owner approval.
"""
import hashlib
import hmac
import json
import sys
import tempfile
import threading
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import authority, challenge, nonce_store  # noqa: E402
from refobs.contract import Refused  # noqa: E402

ENVIRONMENT = "host-test-environment"
OTHER_ENVIRONMENT = "other-test-environment"
SECRET = b"test-only-environment-secret"
OTHER_SECRET = b"test-only-other-environment-secret"
NOW = 1000.0
TTL = 10


def fixed_nonce_factory(size):
    return bytes(range(size))


def other_nonce_factory(size):
    return bytes([0xAA]) * size


class MemoryReplayStore:
    """TEST DOUBLE: in-process single-use guard, not a persistent store."""

    def __init__(self, answer=True):
        self.answer = answer
        self.calls = []
        self._used = set()
        self._lock = threading.Lock()

    def consume(self, nonce, *, not_after, now=None):
        self.calls.append((nonce, not_after, now))
        if self.answer is not True:
            return self.answer
        with self._lock:
            if nonce in self._used:
                return False
            self._used.add(nonce)
            return True


class RaisingReplayStore:
    def __init__(self, error):
        self._error = error

    def consume(self, nonce, *, not_after, now=None):
        raise self._error


def secret_lookup(environment_id, *, secret=SECRET):
    if environment_id == ENVIRONMENT:
        return secret
    return None


def make_binding(**overrides):
    values = dict(
        slot=2,
        entry=0xE000,
        run_id="run-1",
        rom_sha256="a" * 64,
        bram_image_sha256="b" * 64,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return authority.ExecutionBinding(**values)


BINDING = make_binding()


def make_challenge(**overrides):
    values = dict(
        environment_id=ENVIRONMENT,
        now=NOW,
        ttl_seconds=TTL,
        nonce_factory=fixed_nonce_factory,
    )
    values.update(overrides)
    return challenge.generate_challenge(**values)


def make_response(ch, *, secret=SECRET):
    return challenge.EnvironmentResponder(secret).respond(ch)


def verify(ch, response, **overrides):
    values = dict(
        environment_id=ENVIRONMENT,
        secret_lookup=secret_lookup,
        now=NOW + 1,
        replay_store=MemoryReplayStore(),
    )
    values.update(overrides)
    return challenge.verify_challenge_response(ch, response, **values)


def issue(issuer=None, *, binding=BINDING, **overrides):
    if issuer is None:
        issuer = challenge.ChallengeIssuer()
    values = dict(
        environment_id=ENVIRONMENT,
        now=NOW,
        ttl_seconds=TTL,
        nonce_factory=fixed_nonce_factory,
    )
    values.update(overrides)
    return issuer.issue(binding=binding, **values), issuer


def verify_launch(ch, response, *, issuer, **overrides):
    values = dict(
        binding=BINDING,
        environment_id=ENVIRONMENT,
        secret_lookup=secret_lookup,
        now=NOW + 1,
        replay_store=MemoryReplayStore(),
        issuer=issuer,
    )
    values.update(overrides)
    return challenge.verify_for_launch(ch, response, **values)


class MemoryIssuanceStore:
    """TEST DOUBLE: in-process stand-in for a durable issuance store."""

    def __init__(self, *, record_answer=True, consume_answer=True):
        self.issued = {}
        self.consumed = set()
        self.record_calls = []
        self.consume_calls = []
        self.record_answer = record_answer
        self.consume_answer = consume_answer

    def record(self, issuance, *, now):
        self.record_calls.append((issuance, now))
        if self.record_answer is not True:
            return self.record_answer
        existing = self.issued.get(issuance.challenge.nonce)
        if existing is not None and existing != issuance:
            return False
        self.issued[issuance.challenge.nonce] = issuance
        return True

    def lookup(self, nonce):
        return self.issued.get(nonce)

    def consume(self, issuance, *, now):
        self.consume_calls.append((issuance, now))
        if self.consume_answer is not True:
            return self.consume_answer
        nonce = issuance.challenge.nonce
        if nonce in self.consumed:
            return False
        self.consumed.add(nonce)
        return True


class BrokenLookupStore(MemoryIssuanceStore):
    def lookup(self, nonce):
        raise RuntimeError("boom")


class RaisingIssuanceStore:
    def __init__(self, error):
        self._error = error

    def record(self, issuance, *, now):
        raise self._error

    def lookup(self, nonce):
        raise self._error

    def consume(self, issuance, *, now):
        raise self._error


class ChallengeGenerationTests(unittest.TestCase):
    def test_generate_builds_a_valid_challenge(self):
        ch = make_challenge()
        self.assertEqual(ch.environment_id, ENVIRONMENT)
        self.assertEqual(ch.nonce, bytes(range(32)).hex())
        self.assertEqual(ch.issued_at, NOW)
        self.assertEqual(ch.expires_at, NOW + TTL)
        self.assertEqual(ch.schema, challenge.CHALLENGE_SCHEMA)

    def test_default_nonce_factory_is_random(self):
        first = make_challenge(nonce_factory=challenge.os.urandom)
        second = make_challenge(nonce_factory=challenge.os.urandom)
        self.assertNotEqual(first.nonce, second.nonce)
        self.assertEqual(len(first.nonce), 64)

    def test_ttl_bounds_are_inclusive_and_strict(self):
        for ttl in (1, 300, 1.5):
            with self.subTest(ttl=ttl):
                self.assertEqual(
                    make_challenge(ttl_seconds=ttl).expires_at, NOW + ttl
                )
        for ttl in (0, 0.5, 300.001, 301, -1, "10", None, float("nan"),
                    float("inf"), True):
            with self.subTest(ttl=ttl):
                with self.assertRaises(Refused) as caught:
                    make_challenge(ttl_seconds=ttl)
                self.assertEqual(caught.exception.code, "CHALLENGE_TTL_INVALID")

    def test_environment_id_is_validated(self):
        for value in ("", "bad environment", "../escape", ".hidden", None, 7):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    make_challenge(environment_id=value)
                self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")

    def test_now_is_validated(self):
        for value in (-1, float("nan"), float("inf"), "1000", None,
                      1000.0005):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    make_challenge(now=value)
                self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")

    def test_nonce_factory_contract_is_strict(self):
        def raising(size):
            raise RuntimeError("no entropy")

        for factory in (None, raising, lambda size: b"short",
                        lambda size: "x" * size,
                        lambda size: bytearray(size)):
            with self.subTest(factory=factory):
                with self.assertRaises(Refused) as caught:
                    make_challenge(nonce_factory=factory)
                self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")

    def test_challenge_is_frozen(self):
        ch = make_challenge()
        with self.assertRaises(FrozenInstanceError):
            ch.nonce = "0" * 64

    def test_direct_construction_validates_every_field(self):
        good = dict(
            environment_id=ENVIRONMENT,
            nonce="a" * 64,
            issued_at=NOW,
            expires_at=NOW + TTL,
        )
        for field, value in (
            ("environment_id", "not an id"),
            ("nonce", "A" * 64),
            ("nonce", None),
            ("issued_at", -1),
            ("issued_at", float("nan")),
            ("expires_at", NOW + 0.0005),
        ):
            with self.subTest(field=field, value=value):
                values = dict(good)
                values[field] = value
                with self.assertRaises(Refused) as caught:
                    challenge.Challenge(**values)
                self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")

    def test_direct_construction_enforces_the_ttl_window(self):
        for window in (0, 0.5, 301):
            with self.subTest(window=window):
                with self.assertRaises(Refused) as caught:
                    challenge.Challenge(
                        environment_id=ENVIRONMENT,
                        nonce="a" * 64,
                        issued_at=NOW,
                        expires_at=NOW + window,
                    )
                self.assertEqual(caught.exception.code, "CHALLENGE_TTL_INVALID")


class TranscriptTests(unittest.TestCase):
    def payload(self, ch):
        raw = ch.transcript()
        self.assertTrue(raw.startswith(challenge.CHALLENGE_DOMAIN))
        return json.loads(raw[len(challenge.CHALLENGE_DOMAIN):].decode("ascii"))

    def test_transcript_is_domain_separated_and_typed(self):
        ch = make_challenge()
        payload = self.payload(ch)
        self.assertEqual(
            list(payload),
            sorted(["schema", "environment_id", "nonce",
                    "issued_at_ms", "expires_at_ms"]),
        )
        self.assertEqual(payload["issued_at_ms"], 1_000_000)
        self.assertEqual(payload["expires_at_ms"], 1_010_000)
        for name in ("issued_at_ms", "expires_at_ms"):
            self.assertIs(type(payload[name]), int)
        self.assertNotIn(b"1000.0", ch.transcript())

    def test_transcript_changes_with_every_bound_field(self):
        base = make_challenge()
        variants = {
            make_challenge(nonce_factory=other_nonce_factory),
            make_challenge(environment_id=OTHER_ENVIRONMENT),
            make_challenge(now=NOW + 1),
            make_challenge(ttl_seconds=TTL + 1),
        }
        self.assertEqual(len({base.transcript()} | {v.transcript() for v in variants}), 5)

    def test_tampered_schema_refuses_instead_of_signing(self):
        ch = make_challenge()
        object.__setattr__(ch, "schema", "refobs-environment-challenge/v2")
        with self.assertRaises(Refused) as caught:
            ch.transcript()
        self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")

    def test_tampered_time_precision_refuses_instead_of_signing(self):
        ch = make_challenge()
        object.__setattr__(ch, "issued_at", NOW + 0.0005)
        with self.assertRaises(Refused) as caught:
            ch.transcript()
        self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")


class ResponderTests(unittest.TestCase):
    def test_response_is_the_hmac_of_the_transcript(self):
        ch = make_challenge()
        response = make_response(ch)
        self.assertEqual(response.environment_id, ENVIRONMENT)
        self.assertEqual(response.nonce, ch.nonce)
        self.assertEqual(
            response.proof,
            hmac.new(SECRET, ch.transcript(), hashlib.sha256).hexdigest(),
        )
        self.assertEqual(response.schema, challenge.RESPONSE_SCHEMA)

    def test_responder_requires_non_empty_bytes(self):
        for secret in (None, "", "secret", b"", bytearray(b"secret")):
            with self.subTest(secret=secret):
                with self.assertRaises(Refused) as caught:
                    challenge.EnvironmentResponder(secret)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_SECRET_UNAVAILABLE"
                )

    def test_responder_refuses_a_non_challenge(self):
        responder = challenge.EnvironmentResponder(SECRET)
        for value in (None, b"challenge", {"environment_id": ENVIRONMENT}):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    responder.respond(value)
                self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")

    def test_response_is_frozen_and_validated(self):
        response = make_response(make_challenge())
        with self.assertRaises(FrozenInstanceError):
            response.proof = "0" * 64
        for field, value in (
            ("environment_id", "not an id"),
            ("nonce", "A" * 64),
            ("proof", "0" * 63),
            ("proof", None),
        ):
            with self.subTest(field=field, value=value):
                values = dict(
                    environment_id=response.environment_id,
                    nonce=response.nonce,
                    proof=response.proof,
                )
                values[field] = value
                with self.assertRaises(Refused) as caught:
                    challenge.ChallengeResponse(**values)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_RESPONSE_INVALID"
                )


class VerifyTests(unittest.TestCase):
    def test_valid_round_trip_consumes_the_nonce_once(self):
        ch = make_challenge()
        response = make_response(ch)
        store = MemoryReplayStore()
        self.assertIs(verify(ch, response, replay_store=store), True)
        self.assertEqual(store.calls, [(ch.nonce, ch.expires_at, NOW + 1)])

    def test_valid_at_the_issued_boundary(self):
        ch = make_challenge()
        self.assertIs(
            verify(ch, make_response(ch), now=ch.issued_at), True
        )

    def test_expired(self):
        ch = make_challenge()
        response = make_response(ch)
        for now in (ch.expires_at, ch.expires_at + 0.001, NOW + 1000):
            with self.subTest(now=now):
                with self.assertRaises(Refused) as caught:
                    verify(ch, response, now=now)
                self.assertEqual(caught.exception.code, "CHALLENGE_EXPIRED")

    def test_not_yet_valid(self):
        ch = make_challenge()
        response = make_response(ch)
        with self.assertRaises(Refused) as caught:
            verify(ch, response, now=ch.issued_at - 0.001)
        self.assertEqual(caught.exception.code, "CHALLENGE_NOT_YET_VALID")

    def test_wrong_environment(self):
        ch = make_challenge()
        response = make_response(ch)
        for environment_id in (OTHER_ENVIRONMENT, "", None):
            with self.subTest(environment_id=environment_id):
                with self.assertRaises(Refused) as caught:
                    verify(ch, response, environment_id=environment_id)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_ENVIRONMENT_MISMATCH"
                )

    def test_replayed_nonce(self):
        ch = make_challenge()
        response = make_response(ch)
        store = MemoryReplayStore()
        self.assertIs(verify(ch, response, replay_store=store), True)
        with self.assertRaises(Refused) as caught:
            verify(ch, response, replay_store=store)
        self.assertEqual(caught.exception.code, "CHALLENGE_REPLAYED")
        self.assertEqual(len(store.calls), 2)

    def test_tampered_nonce_is_a_transcript_mismatch(self):
        original = make_challenge()
        response = make_response(original)
        tampered = make_challenge(nonce_factory=other_nonce_factory)
        with self.assertRaises(Refused) as caught:
            verify(tampered, response)
        self.assertEqual(caught.exception.code, "CHALLENGE_RESPONSE_INVALID")

    def test_tampered_challenge_transcript_is_refused(self):
        ch = make_challenge()
        response = make_response(ch)
        object.__setattr__(ch, "issued_at", ch.issued_at + 1)
        object.__setattr__(ch, "expires_at", ch.expires_at + 1)
        with self.assertRaises(Refused) as caught:
            verify(ch, response)
        self.assertEqual(caught.exception.code, "CHALLENGE_RESPONSE_INVALID")

    def test_tampered_proof(self):
        ch = make_challenge()
        for proof in ("0" * 64, 123, None, "NOT-HEX"):
            with self.subTest(proof=proof):
                response = make_response(ch)
                object.__setattr__(response, "proof", proof)
                with self.assertRaises(Refused) as caught:
                    verify(ch, response)
                self.assertEqual(caught.exception.code, "CHALLENGE_RESPONSE_INVALID")

    def test_wrong_secret(self):
        ch = make_challenge()
        response = make_response(ch, secret=OTHER_SECRET)
        with self.assertRaises(Refused) as caught:
            verify(ch, response)
        self.assertEqual(caught.exception.code, "CHALLENGE_RESPONSE_INVALID")

    def test_unknown_secret_is_unavailable(self):
        ch = make_challenge()
        response = make_response(ch)

        def raising(environment_id):
            raise KeyError(environment_id)

        for lookup in (lambda environment_id: None, raising, None, b"secret"):
            with self.subTest(lookup=lookup):
                with self.assertRaises(Refused) as caught:
                    verify(ch, response, secret_lookup=lookup)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_SECRET_UNAVAILABLE"
                )

    def test_malformed_inputs(self):
        ch = make_challenge()
        response = make_response(ch)
        with self.assertRaises(Refused) as caught:
            verify({"environment_id": ENVIRONMENT}, response)
        self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")
        for bad_response in (None, {"proof": "0" * 64}, ch):
            with self.subTest(response=bad_response):
                with self.assertRaises(Refused) as caught:
                    verify(ch, bad_response)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_RESPONSE_INVALID"
                )

    def test_non_finite_clock_is_refused(self):
        ch = make_challenge()
        response = make_response(ch)
        for now in (float("nan"), float("inf"), "1000", None):
            with self.subTest(now=now):
                with self.assertRaises(Refused) as caught:
                    verify(ch, response, now=now)
                self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")

    def test_missing_or_unusable_replay_store_refuses(self):
        ch = make_challenge()
        response = make_response(ch)
        for store in (
            None,
            object(),
            MemoryReplayStore(answer=False),
            MemoryReplayStore(answer=None),
            RaisingReplayStore(RuntimeError("boom")),
            RaisingReplayStore(Refused("NONCE_STORE_BUSY")),
        ):
            with self.subTest(store=store):
                with self.assertRaises(Refused) as caught:
                    verify(ch, response, replay_store=store)
                self.assertEqual(caught.exception.code, "CHALLENGE_REPLAYED")

    def test_bad_proof_is_refused_before_the_nonce_is_consumed(self):
        ch = make_challenge()
        response = make_response(ch, secret=OTHER_SECRET)
        store = MemoryReplayStore()
        with self.assertRaises(Refused):
            verify(ch, response, replay_store=store)
        self.assertEqual(store.calls, [])

    def test_expiry_is_refused_before_the_nonce_is_consumed(self):
        ch = make_challenge()
        response = make_response(ch)
        store = MemoryReplayStore()
        with self.assertRaises(Refused) as caught:
            verify(ch, response, now=ch.expires_at, replay_store=store)
        self.assertEqual(caught.exception.code, "CHALLENGE_EXPIRED")
        self.assertEqual(store.calls, [])


class ProductionNonceStoreIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "nonces.sqlite3"

    def store(self):
        return nonce_store.NonceStore(
            self.path, namespace="env-challenge", clock=lambda: NOW
        )

    def test_persistent_store_refuses_a_replay(self):
        ch = make_challenge()
        response = make_response(ch)
        store = self.store()
        self.assertIs(verify(ch, response, replay_store=store), True)
        with self.assertRaises(Refused) as caught:
            verify(ch, response, replay_store=store)
        self.assertEqual(caught.exception.code, "CHALLENGE_REPLAYED")

    def test_a_second_namespace_does_not_see_the_nonce(self):
        ch = make_challenge()
        response = make_response(ch)
        first = self.store()
        second = nonce_store.NonceStore(
            self.path, namespace="other-env-challenge", clock=lambda: NOW
        )
        self.assertIs(verify(ch, response, replay_store=first), True)
        self.assertIs(verify(ch, response, replay_store=second), True)


class ChallengeIssuerTests(unittest.TestCase):
    def test_issue_records_a_pending_challenge(self):
        ch, issuer = issue()
        self.assertEqual(issuer.check(ch), BINDING)

    def test_issue_without_a_binding_is_allowed_but_unbound(self):
        ch, issuer = issue(binding=None)
        self.assertIsNone(issuer.check(ch))

    def test_issue_rejects_a_non_binding(self):
        issuer = challenge.ChallengeIssuer()
        for value in (object(), "binding", {"slot": 2}):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    issue(issuer, binding=value)
                self.assertEqual(caught.exception.code, "CHALLENGE_BINDING_INVALID")

    def test_constructor_is_strict(self):
        for kwargs in (
            {"max_pending": 0},
            {"max_pending": True},
            {"max_pending": "1"},
            {"store": object()},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(Refused) as caught:
                    challenge.ChallengeIssuer(**kwargs)
                self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_INVALID")

    def test_unissued_challenge_is_unknown(self):
        issuer = challenge.ChallengeIssuer()
        with self.assertRaises(Refused) as caught:
            issuer.check(make_challenge())
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_UNKNOWN")

    def test_issued_for_another_environment_is_reported(self):
        ch, issuer = issue()
        object.__setattr__(ch, "environment_id", OTHER_ENVIRONMENT)
        with self.assertRaises(Refused) as caught:
            issuer.check(ch)
        self.assertEqual(
            caught.exception.code, "CHALLENGE_ISSUER_ENVIRONMENT_MISMATCH"
        )

    def test_tampered_challenge_is_a_mismatch(self):
        ch, issuer = issue()
        object.__setattr__(ch, "issued_at", ch.issued_at + 1)
        object.__setattr__(ch, "expires_at", ch.expires_at + 1)
        with self.assertRaises(Refused) as caught:
            issuer.check(ch)
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_MISMATCH")

    def test_consume_is_one_shot(self):
        ch, issuer = issue()
        self.assertEqual(issuer.consume(ch, now=NOW + 1), BINDING)
        for action in (issuer.check,
                       lambda value: issuer.consume(value, now=NOW + 1)):
            with self.subTest(action=action):
                with self.assertRaises(Refused) as caught:
                    action(ch)
                self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_CONSUMED")

    def test_bounded_issuance_refuses_instead_of_forgetting(self):
        issuer = challenge.ChallengeIssuer(max_pending=1)
        issue(issuer)
        with self.assertRaises(Refused) as caught:
            issue(issuer, nonce_factory=other_nonce_factory)
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_FULL")

    def test_expired_issuances_are_pruned(self):
        issuer = challenge.ChallengeIssuer(max_pending=1)
        issue(issuer, now=NOW, ttl_seconds=1)
        ch, _ = issue(issuer, now=NOW + 10, ttl_seconds=1,
                      nonce_factory=other_nonce_factory)
        self.assertEqual(issuer.check(ch), BINDING)

    def test_non_challenge_is_refused(self):
        issuer = challenge.ChallengeIssuer()
        for value in (None, {"nonce": "a" * 64}):
            for action in (issuer.check, issuer.consume):
                with self.subTest(value=value, action=action):
                    with self.assertRaises(Refused) as caught:
                        action(value)
                    self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")


class DurableIssuanceStoreTests(unittest.TestCase):
    def test_a_restarted_issuer_recognizes_and_spends_a_stored_issuance(self):
        store = MemoryIssuanceStore()
        first = challenge.ChallengeIssuer(store=store)
        ch, _ = issue(first)
        second = challenge.ChallengeIssuer(store=store)
        self.assertEqual(second.check(ch), BINDING)
        self.assertEqual(second.consume(ch, now=NOW + 1), BINDING)
        third = challenge.ChallengeIssuer(store=store)
        with self.assertRaises(Refused) as caught:
            third.consume(ch, now=NOW + 1)
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_CONSUMED")

    def test_issue_records_durably(self):
        store = MemoryIssuanceStore()
        ch, _ = issue(challenge.ChallengeIssuer(store=store))
        self.assertEqual(len(store.record_calls), 1)
        self.assertEqual(store.issued[ch.nonce].challenge, ch)

    def test_a_conflicting_or_failing_record_refuses(self):
        for store, code in (
            (MemoryIssuanceStore(record_answer=False),
             "CHALLENGE_ISSUER_CONFLICT"),
            (MemoryIssuanceStore(record_answer=None),
             "CHALLENGE_ISSUER_STORE_ERROR"),
            (RaisingIssuanceStore(RuntimeError("boom")),
             "CHALLENGE_ISSUER_STORE_ERROR"),
        ):
            with self.subTest(code=code):
                with self.assertRaises(Refused) as caught:
                    issue(challenge.ChallengeIssuer(store=store))
                self.assertEqual(caught.exception.code, code)

    def test_a_broken_lookup_refuses(self):
        store = MemoryIssuanceStore()
        ch, _ = issue(challenge.ChallengeIssuer(store=store))
        broken = BrokenLookupStore()
        broken.issued = store.issued
        issuer = challenge.ChallengeIssuer(store=broken)
        with self.assertRaises(Refused) as caught:
            issuer.check(ch)
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_STORE_ERROR")

    def test_a_store_that_does_not_consume_refuses(self):
        store = MemoryIssuanceStore()
        issuer = challenge.ChallengeIssuer(store=store)
        ch, _ = issue(issuer)
        for answer, code in ((False, "CHALLENGE_ISSUER_CONSUMED"),
                             (None, "CHALLENGE_ISSUER_STORE_ERROR")):
            with self.subTest(answer=answer):
                store.consume_answer = answer
                with self.assertRaises(Refused) as caught:
                    issuer.consume(ch, now=NOW + 1)
                self.assertEqual(caught.exception.code, code)


class VerifyForLaunchTests(unittest.TestCase):
    def test_a_valid_synthetic_response_verifies_once(self):
        ch, issuer = issue()
        response = make_response(ch)
        replay = MemoryReplayStore()
        self.assertIs(
            verify_launch(ch, response, issuer=issuer, replay_store=replay), True
        )
        self.assertEqual(replay.calls, [(ch.nonce, ch.expires_at, NOW + 1)])
        with self.assertRaises(Refused) as caught:
            issuer.check(ch)
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_CONSUMED")

    def test_tampered_response_nonce(self):
        ch, issuer = issue()
        response = make_response(ch)
        object.__setattr__(response, "nonce", other_nonce_factory(32).hex())
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=issuer)
        self.assertEqual(caught.exception.code, "CHALLENGE_RESPONSE_INVALID")

    def test_tampered_challenge_is_refused_by_the_issuer(self):
        ch, issuer = issue()
        response = make_response(ch)
        object.__setattr__(ch, "issued_at", ch.issued_at + 1)
        object.__setattr__(ch, "expires_at", ch.expires_at + 1)
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=issuer)
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_MISMATCH")

    def test_tampered_proof(self):
        ch, issuer = issue()
        for proof in ("0" * 64, "NOT-HEX", None, 123):
            with self.subTest(proof=proof):
                response = make_response(ch)
                object.__setattr__(response, "proof", proof)
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, response, issuer=issuer)
                self.assertEqual(caught.exception.code, "CHALLENGE_RESPONSE_INVALID")

    def test_wrong_secret(self):
        ch, issuer = issue()
        response = make_response(ch, secret=OTHER_SECRET)
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=issuer)
        self.assertEqual(caught.exception.code, "CHALLENGE_RESPONSE_INVALID")

    def test_expired(self):
        ch, issuer = issue()
        response = make_response(ch)
        for now in (ch.expires_at, ch.expires_at + 0.001):
            with self.subTest(now=now):
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, response, issuer=issuer, now=now)
                self.assertEqual(caught.exception.code, "CHALLENGE_EXPIRED")
        self.assertEqual(issuer.check(ch), BINDING)

    def test_not_yet_valid(self):
        ch, issuer = issue()
        response = make_response(ch)
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=issuer, now=ch.issued_at - 0.001)
        self.assertEqual(caught.exception.code, "CHALLENGE_NOT_YET_VALID")

    def test_environment_mismatch(self):
        ch, issuer = issue()
        response = make_response(ch)
        for environment_id in (OTHER_ENVIRONMENT, "", None):
            with self.subTest(environment_id=environment_id):
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, response, issuer=issuer,
                                  environment_id=environment_id)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_ENVIRONMENT_MISMATCH"
                )

    def test_unissued_or_foreign_challenge(self):
        ch = make_challenge()
        response = make_response(ch)
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=challenge.ChallengeIssuer())
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_UNKNOWN")
        # A challenge issued by one verifier is unknown to another.
        ch, _ = issue()
        response = make_response(ch)
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=challenge.ChallengeIssuer())
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_UNKNOWN")

    def test_replay_is_refused_by_the_issuer(self):
        ch, issuer = issue()
        response = make_response(ch)
        verify_launch(ch, response, issuer=issuer)
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=issuer)
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_CONSUMED")

    def test_replay_store_refuses_a_non_consumed_issuance(self):
        store = MemoryIssuanceStore()
        issuer = challenge.ChallengeIssuer(store=store)
        ch, _ = issue(issuer)
        response = make_response(ch)
        replay = MemoryReplayStore()
        verify_launch(ch, response, issuer=issuer, replay_store=replay)
        # A restarted verifier still recognizes the issuance, but the durable
        # nonce guard refuses the second use first.
        restarted = challenge.ChallengeIssuer(store=store)
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=restarted, replay_store=replay)
        self.assertEqual(caught.exception.code, "CHALLENGE_REPLAYED")

    def test_missing_secret(self):
        ch, issuer = issue()
        response = make_response(ch)

        def raising(environment_id):
            raise KeyError(environment_id)

        for lookup in (lambda environment_id: None, raising, None, b"secret"):
            with self.subTest(lookup=lookup):
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, response, issuer=issuer,
                                  secret_lookup=lookup)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_SECRET_UNAVAILABLE"
                )

    def test_missing_or_failing_replay_store(self):
        ch, issuer = issue()
        response = make_response(ch)
        for store in (
            None,
            object(),
            MemoryReplayStore(answer=False),
            MemoryReplayStore(answer=None),
            RaisingReplayStore(RuntimeError("boom")),
        ):
            with self.subTest(store=store):
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, response, issuer=issuer, replay_store=store)
                self.assertEqual(caught.exception.code, "CHALLENGE_REPLAYED")
        # A refused replay never spends the issuance.
        self.assertEqual(issuer.check(ch), BINDING)

    def test_binding_is_required_and_strict(self):
        ch, issuer = issue()
        response = make_response(ch)
        for value in (None, object(), {"slot": 2}):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, response, issuer=issuer, binding=value)
                self.assertEqual(caught.exception.code, "CHALLENGE_BINDING_INVALID")

    def test_unbound_issuance_is_refused(self):
        ch, issuer = issue(binding=None)
        response = make_response(ch)
        with self.assertRaises(Refused) as caught:
            verify_launch(ch, response, issuer=issuer)
        self.assertEqual(caught.exception.code, "CHALLENGE_BINDING_UNBOUND")

    def test_every_bound_field_must_match(self):
        ch, issuer = issue()
        response = make_response(ch)
        for other in (
            make_binding(slot=3),
            make_binding(entry=0xE001),
            make_binding(run_id="run-2"),
            make_binding(rom_sha256="c" * 64),
            make_binding(bram_image_sha256="d" * 64),
            make_binding(environment_id=OTHER_ENVIRONMENT),
        ):
            with self.subTest(other=other):
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, response, issuer=issuer, binding=other)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_BINDING_MISMATCH"
                )

    def test_invalid_issuer(self):
        ch, issuer = issue()
        response = make_response(ch)
        for value in (None, object()):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    challenge.verify_for_launch(
                        ch, response, binding=BINDING,
                        environment_id=ENVIRONMENT,
                        secret_lookup=secret_lookup, now=NOW + 1,
                        replay_store=MemoryReplayStore(), issuer=value)
                self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_INVALID")

    def test_malformed_inputs(self):
        ch, issuer = issue()
        response = make_response(ch)
        with self.assertRaises(Refused) as caught:
            verify_launch({"nonce": ch.nonce}, response, issuer=issuer)
        self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")
        for bad in (None, {"proof": "0" * 64}, ch):
            with self.subTest(response=bad):
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, bad, issuer=issuer)
                self.assertEqual(
                    caught.exception.code, "CHALLENGE_RESPONSE_INVALID"
                )

    def test_non_finite_clock(self):
        ch, issuer = issue()
        response = make_response(ch)
        for now in (float("nan"), float("inf"), "1000", None):
            with self.subTest(now=now):
                with self.assertRaises(Refused) as caught:
                    verify_launch(ch, response, issuer=issuer, now=now)
                self.assertEqual(caught.exception.code, "CHALLENGE_INVALID")

    def test_success_does_not_authorize_a_run(self):
        ch, issuer = issue()
        response = make_response(ch)
        self.assertIs(verify_launch(ch, response, issuer=issuer), True)
        # The Owner approval stays a separate, independent gate.
        with self.assertRaises(Refused) as caught:
            authority.UnconfiguredAuthority().verify(BINDING)
        self.assertEqual(
            caught.exception.code, authority.TRUSTED_APPROVAL_UNAVAILABLE
        )


if __name__ == "__main__":
    unittest.main()
