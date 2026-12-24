"""Synthetic BRAM isolation harness (Round 54).

A minimal, in-memory isolation guard for project-invented BRAM images. It never
touches the filesystem or real save data: the only input is an opaque ``bytes``
image (typically one of :func:`tools.refobs.slots.slot_1d.bram_profiles`).

It provides:

- structural separation from any real save file (bytes in, never a path);
- an allowed access range with out-of-range detection;
- read/write observation;
- cold/warm reset to a reproducible initial state;
- refusal of isolation violations (no silent clamping);
- exception-safe restore on abnormal termination.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


class IsolationViolation(Exception):
    """Raised when an access falls outside the permitted BRAM range."""

    def __init__(self, offset: int, length: int, size: int, allowed: tuple[int, int]):
        self.offset = offset
        self.length = length
        self.size = size
        self.allowed = allowed
        super().__init__("BRAM_ISOLATION_VIOLATION")


@dataclass
class AccessRecord:
    kind: str  # "read" | "write"
    offset: int
    length: int


@dataclass
class HarnessReport:
    reads: int = 0
    writes: int = 0
    violations: int = 0
    initial_unchanged: bool = True
    aborted: bool = False
    access_log: list = field(default_factory=list)


class SyntheticBramIsolation:
    """In-memory guard around one synthetic BRAM image."""

    def __init__(
        self,
        image: bytes,
        *,
        allowed_start: int = 0,
        allowed_end: Optional[int] = None,
    ) -> None:
        if type(image) is not bytes:
            raise ValueError("image must be bytes")
        if not image:
            raise ValueError("image must be non-empty")
        self._initial = image
        self._size = len(image)
        if allowed_end is None:
            allowed_end = self._size
        if (
            type(allowed_start) is not int
            or type(allowed_end) is not int
            or allowed_start < 0
            or allowed_end < allowed_start
            or allowed_end > self._size
        ):
            raise ValueError("invalid allowed range")
        self._allowed = (allowed_start, allowed_end)
        self._buffer = bytearray(image)
        self._log: list[AccessRecord] = []
        self._violations = 0
        self._aborted = False

    # -- properties ---------------------------------------------------------
    @property
    def size(self) -> int:
        return self._size

    @property
    def allowed(self) -> tuple[int, int]:
        return self._allowed

    @property
    def buffer(self) -> bytes:
        return bytes(self._buffer)

    @property
    def initial(self) -> bytes:
        return self._initial

    @property
    def aborted(self) -> bool:
        return self._aborted

    # -- access ------------------------------------------------------------
    def _check(self, offset: int, length: int) -> None:
        if type(offset) is not int or type(length) is not int:
            raise ValueError("offset/length must be int")
        if offset < 0 or length < 0:
            raise ValueError("negative offset/length")
        start, end = self._allowed
        if offset < start or offset + length > end or offset + length > self._size:
            self._violations += 1
            raise IsolationViolation(offset, length, self._size, self._allowed)

    def read(self, offset: int, length: int = 1) -> bytes:
        self._check(offset, length)
        self._log.append(AccessRecord("read", offset, length))
        return bytes(self._buffer[offset : offset + length])

    def write(self, offset: int, data: bytes) -> None:
        if type(data) not in (bytes, bytearray):
            raise ValueError("data must be bytes-like")
        data = bytes(data)
        self._check(offset, len(data))
        self._buffer[offset : offset + len(data)] = data
        self._log.append(AccessRecord("write", offset, len(data)))

    # -- lifecycle ---------------------------------------------------------
    def reset(self) -> None:
        """Restore the initial image (cold re-init)."""
        self._buffer = bytearray(self._initial)
        self._log.clear()
        self._violations = 0
        self._aborted = False

    def restore_buffer(self) -> None:
        """Restore only the BRAM contents (abnormal termination safety).

        Access log and violation count are preserved.
        """
        self._buffer = bytearray(self._initial)

    def verify_unchanged(self) -> bool:
        return bytes(self._buffer) == self._initial

    def report(self) -> HarnessReport:
        reads = sum(1 for r in self._log if r.kind == "read")
        writes = sum(1 for r in self._log if r.kind == "write")
        return HarnessReport(
            reads=reads,
            writes=writes,
            violations=self._violations,
            initial_unchanged=self.verify_unchanged(),
            aborted=self._aborted,
            access_log=list(self._log),
        )

    # -- context manager for abnormal termination safety -------------------
    def __enter__(self) -> "SyntheticBramIsolation":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None:
            self.restore_buffer()
            self._aborted = True
        return False  # do not swallow
