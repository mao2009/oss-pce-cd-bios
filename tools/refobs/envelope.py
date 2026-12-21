"""Host-model execution envelope for one bounded observation (Issue #173/#1289).

The envelope is the one place where the safety primitives are composed in
order: approval authority, permit authorization, permit/binding/isolation
cross-check, one-time consume, entry preflight, BRAM isolation, a mediated
machine with an in-flight instruction meter under a hard deadline, post-run
cross-checks, isolation re-check and sanitized reporting. Every refusal,
exception or timeout becomes a fixed abort code; return claims never survive an
abort and no raw value is ever reported.

This is a host model only. The executor runs against ``MediatedMachine`` -- a
private work-RAM bytearray plus a record-only MMIO window -- under
``InstructionMeter``; nothing here executes a reference callee. Genuine
execution stays disabled: ``runner.ReferenceRunner`` still refuses with
``GENUINE_EXECUTION_DISABLED`` until Issue #173's enablement conditions are met
and the Owner approves.
"""
import os
import time
from dataclasses import dataclass, replace

from . import preflight
from .contract import EntryState, Observation, Permit, Refused
from .executors import GENUINE, NATIVE, UNKNOWN, classify_executor, executor_identity
from .permit import is_sha256
from .hardstop import HardDeadline, HardStopTimeout
from .mediated import InstructionMeter, MediatedMachine
from .native_executor import (
    NativeObservationExecutor,
    recheck_native_observation,
    require_native_executor_identity,
)
from .sanitize import sanitize

ABORT_TIMEOUT = "EXECUTOR_TIMEOUT"
ABORT_EXCEPTION = "EXECUTOR_EXCEPTION"


def _validated_isolation_flags(report):
    """Validate ``verify_after``'s result and return the flags once.

    Attribute access on an untrusted return value stays inside the caller's
    exception boundary. The validated values are returned so the decision never
    re-reads an attribute that could change between validation and use; a
    malformed report returns ``None`` and aborts.
    """
    if report is None or isinstance(report, (bool, str, bytes, int, float)):
        return None
    original = getattr(report, "original_unchanged", None)
    image = getattr(report, "image_unchanged", None)
    if not isinstance(original, bool) or not isinstance(image, bool):
        return None
    return original, image


def _save_data_protected(isolation):
    """The run's real save-data condition, derived from BRAM isolation.

    Save data is protected only when the run works on a disposable copy that is
    a different path from the original and the original image digest is pinned.
    This is a structural property of the configured guard, not a value copied
    from an approval or a constructor argument. Any missing or raising attribute
    is unprotected (``False``).
    """
    try:
        original = os.fspath(getattr(isolation, "original_path"))
        working = os.fspath(getattr(isolation, "working_path"))
        expected_original = getattr(isolation, "expected_original_sha256")
    except Exception:
        return False
    if os.path.realpath(original) == os.path.realpath(working):
        return False
    return is_sha256(expected_original)


def _classify_return(observation, abort):
    """Fail-closed return classification, matching ``ReferenceRunner``.

    A claimed RETURN or executed-RTS proof that lacks its exit record is not a
    valid claim: it becomes an abort and every return claim is cleared.
    """
    returned = bool(observation.returned)
    return_proven = bool(observation.return_proven)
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


@dataclass(frozen=True)
class EnvelopeOutcome:
    """Fail-closed result of one envelope run.

    ``abort`` is exactly the sanitized abort code of ``report`` (or ``None``
    when the run finished without an abort), so the two can never disagree.
    """

    abort: str | None
    report: dict


