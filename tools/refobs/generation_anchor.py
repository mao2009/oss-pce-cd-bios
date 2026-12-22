"""Trusted monotonic generation anchor for the nonce store (Issue #1305).

A :class:`GenerationAnchor` is durable state, kept OUTSIDE the nonce database,
that records the highest store generation a namespace has committed.
:class:`refobs.nonce_store.NonceStore` compares it with the database generation
on every consume, so a restored, deleted or rolled-back database file is
refused instead of replaying a pruned nonce.

What counts as an anchor
------------------------

An anchor is only useful when it is *independent* of the storage that holds the
nonce database and *monotonic* under every failure:

- Another file in the same directory, the same filesystem, the same machine or
  the same backup/snapshot set is NOT an independent anchor. A rollback, a
  restore, a snapshot revert or a lost working directory takes both copies
  together, so it detects nothing. Never present such a file anchor as
  rollback-resistant.
- A production anchor is an external trusted service (or an equivalent
  Owner-controlled durable system) that survives loss of the local machine and
  offers an atomic compare-and-set. The protocol is deliberately two calls:
  ``read_generation(namespace) -> int`` and
  ``advance_generation(namespace, generation) -> None``. ``advance_generation``
  must refuse a value that is not strictly greater than the stored one, must be
  durable before it returns, and must raise on any failure. It must never
  silently accept an equal or lower value: that would turn a rollback into an
  accepted state.

This module ships no durable anchor implementation. The only implementation
here, :class:`InMemoryAnchor`, is test support: it is not durable, does not
survive a process restart, and must never be used in production.
:class:`MonotonicAnchor` wraps any anchor and enforces the monotonic rule in
one place, so a faulty implementation cannot silently accept a rewind.
"""
from typing import Protocol

from .contract import Refused


class GenerationAnchor(Protocol):
    """Trusted monotonic state kept outside the SQLite database file.

    Implementations are supplied by the caller; this module neither stores nor
    derives them from the database, so it never claims an independence it does
    not have. ``read_generation`` returns the last generation this anchor was
    told about for ``namespace`` (zero when none was recorded).
    ``advance_generation`` durably moves it forward; it must never move
    backwards and must raise if it cannot persist the new value.
    """

    def read_generation(self, namespace: str) -> int:
        ...

    def advance_generation(self, namespace: str, generation: int) -> None:
        ...


def is_generation(value):
    """A generation is a non-negative integer, never a bool or float."""
    return type(value) is int and value >= 0


def require_anchor(anchor):
    """Return ``anchor`` when it can be used, refusing otherwise.

    No anchor is ``NONCE_STORE_ANCHOR_REQUIRED``; an object without both
    protocol methods is ``NONCE_STORE_ANCHOR_INVALID``.
    """
    if anchor is None:
        raise Refused("NONCE_STORE_ANCHOR_REQUIRED")
    if not (
        callable(getattr(anchor, "read_generation", None))
        and callable(getattr(anchor, "advance_generation", None))
    ):
        raise Refused("NONCE_STORE_ANCHOR_INVALID")
    return anchor


def production_gate(anchor, *, production):
    """Refuse a production configuration that has no trusted anchor.

    ``production`` is a deployment mode, not a capability: it never relaxes a
    check, it only requires that an anchor is configured. With
    ``production=False`` the anchor stays optional (the default behavior).
    """
    if production:
        require_anchor(anchor)
    return anchor


class MonotonicAnchor:
    """Wrap an anchor and refuse any advance that is not strictly increasing.

    An equal or lower generation is refused with
    ``NONCE_STORE_ANCHOR_NOT_MONOTONIC`` instead of being forwarded, so a
    rewind can never be silently accepted even when the wrapped implementation
    is permissive. A failed read or advance is ``NONCE_STORE_ANCHOR_UNAVAILABLE``.

    This is defense in depth, not a replacement for the wrapped anchor's own
    atomicity: the read-then-advance pair here is not atomic, so the external
    service must still perform a compare-and-set on the stored value.
    """

    def __init__(self, anchor):
        self._anchor = require_anchor(anchor)

    def read_generation(self, namespace):
        try:
            generation = self._anchor.read_generation(namespace)
        except Exception:
            raise Refused("NONCE_STORE_ANCHOR_UNAVAILABLE") from None
        if not is_generation(generation):
            raise Refused("NONCE_STORE_ANCHOR_UNAVAILABLE")
        return generation

    def advance_generation(self, namespace, generation):
        if not is_generation(generation):
            raise Refused("NONCE_STORE_ANCHOR_INVALID")
        current = self.read_generation(namespace)
        if generation <= current:
            raise Refused("NONCE_STORE_ANCHOR_NOT_MONOTONIC")
        try:
            self._anchor.advance_generation(namespace, generation)
        except Exception:
            raise Refused("NONCE_STORE_ANCHOR_UNAVAILABLE") from None


class InMemoryAnchor:
    """Test support only: a non-durable anchor held in process memory.

    It exists so tests can exercise the protocol and the monotonic wrapper. It
    survives neither a restart nor a storage rollback, so it is never a
    production anchor and never evidence that rollback is detected.
    """

    def __init__(self, generation=0):
        if not is_generation(generation):
            raise ValueError("generation must be a non-negative int")
        self._default = generation
        self._generations = {}

    def read_generation(self, namespace):
        return self._generations.get(namespace, self._default)

    def advance_generation(self, namespace, generation):
        if not is_generation(generation):
            raise ValueError("generation must be a non-negative int")
        if generation <= self.read_generation(namespace):
            raise ValueError("an anchor only moves forward")
        self._generations[namespace] = generation
