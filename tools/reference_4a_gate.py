#!/usr/bin/env python3
"""R5 Wave1 limited $4A observation gate (Issue #1016). Temporary, fail-closed, synthetic only.

Scope: slot 74 decimal ("$4A", api_id "slot-4a", candidate entry "0xE0DE") only. This module is a
*per-run permit layer* that sits beside the permanent reference-JSR gate; it never modifies that
gate, never returns "ALLOWED", and never touches the 0/81 permanent tally or the release gate.

Decisions are "DENY" (default) or "LIMITED_OBSERVE" (temporary, per-run, non-permanent). The value
"LIMITED_OBSERVE" is not permission: every verdict carries ``execution_permitted=False``,
``runner="NONE"``, ``jsr_count=0`` and ``release_eligible=False``. No genuine BIOS execution is
performed or authorised here; genuine $4A execution today stays BLOCKED (no adapter path exists
for slot $4A, and the permanent gate still refuses it).

A permit is explicit about generation and purpose, carries per-run call-count, instruction and
time caps, requires save-data protection, and carries a run-scoped expiry (``not_after``) plus
single-run invalidation. Any missing, malformed, mismatched or expired field denies.

Logs are sanitized: only the slot label, the decision, fixed reason codes and numeric counters
are ever rendered. Permit contents (identifiers, hashes, paths, bytes) are never echoed.

Synthetic inputs only: no emulator, no BIOS, no ROM byte is read.
"""
import argparse
import copy
import math
import sys

try:
    import reference_jsr_gate as _permanent
except ImportError:  # tools/ not on sys.path when imported as tools.reference_4a_gate
    from tools import reference_jsr_gate as _permanent

TARGET_SLOT = 74
TARGET_SLOT_HEX = "$4A"
TARGET_API_ID = "slot-4a"
TARGET_ENTRY = "0xE0DE"
PERMIT_SCHEMA = "oss-pce-cd-bios/reference-4a-permit/v1"
PURPOSE = "R5-Wave1-limited-observation"
DECISION_DENY = "DENY"
DECISION_LIMITED = "LIMITED_OBSERVE"
EXIT_BLOCKED = 3  # repo BLOCKED convention
MAX_CALLS_LIMIT = 16
MAX_INSTRUCTIONS_LIMIT = 1_000_000
MAX_SECONDS_LIMIT = 300

PERMIT_KEYS = frozenset({
    "schema", "slot", "api_id", "entry", "generation", "purpose",
    "max_calls", "max_instructions", "max_seconds",
    "run_id", "not_after", "save_data_protected",
})


def is_limited_observe(decision):
    """Fail-closed check: only the exact string "LIMITED_OBSERVE" counts. Anything else denies."""
    return type(decision) is str and decision == DECISION_LIMITED


def _is_number(value):
    # Finite numbers only: NaN and +/-inf are undecidable and must deny.
    # A non-finite ``not_after`` would otherwise disable run-scoped expiry.
    if type(value) is int:  # ``type(x) is int`` excludes bool by construction
        return True
    return type(value) is float and math.isfinite(value)


def _permit_problems(permit):
    problems = []
    if type(permit) is not dict:
        return ["PERMIT_MALFORMED"]
    keys = set(permit)
    if keys != PERMIT_KEYS:
        # Validate key types before any sorting: mixed-type keys must not raise.
        # Unknown keys are never echoed raw; only the fixed base code is emitted.
        unknown = [key for key in keys if key not in PERMIT_KEYS]
        if unknown:
            problems.append("UNRECOGNIZED_PERMIT_FIELD")
        for key in sorted(PERMIT_KEYS - keys):
            problems.append(f"PERMIT_MISSING_{key}")
        return problems
    if permit["schema"] != PERMIT_SCHEMA:
        problems.append("SCHEMA_MISMATCH")
    if permit["slot"] != TARGET_SLOT_HEX:
        problems.append("SLOT_MISMATCH")
    if permit["api_id"] != TARGET_API_ID:
        problems.append("API_MISMATCH")
    if permit["entry"] != TARGET_ENTRY:
        problems.append("ENTRY_MISMATCH")
    generation = permit["generation"]
    if not (isinstance(generation, str) and generation.strip() and len(generation) <= 64):
        problems.append("GENERATION_EMPTY")
    if permit["purpose"] != PURPOSE:
        problems.append("PURPOSE_MISMATCH")
    max_calls = permit["max_calls"]
    if type(max_calls) is not int or not 1 <= max_calls <= MAX_CALLS_LIMIT:
        problems.append("BUDGET_INVALID")
    max_instructions = permit["max_instructions"]
    if type(max_instructions) is not int or not 1 <= max_instructions <= MAX_INSTRUCTIONS_LIMIT:
        problems.append("BUDGET_INVALID")
    max_seconds = permit["max_seconds"]
    if not _is_number(max_seconds) or not 1 <= max_seconds <= MAX_SECONDS_LIMIT:
        problems.append("BUDGET_INVALID")
    run_id = permit["run_id"]
    if not (isinstance(run_id, str) and run_id.strip() and len(run_id) <= 64):
        problems.append("RUN_ID_EMPTY")
    if not _is_number(permit["not_after"]):
        problems.append("EXPIRY_INVALID")
    if permit["save_data_protected"] is not True:
        problems.append("SAVE_DATA_UNPROTECTED")
    return problems


