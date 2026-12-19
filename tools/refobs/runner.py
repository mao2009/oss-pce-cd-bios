"""Fail-closed orchestration of one bounded reference observation (Issue #173/#1016).

The runner orders: authorize -> consume exactly once -> entry preflight ->
executor -> post-checks -> finish -> sanitize. Every refusal, exception or
timeout aborts with a fixed code and is reported through the sanitizer.
"""
import time
from dataclasses import dataclass, replace

from . import mmio, preflight
from .budget import Budget
from .contract import EntryState, Limits, Observation, Permit, Refused
from .sanitize import sanitize


@dataclass(frozen=True)
class RunOutcome:
    """Fail-closed result of one attempt. ``returned`` is only correlation."""

    abort: str | None
    returned: bool
    return_proven: bool
    report: dict


class SafetyPolicy:
    """Runtime :class:`~refobs.contract.Policy` composed from the safety modules."""

    def __init__(self, ledger, *, allowlist=mmio.DEFAULT_ALLOWLIST,
                 budget_factory=Budget, clock=time.monotonic):
        self._ledger = ledger
        self._allowlist = allowlist
        self._budget_factory = budget_factory
        self._clock = clock
        self._permit = None
        self._budget = None

    @property
    def budget(self):
        return self._budget

    def authorize(self, *, slot, entry, run_id, rom_sha256, bram_image_sha256, limits):
        permit = self._ledger.issue(
            slot=slot,
            entry=entry,
            run_id=run_id,
            rom_sha256=rom_sha256,
            bram_image_sha256=bram_image_sha256,
            limits=limits,
            save_data_protected=True,
            not_after=self._clock() + 60.0,
        )
        self._permit = permit
        self._budget = self._budget_factory(permit.limits, clock=self._clock)
        self._budget.start()
        self._budget.charge_call()
        return permit

    def check_entry(self, state):
        if self._permit is None:
            raise Refused("PERMIT_NOT_ISSUED")
        preflight.check_entry(state, self._permit)

    def check_mmio_write(self, addr, width):
        mmio.check_mmio_write(addr, width, self._allowlist)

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

    def run(self, *, slot, entry, run_id, rom_sha256, bram_image_sha256, limits, state):
        """Attempt one observation. The permit is consumed at most once."""
        abort = None
        observation = None
        isolation_started = False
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
            self._consume(permit)
            self._policy.check_entry(state)
            if self._isolation is not None:
                self._isolation.begin()
                isolation_started = True
            started = self._clock()
            observation = self._executor(state, permit.limits)
            elapsed = self._clock() - started
            if elapsed > permit.limits.max_seconds:
                raise Refused("BUDGET_TIME")
            if not isinstance(observation, Observation):
                observation = None
                raise Refused("OBSERVATION_MALFORMED")
            self._policy.charge(observation.instructions)
        except Refused as exc:
            abort = exc.code
        except TimeoutError:
            abort = "EXECUTOR_TIMEOUT"
        except Exception:
            abort = "EXECUTOR_EXCEPTION"
        finally:
            if isolation_started:
                try:
                    report = self._isolation.verify_after()
                except Refused as exc:
                    abort = abort or exc.code
                except Exception:
                    abort = abort or "BRAM_CHECK_EXCEPTION"
                else:
                    if not report.original_unchanged:
                        abort = abort or "BRAM_ORIGINAL_CHANGED"
                    if not report.image_unchanged:
                        abort = abort or "BRAM_CHANGED"

        if observation is not None and observation.abort is not None:
            abort = abort or observation.abort

        returned, return_proven, abort = self._classify_return(observation, abort)

        finished = observation
        if finished is None:
            finished = self._aborted_observation(state, abort)
        elif abort is not None:
            # The sanitized report is the published artifact: it must carry the
            # same fail-closed return judgement as RunOutcome, never the raw
            # observation's pre-abort claims.
            finished = replace(
                finished, abort=abort, returned=returned, return_proven=return_proven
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

        report = sanitize(finished, abort=abort)
        return RunOutcome(
            abort=abort,
            returned=returned and abort is None,
            return_proven=return_proven and abort is None,
            report=report,
        )
