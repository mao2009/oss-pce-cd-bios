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
from test_staging_select import KNOWN_MAKE_TARGETS  # noqa: E402


def _valid_argv(argv):
    return (isinstance(argv, list) and len(argv) > 0
            and all(isinstance(part, str) and part for part in argv))


def _resolve_argv(command):
    """argv for one effective-plan entry, or None when unexecutable.

    Rendered entries carry argv already; raw {"make": target} entries
    resolve to ["make", target] when the target is a known existing
    target. Anything else is unexecutable (fail-closed, never guessed).
    """
    if not isinstance(command, dict):
        return None
    argv = command.get("argv")
    if _valid_argv(argv):
        return list(argv)
    target = command.get("make")
    if (isinstance(target, str) and target in KNOWN_MAKE_TARGETS
            and len(command) == 1):
        return ["make", target]
    return None


def _plan_commands(plan):
    """The effective command list: `commands` (floor output) preferred,
    legacy `selected` (raw selector output) otherwise."""
    if not isinstance(plan, dict):
        return None
    commands = plan.get("commands", plan.get("selected"))
    return commands if isinstance(commands, list) else None


def execute(plan_path, results_path, require_cc65=True):
    """Run every planned command in order. Returns 0 iff all succeed."""
    with open(plan_path, encoding="utf-8") as fh:
        plan = json.load(fh)
    level = plan.get("level")
    selected = _plan_commands(plan)
    if not isinstance(plan, dict) or not isinstance(selected, list):
        raise ValueError(f"plan {plan_path} has no command list")
    results = {"level": level, "commands": []}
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
