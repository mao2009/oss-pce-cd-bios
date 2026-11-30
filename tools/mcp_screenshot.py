#!/usr/bin/env python3
"""Bounded MCP screenshot-gate client for standalone Geargrafx (#915).

Outcomes: PASS / FAIL / TIMEOUT / BLOCKED. A missing binary is BLOCKED (exit 3), never PASS.
The tool schema is discovered via tools/list; arguments absent from a tool's inputSchema are
rejected (schema_mismatch) instead of being guessed. Only an originally built HuCARD fixture is
loaded; no emulator code is copied here (the GPL emulator stays an external binary).

Scope: get_screenshot + controller_button with a finite input schedule over cold/warm
reset cycles (media load/pause/reset/continue lifecycle). read_memory/get_disassembly are
NOT added here; title/M5 logic is NOT performed (screenshots are auxiliary evidence only,
never a title claim). Screenshot bytes stay local-only: they are validated in memory and
discarded unless an explicit absolute --shot-dir outside the repo is given; no screen bytes
are ever committed to the repo.

Transport/pattern reuse: Client/Fail/find and the bounded-stdio, schema-discovery, timeout,
cleanup/reap discipline come from tools/mcp_checkpoint.py (Issue #103). Screenshot replies
carry base64 images, so this client passes larger but still explicit caps; anything beyond
them is an explicit FAIL, never an unbounded buffer. A decoded-image cap additionally bounds
the in-memory image independently of the transport caps.
"""
import argparse
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

import mcp_checkpoint as base
import geargrafx_slots as slots
from mcp_checkpoint import Fail

# Screenshot replies are base64 PNG-scale payloads (PCE frames are KB-scale), so the
# transport caps are larger than the checkpoint text caps but still explicit and fail-closed.
MAX_IMAGE_LINE = 8 << 20  # one reply line may not exceed this; beyond is oversized_response
MAX_IMAGE_QUEUED = 16 << 20  # buffered stdout cap across short lines; beyond is response_overflow
MAX_IMAGE_REPLY = 16 << 20  # bytes consumed awaiting one reply; beyond is response_overflow
MAX_IMAGE_BYTES = 4 << 20  # decoded image cap; beyond is screenshot_too_large
MAX_SCHEDULE_STEPS = 64  # the input schedule is finite by construction

REQUIRED = ("load_media", "debug_pause", "debug_reset", "debug_continue",
            "get_screenshot", "controller_button")

# Default finite schedule: one RUN press and release. Argument names are validated
# against the discovered controller_button inputSchema at runtime (schema_mismatch
# fails closed); they describe the fake-server/live-pinned shape and must be re-pinned
# against tools/list on any new server instead of being guessed.
DEFAULT_SCHEDULE = ({"button": "run", "action": "press"},
                    {"button": "run", "action": "release"})


def parse_image(reply):
    """Decoded screenshot bytes, or None when the reply carries no usable image."""
    v = base.find(reply, "image", "screenshot", "png", "data", "base64", "bytes")
    if isinstance(v, str):
        s = v.strip()
        if s.lower().startswith("data:"):
            comma = s.find(",")
            if comma < 0:
                return None
            s = s[comma + 1:]
        s = "".join(s.split())
        if not s:
            return None
        try:
            raw = base64.b64decode(s, validate=True)
        except (binascii.Error, ValueError):
            return None
        return raw or None
    if isinstance(v, list) and v and all(isinstance(x, int) and 0 <= x < 256 for x in v):
        return bytes(v)
    return None


def take_screenshot(c, timeout):
    """Call get_screenshot with no assumed arguments; validate size explicitly."""
    raw = parse_image(c.call("get_screenshot", {}, timeout=timeout))
    if raw is None:
        raise Fail("FAIL", "invalid_screenshot")
    if len(raw) > MAX_IMAGE_BYTES:
        raise Fail("FAIL", "screenshot_too_large")
    return raw


