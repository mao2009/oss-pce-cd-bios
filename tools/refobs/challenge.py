"""Environment challenge/response with nonce, expiry and replay refusal.

This is a freshness proof for one execution environment, separate from Owner
authorization (Issue #1297, Lane F):

- A :class:`Challenge` is a random 32-byte nonce plus an issued/expiry window
  for one opaque environment id.
- :class:`EnvironmentResponder` proves possession of an environment secret by
  returning ``HMAC-SHA256(secret, transcript)`` over a domain-separated,
  canonical transcript.
- :func:`verify_challenge_response` checks the response against the expected
  environment, the current clock, the caller's secret lookup and a single-use
  replay store. :class:`~refobs.nonce_store.NonceStore` (namespace
  ``env-challenge``) is the production-capable store; an in-memory store is a
  test double only.

What a valid response proves: **possession of an environment secret**. It is
NOT hardware measurement or attestation -- the environment id is an opaque
token, never a measured identity -- and it is distinct from an Owner signature
approval that authorizes a run. This module never authorizes execution, never
flips the JSR gate and makes no ABI claim.

For a concrete launch, :func:`verify_for_launch` additionally requires the
challenge to come from this verifier's :class:`ChallengeIssuer` registry and to
be bound to the exact :class:`~refobs.authority.ExecutionBinding` recorded when
it was issued. The registry is process-local and bounded by default; an
optional :class:`ChallengeIssuanceStore` makes issuance durable across
restarts. A successful launch verification still never authorizes a run: the
Owner's signed approval (``approval.SignedApprovalAuthority``) is a separate,
independent gate, and both must pass before the execution envelope can act.

Every failure is a fixed :class:`~refobs.contract.Refused` code. No secret,
nonce, path or exception text is ever included.
"""
import hashlib
import hmac
import json
import math
import os
import re
import threading
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .authority import ExecutionBinding
from .contract import Refused
from .permit import is_environment_id

CHALLENGE_SCHEMA = "refobs-environment-challenge/v1"
RESPONSE_SCHEMA = "refobs-environment-response/v1"

# Fixed domain prefix: a proof for one protocol can never be replayed into
# another protocol that happens to use the same environment secret.
CHALLENGE_DOMAIN = b"refobs/environment-challenge/v1\x00"

MIN_TTL_SECONDS = 1
MAX_TTL_SECONDS = 300
NONCE_BYTES = 32

# Default bound on the process-local issuance registry. A full registry refuses
# new issuance instead of silently forgetting a still-valid challenge.
ISSUER_MAX_PENDING = 256

_NONCE = re.compile(r"[0-9a-f]{64}\Z")
_PROOF = re.compile(r"[0-9a-f]{64}\Z")


def _is_finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _seconds_to_ms(value, code):
    """Encode seconds as integer milliseconds, refusing silent quantization."""
    if not _is_finite_number(value):
        raise Refused(code)
    milliseconds = int(round(value * 1000))
    if milliseconds / 1000 != value:
        raise Refused(code)
    return milliseconds


