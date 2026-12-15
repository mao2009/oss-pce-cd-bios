#!/usr/bin/env python3
"""Exit-code-aware wrapper for the pinned documentation-analyzer (Issue #1239, review C-01).

`documentation-analyzer check` uses exit 0 for a clean run, exit 1 for rule
violations, and exit 2 for a configuration or analysis error. A workflow shell
cannot read the analyzer status directly: the repository artifact guard refuses
`$?` (it reads as a glob beside a variable) and array expansions in `run:`
text, and working around that with obfuscation would defeat the guard. This
reviewed helper runs the analyzer with `subprocess`, keeps the real return code,
and branches on it explicitly:

| analyzer exit | condition                          | helper exit |
| ------------- | ---------------------------------- | ----------- |
| 0             | no diagnostics                     | 0           |
| 1             | stdout is a JSON array (diagnostics)| 0 (informational) |
| 1             | stdout is missing or not an array   | 2 (failure) |
| 2             | configuration/analysis error       | 2 (failure) |
| any other     | abnormal termination               | 2 (failure) |

Exit 1 is informational ONLY with a valid diagnostics array: the analyzer
prints an array for rule violations, while a broken run leaves no array. A
failure is never mapped to success.

Known limitation (Issue #1245): the pinned analyzer also reports some execution
problems as exit 1 diagnostics (DOC102 covers git failures and unreadable
obligation content), so an unresolvable `--base` commit is classified as
informational here. This helper cannot distinguish those from real rule
violations without an analyzer-side change.

stdout is written to `--diagnostics-out` (when given), stderr is passed through,
and a Markdown summary is appended to GITHUB_STEP_SUMMARY when that variable is
set. The CLI is:

  doc_contract_ci.py --analyzer PATH --base REV [--root DIR]
                     [--contract FILE] [--trusted-contract FILE]
                     [--diagnostics-out FILE]
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

EXIT_SUCCESS = 0
EXIT_FAILURE = 2   # execution error, unusable diagnostics, or abnormal termination


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Run the documentation analyzer and map its exit code explicitly.")
    parser.add_argument("--analyzer", required=True, help="path to the documentation-analyzer executable")
    parser.add_argument("--root", default=".", help="document root (default: .)")
    parser.add_argument("--contract", default="documentation.contract.json",
                        help="contract file (default: documentation.contract.json)")
    parser.add_argument("--base", required=True, help="diff base revision")
    parser.add_argument("--trusted-contract", help="merge-base contract copy (only when it exists)")
    parser.add_argument("--diagnostics-out", help="file receiving the analyzer stdout (JSON)")
    return parser.parse_args(argv)


def analyzer_command(args):
    command = [args.analyzer, "check", "--root", args.root, "--contract", args.contract,
               "--base", args.base, "--format", "json"]
    if args.trusted_contract:
        command += ["--trusted-contract", args.trusted_contract]
    return command


def parse_diagnostics(text):
    """The diagnostics array, or None when text is not a JSON array."""
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None
    return value if isinstance(value, list) else None


def _cell(value):
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def summary_lines(heading, details, diagnostics=None):
    lines = ["## Documentation contract (non-required)", "", heading, ""]
    lines += details
    if diagnostics is not None:
        lines += ["", "| ID | Path | Line | Message |", "| --- | --- | --- | --- |"]
        for diagnostic in diagnostics:
            if not isinstance(diagnostic, dict):
                lines.append(f"| ? | ? | ? | {_cell(diagnostic)} |")
                continue
            lines.append("| {} | `{}` | {} | {} |".format(
                _cell(diagnostic.get("id")), _cell(diagnostic.get("path")),
                _cell(diagnostic.get("line")), _cell(diagnostic.get("message"))))
    lines.append("")
    return lines


def write_summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n")
    except OSError as error:
        print(f"doc_contract_ci: cannot write GITHUB_STEP_SUMMARY: {error}", file=sys.stderr)


def write_diagnostics(path, text):
    if not path:
        return
    try:
        Path(path).write_text(text, encoding="utf-8")
    except OSError as error:
        print(f"doc_contract_ci: cannot write diagnostics to {path}: {error}", file=sys.stderr)


def main(argv=None):
    args = parse_args(argv)
    try:
        completed = subprocess.run(analyzer_command(args), capture_output=True, text=True)
    except OSError as error:
        message = f"documentation-analyzer execution error: cannot run {args.analyzer}: {error}"
        print(message, file=sys.stderr)
        write_summary(summary_lines("**Result:** execution error (the analyzer could not be started).", []))
        return EXIT_FAILURE

    write_diagnostics(args.diagnostics_out, completed.stdout)
    if completed.stderr:
        sys.stderr.write(completed.stderr)

    code = completed.returncode
    if code == 0:
        print("documentation contract: no diagnostics (analyzer exit 0)")
        write_summary(summary_lines(
            "**Result:** no diagnostics (analyzer exit 0).",
            ["This check is non-required and does not gate merges."]))
        return EXIT_SUCCESS
    if code == 1:
        diagnostics = parse_diagnostics(completed.stdout)
        if diagnostics is None:
            message = ("documentation-analyzer execution error: exit 1 without a valid diagnostics JSON array "
                       "(exit 1 is informational only when stdout is a JSON array)")
            print(message, file=sys.stderr)
            write_summary(summary_lines(
                "**Result:** execution error (exit 1 without a valid diagnostics JSON array).",
                ["Exit 1 is informational only with a JSON array; see the job log."]))
            return EXIT_FAILURE
        print(f"documentation contract: {len(diagnostics)} diagnostic(s) "
              "(informational, non-blocking; analyzer exit 1 with a valid JSON array)")
        write_summary(summary_lines(
            f"**Result:** {len(diagnostics)} diagnostic(s) (informational; this check does not gate merges).",
            [], diagnostics))
        return EXIT_SUCCESS
    if code == 2:
        message = "documentation-analyzer execution error (exit 2: configuration or analysis error)"
        print(message, file=sys.stderr)
        write_summary(summary_lines("**Result:** execution error (exit 2).",
                                    ["The analyzer reported a configuration or analysis error; see the job log."]))
        return EXIT_FAILURE
    message = f"documentation-analyzer abnormal termination (exit {code})"
    print(message, file=sys.stderr)
    write_summary(summary_lines(f"**Result:** abnormal termination (exit {code}).",
                                ["The analyzer did not report a supported status; see the job log."]))
    return EXIT_FAILURE


if __name__ == "__main__":
    sys.exit(main())
