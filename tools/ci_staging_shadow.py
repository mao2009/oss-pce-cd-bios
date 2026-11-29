"""Shadow-mode CI staging planner (Issue #895, Wave 2 PoC, schema v3).

Read-only helper: given a list of structured change records and a set of
PR labels, compute the verification plan WITHOUT touching any workflow,
Required Check, or existing selector behaviour.

Safety contract (mirrors #895 Phase 1 / Agent C contract):
- Auto level reuses the canonical map (``tools/test_staging_map.json``).
  The canonical loader (``test_staging_select.CanonicalJsonMapLoader``)
  validates the envelope (name/schema_version/base_commit/required_checks/
  static_units_defined/entries/fallback-last) and every entry; any refusal
  -> L3. Only validated maps are matched (exact/exact-list literal, glob
  fnmatch, first match wins, fallback covers everything with L3).
- Change status is explicit: only ``A``/``M`` records receive the map
  verdict; ``D``/``R``/``T``/``unknown``/missing/malformed records,
  lexical-unsafe paths, legacy path-only input (status unverified),
  and oversized input all resolve to L3 (fail-closed).
- effective = max(auto_level, label_level); labels can only escalate.
- L4 (``ci:L4``) is additive-only and never replaces the required level.
- Unknown ``ci:*`` labels force conservative L3 (fail-closed).
- Empty input / diff-fetch failure / planner error -> L3 with reason.
- docs-only fast path is DISABLED: docs-only diffs stay L3 in enforcement.
- Output is labelled PARTIAL_PLAN; a FULL success always requires L3.
- Fingerprint preimage is deterministic JSON with typed field boundaries
  (schema/sha/base/changed/labels/pins) PLUS the classification outcome
  (auto/effective levels), the cap state, and the map
  identity (content hash) or map error state. Advisory identity only:
  different effective plans never share a fingerprint, while ordering and
  ordinary duplicate invariance hold where semantics are equal.

This module is shadow-only: it never edits workflows, never renames
checks, never passes a gate. The canonical selector
(``tools/test_staging_select.py`` + ``tools/test_staging_map.json``)
remains the source of truth; this planner reuses its validation and
classification data as an independent, conservative second opinion for
shadow-mode wiring.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import test_staging_select as CANON  # noqa: E402  (canonical validation reuse)

SCHEMA = "ci-staging-shadow-plan/3"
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


def _map_identity(raw: bytes | None, error: str | None) -> str:
    """Content-bound map identity for the fingerprint preimage."""
    if raw is None:
        return "missing"
    digest = hashlib.sha256(raw).hexdigest()[:16]
    if error is not None:
        return f"invalid:{digest}"
    return f"valid:{digest}"


class _MapError(ValueError):
    """Map failure carrying its fingerprint identity (no reopen)."""

    def __init__(self, message: str, map_id: str):
        super().__init__(message)
        self.map_id = map_id


class MapMissingError(_MapError):
    """The map file cannot be read (missing/unreadable/refused-read)."""


class MapInvalidError(_MapError):
    """The map was refused pre-read or by canonical validation."""


def _load_map_entries(map_path: Path | str = DEFAULT_MAP) -> tuple[list[dict], str, str | None]:
    """Validate via the canonical loader; return (entries, map_id, error).

    Single safely-read snapshot shared by validation, classification and
    identity: the spec is refused pre-read with zero read-API calls when
    it is lexically forbidden (empty/NUL/``..``/``rom`` segment); then
    exactly one canonical safe read
    (``_read_bytes_strict``: symlink final+parents and non-regular files
    refused without reading) provides the bytes that are validated
    (``load_bytes``), classified and hashed. Refused specs are never
    reopened. Raises MapMissingError when unreadable, MapInvalidError
    when the canonical selector would refuse the map. Never accepts a
    map the canonical selector would reject.
    """
    try:
        spec = os.fspath(map_path)
    except (OSError, ValueError, TypeError) as exc:
        raise MapInvalidError(f"refused map spec pre-read ({exc})", "refused") from exc
    if CANON._map_spec_refused_pre_read(spec):
        raise MapInvalidError(
            f"refused map spec pre-read (zero reads): {spec!r}", "refused")
    try:
        raw = CANON._read_bytes_strict(spec, CANON.ROOT)
    except OSError as exc:
        raise MapMissingError(f"canonical map unreadable/refused ({exc})", "missing") from exc
    try:
        CANON.CanonicalJsonMapLoader().load_bytes(raw, source=spec)
    except Exception as exc:  # MapError and any loader refusal -> L3
        raise MapInvalidError(
            f"canonical validation refused map "
            f"(loader {type(exc).__name__})",
            _map_identity(raw, "invalid"),
        ) from exc
    try:
        data = json.loads(raw.decode("utf-8"))
        entries = data["entries"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("no entries")
    except (ValueError, UnicodeDecodeError, KeyError, AttributeError) as exc:
        raise ValueError(f"canonical entries unreadable ({exc})") from exc
    return entries, _map_identity(raw, None), None


def _match_entries(path: str, entries: list[dict]) -> tuple[str, str, dict | None]:
    """First-match-wins over validated canonical entries; no match -> L3."""
    for entry in entries:
        mt = entry["match_type"]
        match = entry["match"]
        if mt == "exact":
            if path == match:
                return entry["level"], str(entry["id"]), entry
        elif mt == "exact-list":
            if path in match:
                return entry["level"], str(entry["id"]), entry
        else:  # glob: fnmatch like the canonical loader
            patterns = [match] if isinstance(match, str) else match
            if any(fnmatch.fnmatchcase(path, p) for p in patterns):
                return entry["level"], str(entry["id"]), entry
    return "L3", "no-match", None


_COMMAND_ARRAYS = ("host", "integration_scripts", "dev_targets", "static_units")


def _entry_has_commands(entry: dict | None) -> bool:
    """True when the validated entry selects at least one command.

    Exactly mirrors converted-command emptiness: ``_convert_tests`` only
    appends from these four arrays (plus a conditional ``make check``
    when ``static_units`` is non-empty), so all-empty arrays mean zero
    converted commands and a 0-command L0-L2 classification that
    canonical ``select()`` escalates to L3.
    """
    if not isinstance(entry, dict):
        return False
    tests = entry.get("tests")
    if not isinstance(tests, dict):
        return False
    for key in _COMMAND_ARRAYS:
        items = tests.get(key)
        if not isinstance(items, list):
            return False
        if len(items) > 0:
            return True
    return False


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
    level, entry_id, entry = _match_entries(path, entries)
    if level in ("L1", "L2") and not _entry_has_commands(entry):
        # Canonical select() escalates a 0-command L0-L2 classification to
        # L3 (an empty selection is never PASS); L3 entries may
        # legitimately list zero commands. Converted-command emptiness is
        # exactly all-four-tests-arrays empty (see _convert_tests), and
        # the entry shape was validated canonically above.
        return ("L3", f"{status} {path!r}: canonical {entry_id} selects "
                "zero verification commands -> L3")
    if level == "L4":
        # The map's L4 entry marks extended-only scope; for the required
        # plan it is enforced as L3 (L4 never substitutes).
        return "L3", f"{status} {path!r}: canonical {entry_id} (L4 scope) -> L3 plan"
    return level, f"{status} {path!r}: canonical {entry_id} -> {level}"


def _evaluate(
    changed: list, map_path: Path | str = DEFAULT_MAP
) -> dict:
    """Evaluate once; returns everything the plan and fingerprint need."""
    records, problems = normalize_changed(changed)
    raw_count = len(records)
    try:
        entries, map_id, _ = _load_map_entries(map_path)
        map_error: str | None = None
    except MapMissingError as exc:
        return {
            "auto_level": "L3",
            "reasons": [f"{exc}: fail-closed L3"],
            "records": records,
            "raw_count": raw_count,
            "capped": False,
            "map_id": exc.map_id,
            "map_error": "MapMissing",
        }
    except MapInvalidError as exc:
        return {
            "auto_level": "L3",
            "reasons": [f"{exc}: fail-closed L3"],
            "records": records,
            "raw_count": raw_count,
            "capped": False,
            "map_id": exc.map_id,
            "map_error": "MapInvalid",
        }
    if not records:
        return {
            "auto_level": "L3",
            "reasons": ["empty change list (diff-fetch failure or no diff): fail-closed L3"],
            "records": records,
            "raw_count": raw_count,
            "capped": False,
            "map_id": map_id,
            "map_error": None,
        }
    if raw_count > MAX_RECORDS:
        return {
            "auto_level": "L3",
            "reasons": [f"{raw_count} records exceed cap {MAX_RECORDS}: fail-closed L3"],
            "records": records,
            "raw_count": raw_count,
            "capped": True,
            "map_id": map_id,
            "map_error": None,
        }
    reasons = list(problems)
    level = "L0"
    for record in records:
        rec_level, reason = _record_level(record, entries)
        reasons.append(reason)
        level = _max_level(level, rec_level)
    if level == "L0":
        # Only reachable when every record resolved below L1; docs-only
        # fast path is disabled so enforcement stays L3.
        return {
            "auto_level": "L3",
            "reasons": reasons + ["docs-only fast path disabled by safety invariant: L3"],
            "records": records,
            "raw_count": raw_count,
            "capped": False,
            "map_id": map_id,
            "map_error": None,
        }
    return {
        "auto_level": level,
        "reasons": reasons,
        "records": records,
        "raw_count": raw_count,
        "capped": False,
        "map_id": map_id,
        "map_error": None,
    }


def classify_auto(
    changed: list, map_path: Path | str = DEFAULT_MAP
) -> tuple[str, list[str]]:
    """Conservative auto level for a change list.

    Returns (level, reasons). Empty input, oversized input, map failure or
    refusal, and every unverifiable record resolve to L3 (fail-closed).
    """
    if not isinstance(changed, list):
        return "L3", ["non-list change input: fail-closed L3"]
    if len(changed) > MAX_RECORDS:
        return "L3", [f"{len(changed)} records exceed cap {MAX_RECORDS}: fail-closed L3"]
    ev = _evaluate(changed, map_path=map_path)
    return ev["auto_level"], ev["reasons"]


def _fingerprint(
    sha: str,
    base: str,
    records: list[dict],
    labels: list[str],
    auto_level: str,
    effective_level: str,
    capped: bool,
    map_id: str,
    map_error: str | None,
) -> str:
    """Deterministic advisory-plan identity (typed JSON preimage, schema v3).

    Field boundaries are structural (JSON keys/array lengths). The outcome
    (auto/effective levels), the cap state, and the map identity/error are
    bound alongside the normalized records, so different effective plans
    never share a fingerprint while ordering and ordinary duplicate
    invariance hold where semantics are equal. The raw record count is
    reported in the plan but excluded from the preimage: below-cap
    duplicates do not change the outcome and must keep their identity.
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
        "auto_level": auto_level,
        "effective_level": effective_level,
        "capped": bool(capped),
        "map_id": str(map_id),
        "map_error": (None if map_error is None else str(map_error)),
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
    if not isinstance(changed, list):
        ev = {
            "auto_level": "L3",
            "reasons": ["non-list change input: fail-closed L3"],
            "records": [],
            "raw_count": 0,
            "capped": False,
            "map_id": "missing",
            "map_error": "TypeError",
        }
    else:
        ev = _evaluate(changed, map_path=map_path)
    auto_level = ev["auto_level"]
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
    reasons = list(ev["reasons"])
    if label_hits:
        reasons.append(f"escalating labels: {sorted(set(label_hits))} -> {label_level}")
    if extended_additive:
        reasons.append("ci:L4 present: additive extended verification only (never a substitute)")
    if unknown_labels:
        reasons.append(f"unknown ci labels {sorted(set(unknown_labels))}: fail-closed L3")
    if refusals:
        reasons.extend(refusals)
    if ev["map_error"] is not None:
        reasons.append(f"map state: {ev['map_error']} (identity {ev['map_id']})")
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
        "fingerprint": _fingerprint(
            sha, base, ev["records"], [str(l) for l in labels],
            auto_level, effective, ev["capped"],
            ev["map_id"], ev["map_error"],
        ),
        "partial": True,
        "full_required": "L3",
        "pins": dict(PINS),
        "planner_error": False,
        "map_id": ev["map_id"],
        "map_error": ev["map_error"],
        "raw_count": ev["raw_count"],
        "capped": ev["capped"],
    }


