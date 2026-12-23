"""Sanitized observation reporting (Issue #173/#1016).

Only fixed keys and counts leave the runtime: no paths, hashes, media identity,
register values or raw memory bytes. Abort codes are restricted to an explicit
allowlist of fixed tokens; anything else becomes ``ABORT``.
"""
from .contract import Observation

REPORT_KEYS = (
    "abort",
    "returned",
    "return_proven",
    "return_kind",
    "exit_recorded",
    "instructions",
    "mmio_writes",
    "ram_delta_bytes",
    "bram_delta_bytes",
)

# Every fixed code the safety runtime may publish. An arbitrary string from an
# executor or observation is not trusted just because it looks like a code.
ABORT_CODES = frozenset({
    "ABORT",
    "OBSERVATION_MISSING",
    # permit / approval
    "APPROVAL_REQUIRED",
    "APPROVAL_MALFORMED",
    "APPROVAL_SCOPE_INVALID",
    "APPROVAL_ALREADY_USED",
    "APPROVAL_SLOT_MISMATCH",
    "APPROVAL_ENTRY_MISMATCH",
    "APPROVAL_RUN_MISMATCH",
    "APPROVAL_ROM_SHA256_MISMATCH",
    "APPROVAL_BRAM_SHA256_MISMATCH",
    "APPROVAL_LIMITS_MISMATCH",
    "PERMIT_SLOT_INVALID",
    "PERMIT_ENTRY_INVALID",
    "PERMIT_RUN_ID_INVALID",
    "PERMIT_ROM_SHA256_MISSING",
    "PERMIT_ROM_SHA256_INVALID",
    "PERMIT_ROM_SHA256_UNPINNED",
    "PERMIT_ROM_SHA256_MISMATCH",
    "PERMIT_BRAM_SHA256_MISSING",
    "PERMIT_BRAM_SHA256_INVALID",
    "PERMIT_BRAM_SHA256_UNPINNED",
    "PERMIT_BRAM_SHA256_MISMATCH",
    "PERMIT_LIMITS_INVALID",
    "PERMIT_LIMITS_OVER_CEILING",
    "PERMIT_SAVE_DATA_NOT_PROTECTED",
    "PERMIT_NOT_AFTER_INVALID",
    "PERMIT_EXPIRED",
    "PERMIT_NOT_AFTER_TOO_FAR",
    "PERMIT_MALFORMED",
    "PERMIT_UNKNOWN",
    "PERMIT_MISMATCH",
    "PERMIT_ALREADY_CONSUMED",
    "PERMIT_NOT_ISSUED",
    "PERMIT_SLOT_MISMATCH",
    "PERMIT_ENTRY_MISMATCH",
    "PERMIT_RUN_MISMATCH",
    "PERMIT_LIMITS_MISMATCH",
    "PERMIT_ENVIRONMENT_INVALID",
    "PERMIT_ENVIRONMENT_UNPINNED",
    "PERMIT_ENVIRONMENT_MISMATCH",
    "APPROVAL_ENVIRONMENT_INVALID",
    "APPROVAL_ENVIRONMENT_MISMATCH",
    "NONCE_STORE_BUSY",
    "NONCE_STORE_CLOCK_ROLLBACK",
    # nonce-store generation anchor (production configuration)
    "NONCE_STORE_ANCHOR_REQUIRED",
    "NONCE_STORE_ANCHOR_INVALID",
    "NONCE_STORE_ANCHOR_UNAVAILABLE",
    "NONCE_STORE_IDENTITY_MISMATCH",
    # environment challenge / environment integrity
    "CHALLENGE_REFUSED",
    "CHALLENGE_INVALID",
    "CHALLENGE_REQUIRED",
    "CHALLENGE_TTL_INVALID",
    "CHALLENGE_RESPONSE_INVALID",
    "CHALLENGE_SECRET_UNAVAILABLE",
    "CHALLENGE_REPLAYED",
    "CHALLENGE_ENVIRONMENT_MISMATCH",
    "CHALLENGE_NOT_YET_VALID",
    "CHALLENGE_EXPIRED",
    "CHALLENGE_ISSUER_INVALID",
    "CHALLENGE_ISSUER_FULL",
    "CHALLENGE_ISSUER_STORE_ERROR",
    "CHALLENGE_ISSUER_CONFLICT",
    "CHALLENGE_ISSUER_ENVIRONMENT_MISMATCH",
    "CHALLENGE_ISSUER_MISMATCH",
    "CHALLENGE_ISSUER_UNKNOWN",
    "CHALLENGE_ISSUER_CONSUMED",
    "CHALLENGE_BINDING_INVALID",
    "CHALLENGE_BINDING_UNBOUND",
    "CHALLENGE_BINDING_MISMATCH",
    "ENVIRONMENT_ID_INVALID",
    "ENVIRONMENT_EVIDENCE_INVALID",
    "ENVIRONMENT_EVIDENCE_FOREIGN",
    "ENVIRONMENT_PROVIDER_UNAVAILABLE",
    "ENVIRONMENT_H4_PARTIAL",
    "ENVIRONMENT_H4_UNCONTROLLED",
    "ENVIRONMENT_H5_PARTIAL",
    "ENVIRONMENT_H5_UNCONTROLLED",
    "ENVIRONMENT_BINDING_MISMATCH",
    # entry preflight
    "ENTRY_SLOT_MISMATCH",
    "ENTRY_POINT_MISMATCH",
    "ENTRY_STATE_MALFORMED",
    "MPR1_NOT_WORK_RAM",
    "SP_OUT_OF_WINDOW",
    "SP_BELOW_FLOOR",
    "IRQ_UNMASKED",
    # MMIO pre-block
    "MMIO_ADDRESS_INVALID",
    "MMIO_WIDTH_INVALID",
    "MMIO_RANGE_INVALID",
    "MMIO_ALLOWLIST_INVALID",
    "MMIO_FORBIDDEN",
    "MMIO_ALLOWLIST_EMPTY",
    "MMIO_NOT_ALLOWED",
    "MMIO_GUARD_MISSING",
    "MMIO_WRITES_MISMATCH",
    # BRAM isolation
    "BRAM_NOT_DISPOSABLE_COPY",
    "BRAM_IMAGE_MISSING",
    "BRAM_ORIGINAL_MISMATCH",
    "BRAM_IMAGE_MISMATCH",
    "BRAM_IMAGE_NOT_REGULAR",
    "BRAM_IMAGE_REPLACED",
    "PROCESS_FD_SWEEP_UNAVAILABLE",
    "BRAM_ISOLATION_NOT_STARTED",
    "BRAM_ISOLATION_MISSING",
    "BRAM_ISOLATION_UNPINNED",
    "BRAM_ISOLATION_MISMATCH",
    "BINDING_ENVIRONMENT_INVALID",
    "BINDING_ENVIRONMENT_MISMATCH",
    "BRAM_SAVE_DATA_UNPROTECTED",
    "BRAM_CHECK_EXCEPTION",
    "BRAM_CHECK_MALFORMED",
    "BRAM_ORIGINAL_CHANGED",
    "BRAM_CHANGED",
    # process isolation (parent-owned boundary)
    "PROCESS_ISOLATION_UNAVAILABLE",
    "PROCESS_SPAWN_FAILED",
    "PROCESS_DEADLINE_EXCEEDED",
    "PROCESS_SIGNALED",
    "PROCESS_EXIT_STATUS",
    "PROCESS_RESULT_MISSING",
    "PROCESS_RESULT_MALFORMED",
    "PROCESS_GROUP_NOT_REAPED",
    "PROCESS_FD_SWEEP_UNAVAILABLE",
    # budget
    "BUDGET_ALREADY_STARTED",
    "BUDGET_NOT_STARTED",
    "BUDGET_TIME",
    "BUDGET_CALLS",
    "BUDGET_INSTRUCTIONS_INVALID",
    "BUDGET_INSTRUCTIONS",
    "BUDGET_HOOK_MISSING",
    "INSTRUCTION_COUNT_MISMATCH",
    "INSTRUCTION_CHARGE_MISSING",
    "INSTRUCTION_CHARGE_MISMATCH",
    "INSTRUCTION_TRACE_LOST",
    "INSTRUCTION_LIMIT_EXCEEDED",
    # mediated memory/IO surface
    "MEDIATED_ADDRESS_INVALID",
    "MEDIATED_WIDTH_INVALID",
    "MEDIATED_RANGE_INVALID",
    "MEDIATED_VALUE_INVALID",
    "MEDIATED_READ_MMIO",
    # native record-stream executor
    "HARDWARE_PAGE_REACHABLE",
    "MPR_CHANGED",
    "VDC_WRITE_UNGUARDED",
    "WRITE_OUTSIDE_ALLOWLIST",
    "WRITE_UNATTRIBUTED",
    "BLOCK_TRANSFER_UNGUARDED",
    "RETURN_NOT_PROVEN",
    "CAPABILITY_UNAVAILABLE",
    "NATIVE_BRAM_UNGUARDED",
    "NATIVE_BUDGET_INVALID",
    "NATIVE_BUDGET_MISMATCH",
    "NATIVE_MACHINE_UNEXPECTED",
    "NATIVE_ROM_UNAVAILABLE",
    "NATIVE_ROM_SHA256_MISMATCH",
    "NATIVE_ENTRY_UNSUPPORTED",
    "NATIVE_INPUT_NOT_SYNTHETIC",
    "NATIVE_PROCESS_ISOLATION_UNSUPPORTED",
    "EXECUTOR_IDENTITY_MISSING",
    "EXECUTOR_IDENTITY_MISMATCH",
    # runner / observation
    "EXECUTOR_TIMEOUT",
    "EXECUTOR_EXCEPTION",
    "EXECUTOR_UNMARKED",
    "GENUINE_EXECUTION_DISABLED",
    # local-only observation authorization (unauthenticated, one-shot)
    "LOCAL_HEAD_SHA_INVALID",
    "LOCAL_OWNER_REF_INVALID",
    "LOCAL_APPROVAL_SCOPE_INVALID",
    "LOCAL_HEAD_PIN_INVALID",
    "LOCAL_ENVIRONMENT_PIN_INVALID",
    "LOCAL_HEAD_MISMATCH",
    "LOCAL_ENVIRONMENT_MISMATCH",
    "LOCAL_SLOT_MISMATCH",
    "LOCAL_ENTRY_MISMATCH",
    "LOCAL_RUN_MISMATCH",
    "LOCAL_ROM_MISMATCH",
    "LOCAL_BRAM_MISMATCH",
    "LOCAL_LIMITS_MISMATCH",
    "LOCAL_SAVE_DATA_UNPROTECTED",
    "LOCAL_SAVE_DATA_MISMATCH",
    "LOCAL_EXECUTOR_INVALID",
    "LOCAL_EXECUTOR_UNBOUND",
    "LOCAL_EXECUTOR_MISMATCH",
    "LOCAL_APPROVAL_EXPIRED",
    "LOCAL_APPROVAL_NOT_AFTER_INVALID",
    "LOCAL_APPROVAL_ALREADY_USED",
    "LOCAL_VERIFICATION_FAILED",
    "OBSERVATION_MALFORMED",
    "OBSERVATION_ENTRY_MISMATCH",
    "OBSERVATION_EXIT_MISMATCH",
    "IRQ_UNMASKED_AFTER_RUN",
    "RETURN_PROVEN_WITHOUT_RETURN",
    "RETURN_PROVEN_WITHOUT_EXIT",
    "RETURN_WITHOUT_EXIT",
    "FINISH_EXCEPTION",
    # provenance / verified launch input
    "PROVENANCE_MANIFEST_INVALID",
    "PROVENANCE_REQUIRED",
    "PROVENANCE_NATIVE_INPUT_UNSUPPORTED",
    "PROVENANCE_LIMITS_MISMATCH",
    "PROVENANCE_ROM_MISMATCH",
    "PROVENANCE_EXECUTOR_MISMATCH",
    "PROVENANCE_ENVIRONMENT_MISMATCH",
    "PROVENANCE_PROBE_MISMATCH",
    "PROVENANCE_CORE_MISMATCH",
    "PROVENANCE_INPUT_NOT_REGULAR",
    "PROVENANCE_INPUT_UNREADABLE",
    "PROVENANCE_INPUT_TOO_LARGE",
    "PROVENANCE_INPUT_MISMATCH",
    "PROVENANCE_MEMFD_UNAVAILABLE",
    "PROVENANCE_SEAL_UNAVAILABLE",
    "PROVENANCE_REGISTRY_INVALID",
    "PROVENANCE_TARGET_UNREGISTERED",
})


