"""Preparation plan for the first genuine $4A ABI observation (Issues #1016/#84).

This module is preparation machinery only. It builds a frozen, inspectable plan
for one bounded observation of $4A at $E0DE and reduces an observation to a
sanitized artifact. It never executes the reference callee, never calls an
executor, and never fixes an unobserved ABI behavior: no $4A input, output,
clobber, error code or return instruction is assumed or promoted.

Nothing here changes a gate. Genuine execution stays structurally disabled
(``GENUINE_EXECUTION_DISABLED``), the reference-JSR gate stays BLOCKED, ABI
VERIFIED stays 0/81, nothing is DEV_CALLABLE or release-eligible, the MMIO
allowlist stays empty and $1802/$1804/$1402/$1403 stay refused.
"""
from collections.abc import Mapping
from dataclasses import dataclass

from . import preflight
from .approval import ApprovalRecord
from .contract import EntryState, Limits, Observation, Refused
from .permit import DEFAULT_CEILINGS
from .sanitize import sanitize_code
from .slots.slot_4a import API_ID, ENTRY, SLOT, Slot4AAdapter

#: Ordered precondition codes. The order is part of the plan's stable output.
PRECONDITION_CODES = (
    "SYNTHETIC_ROM_TARGET_REGISTERED",
    "DISPOSABLE_BRAM_IMAGE_DISTINCT",
    "SAVE_DATA_PROTECTED",
    "ENVIRONMENT_PINNED",
    "EXECUTOR_IDENTITY_PINNED",
    "MMIO_ALLOWLIST_EMPTY",
    "SLOT_ENTRY_MATCH_ADAPTER",
    "SLOT_4A_ADAPTER_AVAILABLE",
)

#: Return kinds an observation can evidence. A proven return whose kind the
#: producer did not record stays UNKNOWN: RTS is never assumed.
RETURN_PROVEN_RTS = "RTS"
RETURN_PROVEN_RTI = "RTI"
RETURN_UNKNOWN = "UNKNOWN"

#: Fixed keys of :func:`capture_state`.
STATE_KEYS = (
    "entry_recorded",
    "exit_recorded",
    "entry_flags_set",
    "exit_flags_set",
    "irq_mask_entry",
    "irq_mask_exit",
    "mpr_changed",
    "mpr_changed_pages",
)

#: Fixed keys of :func:`observation_artifact`. No path, hash, register value
#: or raw memory byte is ever a value of one of these keys.
ARTIFACT_KEYS = (
    "abort",
    "entry_recorded",
    "exit_recorded",
    "entry_flags_set",
    "exit_flags_set",
    "irq_mask_entry",
    "irq_mask_exit",
    "mpr_changed",
    "mpr_changed_pages",
    "ram_changed_entries",
    "ram_changed_regions",
    "bram_changed_entries",
    "return_kind",
    "return_proven",
)


@dataclass(frozen=True)
class Precondition:
    """One named preparation condition and whether it is currently met.

    ``code`` is a fixed token from :data:`PRECONDITION_CODES`; ``satisfied`` is
    a bool. A satisfied precondition is a preparation fact, never permission to
    execute.
    """

    code: str
    satisfied: bool

    def __post_init__(self):
        if self.code not in PRECONDITION_CODES:
            raise ValueError("unknown precondition code")
        if type(self.satisfied) is not bool:
            raise ValueError("satisfied must be bool")


@dataclass(frozen=True)
class Preparation:
    """Facts the approval record cannot carry, asserted by the preparation host.

    None of these facts is attested by this module. Only the exact ``True``
    (and an explicitly empty MMIO allowlist) satisfies its precondition; any
    other value is reported unmet instead of being coerced.
    """

    synthetic_rom_registered: bool
    bram_image_distinct_from_original: bool
    environment_pinned: bool
    executor_identity_pinned: bool
    mmio_allowlist: tuple = ()


@dataclass(frozen=True)
class ObservationPlan:
    """Frozen preparation record for one $4A observation attempt.

    ``approval_draft`` is the canonical payload of an unsigned Owner approval:
    every :class:`~refobs.approval.ApprovalRecord` field, no signature. It is a
    draft only; it authorizes nothing. ``preconditions`` is ordered like
    :data:`PRECONDITION_CODES`.
    """

    slot: int
    entry: int
    api_id: str
    entry_state: EntryState
    limits: Limits
    approval_draft: dict
    preconditions: tuple

    def unmet_conditions(self):
        """Fixed codes of the unsatisfied preconditions, in declaration order."""
        return tuple(
            condition.code
            for condition in self.preconditions
            if not condition.satisfied
        )


@dataclass(frozen=True)
class _TargetBinding:
    """Minimal slot/entry identity consumed by ``preflight``'s identity check."""

    slot: int
    entry: int


