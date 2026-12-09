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

R4 hardening (PR #924 review):
- PNG allowlist (R4-3): only 8-bit truecolour (/alpha) IHDRs are accepted;
  unknown critical chunks, bad PLTE lengths, PLTE with grey types, and
  indexed colour without PLTE are rejected fail-closed.
- Trusted regeneration (R4-1): authenticating a ROM additionally requires
  byte-identity (compare_digest) with a fresh rebuild from the repo's own
  trusted generators in private staging, before any hash/evidence/spawn.
- Staged load (R4-2): authenticated bytes are copied to a session-owned 0700
  dir (0600 O_EXCL|O_NOFOLLOW file) and only the staged copy reaches
  load_media; the original path is never reopened.
- Pinned writers (R4-4): both writers bind to a verified parent dir fd with
  a pinned repo-inside recheck, safe ancestor walk, leaf-name validation,
  and no mkdir exist_ok through unpinned parents.
R5 hardening (PR #924 review):
- Overall deadline at session start (R5-1): the monotonic deadline is
  established immediately after timeout validation, before any
  authentication/regeneration. _authenticate_rom/_regenerate_trusted_bytes
  and every generator subprocess (tools/build.py, tools/build_rom.py via a
  bounded helper) run against the remaining budget with a finite timeout;
  budget expiry is TIMEOUT overall_timeout, never rom_not_trusted, with zero
  spawn/load/evidence and no slot leak. Child stop/reap is kill-then-wait
  under a separate finite CLEANUP_TIMEOUT (no orphans, foreign PIDs never
  touched); post-deadline spawns are refused via check_overall.
- Verified-fd writers (R5-2): _ensure_shot_dir creates missing levels by
  dir_fd traversal with relative mkdir/open under a verified parent fd (no
  full-path mkdir through unpinned parents); both writers bind the leaf
  create to the verified fd; _pinned_parent_recheck is fail-closed on OSError
  (unverifiable boundary is FAIL, never pass-through).
Threat model (no same-UID absolute claims): the symlink/TOCTOU/races gates
below assume a cooperative or opportunistic same-directory writer (pre-planted
symlinks, ancestor swaps, cross-worktree lock holders) and fail closed with
zero writes inside the repo on any ambiguity. They do NOT claim absolute
defeat of an active same-UID adversary (who can already ptrace, replace fds,
revoke /proc, or race arbitrarily); /proc/self/fd rechecks are a best-effort
pin, and an unverifiable boundary fails closed rather than passing.
R2/R3 hardening (PR #924 review):
- PNG structural validation (stdlib struct+zlib only): signature, IHDR-first with sane
  dimensions, per-chunk length/type/CRC walk, mandatory terminal IEND.
- R3-1 PNG payload validation (PR #924 R3 review, fail-closed): mandatory IDAT
  presence, bounded zlib decompress of the concatenated IDAT stream (cap
  MAX_IMAGE_BYTES) with scanline validation. interlace==1 is rejected (screenshots
  are never interlaced). After the first IDAT only IDAT/IEND chunks are allowed
  (fail-closed for the encoder-minimal screenshot gate; documented choice, pinned
  by tests). IHDR color-type/bit-depth/compression/filter fields are checked
  against the PNG spec table.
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
import contextlib
import hashlib
import hmac
import io
import json
import math
import os
from pathlib import Path
import shutil
import stat
import subprocess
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

# Valid (color_type, bit_depth) combos per the PNG spec table (kept for reference).
_PNG_VALID_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8),
                     4: (8, 16), 6: (8, 16)}
_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}

# R4-3 screenshot-gate allowlist: only 8-bit truecolour (/alpha) screenshots are
# accepted. Grey/indexed/16-bit payloads are rejected fail-closed even when the
# chunk walk and zlib stream are otherwise well-formed.
_PNG_ALLOWLIST = frozenset({(8, 2), (8, 6)})
# Known critical chunks (first letter uppercase). Any other critical chunk is
# rejected fail-closed (R4-3); unknown ancillary chunks stay subject to the
# existing post-IDAT rule (only IDAT/IEND allowed after the first IDAT).
_PNG_KNOWN_CRITICAL = frozenset({b"IHDR", b"PLTE", b"IDAT", b"IEND"})

# Trusted synthetic-fixture registry (R3-3, PR #924 R3 review). Name-based only:
# the basename of the ROM must be one of the outputs of the repo's own synthetic
# generators, and its size must match that generator's contract. Reuses:
# - tools/build.py:build() from tests/fixtures/smoke.s + smoke.cfg
#   -> smoke-test-not-bios.pce, 8192 bytes headerless HuCARD.
# - tools/build_rom.py:build() from src/boot.s + src/bank0.cfg + api_slots.json
#   -> dev-only-not-compatible-syscard3.pce, IMAGE_BYTES (256 KiB).
# - tools/build_dev_boot_internal.py:build_dev_boot_internal() (verified against
#   the bios-dev base) -> dev-only-not-compatible-dev-boot-internal.pce, 256 KiB.
# The registry pins (name, size) only as a fast pre-check -- never a sha of
# unvetted bytes, never a manifest shipped beside an untrusted ROM. Content
# trust comes from R4-1 below: the bytes must additionally be byte-identical
# to a fresh rebuild from the repo's own trusted generators (regenerate in
# private staging + compare_digest). Any other name is rom_not_trusted;
# any other size is rom_bad_size. Protected names are rejected before any open.
TRUSTED_FIXTURES = {
    "smoke-test-not-bios.pce": {"size": 8192, "generator": "tools/build.py"},
    "dev-only-not-compatible-syscard3.pce": {"size": 256 * 1024,
                                                "generator": "tools/build_rom.py"},
    "dev-only-not-compatible-dev-boot-internal.pce": {
        "size": 256 * 1024, "generator": "tools/build_dev_boot_internal.py"},
}
TRUSTED_FIXTURE_SIZES = frozenset({8192, 256 * 1024})
# Hard cap on ROM bytes read through the fd path (largest trusted fixture).
MAX_ROM_BYTES = 256 * 1024


def _repo_root():
    """Repo root for inside-repo checks. Test-only seam: tests point it at a
    synthetic fake repo so the RED matrix never touches the real checkout."""
    return Path(__file__).resolve().parents[1]

# Default shared slot allocator state (R3-2). Shared across worktrees of the same
# user via XDG cache (falls back to ~/.cache); --slot-dir overrides it for CI
# isolation. Never a per-run mkdtemp dir (that would void the bound).
def _default_slot_dir():
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
    return base / "oss-pce-cd-bios" / "geargrafx-slots"


DEFAULT_SLOT_DIR = _default_slot_dir()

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
DEFAULT_SCHEDULE = ({"player": 1, "button": "run", "action": "press"},
                    {"player": 1, "button": "run", "action": "release"})


def _is_valid_png(raw):
    """True only for a structurally valid PNG (stdlib only, no image deps).

    R3-1 fail-closed choices (pinned by tests): interlace==1 is rejected, and
    after the first IDAT only IDAT/IEND chunks are accepted. The concatenated
    IDAT stream must decompress (bounded by MAX_IMAGE_BYTES) to exactly the
    IHDR-derived scanline length with filter bytes in 0..4. No filter
    reconstruction is performed (byte-range gate only -- deliberate scope limit).
    R4-3 narrowing (pinned by tests): only 8-bit truecolour (/alpha) IHDRs
    (8,2)/(8,6) are accepted; unknown critical chunks are rejected; PLTE must
    precede IDAT, appear at most once, carry 1..256 RGB entries, and never
    accompany grey types; indexed colour without PLTE is rejected.
    """
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 8:
        return False
    raw = bytes(raw)
    if raw[:8] != PNG_SIG:
        return False
    try:
        n = len(raw)
        off = 8
        seen_ihdr = False
        seen_plte = False
        seen_idat = False
        idat_parts = []
        width = height = bit_depth = color_type = None
        while True:
            if off + 8 > n:
                return False  # truncated chunk header
            (length,) = struct.unpack_from(">I", raw, off)
            ctype = raw[off + 4:off + 8]
            if not all(65 <= b <= 90 or 97 <= b <= 122 for b in ctype):
                return False  # chunk type must be ASCII letters
            if length > MAX_IMAGE_BYTES:
                return False  # absurd chunk length
            end = off + 8 + length + 4
            if end > n:
                return False  # truncated chunk data/CRC
            data = raw[off + 8:off + 8 + length]
            (stored,) = struct.unpack_from(">I", raw, off + 8 + length)
            if (zlib.crc32(ctype + data) & 0xFFFFFFFF) != stored:
                return False  # corrupt chunk
            if not seen_ihdr:
                if ctype != b"IHDR":
                    return False  # IHDR must be first
                if length != 13:
                    return False
                (width, height, bit_depth, color_type, comp, filt, inter) = \
                    struct.unpack(">IIBBBBB", data)
                if width == 0 or height == 0 or width > MAX_PNG_DIM or height > MAX_PNG_DIM:
                    return False  # absurd dimensions
                if (bit_depth, color_type) not in _PNG_ALLOWLIST:
                    return False  # R4-3: 8-bit truecolour (/alpha) only
                if comp != 0 or filt != 0:
                    return False  # unsupported compression/filter method
                if inter == 1:
                    return False  # R3-1: interlaced screenshots rejected fail-closed
                if inter != 0:
                    return False
                seen_ihdr = True
            else:
                if ctype == b"IHDR":
                    return False  # duplicate IHDR
                if 65 <= ctype[0] <= 90 and ctype not in _PNG_KNOWN_CRITICAL:
                    return False  # R4-3: unknown critical chunk rejected
                if seen_idat and ctype not in (b"IDAT", b"IEND"):
                    return False  # R3-1: only IDAT/IEND allowed after first IDAT
                if ctype == b"PLTE":
                    if seen_idat:
                        return False  # PLTE must precede first IDAT
                    if seen_plte:
                        return False  # duplicate PLTE
                    if color_type in (0, 4):
                        return False  # R4-3: PLTE forbidden with grey types
                    if len(data) == 0 or len(data) > 768 or len(data) % 3 != 0:
                        return False  # R4-3: PLTE is 1..256 RGB entries
                    seen_plte = True
                if ctype == b"IDAT":
                    seen_idat = True
                    idat_parts.append(bytes(data))
            if ctype == b"IEND":
                if length != 0:
                    return False
                if end != n:
                    return False  # mandatory terminal IEND, no trailing bytes
                break
            off = end
            if off >= n:
                return False  # ended without IEND
        if not seen_idat:
            return False  # R3-1: mandatory IDAT (RED-A: IHDR->IEND rejected)
        if color_type == 3 and not seen_plte:
            return False  # R4-3: indexed colour without PLTE rejected
        # R3-1: bounded decompress of the concatenated IDAT stream (RED-B).
        channels = _PNG_CHANNELS[color_type]
        bits_per_pixel = bit_depth * channels
        row_bytes = (width * bits_per_pixel + 7) // 8
        expected_raw = height * (1 + row_bytes)
        if expected_raw > MAX_IMAGE_BYTES:
            return False  # decompression-bomb pre-cap
        blob = b"".join(idat_parts)
        try:
            dec = zlib.decompressobj()
            out = []
            out_len = 0
            cap = MAX_IMAGE_BYTES
            step = 65536
            for i in range(0, len(blob) or 1, step):
                piece = blob[i:i + step] if blob else b""
                chunk_out = dec.decompress(piece, cap - out_len + 1)
                out.append(chunk_out)
                out_len += len(chunk_out)
                if out_len > cap:
                    return False
                if not blob:
                    break
            tail = dec.flush(cap - out_len + 1) if cap - out_len >= 0 else b""
            out.append(tail)
            out_len += len(tail)
        except (zlib.error, OverflowError, ValueError, MemoryError):
            return False  # corrupt zlib payload
        if out_len > cap:
            return False
        try:
            if not dec.eof or dec.unused_data:
                return False  # truncated or trailing-garbage zlib stream
        except (AttributeError, zlib.error):
            return False
        img = b"".join(out)
        if len(img) != expected_raw:
            return False  # wrong scanline payload size
        stride = 1 + row_bytes
        for r in range(height):
            if img[r * stride] > 4:
                return False  # filter byte out of range
        return True
    except (struct.error, OverflowError, ValueError, MemoryError):
        return False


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
    """Call get_screenshot with no assumed arguments; validate size and PNG structure.

    Uses the raw tools/call reply (not Client.call's text-only projection) so
    live-server type:image content blocks ({type:image, data:b64,
    mimeType:image/png}) survive; text-shape replies (fake-server and older
    servers: type:text JSON carrying image/screenshot/data keys) are parsed
    the same way Client.call parses them, then decoded via the shared
    base.find path. Text-shape compat is kept for the fake server.
    """
    reply = c.request("tools/call", {"name": "get_screenshot", "arguments": {}},
                      timeout=timeout)
    if not isinstance(reply, dict):
        raise Fail("FAIL", "tools/call_malformed_result")
    if reply.get("isError"):
        raise Fail("FAIL", "get_screenshot_error")
    raw = _decode_raw(reply)
    if raw is None:
        # Text-shape compat: Client.call concatenates type:text blocks and
        # JSON-parses them; mirror that here so fake-server replies keep working.
        text = "".join(
            block.get("text", "") for block in reply.get("content", [])
            if isinstance(block, dict) and block.get("type") == "text")
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if parsed is not None:
            raw = _decode_raw(parsed)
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


def _raise_if_expired(deadline):
    """R5-1: budget expiry is TIMEOUT overall_timeout, never rom_not_trusted."""
    if deadline is None:
        return
    try:
        expired = time.monotonic() >= float(deadline)
    except (TypeError, ValueError):
        return
    if expired:
        raise Fail("TIMEOUT", "overall_timeout")


def _remaining_or_raise(deadline):
    """Remaining budget in seconds, or TIMEOUT overall_timeout when exhausted."""
    if deadline is None:
        return None
    try:
        remaining = float(deadline) - time.monotonic()
    except (TypeError, ValueError):
        return None
    if not math.isfinite(remaining) or remaining <= 0:
        raise Fail("TIMEOUT", "overall_timeout")
    return remaining


def _is_protected_media_path(resolved):
    """Name-based protected-media check; never reads file contents."""
    for part in resolved.parts:
        low = part.lower()
        if low == _PROTECTED_DIRNAME:
            return True
        if any(marker in low for marker in _PROTECTED_NAME_SUBSTRINGS):
            return True
    return False


def _is_broad_fixture_root(resolved, repo):
    """True when a fixture root is too broad to confer any trust."""
    try:
        home = Path.home().resolve()
    except (OSError, ValueError):
        home = None
    if resolved == Path("/"):
        return True
    if home is not None and (resolved == home or resolved in home.parents):
        # The root IS home or an ancestor of home (e.g. /home when home is
        # /home/user, or / itself): it covers the whole user tree.
        # A root strictly below home is fine.
        return True
    if resolved == repo or resolved in repo.parents or repo in resolved.parents:
        # The root is the repo, an ancestor of the repo, or strictly inside the
        # repo (repo-internal roots add no tmpdir isolation).
        return True
    return False


def _authenticate_rom(rom, fixture_root, deadline=None):
    """Resolve, allowlist, and authenticate the ROM BEFORE any hash/load_media.

    R5-1: when deadline is given, the remaining budget bounds the structural
    check and the trusted rebuild; expiry is TIMEOUT overall_timeout (never
    rom_not_trusted) with no spawn/load/evidence. Returns (resolved, data,
    fixture_id, file_id) where fixture_id is the trusted registry basename
    and file_id is (st_dev, st_ino, st_size, st_mtime_ns) for the legacy
    post-auth swap recheck. Name-based registry only: basename must be in
    TRUSTED_FIXTURES and size must match. Protected names are rejected by
    name without opening. Reads go through a single O_RDONLY|O_NOFOLLOW fd;
    hardlinks (st_nlink != 1) are rejected. R4-1: after the fd read, the bytes
    must additionally satisfy the generators' structural checks AND be
    byte-identical (compare_digest) to a fresh rebuild from the repo's own
    trusted sources in private staging. The digest/hash/evidence path below
    therefore never sees unvetted bytes.
    """
    _raise_if_expired(deadline)
    repo = _repo_root()
    raw = Path(rom).expanduser()
    try:
        resolved = raw.resolve()
    except (OSError, ValueError):
        raise Fail("FAIL", "rom_not_allowlisted")
    # Name-based protected-media rejection first (never read these paths).
    if _is_protected_media_path(resolved) or _is_protected_media_path(raw):
        raise Fail("FAIL", "protected_media_path")
    allowed_roots = [repo / "tests" / "fixtures", repo / "build"]
    if fixture_root is not None:
        fraw = Path(fixture_root).expanduser()
        if not fraw.is_absolute():
            raise Fail("FAIL", "invalid_fixture_root")
        try:
            fixture_resolved = fraw.resolve()
        except (OSError, ValueError):
            raise Fail("FAIL", "invalid_fixture_root")
        if fraw != fixture_resolved:
            raise Fail("FAIL", "invalid_fixture_root")  # symlinked root
        if _is_protected_media_path(fixture_resolved) or _is_protected_media_path(fraw):
            raise Fail("FAIL", "protected_media_path")
        if _is_broad_fixture_root(fixture_resolved, repo.resolve()):
            raise Fail("FAIL", "invalid_fixture_root")
        try:
            if not fixture_resolved.is_dir():
                raise Fail("FAIL", "invalid_fixture_root")
        except OSError:
            raise Fail("FAIL", "invalid_fixture_root")
        allowed_roots.append(fixture_resolved)
    for root in allowed_roots:
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        else:
            break
    else:
        raise Fail("FAIL", "rom_not_allowlisted")
    fixture_id = resolved.name
    expected = TRUSTED_FIXTURES.get(fixture_id)
    if expected is None:
        raise Fail("FAIL", "rom_not_trusted")
    try:
        lst = os.lstat(resolved)
    except OSError:
        raise Fail("FAIL", "rom_unreadable")
    if stat.S_ISLNK(lst.st_mode):
        raise Fail("FAIL", "rom_not_allowlisted")  # symlink: fail closed
    if not stat.S_ISREG(lst.st_mode):
        raise Fail("FAIL", "rom_not_trusted")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(resolved, os.O_RDONLY | nofollow)
    except OSError:
        raise Fail("FAIL", "rom_unreadable")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Fail("FAIL", "rom_not_trusted")
        if st.st_nlink != 1:
            raise Fail("FAIL", "rom_not_trusted")  # hardlink: fail closed
        if st.st_size != expected["size"]:
            raise Fail("FAIL", "rom_bad_size")
        if st.st_size > MAX_ROM_BYTES:
            raise Fail("FAIL", "rom_bad_size")
        chunks = []
        remaining = st.st_size
        while remaining > 0:
            piece = os.read(fd, min(65536, remaining))
            if not piece:
                break
            chunks.append(piece)
            remaining -= len(piece)
        data = b"".join(chunks)
        if len(data) != st.st_size:
            raise Fail("FAIL", "rom_changed_during_load")
        # Trailing-byte check: the fd must be at EOF.
        try:
            if os.read(fd, 1):
                raise Fail("FAIL", "rom_bad_size")
        except Fail:
            raise
        except OSError:
            raise Fail("FAIL", "rom_unreadable")
        file_id = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    # R4-1 regenerate-and-compare: structural check first, then byte-identity
    # against a fresh trusted rebuild. Both run BEFORE any hash/evidence/spawn.
    # R5-1: both are bounded by the remaining budget; expiry is TIMEOUT
    # overall_timeout, never rom_not_trusted.
    _raise_if_expired(deadline)
    try:
        _verify_trusted_structure(fixture_id, data, deadline=deadline)
    except Fail:
        raise
    except (subprocess.TimeoutExpired, TimeoutError) as error:
        raise Fail("TIMEOUT", "overall_timeout") from error
    _raise_if_expired(deadline)
    try:
        expected = _regenerate_trusted_bytes(fixture_id, deadline=deadline)
    except Fail:
        raise
    except (subprocess.TimeoutExpired, TimeoutError) as error:
        raise Fail("TIMEOUT", "overall_timeout") from error
    if not hmac.compare_digest(bytes(data), bytes(expected)):
        raise Fail("FAIL", "rom_not_trusted")
    return resolved, data, fixture_id, file_id


def _verify_trusted_structure(fixture_id, data, deadline=None):
    """Structural validation via the repo's own trusted generators (pure-python part).

    R4-1: smoke fixtures must satisfy tools/build.py:verify_fixture; the
    syscard3 DEV image must satisfy the verify_dev_rom_layout contract
    (repo override set, ld65-debug body checks off); the dev-boot-internal
    image pins the canonical 256 KiB shape. This is layout only -- byte
    authenticity comes from _regenerate_trusted_bytes + compare.
    Anything the generators reject (or an unknown name) is rom_not_trusted.
    R5-1: generator subprocesses (da65 via verify_image) run against the
    remaining budget; expiry surfaces as TIMEOUT overall_timeout.
    """
    _raise_if_expired(deadline)
    try:
        if fixture_id == "smoke-test-not-bios.pce":
            from build import verify_fixture
            verify_fixture(data)
        elif fixture_id == "dev-only-not-compatible-syscard3.pce":
            # Layout only (table/vectors/padding); byte authenticity comes
            # from the rebuild comparison. Mirrors verify_dev_rom_layout:
            # the repo's own override set with ld65-debug body checks off.
            from build_rom import overrides, verify_image
            verify_image(data, set(overrides()), None, False, deadline=deadline)
        elif fixture_id == "dev-only-not-compatible-dev-boot-internal.pce":
            # The internal-boot image legitimately repoints the reset vector,
            # so the bank0 layout check does not apply; pin the canonical
            # 256 KiB shape (8 KiB bank0 + FF padding) here and let the full
            # rebuild comparison below carry byte authenticity.
            from build_rom import BANK_BYTES, IMAGE_BYTES
            if (len(data) != IMAGE_BYTES
                    or data[BANK_BYTES:] != b"\xff" * (IMAGE_BYTES - BANK_BYTES)):
                raise ValueError("dev-boot-internal shape mismatch")
        else:
            raise Fail("FAIL", "rom_not_trusted")
    except Fail:
        raise
    except (subprocess.TimeoutExpired, TimeoutError) as error:
        raise Fail("TIMEOUT", "overall_timeout") from error
    except Exception as error:
        raise Fail("FAIL", "rom_not_trusted") from error


def _regenerate_trusted_bytes(fixture_id, deadline=None):
    """Rebuild the expected bytes from the repo's own trusted generators.

    R4-1: the rebuild runs in a private staging TemporaryDirectory and never
    reads the untrusted ROM, its directory, or any shipped manifest -- the
    expectation is a pure function of the trusted source tree. Any rebuild
    failure (including a missing/unpinned toolchain) fails closed with
    rom_not_trusted, never with trust. R5-1: the rebuild runs against the
    remaining session budget (deadline); expiry -- including any generator
    subprocess.TimeoutExpired -- is TIMEOUT overall_timeout, never
    rom_not_trusted, with no spawn/load/evidence. Test seam: tests stub this
    function so the suite stays hermetic without a toolchain.
    """
    _raise_if_expired(deadline)
    try:
        with tempfile.TemporaryDirectory(prefix="pce-trusted-regen-") as tmp:
            try:
                os.chmod(tmp, 0o700)
            except OSError:
                pass
            staging = Path(tmp)
            # Generator builds log to stdout; suppress so the only session
            # output stays the single STATUS line (same as build_rom does).
            with contextlib.redirect_stdout(io.StringIO()):
                if fixture_id == "smoke-test-not-bios.pce":
                    from build import build as build_smoke
                    out = staging / "smoke"
                    build_smoke(out, "debug", deadline=deadline)
                    _raise_if_expired(deadline)
                    return (out / fixture_id).read_bytes()
                if fixture_id == "dev-only-not-compatible-syscard3.pce":
                    from build_rom import build as build_syscard
                    out = staging / "syscard"
                    result = build_syscard(out, "debug", deadline=deadline).read_bytes()
                    _raise_if_expired(deadline)
                    return result
                if fixture_id == "dev-only-not-compatible-dev-boot-internal.pce":
                    from build_rom import build as build_syscard
                    from build_dev_boot_internal import build_dev_boot_internal
                    base_out = staging / "base"
                    syscard = build_syscard(base_out, "debug", deadline=deadline)
                    _raise_if_expired(deadline)
                    out = staging / "internal"
                    # R5-1: the dev-boot-internal build takes the session
                    # deadline; every ca65/ld65 child runs via
                    # build_rom._bounded_run against the remaining budget.
                    result = build_dev_boot_internal(syscard, out, "debug", deadline=deadline).read_bytes()
                    _raise_if_expired(deadline)
                    return result
    except Fail:
        raise
    except (subprocess.TimeoutExpired, TimeoutError) as error:
        raise Fail("TIMEOUT", "overall_timeout") from error
    except Exception as error:
        raise Fail("FAIL", "rom_not_trusted") from error
    raise Fail("FAIL", "rom_not_trusted")


def _stage_rom_for_load(rom_bytes, fixture_id, stage_dir):
    """Write authenticated bytes to a session-owned 0700 dir as a 0600 file.

    R4-2: the staged copy (never the original path) is what load_media
    receives, so a post-auth swap of the original cannot reach the child.
    The file is created O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW; a pre-planted
    path (file, symlink incl. dangling, fifo) fails without being followed.
    """
    if (fixture_id not in TRUSTED_FIXTURES or "/" in fixture_id
            or "\\" in fixture_id or fixture_id in (".", "..")):
        raise Fail("FAIL", "rom_not_trusted")
    stage = Path(stage_dir)
    try:
        if stage.is_symlink():
            raise Fail("FAIL", "output_symlink_rejected")
        if not stage.is_dir():
            raise Fail("FAIL", "rom_stage_failed")
        os.chmod(stage_dir, 0o700)
    except Fail:
        raise
    except OSError as error:
        raise Fail("FAIL", "rom_stage_failed") from error
    staged = stage / fixture_id
    if staged.is_symlink():
        raise Fail("FAIL", "output_symlink_rejected")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if nofollow == 0:
        raise Fail("FAIL", "output_unsupported")
    flags |= nofollow
    try:
        fd = os.open(staged, flags, 0o600)
    except FileExistsError as error:
        raise Fail("FAIL", "rom_stage_failed") from error
    except OSError as error:
        raise Fail("FAIL", "rom_stage_failed") from error
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            raise Fail("FAIL", "rom_stage_failed")
        view = memoryview(bytes(rom_bytes))
        while view:
            n = os.write(fd, view)
            if not n:
                raise Fail("FAIL", "rom_stage_failed")
            view = view[n:]
        try:
            os.fsync(fd)
        except OSError:
            pass
    except Fail:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    except OSError as error:
        try:
            os.close(fd)
        except OSError:
            pass
        raise Fail("FAIL", "rom_stage_failed") from error
    try:
        os.close(fd)
    except OSError as error:
        raise Fail("FAIL", "rom_stage_failed") from error
    return staged


def _recheck_rom_identity(resolved, file_id):
    """Re-stat the ROM path for the legacy direct-call swap gate.

    run_session no longer uses this: R4-2 stages the authenticated bytes and
    only the staged copy reaches load_media, so the original path is never
    reopened. Kept (and pinned by tests) for direct _authenticate_rom users.
    """
    try:
        st = os.stat(resolved)
    except OSError:
        raise Fail("FAIL", "rom_changed_during_load")
    if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) != file_id:
        raise Fail("FAIL", "rom_changed_during_load")


