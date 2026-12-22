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
import contextlib
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace

from . import environment, preflight, provenance
from .contract import EntryState, Observation, Permit, Refused
from .executors import GENUINE, NATIVE, UNKNOWN, classify_executor, executor_identity
from .generation_anchor import require_anchor
from .permit import is_environment_id, is_sha256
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

#: Fixed keys a provenance configuration must carry. ``approval`` is the
#: Owner-signed record the manifest is bound to; ``path`` is opened and sealed
#: by :func:`refobs.provenance.verify_launch`.
_PROVENANCE_REQUIRED_KEYS = (
    "manifest",
    "path",
    "registry",
    "probe_binary_sha256",
    "pinned_core_sha256",
    "approval",
)


def _authority_nonce_store(authority):
    """Resolve the nonce store an authority consumes its approval nonce from.

    The public ``nonce_store`` and the private ``_nonce_store`` must not name
    two different objects: then no single store is the consumed one, so the
    identity is refused instead of guessing.
    """
    public = _safe_getattr(authority, "nonce_store")
    private = _safe_getattr(authority, "_nonce_store")
    if public is not None and private is not None and public is not private:
        raise Refused("NONCE_STORE_IDENTITY_MISMATCH")
    return public if public is not None else private


def _safe_getattr(value, name):
    """Read one attribute without letting an untrusted object raise."""
    try:
        return getattr(value, name, None)
    except Exception:
        return None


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

    The opt-in pre-launch gates are independent of the authority and of each
    other; each one can only refuse, never substitute for another. They run in
    this fixed order::

        Owner approval -> challenge -> environment ->
        permit authorize/consume -> entry preflight -> provenance ->
        BRAM isolation -> executor

    - ``challenge`` is an object with ``verify(binding)`` (or a callable taking
      the binding) that proves environment-secret possession for this exact
      launch binding. It is checked after the Owner authority and before any
      permit exists; a valid challenge never replaces the approval.
    - ``environment_provider`` (with an optional ``environment_id`` that must
      equal the binding's) is assessed by :func:`refobs.environment.assess`
      and :meth:`~refobs.environment.EnvironmentAssessment.require_controlled`.
      H4 and H5 must both be ``CONTROLLED``; without real hardware-measurement
      evidence the assessment stays ``UNCONTROLLED`` and the run is refused.
    - ``provenance`` is a mapping with ``manifest``, ``path``, ``registry``,
      ``probe_binary_sha256``, ``pinned_core_sha256`` and the Owner-signed
      ``approval`` it is bound to. It is verified with
      :func:`refobs.provenance.verify_launch` after the permit/binding checks
      and before BRAM isolation or any executor call. On success the sealed
      input descriptor stays open for the executor (see
      :attr:`verified_input_fd`) and is closed on every exit path.
    - ``production`` is a deployment mode, not a capability: when true every
      required gate must be present -- the authority's signed-approval entry
      point (``verify_for``), a challenge, an environment provider, provenance,
      an anchored nonce store that is the authority's own, and BRAM isolation --
      else the run is refused before anything else. A separately configured
      ``nonce_store`` is only accepted when it is the very object the authority
      consumes from; its anchor never vouches for a different store.

    Omitting every optional gate keeps the behavior and refusals exactly as
    before.
    """

    def __init__(self, *, policy, authority, isolation, permit_binding, consume,
                 clock=time.monotonic, process_isolation=None,
                 challenge=None, environment_provider=None, environment_id=None,
                 provenance=None, production=False, nonce_store=None):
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
        if challenge is not None and not (
            callable(challenge) or callable(_safe_getattr(challenge, "verify"))
        ):
            raise ValueError("challenge must be callable or provide verify")
        if environment_id is not None:
            if not is_environment_id(environment_id):
                raise ValueError("environment_id must be an environment token")
            if environment_provider is None:
                raise ValueError("environment_id requires environment_provider")
        if provenance is not None:
            if not isinstance(provenance, Mapping):
                raise ValueError("provenance must be a mapping")
            for key in _PROVENANCE_REQUIRED_KEYS:
                if key not in provenance:
                    raise ValueError("provenance must provide %s" % key)
        if type(production) is not bool:
            raise ValueError("production must be bool")
        self._policy = policy
        self._authority = authority
        self._isolation = isolation
        self._permit_binding = permit_binding
        self._consume = consume
        self._clock = clock
        self._process_isolation = process_isolation
        self._challenge = challenge
        self._environment_provider = environment_provider
        self._environment_id = environment_id
        self._provenance = provenance
        self._production = production
        self._nonce_store = nonce_store
        self._verified_input_fd = None

    @property
    def verified_input_fd(self):
        """The sealed provenance descriptor while an executor runs, else ``None``.

        It is only meaningful during :meth:`run` (one attempt at a time) and is
        cleared before the descriptor is closed.
        """
        return self._verified_input_fd

    def _require_isolation(self, isolation):
        begin = getattr(isolation, "begin", None)
        verify_after = getattr(isolation, "verify_after", None)
        if not callable(begin) or not callable(verify_after):
            raise Refused("BRAM_ISOLATION_MISSING")
        return begin

    def _require_production_gates(self, isolation):
        """Refuse a production deployment that is missing a required gate.

        A deployment mode, never a capability: it can only refuse and it runs
        before anything else. The gates are checked in this fixed order, so the
        first missing one is the reported refusal::

            authority.verify_for -> challenge -> environment provider ->
            provenance -> nonce store (identity + anchor) -> BRAM isolation

        The default development configuration (``production=False``) is not
        affected: every gate stays optional there.
        """
        if not self._production:
            return
        if not callable(_safe_getattr(self._authority, "verify_for")):
            raise Refused("APPROVAL_REQUIRED")
        if self._challenge is None:
            raise Refused("CHALLENGE_REQUIRED")
        if self._environment_provider is None:
            raise Refused("ENVIRONMENT_PROVIDER_UNAVAILABLE")
        if self._provenance is None:
            raise Refused("PROVENANCE_REQUIRED")
        self._require_production_anchor()
        self._require_isolation(isolation)

    def _require_production_anchor(self):
        """Refuse a production configuration whose consumed store has no anchor.

        This is a configuration precondition, never a capability: it runs
        before any gate and can only refuse. The inspected store is the one the
        authority consumes the Owner-approval nonce from, never a separately
        configured object: an anchor on a different store says nothing about
        the nonce that will actually be spent (``NONCE_STORE_IDENTITY_MISMATCH``).
        When the authority exposes no store, production refuses instead of
        trusting the configured one. The anchor lives outside the nonce
        database, so the store's ``anchor`` (or its private backing attribute)
        is checked with :func:`refobs.generation_anchor.require_anchor`.
        """
        if not self._production:
            return
        store = _authority_nonce_store(self._authority)
        if store is None:
            if self._nonce_store is not None:
                raise Refused("NONCE_STORE_IDENTITY_MISMATCH")
            raise Refused("NONCE_STORE_ANCHOR_REQUIRED")
        if self._nonce_store is not None and self._nonce_store is not store:
            raise Refused("NONCE_STORE_IDENTITY_MISMATCH")
        anchor = _safe_getattr(store, "anchor")
        if anchor is None:
            anchor = _safe_getattr(store, "_anchor")
        try:
            require_anchor(anchor)
        except Refused:
            raise
        except Exception:
            raise Refused("NONCE_STORE_ANCHOR_UNAVAILABLE") from None

    def _verify_challenge(self, binding):
        """Check the environment challenge independently of the authority.

        The gate is either an object with ``verify(binding)`` or a callable
        taking the binding. It must return exactly ``True``; a refusal code it
        raises is kept. A success only proves secret possession and never
        substitutes for the Owner approval.
        """
        if self._challenge is None:
            return
        gate = self._challenge
        try:
            verify = _safe_getattr(gate, "verify")
            if callable(verify):
                result = verify(binding)
            elif callable(gate):
                result = gate(binding)
            else:
                raise Refused("CHALLENGE_INVALID")
        except Refused:
            raise
        except Exception:
            raise Refused("CHALLENGE_INVALID") from None
        if result is not True:
            raise Refused("CHALLENGE_REFUSED")

    def _require_environment(self, binding):
        """Assess H4/H5 for this run's environment and require both controlled.

        The assessment can only be as strong as the evidence kind: without a
        hardware measurement it stays ``UNCONTROLLED`` and is refused. A
        configured environment id must be the binding's, or another environment
        would be assessed.
        """
        if self._environment_provider is None:
            return
        bound_id = _safe_getattr(binding, "environment_id")
        environment_id = self._environment_id
        if environment_id is None:
            environment_id = bound_id
        elif environment_id != bound_id:
            raise Refused("ENVIRONMENT_BINDING_MISMATCH")
        assessment = environment.assess(
            environment_id=environment_id,
            provider=self._environment_provider,
        )
        assessment.require_controlled()

    @contextlib.contextmanager
    def _verified_launch_input(self, binding, permit, executor):
        """Yield the sealed provenance descriptor (or ``None`` when unconfigured).

        Every refusal happens before the descriptor exists, and therefore
        before BRAM isolation or any executor call. The descriptor stays open
        until the caller's context exits and is closed there on every path.
        """
        if self._provenance is None:
            yield None
            return
        config = self._provenance
        try:
            manifest = config["manifest"]
            path = config["path"]
            registry = config["registry"]
            probe_sha256 = config["probe_binary_sha256"]
            core_sha256 = config["pinned_core_sha256"]
            approval = config["approval"]
        except Exception:
            raise Refused("PROVENANCE_MANIFEST_INVALID") from None
        executor_id = executor_identity(executor)
        if executor_id is None:
            raise Refused("EXECUTOR_IDENTITY_MISSING")
        with provenance.verify_launch(
            manifest,
            path,
            permit=permit,
            approval=approval,
            binding=binding,
            probe_binary_sha256=probe_sha256,
            pinned_core_sha256=core_sha256,
            executor_id=executor_id,
            registry=registry,
        ) as descriptor:
            yield descriptor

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
        provenance_stack = None
        # The sealed provenance descriptor is only exposed while the executor
        # runs; a stale value from an earlier attempt must never be readable.
        self._verified_input_fd = None
        # Pin the guard once: the save-data answer, the permit cross-check, the
        # begin/verify pair and the process-isolation handoff all see the same
        # object even if an attribute is swapped concurrently.
        isolation = self._isolation
        try:
            # 0. Production configuration: every required gate must be present
            # (in the fixed order documented on ``_require_production_gates``),
            # so a missing one is refused before anything runs.
            self._require_production_gates(isolation)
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
            # 2. The challenge is verified independently of the authority, for
            # this same binding. It never substitutes for the approval.
            self._verify_challenge(binding)
            # 3. Environment integrity for H4 and H5. Without real evidence
            # the assessment stays UNCONTROLLED and is refused here.
            self._require_environment(binding)
            # 4. Authorize from the binding values (the policy never self-issues).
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
            # 5. One permit, one binding, one isolation pin set.
            self._permit_binding.check(permit, binding, isolation)
            # 6. Consume exactly once, re-verifying every binding keyword.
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
            # 7. Entry preflight, then 8. the provenance-verified launch input.
            self._policy.check_entry(state)
            if self._provenance is not None:
                # The sealed descriptor remains open across the executor and
                # is closed in the ``finally`` below on every exit path.
                provenance_stack = contextlib.ExitStack()
                self._verified_input_fd = provenance_stack.enter_context(
                    self._verified_launch_input(binding, permit, executor)
                )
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
                # The sealed provenance descriptor (if any) must be consumed by
                # the native launch: holding it while the probe re-opens its
                # BIOS path would verify one file and execute another.
                verified_input_fd = self._verified_input_fd
                if verified_input_fd is not None and not getattr(
                        executor, "accepts_verified_input", False):
                    raise Refused("PROVENANCE_NATIVE_INPUT_UNSUPPORTED")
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
                    # instruction before accepting its record. The verified
                    # descriptor stays owned by the envelope; the executor
                    # only passes it to the child.
                    launch = dict(permit=permit, deadline=probe_deadline)
                    if verified_input_fd is not None:
                        launch["verified_input_fd"] = verified_input_fd
                    observation = executor(
                        None, self._policy.charge, state, limits, **launch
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
            # The verified launch descriptor is closed on every exit path,
            # after the BRAM re-check. A close failure never erases an earlier
            # abort and never turns an aborted run into a success.
            if provenance_stack is not None:
                try:
                    provenance_stack.close()
                except Refused as exc:
                    abort = abort or exc.code
                except Exception:
                    abort = abort or ABORT_EXCEPTION
                finally:
                    self._verified_input_fd = None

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
                # No success kind survives an abort, matching the sanitizer.
                return_kind=None if abort is not None else finished.return_kind,
            )

        # 12. Only fixed keys, counts and allowlisted codes leave the envelope.
        report = sanitize(finished, abort=abort)
        return EnvelopeOutcome(abort=report["abort"], report=report)
