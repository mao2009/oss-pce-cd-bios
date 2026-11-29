"""Shadow-mode CI staging planner (Issue #895, Wave 2 PoC, schema v2).

Read-only helper: given a list of structured change records and a set of
PR labels, compute the verification plan WITHOUT touching any workflow,
Required Check, or existing selector behaviour.

Safety contract (mirrors #895 Phase 1 / Agent C contract):
- Auto level reuses the canonical map (``tools/test_staging_map.json``):
  exact/exact-list match literally, glob via fnmatch, first match wins,
  fallback covers everything with L3. Map load failure -> L3.
- Change status is explicit: only ``A``/``M`` records receive the map
  verdict; ``D``/``R``/``T``/``unknown``/missing/malformed records,
  lexical-unsafe paths, and legacy path-only input (status unverified)
  all resolve to L3 (fail-closed).
- effective = max(auto_level, label_level); labels can only escalate.
- L4 (``ci:L4``) is additive-only and never replaces the required level.
- Unknown ``ci:*`` labels force conservative L3 (fail-closed).
- Empty input / diff-fetch failure / planner error -> L3 with reason.
- docs-only fast path is DISABLED: docs-only diffs stay L3 in enforcement.
- Output is labelled PARTIAL_PLAN; a FULL success always requires L3.
- Fingerprint preimage is deterministic JSON with typed field boundaries
  (schema/sha/base/changed/labels/pins); it identifies an advisory plan,
  never trusted FULL evidence.

This module is shadow-only: it never edits workflows, never renames
checks, never passes a gate. The canonical selector
(``tools/test_staging_select.py`` + ``tools/test_staging_map.json``)
remains the source of truth; this planner reuses its classification data
as an independent, conservative second opinion for shadow-mode wiring.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "ci-staging-shadow-plan/2"
DEFAULT_MAP = ROOT / "tools" / "test_staging_map.json"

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

# Statuses whose content verdict comes from the canonical map. Every other
# status (deletion, rename, type change, unknown, missing, malformed) is
# fail-closed L3.
CONTENT_STATUSES = frozenset({"A", "M"})

# Hard cap against pathological diffs: exceeding it is L3, never truncation.
MAX_RECORDS = 10000

# Pins mirrored from tools/dependencies.json (informational; this planner
# does not verify toolchains, it records what it assumed).
PINS = {
    "cc65": "71746c829e77f74c2b601a7d16821170c2610df3",
    "geargrafx": "b49ae82a012eade566d72e9d61c9d95a5caa4da3",
    "actionlint": "v1.7.7",
}


def _max_level(a: str, b: str) -> str:
    return a if ORDER[a] >= ORDER[b] else b


def _load_map_entries(map_path: Path | str = DEFAULT_MAP) -> list[dict]:
    """Load canonical entries in order; raise ValueError when unusable."""
    try:
        raw = Path(map_path).read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"canonical map unreadable ({exc})") from exc
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("canonical map has no entries")
    checked = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"canonical entry #{index} is not an object")
        for key in ("id", "match_type", "match", "level"):
            if key not in entry:
                raise ValueError(f"canonical entry #{index} lacks {key!r}")
        if entry["match_type"] not in ("exact", "exact-list", "glob"):
            raise ValueError(
                f"canonical entry #{index} has unknown match_type "
                f"{entry['match_type']!r}"
            )
        if entry["level"] not in ORDER and entry["level"] != "L4":
            raise ValueError(
                f"canonical entry #{index} has unknown level {entry['level']!r}"
            )
        match = entry["match"]
        if entry["match_type"] == "exact" and not isinstance(match, str):
            raise ValueError(f"canonical entry #{index} exact needs a string")
        if entry["match_type"] == "exact-list" and (
            not isinstance(match, list) or not all(isinstance(m, str) for m in match)
        ):
            raise ValueError(f"canonical entry #{index} exact-list needs strings")
        if entry["match_type"] == "glob" and not (
            isinstance(match, str)
            or (isinstance(match, list) and all(isinstance(m, str) for m in match))
        ):
            raise ValueError(f"canonical entry #{index} glob needs a string list")
        checked.append(entry)
    return checked


def _match_entries(path: str, entries: list[dict]) -> tuple[str, str]:
    """First-match-wins over canonical entries; no match -> L3."""
    for entry in entries:
        mt = entry["match_type"]
        match = entry["match"]
        if mt == "exact":
            if path == match:
                return entry["level"], str(entry["id"])
        elif mt == "exact-list":
            if path in match:
                return entry["level"], str(entry["id"])
        else:  # glob: fnmatch like the canonical loader
            patterns = [match] if isinstance(match, str) else match
            if any(fnmatch.fnmatchcase(path, p) for p in patterns):
                return entry["level"], str(entry["id"])
    return "L3", "no-match"


def _lexical_ok(path: str) -> bool:
    """Reject paths that cannot be safely matched (absolute, dotdot, NUL)."""
    if not path or not isinstance(path, str):
        return False
    if "\0" in path:
        return False
    if path.startswith("/") or path.startswith("\\"):
        return False
    parts = path.replace("\\", "/").split("/")
    if any(p == ".." for p in parts):
        return False
    return True


def normalize_changed(changed: list) -> tuple[list[dict], list[str]]:
    """Normalize mixed input to typed records.

    Accepts ``{"status","path"[,"orig"]}`` dicts (structured records) and
    legacy bare path strings (status unverified -> ``unknown``). Returns
    (records, problems); malformed entries become L3 records with the
    problem recorded, never an exception.
    """
    records: list[dict] = []
    problems: list[str] = []
    for index, item in enumerate(changed):
        if isinstance(item, str):
            records.append({"status": "unknown", "path": item, "orig": None})
        elif isinstance(item, dict):
            status = item.get("status", "unknown")
            path = item.get("path")
            orig = item.get("orig")
            if status not in ("A", "M", "D", "R", "T", "unknown"):
                problems.append(f"record #{index}: unknown status {status!r} -> L3")
                status = "unknown"
            if not isinstance(path, str) or not path:
                problems.append(f"record #{index}: missing/empty path -> L3")
                records.append({"status": "unknown", "path": "", "orig": None})
                continue
            if orig is not None and not isinstance(orig, str):
                problems.append(f"record #{index}: malformed orig -> L3")
                records.append({"status": "unknown", "path": path, "orig": None})
                continue
            records.append({"status": status, "path": path, "orig": orig})
        else:
            problems.append(f"record #{index}: malformed {type(item).__name__} -> L3")
            records.append({"status": "unknown", "path": "", "orig": None})
    return records, problems


def _record_level(record: dict, entries: list[dict]) -> tuple[str, str]:
    status, path = record["status"], record["path"]
    if status not in CONTENT_STATUSES:
        if not path:
            return "L3", "malformed/missing path record: fail-closed L3"
        return "L3", f"{status} {path!r}: non-content status -> L3"
    if not _lexical_ok(path):
        return "L3", f"lexically unsafe path {path!r}: fail-closed L3"
    level, entry_id = _match_entries(path, entries)
    if level == "L4":
        # The map's L4 entry marks extended-only scope; for the required
        # plan it is enforced as L3 (L4 never substitutes).
        return "L3", f"{status} {path!r}: canonical {entry_id} (L4 scope) -> L3 plan"
    return level, f"{status} {path!r}: canonical {entry_id} -> {level}"


def classify_auto(
    changed: list, map_path: Path | str = DEFAULT_MAP
) -> tuple[str, list[str]]:
    """Conservative auto level for a change list.

    Returns (level, reasons). Empty input, oversized input, map failure,
    and every unverifiable record resolve to L3 (fail-closed).
    """
    if not changed:
        return "L3", ["empty change list (diff-fetch failure or no diff): fail-closed L3"]
    if len(changed) > MAX_RECORDS:
        return "L3", [f"{len(changed)} records exceed cap {MAX_RECORDS}: fail-closed L3"]
    try:
        entries = _load_map_entries(map_path)
    except ValueError as exc:
        return "L3", [f"{exc}: fail-closed L3"]
    records, problems = normalize_changed(changed)
    reasons = list(problems)
    level = "L0"
    for record in records:
        rec_level, reason = _record_level(record, entries)
        reasons.append(reason)
        level = _max_level(level, rec_level)
    if level == "L0":
        # Only reachable when every record resolved below L1; docs-only
        # fast path is disabled so enforcement stays L3.
        return "L3", reasons + ["docs-only fast path disabled by safety invariant: L3"]
    return level, reasons


def _fingerprint(
    sha: str, base: str, records: list[dict], labels: list[str]
) -> str:
    """Deterministic advisory-plan identity (typed JSON preimage, B3).

    Field boundaries are structural (JSON keys/array lengths), so
    ``changed=[\"a\"]+labels=[\"z\"]`` can never collide with
    ``changed=[\"a\",\"z\"]+labels=[]``. Newlines, tabs, ordering, and
    duplicates in the input cannot cross field boundaries; records are
    normalized and sorted, labels sorted and deduped.
    """
    norm = sorted(
        {
            (
                str(r.get("status", "unknown")),
                str(r.get("path", "")),
                "" if r.get("orig") is None else str(r.get("orig")),
            )
            for r in records
            if isinstance(r, dict)
        }
    )
    preimage = {
        "schema": SCHEMA,
        "sha": str(sha),
        "base": str(base),
        "changed": [
            {"status": s, "path": p, "orig": (o if o != "" else None)}
            for (s, p, o) in norm
        ],
        "labels": sorted({str(l) for l in labels}),
        "pins": dict(PINS),
    }
    blob = json.dumps(preimage, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:32]


def plan(
    changed: list,
    labels: list[str],
    sha: str = "unknown",
    base: str = "origin/main",
    map_path: Path | str = DEFAULT_MAP,
) -> dict:
    """Build the shadow plan dict (pure function, no I/O besides the map)."""
    auto_level, auto_reasons = classify_auto(changed, map_path=map_path)
    records, _ = normalize_changed(changed)
    label_level = "L0"
    label_hits: list[str] = []
    unknown_labels: list[str] = []
    extended_additive = False
    for lab in labels:
        lab = lab.strip() if isinstance(lab, str) else ""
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
    return {
        "schema": SCHEMA,
        "tool": "tools/ci_staging_shadow.py",
        "sha": str(sha),
        "base": str(base),
        "auto_level": auto_level,
        "label_level": label_level,
        "effective_level": effective,
        "extended_additive": extended_additive,
        "unknown_labels": sorted(set(unknown_labels)),
        "refusals": refusals,
        "reasons": reasons,
        "fingerprint": _fingerprint(sha, base, records, [str(l) for l in labels]),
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
    ap.add_argument("--files", default=None, help="file with one changed path per line ('-'=stdin; status unverified -> L3)")
    ap.add_argument("--records", default=None, help="JSON file (or '-' stdin) with a list of {status,path[,orig]} records")
    ap.add_argument("--labels", default="", help="comma-separated PR labels")
    ap.add_argument("--sha", default="unknown")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--map", default=str(DEFAULT_MAP), help="canonical map JSON (default tools/test_staging_map.json)")
    ap.add_argument("--json", action="store_true", help="emit compact JSON plan")
    args = ap.parse_args(argv)
    try:
        if args.records is not None:
            blob = sys.stdin.read() if args.records == "-" else Path(args.records).read_text()
            changed = json.loads(blob)
            if not isinstance(changed, list):
                raise ValueError("records input must be a JSON list")
        elif args.files is not None:
            if args.files == "-":
                changed = [ln.strip() for ln in sys.stdin if ln.strip()]
            else:
                changed = [ln.strip() for ln in Path(args.files).read_text().splitlines() if ln.strip()]
        else:
            changed = [ln.strip() for ln in sys.stdin if ln.strip()]
        labels = [l for l in (args.labels.split(",") if args.labels else []) if l.strip()]
        out = plan(changed, labels, sha=args.sha, base=args.base, map_path=args.map)
    except Exception as exc:  # fail-closed: never break the pipeline on planner bugs
        out = fail_closed_plan(f"{type(exc).__name__}: {exc}", args.sha, args.base)
    if args.json:
        print(json.dumps(out))
    else:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
