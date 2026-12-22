"""External, independent generation anchor for the nonce store (Issue #1305).

The nonce store keeps a per-namespace generation beside the consumed nonces in
the same SQLite file. That generation exposes an accidental inconsistency
inside one file, but it cannot detect the file being deleted, restored from a
backup or rolled back: a rolled-back file carries the old generation too. A
useful anchor is therefore *separate* state, outside that storage, that
remembers the highest generation already committed.

This module adapts such an external store to
:class:`refobs.generation_anchor.GenerationAnchor`:

- :class:`GenerationService` is the transport-level contract: an atomic
  compare-and-set over one integer per namespace.
- :class:`ExternalAnchor` implements the anchor protocol on top of one
  service. It advances with compare-and-set and refuses a lost comparison
  instead of accepting a concurrent writer's state.
- :class:`InMemoryGenerationService` is test support only.

What this code does and does not provide
----------------------------------------

Independence and durability are properties of the external service and its
deployment, never of this module. ``ExternalAnchor`` can only assume that the
service it is given is independent of the nonce database's storage and that a
successful compare-and-set is durable. A file in the same directory, the same
filesystem, the same machine or the same backup/snapshot set is NOT an anchor:
a rollback or restore takes both copies together and detects nothing. This
module ships no file-backed service and no network transport; an
Owner-supplied service (a remote API, a conditional-write database, an HSM,
...) implements ``GenerationService``, and providing it remains an
Owner/deployment prerequisite.

Every service error maps to a fixed refusal. No service exception text, path,
namespace secret or stored value is ever repeated in a refusal.
"""
import threading
from collections import deque
from typing import Protocol

from .contract import Refused
from .generation_anchor import is_generation

__all__ = [
    "ANCHOR_CAS_CONFLICT",
    "ANCHOR_NOT_MONOTONIC",
    "ANCHOR_SERVICE_INVALID",
    "ANCHOR_SERVICE_REQUIRED",
    "ANCHOR_SERVICE_UNAVAILABLE",
    "ExternalAnchor",
    "GenerationService",
    "InMemoryGenerationService",
]

# Fixed refusal codes. They follow the nonce-store anchor vocabulary; the CAS
# conflict is the one state that is specific to an external compare-and-set.
ANCHOR_SERVICE_REQUIRED = "NONCE_STORE_ANCHOR_REQUIRED"
ANCHOR_SERVICE_INVALID = "NONCE_STORE_ANCHOR_INVALID"
ANCHOR_SERVICE_UNAVAILABLE = "NONCE_STORE_ANCHOR_UNAVAILABLE"
ANCHOR_NOT_MONOTONIC = "NONCE_STORE_ANCHOR_NOT_MONOTONIC"
ANCHOR_CAS_CONFLICT = "NONCE_STORE_ANCHOR_CONFLICT"


class GenerationService(Protocol):
    """External trusted store with an atomic compare-and-set.

    This is the transport interface, not a transport: this module ships no
    network client, credentials or retry policy. An Owner-supplied service
    implements it, and that service's deployment provides the independence
    and durability the anchor relies on.

    ``namespace`` is an opaque token supplied by the nonce store (already
    validated there). Generations are non-negative integers.

    ``read_generation`` returns the current durable generation for
    ``namespace`` (zero when none was recorded) and raises on any failure. It
    must never return a value below one it previously returned.

    ``compare_and_set`` atomically stores ``new`` only when the durable value
    still equals ``expected`` and ``new`` is strictly greater than
    ``expected``. It returns ``True`` only after the new value is durable, and
    ``False`` without changing anything otherwise (a concurrent writer, an
    equal value or a stale expected value). It raises on a transport or
    storage failure; it never reports success for a write it could not
    persist. A successful write must be visible to the subsequent
    ``read_generation`` (read-your-writes), because the anchor re-reads to
    confirm it.
    """

    def read_generation(self, namespace: str) -> int:
        ...

    def compare_and_set(self, namespace: str, expected: int, new: int) -> bool:
        ...