def _validate_entry_state(state):
    """Run the runtime's ordered entry preflight, without duplicating its rules."""
    if not isinstance(state, EntryState):
        raise Refused("ENTRY_STATE_MALFORMED")
    target = _TargetBinding(SLOT, ENTRY)
    # The checks are the runtime's own: stack window/floor, MPR1, IRQ mask and
    # slot/entry identity are not restated here.
    for check in preflight.CHECKS:
        check(state, target)


def _validate_limits(limits):
    """Refuse a non-Limits value or a limit above the documented ceilings."""
    if not isinstance(limits, Limits):
        raise Refused("PLAN_LIMITS_INVALID")
    if (
        limits.max_calls > DEFAULT_CEILINGS.max_calls
        or limits.max_instructions > DEFAULT_CEILINGS.max_instructions
        or limits.max_seconds > DEFAULT_CEILINGS.max_seconds
    ):
        raise Refused("PLAN_LIMITS_OVER_CEILING")


def _allowlist_empty(value):
    """True only for an explicitly empty allowlist container.

    A missing, malformed or non-empty allowlist is unmet. An empty allowlist
    cannot permit a forbidden address; $1802/$1804/$1402/$1403 stay refused.
    """
    if not isinstance(value, (tuple, list, set, frozenset)):
        return False
    return len(value) == 0


def _adapter_available(adapter):
    """True only for the $4A adapter with its frozen identity and methods."""
    try:
        if adapter.slot != SLOT or adapter.entry != ENTRY:
            return False
        if adapter.api_id != API_ID:
            return False
        return all(
            callable(getattr(adapter, name, None))
            for name in ("input_domain", "validate_inputs", "classify")
        )
    except Exception:
        return False


def build_plan(*, entry_state, limits, approval, preparation):
    """Build the frozen $4A preparation plan.

    ``entry_state`` is validated by the runtime's entry preflight, ``limits``
    must fit the documented ceilings, ``approval`` is an unsigned
    :class:`~refobs.approval.ApprovalRecord` whose limits must equal
    ``limits``, and ``preparation`` supplies the external preparation facts.

    An approval targeting another slot/entry is not refused: it is reported as
    an unmet ``SLOT_ENTRY_MATCH_ADAPTER`` precondition. Building a plan never
    authorizes a run and never calls an executor.
    """
    _validate_entry_state(entry_state)
    _validate_limits(limits)
    if not isinstance(approval, ApprovalRecord):
        raise Refused("PLAN_APPROVAL_INVALID")
    if not isinstance(preparation, Preparation):
        raise Refused("PLAN_PREPARATION_INVALID")
    if approval.limits != limits:
        raise Refused("PLAN_LIMITS_MISMATCH")

    adapter = Slot4AAdapter()
    preconditions = (
        Precondition(
            "SYNTHETIC_ROM_TARGET_REGISTERED",
            preparation.synthetic_rom_registered is True,
        ),
        Precondition(
            "DISPOSABLE_BRAM_IMAGE_DISTINCT",
            preparation.bram_image_distinct_from_original is True,
        ),
        Precondition("SAVE_DATA_PROTECTED", approval.save_data_protected is True),
        Precondition(
            "ENVIRONMENT_PINNED", preparation.environment_pinned is True
        ),
        Precondition(
            "EXECUTOR_IDENTITY_PINNED",
            preparation.executor_identity_pinned is True,
        ),
        Precondition(
            "MMIO_ALLOWLIST_EMPTY", _allowlist_empty(preparation.mmio_allowlist)
        ),
        Precondition(
            "SLOT_ENTRY_MATCH_ADAPTER",
            approval.slot == adapter.slot and approval.entry == adapter.entry,
        ),
        Precondition("SLOT_4A_ADAPTER_AVAILABLE", _adapter_available(adapter)),
    )
    return ObservationPlan(
        slot=SLOT,
        entry=ENTRY,
        api_id=API_ID,
        entry_state=entry_state,
        limits=limits,
        approval_draft=approval.canonical_payload(),
        preconditions=preconditions,
    )


def _flag_count(value):
    """Number of set bits in the low byte of a P value: never the value itself."""
    if type(value) is not int:
        return 0
    return bin(value & 0xFF).count("1")


