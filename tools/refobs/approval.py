"""Offline Ed25519 Owner-approval authority (Issue #1297, OD-2 Option A).

An Owner signs one :class:`ApprovalRecord` offline; this module verifies that
signature against a reviewed :class:`OwnerKeyRegistry` and binds the approved
target to the :class:`~refobs.authority.ExecutionBinding` of one observation
attempt. It is a trust boundary, not a credential source:

- No Owner key is configured in this repository. The production registry is
  empty, so every approval refuses with ``APPROVAL_REGISTRY_UNCONFIGURED``.
- A valid signature only proves that the holder of one registered key signed
  the record. It is *not* attested-environment integrity: the environment id is
  an opaque token claimed by the binding, not a remote attestation.
- Replay protection needs an explicit, persistent, atomic
  :class:`NonceStore`. Without one the authority refuses every approval, so the
  production default cannot silently accept a replayed record.
- Every failure is a fixed :class:`~refobs.contract.Refused` code. No path,
  hash, key material or exception text is ever included.

Issue #1305 adds two structural bindings on top of the signed target:
``ApprovalRecord.executor_id`` names the executor implementation the Owner
approved, and :meth:`SignedApprovalAuthority.verify_for` takes the *actual*
run values (limits, save-data condition, executor identity) so the envelope
can never authorize a wider run than the one that was signed. The nonce is
still consumed last, after every other check.

Only the installed ``cryptography`` Ed25519 primitive is used; no cryptography
is implemented here.
"""
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .authority import ExecutionBinding
from .contract import Limits, Refused
from .permit import SLOT_COUNT, is_environment_id

APPROVAL_SCHEMA = "refobs-owner-approval/v2"
REGISTRY_SCHEMA = "refobs-owner-keys/v1"
PRODUCTION_REGISTRY_PATH = (
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "trust", "owner_keys.json")
)

# Fixed domain prefixes keep an approval signature from being valid in any
# other protocol that happens to use the same key.
_APPROVAL_DOMAIN = b"pce-refobs/owner-approval/v2\x00"
_FINGERPRINT_DOMAIN = b"pce-refobs/owner-key-fingerprint/v1\x00"

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_NONCE = re.compile(r"[0-9a-f]{64}\Z")
_SIGNATURE = re.compile(r"[0-9a-f]{128}\Z")


def _is_sha256(value):
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def _is_token(value):
    return isinstance(value, str) and _TOKEN.fullmatch(value) is not None


def _is_finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _round_trips_as_milliseconds(value):
    """True only when the seconds value survives an integer-millisecond round trip."""
    return int(round(value * 1000)) / 1000 == value


def _seconds_to_ms(value):
    """Encode seconds as integer milliseconds, refusing silent quantization."""
    if not _round_trips_as_milliseconds(value):
        raise Refused("APPROVAL_TIME_PRECISION_INVALID")
    return int(round(value * 1000))


