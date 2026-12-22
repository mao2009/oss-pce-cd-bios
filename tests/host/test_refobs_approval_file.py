"""Host-only tests for the signed Owner-approval file adapter (Issue #1297).

Synthetic only: an ephemeral Ed25519 keypair is generated at runtime inside a
temporary directory, the registry contains only its public key, and the replay
guard is a temporary SQLite file. No private key is stored in the repository,
no test reads ``./rom`` or media, and no reference callee is executed. A
successful signature here is never ABI evidence.

The signed documents are built exactly like the offline CLI's output --
``{"record": <canonical payload>, "signature": <hex>}`` with the signature over
``ApprovalRecord.signing_bytes()`` -- using the installed Ed25519 primitive.
"""
import inspect
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import approval, authority, nonce_store  # noqa: E402
from refobs.approval_file import (  # noqa: E402
    MAX_SIGNED_APPROVAL_BYTES,
    load_signed_approval,
    record_from_payload,
    verify_and_consume,
)
from refobs.contract import Limits, Refused  # noqa: E402

KEY_ID = "test-only-owner-key-1"
OTHER_KEY_ID = "test-only-owner-key-2"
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


def raw_public_key(private_key):
    return private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )


class ApprovalFileCase(unittest.TestCase):
    def setUp(self):
        self._directory = tempfile.TemporaryDirectory(prefix="refobs-approval-file-")
        self.addCleanup(self._directory.cleanup)
        self.directory = Path(self._directory.name)
        self.private_key = Ed25519PrivateKey.generate()
        self.public_key = raw_public_key(self.private_key)
        self.registry = approval.OwnerKeyRegistry([
            approval.OwnerKey(
                key_id=KEY_ID,
                public_key=self.public_key,
                not_before=0.0,
                not_after=NOW + 1000,
            )
        ])
        self.nonce_store = nonce_store.NonceStore(
            path=self.directory / "nonces.sqlite3",
            namespace="test-only-approval-file",
        )

    def assert_refused(self, code, callable_object):
        with self.assertRaises(Refused) as caught:
            callable_object()
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)

    def record(self, **overrides):
        values = dict(
            approval_id="approval-1",
            key_id=KEY_ID,
            environment_id=ENVIRONMENT,
            environment_key_fingerprint=approval.environment_key_fingerprint(
                environment_id=ENVIRONMENT,
                key_id=KEY_ID,
                public_key=self.public_key,
            ),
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

    def sign(self, record=None):
        record = record or self.record()
        return self.private_key.sign(record.signing_bytes()).hex()

    def signed_document(self, record=None, signature=None):
        record = record or self.record()
        return {
            "record": record.canonical_payload(),
            "signature": self.sign(record) if signature is None else signature,
        }

    def write_text(self, text, name="signed.json"):
        path = self.directory / name
        path.write_text(text, encoding="utf-8")
        return path

    def write_signed(self, record=None, signature=None, name="signed.json"):
        document = self.signed_document(record, signature)
        return self.write_text(json.dumps(document, sort_keys=True, indent=2), name)

    def load(self, record=None, signature=None):
        return load_signed_approval(self.write_signed(record, signature))

    def verify(self, signed, **overrides):
        values = dict(
            registry=self.registry,
            binding=binding(),
            limits=LIMITS,
            save_data_protected=True,
            executor_id=EXECUTOR,
            nonce_store=self.nonce_store,
            now=lambda: NOW,
        )
        values.update(overrides)
        return verify_and_consume(signed, **values)


class LoadSignedApprovalTests(ApprovalFileCase):
    def test_load_returns_the_signed_record(self):
        record = self.record()
        loaded = self.load(record)
        self.assertIsInstance(loaded, approval.SignedApproval)
        self.assertEqual(loaded.record.canonical_payload(), record.canonical_payload())
        self.assertEqual(loaded.signature, self.sign(record))

    def test_load_accepts_the_cli_document_shape_only(self):
        document = self.signed_document()
        self.assertEqual(set(document), {"record", "signature"})

    def test_missing_file_is_refused(self):
        self.assert_refused(
            "APPROVAL_SIGNED_UNAVAILABLE",
            lambda: load_signed_approval(self.directory / "absent.json"),
        )

    def test_directory_is_refused(self):
        self.assert_refused(
            "APPROVAL_SIGNED_UNAVAILABLE", lambda: load_signed_approval(self.directory)
        )

    def test_symlink_is_not_followed(self):
        target = self.write_signed()
        link = self.directory / "link.json"
        os.symlink(target, link)
        self.assert_refused(
            "APPROVAL_SIGNED_UNAVAILABLE", lambda: load_signed_approval(link)
        )

    @unittest.skipUnless(hasattr(os, "mkfifo"), "mkfifo is unavailable")
    def test_fifo_is_refused_without_blocking(self):
        # O_NONBLOCK makes the open return so fstat can refuse the FIFO; a
        # blocking open would hang this test instead of failing it.
        fifo = self.directory / "approval.fifo"
        os.mkfifo(fifo)
        self.assert_refused(
            "APPROVAL_SIGNED_UNAVAILABLE", lambda: load_signed_approval(fifo)
        )

    def test_invalid_path_type_is_refused(self):
        for value in (None, 1, b"bytes-path", "", "with\x00nul"):
            with self.subTest(value=value):
                self.assert_refused(
                    "APPROVAL_SIGNED_UNAVAILABLE",
                    lambda value=value: load_signed_approval(value),
                )

    def test_oversized_input_is_refused(self):
        path = self.directory / "huge.json"
        path.write_bytes(b" " * (MAX_SIGNED_APPROVAL_BYTES + 1))
        self.assert_refused(
            "APPROVAL_SIGNED_TOO_LARGE", lambda: load_signed_approval(path)
        )

    def test_input_at_the_cap_is_not_rejected_as_oversized(self):
        document = self.signed_document()
        text = json.dumps(document)
        padded = text + " " * (MAX_SIGNED_APPROVAL_BYTES - len(text))
        path = self.write_text(padded)
        self.assertEqual(load_signed_approval(path).record.slot, SLOT)

    def test_malformed_json_is_refused(self):
        for text in ("", "{not json", '{"record": {}, "signature": "00"} trailing'):
            with self.subTest(text=text):
                self.assert_refused(
                    "APPROVAL_SIGNED_MALFORMED",
                    lambda text=text: load_signed_approval(self.write_text(text)),
                )

    def test_non_utf8_input_is_refused(self):
        path = self.directory / "binary.json"
        path.write_bytes(b"\xff\xfe")
        self.assert_refused(
            "APPROVAL_SIGNED_MALFORMED", lambda: load_signed_approval(path)
        )

    def test_non_object_document_is_refused(self):
        for document in ([], "text", 1, None, True):
            with self.subTest(document=document):
                self.assert_refused(
                    "APPROVAL_SIGNED_MALFORMED",
                    lambda document=document: load_signed_approval(
                        self.write_text(json.dumps(document))
                    ),
                )

    def test_unknown_top_level_key_is_refused(self):
        document = self.signed_document()
        document["extra"] = 1
        self.assert_refused(
            "APPROVAL_SIGNED_MALFORMED",
            lambda: load_signed_approval(self.write_text(json.dumps(document))),
        )

    def test_missing_top_level_key_is_refused(self):
        for field in ("record", "signature"):
            with self.subTest(field=field):
                document = self.signed_document()
                del document[field]
                self.assert_refused(
                    "APPROVAL_SIGNED_MALFORMED",
                    lambda document=document: load_signed_approval(
                        self.write_text(json.dumps(document))
                    ),
                )

    def test_duplicate_top_level_key_is_refused(self):
        document = self.signed_document()
        payload = canonical(document["record"])
        text = '{"record":%s,"signature":"%s","signature":"%s"}' % (
            payload, document["signature"], document["signature"]
        )
        self.assert_refused(
            "APPROVAL_SIGNED_MALFORMED",
            lambda: load_signed_approval(self.write_text(text)),
        )

    def test_duplicate_nested_key_is_refused(self):
        document = self.signed_document()
        payload = canonical(document["record"])
        duplicated = payload.replace(
            '"slot":%d' % SLOT, '"slot":%d,"slot":%d' % (SLOT, SLOT), 1
        )
        self.assertNotEqual(duplicated, payload)
        text = '{"record":%s,"signature":"%s"}' % (duplicated, document["signature"])
        self.assert_refused(
            "APPROVAL_SIGNED_MALFORMED",
            lambda: load_signed_approval(self.write_text(text)),
        )

    def test_nan_and_infinity_are_refused(self):
        document = self.signed_document()
        payload = canonical(document["record"])
        issued = '"issued_at_ms":%d' % int((NOW - 10) * 1000)
        self.assertIn(issued, payload)
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant):
                text = '{"record":%s,"signature":"%s"}' % (
                    payload.replace(issued, '"issued_at_ms":%s' % constant),
                    document["signature"],
                )
                self.assert_refused(
                    "APPROVAL_SIGNED_MALFORMED",
                    lambda text=text: load_signed_approval(self.write_text(text)),
                )

    def test_wrong_types_are_refused(self):
        document = self.signed_document()
        cases = {
            "APPROVAL_PAYLOAD_MALFORMED": dict(document, record=[]),
            "APPROVAL_SIGNED_MALFORMED": dict(document, signature=1),
            "APPROVAL_SIGNATURE_INVALID": dict(document, signature="zz"),
            "APPROVAL_PAYLOAD_MALFORMED": dict(
                document, record={"limits": document["record"]["limits"]}
            ),
        }
        for code, value in cases.items():
            with self.subTest(code=code):
                self.assert_refused(
                    code,
                    lambda value=value: load_signed_approval(
                        self.write_text(json.dumps(value))
                    ),
                )


