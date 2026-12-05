#!/usr/bin/env python3
"""Advisory public-information hygiene scanner.

Scans text files for generic patterns that may indicate internal operational
or personal-environment information. This is an advisory helper, not a
required CI gate. It intentionally uses generic patterns and does not embed
project-specific personal names or secrets.

Exit code: 0 when no findings (or --advisory, default). 1 when findings and
--strict is set.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Generic patterns only. Do not add real personal names, hostnames, or secrets.
PATTERNS = [
    ("ABS_HOME_PATH", re.compile(r"(?<![A-Za-z0-9_])/home/[A-Za-z0-9_.-]+/")),
    ("ABS_USERS_PATH", re.compile(r"(?<![A-Za-z0-9_])/Users/[A-Za-z0-9_.-]+/")),
    ("WIN_USERS_PATH", re.compile(r"[A-Za-z]:\\\\Users\\\\[A-Za-z0-9_.-]+\\\\")),
    ("TMP_INTERNAL_WS", re.compile(r"(?<![A-Za-z0-9_])/tmp/(?:opencode|claude|agent|pce|g5)-[A-Za-z0-9_.-]+")),
    ("INTERNAL_SESSION_ARTIFACT", re.compile(r"/\.pi/agent/sessions/")),
    ("MODEL_OR_SERVICE_ID", re.compile(r"\b(?:opencode-go/|beam-free|iceman-contributor)\b", re.IGNORECASE)),
    ("RATE_LIMIT_QUOTA", re.compile(r"\b(?:429\b|rate[ -]?limit|quota exhausted|model unavailable)\b", re.IGNORECASE)),
    ("HOST_LOAD_METRIC", re.compile(r"\b(?:load average|CPU使用率|RAM使用|Swap使用|ディスク使用量)\b")),
]

SKIP_DIRS = {".git", "build", "node_modules", "__pycache__"}
SKIP_FILES = {"check_public_hygiene.py"}
TEXT_SUFFIXES = {
    ".md", ".txt", ".py", ".sh", ".yml", ".yaml", ".json", ".toml", ".c", ".h",
    ".s", ".inc", ".cfg", ".html", ".css", ".js", ".ts", ".xml", ".svg",
}
TEXT_NAMES = {"AGENTS.md", "README.md", "CONTRIBUTING.md", "LICENSE", "Makefile"}


def is_text_file(path: Path) -> bool:
    if path.name in TEXT_NAMES or path.suffix.lower() in TEXT_SUFFIXES:
        return True
    return False


def iter_files(paths: list[Path]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        if p.is_file():
            if is_text_file(p):
                out.append(p)
            continue
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if any(part in SKIP_DIRS for part in child.parts):
                    continue
                if child.is_file() and child.name in SKIP_FILES:
                    continue
                if child.is_file() and is_text_file(child):
                    out.append(child)
    return out


def scan_file(path: Path) -> list[tuple[int, str, str]]:
    findings = []
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return findings
    for lineno, line in enumerate(data.splitlines(), 1):
        for name, rx in PATTERNS:
            m = rx.search(line)
            if m:
                snippet = line.strip()
                if len(snippet) > 160:
                    snippet = snippet[:157] + "..."
                findings.append((lineno, name, snippet))
                break
    return findings


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*", default=["."])
    ap.add_argument("--strict", action="store_true", help="exit 1 when findings are present")
    args = ap.parse_args(argv)

    files = iter_files([Path(p) for p in args.paths])
    total = 0
    for path in files:
        for lineno, name, snippet in scan_file(path):
            print(f"{path}:{lineno}: {name}: {snippet}")
            total += 1
    if total:
        print(f"public-hygiene: {total} potential finding(s) (advisory)")
    else:
        print("public-hygiene: no findings")
    if args.strict and total:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
