"""Reference-observation adapter for $4A KEY_BIOS / EX_MEMOPEN.

This module describes and classifies one bounded observation attempt. It never
executes the reference callee and it knows no genuine $4A ABI: no source defines
the $4A inputs, so every input range below is labelled ``HYPOTHESIS``. A
classified observation is structural evidence only, never an ABI claim.

It depends on ``tools.refobs.contract`` alone; the safety runtime (permit,
preflight, MMIO pre-block, BRAM isolation, budget, runner, sanitization) belongs
to another lane.

Issue: #84, #1016.
"""
from types import MappingProxyType
from typing import Any, Mapping

from ..contract import EntryState, Observation, Refused

SLOT = 0x4A
ENTRY = 0xE0DE
API_ID = "slot-4a"

INPUT_NAMES = ("A", "X", "Y", "P")
INPUT_MIN = 0x00
INPUT_MAX = 0xFF

# Fixed, sanitized refusal codes. They carry no register values, paths or media.
INPUT_NOT_MAPPING = "INPUT_NOT_MAPPING"
INPUT_UNKNOWN_NAME = "INPUT_UNKNOWN_NAME"
INPUT_NOT_INT = "INPUT_NOT_INT"
INPUT_OUT_OF_RANGE = "INPUT_OUT_OF_RANGE"
INPUT_INCOMPLETE = "INPUT_INCOMPLETE"
INPUT_MULTIPLE_CHANGES = "INPUT_MULTIPLE_CHANGES"
OBSERVATION_INVALID = "OBSERVATION_INVALID"
OBSERVATION_IDENTITY_MISMATCH = "OBSERVATION_IDENTITY_MISMATCH"

#: P-register bit 2: the IRQ mask (I flag).
IRQ_MASK = 0x04

#: Fields a $4A permit must carry. The runtime owns enforcement; this constant
#: only records what is required before any attempt may be made.
PERMIT_REQUIREMENTS: Mapping[str, Any] = MappingProxyType(
    {
        "slot": SLOT,
        "entry": ENTRY,
        "rom_sha256": "required",
        "bram_image_sha256": "required (disposable BRAM image)",
        "save_data_protected": True,
        "limits": ("max_calls", "max_instructions", "max_seconds"),
    }
)


class HypothesisRange(tuple):
    """Inclusive ``(minimum, maximum)`` candidate range with no defined source.

    It is a plain 2-tuple, so it keeps the frozen ``tuple[int, int]`` shape, but
    it carries an explicit ``HYPOTHESIS`` evidence label and does not look like
    a measured contract.
    """

    evidence = "HYPOTHESIS"

    def __new__(cls, minimum: int, maximum: int) -> "HypothesisRange":
        return super().__new__(cls, (minimum, maximum))

    def __repr__(self) -> str:
        return f"HypothesisRange({self[0]!r}, {self[1]!r})"


