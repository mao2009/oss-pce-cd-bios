"""Slot ``$02`` (``CD_BASE``, candidate entry ``$E006``) observation adapter.

NON-EXECUTING. This module describes and classifies; it never runs the reference callee,
reads ROM/BIOS bytes or commercial media, and makes no ABI claim. It depends only on
``tools.refobs.contract``. The genuine-ABI counters stay 0/81 and the slot remains
non-callable; see ``docs/research/186-cd-base-lba-coordinate.md`` and
``docs/research/186-cd-base-lba-discrimination.md``.

Evidence vocabulary (``docs/research/186-cd-base-lba-coordinate.md`` §0):
``SOURCE_CONFIRMED`` means a pinned HuCC caller-side source statement was confirmed. It
never describes the callee. Every callee read is ``UNKNOWN`` or ``HYPOTHESIS``. Host
arithmetic here is not BIOS evidence and never emits ``VERIFIED``.
"""
from types import MappingProxyType

from ..contract import EntryState, Limits, Observation, Refused

SLOT = 2
ENTRY = 0xE006
API_ID = "slot-02"

# Evidence labels for the named inputs. SOURCE_CONFIRMED is used only for the three
# caller-side HuCC statements recorded in docs/research/186-cd-base-lba-coordinate.md §1
# (K2a): _al = track selector, _bh = 0x80, _cl = 2. A caller write is not a callee read.
SOURCE_CONFIRMED = "SOURCE_CONFIRMED"
HYPOTHESIS = "HYPOTHESIS"
UNKNOWN = "UNKNOWN"
EVIDENCE_LABELS = (SOURCE_CONFIRMED, HYPOTHESIS, UNKNOWN)

# Caller register window $20F8-$20FF (HuCC pcengine.inc mapping) and the caller work-RAM
# bytes $20FC-$20FE read as a 24-bit base (lo, mid, hi). The two interpretations alias the
# same three addresses by construction; see plan_variations for the resulting ambiguity.
INPUT_ADDRESSES = MappingProxyType({
    "al": 0x20F8,
    "bl": 0x20FA,
    "bh": 0x20FB,
    "cl": 0x20FC,
    "ch": 0x20FD,
    "dl": 0x20FE,
    "dh": 0x20FF,
    "base_lo": 0x20FC,
    "base_mid": 0x20FD,
    "base_hi": 0x20FE,
})
INPUT_NAMES = tuple(INPUT_ADDRESSES)

# Candidate ranges are full byte ranges: which byte the callee actually reads is UNKNOWN,
# so the adapter must not narrow the domain to the caller's conventional values. The
# caller-side facts live in INPUT_EVIDENCE instead.
BYTE_RANGE = (0x00, 0xFF)
INPUT_DOMAIN = MappingProxyType({name: BYTE_RANGE for name in INPUT_NAMES})

INPUT_EVIDENCE = MappingProxyType({
    "al": MappingProxyType({
        "address": 0x20F8,
        "caller_write": SOURCE_CONFIRMED,
        "callee_read": HYPOTHESIS,
        "caller_fact": "HuCC 2ISO caller sets _al to tnomax (track selector)",
    }),
    "bl": MappingProxyType({"address": 0x20FA, "caller_write": UNKNOWN, "callee_read": UNKNOWN}),
    "bh": MappingProxyType({
        "address": 0x20FB,
        "caller_write": SOURCE_CONFIRMED,
        "callee_read": UNKNOWN,
        "caller_fact": "HuCC 2ISO caller sets _bh to 0x80",
    }),
    "cl": MappingProxyType({
        "address": 0x20FC,
        "caller_write": SOURCE_CONFIRMED,
        "callee_read": UNKNOWN,
        "caller_fact": "HuCC 2ISO caller sets _cl to 2",
    }),
    "ch": MappingProxyType({"address": 0x20FD, "caller_write": UNKNOWN, "callee_read": UNKNOWN}),
    "dl": MappingProxyType({"address": 0x20FE, "caller_write": UNKNOWN, "callee_read": UNKNOWN}),
    "dh": MappingProxyType({"address": 0x20FF, "caller_write": UNKNOWN, "callee_read": UNKNOWN}),
    "base_lo": MappingProxyType({"address": 0x20FC, "caller_write": UNKNOWN, "callee_read": UNKNOWN}),
    "base_mid": MappingProxyType({"address": 0x20FD, "caller_write": UNKNOWN, "callee_read": UNKNOWN}),
    "base_hi": MappingProxyType({"address": 0x20FE, "caller_write": UNKNOWN, "callee_read": UNKNOWN}),
})