def _check_rom_allowed(rom, fixture_root, deadline=None):
    """Resolve + allowlist the ROM path BEFORE any read/hash/load_media.

    Kept for compatibility; authenticates via _authenticate_rom and returns the
    resolved absolute Path. See _authenticate_rom for the registry/fd semantics.
    """
    resolved, _data, _fixture_id, _file_id = _authenticate_rom(rom, fixture_root, deadline=deadline)
    return resolved


def _check_shot_dir(out_dir):
    """Validate the local-only screenshot directory (absolute, outside repo, no symlink)."""
    shot_dir = Path(out_dir).expanduser()
    if not shot_dir.is_absolute():
        raise Fail("FAIL", "output_dir_must_be_absolute")
    repo = _repo_root()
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
    repo = _repo_root()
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


def _check_leaf_name(name):
    """Reject empty/dot/dot-dot/separator/NUL leaf names (R4-4 traversal gate)."""
    if (not name or name in (".", "..") or "/" in name or "\\" in name
            or "\x00" in name):
        raise Fail("FAIL", "output_bad_name")


def _walk_ancestors_no_symlink(path):
    """lstat-walk a path and every lexical ancestor up to the filesystem root.

    R4-4: any symlink on the chain is output_symlink_rejected. Missing
    components are skipped (the writer's O_EXCL create or _ensure_shot_dir
    owns them); other lstat failures are output_parent_rejected.
    """
    cur = Path(path)
    while True:
        if cur.name == "..":
            raise Fail("FAIL", "output_bad_name")
        try:
            if cur.is_symlink():
                raise Fail("FAIL", "output_symlink_rejected")
        except Fail:
            raise
        except OSError as error:
            raise Fail("FAIL", "output_parent_rejected") from error
        parent = cur.parent
        if parent == cur:
            break
        cur = parent


