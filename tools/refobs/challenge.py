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

Every failure is a fixed :class:`~refobs.contract.Refused` code. No secret,
nonce, path or exception text is ever included.
"""
import hashlib
import hmac
import json
import math
import os
import re
from dataclasses import dataclass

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
