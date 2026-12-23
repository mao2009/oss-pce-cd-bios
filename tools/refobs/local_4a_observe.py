"""Local $4A observation harness skeleton (Issue #84).

Preparation only. This module composes the existing ``observation_plan`` API
into one local attempt record -- the frozen $4A plan, the run binding, the
unsigned approval draft and the sanitized artifact -- and then refuses.

There is no genuine $4A executor adapter, so :func:`observe` always aborts with
``GENUINE_EXECUTION_DISABLED`` before any executor call. The executor argument
is never invoked, classified or bound. Nothing here is a permit: this module
never writes ``spec/reference_observation_permits.json``, never changes a gate,
and makes no $4A ABI claim. The $4A input contract stays a ``HYPOTHESIS`` and
the genuine-ABI count stays 0/81.
"""
from dataclasses import dataclass

from . import observation_plan
from .authority import ExecutionBinding
from .contract import EntryState, Limits, Observation, Refused

#: The fixed refusal every local attempt ends with until a genuine $4A executor
#: adapter exists and the Owner has ruled on the enablement conditions.
ABORT_GENUINE_DISABLED = "GENUINE_EXECUTION_DISABLED"


@dataclass(frozen=True)
class LocalPreparation:
    """Everything a future run would need, prepared but not authorized.

    ``approval_draft`` is the plan's canonical unsigned approval payload: it is
    a draft, not a permit and not a signature. ``artifact`` is the sanitized,
    fixed-key reduction of the not-executed attempt. ``abort`` is always
    ``GENUINE_EXECUTION_DISABLED`` today.
    """

    plan: observation_plan.ObservationPlan
    binding: ExecutionBinding
    approval_draft: dict
    artifact: dict
    abort: str = ABORT_GENUINE_DISABLED


def _not_executed_observation(entry_state):
    """The sanitized record of an attempt that was refused before execution."""
    return Observation(
        entry=entry_state,
        exit=None,
        instructions=0,
        mmio_writes=(),
        ram_delta={},
        bram_delta={},
        returned=False,
        return_proven=False,
        abort=ABORT_GENUINE_DISABLED,
    )


def _binding_from_draft(plan):
    """Build the run binding from the plan's own unsigned approval draft."""
    draft = plan.approval_draft
    return ExecutionBinding(
        slot=draft["slot"],
        entry=draft["entry"],
        run_id=draft["run_id"],
        rom_sha256=draft["rom_sha256"],
        bram_image_sha256=draft["bram_image_sha256"],
        environment_id=draft["environment_id"],
    )


def prepare_local_observation(*, entry_state, limits, approval, preparation):
    """Build the $4A plan, binding, unsigned draft and sanitized artifact.

    ``entry_state`` must pass the runtime's ordered entry preflight, ``limits``
    must fit the documented ceilings and ``approval`` is an unsigned
    :class:`~refobs.approval.ApprovalRecord`. Nothing is executed and no permit
    is issued or consumed.
    """
    if not isinstance(entry_state, EntryState):
        raise Refused("ENTRY_STATE_MALFORMED")
    if not isinstance(limits, Limits):
        raise Refused("PLAN_LIMITS_INVALID")
    plan = observation_plan.build_plan(
        entry_state=entry_state,
        limits=limits,
        approval=approval,
        preparation=preparation,
    )
    return LocalPreparation(
        plan=plan,
        binding=_binding_from_draft(plan),
        approval_draft=plan.approval_draft,
        artifact=observation_plan.observation_artifact(
            _not_executed_observation(entry_state)
        ),
    )


def observe(executor, *, entry_state, limits, approval, preparation):
    """Prepare one local attempt and abort before the executor is called.

    ``executor`` is accepted only so a caller can pass the callable it would
    use after the Owner ruling. It is never called, and its attributes are not
    read: the refusal does not depend on what the callable claims to be. The
    function always raises ``Refused("GENUINE_EXECUTION_DISABLED")``.
    """
    prepare_local_observation(
        entry_state=entry_state,
        limits=limits,
        approval=approval,
        preparation=preparation,
    )
    raise Refused(ABORT_GENUINE_DISABLED)
