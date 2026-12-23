"""Fail-closed orchestration of one bounded reference observation (Issue #173/#1016).

The runner orders: authorize (from an explicit approval) -> re-verify permit
bindings -> consume exactly once -> entry preflight -> genuine-executor
preconditions -> executor -> post-checks -> finish -> sanitize. Every refusal,
exception or timeout aborts with a fixed code and is reported through the
sanitizer.

A genuine executor is never inferred: it must carry the runtime's explicit,
non-guessable marker and be wired to the runtime-provided charge hook and MMIO
guard by identity. Unmarked executors fail closed.

Genuine execution is structurally disabled: after every precondition passes,
the run is refused with ``GENUINE_EXECUTION_DISABLED`` before the callable is
invoked. An approval or permit never authorizes genuine execution; the trust
boundary for enabling it is deferred to Issue #173.
"""
import time
from dataclasses import dataclass, replace

from . import mmio, preflight
from .budget import Budget
from .contract import EntryState, Limits, Observation, Permit, Refused
from .hardstop import HardDeadline, HardStopTimeout
from .executors import (
    GENUINE,
    GENUINE_EXECUTOR,
    NATIVE,
    SYNTHETIC_EXECUTOR,
    UNKNOWN,
    classify_executor,
)
from .isolation import BramIsolation
from .native_executor import (
    NativeObservationExecutor,
    recheck_native_observation,
    require_native_executor_identity,
)
from .permit import is_sha256
from .sanitize import sanitize, sanitize_code


def _validated_isolation_flags(report):
    """Validate ``verify_after``'s result and return its flags once.

    A ``None`` return or a non-bool flag becomes ``None`` (a fixed malformed
    abort). The caller invokes this inside its exception boundary, so a raising
    property is classified as an exception abort, not as a malformed shape.
    """
    if report is None or isinstance(report, (bool, str, bytes, int, float)):
        return None
    original = getattr(report, "original_unchanged", None)
    image = getattr(report, "image_unchanged", None)
    if not isinstance(original, bool) or not isinstance(image, bool):
        return None
    return original, image


@dataclass(frozen=True)
class RunOutcome:
    """Fail-closed result of one attempt. ``returned`` is only correlation."""

    abort: str | None
    returned: bool
    return_proven: bool
    report: dict


class SyntheticExecutor:
    """Explicitly marked test double. Never ABI evidence."""

    _refobs_executor_kind = SYNTHETIC_EXECUTOR

    def __init__(self, call):
        if not callable(call):
            raise ValueError("call must be callable")
        self._call = call

    def __call__(self, state, limits):
        return self._call(state, limits)


class GenuineExecutor:
    """Explicitly marked genuine executor wired to the runtime hooks.

    ``charge_hook`` and ``mmio_guard`` must be the exact objects provided by the
    :class:`SafetyPolicy`; the runner verifies identity before the call.

    ``__call__`` speaks the same mediated/child shape as the host-model and
    native paths, ``(machine, charge, state, limits)``, and forwards the
    optional ``permit``/``deadline`` keywords unchanged. The wrapped callable
    has exactly that contract: it receives the mediated memory surface (or
    ``None`` when the caller has none), the runtime charge hook, the entry state
    and the effective limits, plus ``permit`` and ``deadline`` (both ``None``
    when the caller does not supply them). Carrying the shape is wiring only:
    every call path still refuses a genuine executor with
    ``GENUINE_EXECUTION_DISABLED`` before this method runs.
    """

    _refobs_executor_kind = GENUINE_EXECUTOR

    def __init__(self, call, *, charge_hook, mmio_guard):
        if not callable(call):
            raise ValueError("call must be callable")
        self._call = call
        self.charge_hook = charge_hook
        self.mmio_guard = mmio_guard

    def __call__(self, machine, charge, state, limits, *, permit=None,
                 deadline=None):
        return self._call(
            machine, charge, state, limits, permit=permit, deadline=deadline
        )


class ChargeHook:
    """Runtime in-flight budget hook handed to a genuine executor.

    Genuine execution is currently refused, so the runner never invokes it; the
    hook remains the identity-checked object a genuine executor must carry.
    """

    def __init__(self, policy):
        self._policy = policy

    def __call__(self, instructions=1):
        self._policy.charge(instructions)