def _pinned_parent_recheck(parent_fd, repo, inside_reason, expected=None):
    """Re-verify the pinned parent dir fd against the repo boundary (R4-4/R5-2).

    Reads the open fd via /proc/self/fd so a swapped path cannot launder a
    repo-inside parent past the pre-open checks. R5-2 fail-closed: an
    unverifiable boundary (no /proc, readlink error, deleted fd, lstat
    error) is FAIL output_parent_rejected, never a pass-through. When
    expected is given, the pinned target must equal the expected resolved
    path; any substitution (even to another outside-repo dir) is FAIL.
    This is a best-effort pin against opportunistic races, not an absolute
    claim against an active same-UID adversary (see module threat model).
    """
    try:
        pinned = os.readlink("/proc/self/fd/%d" % parent_fd)
    except OSError as error:
        raise Fail("FAIL", "output_parent_rejected") from error
    if pinned.endswith(" (deleted)"):
        raise Fail("FAIL", "output_parent_rejected")
    target = Path(pinned)
    try:
        target.relative_to(repo)
    except ValueError:
        pass
    else:
        raise Fail("FAIL", inside_reason)
    try:
        is_link = target.is_symlink()
    except OSError as error:
        raise Fail("FAIL", "output_parent_rejected") from error
    if is_link:
        raise Fail("FAIL", "output_symlink_rejected")
    if expected is not None:
        try:
            exp_resolved = Path(expected).resolve()
        except (OSError, ValueError) as error:
            raise Fail("FAIL", "output_parent_rejected") from error
        if target != exp_resolved:
            raise Fail("FAIL", "output_symlink_rejected")