@dataclass(frozen=True)
class Challenge:
    """One environment challenge. All fields are strictly validated.

    ``issued_at`` and ``expires_at`` are seconds on the caller's clock. The
    canonical transcript converts them to integer milliseconds so the signed
    bytes never depend on float formatting.
    """

    environment_id: str
    nonce: str
    issued_at: float
    expires_at: float
    schema: str = CHALLENGE_SCHEMA

    def __post_init__(self):
        if self.schema != CHALLENGE_SCHEMA:
            raise Refused("CHALLENGE_INVALID")
        if not is_environment_id(self.environment_id):
            raise Refused("CHALLENGE_INVALID")
        if not isinstance(self.nonce, str) or _NONCE.fullmatch(self.nonce) is None:
            raise Refused("CHALLENGE_INVALID")
        if not _is_finite_number(self.issued_at) or self.issued_at < 0:
            raise Refused("CHALLENGE_INVALID")
        if not _is_finite_number(self.expires_at) or self.expires_at < 0:
            raise Refused("CHALLENGE_INVALID")
        issued_ms = _seconds_to_ms(self.issued_at, "CHALLENGE_INVALID")
        expires_ms = _seconds_to_ms(self.expires_at, "CHALLENGE_INVALID")
        ttl_ms = expires_ms - issued_ms
        if not MIN_TTL_SECONDS * 1000 <= ttl_ms <= MAX_TTL_SECONDS * 1000:
            raise Refused("CHALLENGE_TTL_INVALID")

    def transcript(self):
        """Domain-separated canonical bytes covered by the response proof."""
        if self.schema != CHALLENGE_SCHEMA:
            raise Refused("CHALLENGE_INVALID")
        payload = {
            "schema": self.schema,
            "environment_id": self.environment_id,
            "nonce": self.nonce,
            "issued_at_ms": _seconds_to_ms(self.issued_at, "CHALLENGE_INVALID"),
            "expires_at_ms": _seconds_to_ms(self.expires_at, "CHALLENGE_INVALID"),
        }
        try:
            encoded = json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            )
        except (TypeError, ValueError):
            raise Refused("CHALLENGE_INVALID") from None
        return CHALLENGE_DOMAIN + encoded.encode("ascii")


@dataclass(frozen=True)
class ChallengeResponse:
    """One environment proof: the challenged identity plus its HMAC proof."""

    environment_id: str
    nonce: str
    proof: str
    schema: str = RESPONSE_SCHEMA

    def __post_init__(self):
        if self.schema != RESPONSE_SCHEMA:
            raise Refused("CHALLENGE_RESPONSE_INVALID")
        if not is_environment_id(self.environment_id):
            raise Refused("CHALLENGE_RESPONSE_INVALID")
        if not isinstance(self.nonce, str) or _NONCE.fullmatch(self.nonce) is None:
            raise Refused("CHALLENGE_RESPONSE_INVALID")
        if not isinstance(self.proof, str) or _PROOF.fullmatch(self.proof) is None:
            raise Refused("CHALLENGE_RESPONSE_INVALID")


def generate_challenge(*, environment_id, now, ttl_seconds, nonce_factory=os.urandom):
    """Issue one challenge for ``environment_id`` valid for ``ttl_seconds``.

    ``ttl_seconds`` must be a whole-millisecond value in 1..300. ``nonce_factory``
    receives the nonce byte count and must return exactly that many bytes.
    """
    if not callable(nonce_factory):
        raise Refused("CHALLENGE_INVALID")
    if not is_environment_id(environment_id):
        raise Refused("CHALLENGE_INVALID")
    if not _is_finite_number(now) or now < 0:
        raise Refused("CHALLENGE_INVALID")
    issued_ms = _seconds_to_ms(now, "CHALLENGE_INVALID")
    if not _is_finite_number(ttl_seconds):
        raise Refused("CHALLENGE_TTL_INVALID")
    ttl_ms = _seconds_to_ms(ttl_seconds, "CHALLENGE_TTL_INVALID")
    if not MIN_TTL_SECONDS * 1000 <= ttl_ms <= MAX_TTL_SECONDS * 1000:
        raise Refused("CHALLENGE_TTL_INVALID")
    try:
        raw_nonce = nonce_factory(NONCE_BYTES)
    except Exception:
        raise Refused("CHALLENGE_INVALID") from None
    if type(raw_nonce) is not bytes or len(raw_nonce) != NONCE_BYTES:
        raise Refused("CHALLENGE_INVALID")
    return Challenge(
        environment_id=environment_id,
        nonce=raw_nonce.hex(),
        issued_at=now,
        expires_at=(issued_ms + ttl_ms) / 1000,
    )