class SafetyPolicy:
    """Runtime :class:`~refobs.contract.Policy` composed from the safety modules.

    ``approval`` is an explicit input. Without one, ``authorize`` refuses before
    any permit exists; the policy never self-issues a permit.
    """

    def __init__(self, ledger, approval=None, *, allowlist=mmio.DEFAULT_ALLOWLIST,
                 budget_factory=Budget, clock=time.monotonic):
        self._ledger = ledger
        self._approval = approval
        self._allowlist = allowlist
        self._budget_factory = budget_factory
        self._clock = clock
        self._permit = None
        self._budget = None
        self._mmio_guard = mmio.MmioGuard(allowlist)
        self._charge_hook = ChargeHook(self)

    @property
    def budget(self):
        return self._budget

    @property
    def charge_hook(self):
        return self._charge_hook

    @property
    def mmio_guard(self):
        return self._mmio_guard

    def authorize(self, *, slot, entry, run_id, rom_sha256, bram_image_sha256, limits):
        if self._approval is None:
            raise Refused("APPROVAL_REQUIRED")
        permit = self._ledger.issue(
            slot=slot,
            entry=entry,
            run_id=run_id,
            rom_sha256=rom_sha256,
            bram_image_sha256=bram_image_sha256,
            limits=limits,
            approval=self._approval,
        )
        self._permit = permit
        self._budget = self._budget_factory(permit.limits, clock=self._clock)
        self._budget.start()
        self._budget.charge_call()
        # Per-run MMIO records: writes from an earlier run must never satisfy
        # this run's checks.
        self._mmio_guard.reset()
        return permit

    def check_entry(self, state):
        if self._permit is None:
            raise Refused("PERMIT_NOT_ISSUED")
        preflight.check_entry(state, self._permit)

    def check_mmio_write(self, addr, width):
        self._mmio_guard.before_write(addr, width)

    def charge(self, instructions=1):
        if self._budget is None:
            raise Refused("BUDGET_NOT_STARTED")
        self._budget.charge(instructions)

    def finish(self, observation):
        if not isinstance(observation, Observation):
            raise Refused("OBSERVATION_MALFORMED")
        return observation


