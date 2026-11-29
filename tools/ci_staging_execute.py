"""Staging executor for the dev fast-feedback workflow (Issue #895).

Runs exactly the command set the shadow selector planned (plan.json from
`test_staging_select.py --json`, possibly narrowed by the label floor in
ci_staging_floor.py). It never invents commands: every argv must come from
the plan, and the plan's own vocabulary (make targets, scripts, unittest
patterns) is the only thing executed. First failure stops the run
(fail-closed); results are printed as a summary and recorded as JSON.

Advisory only: this executor backs the non-Required dev workflow. A GREEN
dev run is never full-regression evidence and never satisfies a Required
check; L3 success here still requires the Required CI matrix.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from test_staging_select import FULL_L3_SEQUENCE  # noqa: E402 (read-only vocabulary)
from ci_staging_commands import is_canonical_argv, resolve_argv  # noqa: E402 (shared R2-2 contract)
from ci_staging_commands import _allowed_make_targets  # noqa: E402 (same vocabulary)


def _valid_argv(argv):
    """Legacy name kept for callers; now the shared canonical check."""
    return is_canonical_argv(argv)


def _resolve_argv(command):
    """argv for one effective-plan entry, or None when unexecutable.

    Shared contract with ci_staging_floor._entry_executable (see
    ci_staging_commands): argv must be exactly one canonical selector
    rendering and match the entry's descriptor keys; raw {"make":
    target} entries resolve to ["make", target] when the target is
    known. Anything else is unexecutable (fail-closed, never guessed).
    """
    return resolve_argv(command)


EFFECTIVE_LEVELS = ("L0", "L1", "L2", "L3")


def _plan_commands(plan):
    """The effective command list: `commands` (floor output) preferred,
    legacy `selected` (raw selector output) otherwise."""
    if not isinstance(plan, dict):
        return None
    commands = plan.get("commands", plan.get("selected"))
    return commands if isinstance(commands, list) else None


def _covered_make_targets(commands):
    """Make targets the command list provably runs (no guessing)."""
    covered = set()
    for command in commands:
        if not isinstance(command, dict):
            continue
        if (isinstance(command.get("make"), str)
                and len(command) == 1
                and command["make"] in _allowed_make_targets()):
            covered.add(command["make"])
        argv = command.get("argv")
        if (_valid_argv(argv) and len(argv) == 2
                and argv[0] == "make"):
            covered.add(argv[1])
    return covered


def validate_handoff(plan, plan_path="plan"):
    """Fail-closed handoff check: (level, commands), or raise ValueError.

    The executed level is the declared effective level (floor output
    `effective_level`, legacy selector output `level`); it must be known.
    The command list must be non-empty (an empty set must never report
    GREEN having run nothing), every entry must be executable without
    guessing, and a declared L3 must cover the canonical full-L3
    sequence (the floor appends at most the manual-only L4 sweep)."""
    if not isinstance(plan, dict):
        raise ValueError(f"plan {plan_path} is not a JSON object")
    level = plan.get("effective_level", plan.get("level"))
    if level not in EFFECTIVE_LEVELS:
        raise ValueError(f"plan {plan_path} declares unknown level "
                         f"{level!r} (fail-closed: not executable)")
    commands = _plan_commands(plan)
    if not isinstance(commands, list) or len(commands) == 0:
        raise ValueError(f"plan {plan_path} has no command list "
                         "(fail-closed: an empty set must never "
                         "report GREEN)")
    # Bad entries are NOT filtered here: the run loop below stops at the
    # first unexecutable entry with a recorded failure and nonzero exit
    # (explicit failure, never a silent drop). Filtering them would hide
    # the mismatch between the declared plan and what actually ran.
    if level == "L3":
        want = {entry["make"] for entry in FULL_L3_SEQUENCE}
        missing = want - _covered_make_targets(commands)
        if missing:
            raise ValueError(f"plan {plan_path} declares L3 but misses "
                             f"{sorted(missing)} (fail-closed: declared "
                             "level must equal the command set)")
    return level, commands


def execute(plan_path, results_path, require_cc65=True):
    """Run every planned command in order. Returns 0 iff all succeed."""
    with open(plan_path, encoding="utf-8") as fh:
        plan = json.load(fh)
    level, selected = validate_handoff(plan, plan_path)
    results = {"level": level, "advisory_only": True, "commands": []}
    code = 0
    for command in selected:
        argv = _resolve_argv(command)
        if argv is None:
            results["commands"].append({"argv": None,
                                       "exit_code": None,
                                       "note": "not an executable entry"})
            code = 1
            break
        env = dict(os.environ)
        if require_cc65:
            env["OSS_PCE_REQUIRE_CC65"] = "1"
        try:
            print(f"+ {' '.join(argv)}", flush=True)
            proc = subprocess.run(argv, env=env, capture_output=True,
                                  text=True, timeout=3600)
            note = (proc.stdout + proc.stderr)[-500:]
            print(f"= exit {proc.returncode} "
                  f"({' '.join(argv)})", flush=True)
            results["commands"].append({"argv": argv,
                                       "exit_code": proc.returncode,
                                       "note": note})
            if proc.returncode != 0:
                code = proc.returncode
                break
        except (OSError, subprocess.SubprocessError) as error:
            results["commands"].append({"argv": argv, "exit_code": None,
                                       "note": f"could not start: {error}"})
            code = 1
            break
    with open(results_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return code


def render(results):
    """Human-readable execution report. Pure function."""
    lines = [f"staging execution (level {results.get('level')}, advisory)"]
    failed = [c for c in results.get("commands", [])
              if c.get("exit_code") != 0]
    for command in results.get("commands", []):
        lines.append(f"- exit {command.get('exit_code')}: "
                     f"{' '.join(command.get('argv') or [])}")
    if failed:
        lines.append(f"FAILED: {len(failed)} command(s) failed; "
                     "stopping at the first failure (fail-closed)")
    else:
        lines.append(f"GREEN: {len(results.get('commands', []))} "
                     "command(s) executed; advisory only, never Required "
                     "evidence")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="selector plan JSON")
    parser.add_argument("--results-out", required=True)
    parser.add_argument("--summary-out", default=None)
    parser.add_argument("--no-require-cc65", action="store_true")
    args = parser.parse_args(argv)
    try:
        code = execute(args.plan, args.results_out,
                       require_cc65=not args.no_require_cc65)
    except (OSError, ValueError) as error:
        print(f"staging execute: invalid plan: {error}", file=sys.stderr)
        return 1
    try:
        with open(args.results_out, encoding="utf-8") as fh:
            results = json.load(fh)
    except (OSError, ValueError):
        results = {"level": "?", "commands": []}
    report = render(results)
    if args.summary_out is not None:
        try:
            with open(args.summary_out, "w", encoding="utf-8") as fh:
                fh.write(report)
        except OSError as error:
            print(f"staging execute: cannot write summary: {error}",
                  file=sys.stderr)
            return 1
    else:
        sys.stdout.write(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