def _ensure_shot_dir(shot_dir):
    """Create the shot dir safely via dir_fd traversal (R5-2).

    Every existing component must not be a symlink (lstat walk); the deepest
    existing ancestor is pinned via O_RDONLY|O_DIRECTORY|O_NOFOLLOW and
    verified against the repo boundary, then each missing level is created
    with relative mkdir(0700, dir_fd) + relative open under the verified
    parent fd -- never a full-path mkdir through unpinned parents. Modes are
    forced to 0700 (fchmod counters umask). The final leaf is re-checked: a
    symlink (planted or raced) is output_symlink_rejected, and a repo-inside
    resolution is output_dir_inside_repo. Best-effort pin, not an absolute
    same-UID claim (see module threat model).
    """
    checked = _check_shot_dir(shot_dir)
    try:
        repo = _repo_root().resolve()
    except (OSError, ValueError):
        raise Fail("FAIL", "output_dir_must_be_absolute")
    _walk_ancestors_no_symlink(checked)
    cur = checked
    missing_names: list[str] = []
    while not os.path.lexists(cur):
        missing_names.append(cur.name)
        parent = cur.parent
        if parent == cur:
            raise Fail("FAIL", "shot_dir_unwritable")
        cur = parent
    for comp in missing_names:
        _check_leaf_name(comp)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if nofollow == 0:
        raise Fail("FAIL", "output_unsupported")
    odir = getattr(os, "O_DIRECTORY", 0)
    try:
        base_fd = os.open(str(cur), os.O_RDONLY | odir | nofollow)
    except OSError as error:
        try:
            if Path(str(cur)).is_symlink():
                raise Fail("FAIL", "output_symlink_rejected") from error
        except Fail:
            raise
        except OSError:
            pass
        raise Fail("FAIL", "shot_dir_unwritable") from error
    try:
        try:
            pst = os.fstat(base_fd)
        except OSError as error:
            raise Fail("FAIL", "shot_dir_unwritable") from error
        if not stat.S_ISDIR(pst.st_mode):
            raise Fail("FAIL", "output_symlink_rejected")
        _pinned_parent_recheck(base_fd, repo, "output_dir_inside_repo", expected=cur)
        fd = base_fd
        base_fd = None  # ownership transferred to fd
        for comp in reversed(missing_names):
            try:
                os.mkdir(comp, 0o700, dir_fd=fd)
            except FileExistsError:
                pass  # raced with another creator: re-verify below
            except OSError as error:
                raise Fail("FAIL", "shot_dir_unwritable") from error
            try:
                child_fd = os.open(comp, os.O_RDONLY | odir | nofollow, dir_fd=fd)
            except OSError as error:
                raise Fail("FAIL", "output_symlink_rejected") from error
            try:
                cst = os.fstat(child_fd)
            except OSError as error:
                try:
                    os.close(child_fd)
                except OSError:
                    pass
                raise Fail("FAIL", "shot_dir_unwritable") from error
            if not stat.S_ISDIR(cst.st_mode):
                try:
                    os.close(child_fd)
                except OSError:
                    pass
                raise Fail("FAIL", "output_symlink_rejected")
            try:
                os.fchmod(child_fd, 0o700)
            except OSError as error:
                try:
                    os.close(child_fd)
                except OSError:
                    pass
                raise Fail("FAIL", "shot_dir_unwritable") from error
            try:
                _pinned_parent_recheck(child_fd, repo, "output_dir_inside_repo")
            except Fail:
                try:
                    os.close(child_fd)
                except OSError:
                    pass
                raise
            try:
                os.close(fd)
            except OSError:
                pass
            fd = child_fd
        try:
            if checked.is_symlink():
                raise Fail("FAIL", "output_symlink_rejected")
        except Fail:
            raise
        except OSError as error:
            raise Fail("FAIL", "shot_dir_unwritable") from error
        try:
            final = checked.resolve()
        except (OSError, ValueError) as error:
            raise Fail("FAIL", "shot_dir_unwritable") from error
        try:
            final.relative_to(repo)
        except ValueError:
            pass
        else:
            raise Fail("FAIL", "output_dir_inside_repo")
        try:
            os.close(fd)
        except OSError:
            pass
        return checked
    finally:
        if base_fd is not None:
            try:
                os.close(base_fd)
            except OSError:
                pass


