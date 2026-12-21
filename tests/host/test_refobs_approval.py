"""Host-only tests for the Ed25519 Owner-approval authority (Issue #1297).

Synthetic only: an ephemeral TEST_ONLY keypair generated at runtime, a registry
written to a temporary directory, in-memory nonce stores and fabricated
digests. No private key is stored in the repository. No test reads ``./rom``,
touches real media or executes a reference callee. A successful signature here
is never ABI evidence and never attested-environment integrity.
"""
import atexit
import json
import re
import sys
import tempfile
import threading
import unittest
from dataclasses import FrozenInstanceError, fields, replace
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import approval, authority  # noqa: E402
from refobs.contract import Limits, Refused  # noqa: E402

CODE = re.compile(r"\A[A-Z][A-Z0-9_]*\Z")

SLOT = 2
ENTRY = 0xE006
RUN_ID = "run-1"
ROM = "a" * 64
BRAM = "b" * 64
ENVIRONMENT = "host-test-environment"
EXECUTOR = "host-model.synthetic-test"
NONCE = "1" * 64
NOW = 1000.0
LIMITS = Limits(max_calls=1, max_instructions=1000, max_seconds=30.0)

# TEST_ONLY: ephemeral keypair generated at runtime. No private key is ever
# stored in the repository or written to disk.
TEST_PRIVATE_KEY = Ed25519PrivateKey.generate()
TEST_PUBLIC_KEY = TEST_PRIVATE_KEY.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw
)
TEST_KEY_ID = "test-only-owner-key-1"

# The registry is built in a temporary directory (public keys only) and loaded
# through the production strict loader.
_REGISTRY_DIR = tempfile.TemporaryDirectory(prefix="refobs-test-registry-")
atexit.register(_REGISTRY_DIR.cleanup)
_REGISTRY_PATH = Path(_REGISTRY_DIR.name) / "owner_keys.json"
_REGISTRY_PATH.write_text(
    json.dumps({
        "schema": approval.REGISTRY_SCHEMA,
        "comment": "TEST_ONLY registry: ephemeral public key, never an Owner key.",
        "keys": [{
            "key_id": TEST_KEY_ID,
            "public_key": TEST_PUBLIC_KEY.hex(),
            "not_before": 0,
            "not_after": NOW + 1000,
            "revoked": False,
        }],
    }),
    encoding="utf-8",
)
TEST_REGISTRY = approval.OwnerKeyRegistry.load(_REGISTRY_PATH)


class FixedClock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


class MemoryNonceStore:
    """TEST DOUBLE: atomic in-process replay guard, not a persistent store."""

    def __init__(self):
        self._seen = set()
        self._lock = threading.Lock()

    def consume(self, nonce, *, not_after, now=None):
        with self._lock:
            if nonce in self._seen:
                return False
            self._seen.add(nonce)
            return True


class RecordingNonceStore(MemoryNonceStore):
    """TEST DOUBLE: records the values the authority passes to the store."""

    def __init__(self):
        super().__init__()
        self.calls = []

    def consume(self, nonce, *, not_after, now=None):
        self.calls.append((nonce, not_after, now))
        return super().consume(nonce, not_after=not_after, now=now)


class RefusingNonceStore:
    """TEST DOUBLE: a store with a fixed, already-sanitized refusal."""

    def __init__(self, code="NONCE_STORE_BUSY"):
        self.code = code

    def consume(self, nonce, *, not_after, now=None):
        raise Refused(self.code)


class RaisingNonceStore:
    def consume(self, nonce, *, not_after, now=None):
        raise RuntimeError("secret detail that must not escape")


class NoneNonceStore:
    def consume(self, nonce, *, not_after, now=None):
        return None


def fingerprint(environment_id=ENVIRONMENT, key_id=TEST_KEY_ID, public_key=TEST_PUBLIC_KEY):
    return approval.environment_key_fingerprint(
        environment_id=environment_id, key_id=key_id, public_key=public_key
    )


def make_record(**overrides):
    values = dict(
        approval_id="approval-1",
        key_id=TEST_KEY_ID,
        environment_id=ENVIRONMENT,
        environment_key_fingerprint=fingerprint(),
        executor_id=EXECUTOR,
        slot=SLOT,
        entry=ENTRY,
        run_id=RUN_ID,
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        limits=LIMITS,
        save_data_protected=True,
        issued_at=NOW - 10,
        not_after=NOW + 100,
        nonce=NONCE,
    )
    values.update(overrides)
    return approval.ApprovalRecord(**values)