class ExternalAnchor:
    """A :class:`GenerationAnchor` backed by an external CAS service.

    ``advance_generation`` reads the current generation, writes
    ``generation`` with ``compare_and_set(expected=current)``, and re-reads to
    confirm the write. A lost comparison is ``NONCE_STORE_ANCHOR_CONFLICT``:
    a concurrent writer advanced the anchor, so this caller must not pretend
    its value is the stored one. An equal or lower advance is
    ``NONCE_STORE_ANCHOR_NOT_MONOTONIC`` before the service is called. A
    failing or inconsistent service is ``NONCE_STORE_ANCHOR_UNAVAILABLE``.

    The anchor is only as independent and durable as the service. This class
    cannot verify either property, and a service backed by the nonce
    database's own storage is not an anchor.
    """

    def __init__(self, service):
        if service is None:
            raise Refused(ANCHOR_SERVICE_REQUIRED)
        if not (
            callable(getattr(service, "read_generation", None))
            and callable(getattr(service, "compare_and_set", None))
        ):
            raise Refused(ANCHOR_SERVICE_INVALID)
        self._service = service

    def read_generation(self, namespace):
        try:
            generation = self._service.read_generation(namespace)
        except Exception:
            raise Refused(ANCHOR_SERVICE_UNAVAILABLE) from None
        if not is_generation(generation):
            raise Refused(ANCHOR_SERVICE_UNAVAILABLE)
        return generation

    def advance_generation(self, namespace, generation):
        if not is_generation(generation):
            raise Refused(ANCHOR_SERVICE_INVALID)
        current = self.read_generation(namespace)
        if generation <= current:
            raise Refused(ANCHOR_NOT_MONOTONIC)
        try:
            applied = self._service.compare_and_set(
                namespace, current, generation
            )
        except Exception:
            raise Refused(ANCHOR_SERVICE_UNAVAILABLE) from None
        if applied is not True:
            raise Refused(ANCHOR_CAS_CONFLICT)
        if self.read_generation(namespace) != generation:
            # The service acknowledged a write it does not show: it is not
            # durable (or not read-your-writes), so it is never trusted.
            raise Refused(ANCHOR_SERVICE_UNAVAILABLE)


class InMemoryGenerationService:
    """Test support only: an in-process model of a durable CAS store.

    Committed generations live in a dictionary guarded by a lock, so a
    compare-and-set is atomic with respect to other threads and a failed
    comparison changes nothing. It models the *semantics* of the external
    service, not its independence or durability: it dies with the process and
    is never a production anchor.

    ``fail_reads`` and ``fail_compare_and_set`` make the corresponding call
    raise, modelling an unavailable service. :meth:`stale_read` queues one
    read that returns an older value, modelling a client that observes a
    replica before the primary's write; the queued value is consumed by the
    next read and never affects compare-and-set.
    """

    def __init__(self, generations=None):
        self._lock = threading.Lock()
        self._generations = {}
        for namespace, generation in dict(generations or {}).items():
            if not isinstance(namespace, str) or not is_generation(generation):
                raise ValueError("generations must map namespaces to ints")
            self._generations[namespace] = generation
        self._stale_reads = deque()
        self.fail_reads = False
        self.fail_compare_and_set = False

    def read_generation(self, namespace):
        with self._lock:
            if self.fail_reads:
                raise OSError("generation service unavailable")
            if self._stale_reads:
                return self._stale_reads.popleft()
            return self._generations.get(namespace, 0)

    def compare_and_set(self, namespace, expected, new):
        with self._lock:
            if self.fail_compare_and_set:
                raise OSError("generation service unavailable")
            if not is_generation(expected) or not is_generation(new):
                raise ValueError("generations must be non-negative ints")
            current = self._generations.get(namespace, 0)
            if current != expected or new <= expected:
                return False
            # Only a successful comparison reaches the durable state, and the
            # value is stored before True is returned.
            self._generations[namespace] = new
            return True

    def stale_read(self, generation):
        """Queue one read that returns ``generation`` instead of the truth."""
        if not is_generation(generation):
            raise ValueError("generation must be a non-negative int")
        with self._lock:
            self._stale_reads.append(generation)
