"""Local-only, unauthenticated observation authorization (Round 38).

This module adds a *separate* authorization path for a developer's local
observation host. It is deliberately weaker than the signed Owner-approval
path in :mod:`refobs.approval`:

- it carries no signature, no nonce store, no key material and no trust
  anchor, so it proves nothing about who approved the run;
- it is bound to one structured record (HEAD sha, API slot/entry, environment,
  Limits, ROM digest, disposable-BRAM digest) instead of a boolean flag, so no
  environment variable, CLI option or ``enabled=True`` argument can turn it on;
- it is one-shot and expiring: one approval authorizes one permit and one run.

The result is labelled ``LOCAL_UNAUTHENTICATED``. It is local observation
evidence only, never ABI evidence and never a third-party attestation.

The permanent reference-JSR gate (``spec/reference_jsr_gate.json``) and the
release gate are untouched: a local run never changes an API's execution state
or release eligibility.
"""
import math
import re
import threading
import time
from dataclasses import dataclass

from . import authority, envelope, permit
from .contract import Limits, Refused

LOCAL_APPROVAL_SCOPE = "LOCAL_OBSERVATION"
AUTHENTICITY_LOCAL = "LOCAL_UNAUTHENTICATED"

_HEAD_SHA = re.compile(r"[0-9a-f]{40}\Z")
_OWNER_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")


def _is_head_sha(value):
    return isinstance(value, str) and _HEAD_SHA.fullmatch(value) is not None


def _is_owner_ref(value):
    """Opaque approval reference token: never a path, empty or whitespace."""
    return isinstance(value, str) and _OWNER_REF.fullmatch(value) is not None


def _is_executor_id(value):
    return isinstance(value, str) and _OWNER_REF.fullmatch(value) is not None


@dataclass(frozen=True)
class LocalObservationRecord:
    """One explicit local authorization record.

    ``approval`` is the existing :class:`~refobs.permit.ObservationApproval`
    (so the ledger, expiry and save-data machinery are reused unchanged),
    ``head_sha`` pins the exact source HEAD, and ``owner_approval_ref`` is an
    opaque reference token to the owner's out-of-band approval -- it must not
    contain a path, a secret or any media identity.
    """

    approval: permit.ObservationApproval
    head_sha: str
    owner_approval_ref: str

    def __post_init__(self):
        if not isinstance(self.approval, permit.ObservationApproval):
            raise Refused("LOCAL_APPROVAL_SCOPE_INVALID")
        # ObservationApproval.scope is fixed to OBSERVATION by the existing
        # signed path, which this module must not change. LOCAL_APPROVAL_SCOPE
        # names this local-only authorization class; it is never written into
        # that field, and any other scope value is refused.
        if self.approval.scope != permit.APPROVAL_SCOPE:
            raise Refused("LOCAL_APPROVAL_SCOPE_INVALID")
        if not _is_head_sha(self.head_sha):
            raise Refused("LOCAL_HEAD_SHA_INVALID")
        if not _is_owner_ref(self.owner_approval_ref):
            raise Refused("LOCAL_OWNER_REF_INVALID")