def environment_key_fingerprint(*, environment_id, key_id, public_key):
    """Domain-separated fingerprint tying one key id to one environment token."""
    digest = hashlib.sha256()
    digest.update(_FINGERPRINT_DOMAIN)
    digest.update(environment_id.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(key_id.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(public_key)
    return digest.hexdigest()


@dataclass(frozen=True)
class ApprovalRecord:
    """One Owner-signed approval target. All fields are strictly validated.

    ``issued_at`` and ``not_after`` are seconds on the authority clock: the
    canonical encoding converts them to integer milliseconds so the signed
    bytes can never depend on float formatting.
    """

    approval_id: str
    key_id: str
    environment_id: str
    environment_key_fingerprint: str
    executor_id: str
    slot: int
    entry: int
    run_id: str
    rom_sha256: str
    bram_image_sha256: str
    limits: Limits
    save_data_protected: bool
    issued_at: float
    not_after: float
    nonce: str
    schema: str = APPROVAL_SCHEMA

    def __post_init__(self):
        if self.schema != APPROVAL_SCHEMA:
            raise Refused("APPROVAL_SCHEMA_INVALID")
        if not _is_token(self.approval_id):
            raise Refused("APPROVAL_ID_INVALID")
        if not _is_token(self.key_id):
            raise Refused("APPROVAL_KEY_ID_INVALID")
        if not is_environment_id(self.environment_id):
            raise Refused("APPROVAL_ENVIRONMENT_INVALID")
        if not _is_sha256(self.environment_key_fingerprint):
            raise Refused("APPROVAL_FINGERPRINT_INVALID")
        if not _is_token(self.executor_id):
            raise Refused("APPROVAL_EXECUTOR_INVALID")
        if type(self.slot) is not int or not 0 <= self.slot < SLOT_COUNT:
            raise Refused("APPROVAL_SLOT_INVALID")
        if type(self.entry) is not int or not 0 <= self.entry <= 0xFFFF:
            raise Refused("APPROVAL_ENTRY_INVALID")
        if not isinstance(self.run_id, str) or _RUN_ID.fullmatch(self.run_id) is None:
            raise Refused("APPROVAL_RUN_ID_INVALID")
        if not _is_sha256(self.rom_sha256):
            raise Refused("APPROVAL_ROM_SHA256_INVALID")
        if not _is_sha256(self.bram_image_sha256):
            raise Refused("APPROVAL_BRAM_SHA256_INVALID")
        if type(self.limits) is not Limits:
            raise Refused("APPROVAL_LIMITS_INVALID")
        if not _is_finite_number(self.limits.max_seconds):
            raise Refused("APPROVAL_LIMITS_INVALID")
        if not _round_trips_as_milliseconds(self.limits.max_seconds):
            raise Refused("APPROVAL_LIMITS_INVALID")
        if type(self.save_data_protected) is not bool:
            raise Refused("APPROVAL_SAVE_DATA_INVALID")
        if not _is_finite_number(self.issued_at) or self.issued_at < 0:
            raise Refused("APPROVAL_ISSUED_AT_INVALID")
        if not _is_finite_number(self.not_after) or self.not_after < 0:
            raise Refused("APPROVAL_NOT_AFTER_INVALID")
        if self.not_after <= self.issued_at:
            raise Refused("APPROVAL_WINDOW_INVALID")
        _seconds_to_ms(self.issued_at)
        _seconds_to_ms(self.not_after)
        if not isinstance(self.nonce, str) or _NONCE.fullmatch(self.nonce) is None:
            raise Refused("APPROVAL_NONCE_INVALID")

    def canonical_payload(self):
        """Deterministic, typed payload of the signed fields."""
        return {
            "schema": self.schema,
            "approval_id": self.approval_id,
            "key_id": self.key_id,
            "environment_id": self.environment_id,
            "environment_key_fingerprint": self.environment_key_fingerprint,
            "executor_id": self.executor_id,
            "slot": self.slot,
            "entry": self.entry,
            "run_id": self.run_id,
            "rom_sha256": self.rom_sha256,
            "bram_image_sha256": self.bram_image_sha256,
            "limits": {
                "max_calls": self.limits.max_calls,
                "max_instructions": self.limits.max_instructions,
                "max_seconds_ms": _seconds_to_ms(self.limits.max_seconds),
            },
            "save_data_protected": self.save_data_protected,
            "issued_at_ms": _seconds_to_ms(self.issued_at),
            "not_after_ms": _seconds_to_ms(self.not_after),
            "nonce": self.nonce,
        }

    def signing_bytes(self):
        """Domain-separated canonical bytes covered by the Ed25519 signature."""
        encoded = json.dumps(
            self.canonical_payload(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )
        return _APPROVAL_DOMAIN + encoded.encode("ascii")


@dataclass(frozen=True)
class SignedApproval:
    """An :class:`ApprovalRecord` plus its detached Ed25519 signature (hex)."""

    record: ApprovalRecord
    signature: str

    def __post_init__(self):
        if type(self.record) is not ApprovalRecord:
            raise Refused("APPROVAL_MALFORMED")
        if not isinstance(self.signature, str) or _SIGNATURE.fullmatch(self.signature) is None:
            raise Refused("APPROVAL_SIGNATURE_INVALID")


@dataclass(frozen=True)
class OwnerKey:
    """One reviewed Owner public key with its validity window and revocation."""

    key_id: str
    public_key: bytes
    not_before: float
    not_after: float
    revoked: bool = False

    def __post_init__(self):
        if not _is_token(self.key_id):
            raise Refused("OWNER_KEY_ID_INVALID")
        if type(self.public_key) is not bytes or len(self.public_key) != 32:
            raise Refused("OWNER_PUBLIC_KEY_INVALID")
        if not _is_finite_number(self.not_before) or self.not_before < 0:
            raise Refused("OWNER_KEY_TIMES_INVALID")
        if not _is_finite_number(self.not_after) or self.not_after <= self.not_before:
            raise Refused("OWNER_KEY_TIMES_INVALID")
        if type(self.revoked) is not bool:
            raise Refused("OWNER_KEY_REVOKED_INVALID")

    @property
    def public_key_hex(self):
        return self.public_key.hex()


class OwnerKeyRegistry:
    """Strict, immutable Owner key registry.

    An empty (or absent) registry is unconfigured: the authority refuses every
    approval instead of trusting a built-in key.
    """

    def __init__(self, keys=()):
        keys = tuple(keys)
        by_id = {}
        by_public_key = {}
        for key in keys:
            if type(key) is not OwnerKey:
                raise Refused("OWNER_REGISTRY_MALFORMED")
            if key.key_id in by_id:
                raise Refused("OWNER_KEY_DUPLICATE")
            # Revocation is per key id, so a second key id for the same public
            # key would bypass it. One public key, one registry entry.
            if key.public_key in by_public_key:
                raise Refused("OWNER_KEY_DUPLICATE")
            by_id[key.key_id] = key
            by_public_key[key.public_key] = key.key_id
        self._keys = keys
        self._by_id = by_id

    @classmethod
    def empty(cls):
        return cls(())

    @property
    def keys(self):
        return self._keys

    @property
    def is_configured(self):
        return bool(self._keys)

    def get(self, key_id):
        return self._by_id.get(key_id)

    @classmethod
    def from_mapping(cls, data):
        if type(data) is not dict:
            raise Refused("OWNER_REGISTRY_MALFORMED")
        if set(data) - {"schema", "comment", "keys"}:
            raise Refused("OWNER_REGISTRY_MALFORMED")
        if data.get("schema") != REGISTRY_SCHEMA:
            raise Refused("OWNER_REGISTRY_SCHEMA_INVALID")
        entries = data.get("keys")
        if type(entries) is not list:
            raise Refused("OWNER_REGISTRY_MALFORMED")
        keys = []
        for entry in entries:
            if type(entry) is not dict:
                raise Refused("OWNER_REGISTRY_MALFORMED")
            if set(entry) - {"key_id", "public_key", "not_before", "not_after", "revoked"}:
                raise Refused("OWNER_REGISTRY_MALFORMED")
            if not {"key_id", "public_key", "not_before", "not_after"} <= set(entry):
                raise Refused("OWNER_REGISTRY_MALFORMED")
            public_key_hex = entry["public_key"]
            if (not isinstance(public_key_hex, str)
                    or _SHA256.fullmatch(public_key_hex) is None):
                raise Refused("OWNER_PUBLIC_KEY_INVALID")
            try:
                public_key = bytes.fromhex(public_key_hex)
            except ValueError:
                raise Refused("OWNER_PUBLIC_KEY_INVALID") from None
            keys.append(
                OwnerKey(
                    key_id=entry["key_id"],
                    public_key=public_key,
                    not_before=entry["not_before"],
                    not_after=entry["not_after"],
                    revoked=entry.get("revoked", False),
                )
            )
        return cls(keys)

    @classmethod
    def load(cls, path):
        try:
            with open(os.fspath(path), "rb") as handle:
                raw = handle.read(1 << 20)
                if handle.read(1):
                    raise Refused("OWNER_REGISTRY_TOO_LARGE")
        except Refused:
            raise
        except (OSError, TypeError, ValueError):
            raise Refused("OWNER_REGISTRY_UNAVAILABLE") from None
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise Refused("OWNER_REGISTRY_MALFORMED") from None
        return cls.from_mapping(data)

    @classmethod
    def load_production(cls):
        return cls.load(PRODUCTION_REGISTRY_PATH)


@runtime_checkable
class NonceStore(Protocol):
    """Persistent, atomic replay guard.

    ``consume`` must durably mark ``nonce`` before returning ``True`` for its
    first use, and must return ``False`` for every later use. Implementations
    must be atomic across concurrent callers and processes, and must keep
    ``nonce`` at least until ``not_after`` (the owning approval's expiry) so a
    replay can never become possible again while the approval is valid.

    ``now`` is the clock value the authority already used for its record
    checks. Implementations should use it instead of a second clock source.
    """

    def consume(self, nonce: str, *, not_after: float, now: float | None = None) -> bool: ...


class SignedApprovalAuthority:
    """Verify one signed Owner approval against one execution binding.

    Implements :class:`~refobs.authority.ApprovalAuthority`. Every construction
    or verification problem becomes a fixed refusal code.
    """

    def __init__(self, *, approval, registry, now, expected_limits,
                 nonce_store=None, expected_save_data_protected=True,
                 expected_executor_id=None):
        if type(approval) is not SignedApproval:
            raise Refused("APPROVAL_MALFORMED")
        if registry is None:
            registry = OwnerKeyRegistry.empty()
        if type(registry) is not OwnerKeyRegistry:
            raise Refused("OWNER_REGISTRY_MALFORMED")
        if not callable(now):
            raise Refused("APPROVAL_CLOCK_INVALID")
        if type(expected_limits) is not Limits:
            raise Refused("APPROVAL_LIMITS_INVALID")
        if nonce_store is not None and not callable(getattr(nonce_store, "consume", None)):
            raise Refused("APPROVAL_NONCE_STORE_UNAVAILABLE")
        if type(expected_save_data_protected) is not bool:
            raise Refused("APPROVAL_SAVE_DATA_INVALID")
        if expected_executor_id is not None and not _is_token(expected_executor_id):
            raise Refused("APPROVAL_EXECUTOR_INVALID")
        self._approval = approval
        self._registry = registry
        self._now = now
        self._expected_limits = expected_limits
        self._nonce_store = nonce_store
        self._expected_save_data_protected = expected_save_data_protected
        self._expected_executor_id = expected_executor_id

    def verify(self, binding):
        """Verify against the values pinned at construction time.

        This is the :class:`~refobs.authority.ApprovalAuthority` protocol entry
        point used by authorities that have no per-run structural inputs. The
        envelope prefers :meth:`verify_for` when it exists.

        ``expected_executor_id`` must be pinned for this path: without it
        ``verify`` refuses with ``APPROVAL_EXECUTOR_UNBOUND`` instead of
        skipping the executor binding.
        """
        return self._guarded(
            binding,
            limits=self._expected_limits,
            save_data_protected=self._expected_save_data_protected,
            executor_id=self._expected_executor_id,
        )

    def verify_for(self, binding, *, limits, save_data_protected, executor_id):
        """Verify the *actual* run values against the signed record.

        ``limits`` is the exact :class:`~refobs.contract.Limits` handed to
        authorize/consume/deadline, ``save_data_protected`` is the run's real
        BRAM save-data condition, and ``executor_id`` is the executor's
        declared identity token. A mismatch refuses before the nonce is
        consumed, so a widened run can never spend the approval.
        """
        if type(limits) is not Limits:
            raise Refused("APPROVAL_LIMITS_INVALID")
        if type(save_data_protected) is not bool:
            raise Refused("APPROVAL_SAVE_DATA_INVALID")
        if not _is_token(executor_id):
            raise Refused("APPROVAL_EXECUTOR_INVALID")
        return self._guarded(
            binding,
            limits=limits,
            save_data_protected=save_data_protected,
            executor_id=executor_id,
        )

    def _guarded(self, binding, *, limits, save_data_protected, executor_id):
        try:
            self._verify(
                binding,
                limits=limits,
                save_data_protected=save_data_protected,
                executor_id=executor_id,
            )
        except Refused:
            raise
        except Exception:
            # Never leak a traceback, exception text or a partial decision.
            raise Refused("APPROVAL_VERIFICATION_FAILED") from None

    def _verify(self, binding, *, limits, save_data_protected, executor_id):
        if type(binding) is not ExecutionBinding:
            raise Refused("BINDING_MALFORMED")
        if not self._registry.is_configured:
            raise Refused("APPROVAL_REGISTRY_UNCONFIGURED")

        # Capture the signed object once: every later check (signature, target,
        # nonce) uses this snapshot, never a re-read that a concurrent swap
        # could redirect.
        signed = self._approval
        record = signed.record
        key = self._registry.get(record.key_id)
        if key is None:
            raise Refused("APPROVAL_KEY_UNKNOWN")
        if key.revoked:
            raise Refused("APPROVAL_KEY_REVOKED")

        now = self._now()
        if not _is_finite_number(now):
            raise Refused("APPROVAL_CLOCK_INVALID")
        if now < key.not_before:
            raise Refused("APPROVAL_KEY_NOT_YET_VALID")
        if now >= key.not_after:
            raise Refused("APPROVAL_KEY_EXPIRED")

        if not _signature_valid(
            key.public_key, signed.signature, record.signing_bytes()
        ):
            raise Refused("APPROVAL_SIGNATURE_INVALID")

        expected_fingerprint = environment_key_fingerprint(
            environment_id=record.environment_id,
            key_id=record.key_id,
            public_key=key.public_key,
        )
        if record.environment_key_fingerprint != expected_fingerprint:
            raise Refused("APPROVAL_ENVIRONMENT_KEY_MISMATCH")

        if record.issued_at > now:
            raise Refused("APPROVAL_RECORD_NOT_YET_VALID")
        if now >= record.not_after:
            raise Refused("APPROVAL_RECORD_EXPIRED")

        if record.slot != binding.slot:
            raise Refused("APPROVAL_SLOT_MISMATCH")
        if record.entry != binding.entry:
            raise Refused("APPROVAL_ENTRY_MISMATCH")
        if record.run_id != binding.run_id:
            raise Refused("APPROVAL_RUN_MISMATCH")
        if record.rom_sha256 != binding.rom_sha256:
            raise Refused("APPROVAL_ROM_SHA256_MISMATCH")
        if record.bram_image_sha256 != binding.bram_image_sha256:
            raise Refused("APPROVAL_BRAM_SHA256_MISMATCH")
        if record.environment_id != binding.environment_id:
            raise Refused("APPROVAL_ENVIRONMENT_MISMATCH")

        if record.limits != limits:
            raise Refused("APPROVAL_LIMITS_MISMATCH")
        if record.save_data_protected is not True:
            raise Refused("APPROVAL_SAVE_DATA_NOT_PROTECTED")
        if save_data_protected is not True:
            raise Refused("APPROVAL_SAVE_DATA_MISMATCH")
        if executor_id is None:
            raise Refused("APPROVAL_EXECUTOR_UNBOUND")
        if record.executor_id != executor_id:
            raise Refused("APPROVAL_EXECUTOR_MISMATCH")

        # Replay check is last and atomic: only a fully valid approval consumes
        # its nonce. A missing store refuses instead of accepting a replay.
        if self._nonce_store is None:
            raise Refused("APPROVAL_NONCE_STORE_UNAVAILABLE")
        try:
            first_use = self._nonce_store.consume(
                record.nonce, not_after=record.not_after, now=now
            )
        except Refused:
            # A fixed store refusal (busy, clock rollback, ...) is already a
            # sanitized code: keep it so the cause stays diagnosable.
            raise
        except Exception:
            raise Refused("APPROVAL_NONCE_STORE_ERROR") from None
        if first_use is not True:
            if first_use is False:
                raise Refused("APPROVAL_REPLAYED")
            raise Refused("APPROVAL_NONCE_STORE_ERROR")


def _signature_valid(public_key, signature_hex, message):
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            bytes.fromhex(signature_hex), message
        )
        return True
    except Exception:
        # Malformed key, malformed signature and bad signature are one fixed
        # refusal; no crypto detail escapes.
        return False
