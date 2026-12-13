#!/usr/bin/env python3
"""Issue #1059: per-case execution result states for blackbox evidence.

A case result describes one case execution/observation outcome.  It is not a
``bb_verification_state`` and it never promotes genuine ABI verification,
Reference-JSR execution/release eligibility, or release eligibility.  The only
state that counts as a pass is the explicit string ``PASS``; a missing or
unknown state is a validation error, never a pass.

The ledger (``spec/blackbox_contract_overlay.json`` -> ``cases[]``) accepts only
the states that do not require a bound observation manifest.  ``PASS``/``FAIL``
are part of the model for runner evidence, but are rejected in the ledger until
verified observation manifest binding is implemented.
"""
from __future__ import annotations

PASS = "PASS"
FAIL = "FAIL"
NOT_RUN = "NOT_RUN"
NOT_APPLICABLE = "NOT_APPLICABLE"
BLOCKED_ABI = "BLOCKED_ABI"
BLOCKED_IMPLEMENTATION = "BLOCKED_IMPLEMENTATION"
BLOCKED_ENVIRONMENT = "BLOCKED_ENVIRONMENT"

CASE_RESULT_STATES = (
    PASS,
    FAIL,
    NOT_RUN,
    NOT_APPLICABLE,
    BLOCKED_ABI,
    BLOCKED_IMPLEMENTATION,
    BLOCKED_ENVIRONMENT,
)
EXECUTION_OBSERVED_STATES = frozenset({PASS, FAIL})
BLOCKED_STATES = frozenset({BLOCKED_ABI, BLOCKED_IMPLEMENTATION, BLOCKED_ENVIRONMENT})
NON_EXECUTION_STATES = frozenset({NOT_RUN, NOT_APPLICABLE})
# Ledger-accepted subset: PASS/FAIL need verified observation manifest binding.
LEDGER_ACCEPTED_STATES = (NOT_RUN, NOT_APPLICABLE, BLOCKED_ABI, BLOCKED_IMPLEMENTATION, BLOCKED_ENVIRONMENT)
MANIFEST_REQUIRED_STATES = tuple(s for s in CASE_RESULT_STATES if s not in LEDGER_ACCEPTED_STATES)

# Legacy runner statuses/codes are evidence labels, not BB verification states.
_RUNNER_DIRECT_STATES = frozenset({PASS, FAIL, NOT_RUN, NOT_APPLICABLE})
_BLOCKED_CODE_STATES = {
    "BLOCKED_ABI": BLOCKED_ABI,
    "BLOCKED_IMPLEMENTATION": BLOCKED_IMPLEMENTATION,
    "BLOCKED_ENVIRONMENT": BLOCKED_ENVIRONMENT,
    # A process/run cap is a runner/tooling limit, not a missing implementation.
    "BLOCKED_RUN_LIMIT": BLOCKED_ENVIRONMENT,
}
_BLOCKED_CODE_PREFIXES = (
    ("BLOCKED_EXPERIMENTAL_IMAGE", BLOCKED_IMPLEMENTATION),
    ("BLOCKED_IMPLEMENTATION", BLOCKED_IMPLEMENTATION),
    ("BLOCKED_ABI", BLOCKED_ABI),
    ("BLOCKED_ENVIRONMENT", BLOCKED_ENVIRONMENT),
)

PROMOTION_FLAGS = (
    "genuine_abi_verified",
    "reference_jsr_execution",
    "reference_jsr_release_eligible",
    "release_eligible",
    "compatibility_claim",
)


class CaseResultError(ValueError):
    """Fail-closed case-result validation error."""


def parse_state(value) -> str:
    """Return a canonical state or raise; never defaults an unknown/missing value."""
    if not isinstance(value, str) or value not in CASE_RESULT_STATES:
        raise CaseResultError("invalid verdict: unknown case result state (fail-closed)")
    return value


def is_pass(value) -> bool:
    """True only for the explicit PASS state; unknown/missing/blocked are not pass."""
    try:
        return parse_state(value) == PASS
    except CaseResultError:
        return False


def requires_blocked_reason(value) -> bool:
    return parse_state(value) in BLOCKED_STATES


def validate_ledger_state(value) -> str:
    """Validate the ledger-accepted subset (no manifest-bound PASS/FAIL yet)."""
    state = parse_state(value)
    if state not in LEDGER_ACCEPTED_STATES:
        raise CaseResultError(
            "verdict rejected: execution-result verdicts require verified observation "
            "manifest binding (not yet implemented)"
        )
    return state


def promotion_effects(value) -> dict:
    """All promotion effects are false for every case result state, including PASS."""
    parse_state(value)
    return {flag: False for flag in PROMOTION_FLAGS}


def classify_runner_result(status, code=None) -> str:
    """Map a legacy runner status/code to a canonical case result state.

    Unknown statuses raise instead of defaulting to PASS.  A generic ``BLOCKED``
    from the pinned core/toolchain/input harness is an environment block; an
    explicit blocked code keeps its ABI/implementation/environment distinction.
    """
    if not isinstance(status, str):
        raise CaseResultError(f"invalid verdict: unknown runner status {status!r} (fail-closed)")
    if status in _RUNNER_DIRECT_STATES:
        return status
    if status == "BLOCKED":
        if isinstance(code, str):
            if code in _BLOCKED_CODE_STATES:
                return _BLOCKED_CODE_STATES[code]
            for prefix, state in _BLOCKED_CODE_PREFIXES:
                if code.startswith(prefix):
                    return state
        return BLOCKED_ENVIRONMENT
    raise CaseResultError(f"invalid verdict: unknown runner status {status!r} (fail-closed)")