class EnvironmentResponder:
    """Prove possession of one environment secret for one challenge.

    The secret is caller-supplied bytes; this class never reads a file, a
    keyring or the network, and never stores the secret anywhere else.
    """

    def __init__(self, secret):
        if type(secret) is not bytes or not secret:
            raise Refused("CHALLENGE_SECRET_UNAVAILABLE")
        self._secret = secret

    def respond(self, challenge):
        """Return the :class:`ChallengeResponse` for ``challenge``."""
        if type(challenge) is not Challenge:
            raise Refused("CHALLENGE_INVALID")
        transcript = challenge.transcript()
        proof = hmac.new(self._secret, transcript, hashlib.sha256).hexdigest()
        return ChallengeResponse(
            environment_id=challenge.environment_id,
            nonce=challenge.nonce,
            proof=proof,
        )


def _lookup_secret(secret_lookup, environment_id):
    if not callable(secret_lookup):
        raise Refused("CHALLENGE_SECRET_UNAVAILABLE")
    try:
        secret = secret_lookup(environment_id)
    except Exception:
        raise Refused("CHALLENGE_SECRET_UNAVAILABLE") from None
    if type(secret) is not bytes or not secret:
        raise Refused("CHALLENGE_SECRET_UNAVAILABLE")
    return secret


def _consume_nonce(replay_store, nonce, *, not_after, now):
    # Replay protection is the last check and is mandatory: without a
    # single-use store, freshness cannot be established, so the attempt
    # refuses exactly like a replay instead of accepting an unproven nonce.
    if replay_store is None or not callable(getattr(replay_store, "consume", None)):
        raise Refused("CHALLENGE_REPLAYED")
    try:
        first_use = replay_store.consume(nonce, not_after=not_after, now=now)
    except Exception:
        raise Refused("CHALLENGE_REPLAYED") from None
    if first_use is not True:
        raise Refused("CHALLENGE_REPLAYED")


def verify_challenge_response(challenge, response, *, environment_id,
                              secret_lookup, now, replay_store):
    """Verify one response and consume its nonce exactly once.

    Checks, in order: challenge/response shape, canonical transcript, response
    bound to this challenge, expected environment, validity window, available
    secret, HMAC proof, single-use nonce. Returns ``True`` on success and never
    authorizes a run: a valid response only proves possession of a secret.
    """
    if type(challenge) is not Challenge:
        raise Refused("CHALLENGE_INVALID")
    if type(response) is not ChallengeResponse:
        raise Refused("CHALLENGE_RESPONSE_INVALID")
    # Recompute the transcript first: a tampered challenge must never reach
    # the secret lookup with attacker-chosen bytes.
    transcript = challenge.transcript()
    if (response.environment_id != challenge.environment_id
            or response.nonce != challenge.nonce):
        raise Refused("CHALLENGE_RESPONSE_INVALID")
    if not is_environment_id(environment_id):
        raise Refused("CHALLENGE_ENVIRONMENT_MISMATCH")
    if challenge.environment_id != environment_id:
        raise Refused("CHALLENGE_ENVIRONMENT_MISMATCH")
    if not _is_finite_number(now):
        raise Refused("CHALLENGE_INVALID")
    if now < challenge.issued_at:
        raise Refused("CHALLENGE_NOT_YET_VALID")
    if now >= challenge.expires_at:
        raise Refused("CHALLENGE_EXPIRED")
    if not isinstance(response.proof, str) or _PROOF.fullmatch(response.proof) is None:
        raise Refused("CHALLENGE_RESPONSE_INVALID")
    secret = _lookup_secret(secret_lookup, environment_id)
    expected = hmac.new(secret, transcript, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, response.proof):
        raise Refused("CHALLENGE_RESPONSE_INVALID")
    _consume_nonce(
        replay_store,
        challenge.nonce,
        not_after=challenge.expires_at,
        now=now,
    )
    return True