def sanitize_code(code):
    """Return a fixed allowlisted code, or ``ABORT`` for anything else."""
    if code is None:
        return None
    if isinstance(code, str) and code in ABORT_CODES:
        return code
    return "ABORT"


def _instruction_count(value):
    """Only a plain non-negative int is a count; bool, str and None are not."""
    if type(value) is int and value >= 0:
        return value
    return 0


def _length(value):
    """Guarded length: a malformed container must never raise out of reporting."""
    try:
        return len(value)
    except Exception:
        return 0


def _return_kind(observation, abort):
    """The proven return instruction kind, or ``UNKNOWN``.

    A kind is only meaningful for an un-aborted observation that actually
    proved its return with a recorded exit. Any abort clears it exactly like
    ``returned``/``return_proven``: no success kind survives a refusal.
    """
    if abort is not None:
        return "UNKNOWN"
    if observation.abort is not None:
        return "UNKNOWN"
    if observation.returned is not True or observation.return_proven is not True:
        return "UNKNOWN"
    if observation.exit is None:
        return "UNKNOWN"
    try:
        kind = observation.return_kind
        if kind == "RTS" or kind == "RTI":
            return kind
    except Exception:
        return "UNKNOWN"
    return "UNKNOWN"


def sanitize(observation, *, abort=None):
    """Return the fixed-key report for ``observation`` (possibly None).

    Reporting is total: a self-declared Observation with malformed fields is
    coerced to zeros instead of raising or leaking the raw value.
    """
    code = sanitize_code(abort)
    if not isinstance(observation, Observation):
        return {
            "abort": code or "OBSERVATION_MISSING",
            "returned": False,
            "return_proven": False,
            "return_kind": "UNKNOWN",
            "exit_recorded": False,
            "instructions": 0,
            "mmio_writes": 0,
            "ram_delta_bytes": 0,
            "bram_delta_bytes": 0,
        }
    report = {
        "abort": code,
        "returned": observation.returned is True,
        "return_proven": observation.return_proven is True,
        "return_kind": _return_kind(observation, code),
        "exit_recorded": observation.exit is not None,
        "instructions": _instruction_count(observation.instructions),
        "mmio_writes": _length(observation.mmio_writes),
        "ram_delta_bytes": _length(observation.ram_delta),
        "bram_delta_bytes": _length(observation.bram_delta),
    }
    return {key: report[key] for key in REPORT_KEYS}
