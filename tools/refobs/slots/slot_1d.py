"""Slot ``$1D`` (``BM_FILES``) reference-observation adapter (Issue #39).

Every callee input, return, preserved/clobbered register, work-RAM effect and
side effect of ``$1D`` is **UNKNOWN**. ``spec/api_contracts.json`` keeps slot 29
at ``mapping_status: HYPOTHESIS`` with every behavioural field ``UNKNOWN``; this
module does not promote any of them. It describes and classifies observations;
it never executes the reference callee.

The only dependency is :mod:`tools.refobs.contract` (the frozen interface).
Nothing here is genuine System Card ABI evidence, and a test double is never
ABI evidence.

Evidence labels used in this module:

- ``HYPOTHESIS``: a candidate, not a measured callee fact.
- ``PROJECT-INVENTED``: a synthetic artifact created by this project for
  isolation-logic tests only.
- ``UNKNOWN``: no public source or observation establishes the behaviour.

``$1D`` is treated as side-effect-UNKNOWN: the BRAM profile images are opaque,
project-invented byte strings and are **NOT** the real System Card BRAM format.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Mapping

from ..contract import Limits, Observation, Refused

SLOT = 29
ENTRY = 0xE057
API_ID = "slot-1d"

#: ``$1D`` side effects, including BRAM reads/writes, are UNKNOWN.
SIDE_EFFECTS = "UNKNOWN"

#: Canonical input order for normalisation and one-variable-at-a-time planning.
INPUT_ORDER = (
    "A",
    "X",
    "Y",
    "P",
    "buffer_lo",
    "buffer_mid",
    "buffer_hi",
)

#: Candidate inclusive ranges. Every entry is HYPOTHESIS: no callee input is
#: known, and these ranges only bound what an observation plan may try.
#:
#: ``buffer_lo``/``buffer_mid``/``buffer_hi`` are byte components of a candidate
#: 16-bit work-RAM result-buffer pointer (``$2000-$3FFF``). ``buffer_hi`` is
#: reserved at zero because the candidate pointer is a logical 16-bit address;
#: a bank-qualified pointer would need a different, unproven model.
INPUT_DOMAIN: Mapping[str, tuple[int, int]] = {
    "A": (0x00, 0xFF),
    "X": (0x00, 0xFF),
    "Y": (0x00, 0xFF),
    "P": (0x00, 0xFF),
    "buffer_lo": (0x00, 0xFF),
    "buffer_mid": (0x20, 0x3F),
    "buffer_hi": (0x00, 0x00),
}

#: Input status label. The adapter knows no genuine callee input.
INPUT_STATUS = "HYPOTHESIS"

INPUT_NOTES: Mapping[str, str] = {
    "A": "HYPOTHESIS: candidate byte input; the callee's use of A is UNKNOWN.",
    "X": "HYPOTHESIS: candidate byte input; the callee's use of X is UNKNOWN.",
    "Y": "HYPOTHESIS: candidate byte input; the callee's use of Y is UNKNOWN.",
    "P": "HYPOTHESIS: candidate processor-status byte; callee flag use is UNKNOWN.",
    "buffer_lo": "HYPOTHESIS: low byte of a candidate work-RAM result-buffer pointer.",
    "buffer_mid": "HYPOTHESIS: high byte of a candidate work-RAM pointer ($2000-$3FFF).",
    "buffer_hi": "HYPOTHESIS: reserved third byte; the candidate pointer is 16-bit.",
}

#: One-shot permit requirements for a future approved observation. The hash
#: fields are requirement markers, not hashes of any artifact: a real permit
#: must pin the approved reference ROM and a disposable BRAM image.
PERMIT_REQUIREMENTS: Mapping[str, Any] = {
    "slot": SLOT,
    "entry": ENTRY,
    "rom_sha256": "REQUIRED-APPROVED-ROM-SHA256",
    "bram_image_sha256": "REQUIRED-DISPOSABLE-BRAM-SHA256",
    "save_data_protected": True,
    "limits": Limits(),
    "isolation_required": "MMIO pre-block plus BRAM isolation are required before any call",
    "side_effects": SIDE_EFFECTS,
}

#: Byte length of the synthetic BRAM images. The images are opaque and do not
#: model the real System Card backup-RAM layout.
BRAM_IMAGE_BYTES = 2048

#: Explicit evidence boundary for every image produced by :func:`bram_profiles`.
BRAM_PROFILE_DISCLAIMER = (
    "PROJECT-INVENTED opaque images. These are NOT the real System Card BRAM "
    "format and carry no directory/header semantics; they only exercise "
    "isolation logic (change detection and digest pinning)."
)

#: ``(name, seed, expected_entries)`` for the synthetic profiles.
_PROFILE_SPECS = (
    ("empty", 0, 0),
    ("formatted-empty-candidate", 1, 0),
    ("one-entry-candidate", 2, 1),
    ("n-entry-candidate", 3, 3),
)


def bram_digest(image: bytes) -> str:
    """Return the SHA-256 hex digest of ``image``.

    Only ``bytes`` is accepted (a bytearray or str is refused) so a permit's
    pinned image identity is unambiguous.
    """
    if type(image) is not bytes:
        raise Refused("IMAGE_NOT_BYTES")
    return hashlib.sha256(image).hexdigest()


@dataclass(frozen=True)
class BramScenario:
    """One opaque, project-invented BRAM image used by isolation-logic tests.

    ``expected_entries`` is a synthetic bookkeeping expectation for the
    invented image only; it is never an enumeration result of the real callee
    and never becomes ``entries_observed`` in :meth:`Slot1DAdapter.classify`.
    """

    name: str
    image: bytes
    expected_entries: int | None

    def __post_init__(self) -> None:
        if type(self.name) is not str or not self.name:
            raise ValueError("name must be a non-empty str")
        if type(self.image) is not bytes:
            raise ValueError("image must be bytes")
        if self.expected_entries is not None:
            if type(self.expected_entries) is not int or self.expected_entries < 0:
                raise ValueError("expected_entries must be None or a non-negative int")

    def digest(self) -> str:
        """SHA-256 hex digest of :attr:`image` (permit-pinning helper)."""
        return bram_digest(self.image)


def _opaque_image(seed: int) -> bytes:
    """Deterministic, format-free byte stream for one synthetic profile."""
    chunks = bytearray()
    counter = 0
    while len(chunks) < BRAM_IMAGE_BYTES:
        chunks += hashlib.sha256(
            b"refobs-slot-1d-project-invented:%d:%d" % (seed, counter)
        ).digest()
        counter += 1
    return bytes(chunks[:BRAM_IMAGE_BYTES])


def bram_profiles() -> tuple[BramScenario, ...]:
    """Return the synthetic BRAM profiles: empty, formatted-empty candidate,
    one-entry candidate and n-entry candidate.

    The images are opaque PROJECT-INVENTED bytes (see
    :data:`BRAM_PROFILE_DISCLAIMER`); the names describe test buckets only.
    """
    return tuple(
        BramScenario(name=name, image=_opaque_image(seed), expected_entries=entries)
        for name, seed, entries in _PROFILE_SPECS
    )


class Slot1DAdapter:
    """Slot-specific plan for ``$1D`` / ``$E057`` / ``BM_FILES``.

    ``slot``, ``entry`` and ``api_id`` are the frozen identity fields. The
    adapter makes no ABI claim: inputs are HYPOTHESIS, classification is
    structural only, and enumeration semantics stay UNKNOWN.
    """

    slot = SLOT
    entry = ENTRY
    api_id = API_ID

    def input_domain(self) -> Mapping[str, tuple[int, int]]:
        """Named candidate inputs with inclusive ranges (all HYPOTHESIS)."""
        return dict(INPUT_DOMAIN)

    def validate_inputs(self, values: Mapping[str, int]) -> dict[str, int]:
        """Return the normalised known inputs, or raise :class:`Refused`.

        Only ints (``bool`` rejected), known names and the byte range
        ``0x00-0xFF`` are accepted. The narrower candidate ranges in
        :data:`INPUT_DOMAIN` are planning hints, not validated constraints.
        """
        if not isinstance(values, Mapping):
            raise Refused("INPUT_NOT_MAPPING")
        for name, value in values.items():
            if type(name) is not str or name not in INPUT_DOMAIN:
                raise Refused("INPUT_UNKNOWN_NAME")
            if type(value) is not int:
                raise Refused("INPUT_NOT_INT")
            if not 0x00 <= value <= 0xFF:
                raise Refused("INPUT_OUT_OF_BYTE_RANGE")
        return {name: values[name] for name in INPUT_ORDER if name in values}

    def plan_variations(self, baseline: Mapping[str, int]) -> list[dict[str, int]]:
        """Return variants that change exactly one input from ``baseline``.

        ``baseline`` must name every input in :data:`INPUT_ORDER`. For each
        input, each distinct domain boundary (minimum/maximum) is tried while
        every other input keeps its baseline value.
        """
        normalized = self.validate_inputs(baseline)
        if any(name not in normalized for name in INPUT_ORDER):
            raise Refused("BASELINE_INCOMPLETE")
        variants: list[dict[str, int]] = []
        for name in INPUT_ORDER:
            low, high = INPUT_DOMAIN[name]
            for candidate in (low, high):
                if candidate == normalized[name]:
                    continue
                variant = dict(normalized)
                variant[name] = candidate
                variants.append(variant)
        return variants

    def classify(self, observation: Observation) -> Mapping[str, Any]:
        """Classify one observation structurally.

        A correlated return is never upgraded to a proven return, and a proven
        return is only reported when an exit state was recorded, the return was
        correlated, and no abort occurred. Entry count and termination are only
        reported from documented structural fields; no such field exists for the
        enumeration count, so ``entries_observed`` is always ``None``.
        Termination is ``True`` only for a proven return (see above); otherwise
        it is ``None``. The observation's entry (and exit, when present) must
        identify this slot and entry, or a sanitized :class:`Refused` is raised.
        An abort is reduced to the boolean ``aborted`` field: the raw token is
        never echoed. Any non-empty BRAM delta is reported as a suspected write:
        ``$1D`` is side-effect-UNKNOWN and is never assumed read-only. No error
        code is named and no enumeration semantics are claimed.
        """
        self._require_identity(observation)
        bram_delta = observation.bram_delta or {}
        ram_delta = observation.ram_delta or {}
        aborted = observation.abort is not None
        exit_recorded = observation.exit is not None
        mpr_changed = bool(
            exit_recorded
            and tuple(observation.exit.mpr) != tuple(observation.entry.mpr)
        )
        return_correlated = bool(observation.returned) and not aborted
        # CR-10: return proof requires an exit state, correlation, the
        # observation's return proof and no abort.
        return_proven = bool(
            exit_recorded
            and observation.returned
            and observation.return_proven
            and not aborted
        )
        terminated = return_proven
        return {
            "api_id": API_ID,
            "evidence": "STRUCTURAL_ONLY",
            "abi_status": "UNKNOWN",
            "side_effects": SIDE_EFFECTS,
            "return_correlated": return_correlated,
            "return_proven": return_proven,
            "exit_recorded": exit_recorded,
            "mpr_changed": mpr_changed,
            "entries_observed": None,
            "termination_observed": True if terminated else None,
            "ram_written_bytes": len(ram_delta),
            "bram_changed": bool(bram_delta),
            "bram_write_suspected": bool(bram_delta),
            "aborted": aborted,
        }

    @staticmethod
    def _require_identity(observation: Observation) -> None:
        """Refuse an observation recorded for another slot or entry."""
        entry = observation.entry
        if entry.slot != SLOT or entry.entry != ENTRY:
            raise Refused("OBSERVATION_IDENTITY_MISMATCH")
        exit_state = observation.exit
        if exit_state is not None and (
            exit_state.slot != SLOT or exit_state.entry != ENTRY
        ):
            raise Refused("OBSERVATION_IDENTITY_MISMATCH")