def evaluate(permit, *, expected_generation, calls_used=0, now=0.0,
             elapsed_seconds=0.0, instructions_executed=0, stack_ok=False):
    """Return the Wave1 verdict for one $4A observation step. Never returns "ALLOWED".

    ``expected_generation`` is the harness generation the permit must name. ``calls_used`` is
    the number of $4A calls already consumed under this permit. ``now`` is compared against the
    permit's run-scoped ``not_after``. ``elapsed_seconds`` / ``instructions_executed`` are the
    current run's consumption. ``stack_ok`` must be exactly True (caller stack verified).
    Every undecidable or over-budget input denies.
    """
    reasons = []
    # The permanent gate must still refuse slot $4A; if it ever allowed, this layer denies
    # rather than bypass it. The committed ledger has no slot-74 record, so this raises.
    try:
        _permanent.require_allowed(TARGET_API_ID)
        reasons.append("PERMANENT_GATE_BYPASS_FORBIDDEN")
    except _permanent.GateRefused as exc:
        message = str(exc)
        if (message.startswith("GATE_LEDGER_UNUSABLE")
                or message.startswith("GATE_TARGET_UNMAPPED")
                or not message.startswith("BLOCKED")):
            reasons.append("PERMANENT_GATE_UNDECIDABLE")
    except Exception:
        reasons.append("PERMANENT_GATE_UNDECIDABLE")
    if permit is None:
        reasons.append("NO_PERMIT")
    else:
        reasons += _permit_problems(permit)
    if not (isinstance(expected_generation, str) and expected_generation.strip()):
        reasons.append("GENERATION_UNDECIDABLE")
    elif isinstance(permit, dict) and permit.get("generation") != expected_generation:
        # Only compared when the permit value is present; a missing/empty generation is
        # already reported as GENERATION_EMPTY above, never echoed back here.
        if "GENERATION_EMPTY" not in reasons and "PERMIT_MISSING_generation" not in reasons:
            reasons.append("GENERATION_MISMATCH")
    max_calls = permit.get("max_calls") if isinstance(permit, dict) else None
    if type(calls_used) is not int or calls_used < 0:
        reasons.append("COUNT_UNDECIDABLE")
    elif type(max_calls) is int and calls_used >= max_calls:
        reasons.append("OVER_COUNT")
    not_after = permit.get("not_after") if isinstance(permit, dict) else None
    if not _is_number(now):
        reasons.append("TIME_UNDECIDABLE")
    elif _is_number(not_after) and now > not_after:
        reasons.append("EXPIRED")
    max_seconds = permit.get("max_seconds") if isinstance(permit, dict) else None
    if not _is_number(elapsed_seconds) or elapsed_seconds < 0:
        reasons.append("TIME_UNDECIDABLE")
    elif _is_number(max_seconds) and elapsed_seconds > max_seconds:
        reasons.append("TIMEOUT_STOP")
    max_instructions = permit.get("max_instructions") if isinstance(permit, dict) else None
    if type(instructions_executed) is not int or instructions_executed < 0:
        reasons.append("COUNT_UNDECIDABLE")
    elif type(max_instructions) is int and instructions_executed > max_instructions:
        reasons.append("INSTRUCTIONS_OVER_BUDGET")
    if stack_ok is not True:
        reasons.append("BAD_STACK_STOP")
    decision = DECISION_DENY if reasons else DECISION_LIMITED
    return {
        "slot": TARGET_SLOT_HEX,
        "candidate_entry": TARGET_ENTRY,
        "decision": decision,
        # Never permission: kept False so the 0/81 permanent ALLOW tally cannot move.
        "execution_permitted": False,
        "runner": "NONE",
        "jsr_count": 0,
        "release_eligible": False,
        "reasons": reasons,
    }


