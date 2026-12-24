"""Frozen interface for reference-observation adapters (Stage 6).

This module defines types only. It contains no behavior, performs no execution,
and makes no genuine System Card ABI claim. ``spec/api_contracts.json`` stays the
authority for contract fields; nothing here promotes a field.

Lane ownership (base commit):

- Lane D (Issue #173/#1016): implements the safety runtime under
  ``tools/refobs/`` (permit, preflight, MMIO pre-block, BRAM isolation, budget,
  runner, sanitization) and its tests.
- Lane A (Issue #84/#1016): ``tools/refobs/slots/slot_4a.py``.
- Lane B (Issue #11): ``tools/refobs/slots/slot_02.py``.
- Lane C (Issue #39): ``tools/refobs/slots/slot_1d.py``.

Adapters depend on this file only. The runtime implements ``Policy``. Tests may
use a fake policy; they must not import another lane's module.
"""
from dataclasses import dataclass
from typing import Any, Mapping, Protocol, runtime_checkable

#: Return-instruction kinds an observation may carry. A producer that cannot
#: tell the kind leaves ``Observation.return_kind`` unset instead of guessing.
RETURN_KINDS = ("RTS", "RTI")


class Refused(Exception):
    """Fail-closed refusal carrying a fixed, sanitized reason code.

    ``code`` is a short upper-case token (for example ``PERMIT_EXPIRED``). It is
    safe to log. Never put paths, hashes, register values or media content in it.
    """

    def __init__(self, code: str) -> None:
        if not isinstance(code, str) or not code:
            code = "REFUSED"
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class EntryState:
    """CPU state at the moment of the reference JSR.

    ``mpr`` is MPR0..MPR7 in order. Values are structural observation inputs,
    never an ABI claim.
    """

    slot: int
    entry: int
    a: int
    x: int
    y: int
    p: int
    sp: int
    mpr: tuple[int, ...]

    def __post_init__(self) -> None:
        if len(self.mpr) != 8:
            raise ValueError("mpr must contain MPR0..MPR7")
        for value in (self.slot, self.entry, self.a, self.x, self.y, self.p, self.sp):
            if type(value) is not int:
                raise ValueError("register fields must be int")
        for value in self.mpr:
            if type(value) is not int or not 0 <= value <= 0xFF:
                raise ValueError("mpr values must be bytes")


@dataclass(frozen=True)
class Limits:
    """Hard per-run caps enforced by the runtime, not by the adapter."""

    max_calls: int = 1
    max_instructions: int = 100_000
    max_seconds: float = 30.0

    def __post_init__(self) -> None:
        if type(self.max_calls) is not int or self.max_calls < 1:
            raise ValueError("max_calls must be a positive int")
        if type(self.max_instructions) is not int or self.max_instructions < 1:
            raise ValueError("max_instructions must be a positive int")
        if type(self.max_seconds) not in (int, float) or not self.max_seconds > 0:
            raise ValueError("max_seconds must be positive")


@dataclass(frozen=True)
class Permit:
    """One-shot, run-scoped permission to attempt exactly one observation.

    A permit is a runtime bookkeeping record. Possessing one never means the
    genuine ABI is known, and it never makes an API DEV_CALLABLE or
    release-eligible.
    """

    permit_id: str
    slot: int
    entry: int
    run_id: str
    not_after: float
    limits: Limits
    rom_sha256: str
    bram_image_sha256: str
    save_data_protected: bool
    environment_id: str


@dataclass(frozen=True)
class Observation:
    """Structured, sanitized result of one bounded call attempt.

    ``returned`` is a structural RETURN correlation (control came back to the
    expected continuation). ``return_proven`` may be true only when an executed
    RTS (or equivalent return instruction) was actually identified. A correlated
    return is never reported as a proven one.

    ``return_kind`` names the proven return instruction (``RTS`` or ``RTI``) when
    the producer knows it. It is ``None`` otherwise, including for a producer
    that proves only that *some* return executed: the kind is never guessed from
    ``return_proven``.
    """

    entry: EntryState
    exit: EntryState | None
    instructions: int
    mmio_writes: tuple[tuple[int, int], ...]
    ram_delta: Mapping[int, int]
    bram_delta: Mapping[int, int]
    returned: bool
    return_proven: bool
    abort: str | None
    return_kind: str | None = None
    error_code: str | None = None

    def __post_init__(self) -> None:
        if self.return_kind is not None and self.return_kind not in RETURN_KINDS:
            raise ValueError("return_kind must be None, RTS or RTI")
        if self.error_code is not None and (type(self.error_code) is not str or not self.error_code):
            raise ValueError("error_code must be None or a non-empty str")


@runtime_checkable
class Policy(Protocol):
    """Runtime-enforced safety policy. Implemented by Lane D."""

    def authorize(
        self,
        *,
        slot: int,
        entry: int,
        run_id: str,
        rom_sha256: str,
        bram_image_sha256: str,
        limits: Limits,
    ) -> Permit: ...

    def check_entry(self, state: EntryState) -> None: ...

    def check_mmio_write(self, addr: int, width: int) -> None: ...

    def charge(self, instructions: int = 1) -> None: ...

    def finish(self, observation: Observation) -> Observation: ...


@runtime_checkable
class Adapter(Protocol):
    """Slot-specific observation plan. Implemented by Lanes A/B/C.

    An adapter describes and classifies; it never executes the reference
    callee itself and never claims ABI knowledge it does not have.
    """

    slot: int
    entry: int
    api_id: str

    def input_domain(self) -> Mapping[str, tuple[int, int]]:
        """Named inputs with inclusive (minimum, maximum) candidate ranges."""

    def validate_inputs(self, values: Mapping[str, int]) -> dict[str, int]:
        """Return a normalized input dict or raise ``Refused``."""

    def classify(self, observation: Observation) -> Mapping[str, Any]:
        """Return sanitized, evidence-labelled classification fields."""


@runtime_checkable
class Executor(Protocol):
    """Runs one bounded call. Supplied only by an approved observation host.

    The default project state has no approved executor, so no genuine callee is
    executed. A test double is not an executor for ABI purposes.
    """

    def __call__(self, state: EntryState, limits: Limits) -> Observation: ...