class LocalObservationAuthority:
    """Authority for one local-only observation, consumed exactly once.

    It implements the same structural entry point the envelope prefers
    (``verify_for``) as :class:`~refobs.approval.SignedApprovalAuthority`, but
    performs no cryptographic verification and makes no trust-anchor claim. It
    is a distinct type and never touches the signed path, the nonce store or
    the Owner key registry.

    ``expected_head_sha`` and ``expected_environment_id`` are pins supplied by
    the host; a record that does not match them is refused at construction.
    ``expected_executor_id`` binds the executor identity for ``verify_for``.
    """

    def __init__(self, *, record, expected_head_sha, expected_environment_id,
                 now, expected_executor_id=None):
        if not isinstance(record, LocalObservationRecord):
            raise ValueError("record must be a LocalObservationRecord")
        if not callable(now):
            raise ValueError("now must be callable")
        if not _is_head_sha(expected_head_sha):
            raise Refused("LOCAL_HEAD_PIN_INVALID")
        if not permit.is_environment_id(expected_environment_id):
            raise Refused("LOCAL_ENVIRONMENT_PIN_INVALID")
        if record.head_sha != expected_head_sha:
            raise Refused("LOCAL_HEAD_MISMATCH")
        if record.approval.environment_id != expected_environment_id:
            raise Refused("LOCAL_ENVIRONMENT_MISMATCH")
        if expected_executor_id is not None and not _is_executor_id(
            expected_executor_id
        ):
            raise Refused("LOCAL_EXECUTOR_INVALID")
        self._record = record
        self._expected_head_sha = expected_head_sha
        self._expected_environment_id = expected_environment_id
        self._expected_executor_id = expected_executor_id
        self._now = now
        self._used = False
        self._lock = threading.Lock()

    @property
    def approval(self):
        return self._record.approval

    @property
    def head_sha(self):
        return self._expected_head_sha

    def verify(self, binding):
        """Binding-only verification (protocol entry point, no run values).

        Returns the stored approval and marks the authority used. A second
        call refuses with ``LOCAL_APPROVAL_ALREADY_USED``.
        """
        return self._guarded(
            binding, limits=None, save_data_protected=None, executor_id=None
        )

    def verify_for(self, binding, *, limits, save_data_protected, executor_id):
        """Verify the actual run values, then consume the authority once.

        Mirrors :meth:`SignedApprovalAuthority.verify_for`: the exact Limits,
        the real save-data condition and the executor identity are checked
        against the record before the one-shot mark, so a widened run can never
        spend the approval.
        """
        if not isinstance(limits, Limits):
            raise Refused("LOCAL_LIMITS_MISMATCH")
        if type(save_data_protected) is not bool:
            raise Refused("LOCAL_SAVE_DATA_MISMATCH")
        if not _is_executor_id(executor_id):
            raise Refused("LOCAL_EXECUTOR_INVALID")
        return self._guarded(
            binding,
            limits=limits,
            save_data_protected=save_data_protected,
            executor_id=executor_id,
        )

    def _guarded(self, binding, *, limits, save_data_protected, executor_id):
        if self._used:
            raise Refused("LOCAL_APPROVAL_ALREADY_USED")
        try:
            self._verify(
                binding,
                limits=limits,
                save_data_protected=save_data_protected,
                executor_id=executor_id,
            )
        except Refused:
            raise
        except Exception:
            # Never leak a traceback, exception text or a partial decision.
            raise Refused("LOCAL_VERIFICATION_FAILED") from None
        with self._lock:
            if self._used:
                raise Refused("LOCAL_APPROVAL_ALREADY_USED")
            self._used = True
        return self._record.approval

    def _verify(self, binding, *, limits, save_data_protected, executor_id):
        if not isinstance(binding, authority.ExecutionBinding):
            raise Refused("BINDING_MALFORMED")
        approval = self._record.approval
        if binding.slot != approval.slot:
            raise Refused("LOCAL_SLOT_MISMATCH")
        if binding.entry != approval.entry:
            raise Refused("LOCAL_ENTRY_MISMATCH")
        if binding.run_id != approval.run_id:
            raise Refused("LOCAL_RUN_MISMATCH")
        if binding.rom_sha256 != approval.rom_sha256:
            raise Refused("LOCAL_ROM_MISMATCH")
        if binding.bram_image_sha256 != approval.bram_image_sha256:
            raise Refused("LOCAL_BRAM_MISMATCH")
        if binding.environment_id != approval.environment_id:
            raise Refused("LOCAL_ENVIRONMENT_MISMATCH")
        if limits is not None:
            if limits != approval.limits:
                raise Refused("LOCAL_LIMITS_MISMATCH")
            if approval.save_data_protected is not True:
                raise Refused("LOCAL_SAVE_DATA_UNPROTECTED")
            if save_data_protected is not True:
                raise Refused("LOCAL_SAVE_DATA_MISMATCH")
            if self._expected_executor_id is None:
                raise Refused("LOCAL_EXECUTOR_UNBOUND")
            if executor_id != self._expected_executor_id:
                raise Refused("LOCAL_EXECUTOR_MISMATCH")
        now = self._now()
        if type(now) not in (int, float) or not math.isfinite(now):
            raise Refused("LOCAL_VERIFICATION_FAILED")
        not_after = approval.not_after
        if type(not_after) not in (int, float) or not math.isfinite(not_after):
            raise Refused("LOCAL_APPROVAL_NOT_AFTER_INVALID")
        if now >= not_after:
            raise Refused("LOCAL_APPROVAL_EXPIRED")


@dataclass(frozen=True)
class LocalObservationOutcome:
    """Fail-closed result of one local run, explicitly unauthenticated.

    ``authenticity`` is always ``LOCAL_UNAUTHENTICATED`` and ``head_sha`` is the
    pinned HEAD. Neither is added to the sanitized ``report``: its fixed key set
    stays exactly :data:`~refobs.sanitize.REPORT_KEYS`.
    """

    abort: str | None
    report: dict
    authenticity: str
    head_sha: str

    def __post_init__(self):
        if self.authenticity != AUTHENTICITY_LOCAL:
            raise ValueError("authenticity is fixed to LOCAL_UNAUTHENTICATED")
        if not _is_head_sha(self.head_sha):
            raise ValueError("head_sha must be a pinned 40-hex HEAD")


class LocalObservationEnvelope(envelope.ExecutionEnvelope):
    """Host-model envelope for one local-only observation.

    It reuses the base envelope unchanged (permit ledger, entry preflight, MMIO
    guard, BRAM isolation, instruction meter, hard deadline and sanitizer) and
    only pins the local authority/policy pair and labels the outcome. No
    executor marker or classification is added: the local host-model executor
    is the existing SYNTHETIC kind, and a GENUINE-kind executor is still
    refused by the base path with ``GENUINE_EXECUTION_DISABLED``.
    """

    def __init__(self, *, authority, policy, isolation, permit_binding, consume,
                 clock=time.monotonic):
        if not isinstance(authority, LocalObservationAuthority):
            raise ValueError("authority must be a LocalObservationAuthority")
        if getattr(policy, "_approval", None) is not authority.approval:
            raise ValueError("policy approval must be the authority's approval")
        super().__init__(
            policy=policy,
            authority=authority,
            isolation=isolation,
            permit_binding=permit_binding,
            consume=consume,
            clock=clock,
        )

    def run(self, *, binding, limits, state, executor):
        outcome = super().run(
            binding=binding, limits=limits, state=state, executor=executor
        )
        return LocalObservationOutcome(
            abort=outcome.abort,
            report=outcome.report,
            authenticity=AUTHENTICITY_LOCAL,
            head_sha=self._authority.head_sha,
        )
