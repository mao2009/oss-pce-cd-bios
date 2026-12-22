"""Environment-identity evidence for the reference-observation runtime.

Issues #1297/#1230/#1306, Lane K. Two claims are kept strictly apart:

- **Secret possession.** :mod:`refobs.challenge` proves that a responder holds
  an environment secret for one opaque environment id, with freshness and
  replay refusal. That is a statement about a secret, not about the machine
  that holds it.
- **Environment integrity.** Hazards H4 (an IRQ-related device write such as
  ``$1802``/``$1402``/``$1403`` completes before it can be refused) and H5 (a
  dynamic MPR change through ``TAM``) are properties of the executing
  environment. Possessing a secret says nothing about them, and this module
  never promotes one claim into the other.

Evidence comes from a caller-supplied :class:`TrustedInformationProvider` and
is classified by kind:

- ``SECRET_POSSESSION`` -- supports neither hazard; it is not integrity.
- ``HOST_IDENTITY_DECLARED`` -- a declaration, so at most ``PARTIAL``.
- ``HARDWARE_MEASUREMENT`` -- the only kind that can support ``CONTROLLED``,
  and only when a provider actually supplies a measurement record.

With no evidence, or when the provider fails, a hazard stays ``UNCONTROLLED``
and is refused for a genuine launch. Nothing is synthesized: there is no
default ``CONTROLLED`` and no fabricated measurement. The digest of an item
identifies the underlying record; it is not interpreted, and trust rests in the
provider, not in the digest.

This module never authorizes execution. It does not flip the JSR gate, does
not make an API callable and does not change ``GENUINE_EXECUTION_DISABLED``;
even an all-``CONTROLLED`` assessment is one input to a launch decision, never
a launch permission.
"""
import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .contract import Refused
from .permit import is_environment_id, is_sha256

__all__ = [
    "CONTROLLED",
    "EnvironmentAssessment",
    "EnvironmentEvidence",
    "HARDWARE_MEASUREMENT",
    "HAZARD_H4",
    "HAZARD_H5",
    "HAZARDS",
    "HOST_IDENTITY_DECLARED",
    "HazardAssessment",
    "PARTIAL",
    "SECRET_POSSESSION",
    "STATUSES",
    "TrustedInformationProvider",
    "UNCONTROLLED",
    "assess",
    "integrity_ceiling",
]

# -- hazards ----------------------------------------------------------------
# The two hazards this interface assesses. They are the per-slot hazard names
# used by the reference-JSR gate and the blackbox investigation record.
HAZARD_H4 = "H4"
HAZARD_H5 = "H5"
HAZARDS = (HAZARD_H4, HAZARD_H5)

# -- statuses ---------------------------------------------------------------
CONTROLLED = "CONTROLLED"
PARTIAL = "PARTIAL"
UNCONTROLLED = "UNCONTROLLED"
STATUSES = (CONTROLLED, PARTIAL, UNCONTROLLED)

# -- evidence kinds ---------------------------------------------------------
# A proof of secret possession (challenge/response), a claimed host identity,
# or an actual hardware measurement record. Only the last one is integrity
# evidence; the first is not, and the second is a claim.
SECRET_POSSESSION = "SECRET_POSSESSION"
HOST_IDENTITY_DECLARED = "HOST_IDENTITY_DECLARED"
HARDWARE_MEASUREMENT = "HARDWARE_MEASUREMENT"
EVIDENCE_KINDS = (SECRET_POSSESSION, HOST_IDENTITY_DECLARED, HARDWARE_MEASUREMENT)

# -- fixed refusal codes ----------------------------------------------------
ENVIRONMENT_ID_INVALID = "ENVIRONMENT_ID_INVALID"
ENVIRONMENT_EVIDENCE_INVALID = "ENVIRONMENT_EVIDENCE_INVALID"
ENVIRONMENT_EVIDENCE_FOREIGN = "ENVIRONMENT_EVIDENCE_FOREIGN"
ENVIRONMENT_PROVIDER_UNAVAILABLE = "ENVIRONMENT_PROVIDER_UNAVAILABLE"

# One evidence record is small; a provider returning an unbounded stream is
# refused instead of being materialized.
MAX_EVIDENCE_PER_HAZARD = 64

_SOURCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_EVIDENCE_FIELDS = frozenset({"environment_id", "kind", "source", "digest"})


@dataclass(frozen=True)
class EnvironmentEvidence:
    """One piece of environment evidence, with a fixed field set.

    ``environment_id`` is the same opaque token the permit and challenge use,
    ``kind`` is one of :data:`EVIDENCE_KINDS`, ``source`` names the provider or
    measurement point that produced it, and ``digest`` is the sha256 of the
    opaque underlying record. Every field is strictly validated; the digest is
    an identifier, never a proof of authenticity.
    """

    environment_id: str
    kind: str
    source: str
    digest: str

    def __post_init__(self):
        if type(self) is not EnvironmentEvidence:
            raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
        if frozenset(self.__dict__) != _EVIDENCE_FIELDS:
            raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
        if type(self.environment_id) is not str or not is_environment_id(self.environment_id):
            raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
        if type(self.kind) is not str or self.kind not in EVIDENCE_KINDS:
            raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
        if type(self.source) is not str or _SOURCE.fullmatch(self.source) is None:
            raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
        if type(self.digest) is not str or not is_sha256(self.digest):
            raise Refused(ENVIRONMENT_EVIDENCE_INVALID)

    @property
    def proves_environment_integrity(self):
        """True only for a hardware measurement; a secret proves nothing here."""
        return self.kind == HARDWARE_MEASUREMENT


def integrity_ceiling(kind):
    """Highest hazard status an evidence kind can support (``None`` = none).

    ``SECRET_POSSESSION`` has no environment-integrity meaning at all: it is
    the challenge proof, not a measurement. A declared host identity is a
    claim and never exceeds ``PARTIAL``. Only a hardware measurement can reach
    ``CONTROLLED``.
    """
    if kind == HARDWARE_MEASUREMENT:
        return CONTROLLED
    if kind == HOST_IDENTITY_DECLARED:
        return PARTIAL
    if kind == SECRET_POSSESSION:
        return None
    raise Refused(ENVIRONMENT_EVIDENCE_INVALID)


@runtime_checkable
class TrustedInformationProvider(Protocol):
    """Caller-supplied source of environment evidence.

    The provider is trusted to report honestly what it observed; this module
    still refuses to promote a claim past what its kind can prove. It answers
    per hazard -- evidence for H4 is never reused for H5 -- and returns an
    empty iterable rather than inventing evidence for something it did not
    observe.
    """

    def evidence_for(self, *, environment_id: str, hazard: str):
        ...


@dataclass(frozen=True)
class HazardAssessment:
    """The status of one hazard plus the evidence actually available."""

    hazard: str
    status: str
    evidence: tuple
    refusal: str | None

    def report(self):
        """Fixed keys and counts only: no digests or free-form detail."""
        return {
            "hazard": self.hazard,
            "status": self.status,
            "evidence": len(self.evidence),
            "evidence_kinds": sorted({item.kind for item in self.evidence}),
            "refusal": self.refusal,
        }


@dataclass(frozen=True)
class EnvironmentAssessment:
    """Per-hazard environment-integrity assessment for one environment id."""

    environment_id: str
    hazards: tuple

    def __post_init__(self):
        if type(self.environment_id) is not str or not is_environment_id(self.environment_id):
            raise Refused(ENVIRONMENT_ID_INVALID)
        if type(self.hazards) is not tuple:
            raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
        for item in self.hazards:
            if type(item) is not HazardAssessment:
                raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
            if item.hazard not in HAZARDS or item.status not in STATUSES:
                raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
        if tuple(item.hazard for item in self.hazards) != HAZARDS:
            raise Refused(ENVIRONMENT_EVIDENCE_INVALID)

    def status(self, hazard):
        """The status of ``hazard`` (``H4`` or ``H5``)."""
        for item in self.hazards:
            if item.hazard == hazard:
                return item.status
        raise Refused(ENVIRONMENT_EVIDENCE_INVALID)

    @property
    def all_controlled(self):
        return all(item.status == CONTROLLED for item in self.hazards)

    def refusals(self):
        """Fixed codes for every hazard that is not ``CONTROLLED``."""
        return tuple(item.refusal for item in self.hazards if item.refusal is not None)

    def require_controlled(self):
        """Raise the first non-``CONTROLLED`` refusal, else return ``True``.

        This is the genuine-launch precondition, not a launch permission:
        even when it returns, ``GENUINE_EXECUTION_DISABLED`` and the JSR gate
        are unchanged.
        """
        for item in self.hazards:
            if item.refusal is not None:
                raise Refused(item.refusal)
        return True

    def report(self):
        """Fixed keys only: statuses and refusal codes, never raw record data."""
        return {
            "environment_id": self.environment_id,
            "hazards": [item.report() for item in self.hazards],
            "all_controlled": self.all_controlled,
            "genuine_launch_refusals": list(self.refusals()),
        }