def _write_evidence_exclusive(path, text):
    """Write evidence JSON exclusively: never truncate, never follow symlinks.

    Parent dir is pinned via dir_fd (O_RDONLY|O_DIRECTORY|O_NOFOLLOW); the file
    is created O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW mode 0600. A preexisting path
    (regular file, symlink incl. dangling, hardlink, fifo, dir) fails with
    evidence_exists_no_overwrite and is left untouched. Partial own-file
    failures are left in place and reported as FAIL (never success).
    """
    out = _check_evidence_output(path)
    _check_leaf_name(out.name)
    _walk_ancestors_no_symlink(out)
    try:
        repo = _repo_root().resolve()
    except (OSError, ValueError):
        raise Fail("FAIL", "output_must_be_absolute")
    parent = out.parent
    name = out.name
    if not name:
        raise Fail("FAIL", "output_must_be_absolute")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if nofollow == 0:
        raise Fail("FAIL", "output_unsupported")
    odir = getattr(os, "O_DIRECTORY", 0)
    try:
        parent_fd = os.open(str(parent), os.O_RDONLY | odir | nofollow)
    except OSError as error:
        raise Fail("FAIL", "evidence_parent_rejected") from error
    try:
        pst = os.fstat(parent_fd)
        if not stat.S_ISDIR(pst.st_mode):
            raise Fail("FAIL", "evidence_parent_rejected")
        _pinned_parent_recheck(parent_fd, repo, "output_inside_repo", expected=parent)
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow,
                         0o600, dir_fd=parent_fd)
        except FileExistsError as error:
            raise Fail("FAIL", "evidence_exists_no_overwrite") from error
        except OSError as error:
            raise Fail("FAIL", "evidence_create_failed") from error
        try:
            fst = os.fstat(fd)
            if not stat.S_ISREG(fst.st_mode):
                raise Fail("FAIL", "evidence_create_failed")
            raw = text.encode("utf-8")
            view = memoryview(raw)
            while view:
                n = os.write(fd, view)
                if not n:
                    raise Fail("FAIL", "evidence_write_failed")
                view = view[n:]
            try:
                os.fsync(fd)
            except OSError:
                pass
        except Fail:
            # Partial own-file: leave in place (we proved exclusive creation),
            # report FAIL.
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        except OSError as error:
            try:
                os.close(fd)
            except OSError:
                pass
            raise Fail("FAIL", "evidence_write_failed") from error
        try:
            os.close(fd)
        except OSError as error:
            raise Fail("FAIL", "evidence_write_failed") from error
    finally:
        try:
            os.close(parent_fd)
        except OSError:
            pass