class Slot4AAdapter:
    """Slot-specific observation plan for $4A at entry ``0xE0DE``."""

    slot = SLOT
    entry = ENTRY
    api_id = API_ID

    def input_domain(self) -> Mapping[str, tuple[int, int]]:
        """Candidate A/X/Y/P ranges.

        HYPOTHESIS: no source defines which registers $4A consumes or how. The
        full byte range is used for every candidate, and no
        commercial-media-derived value is a default contract.
        """
        return {name: HypothesisRange(INPUT_MIN, INPUT_MAX) for name in INPUT_NAMES}

    def validate_inputs(self, values: Mapping[str, int]) -> dict[str, int]:
        """Return a canonical A, X, Y, P dict or raise ``Refused``.

        Keys of a mapping are unique, so duplicate inputs cannot occur here.
        Missing names are allowed; ``plan_variations`` requires a complete
        baseline. The caller's mapping is never mutated.
        """
        if not isinstance(values, Mapping):
            raise Refused(INPUT_NOT_MAPPING)
        for name, value in values.items():
            if name not in INPUT_NAMES:
                raise Refused(INPUT_UNKNOWN_NAME)
            if type(value) is not int:
                raise Refused(INPUT_NOT_INT)
            if not INPUT_MIN <= value <= INPUT_MAX:
                raise Refused(INPUT_OUT_OF_RANGE)
        return {name: values[name] for name in INPUT_NAMES if name in values}

    def plan_variations(self, baseline: Mapping[str, int]) -> list[dict[str, int]]:
        """Return complete probes that change exactly ONE input from baseline.

        Both byte-range boundaries are probed for every input, skipping a value
        already equal to the baseline. The baseline must name all of A, X, Y and
        P; refusal is fail-closed with a fixed code.

        Planning is not permission to execute: Lane D preflight refuses an
        entry whose P has the IRQ mask clear, so an unmasked P probe is planned
        here but cannot be run.
        """
        base = self.validate_inputs(baseline)
        if set(base) != set(INPUT_NAMES):
            raise Refused(INPUT_INCOMPLETE)

        probes: list[dict[str, int]] = []
        for name in INPUT_NAMES:
            for value in (INPUT_MIN, INPUT_MAX):
                if value == base[name]:
                    continue
                probe = dict(base)
                probe[name] = value
                changed = [key for key in INPUT_NAMES if probe[key] != base[key]]
                if len(changed) != 1 or changed[0] != name:
                    raise Refused(INPUT_MULTIPLE_CHANGES)
                probes.append(probe)
        return probes

    def classify(self, observation: Observation) -> Mapping[str, Any]:
        """Return sanitized, evidence-labelled fields for one observation.

        The observation must belong to this slot and entry point; a foreign
        observation is refused with a fixed code that echoes no values.

        ``return_correlated`` is the structural RETURN correlation and
        ``return_proven`` is the executed-RTS proof. They stay distinct: proof
        additionally requires the correlation and the ``return_proven`` token,
        and correlation is never upgraded to proof. Correlation itself requires
        a captured exit state and no abort, matching the runner's discard rule.

        ``irq_mask_maintained`` reports whether P bit 2 (the IRQ mask) is the
        same at entry and exit; it is ``None`` without an exit state.
        ``irq_masked`` reports whether the mask is SET at both ends, which Lane D
        preflight requires at entry. ``execution_safe`` is false whenever the
        observation cannot be treated as an executable success: no correlated
        return, abort, missing exit state, a broken IRQ mask, or an unmasked IRQ
        at either end. It is a structural marker only: the runtime gate belongs
        to Lane D and this adapter never executes the callee.

        Malformed observation fields are refused with ``OBSERVATION_INVALID``
        before any field is read. Exit registers and ``mpr_preserved`` exist
        only when an exit state was captured. No success or error code is named
        or interpreted, and the runtime's abort token is reduced to a boolean
        rather than echoed.
        """
        _validate_observation(observation)

        entry = observation.entry
        exit_state = observation.exit
        _require_identity(entry)
        if exit_state is not None:
            _require_identity(exit_state)

        aborted = observation.abort is not None
        if exit_state is None:
            a_out = x_out = y_out = p_out = None
            mpr_preserved = None
            irq_mask_maintained = None
            irq_masked = None
        else:
            a_out = exit_state.a
            x_out = exit_state.x
            y_out = exit_state.y
            p_out = exit_state.p
            mpr_preserved = _mpr(entry) == _mpr(exit_state)
            irq_mask_maintained = (
                entry.p & IRQ_MASK
            ) == (exit_state.p & IRQ_MASK)
            irq_masked = bool(entry.p & IRQ_MASK) and bool(
                exit_state.p & IRQ_MASK
            )

        return_correlated = (
            bool(observation.returned) and not aborted and exit_state is not None
        )
        return_proven = (
            return_correlated
            and bool(observation.return_proven)
            and exit_state is not None
        )
        execution_safe = (
            exit_state is not None
            and not aborted
            and return_correlated
            and irq_mask_maintained is True
            and irq_masked is True
        )

        return {
            "return_correlated": return_correlated,
            "return_proven": return_proven,
            "a_out": a_out,
            "x_out": x_out,
            "y_out": y_out,
            "p_out": p_out,
            "mpr_preserved": mpr_preserved,
            "irq_mask_maintained": irq_mask_maintained,
            "irq_masked": irq_masked,
            "execution_safe": execution_safe,
            "ram_delta_bytes": _ram_delta_bytes(observation.ram_delta),
            "bram_changed": bool(observation.bram_delta),
            "abort": aborted,
        }


def _validate_observation(observation: Observation) -> None:
    """Fail closed on malformed observation fields with a fixed code."""
    if not isinstance(observation, Observation):
        raise Refused(OBSERVATION_INVALID)
    if not isinstance(observation.entry, EntryState):
        raise Refused(OBSERVATION_INVALID)
    if observation.exit is not None and not isinstance(
        observation.exit, EntryState
    ):
        raise Refused(OBSERVATION_INVALID)
    if not isinstance(observation.ram_delta, Mapping):
        raise Refused(OBSERVATION_INVALID)
    if not isinstance(observation.bram_delta, Mapping):
        raise Refused(OBSERVATION_INVALID)
    if not isinstance(observation.mmio_writes, (tuple, list)):
        raise Refused(OBSERVATION_INVALID)
    for pair in observation.mmio_writes:
        if (
            not isinstance(pair, (tuple, list))
            or len(pair) != 2
            or type(pair[0]) is not int
            or type(pair[1]) is not int
        ):
            raise Refused(OBSERVATION_INVALID)


def _require_identity(state: EntryState) -> None:
    """Fail closed unless the state is this slot's entry point."""
    if state.slot != SLOT or state.entry != ENTRY:
        raise Refused(OBSERVATION_IDENTITY_MISMATCH)


def _mpr(state: EntryState) -> tuple[int, ...]:
    return tuple(state.mpr)


def _ram_delta_bytes(ram_delta: Mapping[int, int]) -> int:
    """Entry count of the RAM delta: never RAM content.

    The shared sanitizer reports ``len(ram_delta)`` and the contract does not
    define per-address value semantics, so this adapter reports the same entry
    count instead of summing values. Malformed entries are still refused.
    """
    for address, value in ram_delta.items():
        if type(address) is not int or type(value) is not int or value < 0:
            raise Refused(OBSERVATION_INVALID)
    return len(ram_delta)