@dataclass(frozen=True)
class IssuanceRecord:
    """One recorded challenge issuance: the exact challenge and its binding.

    ``binding`` is the :class:`~refobs.authority.ExecutionBinding` the challenge
    was issued for, or ``None`` when it was issued without one. It is a
    structural record: the launch binding is enforced by the trusted issuance
    registry, not signed by the response HMAC.
    """

    challenge: Challenge
    binding: ExecutionBinding | None = None

    def __post_init__(self):
        if type(self.challenge) is not Challenge:
            raise Refused("CHALLENGE_ISSUER_INVALID")
        if self.binding is not None and type(self.binding) is not ExecutionBinding:
            raise Refused("CHALLENGE_BINDING_INVALID")


@runtime_checkable
class ChallengeIssuanceStore(Protocol):
    """Optional durable backing for :class:`ChallengeIssuer`.

    ``record`` durably remembers one issuance and returns ``True`` when it is
    stored (or already stored identically); it returns ``False`` when the nonce
    is already known with different data. ``lookup`` returns the issuance known
    for a nonce (consumed or not), or ``None``. ``consume`` atomically marks it
    used and returns ``True`` only for the first use. Implementations must be
    atomic across concurrent callers and processes, must keep an issuance at
    least until its challenge expires, and must fail closed with a fixed code
    instead of exposing nonce, path or exception text.
    """

    def record(self, issuance: IssuanceRecord, *, now: float) -> bool: ...

    def lookup(self, nonce: str) -> IssuanceRecord | None: ...

    def consume(self, issuance: IssuanceRecord, *, now: float) -> bool: ...


@dataclass
class _IssuanceEntry:
    """Mutable in-memory state guarded by the issuer lock."""

    issuance: IssuanceRecord
    consumed: bool = False