def _write_shot_exclusive(path, data):
    """Write screenshot bytes without following symlinks and without overwriting.

    R4-4: binds to the verified parent dir fd (O_RDONLY|O_DIRECTORY|O_NOFOLLOW
    + pinned repo-inside recheck, same pattern as the evidence writer). The
    leaf name is validated; the parent chain is lstat-walked first so a
    symlinked parent is rejected before any create. The file is created
    O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW mode 0600 via dir_fd.
    """
    out = Path(path)
    if not out.is_absolute():
        raise Fail("FAIL", "shot_write_failed")
    _check_leaf_name(out.name)
    if not out.name.endswith(".png"):
        raise Fail("FAIL", "output_bad_name")
    try:
        repo = _repo_root().resolve()
    except (OSError, ValueError):
        raise Fail("FAIL", "shot_write_failed")
    parent = out.parent
    _walk_ancestors_no_symlink(parent)
    try:
        resolved = out.resolve()
    except (OSError, ValueError):
        raise Fail("FAIL", "shot_write_failed")
    try:
        resolved.relative_to(repo)
    except ValueError:
        pass
    else:
        raise Fail("FAIL", "output_dir_inside_repo")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if nofollow == 0:
        raise Fail("FAIL", "output_unsupported")
    odir = getattr(os, "O_DIRECTORY", 0)
    try:
        parent_fd = os.open(str(parent), os.O_RDONLY | odir | nofollow)
    except OSError as error:
        raise Fail("FAIL", "shot_write_failed") from error
    try:
        pst = os.fstat(parent_fd)
        if not stat.S_ISDIR(pst.st_mode):
            raise Fail("FAIL", "shot_write_failed")
        _pinned_parent_recheck(parent_fd, repo, "output_dir_inside_repo", expected=parent)
        try:
            fd = os.open(out.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow,
                         0o600, dir_fd=parent_fd)
        except FileExistsError as error:
            raise Fail("FAIL", "shot_output_symlink"
                         if Path(str(out)).is_symlink() else "shot_write_failed") from error
        except OSError as error:
            raise Fail("FAIL", "shot_write_failed") from error
        try:
            fst = os.fstat(fd)
            if not stat.S_ISREG(fst.st_mode):
                raise Fail("FAIL", "shot_write_failed")
            view = memoryview(bytes(data))
            while view:
                n = os.write(fd, view)
                if not n:
                    raise Fail("FAIL", "shot_write_failed")
                view = view[n:]
            try:
                os.fsync(fd)
            except OSError:
                pass
        except Fail:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        except OSError as error:
            try:
                os.close(fd)
            except OSError:
                pass
            raise Fail("FAIL", "shot_write_failed") from error
        try:
            os.close(fd)
        except OSError as error:
            raise Fail("FAIL", "shot_write_failed") from error
    finally:
        try:
            os.close(parent_fd)
        except OSError:
            pass


