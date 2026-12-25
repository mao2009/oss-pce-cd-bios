#!/usr/bin/env python3
"""PCE BiosDevKit adapter for Stage-6 Geargrafx evidence (Round 62).

Synthetic media only. NOT a System Card BIOS, NOT BIOS ABI, not release eligible.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BDK_COMMIT_PIN = "52ac191d56d98c51aeadcf45fc6eda27ee4cf0b2"
BDK_VERSION_PREFIX = "biosdevkit 0.1.0"
STREAM_ID = "geargrafx-stage6"
CPU = "huc6280"
TEST_ID = "pce.stage6-api-entry"
PLATFORM = "pce"

NOT_RUN_REASONS = {"MISMATCH", "TIMEOUT", "INPUT_UNAVAILABLE", "DISABLED", "INVALID_INPUT"}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def git_head(repo):
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo, capture_output=True, text=True, timeout=10,
        )
        if out.returncode == 0:
            rev = out.stdout.strip()
            if len(rev) == 40 and all(c in "0123456789abcdef" for c in rev):
                return rev
    except Exception:
        pass
    return "0" * 40


def check_rom_match(evidence, actual_rom_sha256):
    return str(evidence.get("rom_sha256", "")) == str(actual_rom_sha256)


def build_trace_events(evidence, rom_sha256, source_revision, run_id):
    events = []
    seq = 0
    cases = evidence.get("cases", {}) or {}
    geargrafx_revision = evidence.get("geargrafx_revision")

    def add(event, registers=None, address=None, details=None):
        nonlocal seq
        ev = {
            "schema_version": 1,
            "sequence": seq,
            "cpu": CPU,
            "event": event,
            "registers": registers if registers is not None else {},
            "run_id": run_id,
            "stream_id": STREAM_ID,
        }
        if address is not None:
            ev["address"] = address
        if details is not None:
            ev["details"] = details
        events.append(ev)
        seq += 1

    add("device_event", details={
        "name": "session_start",
        "rom_sha256": rom_sha256,
        "source_revision": source_revision,
        "geargrafx_revision": geargrafx_revision,
        # CR62-04: this trace aggregates independent per-slot harness runs
        # under one generated run_id; it is NOT one continuous emulator
        # execution and cases are slot-sorted, not chronological.
        "session_kind": "aggregate_of_independent_cases",
        "continuous_execution": False,
        "case_order": "slot_sorted_not_chronological",
    })

    # sort cases by slot int
    sorted_cases = sorted(cases.items(), key=lambda kv: int(str(kv[1].get("slot", "0")).replace("$", ""), 16))

    for name, case in sorted_cases:
        slot = case.get("slot")
        entry = case.get("entry")
        expected = case.get("expected")
        sentinels = case.get("sentinels")
        pc = case.get("pc")
        x = case.get("x")

        add("bios_call", address=entry, details={"slot": slot, "name": name})

        sent_hex = "".join("{:02X}".format(v) for v in sentinels) if isinstance(sentinels, list) else str(sentinels)
        if expected == "RETURN":
            add("bios_return", registers={
                "pc": "${:04X}".format(pc) if isinstance(pc, int) else str(pc),
                "x": "${:02X}".format(x) if isinstance(x, int) else str(x),
            }, details={"slot": slot, "name": name, "sentinels": sent_hex})
        elif expected == "TRAP":
            add("device_event", registers={
                "pc": "${:04X}".format(pc) if isinstance(pc, int) else str(pc),
                "x": "${:02X}".format(x) if isinstance(x, int) else str(x),
            }, details={"name": "api_unimplemented_halt", "slot": slot, "sentinels": sent_hex})
        else:
            raise ValueError("unknown case expected value: {!r}".format(expected))

    add("device_event", details={"name": "session_end"})
    return events


def manifest_lines(entries):
    lines = []
    for e in entries:
        if isinstance(e, dict):
            sha = e.get("sha256") or e.get("sha") or e.get("hash")
            name = e.get("basename") or e.get("name") or e.get("file")
        else:
            sha, name = e
        lines.append("{}  {}".format(sha, name))
    return lines


def classify_outcome(result, reason=None):
    return {"result": result, "reason": reason}


def coerce_blocked(result, reason, source_blocked):
    """All-zero unknown source_revision may only accompany BLOCKED (F-004).

    Both FAIL and PASS are coerced: no caller may accidentally emit a
    PASS (or FAIL) v3 carrying an unknown revision (R63 review CR62-R2).
    """
    if source_blocked and result in ("FAIL", "PASS"):
        return "BLOCKED", (reason or "INPUT_UNAVAILABLE")
    return result, reason


def bdk_explicit_missing(bdk_arg, bdk_selected):
    """An explicitly selected BDK binary that is missing must fail closed (F-005)."""
    return bdk_arg is not None and not bdk_selected


classify_outcomes = classify_outcome

STALE_OUTPUT_NAMES = ("test-evidence-v3.json", "evidence.json", "trace.jsonl", "MANIFEST.sha256")


class StaleOutputInvalidationError(OSError):
    """Raised when a known stale output cannot be removed.

    Only ``FileNotFoundError`` is tolerated by ``invalidate_stale_outputs``;
    any other OSError (e.g. PermissionError) must propagate so callers can
    fail closed instead of silently reusing stale evidence.
    """

    def __init__(self, path, cause):
        self.path = Path(path)
        self.cause = cause
        super().__init__(str(cause))

    def __str__(self):
        return "failed to invalidate stale output {!r}: {!r}".format(self.path, self.cause)


# Backwards/alternative names for the dedicated exception (defensive aliases).
StaleOutputInvalidationFailed = StaleOutputInvalidationError
StaleOutputsInvalidationError = StaleOutputInvalidationError
StaleOutputError = StaleOutputInvalidationError


def _write_json_atomic(path, obj):
    """Write JSON via a temp sibling + os.replace (stale-PASS overwrite, CR63-01).

    Falls back to a direct write only if the temp write itself fails in a
    way replace cannot fix; callers in invalidation handlers still fail
    closed (exit 2 + diagnostic) if both fail.
    """
    tmp = path.with_name(path.name + ".tmp-blocked")
    _write_json(tmp, obj)
    os.replace(tmp, path)


def resolve_source_revision(arg, git_head_fn):
    """Resolve source revision and whether it is blocked/unknown.

    Returns (rev, blocked). Bad format -> all-zero + blocked; an all-zero
    revision (explicit or auto) -> blocked; valid non-zero -> not blocked.
    """
    if arg is None:
        try:
            rev = git_head_fn()
        except Exception:
            rev = "0" * 40
        if not (isinstance(rev, str) and len(rev) == 40
                and all(c in "0123456789abcdef" for c in rev)):
            rev = "0" * 40
        return rev, rev == "0" * 40
    if re.fullmatch(r"[0-9a-f]{40}", arg):
        rev = arg
        return rev, rev == "0" * 40
    return "0" * 40, True


def invalidate_stale_outputs(out_dir, stage6_evidence_path=None):
    """Remove only the known stale output files (exact names) and optional stage6 evidence.

    Only ``FileNotFoundError`` is tolerated. Any other ``OSError`` (for example
    ``PermissionError``) is re-raised as ``StaleOutputInvalidationError`` so a
    stale artifact can never be silently reused.
    """
    out_dir = Path(out_dir)
    for name in STALE_OUTPUT_NAMES:
        p = out_dir / name
        try:
            p.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise StaleOutputInvalidationError(p, exc) from exc
    if stage6_evidence_path is not None:
        p = Path(stage6_evidence_path)
        try:
            p.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise StaleOutputInvalidationError(p, exc) from exc
    return None



def _slot_values_from_cases(cases):
    mapping = {}
    for name, case in (cases or {}).items():
        slot = case.get("slot")
        if isinstance(slot, str):
            key = slot.replace("$", "").upper()
        else:
            key = "{:02X}".format(slot)
        mapping[key] = case.get("expected")
    out = {}
    for target in ("02", "4A", "1D", "1E"):
        if target in mapping:
            out["slot_" + target.lower()] = mapping[target]
    # normalize key names per spec: slot_02, slot_4A, slot_1D, slot_1E
    normalized = {}
    for target in ("02", "4A", "1D", "1E"):
        if target in mapping:
            normalized["slot_" + target] = mapping[target]
    return normalized


def build_test_evidence_v3(
    result,
    reason=None,
    rom_sha256="",
    source_revision="0" * 40,
    run_id="",
    biosdevkit_validation="NOT_RUN",
    biosdevkit_binary_sha256="NOT_RUN",
    biosdevkit_version="NOT_RUN",
    geargrafx_revision="",
    cases=None,
    observations=None,
):
    slot_vals = _slot_values_from_cases(cases) if cases else {}
    obs = []
    if observations is not None:
        obs = list(observations)
    else:
        obs = [
            {"key": "rom_sha256", "value": str(rom_sha256)},
            {"key": "source_revision", "value": str(source_revision)},
            {"key": "run_id", "value": str(run_id)},
            {"key": "biosdevkit_commit_pin", "value": BDK_COMMIT_PIN},
            {"key": "biosdevkit_validation", "value": str(biosdevkit_validation)},
            {"key": "biosdevkit_binary_sha256", "value": str(biosdevkit_binary_sha256)},
            {"key": "biosdevkit_version", "value": str(biosdevkit_version)},
            {"key": "biosdevkit_commit_pin_status", "value": "EXPECTED_NOT_VERIFIED_BY_BINARY"},
            {"key": "geargrafx_revision", "value": str(geargrafx_revision)},
            {"key": "screenshot", "value": "NOT_RUN"},
            {"key": "milestones", "value": "NOT_RUN"},
        ]
        for target in ("02", "4A", "1D", "1E"):
            k = "slot_" + target
            if k in slot_vals:
                obs.append({"key": k, "value": str(slot_vals[k])})

    v3 = {
        "schema_version": 3,
        "test_id": TEST_ID,
        "platform": PLATFORM,
        "result": result,
        "source_revision": source_revision,
        "observations": obs,
    }
    if result != "PASS":
        v3["reason"] = reason
    return v3


# aliases
make_v3 = build_test_evidence_v3
v3_dict = build_test_evidence_v3


def _write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _exit_code_for(result):
    # not used; main returns explicit
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("debug", "release"), default="debug")
    parser.add_argument("--rom", default=None)
    parser.add_argument("--biosdevkit", default=None)
    parser.add_argument("--required-biosdevkit", action="store_true")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--source-revision", default=None)
    args = parser.parse_args(argv)

    mode = args.mode
    rom = Path(args.rom) if args.rom else ROOT / "build" / mode / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / "build" / mode / "biosdevkit-pce"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        invalidate_stale_outputs(out_dir)
    except StaleOutputInvalidationError as exc:
        sys.stderr.write(
            "biosdevkit_pce_adapter: failed to invalidate stale output {}: {}\n".format(
                exc.path, exc.cause))
        run_id = args.run_id if args.run_id else uuid.uuid4().hex
        source_revision, _source_blocked = resolve_source_revision(
            args.source_revision, lambda: git_head(ROOT))
        v3 = build_test_evidence_v3(
            "BLOCKED", "INPUT_UNAVAILABLE",
            rom_sha256="INPUT_UNAVAILABLE", source_revision=source_revision,
            run_id=run_id, biosdevkit_validation="NOT_RUN",
            biosdevkit_binary_sha256="NOT_RUN", biosdevkit_version="NOT_RUN",
            geargrafx_revision="",
        )
        try:
            _write_json_atomic(out_dir / "test-evidence-v3.json", v3)
            summary = dict(v3)
            summary["exit_code"] = 2
            _write_json_atomic(out_dir / "evidence.json", summary)
        except Exception:
            pass
        return 2

    run_id = args.run_id if args.run_id else uuid.uuid4().hex

    # source revision
    source_revision, source_blocked = resolve_source_revision(
        args.source_revision, lambda: git_head(ROOT))

    def _v3(result, reason=None, **kw):
        result, reason = coerce_blocked(result, reason, source_blocked)
        return build_test_evidence_v3(result, reason, **kw)

    # bdk binary selection
    bdk_arg = args.biosdevkit if args.biosdevkit is not None else os.environ.get("BIOSDEVKIT")
    bdk_path = Path(bdk_arg) if bdk_arg else None
    bdk_selected = bdk_path is not None and bdk_path.is_file()

    # explicit-but-missing BDK selection fails closed (F-005), never silently NOT_RUN
    if bdk_explicit_missing(bdk_arg, bdk_selected):
        v3 = _v3(
            "BLOCKED", "INPUT_UNAVAILABLE",
            rom_sha256="INPUT_UNAVAILABLE", source_revision=source_revision,
            run_id=run_id, biosdevkit_validation="NOT_RUN",
            biosdevkit_binary_sha256="NOT_RUN", geargrafx_revision="",
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 2
        _write_json(out_dir / "evidence.json", summary)
        return 2

    # missing ROM
    if not rom.is_file():
        v3 = _v3(
            "BLOCKED", "INPUT_UNAVAILABLE",
            rom_sha256="INPUT_UNAVAILABLE", source_revision=source_revision,
            run_id=run_id, biosdevkit_validation="NOT_RUN" if not bdk_selected else "NOT_RUN",
            biosdevkit_binary_sha256="NOT_RUN", geargrafx_revision="",
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 2
        _write_json(out_dir / "evidence.json", summary)
        return 2

    rom_bytes = rom.read_bytes()
    rom_sha = hashlib.sha256(rom_bytes).hexdigest()

    # required bdk missing -> blocked before harness
    if args.required_biosdevkit and not bdk_selected:
        v3 = _v3(
            "BLOCKED", "DISABLED",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation="NOT_RUN",
            biosdevkit_binary_sha256="NOT_RUN", geargrafx_revision="",
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 2
        _write_json(out_dir / "evidence.json", summary)
        return 2

    # if source revision unavailable -> force blocked later; but still run? spec says use zeros ONLY with result BLOCKED.
    # We'll continue but final result blocked. Track.
    force_blocked_source = source_blocked

    # custom --rom: the harness always loads the mode ROM (F-006); a
    # different explicit ROM cannot be bound end-to-end, so fail closed
    # instead of reporting a misleading MISMATCH against the default ROM.
    default_rom = ROOT / "build" / mode / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
    if args.rom is not None and rom.resolve() != default_rom.resolve():
        v3 = _v3(
            "BLOCKED", "INPUT_UNAVAILABLE",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation="NOT_RUN",
            biosdevkit_binary_sha256="NOT_RUN", geargrafx_revision="",
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 2
        _write_json(out_dir / "evidence.json", summary)
        return 2

    # binary validation; PASS is only recorded after validate-trace succeeds (F-002)
    bdk_sha = "NOT_RUN"
    bdk_version = "NOT_RUN"
    bdk_validation = "NOT_RUN"
    if bdk_selected:
        try:
            ver = subprocess.run([str(bdk_path), "--version"], capture_output=True, text=True, timeout=30)
            outv = (ver.stdout or "") + (ver.stderr or "")
            if ver.returncode != 0 or not outv.strip().startswith(BDK_VERSION_PREFIX):
                # FAIL
                v3 = _v3(
                    "FAIL", "INVALID_INPUT",
                    rom_sha256=rom_sha, source_revision=source_revision,
                    run_id=run_id, biosdevkit_validation="FAIL",
                    biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision="",
                )
                _write_json(out_dir / "test-evidence-v3.json", v3)
                summary = dict(v3)
                summary["exit_code"] = 4
                _write_json(out_dir / "evidence.json", summary)
                return 4
            bdk_version = outv.strip().splitlines()[0] if outv.strip() else "NOT_RUN"
            bdk_sha = sha256_file(bdk_path)
        except Exception:
            v3 = _v3(
                "FAIL", "INVALID_INPUT",
                rom_sha256=rom_sha, source_revision=source_revision,
                run_id=run_id, biosdevkit_validation="FAIL",
                biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision="",
            )
            _write_json(out_dir / "test-evidence-v3.json", v3)
            summary = dict(v3)
            summary["exit_code"] = 4
            _write_json(out_dir / "evidence.json", summary)
            return 4

    # run harness
    harness_cmd = [sys.executable, str(ROOT / "tests" / "integration" / "geargrafx_stage6_api_entry.py"), "--mode", mode]
    stage6_evidence_path = ROOT / "build" / mode / "stage6-api-entry" / "evidence.json"
    try:
        invalidate_stale_outputs(out_dir, stage6_evidence_path)
    except StaleOutputInvalidationError as exc:
        sys.stderr.write(
            "biosdevkit_pce_adapter: failed to invalidate stale output {}: {}\n".format(
                exc.path, exc.cause))
        v3 = _v3(
            "BLOCKED", "INPUT_UNAVAILABLE",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation=bdk_validation,
            biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version,
            geargrafx_revision="",
        )
        try:
            _write_json_atomic(out_dir / "test-evidence-v3.json", v3)
            summary = dict(v3)
            summary["exit_code"] = 2
            _write_json_atomic(out_dir / "evidence.json", summary)
        except Exception:
            pass
        return 2
    try:
        proc = subprocess.run(harness_cmd, cwd=ROOT, capture_output=True, text=True, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        # trace session_start only
        events = [{
            "schema_version": 1, "sequence": 0, "cpu": CPU, "event": "device_event",
            "registers": {}, "run_id": run_id, "stream_id": STREAM_ID,
            "details": {"name": "session_start", "rom_sha256": rom_sha, "source_revision": source_revision, "geargrafx_revision": None, "session_kind": "aggregate_of_independent_cases", "continuous_execution": False, "case_order": "slot_sorted_not_chronological"},
        }]
        (out_dir / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        v3 = _v3(
            "BLOCKED", "TIMEOUT",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation=bdk_validation,
            biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision="",
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 3
        _write_json(out_dir / "evidence.json", summary)
        return 3

    if proc.returncode != 0:
        v3 = _v3(
            "FAIL", "INVALID_INPUT",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation=bdk_validation,
            biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision="",
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 1
        _write_json(out_dir / "evidence.json", summary)
        return 1

    # parse stage6 evidence
    if not stage6_evidence_path.is_file():
        v3 = _v3(
            "FAIL", "INVALID_INPUT",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation=bdk_validation,
            biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision="",
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 1
        _write_json(out_dir / "evidence.json", summary)
        return 1

    try:
        stage6 = json.loads(stage6_evidence_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        v3 = _v3(
            "FAIL", "INVALID_INPUT",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation=bdk_validation,
            biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision="",
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 1
        _write_json(out_dir / "evidence.json", summary)
        return 1
    geargrafx_revision = stage6.get("geargrafx_revision")

    # rom match
    if not check_rom_match(stage6, rom_sha):
        v3 = _v3(
            "FAIL", "MISMATCH",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation=bdk_validation,
            biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision=geargrafx_revision,
            cases=stage6.get("cases"),
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 1
        _write_json(out_dir / "evidence.json", summary)
        return 1

    if stage6.get("status") != "PASS":
        v3 = _v3(
            "FAIL", "INVALID_INPUT",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation=bdk_validation,
            biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision=geargrafx_revision,
            cases=stage6.get("cases"),
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 1
        _write_json(out_dir / "evidence.json", summary)
        return 1

    # build trace
    try:
        events = build_trace_events(stage6, rom_sha, source_revision, run_id)
    except ValueError:
        v3 = _v3(
            "FAIL", "INVALID_INPUT",
            rom_sha256=rom_sha, source_revision=source_revision,
            run_id=run_id, biosdevkit_validation="NOT_RUN",
            biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision=geargrafx_revision,
            cases=stage6.get("cases"),
        )
        _write_json(out_dir / "test-evidence-v3.json", v3)
        summary = dict(v3)
        summary["exit_code"] = 1
        _write_json(out_dir / "evidence.json", summary)
        return 1
    trace_path = out_dir / "trace.jsonl"
    trace_path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")

    # bdk validate-trace (F-003: timeout/OSError must not crash past a PASS)
    if bdk_selected:
        try:
            res = subprocess.run([str(bdk_path), "validate-trace", str(trace_path)], capture_output=True, text=True, timeout=60)
            validate_ok = res.returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            validate_ok = False
        if validate_ok:
            bdk_validation = "PASS"
        if not validate_ok:
            v3 = _v3(
                "FAIL", "INVALID_INPUT",
                rom_sha256=rom_sha, source_revision=source_revision,
                run_id=run_id, biosdevkit_validation="FAIL",
                biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision=geargrafx_revision,
                cases=stage6.get("cases"),
            )
            _write_json(out_dir / "test-evidence-v3.json", v3)
            summary = dict(v3)
            summary["exit_code"] = 4
            _write_json(out_dir / "evidence.json", summary)
            return 4

    # build v3
    result = "BLOCKED" if force_blocked_source else "PASS"
    reason = "INPUT_UNAVAILABLE" if force_blocked_source else None
    v3 = _v3(
        result, reason,
        rom_sha256=rom_sha, source_revision=source_revision,
        run_id=run_id, biosdevkit_validation=bdk_validation,
        biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision=geargrafx_revision,
        cases=stage6.get("cases"),
    )
    v3_path = out_dir / "test-evidence-v3.json"
    _write_json(v3_path, v3)

    # manifest
    trace_sha = sha256_file(trace_path)
    v3_sha = sha256_file(v3_path)
    mlines = manifest_lines([(trace_sha, "trace.jsonl"), (v3_sha, "test-evidence-v3.json")])
    manifest_path = out_dir / "MANIFEST.sha256"
    manifest_path.write_text("\n".join(mlines) + "\n", encoding="utf-8")

    if bdk_selected:
        try:
            res = subprocess.run(
                [str(bdk_path), "verify-manifest", str(manifest_path), "--root", str(out_dir)],
                capture_output=True, text=True, timeout=60,
            )
            verify_ok = res.returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            verify_ok = False
        if not verify_ok:
            v3_fail = _v3(
                "FAIL", "INVALID_INPUT",
                rom_sha256=rom_sha, source_revision=source_revision,
                run_id=run_id, biosdevkit_validation="FAIL",
                biosdevkit_binary_sha256=bdk_sha, biosdevkit_version=bdk_version, geargrafx_revision=geargrafx_revision,
                cases=stage6.get("cases"),
            )
            _write_json(v3_path, v3_fail)
            # F-001: regenerate the manifest over the final on-disk artifacts
            # so MANIFEST.sha256 never points at the superseded PASS v3.
            mlines = manifest_lines([
                (sha256_file(trace_path), "trace.jsonl"),
                (sha256_file(v3_path), "test-evidence-v3.json"),
            ])
            manifest_path.write_text("\n".join(mlines) + "\n", encoding="utf-8")
            summary = dict(v3_fail)
            summary["exit_code"] = 4
            _write_json(out_dir / "evidence.json", summary)
            return 4

    summary = dict(v3)
    summary["exit_code"] = 0 if result == "PASS" else 2
    _write_json(out_dir / "evidence.json", summary)
    return 0 if result == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