# Sanitized refusal codes (fixed tokens, never values or paths).
UNKNOWN_INPUT = "UNKNOWN_INPUT"
NON_INT_INPUT = "NON_INT_INPUT"
OUT_OF_RANGE = "OUT_OF_RANGE"
AMBIGUOUS_PROBE = "AMBIGUOUS_PROBE"
BAD_OBSERVATION = "BAD_OBSERVATION"
IDENTITY_MISMATCH = "IDENTITY_MISMATCH"

MAX_U24 = 0xFFFFFF
LEAD_IN_FRAMES = 150

# Candidate coordinate labels. These are formula labels, not an ABI.
ABS_LBA = "ABS_LBA"
BASE_PLUS_BLOCK = "BASE_PLUS_BLOCK"
TRACK_START_PLUS_BLOCK = "TRACK_START_PLUS_BLOCK"
INDEX00_START_PLUS_BLOCK = "INDEX00_START_PLUS_BLOCK"
MSF_FRAMES_FROM_00_00_00 = "MSF_FRAMES_FROM_00_00_00"
CALLER_FIXUP = "CALLER_FIXUP"
COORDINATE_LABELS = (ABS_LBA, BASE_PLUS_BLOCK, TRACK_START_PLUS_BLOCK,
                     INDEX00_START_PLUS_BLOCK, MSF_FRAMES_FROM_00_00_00, CALLER_FIXUP)

PERMIT_REQUIREMENTS = MappingProxyType({
    "slot": SLOT,
    "entry": ENTRY,
    # No pinned hash is known to this adapter; a permit must supply the real values.
    "rom_sha256": "REQUIRED",
    "bram_image_sha256": "REQUIRED",
    "save_data_protected": True,
    "limits": Limits(),
    "mmio_preblock": "REQUIRED_ISSUE_173",
    "note": ("MMIO pre-block (#173) is required before any attempt; a permit alone never "
             "makes slot $02 callable or the ABI known."),
})


class Variation:
    """One probe: ``values`` is the full baseline with only ``variable`` changed."""

    __slots__ = ("variable", "values")

    def __init__(self, variable, values):
        self.variable = variable
        self.values = dict(values)

    def __eq__(self, other):
        return (isinstance(other, Variation) and self.variable == other.variable
                and self.values == other.values)

    def __repr__(self):
        return f"Variation({self.variable!r}, {self.values!r})"


def _require_int(value, name):
    if type(value) is not int:
        raise ValueError(f"{name} must be an int, got {type(value).__name__}")
    return value


def _u24(value):
    return value if 0 <= value <= MAX_U24 else None


