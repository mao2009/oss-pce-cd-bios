#!/usr/bin/env python3
"""Local Geargrafx reference observer for the private System Card BIOS.

Two observation modes are supported, both driven by the pinned upstream core:

* ``reference-reset-only`` measures the real reset vector state.
* ``slot-1e`` calls the slot-0x1E API entry (EX_GETVER) from a synthetic guest
  stub. It runs ONLY through the guarded C++ probe ``geargrafx_reference_jsr.cpp``,
  which enforces in-core RAM write protection (``Memory::GetMemoryMapWrite``),
  in-core CPU-address write breakpoints, hardware-page isolation and a per
  instruction budget. A post-run empty ``ram_diff`` is never treated as proof.

This adapter is local-only: it links the private BIOS and the GPL core. It is
never bundled, never uploaded and never run in CI.

The slot-1e output of ``jsr_observation()`` is a private-BIOS run record (``reference-observation/v1``).
It is not the V08 observation record: the schema of record for V08 is ``tools/jsr_observation.py``.
That schema accepts REAL_CORE_EXECUTION (pinned core revision, synthetic BIOS) or HOST_FIXTURE provenance,
and records IRQ as OBSERVED or UNKNOWN. The rule that UNKNOWN is not PASS is documented in
docs/173-write-path-inventory.md (V08), not enforced in code: jsr_observation.py checks shape only and
performs no PASS aggregation.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/integration"))
import reference_jsr_gate as G
try:
    import reference_4a_gate as W
except ImportError:  # tools/ not on sys.path when imported as tools....
    from tools import reference_4a_gate as W
from geargrafx_api import compile_probe

SCHEMA = "oss-pce-cd-bios/reference-observation/v1"
JSR_CHECKPOINT = "slot_1e_ex_getver_returned_to_caller"
JSR_STATE_FIELDS = ("a", "x", "y", "p", "sp", "pc")


def validate_jsr_config(config):
    """Reject anything the guarded slot-1e probe cannot safely honour."""
    if config.get("api_id") != "slot-1e":
        raise ValueError("BLOCKED: reference JSR experiment supports only slot-1e")
    budget = config.get("max_instructions")
    if type(budget) is not int or not 4 <= budget <= 1_000_000:
        raise ValueError("BLOCKED: invalid JSR instruction budget")
    allow = config.get("ram_write_allowlist")
    if (type(allow) is not list or len(allow) != 1 or type(allow[0]) is not dict
            or set(allow[0]) != {"start", "end"}):
        raise ValueError("BLOCKED: slot-1e requires exactly one RAM allowlist page interval")
    start, end = allow[0]["start"], allow[0]["end"]
    # slot "$1E" execution environment fixes the RAM write allowlist to page 1
    # ([0x2000, 0x4000)): this is where this core's zero page and stack live.
    if (type(start) is not int or type(end) is not int
            or start != 0x2000 or end != 0x4000):
        raise ValueError("BLOCKED: slot-1e allowlist must be exactly [0x2000, 0x4000)")
    return budget, start, end


def _check_state(state):
    if type(state) is not dict or set(state) != set(JSR_STATE_FIELDS) | {"mpr"}:
        raise ValueError("BLOCKED: JSR probe state has the wrong shape")
    for key in JSR_STATE_FIELDS:
        value = state[key]
        limit = 0xFFFF if key == "pc" else 0xFF
        if type(value) is not int or not 0 <= value <= limit:
            raise ValueError("BLOCKED: JSR probe register out of range")
    mpr = state["mpr"]
    if type(mpr) is not list or len(mpr) != 8 or any(type(x) is not int or not 0 <= x <= 0xFF for x in mpr):
        raise ValueError("BLOCKED: JSR probe MPR snapshot invalid")


def jsr_observation(row):
    """Map a guarded-probe JSON record to a fail-closed observation, or raise BLOCKED."""
    if type(row) is not dict or row.get("mode") != "call":
        raise ValueError("BLOCKED: real-core JSR probe emitted no call record")
    if row.get("status") != "ok":
        raise ValueError(f"BLOCKED: real-core JSR probe rejected the call: {row.get('reason', '')}")
    if row.get("entry_reached") is not True or row.get("returned") is not True:
        raise ValueError("BLOCKED: JSR probe never entered and returned from the slot entry")
    if row.get("detected") is not False:
        raise ValueError("BLOCKED: JSR probe observed a store outside the allowlist")
    _check_state(row.get("before"))
    _check_state(row.get("after"))
    diffs = row.get("ram_diff")
    if type(diffs) is not list:
        raise ValueError("BLOCKED: JSR probe RAM diff missing")
    executed = row.get("instructions_executed")
    if type(executed) is not int or not 0 < executed:
        raise ValueError("BLOCKED: JSR probe instruction count invalid")
    after = row["after"]
    return {
        "schema": SCHEMA, "api_id": "slot-1e", "status": "OBSERVED", "engine": "geargrafx",
        "checkpoint": JSR_CHECKPOINT,
        "registers": {key: after[key] for key in JSR_STATE_FIELDS},
        "mpr": after["mpr"],
        "ram_diff": diffs,
        "instructions_executed": executed,
        "before": row["before"],
        "after": after,
        "call": {"entry_reached": True, "callee_pc": row["callee_pc"], "returned": True},
        "guard": {"detected": False, "status": "no_violation"},
    }


def observe_jsr(config):
    """Call slot 0x1E through the guarded probe; in-core enforcement is mandatory."""
    budget, allow_start, allow_end = validate_jsr_config(config)
    # Execution gate: refuse unless the reference JSR gate allows this slot entry. This runs
    # before the probe is compiled or bios_path is opened; no caller flag can skip it.
    G.require_allowed(config["api_id"])
    # Local probe compilation uses the pinned Geargrafx debugger build, never bundled.
    with tempfile.TemporaryDirectory(prefix="pce-reference-jsr-") as tmp:
        out = Path(tmp)
        probe = compile_probe(out, source_name="geargrafx_reference_jsr.cpp",
                              target_name="reference-jsr-probe")
        (out / "synthetic.bin").write_bytes(bytes(2352 * 32))
        cue = out / "synthetic.cue"
        cue.write_text('FILE "synthetic.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        cp = subprocess.run([str(probe), str(Path(config["bios_path"]).resolve()), str(cue),
                             "0x1e", str(budget), hex(allow_start), hex(allow_end), "call", "0"],
                            capture_output=True, text=True, timeout=60, check=False)
        if cp.returncode or len(cp.stdout) > 1 << 20 or len(cp.stderr) > 1 << 16:
            raise ValueError("BLOCKED: actual Geargrafx JSR probe failed")
        try:
            row = json.loads(cp.stderr)
        except (ValueError, TypeError) as error:
            raise ValueError("BLOCKED: real-core JSR probe emitted no JSON observation") from error
        return jsr_observation(row)


_MISSING = object()

# Per-run state for $4A limited observation, keyed by permit run_id (plus generation).
# This is the only source of consumption/terminal/regression enforcement; the stateless
# W.evaluate below is never used for run enforcement.
_4A_RUNS = {}
_4A_LOCK = threading.RLock()


def _permit_key(permit):
    if not isinstance(permit, dict):
        return None
    run_id = permit.get("run_id")
    if not (isinstance(run_id, str) and run_id.strip()):
        return None
    key = (run_id, permit.get("generation"))
    try:
        hash(key)
    except TypeError:
        return None
    return key


def get_4a_run(config):
    """Return (creating if needed) the Wave1Run state for a $4A observation config.

    On cache hit the current expected_generation and permit must match the
    cached run identity; mismatches are fail-closed (never reuse a run under a
    different identity/permit).
    """
    if not isinstance(config, dict):
        return None
    permit = config.get("permit")
    expected_generation = config.get("expected_generation")
    now = config.get("now", 0.0)
    if not W._is_number(now):
        now = 0.0
    key = _permit_key(permit)
    with _4A_LOCK:
        run = _4A_RUNS.get(key) if key is not None else None
        if run is None:
            run = W.Wave1Run(permit, expected_generation=expected_generation, now=now)
            if key is not None:
                _4A_RUNS[key] = run
            return run
        # Cache hit: revalidate immutable identity and permit contents.
        # Revalidate via canonical gate to reject type-equal but schema-invalid
        # inputs (e.g. True==1, 2==2.0) that dict equality would accept.
        permit_problems = W._permit_problems(permit)
        if permit_problems:
            raise ValueError("BLOCKED: $4A permit invalid on cache hit: " + ", ".join(permit_problems))
        if not isinstance(expected_generation, str) or not expected_generation.strip():
            raise ValueError("BLOCKED: $4A run identity mismatch (expected_generation)")
        if expected_generation != run.expected_generation:
            raise ValueError("BLOCKED: $4A run identity mismatch (expected_generation)")
        if permit != run.permit:
            raise ValueError("BLOCKED: $4A run identity mismatch (permit)")
        return run


def invalidate_4a_run(target=None, **kwargs):
    """Invalidate the per-run state for a permit/config/run. Fail-closed: unknown state is a no-op."""
    with _4A_LOCK:
        run = None
        if isinstance(target, W.Wave1Run):
            run = target
        elif isinstance(target, dict):
            if "permit" in target or "expected_generation" in target:
                run = get_4a_run(target)
            else:
                run = get_4a_run({"permit": target,
                                  "expected_generation": kwargs.get("expected_generation")})
        if run is not None:
            run.invalidate()
        return run


def reset_4a_runs():
    """Clear all per-run $4A state (test helper; not an observation path)."""
    with _4A_LOCK:
        _4A_RUNS.clear()


def observe_4a(config):
    """$4A limited-observation path (slot 0x4A / 74). Never runs the emulator.

    Uses the per-run permit layer (reference_4a_gate.Wave1Run) for consumption,
    expiry, monotonicity, stop and invalidation. Produces no genuine execution:
    runner NONE, jsr_count 0. Unknown or missing telemetry fails closed.
    """
    if not isinstance(config, dict):
        raise ValueError("BLOCKED: $4A observation config malformed")
    if config.get("api_id") != "slot-4a":
        raise ValueError("BLOCKED: $4A observation supports only slot-4a")
    permit = config.get("permit")
    expected_generation = config.get("expected_generation")
    # Missing telemetry must not be masked by defaults: pass non-numeric sentinels so
    # the gate reports TIME_UNDECIDABLE / COUNT_UNDECIDABLE / BAD_STACK_STOP.
    now = config.get("now", _MISSING)
    elapsed_seconds = config.get("elapsed_seconds", _MISSING)
    instructions_executed = config.get("instructions_executed", _MISSING)
    stack_ok = config.get("stack_ok", _MISSING)
    with _4A_LOCK:
        # Optional explicit invalidation request (fail-closed: unknown state no-op).
        if (config.get("invalidate") is True or config.get("invalidate_run") is True
                or config.get("invalidate_permit") is True):
            invalidate_4a_run(config)
        run = get_4a_run(config)
        if run is None:
            run = W.Wave1Run(permit, expected_generation=expected_generation,
                             now=0.0 if not W._is_number(now) else now)
        verdict = run.observe_call(
            now=now,
            elapsed_seconds=elapsed_seconds,
            instructions_executed=instructions_executed,
            stack_ok=stack_ok,
        )
        if not W.is_limited_observe(verdict["decision"]):
            raise ValueError("BLOCKED: $4A limited observation refused: " + ", ".join(verdict.get("reasons", [])))
        max_calls = run.permit.get("max_calls", 0) if isinstance(run.permit, dict) else 0
        return {
            "schema": SCHEMA,
            "api_id": "slot-4a",
            "status": "LIMITED_OBSERVE",
            "engine": "none",
            "checkpoint": "slot_4a_limited_observation_only",
            "execution_permitted": False,
            "runner": "NONE",
            "jsr_count": 0,
            "release_eligible": False,
            "reasons": [],
            "sanitized_summary": W.sanitized_summary(verdict, calls_used=run.calls_used,
                                                      max_calls=max_calls),
        }


def observe(config):
    if not isinstance(config, dict):
        raise ValueError("BLOCKED: observation config malformed")
    # $4A uses the per-run permit layer, not the permanent reference-JSR gate.
    if config.get("api_id") == "slot-4a":
        return observe_4a(config)
    # Gate every branch (slot-1e and reset-only alike) before any dispatch or bios_path access.
    G.require_allowed(config.get("api_id"))
    if config.get("api_id") == "slot-1e":
        return observe_jsr(config)
    if config.get("api_id") != "reference-reset-only":
        raise ValueError("BLOCKED: no reference BIOS API call wrapper exists")
    budget = config.get("max_instructions")
    if type(budget) is not int or not 1 <= budget <= 10_000_000:
        raise ValueError("BLOCKED: invalid step budget")
    # Local probe compilation uses the pinned Geargrafx debugger build, never bundled.
    with tempfile.TemporaryDirectory(prefix="pce-reference-reset-") as tmp:
        out = Path(tmp)
        probe = compile_probe(out, source_name="geargrafx_reference_reset.cpp",
                              target_name="reference-reset-probe")
        (out / "synthetic.bin").write_bytes(bytes(2352 * 32))
        cue = out / "synthetic.cue"
        cue.write_text('FILE "synthetic.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        # The actual C++ probe enforces the budget too; auto means stop after 1 CPU instruction.
        cp = subprocess.run([str(probe), str(Path(config["bios_path"]).resolve()),
                             str(cue), str(budget), "auto"],
                            capture_output=True, text=True, timeout=25, check=False)
        if cp.returncode or len(cp.stdout) > 65536 or len(cp.stderr) > 8192:
            raise ValueError("BLOCKED: actual Geargrafx reference reset probe failed")
        # The core logs to stdout; the probe emits exactly one JSON record on stderr.
        try:
            row = json.loads(cp.stderr)
        except (ValueError, TypeError) as error:
            raise ValueError("BLOCKED: real-core reset probe emitted no JSON observation") from error
        if type(row) is not dict or set(row) != {"checkpoint", "instructions_executed", "registers", "mpr"}:
            raise ValueError("BLOCKED: real-core probe produced wrong shape")
        return {
            "schema": SCHEMA, "api_id": "reference-reset-only",
            "status": "OBSERVED", "engine": "geargrafx",
            "checkpoint": "reset_first_instruction_no_api_callee",
            "registers": row["registers"], "mpr": row["mpr"],
            "ram_diff": [], "instructions_executed": row["instructions_executed"],
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    a = parser.parse_args()
    try:
        config = json.loads(a.config.read_text(encoding="utf-8"))
        result = observe(config)
        print(json.dumps(result, separators=(",", ":")))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"BLOCKED: {type(error).__name__}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