def _close_bounded(c, timeout=CLEANUP_TIMEOUT):
    """Stop/reap the owned child with kill-then-wait under a finite timeout (R5-1).

    Returns (gone, timed_out). Only the owned proc is ever touched; foreign
    PIDs are never signalled (acts solely on c.proc). The owned Client.close
    runs in a worker joined by timeout (kill-then-wait inside close); if the
    worker hangs, the owned proc is killed and waited on directly so no
    orphan is left. SIGKILL is uncatchable so a stalled child is still
    reaped.
    """
    box: dict = {}

    def _do():
        try:
            box["gone"] = c.close()
        except Exception:
            box["gone"] = False

    worker = threading.Thread(target=_do, daemon=True)
    worker.start()
    try:
        join_timeout = max(0.0, float(timeout))
    except (TypeError, ValueError):
        join_timeout = CLEANUP_TIMEOUT
    worker.join(join_timeout)
    if worker.is_alive():
        # close() hung: kill-then-wait directly on the owned proc (no orphan).
        try:
            proc = c.proc
        except (AttributeError, ValueError):
            return False, True
        try:
            try:
                proc.kill()
            except (OSError, ValueError, AttributeError):
                pass
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                return False, True
            except (OSError, ValueError):
                pass
        finally:
            try:
                for stream in ("stdin", "stdout"):
                    try:
                        getattr(proc, stream).close()
                    except (OSError, ValueError, AttributeError):
                        pass
            except (AttributeError, ValueError):
                pass
        try:
            gone = proc.poll() is not None
        except (OSError, ValueError):
            gone = True
        return bool(gone), True
    gone = bool(box.get("gone"))
    return gone, False