def sign(record=None, signature=None):
    record = record or make_record()
    if signature is None:
        signature = TEST_PRIVATE_KEY.sign(record.signing_bytes()).hex()
    return approval.SignedApproval(record=record, signature=signature)


def binding(**overrides):
    values = dict(
        slot=SLOT,
        entry=ENTRY,
        run_id=RUN_ID,
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return authority.ExecutionBinding(**values)


def make_authority(*, signed=None, registry=TEST_REGISTRY, now=NOW,
                   nonce_store=None, limits=LIMITS, save_data_protected=True,
                   executor_id=EXECUTOR):
    return approval.SignedApprovalAuthority(
        approval=signed or sign(),
        registry=registry,
        now=FixedClock(now),
        expected_limits=limits,
        nonce_store=nonce_store if nonce_store is not None else MemoryNonceStore(),
        expected_save_data_protected=save_data_protected,
        expected_executor_id=executor_id,
    )


class ApprovalCase(unittest.TestCase):
    def assert_refused(self, code, callable_object):
        with self.assertRaises(Refused) as caught:
            callable_object()
        self.assertEqual(caught.exception.code, code)
        self.assertRegex(caught.exception.code, CODE)
        self.assertEqual(str(caught.exception), code)


class SignedApprovalAuthorityTests(ApprovalCase):
    def test_valid_signature_verifies_and_consumes_nonce(self):
        store = MemoryNonceStore()
        auth = make_authority(nonce_store=store)
        self.assertIsNone(auth.verify(binding()))
        self.assertFalse(store.consume(NONCE, not_after=NOW + 100))

    def test_implements_the_approval_authority_protocol(self):
        self.assertIsInstance(make_authority(), authority.ApprovalAuthority)

    def test_invalid_signature_is_refused(self):
        signed = sign(signature="0" * 128)
        self.assert_refused(
            "APPROVAL_SIGNATURE_INVALID",
            lambda: make_authority(signed=signed).verify(binding()),
        )

    def test_malformed_signature_is_refused_at_construction(self):
        for value in ("", "zz", "0" * 127, "0" * 129):
            with self.subTest(value=value):
                self.assert_refused(
                    "APPROVAL_SIGNATURE_INVALID",
                    lambda value=value: sign(signature=value),
                )
        self.assert_refused(
            "APPROVAL_SIGNATURE_INVALID",
            lambda: approval.SignedApproval(make_record(), None),
        )

    def test_modified_record_is_refused(self):
        signed = sign()
        tampered = replace(signed.record, slot=SLOT + 1)
        auth = make_authority(signed=approval.SignedApproval(tampered, signed.signature))
        self.assert_refused("APPROVAL_SIGNATURE_INVALID", lambda: auth.verify(binding()))

    def test_unregistered_key_is_refused(self):
        other = approval.OwnerKeyRegistry([
            approval.OwnerKey(
                key_id="another-key", public_key=TEST_PUBLIC_KEY,
                not_before=0, not_after=NOW + 1000,
            )
        ])
        auth = make_authority(registry=other)
        self.assert_refused("APPROVAL_KEY_UNKNOWN", lambda: auth.verify(binding()))

    def test_revoked_key_is_refused(self):
        registry = approval.OwnerKeyRegistry([
            approval.OwnerKey(
                key_id=TEST_KEY_ID, public_key=TEST_PUBLIC_KEY,
                not_before=0, not_after=NOW + 1000, revoked=True,
            )
        ])
        self.assert_refused(
            "APPROVAL_KEY_REVOKED",
            lambda: make_authority(registry=registry).verify(binding()),
        )

    def test_expired_key_is_refused(self):
        registry = approval.OwnerKeyRegistry([
            approval.OwnerKey(
                key_id=TEST_KEY_ID, public_key=TEST_PUBLIC_KEY,
                not_before=0, not_after=NOW - 1,
            )
        ])
        self.assert_refused(
            "APPROVAL_KEY_EXPIRED",
            lambda: make_authority(registry=registry).verify(binding()),
        )

    def test_not_yet_valid_key_is_refused(self):
        registry = approval.OwnerKeyRegistry([
            approval.OwnerKey(
                key_id=TEST_KEY_ID, public_key=TEST_PUBLIC_KEY,
                not_before=NOW + 1, not_after=NOW + 1000,
            )
        ])
        self.assert_refused(
            "APPROVAL_KEY_NOT_YET_VALID",
            lambda: make_authority(registry=registry).verify(binding()),
        )

    def test_expired_record_is_refused(self):
        self.assert_refused(
            "APPROVAL_RECORD_EXPIRED",
            lambda: make_authority(now=NOW + 200).verify(binding()),
        )

    def test_not_yet_issued_record_is_refused(self):
        self.assert_refused(
            "APPROVAL_RECORD_NOT_YET_VALID",
            lambda: make_authority(now=NOW - 20).verify(binding()),
        )

    def test_key_expiry_boundary_is_inclusive(self):
        registry = approval.OwnerKeyRegistry([
            approval.OwnerKey(
                key_id=TEST_KEY_ID, public_key=TEST_PUBLIC_KEY,
                not_before=0, not_after=NOW,
            )
        ])
        self.assert_refused(
            "APPROVAL_KEY_EXPIRED",
            lambda: make_authority(registry=registry, now=NOW).verify(binding()),
        )

    def test_key_start_boundary_is_valid(self):
        registry = approval.OwnerKeyRegistry([
            approval.OwnerKey(
                key_id=TEST_KEY_ID, public_key=TEST_PUBLIC_KEY,
                not_before=NOW, not_after=NOW + 1000,
            )
        ])
        self.assertIsNone(make_authority(registry=registry, now=NOW).verify(binding()))

    def test_record_expiry_boundary_is_inclusive(self):
        record = make_record(not_after=NOW + 100)
        self.assert_refused(
            "APPROVAL_RECORD_EXPIRED",
            lambda: make_authority(signed=sign(record), now=NOW + 100).verify(binding()),
        )

    def test_constructor_refuses_untrusted_types(self):
        class LimitsSubclass(Limits):
            pass

        class RecordSubclass(approval.ApprovalRecord):
            pass

        class SignedSubclass(approval.SignedApproval):
            pass

        class KeySubclass(approval.OwnerKey):
            pass

        class RegistrySubclass(approval.OwnerKeyRegistry):
            pass

        class BindingSubclass(authority.ExecutionBinding):
            pass

        record_values = {
            f.name: getattr(make_record(), f.name) for f in fields(approval.ApprovalRecord)
        }
        key_values = dict(
            key_id=TEST_KEY_ID, public_key=TEST_PUBLIC_KEY,
            not_before=0, not_after=NOW + 1000,
        )
        binding_values = {
            f.name: getattr(binding(), f.name) for f in fields(authority.ExecutionBinding)
        }
        cases = [
            ("APPROVAL_MALFORMED", lambda: approval.SignedApprovalAuthority(
                approval=SignedSubclass(record=make_record(), signature=sign().signature),
                registry=TEST_REGISTRY, now=FixedClock(), expected_limits=LIMITS)),
            ("OWNER_REGISTRY_MALFORMED", lambda: approval.SignedApprovalAuthority(
                approval=sign(), registry=RegistrySubclass(), now=FixedClock(),
                expected_limits=LIMITS)),
            ("APPROVAL_LIMITS_INVALID", lambda: approval.SignedApprovalAuthority(
                approval=sign(), registry=TEST_REGISTRY, now=FixedClock(),
                expected_limits=LimitsSubclass())),
            ("APPROVAL_CLOCK_INVALID", lambda: approval.SignedApprovalAuthority(
                approval=sign(), registry=TEST_REGISTRY, now=None,
                expected_limits=LIMITS)),
            ("APPROVAL_NONCE_STORE_UNAVAILABLE", lambda: approval.SignedApprovalAuthority(
                approval=sign(), registry=TEST_REGISTRY, now=FixedClock(),
                expected_limits=LIMITS, nonce_store=object())),
            ("APPROVAL_SAVE_DATA_INVALID", lambda: approval.SignedApprovalAuthority(
                approval=sign(), registry=TEST_REGISTRY, now=FixedClock(),
                expected_limits=LIMITS, expected_save_data_protected=1)),
            ("APPROVAL_EXECUTOR_INVALID", lambda: approval.SignedApprovalAuthority(
                approval=sign(), registry=TEST_REGISTRY, now=FixedClock(),
                expected_limits=LIMITS, expected_executor_id="../path")),
        ]
        for code, call in cases:
            with self.subTest(code=code):
                self.assert_refused(code, call)

        self.assert_refused(
            "APPROVAL_MALFORMED",
            lambda: approval.SignedApproval(RecordSubclass(**record_values), sign().signature),
        )
        self.assert_refused(
            "APPROVAL_LIMITS_INVALID", lambda: make_record(limits=LimitsSubclass())
        )
        self.assert_refused(
            "OWNER_REGISTRY_MALFORMED",
            lambda: approval.OwnerKeyRegistry([KeySubclass(**key_values)]),
        )
        self.assert_refused(
            "BINDING_MALFORMED",
            lambda: make_authority().verify(BindingSubclass(**binding_values)),
        )

    def test_approval_for_another_target_is_refused(self):
        cases = {
            "APPROVAL_SLOT_MISMATCH": dict(slot=SLOT + 1),
            "APPROVAL_ENTRY_MISMATCH": dict(entry=ENTRY + 1),
            "APPROVAL_RUN_MISMATCH": dict(run_id="run-2"),
            "APPROVAL_ROM_SHA256_MISMATCH": dict(rom_sha256="c" * 64),
            "APPROVAL_BRAM_SHA256_MISMATCH": dict(bram_image_sha256="d" * 64),
            "APPROVAL_ENVIRONMENT_MISMATCH": dict(environment_id="other-environment"),
        }
        # A future binding field must not be silently left unbounded.
        self.assertEqual(
            {name for overrides in cases.values() for name in overrides},
            {f.name for f in fields(authority.ExecutionBinding)},
        )
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(
                    code, lambda overrides=overrides: make_authority().verify(binding(**overrides))
                )

    def test_approval_for_another_environment_is_refused(self):
        # The record and fingerprint are internally consistent for ENVIRONMENT,
        # but the actual binding names a different environment.
        auth = make_authority()
        self.assert_refused(
            "APPROVAL_ENVIRONMENT_MISMATCH",
            lambda: auth.verify(binding(environment_id="different-environment")),
        )

    def test_replay_is_refused(self):
        store = MemoryNonceStore()
        auth = make_authority(nonce_store=store)
        auth.verify(binding())
        self.assert_refused("APPROVAL_REPLAYED", lambda: auth.verify(binding()))

    def test_missing_nonce_store_refuses(self):
        auth = approval.SignedApprovalAuthority(
            approval=sign(),
            registry=TEST_REGISTRY,
            now=FixedClock(),
            expected_limits=LIMITS,
            nonce_store=None,
            expected_executor_id=EXECUTOR,
        )
        self.assert_refused("APPROVAL_NONCE_STORE_UNAVAILABLE", lambda: auth.verify(binding()))

    def test_store_refusal_code_is_preserved(self):
        for code in ("NONCE_STORE_BUSY", "NONCE_STORE_CLOCK_ROLLBACK"):
            with self.subTest(code=code):
                auth = make_authority(nonce_store=RefusingNonceStore(code))
                self.assert_refused(code, lambda auth=auth: auth.verify(binding()))

    def test_raising_nonce_store_becomes_a_fixed_refusal(self):
        auth = make_authority(nonce_store=RaisingNonceStore())
        self.assert_refused("APPROVAL_NONCE_STORE_ERROR", lambda: auth.verify(binding()))

    def test_non_boolean_nonce_answer_is_refused(self):
        auth = make_authority(nonce_store=NoneNonceStore())
        self.assert_refused("APPROVAL_NONCE_STORE_ERROR", lambda: auth.verify(binding()))

    def test_unconfigured_registry_refuses(self):
        self.assert_refused(
            "APPROVAL_REGISTRY_UNCONFIGURED",
            lambda: make_authority(registry=approval.OwnerKeyRegistry.empty()).verify(binding()),
        )

    def test_none_registry_refuses(self):
        self.assert_refused(
            "APPROVAL_REGISTRY_UNCONFIGURED",
            lambda: make_authority(registry=None).verify(binding()),
        )

    def test_test_key_is_rejected_by_the_production_registry(self):
        production = approval.OwnerKeyRegistry.load_production()
        self.assertFalse(production.is_configured)
        self.assertEqual(production.keys, ())
        self.assertIsNone(production.get(TEST_KEY_ID))
        self.assert_refused(
            "APPROVAL_REGISTRY_UNCONFIGURED",
            lambda: make_authority(registry=production).verify(binding()),
        )

    def test_limits_mismatch_is_refused(self):
        other = Limits(max_calls=2, max_instructions=1000, max_seconds=30.0)
        self.assert_refused(
            "APPROVAL_LIMITS_MISMATCH",
            lambda: make_authority(limits=other).verify(binding()),
        )

    def test_save_data_not_protected_is_refused(self):
        signed = sign(make_record(save_data_protected=False))
        self.assert_refused(
            "APPROVAL_SAVE_DATA_NOT_PROTECTED",
            lambda: make_authority(signed=signed).verify(binding()),
        )

    def test_save_data_expectation_mismatch_is_refused(self):
        self.assert_refused(
            "APPROVAL_SAVE_DATA_MISMATCH",
            lambda: make_authority(save_data_protected=False).verify(binding()),
        )

    def test_environment_key_fingerprint_mismatch_is_refused(self):
        signed = sign(make_record(environment_key_fingerprint="f" * 64))
        self.assert_refused(
            "APPROVAL_ENVIRONMENT_KEY_MISMATCH",
            lambda: make_authority(signed=signed).verify(binding()),
        )

    def test_malformed_binding_is_refused(self):
        self.assert_refused(
            "BINDING_MALFORMED", lambda: make_authority().verify(object())
        )

    def test_non_finite_clock_is_refused(self):
        for value in (float("nan"), float("inf"), "now", None):
            with self.subTest(value=value):
                auth = approval.SignedApprovalAuthority(
                    approval=sign(),
                    registry=TEST_REGISTRY,
                    now=lambda value=value: value,
                    expected_limits=LIMITS,
                    nonce_store=MemoryNonceStore(),
                )
                self.assert_refused("APPROVAL_CLOCK_INVALID", lambda auth=auth: auth.verify(binding()))

    def test_malformed_approval_is_refused(self):
        for value in (None, make_record(), object()):
            with self.subTest(value=value):
                self.assert_refused(
                    "APPROVAL_MALFORMED",
                    lambda value=value: approval.SignedApprovalAuthority(
                        approval=value,
                        registry=TEST_REGISTRY,
                        now=FixedClock(),
                        expected_limits=LIMITS,
                    ),
                )


class StructuralBindingTests(ApprovalCase):
    """Issue #1305: the signed record is bound to the ACTUAL run values.

    ``verify_for`` receives the same limits the run will authorize/consume, the
    real save-data condition and the executor identity. Every mismatch refuses
    before the nonce is consumed.
    """

    def consume_directly(self, store, nonce=NONCE):
        return store.consume(nonce, not_after=NOW + 100)

    def test_valid_verify_for_consumes_the_nonce(self):
        store = MemoryNonceStore()
        auth = make_authority(nonce_store=store)
        self.assertIsNone(
            auth.verify_for(
                binding(), limits=LIMITS, save_data_protected=True,
                executor_id=EXECUTOR,
            )
        )
        self.assertFalse(self.consume_directly(store))

    def test_each_run_value_mismatch_refuses_before_consuming(self):
        cases = {
            "APPROVAL_LIMITS_MISMATCH": dict(
                limits=Limits(max_calls=2, max_instructions=1000, max_seconds=30.0)
            ),
            "APPROVAL_SAVE_DATA_MISMATCH": dict(save_data_protected=False),
            "APPROVAL_EXECUTOR_MISMATCH": dict(executor_id="host-model.other"),
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                store = MemoryNonceStore()
                auth = make_authority(nonce_store=store)
                values = dict(
                    limits=LIMITS, save_data_protected=True, executor_id=EXECUTOR
                )
                values.update(overrides)
                self.assert_refused(
                    code, lambda auth=auth, values=values: auth.verify_for(binding(), **values)
                )
                # The approval was not spent: the first real use still wins.
                self.assertTrue(self.consume_directly(store))

    def test_widening_any_limit_component_is_refused(self):
        for limits in (
            Limits(max_calls=2, max_instructions=1000, max_seconds=30.0),
            Limits(max_calls=1, max_instructions=2000, max_seconds=30.0),
            Limits(max_calls=1, max_instructions=1000, max_seconds=31.0),
        ):
            with self.subTest(limits=limits):
                self.assert_refused(
                    "APPROVAL_LIMITS_MISMATCH",
                    lambda limits=limits: make_authority().verify_for(
                        binding(), limits=limits, save_data_protected=True,
                        executor_id=EXECUTOR,
                    ),
                )

    def test_approval_for_another_target_is_refused_through_verify_for(self):
        cases = {
            "APPROVAL_SLOT_MISMATCH": dict(slot=SLOT + 1),
            "APPROVAL_ENTRY_MISMATCH": dict(entry=ENTRY + 1),
            "APPROVAL_RUN_MISMATCH": dict(run_id="run-2"),
            "APPROVAL_ROM_SHA256_MISMATCH": dict(rom_sha256="c" * 64),
            "APPROVAL_BRAM_SHA256_MISMATCH": dict(bram_image_sha256="d" * 64),
            "APPROVAL_ENVIRONMENT_MISMATCH": dict(environment_id="other-environment"),
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(
                    code,
                    lambda overrides=overrides: make_authority().verify_for(
                        binding(**overrides), limits=LIMITS,
                        save_data_protected=True, executor_id=EXECUTOR,
                    ),
                )

    def test_modified_record_is_refused_before_consuming(self):
        signed = sign()
        tampered = replace(signed.record, executor_id="host-model.other")
        store = MemoryNonceStore()
        auth = make_authority(
            signed=approval.SignedApproval(tampered, signed.signature), nonce_store=store
        )
        self.assert_refused(
            "APPROVAL_SIGNATURE_INVALID",
            lambda: auth.verify_for(
                binding(), limits=LIMITS, save_data_protected=True,
                executor_id="host-model.other",
            ),
        )
        self.assertTrue(self.consume_directly(store))

    def test_replay_is_refused(self):
        auth = make_authority(nonce_store=MemoryNonceStore())
        auth.verify_for(
            binding(), limits=LIMITS, save_data_protected=True, executor_id=EXECUTOR
        )
        self.assert_refused(
            "APPROVAL_REPLAYED",
            lambda: auth.verify_for(
                binding(), limits=LIMITS, save_data_protected=True,
                executor_id=EXECUTOR,
            ),
        )

    def test_approval_swap_after_record_read_does_not_change_the_consumed_nonce(self):
        # TOCTOU: the clock callback runs after _verify captured the record.
        # Swapping the approval there must not make the store consume another
        # nonce (or skip the original one).
        store = MemoryNonceStore()
        auth = make_authority(nonce_store=store)
        other = sign(make_record(nonce="2" * 64))
        original = auth._approval

        def swap():
            auth._approval = other
            return NOW

        auth._now = swap
        auth.verify_for(
            binding(), limits=LIMITS, save_data_protected=True, executor_id=EXECUTOR
        )
        self.assertIs(auth._approval, other)
        self.assertFalse(self.consume_directly(store, original.record.nonce))
        self.assertTrue(self.consume_directly(store, other.record.nonce))

    def test_verify_for_passes_one_clock_and_the_signed_expiry_to_the_store(self):
        store = RecordingNonceStore()
        auth = make_authority(nonce_store=store)
        auth.verify_for(
            binding(), limits=LIMITS, save_data_protected=True, executor_id=EXECUTOR
        )
        self.assertEqual(store.calls, [(NONCE, NOW + 100, NOW)])

    def test_verify_without_an_executor_binding_is_refused(self):
        self.assert_refused(
            "APPROVAL_EXECUTOR_UNBOUND",
            lambda: make_authority(executor_id=None).verify(binding()),
        )

    def test_verify_for_rejects_malformed_arguments(self):
        cases = {
            "APPROVAL_LIMITS_INVALID": dict(
                limits=object(), save_data_protected=True, executor_id=EXECUTOR
            ),
            "APPROVAL_SAVE_DATA_INVALID": dict(
                limits=LIMITS, save_data_protected=1, executor_id=EXECUTOR
            ),
            "APPROVAL_EXECUTOR_INVALID": dict(
                limits=LIMITS, save_data_protected=True, executor_id="../path"
            ),
        }
        for code, values in cases.items():
            with self.subTest(code=code):
                self.assert_refused(
                    code,
                    lambda values=values: make_authority().verify_for(binding(), **values),
                )


class ApprovalRecordValidationTests(ApprovalCase):
    def test_record_is_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            make_record().slot = 3

    def test_schema_must_match(self):
        self.assert_refused("APPROVAL_SCHEMA_INVALID", lambda: make_record(schema="other/v1"))

    def test_tokens_are_validated(self):
        cases = {
            "APPROVAL_ID_INVALID": dict(approval_id=""),
            "APPROVAL_KEY_ID_INVALID": dict(key_id="-bad"),
            "APPROVAL_ENVIRONMENT_INVALID": dict(environment_id="../path"),
            "APPROVAL_RUN_ID_INVALID": dict(run_id=""),
            "APPROVAL_NONCE_INVALID": dict(nonce="xyz"),
            "APPROVAL_EXECUTOR_INVALID": dict(executor_id=""),
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(code, lambda overrides=overrides: make_record(**overrides))

    def test_digests_are_validated(self):
        cases = {
            "APPROVAL_FINGERPRINT_INVALID": dict(environment_key_fingerprint="A" * 64),
            "APPROVAL_ROM_SHA256_INVALID": dict(rom_sha256="a" * 63),
            "APPROVAL_BRAM_SHA256_INVALID": dict(bram_image_sha256=None),
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(code, lambda overrides=overrides: make_record(**overrides))

    def test_slot_entry_and_limits_are_validated(self):
        cases = {
            "APPROVAL_SLOT_INVALID": dict(slot=81),
            "APPROVAL_ENTRY_INVALID": dict(entry=0x10000),
            "APPROVAL_LIMITS_INVALID": dict(limits=None),
            "APPROVAL_SAVE_DATA_INVALID": dict(save_data_protected=1),
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(code, lambda overrides=overrides: make_record(**overrides))
        self.assert_refused(
            "APPROVAL_LIMITS_INVALID",
            lambda: make_record(limits=Limits(max_seconds=0.0001)),
        )

    def test_time_window_is_validated(self):
        cases = {
            "APPROVAL_ISSUED_AT_INVALID": dict(issued_at=float("nan")),
            "APPROVAL_NOT_AFTER_INVALID": dict(not_after=float("inf")),
            "APPROVAL_WINDOW_INVALID": dict(not_after=NOW - 10),
            "APPROVAL_TIME_PRECISION_INVALID": dict(issued_at=NOW - 10 + 0.0001),
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(code, lambda overrides=overrides: make_record(**overrides))


class CanonicalEncodingTests(unittest.TestCase):
    def test_seconds_are_encoded_as_integer_milliseconds(self):
        payload = make_record(issued_at=10.5, not_after=20.25).canonical_payload()
        self.assertEqual(payload["issued_at_ms"], 10500)
        self.assertEqual(payload["not_after_ms"], 20250)
        self.assertEqual(payload["limits"]["max_seconds_ms"], 30000)
        self.assertIs(type(payload["issued_at_ms"]), int)
        self.assertIs(type(payload["limits"]["max_seconds_ms"]), int)

    def test_encoding_is_deterministic_and_domain_separated(self):
        record = make_record()
        first = record.signing_bytes()
        second = make_record().signing_bytes()
        self.assertEqual(first, second)
        self.assertTrue(first.startswith(b"pce-refobs/owner-approval/v2\x00"))

    def test_every_signed_field_changes_the_bytes(self):
        base = make_record()
        changes = {
            "approval_id": "approval-2",
            "key_id": "test-only-owner-key-2",
            "environment_id": "other-environment",
            "environment_key_fingerprint": "f" * 64,
            "executor_id": "host-model.other",
            "slot": SLOT + 1,
            "entry": ENTRY + 1,
            "run_id": "run-2",
            "rom_sha256": "c" * 64,
            "bram_image_sha256": "d" * 64,
            "limits": Limits(max_calls=2),
            "save_data_protected": False,
            "issued_at": NOW - 9,
            "not_after": NOW + 101,
            "nonce": "2" * 64,
        }
        # ``schema`` has exactly one valid value; test_schema_must_match covers
        # it. Any future field must be added here or this assertion fails.
        self.assertEqual(
            set(changes) | {"schema"}, {f.name for f in fields(approval.ApprovalRecord)}
        )
        for name, value in changes.items():
            with self.subTest(field=name):
                self.assertNotEqual(
                    base.signing_bytes(), make_record(**{name: value}).signing_bytes()
                )


class OwnerKeyRegistryTests(ApprovalCase):
    def test_production_registry_is_empty_and_unconfigured(self):
        registry = approval.OwnerKeyRegistry.load_production()
        self.assertFalse(registry.is_configured)
        self.assertEqual(registry.keys, ())
        self.assertEqual(registry.get(TEST_KEY_ID), None)

    def test_temporary_test_registry_loads_one_public_key(self):
        self.assertTrue(TEST_REGISTRY.is_configured)
        key = TEST_REGISTRY.get(TEST_KEY_ID)
        self.assertEqual(key.public_key, TEST_PUBLIC_KEY)
        self.assertFalse(key.revoked)
        self.assertIn("TEST_ONLY", _REGISTRY_PATH.read_text(encoding="utf-8"))

    def test_missing_file_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "does-not-exist.json"
            self.assert_refused(
                "OWNER_REGISTRY_UNAVAILABLE",
                lambda: approval.OwnerKeyRegistry.load(missing),
            )

    def test_registry_too_large_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_bytes(b"x" * ((1 << 20) + 1))
            self.assert_refused(
                "OWNER_REGISTRY_TOO_LARGE",
                lambda: approval.OwnerKeyRegistry.load(path),
            )

    def test_duplicate_public_key_is_refused(self):
        key = approval.OwnerKey(
            key_id=TEST_KEY_ID, public_key=TEST_PUBLIC_KEY,
            not_before=0, not_after=NOW + 1000,
        )
        second = approval.OwnerKey(
            key_id="second-key-id", public_key=TEST_PUBLIC_KEY,
            not_before=0, not_after=NOW + 1000,
        )
        self.assert_refused(
            "OWNER_KEY_DUPLICATE",
            lambda: approval.OwnerKeyRegistry([key, second]),
        )
        self.assert_refused(
            "OWNER_KEY_DUPLICATE",
            lambda: approval.OwnerKeyRegistry.from_mapping({
                "schema": approval.REGISTRY_SCHEMA,
                "keys": [
                    {"key_id": TEST_KEY_ID, "public_key": TEST_PUBLIC_KEY.hex(),
                     "not_before": 0, "not_after": NOW + 1000},
                    {"key_id": "second-key-id", "public_key": TEST_PUBLIC_KEY.hex(),
                     "not_before": 0, "not_after": NOW + 1000},
                ],
            }),
        )

    def test_invalid_json_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text("{not json", encoding="utf-8")
            self.assert_refused(
                "OWNER_REGISTRY_MALFORMED",
                lambda: approval.OwnerKeyRegistry.load(path),
            )

    def test_strict_mapping_validation(self):
        key = {
            "key_id": TEST_KEY_ID,
            "public_key": TEST_PUBLIC_KEY.hex(),
            "not_before": 0,
            "not_after": NOW + 1000,
        }
        cases = {
            "OWNER_REGISTRY_MALFORMED": [
                [],
                {"schema": approval.REGISTRY_SCHEMA, "keys": [], "extra": 1},
                {"schema": approval.REGISTRY_SCHEMA, "keys": [dict(key, extra=1)]},
                {"schema": approval.REGISTRY_SCHEMA, "keys": [{"key_id": TEST_KEY_ID}]},
            ],
            "OWNER_REGISTRY_SCHEMA_INVALID": [
                {"schema": "other/v1", "keys": []},
            ],
            "OWNER_PUBLIC_KEY_INVALID": [
                {"schema": approval.REGISTRY_SCHEMA, "keys": [dict(key, public_key="zz")]},
                {"schema": approval.REGISTRY_SCHEMA, "keys": [dict(key, public_key="a" * 63)]},
            ],
            "OWNER_KEY_TIMES_INVALID": [
                {"schema": approval.REGISTRY_SCHEMA, "keys": [dict(key, not_after=0)]},
                {"schema": approval.REGISTRY_SCHEMA, "keys": [dict(key, not_before=float("nan"))]},
            ],
            "OWNER_KEY_DUPLICATE": [
                {"schema": approval.REGISTRY_SCHEMA, "keys": [key, key]},
            ],
            "OWNER_KEY_REVOKED_INVALID": [
                {"schema": approval.REGISTRY_SCHEMA, "keys": [dict(key, revoked=1)]},
            ],
        }
        for code, mappings in cases.items():
            for mapping in mappings:
                with self.subTest(code=code, mapping=mapping):
                    self.assert_refused(
                        code, lambda mapping=mapping: approval.OwnerKeyRegistry.from_mapping(mapping)
                    )

    def test_unknown_top_level_comment_is_allowed(self):
        registry = approval.OwnerKeyRegistry.from_mapping(
            {"schema": approval.REGISTRY_SCHEMA, "comment": "TEST_ONLY", "keys": []}
        )
        self.assertFalse(registry.is_configured)

    def test_empty_registry_is_unconfigured(self):
        self.assertFalse(approval.OwnerKeyRegistry.empty().is_configured)


if __name__ == "__main__":
    unittest.main()
