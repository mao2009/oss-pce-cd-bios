"""One-shot, run-scoped observation permits (Issue #173/#1016).

A permit is bookkeeping only. It never carries an ``ALLOWED`` state, never flips
``spec/reference_jsr_gate.json``, and never makes an API DEV_CALLABLE or
release-eligible. A permit is bound to an explicit :class:`ObservationApproval`;
the ledger never self-issues one. Every binding value is validated and each
permit is consumed exactly once under a lock. An approval authorizes exactly one
permit, and permit-id allocation is serialized so concurrent issues cannot
collide.
"""
import math
import re
import threading
from dataclasses import dataclass

from .contract import Limits, Permit, Refused

SLOT_COUNT = 81
MAX_PERMIT_SECONDS = 600.0
DEFAULT_CEILINGS = Limits(max_calls=1, max_instructions=1_000_000, max_seconds=300.0)
APPROVAL_SCOPE = "OBSERVATION"
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z")
_ENVIRONMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_UNSET = object()


def is_sha256(value):
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def is_environment_id(value):
    """Opaque environment token: never a path, empty or whitespace."""
    return isinstance(value, str) and _ENVIRONMENT_ID.fullmatch(value) is not None


@dataclass(frozen=True)
class ObservationApproval:
    """Explicit, per-run authorization for one synthetic observation.

    The approval is the only source of a permit's expiry and save-data claim.
    ``scope`` is restricted to ``OBSERVATION``: there is deliberately no state
    that authorizes permanent execution while the JSR gate is BLOCKED.
    """

    approval_id: str
    slot: int
    entry: int
    run_id: str
    rom_sha256: str
    bram_image_sha256: str
    limits: Limits
    not_after: float
    save_data_protected: bool
    environment_id: str
    scope: str = APPROVAL_SCOPE

    def __post_init__(self):
        if self.scope != APPROVAL_SCOPE:
            raise Refused("APPROVAL_SCOPE_INVALID")