def run_session(binary, rom, schedule=None, per_step=5.0, overall=60.0,
                out_dir=None, slot_dir=None, owner="screenshot-gate", cycles=("cold", "warm"),
                fixture_root=None, _slots=None):
    """Returns (status, reason, evidence). The binary runs in a private --portable profile.

    R5-1: the overall deadline is established at session start (immediately
    after timeout validation), before any authentication/regeneration. All
    downstream budgets -- _authenticate_rom, _regenerate_trusted_bytes,
    every generator subprocess, and every RPC via budget() -- draw from the
    same remaining budget; expiry is TIMEOUT overall_timeout (never
    rom_not_trusted) with zero spawn/load/evidence and no slot leak.
    R3-2: the slot allocator is mandatory. slot_dir=None fails closed with
    BLOCKED slot_required and zero spawns (production main() always passes the
    shared DEFAULT_SLOT_DIR). The slot is acquired before any child spawn;
    pool-full is BLOCKED slot_unavailable with zero spawns. _slots is an
    explicitly test-only allocator seam (never a CLI flag / env var).
    """
    allocator = _slots if _slots is not None else slots
    binary = Path(binary)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return "BLOCKED", "geargrafx_standalone_missing", {}
    try:
        per_step, overall = _validate_timeouts(per_step, overall)
    except Fail as f:
        return f.status, f.reason, {}
    # R5-1: overall deadline at session start -- before auth/regen/spawn.
    deadline = time.monotonic() + overall

    def check_overall():
        if time.monotonic() >= deadline:
            raise Fail("TIMEOUT", "overall_timeout")

    def budget():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise Fail("TIMEOUT", "overall_timeout")
        return min(per_step, remaining)

    steps = [dict(s) for s in DEFAULT_SCHEDULE] if schedule is None else list(schedule)
    if (not steps or len(steps) > MAX_SCHEDULE_STEPS
            or any(not isinstance(s, dict) for s in steps)):
        return "FAIL", "invalid_schedule", {}
    try:
        cycles = list(cycles)
    except TypeError:
        return "FAIL", "invalid_cycles", {}
    if not cycles:
        return "FAIL", "invalid_cycles", {}
    shot_dir = None
    if out_dir is not None:
        try:
            shot_dir = _check_shot_dir(out_dir)
        except Fail as f:
            return f.status, f.reason, {}
    try:
        _allowed_rom, rom_bytes, fixture_id, _rom_file_id = _authenticate_rom(
            rom, fixture_root, deadline=deadline)
    except Fail as f:
        return f.status, f.reason, {}
    evidence = {"rom_sha256": hashlib.sha256(rom_bytes).hexdigest(),
                "fixture_id": fixture_id, "rom_bytes": len(rom_bytes),
                "schedule": steps, "cycles": list(cycles), "screenshots": [],
                "cleanup_timeout": False, "staged_load": True}

    if slot_dir is None:
        return "BLOCKED", "slot_required", {}  # R3-2: mandatory allocator
    held = None
    if True:
        try:
            held = allocator.acquire(slot_dir, owner)
        except slots.SlotError:
            return "BLOCKED", "slot_unavailable", {}
        except (OSError, ValueError):
            return "FAIL", "slot_error", {}
    status, reason = "FAIL", "protocol_error"
    gone = True  # no child yet; only an owned child ever affects the slot
    child_pid = None
    timed_out = False
    try:
        with tempfile.TemporaryDirectory(prefix="pce-rom-stage-") as rom_stage:
            # R4-2: the child only ever sees the staged copy. The original path
            # is never reopened after authentication (no TOCTOU recheck needed).
            try:
                staged_rom = _stage_rom_for_load(rom_bytes, fixture_id, rom_stage)
            except Fail as f:
                return f.status, f.reason, evidence
            if shot_dir is not None:
                try:
                    shot_dir = _ensure_shot_dir(shot_dir)
                except Fail as f:
                    return f.status, f.reason, evidence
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
                    c.call("load_media", {"file_path": str(staged_rom)}, timeout=budget())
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
                    allocator.release(slot_dir, held["slot"], owner)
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
    p.add_argument("--slot-dir", default=str(DEFAULT_SLOT_DIR),
                   help="shared slot allocator state dir (shared across worktrees; "
                   "must satisfy geargrafx_slots ownership rules)")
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
        # R3-4: exclusive create only -- never truncate, never follow symlinks.
        try:
            _write_evidence_exclusive(a.output, json.dumps(out, indent=2) + "\n")
        except Fail as f:
            print(f"{status}: {reason} ({f.reason})")
            return 1
        except (OSError, ValueError):
            print(f"{status}: {reason} (evidence_write_failed)")
            return 1
    print(f"{status}: {reason}")
    return {"PASS": 0, "BLOCKED": 3}.get(status, 1)


if __name__ == "__main__":
    sys.exit(main())