class RecordFromPayloadTests(ApprovalFileCase):
    def test_round_trip_is_the_inverse_of_canonical_payload(self):
        record = self.record()
        rebuilt = record_from_payload(record.canonical_payload())
        self.assertEqual(rebuilt, record)
        self.assertEqual(
            canonical(rebuilt.canonical_payload()),
            canonical(record.canonical_payload()),
        )

    def test_drift_is_refused(self):
        base = self.record().canonical_payload()
        cases = []
        extra = dict(base)
        extra["note"] = "not signed"
        cases.append(extra)
        float_time = dict(base, issued_at_ms=float(base["issued_at_ms"]))
        cases.append(float_time)
        float_limits = dict(base)
        float_limits["limits"] = dict(
            base["limits"], max_seconds_ms=float(base["limits"]["max_seconds_ms"])
        )
        cases.append(float_limits)
        for payload in cases:
            with self.subTest(payload=payload):
                self.assert_refused(
                    "APPROVAL_PAYLOAD_DRIFT",
                    lambda payload=payload: record_from_payload(payload),
                )

    def test_malformed_payloads_are_refused(self):
        base = self.record().canonical_payload()
        cases = [None, [], "payload", {}, dict(base, limits=[]),
                 dict(base, issued_at_ms=10**400),
                 dict(base, limits=dict(base["limits"], max_seconds_ms=10**400))]
        for payload in cases:
            with self.subTest(payload=payload):
                self.assert_refused(
                    "APPROVAL_PAYLOAD_MALFORMED",
                    lambda payload=payload: record_from_payload(payload),
                )
        for field in base:
            with self.subTest(missing=field):
                partial = dict(base)
                del partial[field]
                self.assert_refused(
                    "APPROVAL_PAYLOAD_MALFORMED",
                    lambda partial=partial: record_from_payload(partial),
                )


