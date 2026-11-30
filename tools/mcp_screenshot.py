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

R2 hardening (PR #924 review):
- PNG structural validation (stdlib struct+zlib only): signature, IHDR-first with sane
  dimensions, per-chunk length/type/CRC walk, mandatory terminal IEND.
- Overall-deadline guarantee: every RPC uses timeout=min(per_step, remaining); a final
  recheck runs before PASS; non-finite/non-positive timeouts are FAIL invalid_timeout;
  child cleanup runs under a separate finite CLEANUP_TIMEOUT with evidence cleanup_timeout.
- Synthetic-only media gate: the ROM path is allowlisted BEFORE any read/hash/load_media.
  Only (a) repo-tracked synthetic fixtures under tests/fixtures/ or build/, or (b) files
  under an explicit --fixture-root tmpdir, are accepted. Protected names (any path
  component named "rom", or filenames containing syscard/systemcard markers) are rejected
  by name without reading them. Symlinks are resolved and re-checked; output screenshot
  bytes are created with O_CREAT|O_EXCL|O_NOFOLLOW semantics.
- Slot quarantine: when the child cannot be confirmed reaped, the slot lock is left in
  place (never released back to the pool) with recovery evidence, and only the owned
  child proc is ever signalled (no foreign-PID reap/kill).
"""
import argparse
import base64
import binascii
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import threading
import time
import zlib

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

# Structurally valid PNG dimensions must be nonzero and bounded (R2-1).
MAX_PNG_DIM = 8192
PNG_SIG = b"\x89PNG\r\n\x1a\n"

# Child cleanup runs under its own finite budget, never against the overall deadline.
CLEANUP_TIMEOUT = 5.0

# Name-based protected-media markers. These are matched against path components only;
# protected files are never opened, read, or hashed.
_PROTECTED_DIRNAME = "rom"
_PROTECTED_NAME_SUBSTRINGS = ("syscard", "systemcard", "system_card")

REQUIRED = ("load_media", "debug_pause", "debug_reset", "debug_continue",
            "get_screenshot", "controller_button")

# Default finite schedule: one RUN press and release. Argument names are validated
# against the discovered controller_button inputSchema at runtime (schema_mismatch
# fails closed); they describe the fake-server/live-pinned shape and must be re-pinned
# against tools/list on any new server instead of being guessed.
DEFAULT_SCHEDULE = ({"button": "run", "action": "press"},
                    {"button": "run", "action": "release"})


def _is_valid_png(raw):
    """True only for a structurally valid PNG (stdlib only, no image deps)."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 8:
        return False
    raw = bytes(raw)
    if raw[:8] != PNG_SIG:
        return False
    n = len(raw)
    off = 8
    seen_ihdr = False
    while True:
        if off + 8 > n:
            return False  # truncated chunk header
        try:
            (length,) = struct.unpack_from(">I", raw, off)
        except struct.error:
            return False
        ctype = raw[off + 4:off + 8]
        if not all(65 <= b <= 90 or 97 <= b <= 122 for b in ctype):
            return False  # chunk type must be ASCII letters
        if length > MAX_IMAGE_BYTES:
            return False  # absurd chunk length
        end = off + 8 + length + 4
        if end > n:
            return False  # truncated chunk data/CRC
        data = raw[off + 8:off + 8 + length]
        try:
            (stored,) = struct.unpack_from(">I", raw, off + 8 + length)
        except struct.error:
            return False
        if (zlib.crc32(ctype + data) & 0xFFFFFFFF) != stored:
            return False  # corrupt chunk
        if not seen_ihdr:
            if ctype != b"IHDR":
                return False  # IHDR must be first
            if length != 13:
                return False
            try:
                (width, height) = struct.unpack_from(">II", data, 0)
            except struct.error:
                return False
            if width == 0 or height == 0 or width > MAX_PNG_DIM or height > MAX_PNG_DIM:
                return False  # absurd dimensions
            seen_ihdr = True
        elif ctype == b"IHDR":
            return False  # duplicate IHDR
        if ctype == b"IEND":
            if length != 0:
                return False
            return end == n  # mandatory terminal IEND with no trailing bytes
        off = end
        if off >= n:
            return False  # ended without IEND


def _decode_raw(reply):
    """Decoded screenshot bytes without structural validation, or None."""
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
        return bytes(v) or None
    return None


def parse_image(reply):
    """Decoded screenshot bytes, or None when the reply carries no *valid PNG* image."""
    raw = _decode_raw(reply)
    if raw is None or not _is_valid_png(raw):
        return None
    return raw


def take_screenshot(c, timeout):
    """Call get_screenshot with no assumed arguments; validate size and PNG structure."""
    raw = _decode_raw(c.call("get_screenshot", {}, timeout=timeout))
    if raw is None:
        raise Fail("FAIL", "invalid_screenshot")
    if len(raw) > MAX_IMAGE_BYTES:
        raise Fail("FAIL", "screenshot_too_large")
    if not _is_valid_png(raw):
        raise Fail("FAIL", "invalid_screenshot")
    return raw


def _validate_timeouts(per_step, overall):
    try:
        ps = float(per_step)
        ov = float(overall)
    except (TypeError, ValueError):
        raise Fail("FAIL", "invalid_timeout")
    if not math.isfinite(ps) or not math.isfinite(ov) or ps <= 0 or ov <= 0:
        raise Fail("FAIL", "invalid_timeout")
    return ps, ov


def _is_protected_media_path(resolved):
    """Name-based protected-media check; never reads file contents."""
    for part in resolved.parts:
        low = part.lower()
        if low == _PROTECTED_DIRNAME:
            return True
        if any(marker in low for marker in _PROTECTED_NAME_SUBSTRINGS):
            return True
    return False


def _check_rom_allowed(rom, fixture_root):
    """Resolve + allowlist the ROM path BEFORE any read/hash/load_media.

    Accepts only (a) repo-tracked synthetic fixtures under tests/fixtures/ or build/,
    or (b) files under an explicit fixture_root tmpdir. Protected names, symlink
    escapes, traversal, and anything outside the allowlist are FAIL (never read).
    Returns the resolved absolute Path.
    """
    repo = Path(__file__).resolve().parents[1]
    raw = Path(rom).expanduser()
    try:
        resolved = raw.resolve()
    except (OSError, ValueError):
        raise Fail("FAIL", "rom_not_allowlisted")
    # Name-based protected-media rejection first (never read these paths).
    if _is_protected_media_path(resolved) or _is_protected_media_path(raw):
        raise Fail("FAIL", "protected_media_path")
    allowed_roots = [repo / "tests" / "fixtures", repo / "build"]
    fixture_resolved = None
    if fixture_root is not None:
        try:
            fixture_resolved = Path(fixture_root).expanduser().resolve()
        except (OSError, ValueError):
            raise Fail("FAIL", "invalid_fixture_root")
        allowed_roots.append(fixture_resolved)
    for root in allowed_roots:
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        else:
            return resolved
    raise Fail("FAIL", "rom_not_allowlisted")


def _check_shot_dir(out_dir):
    """Validate the local-only screenshot directory (absolute, outside repo, no symlink)."""
    shot_dir = Path(out_dir).expanduser()
    if not shot_dir.is_absolute():
        raise Fail("FAIL", "output_dir_must_be_absolute")
    repo = Path(__file__).resolve().parents[1]
    try:
        resolved = shot_dir.resolve()
    except (OSError, ValueError):
        raise Fail("FAIL", "output_dir_must_be_absolute")
    try:
        resolved.relative_to(repo.resolve())
    except ValueError:
        pass
    else:
        raise Fail("FAIL", "output_dir_inside_repo")
    if os.path.lexists(shot_dir) and shot_dir.is_symlink():
        raise Fail("FAIL", "output_symlink_rejected")
    if os.path.lexists(resolved) and resolved.is_symlink():
        raise Fail("FAIL", "output_symlink_rejected")
    return shot_dir


def _check_evidence_output(output):
    """Evidence JSON may only go to an absolute local-only path outside the repo."""
    out = Path(output).expanduser()
    if not out.is_absolute():
        raise Fail("FAIL", "output_must_be_absolute")
    repo = Path(__file__).resolve().parents[1]
    try:
        resolved = out.resolve()
    except (OSError, ValueError):
        raise Fail("FAIL", "output_must_be_absolute")
    try:
        resolved.relative_to(repo.resolve())
    except ValueError:
        pass
    else:
        raise Fail("FAIL", "output_inside_repo")
    if os.path.lexists(out) and out.is_symlink():
        raise Fail("FAIL", "output_symlink_rejected")
    return out


def _write_shot_exclusive(path, data):
    """Write screenshot bytes without following symlinks and without overwriting."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    flags |= nofollow
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError as error:
        raise Fail("FAIL", "shot_output_symlink" if Path(path).is_symlink() else "shot_write_failed") from error
    except OSError as error:
        raise Fail("FAIL", "shot_write_failed") from error
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    except OSError as error:
        raise Fail("FAIL", "shot_write_failed") from error


def _close_bounded(c, timeout=CLEANUP_TIMEOUT):
    """Close/reap the owned child under a separate finite cleanup timeout.

    Returns (gone, timed_out). Only the owned proc is ever touched; foreign PIDs
    are never signalled (the close path acts solely on c.proc).
    """
    box = {}
    worker = threading.Thread(target=lambda: box.update(gone=c.close()), daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return False, True
    return bool(box.get("gone")), False


def run_session(binary, rom, schedule=None, per_step=5.0, overall=60.0,
                out_dir=None, slot_dir=None, owner="screenshot-gate", cycles=("cold", "warm"),
                fixture_root=None):
    """Returns (status, reason, evidence). The binary runs in a private --portable profile."""
    binary = Path(binary)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return "BLOCKED", "geargrafx_standalone_missing", {}
    try:
        per_step, overall = _validate_timeouts(per_step, overall)
    except Fail as f:
        return f.status, f.reason, {}
    steps = [dict(s) for s in DEFAULT_SCHEDULE] if schedule is None else list(schedule)
    if len(steps) > MAX_SCHEDULE_STEPS or any(not isinstance(s, dict) for s in steps):
        return "FAIL", "invalid_schedule", {}
    shot_dir = None
    if out_dir is not None:
        try:
            shot_dir = _check_shot_dir(out_dir)
        except Fail as f:
            return f.status, f.reason, {}
    try:
        allowed_rom = _check_rom_allowed(rom, fixture_root)
    except Fail as f:
        return f.status, f.reason, {}
    try:
        rom_bytes = allowed_rom.read_bytes()
    except OSError:
        return "FAIL", "rom_unreadable", {}
    evidence = {"rom_sha256": hashlib.sha256(rom_bytes).hexdigest(),
                "schedule": steps, "cycles": list(cycles), "screenshots": [],
                "cleanup_timeout": False}
    deadline = time.monotonic() + overall

    def check_overall():
        if time.monotonic() >= deadline:
            raise Fail("TIMEOUT", "overall_timeout")

    def budget():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise Fail("TIMEOUT", "overall_timeout")
        return min(per_step, remaining)

    held = None
    if slot_dir is not None:
        try:
            held = slots.acquire(slot_dir, owner)
        except slots.SlotError:
            return "BLOCKED", "slot_unavailable", {}
        except (OSError, ValueError):
            return "FAIL", "slot_error", {}
    status, reason = "FAIL", "protocol_error"
    gone = True  # no child yet; only an owned child ever affects the slot
    child_pid = None
    timed_out = False
    try:
        if shot_dir is not None:
            try:
                shot_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                return "FAIL", "shot_dir_unwritable", evidence
            # Re-check after creation: a raced/planted symlink must not be followed.
            if shot_dir.is_symlink():
                return "FAIL", "output_symlink_rejected", evidence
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
                try:
                    child_pid = c.proc.pid
                except (AttributeError, OSError):
                    child_pid = None
                c.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                         "clientInfo": {"name": "pce-screenshot", "version": "0"}},
                          budget())
                c.notify("notifications/initialized", budget())
                check_overall()
                tools = c.request("tools/list", timeout=budget()).get("tools", [])
                if not isinstance(tools, list) or not all(
                        isinstance(t, dict) and isinstance(t.get("name"), str) for t in tools):
                    raise Fail("FAIL", "malformed_tools_list")
                c.schemas = {t["name"]: t.get("inputSchema") or {} for t in tools}
                missing = [t for t in REQUIRED if t not in c.schemas]
                if missing:
                    raise Fail("FAIL", "missing_tools:" + ",".join(missing))
                check_overall()
                c.call("debug_pause", {}, timeout=budget())
                c.call("load_media", {"file_path": str(allowed_rom)}, timeout=budget())
                for label in cycles:
                    check_overall()
                    c.call("debug_reset", {}, timeout=budget())
                    c.call("debug_continue", {}, timeout=budget())
                    for i, press_args in enumerate(steps):
                        check_overall()
                        c.call("controller_button", dict(press_args), timeout=budget())
                        check_overall()
                        raw = take_screenshot(c, budget())
                        entry = {"cycle": label, "step": i, "bytes": len(raw),
                                 "sha256": hashlib.sha256(raw).hexdigest()}
                        if shot_dir is not None:
                            name = f"screenshot-{label}-{i:02d}.png"
                            _write_shot_exclusive(shot_dir / name, raw)
                            entry["file"] = name
                        evidence["screenshots"].append(entry)
                check_overall()  # final deadline recheck: never PASS past the deadline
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
                if c is None:
                    gone, timed_out = True, False
                else:
                    # Cleanup/reap runs under its own finite timeout, separate from
                    # the overall session deadline; only the owned child is touched.
                    gone, timed_out = _close_bounded(c, CLEANUP_TIMEOUT)
                evidence["cleanup_timeout"] = bool(timed_out)
            if not gone:
                status, reason = "FAIL", "process_not_terminated"
            else:
                evidence["process_terminated"] = True
    finally:
        if held is not None:
            if not gone:
                # Quarantine: do NOT release the slot back to the pool. Leave the
                # lock file in place and record recovery info (slot path + owner).
                evidence["slot_quarantined"] = True
                evidence["slot"] = held.get("slot")
                evidence["slot_owner"] = held.get("owner", owner)
                evidence["slot_path"] = held.get("lock")
                if child_pid is not None:
                    evidence["slot_child_pid"] = child_pid
                evidence["slot_released"] = False
                status, reason = "FAIL", "process_not_terminated"
            else:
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
    p.add_argument("--fixture-root", default=None,
                   help="explicit tmpdir allowlist root for synthetic ROM fixtures")
    p.add_argument("--per-step", type=float, default=5.0)
    p.add_argument("--overall", type=float, default=60.0)
    p.add_argument("--slot-dir", default=None)
    p.add_argument("--owner", default="screenshot-gate")
    a = p.parse_args(argv)
    if a.output is not None:
        try:
            _check_evidence_output(a.output)
        except Fail as f:
            print(f"{f.status}: {f.reason}")
            return 1
    try:
        per_step, overall = _validate_timeouts(a.per_step, a.overall)
    except Fail as f:
        print(f"{f.status}: {f.reason}")
        return 1
    status, reason, ev = run_session(a.binary or "/nonexistent", a.rom, per_step=per_step,
                                     overall=overall, out_dir=a.shot_dir,
                                     slot_dir=a.slot_dir, owner=a.owner,
                                     fixture_root=a.fixture_root)
    out = {"status": status, "reason": reason, **ev}
    if a.output is not None:
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(_check_evidence_output(a.output), flags, 0o600)
        except OSError:
            print(f"{status}: {reason}")
            return 1
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(out, indent=2) + "\n")
        except OSError:
            print(f"{status}: {reason}")
            return 1
    print(f"{status}: {reason}")
    return {"PASS": 0, "BLOCKED": 3}.get(status, 1)


if __name__ == "__main__":
    sys.exit(main())