class ChallengeIssuer:
    """Registry of the challenges this verifier issued, each usable once.

    Possession of a well-formed :class:`Challenge` and a matching response is
    not enough: :func:`verify_for_launch` also requires that this verifier
    issued that exact challenge for that environment and has not spent it.

    - Issuance is kept in a bounded in-memory map (at most ``max_pending``
      entries). Expired entries are pruned on every issue; when the map is
      still full, issuance refuses with ``CHALLENGE_ISSUER_FULL`` rather than
      silently forgetting a live challenge.
    - ``store`` is an optional :class:`ChallengeIssuanceStore`. When present,
      every issuance is durably recorded and every use is durably consumed, so
      a restarted verifier can still recognize (and never re-use) it.
    - ``issue`` records one challenge with its optional launch binding;
      ``check`` reports the binding of a pending issuance; ``consume`` marks it
      used exactly once.

    The registry is bookkeeping, never authorization: it does not create an
    approval, a permit or a JSR allowance.
    """

    def __init__(self, *, max_pending=ISSUER_MAX_PENDING, store=None):
        if type(max_pending) is not int or max_pending < 1:
            raise Refused("CHALLENGE_ISSUER_INVALID")
        if store is not None and not (
            callable(getattr(store, "record", None))
            and callable(getattr(store, "lookup", None))
            and callable(getattr(store, "consume", None))
        ):
            raise Refused("CHALLENGE_ISSUER_INVALID")
        self._max_pending = max_pending
        self._store = store
        self._entries = {}
        self._lock = threading.Lock()

    def _prune_locked(self, now):
        expired = [
            nonce for nonce, entry in self._entries.items()
            if entry.issuance.challenge.expires_at <= now
        ]
        for nonce in expired:
            del self._entries[nonce]

    def issue(self, *, environment_id, now, ttl_seconds, binding=None,
              nonce_factory=os.urandom):
        """Create, record and return one challenge for ``environment_id``.

        ``binding`` is the launch :class:`~refobs.authority.ExecutionBinding`
        this challenge is for (or ``None``). ``nonce_factory`` is forwarded to
        :func:`generate_challenge`.
        """
        if binding is not None and type(binding) is not ExecutionBinding:
            raise Refused("CHALLENGE_BINDING_INVALID")
        challenge = generate_challenge(
            environment_id=environment_id,
            now=now,
            ttl_seconds=ttl_seconds,
            nonce_factory=nonce_factory,
        )
        # Record an independent snapshot: Challenge is frozen by contract, but
        # keeping the returned object itself would make an in-place tamper
        # (object.__setattr__) invisible to the later equality check.
        issuance = IssuanceRecord(
            challenge=Challenge(
                environment_id=challenge.environment_id,
                nonce=challenge.nonce,
                issued_at=challenge.issued_at,
                expires_at=challenge.expires_at,
            ),
            binding=binding,
        )
        with self._lock:
            self._prune_locked(now)
            if len(self._entries) >= self._max_pending:
                raise Refused("CHALLENGE_ISSUER_FULL")
            if self._store is not None:
                try:
                    recorded = self._store.record(issuance, now=now)
                except Exception:
                    raise Refused("CHALLENGE_ISSUER_STORE_ERROR") from None
                if recorded is not True:
                    if recorded is False:
                        raise Refused("CHALLENGE_ISSUER_CONFLICT")
                    raise Refused("CHALLENGE_ISSUER_STORE_ERROR")
            self._entries[challenge.nonce] = _IssuanceEntry(issuance=issuance)
        return challenge

    @staticmethod
    def _check_issuance(issuance, challenge):
        if issuance.challenge.environment_id != challenge.environment_id:
            raise Refused("CHALLENGE_ISSUER_ENVIRONMENT_MISMATCH")
        if issuance.challenge != challenge:
            raise Refused("CHALLENGE_ISSUER_MISMATCH")

    def _resolve_locked(self, challenge):
        entry = self._entries.get(challenge.nonce)
        if entry is not None:
            self._check_issuance(entry.issuance, challenge)
            return entry.issuance, entry.consumed, entry
        if self._store is None:
            raise Refused("CHALLENGE_ISSUER_UNKNOWN")
        try:
            stored = self._store.lookup(challenge.nonce)
        except Exception:
            raise Refused("CHALLENGE_ISSUER_STORE_ERROR") from None
        if stored is None:
            raise Refused("CHALLENGE_ISSUER_UNKNOWN")
        if type(stored) is not IssuanceRecord:
            raise Refused("CHALLENGE_ISSUER_STORE_ERROR")
        self._check_issuance(stored, challenge)
        return stored, False, None

    def check(self, challenge):
        """Return the binding recorded for a pending issuance of ``challenge``.

        Refuses an unissued/foreign challenge, a different challenge on the
        same nonce, an environment mismatch and an already consumed in-memory
        issuance. This is a peek: it never marks the issuance used. With a
        durable store the atomic one-shot answer is still :meth:`consume` (a
        consumed durable record may only be detected there).
        """
        if type(challenge) is not Challenge:
            raise Refused("CHALLENGE_INVALID")
        with self._lock:
            issuance, consumed, _ = self._resolve_locked(challenge)
            if consumed:
                raise Refused("CHALLENGE_ISSUER_CONSUMED")
            return issuance.binding

    def consume(self, challenge, *, now=None):
        """Mark the issuance of ``challenge`` used exactly once.

        Returns the recorded launch binding. A second use refuses with
        ``CHALLENGE_ISSUER_CONSUMED``; with a durable store the one-shot state
        survives a restart. ``now`` is the caller's already-checked clock value.
        """
        if type(challenge) is not Challenge:
            raise Refused("CHALLENGE_INVALID")
        with self._lock:
            issuance, consumed, entry = self._resolve_locked(challenge)
            if consumed:
                raise Refused("CHALLENGE_ISSUER_CONSUMED")
            if self._store is not None:
                try:
                    first_use = self._store.consume(issuance, now=now)
                except Exception:
                    raise Refused("CHALLENGE_ISSUER_STORE_ERROR") from None
                if first_use is not True:
                    if first_use is False:
                        raise Refused("CHALLENGE_ISSUER_CONSUMED")
                    raise Refused("CHALLENGE_ISSUER_STORE_ERROR")
            if entry is not None:
                entry.consumed = True
            return issuance.binding