class ReferenceRunner:
    """Runs one attempt against a policy and an executor; never executes a callee itself."""

    def __init__(self, policy, executor, *, consume, isolation=None, clock=time.monotonic):
        if not callable(consume):
            raise ValueError("consume must be callable")
        if not callable(executor):
            raise ValueError("executor must be callable")
        self._policy = policy
        self._executor = executor
        self._consume = consume
        self._isolation = isolation
        self._clock = clock

    @staticmethod
    def _aborted_observation(state, abort):
        if not isinstance(state, EntryState):
            return None
        return Observation(
            entry=state,
            exit=None,
            instructions=0,
            mmio_writes=(),
            ram_delta={},
            bram_delta={},
            returned=False,
            return_proven=False,
            abort=abort,
        )

    @staticmethod
    def _classify_return(observation, abort):
        """Separate RETURN correlation from an executed-RTS proof."""
        returned = bool(observation is not None and observation.returned)
        return_proven = bool(observation is not None and observation.return_proven)
        if return_proven and not returned:
            abort = abort or "RETURN_PROVEN_WITHOUT_RETURN"
            return_proven = False
        if return_proven and observation.exit is None:
            abort = abort or "RETURN_PROVEN_WITHOUT_EXIT"
            return_proven = False
        if returned and observation.exit is None:
            abort = abort or "RETURN_WITHOUT_EXIT"
            returned = False
        if abort is not None:
            # Fail closed: no return claim survives an abort.
            returned = False
            return_proven = False
        return returned, return_proven, abort

    def _executor_kind(self):
        kind = classify_executor(self._executor)
        if kind == UNKNOWN:
            raise Refused("EXECUTOR_UNMARKED")
        return kind

    def _check_permit_bindings(self, permit, *, slot, entry, run_id, rom_sha256,
                               bram_image_sha256, limits):
        if permit.slot != slot:
            raise Refused("PERMIT_SLOT_MISMATCH")
        if permit.entry != entry:
            raise Refused("PERMIT_ENTRY_MISMATCH")
        if permit.run_id != run_id:
            raise Refused("PERMIT_RUN_MISMATCH")
        if permit.rom_sha256 != rom_sha256:
            raise Refused("PERMIT_ROM_SHA256_MISMATCH")
        if permit.bram_image_sha256 != bram_image_sha256:
            raise Refused("PERMIT_BRAM_SHA256_MISMATCH")
        if permit.limits != limits:
            raise Refused("PERMIT_LIMITS_MISMATCH")
        if self._clock() >= permit.not_after:
            raise Refused("PERMIT_EXPIRED")

    def _check_save_data(self, permit):
        if permit.save_data_protected is not True:
            raise Refused("BRAM_SAVE_DATA_UNPROTECTED")

    def _check_isolation_guard(self):
        if self._isolation is None or not isinstance(self._isolation, BramIsolation):
            raise Refused("BRAM_ISOLATION_MISSING")

    def _check_pinned_digests(self, permit):
        expected_original = getattr(self._isolation, "expected_original_sha256", None)
        expected_image = getattr(self._isolation, "expected_image_sha256", None)
        if not is_sha256(expected_original) or not is_sha256(expected_image):
            raise Refused("BRAM_ISOLATION_UNPINNED")
        if expected_image != permit.bram_image_sha256:
            raise Refused("BRAM_ISOLATION_MISMATCH")

    def _require_bram_preconditions(self, permit):
        """The pinned disposable-BRAM contract shared by native and genuine.

        It runs before ``begin()``: save-data protection, a real
        ``BramIsolation``, both pinned digests and the image digest matching
        the permit. A run that cannot meet it never starts. The checks are
        separate so each one can be removed independently in a mutation test.
        """
        self._check_save_data(permit)
        self._check_isolation_guard()
        self._check_pinned_digests(permit)

    def _require_genuine_preconditions(self, permit):
        policy_hook = getattr(self._policy, "charge_hook", None)
        hook = getattr(self._executor, "charge_hook", None)
        if policy_hook is None or hook is not policy_hook:
            raise Refused("BUDGET_HOOK_MISSING")
        policy_guard = getattr(self._policy, "mmio_guard", None)
        guard = getattr(self._executor, "mmio_guard", None)
        if policy_guard is None or guard is not policy_guard:
            raise Refused("MMIO_GUARD_MISSING")
        self._require_bram_preconditions(permit)

    @staticmethod
    def _check_observation_shape(observation):
        """Refuse an Observation whose fields would make reporting unsafe."""
        if type(observation.instructions) is not int or observation.instructions < 0:
            raise Refused("OBSERVATION_MALFORMED")
        for value in (
            observation.mmio_writes,
            observation.ram_delta,
            observation.bram_delta,
        ):
            try:
                len(value)
            except Exception:
                raise Refused("OBSERVATION_MALFORMED") from None

    @staticmethod
    def _check_observation_identity(observation, permit):
        if not isinstance(observation.entry, EntryState):
            raise Refused("OBSERVATION_MALFORMED")
        if observation.entry.slot != permit.slot or observation.entry.entry != permit.entry:
            raise Refused("OBSERVATION_ENTRY_MISMATCH")
        if observation.exit is not None:
            if (observation.exit.slot != permit.slot
                    or observation.exit.entry != permit.entry):
                raise Refused("OBSERVATION_EXIT_MISMATCH")
            if not observation.exit.p & preflight.IRQ_MASK_BIT:
                raise Refused("IRQ_UNMASKED_AFTER_RUN")

    def run(self, *, slot, entry, run_id, rom_sha256, bram_image_sha256, limits, state):
        """Attempt one observation. The permit is consumed at most once."""
        abort = None
        observation = None
        isolation_started = False
        returned = False
        return_proven = False
        try:
            permit = self._policy.authorize(
                slot=slot,
                entry=entry,
                run_id=run_id,
                rom_sha256=rom_sha256,
                bram_image_sha256=bram_image_sha256,
                limits=limits,
            )
            if not isinstance(permit, Permit):
                raise Refused("PERMIT_MALFORMED")
            self._check_permit_bindings(
                permit,
                slot=slot,
                entry=entry,
                run_id=run_id,
                rom_sha256=rom_sha256,
                bram_image_sha256=bram_image_sha256,
                limits=limits,
            )
            self._consume(permit)
            self._policy.check_entry(state)
            kind = self._executor_kind()
            if kind == NATIVE:
                if not isinstance(self._executor, NativeObservationExecutor):
                    raise Refused("EXECUTOR_UNMARKED")
                require_native_executor_identity(self._executor)
            if kind == GENUINE:
                # Every precondition keeps its specific refusal, but a satisfied
                # precondition set never authorizes execution: there is no flag,
                # approval or executor attribute that can reach the callable.
                self._require_genuine_preconditions(permit)
                self._isolation.begin()
                isolation_started = True
                raise Refused("GENUINE_EXECUTION_DISABLED")
            elif kind == NATIVE:
                # Same pre-launch BRAM contract as the envelope and the genuine
                # path: the post-run verification below is not the first check.
                self._require_bram_preconditions(permit)
                self._isolation.begin()
                isolation_started = True
            elif self._isolation is not None:
                self._isolation.begin()
                isolation_started = True
            started = self._clock()
            if kind == NATIVE:
                # A parent-owned deadline, not a post-hoc elapsed check: the
                # child wait is clamped to the remaining approved time and the
                # process group is killed and reaped on expiry.
                probe_deadline = time.monotonic() + permit.limits.max_seconds
                deadline = HardDeadline(permit.limits.max_seconds, clock=self._clock)
                with deadline:
                    observation = self._executor(
                        None, self._policy.charge, state, permit.limits,
                        permit=permit, deadline=probe_deadline,
                    )
                if deadline.exceeded or time.monotonic() > probe_deadline:
                    raise HardStopTimeout("hard deadline exceeded")
            else:
                observation = self._executor(state, permit.limits)
            elapsed = self._clock() - started
            if elapsed > permit.limits.max_seconds:
                raise Refused("BUDGET_TIME")
            if not isinstance(observation, Observation):
                observation = None
                raise Refused("OBSERVATION_MALFORMED")
            self._check_observation_shape(observation)
            self._check_observation_identity(observation, permit)
            if kind == NATIVE:
                budget = getattr(self._policy, "budget", None)
                recheck_native_observation(
                    observation,
                    permit=permit,
                    policy=self._policy,
                    charged_total=None if budget is None else budget.instructions,
                )
            else:
                self._policy.charge(observation.instructions)
        except Refused as exc:
            abort = exc.code
        except HardStopTimeout:
            abort = "EXECUTOR_TIMEOUT"
        except TimeoutError:
            abort = "EXECUTOR_TIMEOUT"
        except Exception:
            abort = "EXECUTOR_EXCEPTION"
        finally:
            if isolation_started:
                try:
                    report = self._isolation.verify_after()
                    # Attribute access stays inside this boundary, so the
                    # taxonomy matches the envelope: a raising report is an
                    # exception abort, a wrong shape is a malformed abort.
                    flags = _validated_isolation_flags(report)
                except Refused as exc:
                    abort = abort or exc.code
                except Exception:
                    abort = abort or "BRAM_CHECK_EXCEPTION"
                else:
                    if flags is None:
                        abort = abort or "BRAM_CHECK_MALFORMED"
                    else:
                        original_unchanged, image_unchanged = flags
                        if not original_unchanged:
                            abort = abort or "BRAM_ORIGINAL_CHANGED"
                        if not image_unchanged:
                            abort = abort or "BRAM_CHANGED"

        if observation is not None and observation.abort is not None:
            abort = abort or observation.abort

        finished = observation
        if finished is None:
            finished = self._aborted_observation(state, abort)
        elif abort is not None:
            # The sanitized report is the published artifact: it must carry the
            # same fail-closed return judgement as RunOutcome, never the raw
            # observation's pre-abort claims.
            finished = replace(
                finished, abort=abort, returned=False, return_proven=False
            )
        if finished is not None:
            try:
                finished = self._policy.finish(finished)
                if not isinstance(finished, Observation):
                    raise Refused("OBSERVATION_MALFORMED")
            except Refused as exc:
                abort = abort or exc.code
                finished = self._aborted_observation(state, abort)
            except Exception:
                abort = abort or "FINISH_EXCEPTION"
                finished = self._aborted_observation(state, abort)

        # Outcome and report are both derived from the final observation, so a
        # policy that flips a claim in finish() cannot desynchronize them.
        returned, return_proven, abort = self._classify_return(finished, abort)
        if finished is not None:
            finished = replace(
                finished,
                abort=abort,
                returned=returned,
                return_proven=return_proven,
            )

        report = sanitize(finished, abort=abort)
        return RunOutcome(
            abort=sanitize_code(abort),
            returned=returned,
            return_proven=return_proven,
            report=report,
        )
