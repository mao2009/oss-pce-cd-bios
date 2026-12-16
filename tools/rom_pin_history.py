#!/usr/bin/env python3
"""Validate the append-only ROM pin generation history in spec/rom_pin_history.json.

`spec/rom_pins.json` remains the sole approval authority for a ROM pin. This
tool reads the history sidecar, validates its structure, and (optionally)
cross-checks it against the manifest to flag inconsistent evidence. It never
writes either file and has no code path that can approve or update a pin.

Each pin id maps to an append-only list of generation records. One record
describes one measured/approved pin identity (`pin_sha256`). The nine
generation concepts are kept in separate fields and are never inferred from
one another; a value that cannot be established is `null` with an
`unknown_reasons` entry instead of a guess.

Usage:
  python3 tools/rom_pin_history.py [--history PATH] [--manifest PATH]

Exit status: 0 when the history is structurally valid (inconsistencies with
the manifest are reported as warnings), 1 when it is invalid.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HISTORY = ROOT / "spec" / "rom_pin_history.json"
DEFAULT_MANIFEST = ROOT / "spec" / "rom_pins.json"
SCHEMA = "pce-rom-pin-history-v1"
MANIFEST_SCHEMA = "pce-rom-pins-v1"

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

RECORD_FIELDS = {
    "pin_sha256",
    "initial_manifest_lineage",
    "build_source_commit",
    "generation_conditions",
    "pin_registration_commit",
    "owner_approval",
    "main_sync_commits",
    "actual_merge_target_head",
    "integration_commit",
    "unknown_reasons",
}
GENERATION_FIELDS = {
    "config",
    "procedure",
    "pinned_cc65",
    "cc65_revision",
    "working_tree_dirty",
}
APPROVAL_FIELDS = {
    "target_head",
    "comment_url",
    "approved_sha256",
    "ruling_date",
}

# Every concept that may be unknown, and therefore may carry a reason.
REASON_PATHS = {
    "initial_manifest_lineage",
    "build_source_commit",
    "generation_conditions",
    "generation_conditions.config",
    "generation_conditions.procedure",
    "generation_conditions.pinned_cc65",
    "generation_conditions.cc65_revision",
    "generation_conditions.working_tree_dirty",
    "pin_registration_commit",
    "owner_approval.target_head",
    "owner_approval.comment_url",
    "owner_approval.ruling_date",
    "main_sync_commits",
    "actual_merge_target_head",
    "integration_commit",
}


class PinHistoryError(Exception):
    """Invalid history structure (fail-closed)."""


def is_sha256(value) -> bool:
    return isinstance(value, str) and SHA256_RE.fullmatch(value) is not None


def is_commit(value) -> bool:
    return isinstance(value, str) and COMMIT_RE.fullmatch(value) is not None


def is_date(value) -> bool:
    if not isinstance(value, str) or DATE_RE.match(value) is None:
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def is_https_url_format(value) -> bool:
    """Check the URL shape only; this tool never authenticates the reference."""
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc)


def _fail(message: str):
    raise PinHistoryError(message)


def _check_optional(value, name: str, predicate, expected: str):
    if value is not None and not predicate(value):
        _fail(f"{name} must be {expected} or null")


def _read_json(path: Path, label: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PinHistoryError(f"{label} not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PinHistoryError(f"{label} is not valid JSON: {path}: {exc}") from exc


def load_history(path=DEFAULT_HISTORY) -> dict:
    """Read and structurally validate the history sidecar (read-only)."""
    data = _read_json(Path(path), "pin history")
    validate_history(data)
    return data


def _null_paths(record: dict) -> set:
    paths = set()
    for field in ("initial_manifest_lineage", "build_source_commit",
                  "pin_registration_commit", "main_sync_commits",
                  "actual_merge_target_head", "integration_commit"):
        if record[field] is None:
            paths.add(field)
    generation = record["generation_conditions"]
    if generation is None:
        paths.add("generation_conditions")
    else:
        for field in GENERATION_FIELDS:
            if generation[field] is None:
                paths.add(f"generation_conditions.{field}")
    approval = record["owner_approval"]
    for field in ("target_head", "comment_url", "ruling_date"):
        if approval[field] is None:
            paths.add(f"owner_approval.{field}")
    return paths


def _validate_generation(rom_id: str, where: str, generation) -> None:
    if generation is None:
        return
    if not isinstance(generation, dict):
        _fail(f"{rom_id}{where}: generation_conditions must be an object or null")
    unknown = set(generation) - GENERATION_FIELDS
    if unknown:
        _fail(f"{rom_id}{where}: unknown generation_conditions field(s): "
              f"{', '.join(sorted(unknown))}")
    if set(generation) != GENERATION_FIELDS:
        missing = GENERATION_FIELDS - set(generation)
        _fail(f"{rom_id}{where}: missing generation_conditions field(s): "
              f"{', '.join(sorted(missing))}")
    config = generation["config"]
    if config is not None and not isinstance(config, dict):
        _fail(f"{rom_id}{where}: generation_conditions.config must be an object or null")
    _check_optional(generation["procedure"], f"{rom_id}{where}: generation_conditions.procedure",
                    lambda value: isinstance(value, str) and bool(value.strip()),
                    "a non-empty string")
    _check_optional(generation["pinned_cc65"], f"{rom_id}{where}: generation_conditions.pinned_cc65",
                    is_commit, "a full 40-hex commit")
    _check_optional(generation["cc65_revision"], f"{rom_id}{where}: generation_conditions.cc65_revision",
                    lambda value: isinstance(value, str) and bool(value.strip()),
                    "a non-empty string")
    _check_optional(generation["working_tree_dirty"],
                    f"{rom_id}{where}: generation_conditions.working_tree_dirty",
                    lambda value: isinstance(value, bool), "a boolean")


def _validate_approval(rom_id: str, where: str, approval, pin: str) -> None:
    if not isinstance(approval, dict):
        _fail(f"{rom_id}{where}: owner_approval must be an object")
    unknown = set(approval) - APPROVAL_FIELDS
    if unknown:
        _fail(f"{rom_id}{where}: unknown owner_approval field(s): "
              f"{', '.join(sorted(unknown))}")
    if set(approval) != APPROVAL_FIELDS:
        missing = APPROVAL_FIELDS - set(approval)
        _fail(f"{rom_id}{where}: missing owner_approval field(s): "
              f"{', '.join(sorted(missing))}")
    if not is_sha256(approval["approved_sha256"]):
        _fail(f"{rom_id}{where}: owner_approval.approved_sha256 must be 64 lowercase hex characters")
    if approval["approved_sha256"] != pin:
        _fail(f"{rom_id}{where}: owner_approval.approved_sha256 conflicts with pin_sha256 "
              "(one record must describe one approved identity)")
    _check_optional(approval["target_head"], f"{rom_id}{where}: owner_approval.target_head",
                    is_commit, "a full 40-hex commit")
    _check_optional(approval["comment_url"], f"{rom_id}{where}: owner_approval.comment_url",
                    is_https_url_format, "an https:// URL with a host (format only)")
    _check_optional(approval["ruling_date"], f"{rom_id}{where}: owner_approval.ruling_date",
                    is_date, "a YYYY-MM-DD calendar date")


def _validate_reasons(rom_id: str, where: str, record: dict) -> None:
    reasons = record["unknown_reasons"]
    if not isinstance(reasons, dict):
        _fail(f"{rom_id}{where}: unknown_reasons must be an object")
    for path, reason in reasons.items():
        if path not in REASON_PATHS:
            _fail(f"{rom_id}{where}: unknown_reasons key is not a known concept: {path!r}")
        if not isinstance(reason, str) or not reason.strip():
            _fail(f"{rom_id}{where}: unknown_reasons[{path!r}] must be a non-empty string")
    nulls = _null_paths(record)
    for path in sorted(reasons):
        if path not in nulls:
            _fail(f"{rom_id}{where}: unknown_reasons[{path!r}] contradicts a recorded value")
    missing = sorted(nulls - set(reasons))
    if missing:
        _fail(f"{rom_id}{where}: null concept(s) need an unknown_reasons entry: "
              f"{', '.join(missing)}")


def _validate_record(rom_id: str, index: int, record) -> None:
    where = f"[{index}]"
    if not isinstance(record, dict):
        _fail(f"{rom_id}{where}: every history record must be an object")
    unknown = set(record) - RECORD_FIELDS
    if unknown:
        _fail(f"{rom_id}{where}: unknown record field(s): {', '.join(sorted(unknown))}")
    missing = RECORD_FIELDS - set(record)
    if missing:
        _fail(f"{rom_id}{where}: missing record field(s): {', '.join(sorted(missing))}")

    pin = record["pin_sha256"]
    if not is_sha256(pin):
        _fail(f"{rom_id}{where}: pin_sha256 must be 64 lowercase hex characters")

    lineage = record["initial_manifest_lineage"]
    if lineage is not None and (not isinstance(lineage, str) or not lineage.strip()):
        _fail(f"{rom_id}{where}: initial_manifest_lineage must be a non-empty opaque "
              "string or null")
    _check_optional(record["build_source_commit"], f"{rom_id}{where}: build_source_commit",
                    is_commit, "a full 40-hex commit")
    _check_optional(record["pin_registration_commit"],
                    f"{rom_id}{where}: pin_registration_commit", is_commit,
                    "a full 40-hex commit")
    _check_optional(record["actual_merge_target_head"],
                    f"{rom_id}{where}: actual_merge_target_head", is_commit,
                    "a full 40-hex commit")
    _check_optional(record["integration_commit"], f"{rom_id}{where}: integration_commit",
                    is_commit, "a full 40-hex commit")

    syncs = record["main_sync_commits"]
    if syncs is not None:
        if not isinstance(syncs, list) or not all(is_commit(commit) for commit in syncs):
            _fail(f"{rom_id}{where}: main_sync_commits must be a list of full 40-hex "
                  "commits or null")
        if len(set(syncs)) != len(syncs):
            _fail(f"{rom_id}{where}: main_sync_commits contains a duplicate commit")

    _validate_generation(rom_id, where, record["generation_conditions"])
    _validate_approval(rom_id, where, record["owner_approval"], pin)
    _validate_reasons(rom_id, where, record)


def _manifest_entries(manifest: dict) -> dict:
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise PinHistoryError(f"manifest schema must be {MANIFEST_SCHEMA!r}")
    entries = manifest.get("roms")
    if not isinstance(entries, list):
        raise PinHistoryError("manifest 'roms' must be a list")
    result = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise PinHistoryError("every manifest ROM entry needs a string id")
        if entry["id"] in result:
            raise PinHistoryError(f"duplicate manifest ROM id: {entry['id']}")
        result[entry["id"]] = entry
    return result


def validate_history(history, manifest=None) -> None:
    """Validate one snapshot: structure, record uniqueness, and pin-id coverage.

    `manifest` is an already-parsed `spec/rom_pins.json` object. Passing it only
    checks that the history names exactly the manifest's pin ids; it never
    compares or changes approved values.

    Append-only across revisions (records are only added at the end and earlier
    records are unchanged) is an operational rule enforced by review; this
    stateless function sees one snapshot and cannot detect it.
    """
    if not isinstance(history, dict) or history.get("schema") != SCHEMA:
        _fail(f"history schema must be {SCHEMA!r}")
    unknown = set(history) - {"schema", "description", "roms"}
    if unknown:
        _fail(f"unknown history field(s): {', '.join(sorted(unknown))}")
    if "description" in history and not isinstance(history["description"], str):
        _fail("history 'description' must be a string")
    roms = history.get("roms")
    if not isinstance(roms, dict):
        _fail("history 'roms' must be an object keyed by pin id")

    for rom_id, records in roms.items():
        if not isinstance(rom_id, str) or not rom_id:
            _fail("every history key must be a non-empty pin id string")
        if not isinstance(records, list):
            _fail(f"{rom_id}: history records must be a list")
        seen = set()
        for index, record in enumerate(records):
            _validate_record(rom_id, index, record)
            pin = record["pin_sha256"]
            if pin in seen:
                _fail(f"{rom_id}[{index}]: duplicate pin_sha256 {pin} "
                      "(one record per pin identity; see docs/rom-pin-history.md)")
            seen.add(pin)

    if manifest is not None:
        ids = set(_manifest_entries(manifest))
        if set(roms) != ids:
            unknown_ids = sorted(set(roms) - ids)
            missing_ids = sorted(ids - set(roms))
            detail = []
            if unknown_ids:
                detail.append(f"unknown pin id(s): {', '.join(unknown_ids)}")
            if missing_ids:
                detail.append(f"missing pin id(s): {', '.join(missing_ids)}")
            _fail("history pin ids must match the manifest: " + "; ".join(detail))


def history_inconsistencies(history: dict, manifest: dict) -> list:
    """Report the latest generation's disagreement with the manifest.

    The manifest wins. An inconsistency is evidence for review, not a reason to
    change an approved pin.

    History is append-only, so an older record whose `pin_sha256` differs from
    the current manifest value is normal superseded history, not a finding. Only
    the latest record per pin id is compared. An empty list means the pin is
    approved but its generation is not recorded yet; that is not a finding
    either. `initial_manifest_lineage` is never rewritten, so every record is
    still checked against `generation.origin_commit`.
    """
    entries = _manifest_entries(manifest)
    findings = []
    for rom_id, records in history.get("roms", {}).items():
        entry = entries.get(rom_id)
        if entry is None:
            findings.append({"id": rom_id, "index": None, "field": "id",
                             "detail": "history names a pin id absent from the manifest"})
            continue
        approved = entry.get("sha256")
        lineage = (entry.get("generation") or {}).get("origin_commit")
        for index, record in enumerate(records):
            if (record["initial_manifest_lineage"] is not None
                    and lineage is not None
                    and record["initial_manifest_lineage"] != lineage):
                findings.append({"id": rom_id, "index": index,
                                 "field": "initial_manifest_lineage",
                                 "detail": "history lineage differs from "
                                           "generation.origin_commit (opaque; never rewritten)"})
        if not records:
            continue
        latest = len(records) - 1
        if records[latest]["pin_sha256"] != approved:
            findings.append({"id": rom_id, "index": latest, "field": "pin_sha256",
                             "detail": f"latest history {records[latest]['pin_sha256']} is "
                                       f"not the manifest-approved value {approved} "
                                       "(earlier records are superseded history)"})
    return findings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--history", default=str(DEFAULT_HISTORY))
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    args = parser.parse_args(argv)
    try:
        history = load_history(args.history)
        manifest = _read_json(Path(args.manifest), "pin manifest")
        validate_history(history, manifest)
    except PinHistoryError as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        return 1
    findings = history_inconsistencies(history, manifest)
    for finding in findings:
        where = finding["id"] if finding["index"] is None else f"{finding['id']}[{finding['index']}]"
        print(f"INCONSISTENT {where} {finding['field']}: {finding['detail']} "
              "(manifest remains the sole approval authority)")
    records = sum(len(value) for value in history["roms"].values())
    print(f"history valid: {len(history['roms'])} pin id(s), {records} record(s), "
          f"{len(findings)} inconsistency finding(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