def verify_for_launch(challenge, response, *, binding, environment_id,
                      secret_lookup, now, replay_store, issuer):
    """Verify one response for one concrete launch and spend it exactly once.

    This connects the freshness proof to the launch it was issued for:

    - ``issuer`` must have issued this exact challenge for this environment and
      not have spent it (a foreign or unissued challenge is refused);
    - ``binding`` must equal the :class:`~refobs.authority.ExecutionBinding`
      recorded at issuance (slot, entry, run id, ROM and BRAM digests and
      environment id);
    - ``environment_id`` must match the challenge, the binding and the issuer;
    - the validity window, the secret lookup and the constant-time HMAC check
      are the same as :func:`verify_challenge_response`;
    - the nonce is consumed once in ``replay_store`` and the issuance is marked
      used in ``issuer``. The replay guard runs first so a missing or failing
      store refuses before the issuance is spent; once the nonce is consumed it
      is never refunded, even if the final issuance check refuses.

    What it proves -- and what it does not: a success proves **possession of an
    environment secret** for a challenge this verifier issued for this binding.
    It is NOT hardware measurement or attestation: the environment id is an
    opaque token, never a measured identity. It also never authorizes a run:
    the Owner's signed approval is a separate, independent gate, and both must
    pass before the execution envelope can act. The JSR gate and ABI counts are
    unchanged.
    """
    if type(challenge) is not Challenge:
        raise Refused("CHALLENGE_INVALID")
    if type(response) is not ChallengeResponse:
        raise Refused("CHALLENGE_RESPONSE_INVALID")
    if type(issuer) is not ChallengeIssuer:
        raise Refused("CHALLENGE_ISSUER_INVALID")
    # Recompute the transcript first: a tampered challenge must never reach
    # the secret lookup with attacker-chosen bytes.
    transcript = challenge.transcript()
    if (response.environment_id != challenge.environment_id
            or response.nonce != challenge.nonce):
        raise Refused("CHALLENGE_RESPONSE_INVALID")
    recorded_binding = issuer.check(challenge)
    if type(binding) is not ExecutionBinding:
        raise Refused("CHALLENGE_BINDING_INVALID")
    if recorded_binding is None:
        raise Refused("CHALLENGE_BINDING_UNBOUND")
    if binding != recorded_binding:
        raise Refused("CHALLENGE_BINDING_MISMATCH")
    if not is_environment_id(environment_id):
        raise Refused("CHALLENGE_ENVIRONMENT_MISMATCH")
    if challenge.environment_id != environment_id:
        raise Refused("CHALLENGE_ENVIRONMENT_MISMATCH")
    if binding.environment_id != environment_id:
        raise Refused("CHALLENGE_ENVIRONMENT_MISMATCH")
    if not _is_finite_number(now):
        raise Refused("CHALLENGE_INVALID")
    if now < challenge.issued_at:
        raise Refused("CHALLENGE_NOT_YET_VALID")
    if now >= challenge.expires_at:
        raise Refused("CHALLENGE_EXPIRED")
    if not isinstance(response.proof, str) or _PROOF.fullmatch(response.proof) is None:
        raise Refused("CHALLENGE_RESPONSE_INVALID")
    secret = _lookup_secret(secret_lookup, environment_id)
    expected = hmac.new(secret, transcript, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, response.proof):
        raise Refused("CHALLENGE_RESPONSE_INVALID")
    # Durable replay guard first: a missing or failing store refuses before the
    # local issuance is spent, so a misconfiguration does not burn the
    # challenge. Once the nonce is consumed it is never refunded.
    _consume_nonce(
        replay_store,
        challenge.nonce,
        not_after=challenge.expires_at,
        now=now,
    )
    issuer.consume(challenge, now=now)
    return True