class Wave1Run:
    """Per-run single-use state for one permit. Expiry or ``invalidate()`` denies afterwards."""

    def __init__(self, permit, *, expected_generation, now=0.0):
        # Snapshot the permit so external mutation cannot change budget/deadline.
        self.permit = copy.deepcopy(permit) if isinstance(permit, dict) else permit
        self.expected_generation = expected_generation
        self.start_now = now
        self.calls_used = 0
        self.invalidated = False
        self.stopped = False
        self._terminal = False
        # Track last observed consumption to reject regressions.
        self._last_now = now
        self._last_elapsed = 0.0
        self._last_instructions = 0

    def invalidate(self):
        self.invalidated = True
        self._terminal = True

    def _deny(self, reasons):
        return {
            "slot": TARGET_SLOT_HEX,
            "candidate_entry": TARGET_ENTRY,
            "decision": DECISION_DENY,
            "execution_permitted": False,
            "runner": "NONE",
            "jsr_count": 0,
            "release_eligible": False,
            "reasons": reasons,
        }

    def observe_call(self, *, now=0.0, elapsed_seconds=0.0, instructions_executed=0, stack_ok=False):
        if self._terminal or self.invalidated or self.stopped:
            try:
                _permanent.require_allowed(TARGET_API_ID)
                reasons = ["RUN_STOPPED", "RUN_INVALIDATED", "PERMANENT_GATE_BYPASS_FORBIDDEN"]
            except _permanent.GateRefused as exc:
                message = str(exc)
                if (message.startswith("GATE_LEDGER_UNUSABLE")
                        or message.startswith("GATE_TARGET_UNMAPPED")
                        or not message.startswith("BLOCKED")):
                    reasons = ["RUN_STOPPED", "RUN_INVALIDATED", "PERMANENT_GATE_UNDECIDABLE"]
                else:
                    reasons = ["RUN_STOPPED", "RUN_INVALIDATED"]
            except Exception:
                reasons = ["RUN_STOPPED", "RUN_INVALIDATED", "PERMANENT_GATE_UNDECIDABLE"]
            return self._deny(reasons)

        # Reject time / elapsed / cumulative-instruction regression.
        regression_reasons = []
        if _is_number(now) and now < self._last_now:
            regression_reasons.append("TIME_REGRESSION")
        if _is_number(elapsed_seconds) and elapsed_seconds < self._last_elapsed:
            regression_reasons.append("ELAPSED_REGRESSION")
        if type(instructions_executed) is int and instructions_executed < self._last_instructions:
            regression_reasons.append("INSTRUCTION_REGRESSION")
        if regression_reasons:
            self._terminal = True
            self.stopped = True
            return self._deny(regression_reasons)

        verdict = evaluate(
            self.permit,
            expected_generation=self.expected_generation,
            calls_used=self.calls_used,
            now=now,
            elapsed_seconds=elapsed_seconds,
            instructions_executed=instructions_executed,
            stack_ok=stack_ok,
        )
        stop_reasons = {"TIMEOUT_STOP", "EXPIRED", "INSTRUCTIONS_OVER_BUDGET",
                        "BAD_STACK_STOP", "OVER_COUNT"}
        if stop_reasons & set(verdict.get("reasons", [])):
            self.stopped = True
            self._terminal = True
        if is_limited_observe(verdict["decision"]):
            self.calls_used += 1
            # Update last observed consumption only on accepted observe.
            if _is_number(now):
                self._last_now = now
            if _is_number(elapsed_seconds):
                self._last_elapsed = elapsed_seconds
            if type(instructions_executed) is int:
                self._last_instructions = instructions_executed
        else:
            # Update watermarks even on deny? Track max to reject regression relative to any call.
            if _is_number(now) and now > self._last_now:
                self._last_now = now
            if _is_number(elapsed_seconds) and elapsed_seconds > self._last_elapsed:
                self._last_elapsed = elapsed_seconds
            if type(instructions_executed) is int and instructions_executed > self._last_instructions:
                self._last_instructions = instructions_executed
        return verdict