class Slot02Adapter:
    """Slot-specific plan for the CD_BASE candidate entry. Describes, never executes."""

    slot = SLOT
    entry = ENTRY
    api_id = API_ID
    input_evidence = INPUT_EVIDENCE

    def input_domain(self):
        """Named candidate inputs with inclusive byte ranges.

        Evidence labels are kept in ``INPUT_EVIDENCE`` because the frozen contract's return
        type is only a range mapping; the ranges stay full-byte because the callee reads are
        UNKNOWN.
        """
        return dict(INPUT_DOMAIN)

    def validate_inputs(self, values):
        """Return a normalized input dict or raise ``Refused``.

        Only known names, non-boolean ints in the byte range are accepted. The result keeps
        the canonical ``INPUT_NAMES`` order.
        """
        if not hasattr(values, "items"):
            raise Refused(UNKNOWN_INPUT)
        normalized = {}
        for name, value in values.items():
            if type(name) is not str or name not in INPUT_DOMAIN:
                raise Refused(UNKNOWN_INPUT)
            if type(value) is not int:
                raise Refused(NON_INT_INPUT)
            low, high = INPUT_DOMAIN[name]
            if not low <= value <= high:
                raise Refused(OUT_OF_RANGE)
            normalized[name] = value
        return {name: normalized[name] for name in INPUT_NAMES if name in normalized}

    def plan_variations(self, baseline):
        """One-variable-at-a-time probes over ``baseline``.

        Each probe changes exactly one named input to a deterministic alternative (0 when the
        baseline value is non-zero, else 1). A probe is ambiguous when the changed name shares
        its caller address with another name present in the baseline (for example ``cl`` and
        ``base_lo`` both live at ``$20FC``): the byte change would alter both interpretations
        at once, so the probe is refused instead of being mislabelled.
        """
        normalized = self.validate_inputs(baseline)
        variations = []
        for name, value in normalized.items():
            address = INPUT_ADDRESSES[name]
            if any(other != name and INPUT_ADDRESSES[other] == address for other in normalized):
                raise Refused(AMBIGUOUS_PROBE)
            variant = dict(normalized)
            variant[name] = 0 if value != 0 else 1
            variations.append(Variation(name, variant))
        return tuple(variations)

    def coordinate_candidates(self, block, base, *, index01=None, index00=None,
                              caller_delta=None):
        """Labelled HYPOTHESIS values for the candidate LBA formulas.

        Pure arithmetic on candidate formulas only: it never picks a winner and never claims
        the callee uses one. ``index01``, ``index00`` and ``caller_delta`` are disc/caller
        constants; when a constant is not supplied the corresponding entry is ``None``
        (UNKNOWN), not a guessed value. A formula whose result leaves the 24-bit range is
        also ``None``: candidates reject, they never wrap.
        """
        _require_int(block, "block")
        _require_int(base, "base")
        if not 0 <= block <= MAX_U24:
            raise ValueError("block out of 24-bit range")
        if not 0 <= base <= MAX_U24:
            raise ValueError("base out of 24-bit range")
        for name, value in (("index01", index01), ("index00", index00)):
            if value is not None:
                _require_int(value, name)
                if not 0 <= value <= MAX_U24:
                    raise ValueError(f"{name} out of 24-bit range")
        if caller_delta is not None:
            _require_int(caller_delta, "caller_delta")
            if not -MAX_U24 <= caller_delta <= MAX_U24:
                raise ValueError("caller_delta out of range")
        return {
            ABS_LBA: _u24(block),
            BASE_PLUS_BLOCK: _u24(block + base),
            TRACK_START_PLUS_BLOCK: None if index01 is None else _u24(block + index01),
            INDEX00_START_PLUS_BLOCK: None if index00 is None else _u24(block + index00),
            MSF_FRAMES_FROM_00_00_00: _u24(block - LEAD_IN_FRAMES)
            if block >= LEAD_IN_FRAMES else None,
            CALLER_FIXUP: None if caller_delta is None else _u24(block + caller_delta),
        }

    def classify(self, observation):
        """Structural classification of one sanitized observation.

        Reports only structural fields: return correlation vs a proven return, register
        outputs only when an exit state exists, MPR preservation, RAM write count, BRAM
        change and whether the runtime aborted. The runtime abort token is never echoed; it
        is reduced to the boolean ``aborted``. It defines no success/error code and never
        upgrades a correlated return to a proven one: a proof needs an exit state, and an
        abort clears both the correlation and the proof.
        """
        if not isinstance(observation, Observation):
            raise Refused(BAD_OBSERVATION)
        entry, exit_state = observation.entry, observation.exit
        if not isinstance(entry, EntryState) or not (
                exit_state is None or isinstance(exit_state, EntryState)):
            raise Refused(BAD_OBSERVATION)
        # This adapter classifies only its own entry point; a foreign observation is not
        # relabelled as slot $02/$E006 evidence.
        if entry.slot != self.slot or entry.entry != self.entry:
            raise Refused(IDENTITY_MISMATCH)
        if exit_state is not None and (exit_state.slot != self.slot
                                       or exit_state.entry != self.entry):
            raise Refused(IDENTITY_MISMATCH)
        for name, value in (("returned", observation.returned),
                            ("return_proven", observation.return_proven)):
            if type(value) is not bool:
                raise Refused(BAD_OBSERVATION)
        if observation.abort is not None and type(observation.abort) is not str:
            raise Refused(BAD_OBSERVATION)
        if not hasattr(observation.ram_delta, "items") or not hasattr(
                observation.bram_delta, "items"):
            raise Refused(BAD_OBSERVATION)
        ram_write_count = len(observation.ram_delta)
        bram_changed = len(observation.bram_delta) > 0
        aborted = observation.abort is not None

        if exit_state is None:
            registers = None
            mpr_preserved = None
        else:
            registers = {"a": exit_state.a, "x": exit_state.x,
                         "y": exit_state.y, "p": exit_state.p}
            mpr_preserved = tuple(entry.mpr) == tuple(exit_state.mpr)

        # An abort means the attempt did not terminate normally, so neither a return
        # correlation nor a return proof survives it. A proof also needs an observed exit
        # state: without one there is no termination evidence to certify.
        return_correlated = observation.returned and not aborted
        return_proven = (observation.return_proven and return_correlated
                         and exit_state is not None)
        return {
            "api_id": self.api_id,
            "slot": self.slot,
            "entry": self.entry,
            "entry_matched": True,
            "instructions": observation.instructions,
            "return_correlated": return_correlated,
            "return_proven": return_proven,
            "return_claim_consistent": not observation.return_proven or return_proven,
            "exit_observed": exit_state is not None,
            "register_outputs": registers,
            "mpr_preserved": mpr_preserved,
            "ram_write_count": ram_write_count,
            "bram_changed": bram_changed,
            "aborted": aborted,
        }