def fail_closed_plan(error: str, sha: str, base: str) -> dict:
    """L3 plan emitted when the planner itself cannot compute (never blocks CI)."""
    p = plan([], [], sha=sha, base=base)
    p["planner_error"] = True
    p["reasons"] = [f"planner error ({error}): fail-closed L3"] + p["reasons"]
    return p


def _read_cli_input_text(source: str) -> str:
    """Read CLI file input through the canonical safe boundary (once).

    ``"-"`` reads stdin. Otherwise the spec is refused pre-read with
    zero read-API calls when lexically forbidden (empty/NUL/``..``/``rom``
    segment); exactly one canonical safe read follows (``_read_bytes_strict``:
    symlink final+parents and non-regular files refused without reading);
    the safe bytes are decoded once as UTF-8. Any refusal or decode
    failure raises ValueError, which the caller turns into fail-closed
    L3 (never a partial read, never a reopen).
    """
    if source == "-":
        return sys.stdin.read()
    if CANON._map_spec_refused_pre_read(source):
        raise ValueError(f"refused CLI input spec pre-read (zero reads): {source!r}")
    try:
        raw = CANON._read_bytes_strict(source, CANON.ROOT)
    except OSError as exc:
        raise ValueError(f"CLI input unreadable/refused ({exc})") from exc
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"CLI input is not UTF-8 ({exc})") from exc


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
            blob = _read_cli_input_text(args.records)
            changed = json.loads(blob)
            if not isinstance(changed, list):
                raise ValueError("records input must be a JSON list")
        elif args.files is not None:
            text = _read_cli_input_text(args.files)
            changed = [ln.strip() for ln in text.splitlines() if ln.strip()]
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