# Exact fixed-code allowlist for log rendering. Only codes this module itself
# emits are ever rendered; anything else (paths, hashes, bytes,
# attacker-controlled strings, even uppercase-shaped ones) is redacted.
_FIXED_CODES = frozenset({
    "PERMIT_MALFORMED", "SCHEMA_MISMATCH", "SLOT_MISMATCH", "API_MISMATCH",
    "ENTRY_MISMATCH", "GENERATION_EMPTY", "PURPOSE_MISMATCH", "BUDGET_INVALID",
    "RUN_ID_EMPTY", "EXPIRY_INVALID", "SAVE_DATA_UNPROTECTED",
    "PERMANENT_GATE_BYPASS_FORBIDDEN", "PERMANENT_GATE_UNDECIDABLE", "NO_PERMIT",
    "GENERATION_UNDECIDABLE", "GENERATION_MISMATCH", "COUNT_UNDECIDABLE",
    "OVER_COUNT", "TIME_UNDECIDABLE", "EXPIRED", "TIMEOUT_STOP",
    "INSTRUCTIONS_OVER_BUDGET", "BAD_STACK_STOP", "RUN_INVALIDATED", "RUN_STOPPED",
    "TIME_REGRESSION", "ELAPSED_REGRESSION", "INSTRUCTION_REGRESSION",
    "LOG_UNDECIDABLE", "UNRECOGNIZED_PERMIT_FIELD",
})


def _public_code(code):
    """Map one internal reason to its log-safe rendering."""
    if code in _FIXED_CODES:
        return code
    # ``PERMIT_MISSING_<key>`` is safe only when <key> is one of this module's
    # own schema fields; any other suffix is redacted, never echoed.
    if isinstance(code, str) and code.startswith("PERMIT_MISSING_"):
        if code[len("PERMIT_MISSING_"):] in PERMIT_KEYS:
            return code
        return "REDACTED"
    # ``UNRECOGNIZED_PERMIT_FIELD_<key>`` carries a caller-controlled key name,
    # so only the fixed base code is rendered.
    if isinstance(code, str) and code.startswith("UNRECOGNIZED_PERMIT_FIELD"):
        return "UNRECOGNIZED_PERMIT_FIELD"
    return "REDACTED"


def _public_counter(value):
    """Render a call counter, or a fixed placeholder for non-numeric input."""
    if type(value) is int and 0 <= value:
        return str(value)
    return "REDACTED"


def sanitized_summary(verdict, *, calls_used=0, max_calls=0):
    """Render a log line from fixed codes and counters only. Never echoes permit contents."""
    reasons = verdict.get("reasons") if isinstance(verdict, dict) else None
    if not isinstance(reasons, list):
        reasons = ["LOG_UNDECIDABLE"]
    strings = [code for code in reasons if isinstance(code, str)]
    if not strings and reasons:
        strings = ["LOG_UNDECIDABLE"]
    codes = [_public_code(code) for code in strings]
    decision = verdict.get("decision") if isinstance(verdict, dict) else None
    if decision not in (DECISION_DENY, DECISION_LIMITED):
        decision = DECISION_DENY
    return (
        f"slot={TARGET_SLOT_HEX} decision={decision} "
        f"reasons=[{','.join(codes)}] "
        f"calls={_public_counter(calls_used)}/{_public_counter(max_calls)}"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report fail-closed default")
    arguments = parser.parse_args(argv)
    if not arguments.check:
        parser.error("--check is required")
    verdict = evaluate(None, expected_generation="check")
    print(f"BLOCKED: Wave1 $4A gate default {verdict['decision']} "
          f"({', '.join(verdict['reasons'])}); permanent gate untouched")
    print(sanitized_summary(verdict))
    # Unconditional: no exit-0 path exists, so a shell consumer can never read this CLI as allow.
    return EXIT_BLOCKED


if __name__ == "__main__":
    sys.exit(main())
