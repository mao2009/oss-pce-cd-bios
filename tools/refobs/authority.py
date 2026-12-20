"""Approval authority boundary and execution-environment binding (Issue #173).

This is a trust-boundary interface, not a credential source. The default
authority has no trusted Owner-approval source configured, so it always refuses.
An approval object alone never authorizes execution, and no flag or constructor
argument turns the default authority into a trusted one.

The environment id is an identity token carried by :class:`ExecutionBinding`.
It is validated as a token, never joined, resolved or opened as a path.
"""
import math
import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .contract import Limits, Permit, Refused

TRUSTED_APPROVAL_UNAVAILABLE = "TRUSTED_APPROVAL_UNAVAILABLE"

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z")
_ENVIRONMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_MISSING = object()


def _is_sha256(value):
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


@dataclass(frozen=True)
class ExecutionBinding:
    """Everything one observation attempt is bound to.

    ``slot`` and ``entry`` identify the observed API, ``run_id`` the attempt,
    both digests pin the ROM and the disposable BRAM image, and
    ``environment_id`` names the execution environment as an opaque token.
    """

    slot: int
    entry: int
    run_id: str
    rom_sha256: str
    bram_image_sha256: str
    environment_id: str

    def __post_init__(self) -> None:
        if type(self.slot) is not int or self.slot < 0:
            raise Refused("BINDING_SLOT_INVALID")
        if type(self.entry) is not int or not 0 <= self.entry <= 0xFFFF:
            raise Refused("BINDING_ENTRY_INVALID")
        if not isinstance(self.run_id, str) or _RUN_ID.fullmatch(self.run_id) is None:
            raise Refused("BINDING_RUN_ID_INVALID")
        if not _is_sha256(self.rom_sha256):
            raise Refused("BINDING_ROM_SHA256_INVALID")
        if not _is_sha256(self.bram_image_sha256):
            raise Refused("BINDING_BRAM_SHA256_INVALID")
        if self.environment_id is None or self.environment_id == "":
            raise Refused("BINDING_ENVIRONMENT_ID_MISSING")
        # The token shape excludes separators, NUL, whitespace and a leading dot,
        # so an environment id can never be read as a path.
        if (not isinstance(self.environment_id, str)
                or _ENVIRONMENT_ID.fullmatch(self.environment_id) is None):
            raise Refused("BINDING_ENVIRONMENT_ID_INVALID")


@runtime_checkable
class ApprovalAuthority(Protocol):
    """Trusted approval source. A successful ``verify`` is the only approval."""

    def verify(self, binding: ExecutionBinding) -> None: ...


class UnconfiguredAuthority:
    """Default authority: no trusted approval source is configured.

    It always refuses. There is deliberately no constructor argument, static
    flag or instance attribute that makes it trusted; ``__slots__`` keeps
    arbitrary flags from being attached.
    """

    __slots__ = ()

    def verify(self, binding: ExecutionBinding) -> None:
        raise Refused(TRUSTED_APPROVAL_UNAVAILABLE)


class PermitBindingCheck:
    """Cross-checks one permit against its binding and the BRAM isolation pins.

    Every refusal is a fixed sanitized code. The checks run in a fixed order so
    the first violated precondition is the reported one.
    """

    def __init__(self, *, now):
        if not callable(now):
            raise ValueError("now must be callable")
        self._now = now

    def check(self, permit, binding, isolation) -> None:
        if not isinstance(permit, Permit):
            raise Refused("BINDING_PERMIT_MALFORMED")
        if not isinstance(binding, ExecutionBinding):
            raise Refused("BINDING_MALFORMED")
        if permit.slot != binding.slot:
            raise Refused("BINDING_SLOT_MISMATCH")
        if permit.entry != binding.entry:
            raise Refused("BINDING_ENTRY_MISMATCH")
        if permit.run_id != binding.run_id:
            raise Refused("BINDING_RUN_MISMATCH")
        if permit.rom_sha256 != binding.rom_sha256:
            raise Refused("BINDING_ROM_SHA256_MISMATCH")
        if permit.bram_image_sha256 != binding.bram_image_sha256:
            raise Refused("BINDING_BRAM_SHA256_MISMATCH")
        from .permit import is_environment_id  # local import: contract stays type-only
        if not is_environment_id(permit.environment_id):
            raise Refused("BINDING_ENVIRONMENT_INVALID")
        if permit.environment_id != binding.environment_id:
            raise Refused("BINDING_ENVIRONMENT_MISMATCH")
        expected_image = getattr(isolation, "expected_image_sha256", _MISSING)
        expected_original = getattr(isolation, "expected_original_sha256", _MISSING)
        if expected_image is _MISSING or expected_original is _MISSING:
            raise Refused("BINDING_ISOLATION_MALFORMED")
        if permit.bram_image_sha256 != expected_image:
            raise Refused("BINDING_ISOLATION_IMAGE_MISMATCH")
        if not _is_sha256(expected_original):
            raise Refused("BINDING_ISOLATION_ORIGINAL_UNPINNED")
        if permit.save_data_protected is not True:
            raise Refused("BINDING_SAVE_DATA_NOT_PROTECTED")
        if (type(permit.not_after) not in (int, float)
                or not math.isfinite(permit.not_after)):
            raise Refused("BINDING_PERMIT_NOT_AFTER_INVALID")
        if self._now() >= permit.not_after:
            raise Refused("BINDING_PERMIT_EXPIRED")
        if not isinstance(permit.limits, Limits):
            raise Refused("BINDING_LIMITS_INVALID")
