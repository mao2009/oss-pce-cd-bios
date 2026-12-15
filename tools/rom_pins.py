#!/usr/bin/env python3
"""Check and maintain the approved ROM pins in spec/rom_pins.json.

Each manifest entry names one build configuration, its approved SHA256, how
the value was generated, and where its approval is recorded. This tool:

  * checks fresh builds against the approved pins (the default command),
  * lists the approved pins,
  * emits candidate pins / a pin-update diff WITHOUT touching the manifest,
  * updates one pin only when an explicit approved SHA256 and an approval
    reference are supplied (never from the tool's own candidate).

The default and candidate commands never rewrite approved values. `update`
is the only writing command and refuses without both arguments, so a changed
build cannot approve itself. `update` records the supplied approval reference
but does NOT authenticate the Owner: approval authenticity stays with the
Owner ruling/review/merge process, not with this tool.

Usage:
  python3 tools/rom_pins.py [check] [--id ID ...] [--diff] [--rebuilds N]
  python3 tools/rom_pins.py list
  python3 tools/rom_pins.py candidates [--id ID ...] [--output PATH]
  python3 tools/rom_pins.py update --id ID --sha256 SHA --approval-ref TEXT

Exit status: 0 only when every selected pin matches (check) or the command
succeeded; 1 when a pin is missing, changed, or a build failed.

NOT a compatibility or release claim: the pinned images are DEV/experimental
synthetic-media builds (release_eligible=false).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "spec" / "rom_pins.json"
SCHEMA = "pce-rom-pins-v1"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

STATUS_MATCH = "match"
STATUS_CHANGED = "changed"
STATUS_MISSING = "missing-pin"
STATUS_NONDETERMINISTIC = "nondeterministic"
STATUS_ERROR = "error"
FAILING_STATUSES = (STATUS_CHANGED, STATUS_MISSING, STATUS_NONDETERMINISTIC, STATUS_ERROR)


class PinError(Exception):
    """A manifest, build, or update refusal (fail-closed)."""


def is_sha256(value) -> bool:
    return isinstance(value, str) and SHA256_RE.match(value) is not None


def _parse_sel(value) -> int:
    if isinstance(value, bool):
        raise PinError("SEL must be an integer or a hex string")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError as exc:
            raise PinError(f"invalid SEL value: {value!r}") from exc
    raise PinError(f"invalid SEL value: {value!r}")


def load_manifest(path=DEFAULT_MANIFEST) -> dict:
    """Read and structurally validate a pin manifest."""
    source = Path(path)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PinError(f"manifest not found: {source}") from exc
    except json.JSONDecodeError as exc:
        raise PinError(f"manifest is not valid JSON: {source}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise PinError(f"manifest schema must be {SCHEMA!r}: {source}")
    roms = data.get("roms")
    if not isinstance(roms, list):
        raise PinError("manifest 'roms' must be a list")
    seen = set()
    for entry in roms:
        if not isinstance(entry, dict):
            raise PinError("every manifest ROM entry must be an object")
        rom_id = entry.get("id")
        if not isinstance(rom_id, str) or not rom_id:
            raise PinError("every manifest ROM entry needs a non-empty string id")
        if rom_id in seen:
            raise PinError(f"duplicate ROM pin id: {rom_id}")
        seen.add(rom_id)
        config = entry.get("config")
        if not isinstance(config, dict) or not config.get("builder"):
            raise PinError(f"{rom_id}: 'config.builder' is required")
        if "sha256" in entry and entry["sha256"] is not None and not is_sha256(entry["sha256"]):
            raise PinError(f"{rom_id}: 'sha256' must be 64 lowercase hex characters or null")
        approval = entry.get("approval")
        if not isinstance(approval, dict) or not isinstance(approval.get("reference"), str):
            raise PinError(f"{rom_id}: 'approval.reference' is required")
        if not approval["reference"].strip():
            raise PinError(f"{rom_id}: 'approval.reference' must not be empty")
        generation = entry.get("generation")
        if not isinstance(generation, dict):
            raise PinError(f"{rom_id}: 'generation' is required")
    return data


def _same_file(first: Path, second: Path) -> bool:
    """True when two paths name the same file (symlinks and hardlinks included).

    For a target that does not exist yet, compare the fully resolved path so a
    not-yet-created output under a symlinked or `..` parent is still recognized.
    """
    try:
        if first.exists() and second.exists():
            return os.path.samefile(first, second)
    except OSError:
        pass
    return first.resolve() == second.resolve()


def refuse_manifest_output(output, manifest_path=DEFAULT_MANIFEST) -> None:
    """Reject a candidates --output that would overwrite a pin manifest.

    Both the selected manifest and the canonical default manifest are
    protected: pointing --manifest at another file must not make the
    canonical manifest writable.
    """
    target = Path(output)
    for manifest in (Path(manifest_path), DEFAULT_MANIFEST):
        if _same_file(target, Path(manifest)):
            raise PinError(f"refused: --output {target} is the pin manifest {manifest}; "
                           "candidate output must be a separate file")


def entries_by_id(manifest: dict) -> dict:
    return {entry["id"]: entry for entry in manifest["roms"]}


def approved_sha(rom_id: str, manifest_path=DEFAULT_MANIFEST) -> str:
    """Return one approved pin (used by the existing pin tests)."""
    entry = entries_by_id(load_manifest(manifest_path)).get(rom_id)
    if entry is None:
        raise PinError(f"unknown ROM pin id: {rom_id}")
    if not is_sha256(entry.get("sha256")):
        raise PinError(f"missing approved SHA256 for {rom_id}")
    return entry["sha256"]


def family_pins(family: str, manifest_path=DEFAULT_MANIFEST) -> dict:
    """Return {config-key: approved SHA256} for one manifest family."""
    pins = {}
    for entry in load_manifest(manifest_path)["roms"]:
        if entry.get("family") != family:
            continue
        if not is_sha256(entry.get("sha256")):
            raise PinError(f"missing approved SHA256 for {entry['id']}")
        key = entry["id"].split("/", 1)[1] if "/" in entry["id"] else entry["id"]
        pins[key] = entry["sha256"]
    if not pins:
        raise PinError(f"unknown ROM pin family: {family}")
    return pins


def _default_ipl_loader(config: dict, directory: Path) -> bytes:
    from build_dev_ipl_loader_bios import build_ipl_loader_bios
    from build_rom import build as build_dev_rom

    mode = config.get("mode", "debug")
    original = build_dev_rom(directory / "bios-dev", mode)
    rom, _symbols = build_ipl_loader_bios(
        original, directory / "loader", _parse_sel(config["sel"]), mode,
        config.get("variant", "main"), tuple(config.get("defines", ())))
    return rom.read_bytes()


def _g5_ipl_loader(config: dict, directory: Path) -> bytes:
    from build_ipl_loader_g5_2base import build_ipl_loader_g5_rom
    from build_rom import build as build_dev_rom

    kwargs = {}
    for slot, value in config.get("slots", {}).items():
        kwargs[f"cd_{slot.lstrip('$').lower()}"] = value
    mode = config.get("mode", "debug")
    original = build_dev_rom(directory / "bios-dev", mode)
    rom, _symbols = build_ipl_loader_g5_rom(
        original, directory / "loader", _parse_sel(config["sel"]), mode,
        config.get("variant", "main"), list(config.get("defines", ())),
        track=config.get("track", 1),
        private_input=config.get("private_input", False), **kwargs)
    return rom.read_bytes()


BUILDERS = {
    "default_ipl_loader": _default_ipl_loader,
    "g5_ipl_loader": _g5_ipl_loader,
}


def build_entry(entry: dict, directory: Path, builders=None) -> bytes:
    builders = BUILDERS if builders is None else builders
    config = entry["config"]
    kind = config.get("builder")
    if kind not in builders:
        raise PinError(f"{entry['id']}: unknown builder {kind!r}")
    data = builders[kind](config, Path(directory))
    if not isinstance(data, (bytes, bytearray)):
        raise PinError(f"{entry['id']}: builder {kind!r} did not return ROM bytes")
    return bytes(data)


def candidate_sha(entry: dict, directory: Path, builders=None) -> str:
    return hashlib.sha256(build_entry(entry, directory, builders)).hexdigest()


def _select(manifest: dict, ids=None) -> list:
    entries = manifest["roms"]
    if not ids:
        return entries
    known = entries_by_id(manifest)
    missing = [rom_id for rom_id in ids if rom_id not in known]
    if missing:
        raise PinError(f"unknown ROM pin id(s): {', '.join(missing)}")
    wanted = set(ids)
    return [entry for entry in entries if entry["id"] in wanted]


def check_entry(entry: dict, builders=None, rebuilds: int = 1) -> dict:
    """Compare one fresh build against its approved pin (no manifest write)."""
    approved = entry.get("sha256")
    result = {"id": entry["id"], "approved": approved, "candidate": None,
              "needs_approval": False}
    if not is_sha256(approved):
        result["status"] = STATUS_MISSING
        return result
    try:
        with tempfile.TemporaryDirectory(prefix="pce-rom-pin-") as directory:
            candidates = [candidate_sha(entry, Path(directory), builders)
                          for _ in range(max(1, rebuilds))]
    except Exception as exc:  # build/toolchain failures are a FAIL, never a silent skip
        result["status"] = STATUS_ERROR
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    result["candidate"] = candidates[0]
    if len(set(candidates)) != 1:
        result["status"] = STATUS_NONDETERMINISTIC
        result["candidates"] = candidates
        return result
    if candidates[0] == approved:
        result["status"] = STATUS_MATCH
    else:
        result["status"] = STATUS_CHANGED
        result["needs_approval"] = True
    return result


def check_manifest(manifest: dict, ids=None, builders=None, rebuilds: int = 1) -> list:
    return [check_entry(entry, builders, rebuilds) for entry in _select(manifest, ids)]


def check_passed(results: list) -> bool:
    return bool(results) and all(result["status"] == STATUS_MATCH for result in results)


def format_report(results: list) -> str:
    lines = []
    for result in results:
        status = result["status"].upper()
        if result["status"] == STATUS_MATCH:
            lines.append(f"MATCH    {result['id']} {result['approved']}")
        elif result["status"] == STATUS_CHANGED:
            lines.append(f"CHANGED  {result['id']} approved={result['approved']} "
                         f"candidate={result['candidate']} NEEDS_APPROVAL")
        elif result["status"] == STATUS_MISSING:
            lines.append(f"MISSING  {result['id']} no approved pin")
        elif result["status"] == STATUS_NONDETERMINISTIC:
            lines.append(f"FLAKY    {result['id']} candidates={result.get('candidates')}")
        else:
            lines.append(f"ERROR    {result['id']} {result.get('error', '')}")
    failed = [result for result in results if result["status"] in FAILING_STATUSES]
    lines.append(f"{len(results) - len(failed)}/{len(results)} pins match")
    return "\n".join(lines)


def pin_update_diff(results: list) -> str:
    """Emit a reviewable old/new diff for changed pins; writes nothing."""
    changed = [result for result in results if result["status"] == STATUS_CHANGED]
    if not changed:
        return "# no pin changes: all checked pins match"
    lines = ["# candidate pin updates (approved pins are NOT rewritten)", "# id"]
    for result in changed:
        lines.append(f'-  "{result["id"]}": {result["approved"]}')
        lines.append(f'+  "{result["id"]}": {result["candidate"]}  # NEEDS_APPROVAL')
    return "\n".join(lines)


def candidate_report(manifest: dict, ids=None, builders=None) -> list:
    """Fresh candidate pins for review; the approved values are only read."""
    results = []
    for entry in _select(manifest, ids):
        approved = entry.get("sha256")
        try:
            with tempfile.TemporaryDirectory(prefix="pce-rom-pin-candidate-") as directory:
                candidate = candidate_sha(entry, Path(directory), builders)
        except Exception as exc:
            results.append({"id": entry["id"], "approved": approved,
                            "candidate": None,
                            "error": f"{type(exc).__name__}: {exc}"})
            continue
        results.append({"id": entry["id"], "approved": approved,
                        "candidate": candidate,
                        "needs_approval": candidate != approved})
    return results


def candidate_json(results: list) -> str:
    return json.dumps({"schema": "pce-rom-pin-candidates-v1", "roms": results},
                      indent=2) + "\n"


def update_pin(manifest_path, rom_id: str, approved_sha256: str, approval_ref: str,
               builders=None) -> dict:
    """Update one pin from an explicitly supplied approved value.

    Refuses without a non-blank approval reference (no self-approval) and
    refuses a value that does not match a fresh build (stale or mistyped
    approvals). The reference is only recorded: this tool cannot authenticate
    who approved the value, so approval authenticity remains with the Owner
    ruling/review/merge process.
    """
    if not isinstance(approval_ref, str) or not approval_ref.strip():
        raise PinError("refused: an Owner approval reference is required (no self-approval)")
    if not is_sha256(approved_sha256):
        raise PinError("refused: the approved SHA256 must be 64 lowercase hex characters")
    manifest = load_manifest(manifest_path)
    entry = entries_by_id(manifest).get(rom_id)
    if entry is None:
        raise PinError(f"unknown ROM pin id: {rom_id}")
    with tempfile.TemporaryDirectory(prefix="pce-rom-pin-update-") as directory:
        candidate = candidate_sha(entry, Path(directory), builders)
    if candidate != approved_sha256:
        raise PinError(
            f"refused: supplied value {approved_sha256} does not match the fresh build "
            f"{candidate} for {rom_id}")
    entry["sha256"] = approved_sha256
    entry["approval"] = {"reference": approval_ref.strip()}
    Path(manifest_path).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return entry


def main(argv=None, builders=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST),
                        help=f"pin manifest (default: {DEFAULT_MANIFEST})")
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="build fresh images and compare with approved pins")
    check.add_argument("--id", action="append", dest="ids", default=[])
    check.add_argument("--diff", action="store_true", help="also print the pin-update diff")
    check.add_argument("--rebuilds", type=int, default=1,
                       help="build each selected ROM N times and require one SHA256")
    listing = sub.add_parser("list", help="print approved pins")
    listing.add_argument("--id", action="append", dest="ids", default=[])
    candidates = sub.add_parser("candidates",
                                help="emit fresh candidate pins without changing the manifest")
    candidates.add_argument("--id", action="append", dest="ids", default=[])
    candidates.add_argument("--output",
                            help="write candidates here instead of stdout "
                                 "(refused when it is the pin manifest)")
    update = sub.add_parser("update", help="record an explicitly approved pin")
    update.add_argument("--id", required=True)
    update.add_argument("--sha256", required=True, help="the Owner-approved SHA256")
    update.add_argument("--approval-ref", required=True,
                        help="where the Owner approval is recorded; recorded but "
                             "NOT authenticated by this tool (no self-approval)")
    args = parser.parse_args(argv)
    command = args.command or "check"
    try:
        manifest = load_manifest(args.manifest)
        if command == "list":
            for entry in _select(manifest, args.ids):
                pin = entry.get("sha256") or "(missing)"
                print(f"{entry['id']:<40} {entry.get('family', '-'):<16} {pin}")
            return 0
        if command == "check":
            results = check_manifest(manifest, getattr(args, "ids", []), builders,
                                     rebuilds=getattr(args, "rebuilds", 1))
            print(format_report(results))
            if getattr(args, "diff", False):
                print(pin_update_diff(results))
            return 0 if check_passed(results) else 1
        if command == "candidates":
            if args.output:
                refuse_manifest_output(args.output, args.manifest)
            results = candidate_report(manifest, args.ids, builders)
            text = candidate_json(results)
            if args.output:
                Path(args.output).write_text(text, encoding="utf-8")
                print(f"wrote {len(results)} candidate pin(s) to {args.output}")
            else:
                print(text, end="")
            return 0 if all(result.get("candidate") for result in results) else 1
        if command == "update":
            entry = update_pin(args.manifest, args.id, args.sha256, args.approval_ref,
                               builders)
            print(f"updated {entry['id']} -> {entry['sha256']}")
            return 0
    except PinError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    parser.error(f"unknown command: {command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
