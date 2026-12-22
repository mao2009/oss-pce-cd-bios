"""Signed Owner-approval file adapter (Issue #1297, Round 40 Lane D).

This module connects the Owner-signed approval file produced by the offline
``refobs_owner_key.py`` CLI to the verification path in
:mod:`refobs.approval`:

- :func:`load_signed_approval` reads the CLI's
  ``{"record": <canonical payload>, "signature": <hex>}`` document strictly and
  boundedly (regular file only, ``O_NOFOLLOW``, size cap, no duplicate or
  unknown keys, no ``NaN``/``Infinity``).
- :func:`record_from_payload` rebuilds an :class:`~refobs.approval.ApprovalRecord`
  and refuses unless its canonical payload is byte-identical to the input, so a
  signed document can never be reinterpreted more loosely than it was signed.
- :func:`verify_and_consume` composes
  :class:`~refobs.approval.SignedApprovalAuthority` so the key id, key and
  record validity windows, execution target, limits and executor identity are
  checked against the *actual* run values, and then consumes the replay nonce
  exactly once.

Owner public material only: this module never accepts, stores or forwards a
private key. Every failure is a fixed :class:`~refobs.contract.Refused` code;
no path, payload, key material or exception text is ever included.
"""
import json
import os
import stat

from .approval import (
    ApprovalRecord,
    SignedApproval,
    SignedApprovalAuthority,
)
from .contract import Limits, Refused

# The CLI output is a few kilobytes; the cap only has to be generous, never
# unbounded, so a huge or streaming file cannot exhaust memory.
MAX_SIGNED_APPROVAL_BYTES = 1 << 20
_SIGNED_FIELDS = {"record", "signature"}


def _reject_constant(token):
    """Refuse JSON's non-standard ``NaN``/``Infinity``/``-Infinity``."""
    raise Refused("APPROVAL_SIGNED_MALFORMED")


def _unique_object(pairs):
    """Build an object, refusing a duplicate key instead of keeping the last."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise Refused("APPROVAL_SIGNED_MALFORMED")
        result[key] = value
    return result


def _canonical_json(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def _read_bounded(path):
    """Read one regular file without following a symlink and enforce the cap."""
    try:
        path = os.fspath(path)
    except TypeError:
        raise Refused("APPROVAL_SIGNED_UNAVAILABLE") from None
    if not isinstance(path, str) or not path or "\x00" in path:
        raise Refused("APPROVAL_SIGNED_UNAVAILABLE")
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        # Without O_NOFOLLOW the read could be redirected through a symlink.
        raise Refused("APPROVAL_SIGNED_UNAVAILABLE")
    flags = os.O_RDONLY | nofollow | getattr(os, "O_CLOEXEC", 0)
    # O_NONBLOCK keeps a FIFO or device from blocking in open() before fstat
    # can refuse it; it is a no-op for a regular file.
    flags |= getattr(os, "O_NONBLOCK", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        raise Refused("APPROVAL_SIGNED_UNAVAILABLE") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise Refused("APPROVAL_SIGNED_UNAVAILABLE")
        chunks = []
        remaining = MAX_SIGNED_APPROVAL_BYTES + 1
        while remaining:
            chunk = os.read(descriptor, min(remaining, 1 << 16))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    except Refused:
        raise
    except OSError:
        raise Refused("APPROVAL_SIGNED_UNAVAILABLE") from None
    finally:
        os.close(descriptor)
    raw = b"".join(chunks)
    if len(raw) > MAX_SIGNED_APPROVAL_BYTES:
        raise Refused("APPROVAL_SIGNED_TOO_LARGE")
    return raw


def record_from_payload(payload):
    """Inverse of :meth:`ApprovalRecord.canonical_payload` with drift refusal.

    A payload that reconstructs a record whose canonical encoding differs from
    the input (an extra key, a differently typed number, a float where the
    canonical form has an integer, ...) is refused: the signed bytes must mean
    exactly one record.
    """
    if type(payload) is not dict:
        raise Refused("APPROVAL_PAYLOAD_MALFORMED")
    limits = payload.get("limits")
    if type(limits) is not dict:
        raise Refused("APPROVAL_PAYLOAD_MALFORMED")
    try:
        record = ApprovalRecord(
            schema=payload["schema"],
            approval_id=payload["approval_id"],
            key_id=payload["key_id"],
            environment_id=payload["environment_id"],
            environment_key_fingerprint=payload["environment_key_fingerprint"],
            executor_id=payload["executor_id"],
            slot=payload["slot"],
            entry=payload["entry"],
            run_id=payload["run_id"],
            rom_sha256=payload["rom_sha256"],
            bram_image_sha256=payload["bram_image_sha256"],
            limits=Limits(
                max_calls=limits["max_calls"],
                max_instructions=limits["max_instructions"],
                max_seconds=limits["max_seconds_ms"] / 1000,
            ),
            save_data_protected=payload["save_data_protected"],
            issued_at=payload["issued_at_ms"] / 1000,
            not_after=payload["not_after_ms"] / 1000,
            nonce=payload["nonce"],
        )
    except Refused:
        raise
    except (KeyError, TypeError, ValueError, OverflowError):
        raise Refused("APPROVAL_PAYLOAD_MALFORMED") from None
    try:
        canonical = _canonical_json(payload)
    except (TypeError, ValueError):
        raise Refused("APPROVAL_PAYLOAD_MALFORMED") from None
    if _canonical_json(record.canonical_payload()) != canonical:
        raise Refused("APPROVAL_PAYLOAD_DRIFT")
    return record


def load_signed_approval(path):
    """Strictly load one CLI-signed approval document as :class:`SignedApproval`."""
    raw = _read_bounded(path)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("APPROVAL_SIGNED_MALFORMED") from None
    try:
        document = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except Refused:
        raise
    except (json.JSONDecodeError, ValueError, RecursionError):
        raise Refused("APPROVAL_SIGNED_MALFORMED") from None
    if type(document) is not dict or set(document) != _SIGNED_FIELDS:
        raise Refused("APPROVAL_SIGNED_MALFORMED")
    record = record_from_payload(document["record"])
    signature = document["signature"]
    if not isinstance(signature, str):
        raise Refused("APPROVAL_SIGNED_MALFORMED")
    # SignedApproval validates the detached signature shape.
    return SignedApproval(record=record, signature=signature)


def verify_and_consume(signed, *, registry, binding, limits, save_data_protected,
                       executor_id, nonce_store, now):
    """Verify one signed approval against the actual run, then consume its nonce.

    ``registry`` is an :class:`~refobs.approval.OwnerKeyRegistry` of public
    keys, ``binding`` the :class:`~refobs.authority.ExecutionBinding` of the
    attempt, ``limits``/``save_data_protected``/``executor_id`` the real run
    values, ``nonce_store`` the persistent replay guard and ``now`` a callable
    returning seconds on the authority clock. The nonce is consumed last, only
    after every other check passed, so a refused approval is never spent.
    """
    authority = SignedApprovalAuthority(
        approval=signed,
        registry=registry,
        now=now,
        expected_limits=limits,
        nonce_store=nonce_store,
        expected_save_data_protected=save_data_protected,
        expected_executor_id=executor_id,
    )
    return authority.verify_for(
        binding,
        limits=limits,
        save_data_protected=save_data_protected,
        executor_id=executor_id,
    )