def capture_state(observation):
    """Summarize entry/exit CPU flags and MPR snapshots without raw values.

    Only counts, booleans and ``None`` leave this function: no P value, no MPR
    mapping and no register value. A malformed observation is coerced to the
    fixed default summary instead of raising (reporting is total).
    """
    summary = {
        "entry_recorded": False,
        "exit_recorded": False,
        "entry_flags_set": 0,
        "exit_flags_set": None,
        "irq_mask_entry": None,
        "irq_mask_exit": None,
        "mpr_changed": None,
        "mpr_changed_pages": None,
    }
    if not isinstance(observation, Observation):
        return {key: summary[key] for key in STATE_KEYS}

    entry = observation.entry if isinstance(observation.entry, EntryState) else None
    exit_state = observation.exit if isinstance(observation.exit, EntryState) else None
    if entry is not None:
        summary["entry_recorded"] = True
        summary["entry_flags_set"] = _flag_count(entry.p)
        summary["irq_mask_entry"] = bool(entry.p & preflight.IRQ_MASK_BIT)
    if exit_state is not None:
        summary["exit_recorded"] = True
        summary["exit_flags_set"] = _flag_count(exit_state.p)
        summary["irq_mask_exit"] = bool(exit_state.p & preflight.IRQ_MASK_BIT)
    if entry is not None and exit_state is not None:
        changed = sum(
            1 for old, new in zip(entry.mpr, exit_state.mpr) if old != new
        )
        summary["mpr_changed"] = changed != 0
        summary["mpr_changed_pages"] = changed
    return {key: summary[key] for key in STATE_KEYS}


def _safe_get(value, name):
    """Read one attribute without letting a hostile object raise."""
    try:
        return getattr(value, name)
    except Exception:
        return None


def _entry_count(value):
    """Guarded entry count of a mapping: never its keys or values."""
    if not isinstance(value, Mapping):
        return 0
    try:
        return len(value)
    except Exception:
        return 0


def _ram_summary(value):
    """Return ``(entries, contiguous_regions)`` for a RAM delta.

    Addresses are used only to count runs and are never reported; values are
    never read, so no memory byte can leak.
    """
    entries = _entry_count(value)
    if entries == 0:
        return 0, 0
    try:
        addresses = sorted(
            address for address in value if type(address) is int
        )
    except Exception:
        return entries, 0
    regions = 0
    previous = None
    for address in addresses:
        if previous is None or address != previous + 1:
            regions += 1
        previous = address
    return entries, regions


def observation_artifact(outcome):
    """Sanitized, fixed-key artifact of one observation outcome.

    The artifact carries a pre/post flag summary, an MPR snapshot summary,
    changed-RAM/changed-BRAM counts and the return evidence class. It never
    carries a path, hash, register value, media identity or raw memory byte.
    A malformed outcome is coerced to safe defaults rather than raising.
    """
    state = capture_state(outcome)
    ram_entries, ram_regions = _ram_summary(_safe_get(outcome, "ram_delta"))
    bram_entries = _entry_count(_safe_get(outcome, "bram_delta"))
    return_kind = return_evidence(outcome)
    abort = sanitize_code(_safe_get(outcome, "abort"))
    if not isinstance(outcome, Observation):
        abort = "OBSERVATION_MISSING"
    artifact = {
        "abort": abort,
        "entry_recorded": state["entry_recorded"],
        "exit_recorded": state["exit_recorded"],
        "entry_flags_set": state["entry_flags_set"],
        "exit_flags_set": state["exit_flags_set"],
        "irq_mask_entry": state["irq_mask_entry"],
        "irq_mask_exit": state["irq_mask_exit"],
        "mpr_changed": state["mpr_changed"],
        "mpr_changed_pages": state["mpr_changed_pages"],
        "ram_changed_entries": ram_entries,
        "ram_changed_regions": ram_regions,
        "bram_changed_entries": bram_entries,
        "return_kind": return_kind,
        "return_proven": return_is_proven(outcome),
    }
    return {key: artifact[key] for key in ARTIFACT_KEYS}


def return_is_proven(observation):
    """True only when the observation itself proves an executed return.

    This is the separate fact "a return was proven". It is decided without
    looking at the kind, so an unknown kind never erases the proof and a kind
    token never manufactures one.
    """
    if not isinstance(observation, Observation):
        return False
    if observation.abort is not None:
        return False
    if not isinstance(observation.exit, EntryState):
        # A malformed exit record is not termination evidence: only a real
        # EntryState can prove a return, so a non-EntryState value stays unproven.
        return False
    if observation.returned is not True:
        return False
    return observation.return_proven is True


def return_evidence(observation):
    """Classify the kind of a proven return, or ``UNKNOWN``.

    The kind comes only from the observation's recorded ``return_kind``: an
    executed RTS and an executed RTI are both provable, and an unrecorded kind
    stays ``UNKNOWN`` instead of defaulting to RTS. A correlated, aborted or
    malformed return is never upgraded to a proven one.
    """
    if not return_is_proven(observation):
        return RETURN_UNKNOWN
    kind = observation.return_kind
    if kind == RETURN_PROVEN_RTS:
        return RETURN_PROVEN_RTS
    if kind == RETURN_PROVEN_RTI:
        return RETURN_PROVEN_RTI
    return RETURN_UNKNOWN