class ExecutionEnvelope:
    """Composes the host-model safety primitives into one execution path.

    ``authority`` is the only approval source; the default
    :class:`~refobs.authority.UnconfiguredAuthority` refuses every run. A
    successful ``authority.verify`` never authorizes execution by itself: the
    permit, its binding and the BRAM isolation pins are still checked, and the
    permit is consumed exactly once.
    """

    def __init__(self, *, policy, authority, isolation, permit_binding, consume,
                 clock=time.monotonic, process_isolation=None):
        for name in ("authorize", "check_entry", "check_mmio_write", "charge", "finish"):
            if not callable(getattr(policy, name, None)):
                raise ValueError("policy must provide %s" % name)
        if not callable(getattr(authority, "verify", None)):
            raise ValueError("authority must provide verify")
        if not callable(getattr(permit_binding, "check", None)):
            raise ValueError("permit_binding must provide check")
        if not callable(consume):
            raise ValueError("consume must be callable")
        if not callable(clock):
            raise ValueError("clock must be callable")
        if process_isolation is not None and not callable(
            getattr(process_isolation, "run", None)
        ):
            raise ValueError("process_isolation must provide run")
        self._policy = policy
        self._authority = authority
        self._isolation = isolation
        self._permit_binding = permit_binding
        self._consume = consume
        self._clock = clock
        self._process_isolation = process_isolation

    def _require_isolation(self, isolation):
        begin = getattr(isolation, "begin", None)
        verify_after = getattr(isolation, "verify_after", None)
        if not callable(begin) or not callable(verify_after):
            raise Refused("BRAM_ISOLATION_MISSING")
        return begin

    def _check_observation(self, observation, permit, machine, meter):
        """Post-run cross-checks between the report, the machine and the budget."""
        if not isinstance(observation, Observation):
            raise Refused("OBSERVATION_MALFORMED")
        if not isinstance(observation.entry, EntryState):
            raise Refused("OBSERVATION_MALFORMED")
        if observation.entry.slot != permit.slot or observation.entry.entry != permit.entry:
            raise Refused("OBSERVATION_ENTRY_MISMATCH")
        if observation.exit is not None:
            if not isinstance(observation.exit, EntryState):
                raise Refused("OBSERVATION_MALFORMED")
            if (observation.exit.slot != permit.slot
                    or observation.exit.entry != permit.entry):
                raise Refused("OBSERVATION_EXIT_MISMATCH")
            if not observation.exit.p & preflight.IRQ_MASK_BIT:
                raise Refused("IRQ_UNMASKED_AFTER_RUN")
        try:
            # A sized sequence only: a generator or a non-iterable is a malformed
            # observation, not an executor exception.
            len(observation.mmio_writes)
            reported_mmio = tuple(observation.mmio_writes)
        except Exception:
            raise Refused("OBSERVATION_MALFORMED") from None
        if reported_mmio != machine.mmio_writes:
            raise Refused("MMIO_WRITES_MISMATCH")
        # The meter, never the executor's self-report, is the instruction
        # authority for the lines it observed. A lost trace means lines may
        # have run unbilled, so the cap cannot be trusted even if the reported
        # count looks small. (A settrace reference saved before the run is a
        # documented meter limitation; the process boundary is the real
        # defense.)
        if meter.trace_lost:
            raise Refused("INSTRUCTION_TRACE_LOST")
        budget = getattr(self._policy, "budget", None)
        if budget is None:
            raise Refused("INSTRUCTION_CHARGE_MISSING")
        charged_total = budget.instructions
        if meter.charged > 0 and charged_total == 0:
            raise Refused("INSTRUCTION_CHARGE_MISSING")
        if meter.charged != charged_total:
            raise Refused("INSTRUCTION_CHARGE_MISMATCH")
        if meter.charged > permit.limits.max_instructions:
            raise Refused("INSTRUCTION_LIMIT_EXCEEDED")
        if type(observation.instructions) is not int or observation.instructions < 0:
            raise Refused("OBSERVATION_MALFORMED")
        if observation.instructions > meter.charged:
            raise Refused("INSTRUCTION_COUNT_MISMATCH")
        return replace(observation, instructions=meter.charged)

    def run(self, *, binding, limits, state, executor):
        """Attempt one enveloped observation; the permit is consumed at most once.

        Abort precedence is fixed. An independent BRAM integrity violation
        (changed original/image or a BRAM verification refusal) wins over
        executor codes. Otherwise an exceeded hard deadline wins over any
        executor-derived refusal or exception, so a later executor exception
        can never erase the timeout.
        """
        abort = None
        observation = None
        machine = None
        meter = None
        deadline = None
        isolation_started = False
        # Pin the guard once: the save-data answer, the permit cross-check, the
        # begin/verify pair and the process-isolation handoff all see the same
        # object even if an attribute is swapped concurrently.
        isolation = self._isolation
        try:
            # 1. The authority is the only approval source, and it decides first.
            # When it supports the structural entry point, it receives the real
            # run values -- the same ``limits`` used below, the derived save-data
            # condition and the executor's identity -- so the signed record is
            # checked against this run before the nonce is consumed.
            verify_for = getattr(self._authority, "verify_for", None)
            if callable(verify_for):
                executor_id = executor_identity(executor)
                if executor_id is None:
                    raise Refused("EXECUTOR_IDENTITY_MISSING")
                verify_for(
                    binding,
                    limits=limits,
                    save_data_protected=_save_data_protected(isolation),
                    executor_id=executor_id,
                )
            else:
                self._authority.verify(binding)
            # 2. Authorize from the binding values (the policy never self-issues).
            permit = self._policy.authorize(
                slot=binding.slot,
                entry=binding.entry,
                run_id=binding.run_id,
                rom_sha256=binding.rom_sha256,
                bram_image_sha256=binding.bram_image_sha256,
                limits=limits,
            )
            if not isinstance(permit, Permit):
                raise Refused("PERMIT_MALFORMED")
            # 3. One permit, one binding, one isolation pin set.
            self._permit_binding.check(permit, binding, isolation)
            # 4. Consume exactly once, re-verifying every binding keyword.
            self._consume(
                permit,
                slot=binding.slot,
                entry=binding.entry,
                run_id=binding.run_id,
                rom_sha256=binding.rom_sha256,
                bram_image_sha256=binding.bram_image_sha256,
                environment_id=binding.environment_id,
                limits=limits,
            )
            # 5. Entry preflight, then 6. the disposable BRAM copy.
            self._policy.check_entry(state)
            # The executor kind is classified once: an unmarked executor is
            # refused (never treated as synthetic) and a genuine-marked one is
            # refused before it can ever be called.
            kind = classify_executor(executor)
            if kind == UNKNOWN:
                raise Refused("EXECUTOR_UNMARKED")
            if kind == GENUINE:
                raise Refused("GENUINE_EXECUTION_DISABLED")
            if kind == NATIVE:
                # The native record-stream executor keeps every permit,
                # binding, consume, preflight and BRAM-isolation check, but it
                # has its own memory surface and per-instruction budget: the
                # Python line meter does not describe native instructions.
                if self._process_isolation is not None:
                    raise Refused("NATIVE_PROCESS_ISOLATION_UNSUPPORTED")
                if not isinstance(executor, NativeObservationExecutor):
                    raise Refused("EXECUTOR_UNMARKED")
                require_native_executor_identity(executor)
                begin = self._require_isolation(isolation)
                begin()
                isolation_started = True
                if permit.save_data_protected is not True:
                    raise Refused("BRAM_SAVE_DATA_UNPROTECTED")
                deadline = HardDeadline(limits.max_seconds, clock=self._clock)
                probe_deadline = time.monotonic() + limits.max_seconds
                with deadline:
                    # ``charge`` is the policy budget, not the Python meter:
                    # the native executor charges exactly one per executed
                    # instruction before accepting its record.
                    observation = executor(
                        None, self._policy.charge, state, limits, permit=permit,
                        deadline=probe_deadline,
                    )
                if deadline.exceeded or time.monotonic() > probe_deadline:
                    # A result observed after the approved time is a timeout,
                    # never a success, even if the executor self-reports one.
                    raise HardStopTimeout("hard deadline exceeded")
                budget = getattr(self._policy, "budget", None)
                if budget is None:
                    raise Refused("INSTRUCTION_CHARGE_MISSING")
                recheck_native_observation(
                    observation,
                    permit=permit,
                    policy=self._policy,
                    charged_total=budget.instructions,
                )
            elif self._process_isolation is not None:
                # The process boundary owns the deadline and the BRAM begin/
                # verify pair; its child re-enforces preflight, MMIO mediation
                # and the instruction meter, and the parent validates the
                # record it gets back.
                isolated = self._process_isolation.run(
                    executor=executor,
                    state=state,
                    limits=limits,
                    isolation=isolation,
                    policy=self._policy,
                    permit=permit,
                )
                observation = isolated.observation
                if isolated.abort is not None:
                    abort = abort or isolated.abort
                if observation is None and abort is None:
                    raise Refused("OBSERVATION_MALFORMED")
            else:
                begin = self._require_isolation(isolation)
                begin()
                isolation_started = True
                # 7. The only memory surface and the in-flight meter.
                machine = MediatedMachine(policy=self._policy)
                meter = InstructionMeter(self._policy)
                # 8. The hard deadline is the last resort for a non-cooperating executor.
                deadline = HardDeadline(limits.max_seconds, clock=self._clock)
                with deadline:
                    observation = meter.run(
                        executor, machine, meter.charge, state, limits
                    )
                if deadline.exceeded:
                    # Either the executor swallowed the exception and returned
                    # normally, or the clock passed the limit without a signal; an
                    # exceeded deadline still wins over any observation.
                    raise HardStopTimeout("hard deadline exceeded")
                # 9. Restored genuine-run cross-checks.
                observation = self._check_observation(
                    observation, permit, machine, meter
                )
        except Refused as exc:
            abort = exc.code
        except HardStopTimeout:
            abort = ABORT_TIMEOUT
        except TimeoutError:
            abort = ABORT_TIMEOUT
        except Exception:
            abort = ABORT_EXCEPTION
        finally:
            # 10. The copy and the original are always re-checked once begun.
            # The deadline covers the executor block only; its elapsed time is
            # frozen at block exit, so a slow post-run BRAM verification is not
            # reported as an executor timeout.
            bram_abort = None
            if isolation_started:
                try:
                    isolation_report = isolation.verify_after()
                    flags = _validated_isolation_flags(isolation_report)
                    if flags is None:
                        bram_abort = "BRAM_CHECK_MALFORMED"
                    else:
                        original_unchanged, image_unchanged = flags
                        if not original_unchanged:
                            bram_abort = "BRAM_ORIGINAL_CHANGED"
                        if not image_unchanged:
                            bram_abort = bram_abort or "BRAM_CHANGED"
                except Refused as exc:
                    bram_abort = exc.code
                except Exception:
                    abort = abort or "BRAM_CHECK_EXCEPTION"
            if bram_abort is not None:
                # A BRAM integrity violation is never hidden by a timeout.
                abort = bram_abort
            elif deadline is not None and deadline.exceeded:
                abort = ABORT_TIMEOUT

        if isinstance(observation, Observation) and observation.abort is not None:
            abort = abort or observation.abort

        finished = observation if isinstance(observation, Observation) else None
        if finished is not None:
            returned, return_proven, abort = _classify_return(finished, abort)
            finished = replace(
                finished,
                abort=abort,
                returned=returned,
                return_proven=return_proven,
            )

        # 11. Only fixed keys, counts and allowlisted codes leave the envelope.
        report = sanitize(finished, abort=abort)
        return EnvelopeOutcome(abort=report["abort"], report=report)
