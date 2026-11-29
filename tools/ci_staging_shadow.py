"""Shadow-mode CI staging planner (Issue #895, Wave 2 PoC).

Read-only helper: given a list of changed files and a set of PR labels,
compute the verification plan WITHOUT touching any workflow, Required
Check, or existing selector behaviour.

Safety contract (mirrors #895 Phase 1 / Agent C contract):
- effective = max(auto_level, label_level); labels can only escalate.
- L4 (``ci:L4``) is additive-only and never replaces the required level.
- Unknown ``ci:*`` labels force conservative L3 (fail-closed).
- Empty input / diff-fetch failure / internal error -> L3 with reason.
- docs-only fast path is DISABLED: docs-only diffs stay L3 in enforcement.
- Output is labelled PARTIAL_PLAN; a FULL success always requires L3.
- Untrusted callers cannot change this file's rules via input: any input
  that is not an explicit escalation is ignored or forces L3.

This module is shadow-only: it never edits workflows, never renames
checks, never passes a gate. The canonical selector
(``tools/test_staging_select.py`` + ``tools/test_staging_map.json``)
remains the source of truth; this planner is an independent,
conservative second opinion used to validate shadow-mode wiring.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "ci-staging-shadow-plan/1"

ORDER = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}
LEVELS = tuple(ORDER)
KNOWN_LABELS = {
    "ci:L0": "L0",
    "ci:L1": "L1",
    "ci:L2": "L2",
    "ci:L3": "L3",
    "ci:full": "L3",
}
ADDITIVE_LABEL = "ci:L4"

# Pins mirrored from tools/dependencies.json (informational; planner does
# not verify toolchains, it only records what it assumed).
PINS = {
    "cc65": "71746c829e77f74c2b601a7d16821170c2610df3",
    "geargrafx": "b49ae82a012eade566d72e9d61c9d95a5caa4da3",
    "actionlint": "v1.7.7",
}

# Path classes that ALWAYS force L3 (shared/safety-relevant surface).
_L3_PREFIXES = (
    ".github/",
    "tools/test_staging",
    "tools/artifact_guard",
    "tools/setup.py",
    "tools/dependencies.json",
    "tools/environment.py",
    "Makefile",
)
_L3_SUBSTRINGS = (
    "guard",
    "abi",
    "provenance",
    "allowlist",
    "denylist",
)


def _max_level(a: str, b: str) -> str:
    return a if ORDER[a] >= ORDER[b] else b


def classify_auto(changed: list[str]) -> tuple[str, list[str]]:
    """Conservative auto level for a changed-file list.

    Returns (level, reasons). Empty list -> L3 (diff failure fail-closed).
    """
    if not changed:
        return "L3", ["empty file list (diff-fetch failure or no diff): fail-closed L3"]
    reasons: list[str] = []
    level = "L0"
    for raw in changed:
        f = raw.strip()
        if not f:
            continue
        # Deletion/rename markers from `git diff --name-status` style input.
        if "\t" in f or " -> " in f:
            return "L3", [f"rename/delete marker {f!r}: conservative L3"]
        low = f.lower()
        if f.startswith(_L3_PREFIXES) or any(s in low for s in _L3_SUBSTRINGS):
            return "L3", [f"shared/safety-relevant path {f!r}: conservative L3"]
        if f.startswith(("docs/", "site/", "assets/")) or f.endswith((".md", ".txt", ".rst")):
            reasons.append(f"docs-only path {f!r} (fast path DISABLED: enforcement stays L3)")
            level = _max_level(level, "L3")
        elif f.startswith("tests/host/") or f.startswith("src/"):
            reasons.append(f"module-scoped path {f!r}: at least L1")
            level = _max_level(level, "L1")
        elif f.startswith(("tests/integration/", "tests/", "scripts/", "tools/", "spec/")):
            reasons.append(f"impact-scope path {f!r}: at least L2")
            level = _max_level(level, "L2")
        else:
            return "L3", [f"unclassified path {f!r}: conservative L3"]
    if not reasons:
        return "L3", ["no classifiable entries: fail-closed L3"]
    # docs-only fast path is disabled: any docs-only content forces L3 here.
    if level == "L0":
        return "L3", reasons + ["docs-only fast path disabled by safety invariant: L3"]
    return level, reasons


def plan(
    changed: list[str],
    labels: list[str],
    sha: str = "unknown",
    base: str = "origin/main",
) -> dict:
    """Build the shadow plan dict (pure function, no I/O)."""
    auto_level, auto_reasons = classify_auto(changed)
    label_level = "L0"
    label_hits: list[str] = []
    unknown_labels: list[str] = []
    extended_additive = False
    for lab in labels:
        lab = lab.strip()
        if not lab:
            continue
        if lab == ADDITIVE_LABEL:
            extended_additive = True
            continue
        if lab in KNOWN_LABELS:
            label_hits.append(lab)
            label_level = _max_level(label_level, KNOWN_LABELS[lab])
        elif lab.startswith("ci:"):
            unknown_labels.append(lab)
    refusals: list[str] = []
    if ORDER.get(label_level, 0) < ORDER[auto_level] and label_hits:
        refusals.append(
            f"label max {label_level} below auto {auto_level}: downgrade refused"
        )
    effective = _max_level(auto_level, label_level)
    if unknown_labels:
        effective = "L3"
    reasons = list(auto_reasons)
    if label_hits:
        reasons.append(f"escalating labels: {sorted(set(label_hits))} -> {label_level}")
    if extended_additive:
        reasons.append("ci:L4 present: additive extended verification only (never a substitute)")
    if unknown_labels:
        reasons.append(f"unknown ci labels {sorted(set(unknown_labels))}: fail-closed L3")
    if refusals:
        reasons.extend(refusals)
    fingerprint_src = "\n".join(
        [sha, base, *sorted(changed), *sorted(labels)]
    )
    fingerprint = hashlib.sha256(fingerprint_src.encode()).hexdigest()[:32]
    return {
        "schema": SCHEMA,
        "tool": "tools/ci_staging_shadow.py",
        "sha": sha,
        "base": base,
        "auto_level": auto_level,
        "label_level": label_level,
        "effective_level": effective,
        "extended_additive": extended_additive,
        "unknown_labels": sorted(set(unknown_labels)),
        "refusals": refusals,
        "reasons": reasons,
        "fingerprint": fingerprint,
        "partial": True,
        "full_required": "L3",
        "pins": dict(PINS),
        "planner_error": False,
    }


def fail_closed_plan(error: str, sha: str, base: str) -> dict:
    """L3 plan emitted when the planner itself cannot compute (never blocks CI)."""
    p = plan([], [], sha=sha, base=base)
    p["planner_error"] = True
    p["reasons"] = [f"planner error ({error}): fail-closed L3"] + p["reasons"]
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Shadow-mode CI staging planner (#895 PoC).")
    ap.add_argument("--files", default="-", help="file with one changed path per line ('-'=stdin)")
    ap.add_argument("--labels", default="", help="comma-separated PR labels")
    ap.add_argument("--sha", default="unknown")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--json", action="store_true", help="emit compact JSON plan")
    args = ap.parse_args(argv)
    try:
        if args.files == "-":
            changed = [ln.strip() for ln in sys.stdin if ln.strip()]
        else:
            changed = [ln.strip() for ln in Path(args.files).read_text().splitlines() if ln.strip()]
        labels = [l for l in (args.labels.split(",") if args.labels else []) if l.strip()]
        out = plan(changed, labels, sha=args.sha, base=args.base)
    except Exception as exc:  # fail-closed: never break the pipeline on planner bugs
        out = fail_closed_plan(f"{type(exc).__name__}: {exc}", args.sha, args.base)
    if args.json:
        print(json.dumps(out))
    else:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