def run_session(binary, rom, schedule=None, per_step=5.0, overall=60.0,
                out_dir=None, slot_dir=None, owner="screenshot-gate", cycles=("cold", "warm")):
    """Returns (status, reason, evidence). The binary runs in a private --portable profile."""
    binary = Path(binary)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return "BLOCKED", "geargrafx_standalone_missing", {}
    steps = [dict(s) for s in DEFAULT_SCHEDULE] if schedule is None else list(schedule)
    if len(steps) > MAX_SCHEDULE_STEPS or any(not isinstance(s, dict) for s in steps):
        return "FAIL", "invalid_schedule", {}
    shot_dir = None
    if out_dir is not None:
        shot_dir = Path(out_dir).expanduser()
        if not shot_dir.is_absolute():
            return "FAIL", "output_dir_must_be_absolute", {}
        repo = Path(__file__).resolve().parents[1]
        try:
            shot_dir.resolve().relative_to(repo.resolve())
            return "FAIL", "output_dir_inside_repo", {}
        except ValueError:
            pass
    try:
        rom_bytes = Path(rom).read_bytes()
    except OSError:
        return "FAIL", "rom_unreadable", {}
    evidence = {"rom_sha256": hashlib.sha256(rom_bytes).hexdigest(),
                "schedule": steps, "cycles": list(cycles), "screenshots": []}
    deadline = time.monotonic() + overall

    def check_overall():
        if time.monotonic() >= deadline:
            raise Fail("TIMEOUT", "overall_timeout")

    held = None
    if slot_dir is not None:
        try:
            held = slots.acquire(slot_dir, owner)
        except slots.SlotError:
            return "BLOCKED", "slot_unavailable", {}
        except (OSError, ValueError):
            return "FAIL", "slot_error", {}
    status, reason = "FAIL", "protocol_error"
    try:
        if shot_dir is not None:
            try:
                shot_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                return "FAIL", "shot_dir_unwritable", evidence
        with tempfile.TemporaryDirectory(prefix="pce-shot-") as profile:
            try:
                exe = shutil.copy2(binary, Path(profile) / "geargrafx")
            except OSError:
                return "FAIL", "binary_copy_failed", evidence
            c = None
            try:
                check_overall()
                # Live argv mirrors the checkpoint client: headless MCP-stdio
                # mode with a private portable profile (R1 P1 fix).
                c = base.Client([str(exe), "--headless", "--mcp-stdio", "--portable"],
                                profile, max_line=MAX_IMAGE_LINE,
                                max_queued=MAX_IMAGE_QUEUED, max_reply=MAX_IMAGE_REPLY)
                c.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                         "clientInfo": {"name": "pce-screenshot", "version": "0"}},
                          per_step)
                c.notify("notifications/initialized")
                check_overall()
                tools = c.request("tools/list", timeout=per_step).get("tools", [])
                if not isinstance(tools, list) or not all(
                        isinstance(t, dict) and isinstance(t.get("name"), str) for t in tools):
                    raise Fail("FAIL", "malformed_tools_list")
                c.schemas = {t["name"]: t.get("inputSchema") or {} for t in tools}
                missing = [t for t in REQUIRED if t not in c.schemas]
                if missing:
                    raise Fail("FAIL", "missing_tools:" + ",".join(missing))
                check_overall()
                c.call("debug_pause", {}, timeout=per_step)
                c.call("load_media", {"file_path": str(Path(rom).resolve())}, timeout=per_step)
                for label in cycles:
                    check_overall()
                    c.call("debug_reset", {}, timeout=per_step)
                    c.call("debug_continue", {}, timeout=per_step)
                    for i, press_args in enumerate(steps):
                        check_overall()
                        c.call("controller_button", dict(press_args), timeout=per_step)
                        check_overall()
                        raw = take_screenshot(c, per_step)
                        entry = {"cycle": label, "step": i, "bytes": len(raw),
                                 "sha256": hashlib.sha256(raw).hexdigest()}
                        if shot_dir is not None:
                            ext = ".png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else ".bin"
                            name = f"screenshot-{label}-{i:02d}{ext}"
                            (shot_dir / name).write_bytes(raw)
                            entry["file"] = name
                        evidence["screenshots"].append(entry)
                status, reason = "PASS", "ok"
            except Fail as f:
                status, reason = f.status, f.reason
                if reason == "process_exited" and c is not None:
                    try:
                        rc = c.proc.poll()
                    except (OSError, ValueError):
                        rc = None
                    if rc not in (None, 0):
                        reason = "child_exit_failure"
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                status, reason = "FAIL", "protocol_error"
            finally:
                gone = c.close() if c else True
            if not gone:
                status, reason = "FAIL", "process_not_terminated"
            else:
                evidence["process_terminated"] = True
    finally:
        if held is not None:
            try:
                slots.release(slot_dir, held["slot"], owner)
            except slots.SlotError:
                evidence["slot_released"] = False
                return "FAIL", "slot_release_failed", evidence
            else:
                evidence["slot_released"] = True
    return status, reason, evidence


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", default=os.environ.get("GEARGRAFX_DESKTOP", ""))
    p.add_argument("--rom", required=True)
    p.add_argument("--output")
    p.add_argument("--shot-dir", default=None,
                   help="absolute local-only directory for validated screenshots (never inside the repo)")
    p.add_argument("--per-step", type=float, default=5.0)
    p.add_argument("--overall", type=float, default=60.0)
    p.add_argument("--slot-dir", default=None)
    p.add_argument("--owner", default="screenshot-gate")
    a = p.parse_args(argv)
    status, reason, ev = run_session(a.binary or "/nonexistent", a.rom, per_step=a.per_step,
                                     overall=a.overall, out_dir=a.shot_dir,
                                     slot_dir=a.slot_dir, owner=a.owner)
    out = {"status": status, "reason": reason, **ev}
    if a.output:
        Path(a.output).write_text(json.dumps(out, indent=2) + "\n")
    print(f"{status}: {reason}")
    return {"PASS": 0, "BLOCKED": 3}.get(status, 1)


if __name__ == "__main__":
    sys.exit(main())