class VerifyAndConsumeTests(ApprovalFileCase):
    def test_valid_approval_verifies_and_consumes_the_nonce_once(self):
        signed = self.load()
        self.assertIsNone(self.verify(signed))
        self.assert_refused("APPROVAL_REPLAYED", lambda: self.verify(signed))

    def test_tampered_payload_is_refused(self):
        document = self.signed_document()
        document["record"]["run_id"] = "run-2"
        signed = load_signed_approval(self.write_text(json.dumps(document)))
        self.assertEqual(signed.record.run_id, "run-2")
        self.assert_refused("APPROVAL_SIGNATURE_INVALID", lambda: self.verify(signed))

    def test_tampered_signature_is_refused(self):
        signature = self.sign()
        flipped = ("0" if signature[0] != "0" else "1") + signature[1:]
        signed = self.load(signature=flipped)
        self.assert_refused("APPROVAL_SIGNATURE_INVALID", lambda: self.verify(signed))

    def test_expired_record_is_refused(self):
        signed = self.load()
        self.assert_refused(
            "APPROVAL_RECORD_EXPIRED",
            lambda: self.verify(signed, now=lambda: NOW + 200),
        )

    def test_not_yet_valid_record_is_refused(self):
        signed = self.load()
        self.assert_refused(
            "APPROVAL_RECORD_NOT_YET_VALID",
            lambda: self.verify(signed, now=lambda: NOW - 20),
        )

    def test_wrong_target_is_refused(self):
        signed = self.load()
        cases = {
            "APPROVAL_SLOT_MISMATCH": dict(binding=binding(slot=SLOT + 1)),
            "APPROVAL_ENTRY_MISMATCH": dict(binding=binding(entry=ENTRY + 1)),
            "APPROVAL_RUN_MISMATCH": dict(binding=binding(run_id="run-2")),
            "APPROVAL_ROM_SHA256_MISMATCH": dict(binding=binding(rom_sha256="c" * 64)),
            "APPROVAL_BRAM_SHA256_MISMATCH": dict(
                binding=binding(bram_image_sha256="d" * 64)
            ),
            "APPROVAL_ENVIRONMENT_MISMATCH": dict(
                binding=binding(environment_id="other-environment")
            ),
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(
                    code, lambda overrides=overrides: self.verify(signed, **overrides)
                )

    def test_unregistered_key_is_refused(self):
        other_public = raw_public_key(Ed25519PrivateKey.generate())
        registry = approval.OwnerKeyRegistry([
            approval.OwnerKey(
                key_id=OTHER_KEY_ID,
                public_key=other_public,
                not_before=0.0,
                not_after=NOW + 1000,
            )
        ])
        signed = self.load()
        self.assert_refused(
            "APPROVAL_KEY_UNKNOWN", lambda: self.verify(signed, registry=registry)
        )

    def test_unconfigured_registry_is_refused(self):
        signed = self.load()
        self.assert_refused(
            "APPROVAL_REGISTRY_UNCONFIGURED",
            lambda: self.verify(signed, registry=approval.OwnerKeyRegistry.empty()),
        )

    def test_run_value_mismatches_are_refused(self):
        signed = self.load()
        cases = {
            "APPROVAL_LIMITS_MISMATCH": dict(
                limits=Limits(max_calls=2, max_instructions=1000, max_seconds=30.0)
            ),
            "APPROVAL_SAVE_DATA_MISMATCH": dict(save_data_protected=False),
            "APPROVAL_EXECUTOR_MISMATCH": dict(executor_id="host-model.other"),
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(
                    code, lambda overrides=overrides: self.verify(signed, **overrides)
                )

    def test_refused_attempt_does_not_spend_the_approval(self):
        signed = self.load()
        self.assert_refused(
            "APPROVAL_RUN_MISMATCH",
            lambda: self.verify(signed, binding=binding(run_id="run-2")),
        )
        self.assertIsNone(self.verify(signed))

    def test_missing_nonce_store_is_refused(self):
        signed = self.load()
        self.assert_refused(
            "APPROVAL_NONCE_STORE_UNAVAILABLE",
            lambda: self.verify(signed, nonce_store=None),
        )

    def test_non_callable_clock_is_refused(self):
        signed = self.load()
        self.assert_refused(
            "APPROVAL_CLOCK_INVALID", lambda: self.verify(signed, now=NOW)
        )

    def test_malformed_signed_approval_is_refused(self):
        for value in (None, self.record(), object()):
            with self.subTest(value=value):
                self.assert_refused(
                    "APPROVAL_MALFORMED", lambda value=value: self.verify(value)
                )


class NoPrivateKeyTests(unittest.TestCase):
    def test_the_public_api_accepts_no_private_key_material(self):
        forbidden = ("private", "secret", "passphrase", "seed", "key_file")
        expected_first = {
            load_signed_approval: "path",
            record_from_payload: "payload",
            verify_and_consume: "signed",
        }
        for function, first in expected_first.items():
            with self.subTest(function=function.__name__):
                names = list(inspect.signature(function).parameters)
                self.assertEqual(names[0], first)
                for name in names:
                    self.assertFalse(
                        any(word in name.lower() for word in forbidden), name
                    )


if __name__ == "__main__":
    unittest.main()