class PermitLedger:
    """Issues and consumes permits bound to one slot, run, ROM and BRAM image."""

    def __init__(self, *, now, expected_rom_sha256, expected_bram_image_sha256,
                 expected_environment_id=None, ceilings=DEFAULT_CEILINGS):
        if not callable(now):
            raise ValueError("now must be callable")
        if not isinstance(ceilings, Limits):
            raise ValueError("ceilings must be Limits")
        self._now = now
        self._expected_rom_sha256 = expected_rom_sha256
        self._expected_bram_image_sha256 = expected_bram_image_sha256
        self._expected_environment_id = expected_environment_id
        self._ceilings = ceilings
        self._permits = {}
        self._consumed = set()
        self._used_approvals = set()
        self._sequence = 0
        self._lock = threading.Lock()

    def _check_slot(self, slot):
        if type(slot) is not int or not 0 <= slot < SLOT_COUNT:
            raise Refused("PERMIT_SLOT_INVALID")

    def _check_entry(self, entry):
        if type(entry) is not int or not 0 <= entry <= 0xFFFF:
            raise Refused("PERMIT_ENTRY_INVALID")

    def _check_run_id(self, run_id):
        if not isinstance(run_id, str) or _RUN_ID.fullmatch(run_id) is None:
            raise Refused("PERMIT_RUN_ID_INVALID")

    def _check_rom_sha256(self, value):
        if value is None:
            raise Refused("PERMIT_ROM_SHA256_MISSING")
        if not is_sha256(value):
            raise Refused("PERMIT_ROM_SHA256_INVALID")
        if not is_sha256(self._expected_rom_sha256):
            raise Refused("PERMIT_ROM_SHA256_UNPINNED")
        if value != self._expected_rom_sha256:
            raise Refused("PERMIT_ROM_SHA256_MISMATCH")

    def _check_bram_image_sha256(self, value):
        if value is None:
            raise Refused("PERMIT_BRAM_SHA256_MISSING")
        if not is_sha256(value):
            raise Refused("PERMIT_BRAM_SHA256_INVALID")
        if not is_sha256(self._expected_bram_image_sha256):
            raise Refused("PERMIT_BRAM_SHA256_UNPINNED")
        if value != self._expected_bram_image_sha256:
            raise Refused("PERMIT_BRAM_SHA256_MISMATCH")

    def _check_environment_id(self, value):
        """The environment is a pinned identity, never an optional annotation."""
        if not is_environment_id(value):
            raise Refused("PERMIT_ENVIRONMENT_INVALID")
        if not is_environment_id(self._expected_environment_id):
            raise Refused("PERMIT_ENVIRONMENT_UNPINNED")
        if value != self._expected_environment_id:
            raise Refused("PERMIT_ENVIRONMENT_MISMATCH")

    def _check_limits(self, limits):
        if not isinstance(limits, Limits):
            raise Refused("PERMIT_LIMITS_INVALID")
        if (limits.max_calls > self._ceilings.max_calls
                or limits.max_instructions > self._ceilings.max_instructions
                or limits.max_seconds > self._ceilings.max_seconds):
            raise Refused("PERMIT_LIMITS_OVER_CEILING")

    def _check_save_data_protected(self, value):
        if value is not True:
            raise Refused("PERMIT_SAVE_DATA_NOT_PROTECTED")

    def _check_not_after(self, not_after):
        if type(not_after) not in (int, float) or not math.isfinite(not_after):
            raise Refused("PERMIT_NOT_AFTER_INVALID")
        now = self._now()
        if not_after <= now:
            raise Refused("PERMIT_EXPIRED")
        if not_after > now + MAX_PERMIT_SECONDS:
            raise Refused("PERMIT_NOT_AFTER_TOO_FAR")

    def _check_approval(self, approval, *, slot, entry, run_id, rom_sha256,
                        bram_image_sha256, limits):
        if not isinstance(approval, ObservationApproval):
            raise Refused("APPROVAL_MALFORMED")
        if approval.scope != APPROVAL_SCOPE:
            raise Refused("APPROVAL_SCOPE_INVALID")
        if not isinstance(approval.approval_id, str) or not approval.approval_id:
            raise Refused("APPROVAL_MALFORMED")
        if approval.slot != slot:
            raise Refused("APPROVAL_SLOT_MISMATCH")
        if approval.entry != entry:
            raise Refused("APPROVAL_ENTRY_MISMATCH")
        if approval.run_id != run_id:
            raise Refused("APPROVAL_RUN_MISMATCH")
        if approval.rom_sha256 != rom_sha256:
            raise Refused("APPROVAL_ROM_SHA256_MISMATCH")
        if approval.bram_image_sha256 != bram_image_sha256:
            raise Refused("APPROVAL_BRAM_SHA256_MISMATCH")
        if approval.limits != limits:
            raise Refused("APPROVAL_LIMITS_MISMATCH")
        if not is_environment_id(approval.environment_id):
            raise Refused("APPROVAL_ENVIRONMENT_INVALID")
        if not is_environment_id(self._expected_environment_id):
            raise Refused("PERMIT_ENVIRONMENT_UNPINNED")
        if approval.environment_id != self._expected_environment_id:
            raise Refused("APPROVAL_ENVIRONMENT_MISMATCH")

    def issue(self, *, slot, entry, run_id, rom_sha256, bram_image_sha256, limits,
              approval=None):
        """Validate one permit request against an explicit approval.

        The approval is mandatory and single-use: its expiry and save-data claim
        are copied into the permit, and a second issue with the same approval
        refuses with ``APPROVAL_ALREADY_USED``. Allocation, insertion and the
        sequence increment happen under the ledger lock.
        """
        self._check_slot(slot)
        self._check_entry(entry)
        self._check_run_id(run_id)
        self._check_rom_sha256(rom_sha256)
        self._check_bram_image_sha256(bram_image_sha256)
        self._check_limits(limits)
        if approval is None:
            raise Refused("APPROVAL_REQUIRED")
        self._check_approval(
            approval,
            slot=slot,
            entry=entry,
            run_id=run_id,
            rom_sha256=rom_sha256,
            bram_image_sha256=bram_image_sha256,
            limits=limits,
        )
        self._check_save_data_protected(approval.save_data_protected)
        self._check_not_after(approval.not_after)
        with self._lock:
            if approval.approval_id in self._used_approvals:
                raise Refused("APPROVAL_ALREADY_USED")
            permit = Permit(
                permit_id="permit-%04d" % self._sequence,
                slot=slot,
                entry=entry,
                run_id=run_id,
                not_after=approval.not_after,
                limits=limits,
                rom_sha256=rom_sha256,
                bram_image_sha256=bram_image_sha256,
                save_data_protected=approval.save_data_protected,
                environment_id=approval.environment_id,
            )
            self._permits[permit.permit_id] = permit
            self._used_approvals.add(approval.approval_id)
            self._sequence += 1
        return permit

    @staticmethod
    def _check_binding(value, expected, code):
        if value is not _UNSET and value != expected:
            raise Refused(code)

    def consume(self, permit, *, slot=_UNSET, entry=_UNSET, run_id=_UNSET,
                rom_sha256=_UNSET, bram_image_sha256=_UNSET, limits=_UNSET,
                environment_id=_UNSET):
        """Consume ``permit`` once, re-verifying every supplied binding.

        A reused, consumed or expired permit refuses. The permit's environment
        is always checked against the ledger's pin, even when the caller does
        not pass one, so a permit cannot be diverted to another environment.
        The check-and-mark is atomic under a lock so concurrent consumers cannot
        both succeed.
        """
        if not isinstance(permit, Permit):
            raise Refused("PERMIT_MALFORMED")
        with self._lock:
            stored = self._permits.get(permit.permit_id)
            if stored is None:
                raise Refused("PERMIT_UNKNOWN")
            if stored != permit:
                raise Refused("PERMIT_MISMATCH")
            self._check_binding(slot, permit.slot, "PERMIT_SLOT_MISMATCH")
            self._check_binding(entry, permit.entry, "PERMIT_ENTRY_MISMATCH")
            self._check_binding(run_id, permit.run_id, "PERMIT_RUN_MISMATCH")
            self._check_binding(
                rom_sha256, permit.rom_sha256, "PERMIT_ROM_SHA256_MISMATCH"
            )
            self._check_binding(
                bram_image_sha256, permit.bram_image_sha256, "PERMIT_BRAM_SHA256_MISMATCH"
            )
            self._check_binding(limits, permit.limits, "PERMIT_LIMITS_MISMATCH")
            self._check_binding(
                environment_id, permit.environment_id, "PERMIT_ENVIRONMENT_MISMATCH"
            )
            self._check_environment_id(permit.environment_id)
            if permit.permit_id in self._consumed:
                raise Refused("PERMIT_ALREADY_CONSUMED")
            if self._now() >= permit.not_after:
                raise Refused("PERMIT_EXPIRED")
            self._consumed.add(permit.permit_id)
            return stored

    def is_consumed(self, permit):
        return isinstance(permit, Permit) and permit.permit_id in self._consumed