def hazard_refusal(hazard, status):
    """The fixed refusal code for a hazard at ``status`` (``None`` if controlled)."""
    if hazard not in HAZARDS or status not in STATUSES:
        raise Refused(ENVIRONMENT_EVIDENCE_INVALID)
    if status == CONTROLLED:
        return None
    return "ENVIRONMENT_%s_%s" % (hazard, status)


def _provider_method(provider):
    """The provider's ``evidence_for`` callable, or ``None`` (never raises)."""
    try:
        method = getattr(provider, "evidence_for", None)
    except Exception:
        return None
    return method if callable(method) else None


def _collect(environment_id, hazard, provider):
    """Validated evidence for one hazard, or ``((), fixed-code)``.

    A batch is accepted whole or not at all: one malformed or foreign item
    leaves the hazard ``UNCONTROLLED`` instead of letting the valid items of a
    misbehaving provider promote it.
    """
    method = _provider_method(provider)
    if method is None:
        return (), ENVIRONMENT_PROVIDER_UNAVAILABLE
    try:
        answer = method(environment_id=environment_id, hazard=hazard)
    except Exception:
        return (), ENVIRONMENT_PROVIDER_UNAVAILABLE
    if isinstance(answer, (str, bytes, bytearray)) or not hasattr(answer, "__iter__"):
        return (), ENVIRONMENT_PROVIDER_UNAVAILABLE
    items = []
    try:
        for item in answer:
            if len(items) >= MAX_EVIDENCE_PER_HAZARD:
                return (), ENVIRONMENT_EVIDENCE_INVALID
            items.append(item)
    except Exception:
        return (), ENVIRONMENT_PROVIDER_UNAVAILABLE
    evidence = []
    for item in items:
        if type(item) is not EnvironmentEvidence:
            return (), ENVIRONMENT_EVIDENCE_INVALID
        if item.environment_id != environment_id:
            # Evidence for another environment never promotes this one.
            return (), ENVIRONMENT_EVIDENCE_FOREIGN
        evidence.append(item)
    return tuple(evidence), None


def _status_for(evidence):
    """Honest status from the kinds present, capped by each kind's ceiling."""
    best = UNCONTROLLED
    for item in evidence:
        ceiling = integrity_ceiling(item.kind)
        if ceiling == CONTROLLED:
            return CONTROLLED
        if ceiling == PARTIAL:
            best = PARTIAL
    return best


def _assess_hazard(environment_id, hazard, provider):
    evidence, failure = _collect(environment_id, hazard, provider)
    if failure is not None:
        return HazardAssessment(
            hazard=hazard,
            status=UNCONTROLLED,
            evidence=(),
            refusal=failure,
        )
    status = _status_for(evidence)
    return HazardAssessment(
        hazard=hazard,
        status=status,
        evidence=evidence,
        refusal=hazard_refusal(hazard, status),
    )


def assess(*, environment_id, provider):
    """Assess H4 and H5 for one environment from a trusted provider.

    Returns an :class:`EnvironmentAssessment`. Provider failures fail closed
    into ``UNCONTROLLED`` with a fixed code instead of raising; only an invalid
    environment id raises, because it is the scope every item is checked
    against.
    """
    if type(environment_id) is not str or not is_environment_id(environment_id):
        raise Refused(ENVIRONMENT_ID_INVALID)
    return EnvironmentAssessment(
        environment_id=environment_id,
        hazards=tuple(
            _assess_hazard(environment_id, hazard, provider) for hazard in HAZARDS
        ),
    )
