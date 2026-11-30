"""SYNTHETIC tests of tools/mcp_screenshot.py with a fake MCP stdio server.
Nothing here runs Geargrafx; a PASS here is NOT real-core evidence.
All fixtures are tmpdir dummies (+ symlinks); no ./rom/ or genuine media is touched."""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import zlib
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import mcp_screenshot as s  # noqa: E402
import geargrafx_slots as slots  # noqa: E402

POSIX_FAKE = unittest.skipIf(os.name == "nt", "fake MCP server is a POSIX shebang script; run on Linux/WSL")

TINY_PNG_B64 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
                "hKmMIQAAAABJRU5ErkJggg==")
TINY_PNG = base64.b64decode(TINY_PNG_B64)

REGISTRY_ROM_NAME = "smoke-test-not-bios.pce"  # tools/build.py synthetic output name


def make_png(width, height):
    """Minimal structurally valid PNG (IHDR + one IDAT + IEND), stdlib only."""
    assert 0 < width <= 8192 and 0 < height <= 8192
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr = struct.pack(">I", 13) + b"IHDR" + ihdr_data
    ihdr += struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    row = b"\x00" + b"\x00" * (width * 3)
    idat_data = zlib.compress(row * height)
    idat = struct.pack(">I", len(idat_data)) + b"IDAT" + idat_data
    idat += struct.pack(">I", zlib.crc32(b"IDAT" + idat_data) & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + ihdr + idat + iend


def _chunk(ctype, data):
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(
        ">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)


def _ihdr_data(width=1, height=1, bit_depth=8, color_type=2, comp=0, filt=0, inter=0):
    return struct.pack(">IIBBBBB", width, height, bit_depth, color_type, comp, filt, inter)


def make_red_no_idat():
    sig = b"\x89PNG\r\n\x1a\n"
    return sig + _chunk(b"IHDR", _ihdr_data()) + _chunk(b"IEND", b"")


def make_red_bad_idat():
    sig = b"\x89PNG\r\n\x1a\n"
    bad = b"\x78\x9c\xff\xff\x00_corrupt!"
    return sig + _chunk(b"IHDR", _ihdr_data()) + _chunk(b"IDAT", bad) + _chunk(b"IEND", b"")


def make_red_short_idat():
    sig = b"\x89PNG\r\n\x1a\n"
    short = zlib.compress(b"\x00")  # decompresses but wrong scanline size
    return sig + _chunk(b"IHDR", _ihdr_data()) + _chunk(b"IDAT", short) + _chunk(b"IEND", b"")


def make_red_interlaced():
    sig = b"\x89PNG\r\n\x1a\n"
    row = b"\x00" + b"\x00" * 3
    return (sig + _chunk(b"IHDR", _ihdr_data(inter=1)) + _chunk(b"IDAT", zlib.compress(row))
            + _chunk(b"IEND", b""))


def make_red_ancillary_after_idat():
    sig = b"\x89PNG\r\n\x1a\n"
    row = b"\x00" + b"\x00" * 3
    return (sig + _chunk(b"IHDR", _ihdr_data()) + _chunk(b"IDAT", zlib.compress(row))
            + _chunk(b"tEXt", b"hi") + _chunk(b"IEND", b""))


def make_multi_idat():
    sig = b"\x89PNG\r\n\x1a\n"
    row = b"\x00" + b"\x00" * 3
    blob = zlib.compress(row)
    half = len(blob) // 2
    return (sig + _chunk(b"IHDR", _ihdr_data()) + _chunk(b"IDAT", blob[:half])
            + _chunk(b"IDAT", blob[half:]) + _chunk(b"IEND", b""))


RED_NO_IDAT = make_red_no_idat()
RED_NO_IDAT_B64 = base64.b64encode(RED_NO_IDAT).decode()
RED_BAD_IDAT = make_red_bad_idat()
RED_BAD_IDAT_B64 = base64.b64encode(RED_BAD_IDAT).decode()
RED_SHORT_IDAT = make_red_short_idat()
RED_SHORT_IDAT_B64 = base64.b64encode(RED_SHORT_IDAT).decode()
RED_INTERLACED = make_red_interlaced()
RED_INTERLACED_B64 = base64.b64encode(RED_INTERLACED).decode()
RED_ANCILLARY = make_red_ancillary_after_idat()
RED_ANCILLARY_B64 = base64.b64encode(RED_ANCILLARY).decode()
MULTI_IDAT = make_multi_idat()

LARGE_PNG = make_png(32, 32)
LARGE_PNG_B64 = base64.b64encode(LARGE_PNG).decode()
TRUNCATED_B64 = base64.b64encode(TINY_PNG[:20]).decode()
NON_IMAGE_B64 = base64.b64encode(b"abc").decode()
BAD_CRC_RAW = bytearray(TINY_PNG)
BAD_CRC_RAW[40] ^= 0xFF
BAD_CRC_B64 = base64.b64encode(bytes(BAD_CRC_RAW)).decode()

FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import base64, json, os, struct, sys, time, zlib
    mode = os.environ.get("FAKE_MODE", "good")
    if os.environ.get("FAKE_PIDFILE"): open(os.environ["FAKE_PIDFILE"], "w").write(str(os.getpid()))
    SCHEMAS = {
        "load_media": {"type": "object", "properties": {"file_path": {}}},
        "debug_pause": {"type": "object", "properties": {}},
        "debug_reset": {"type": "object", "properties": {}},
        "debug_continue": {"type": "object", "properties": {}},
        "get_screenshot": {"type": "object", "properties": {}},
        "controller_button": {"type": "object", "properties": {"button": {}, "action": {}}},
    }
    names = list(SCHEMAS)
    if mode == "missing_tool": names.remove("get_screenshot")
    if mode == "schema": SCHEMAS["controller_button"] = {"type": "object", "properties": {}}
    PNG = "%s"
    LARGE = "%s"
    TRUNC = "%s"
    NONIMG = "%s"
    BADCRC = "%s"
    NOIDAT = "%s"
    BADIDAT = "%s"
    SHORTIDAT = "%s"
    INTERLACED = "%s"
    def chunk(ctype, data):
        import struct as _st, zlib as _z
        return _st.pack(">I", len(data)) + ctype + data + _st.pack(">I", _z.crc32(ctype + data) & 0xFFFFFFFF)
    def big_png():
        w, h = 32, 32
        ihdr_data = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        ihdr = struct.pack(">I", 13) + b"IHDR" + ihdr_data
        ihdr += struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
        row = b"\\x00" + b"\\x00" * (w * 3)
        idat_data = zlib.compress(row * h)
        idat = struct.pack(">I", len(idat_data)) + b"IDAT" + idat_data
        idat += struct.pack(">I", zlib.crc32(b"IDAT" + idat_data) & 0xFFFFFFFF)
        iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
        return base64.b64encode(b"\\x89PNG\\r\\n\\x1a\\n" + ihdr + idat + iend).decode()
    def txt(o): return {"content": [{"type": "text", "text": json.dumps(o)}]}
    def shot():
        if mode == "bad_image": return txt({"data": "!!!not-base64!!!"})
        if mode == "empty_image": return txt({"data": ""})
        if mode == "no_field": return txt({"note": "no image here"})
        if mode == "non_image": return txt({"data": NONIMG})
        if mode == "truncated": return txt({"data": TRUNC})
        if mode == "bad_crc": return txt({"data": BADCRC})
        if mode == "no_idat": return txt({"image": NOIDAT})
        if mode == "bad_idat_payload": return txt({"image": BADIDAT})
        if mode == "short_idat": return txt({"image": SHORTIDAT})
        if mode == "interlaced": return txt({"image": INTERLACED})
        if mode == "bad_data_url": return txt({"screenshot": "data:image/png;base64," + NONIMG})
        if mode == "int_garbage": return txt({"bytes": [137, 80, 78, 71]})
        if mode == "large_png": return txt({"image": big_png()})
        if mode == "big_image":
            return txt({"data": base64.b64encode(b"\\x00" * ((4 << 20) + 16)).decode()})
        if mode == "data_url": return txt({"screenshot": "data:image/png;base64," + PNG})
        if mode == "int_list": return txt({"bytes": list(base64.b64decode(PNG))})
        return txt({"image": PNG})
    for line in sys.stdin:
        r = json.loads(line)
        if "id" not in r: continue
        m, p = r["method"], r.get("params", {})
        if mode == "hang" and m == "tools/list": time.sleep(60)
        if mode == "slow": time.sleep(0.4)
        if mode == "slow_shot" and m == "tools/call" and p.get("name") == "get_screenshot": time.sleep(2.0)
        if mode == "oversize" and m == "tools/list":
            sys.stdout.write("x" * ((8 << 20) + 1024)); sys.stdout.flush(); time.sleep(60)
        if mode == "flood" and m == "tools/list":
            blob = json.dumps({"jsonrpc": "2.0", "id": 9999, "result": {}}) + "\\n"
            sys.stdout.write(blob * 400000); sys.stdout.flush(); time.sleep(60)
        if mode == "die" and m == "tools/call" and p.get("name") == "get_screenshot": os._exit(0)
        if mode == "die1" and m == "tools/call" and p.get("name") == "get_screenshot": os._exit(1)
        if mode == "bad_result" and m == "tools/list":
            print(json.dumps({"jsonrpc": "2.0", "id": r["id"], "result": [1]}), flush=True); continue
        if mode == "bad_tools" and m == "tools/list":
            print(json.dumps({"jsonrpc": "2.0", "id": r["id"], "result": {"tools": [5]}}), flush=True); continue
        if mode == "bad_call_result" and m == "tools/call":
            print(json.dumps({"jsonrpc": "2.0", "id": r["id"], "result": [1]}), flush=True); continue
        if mode == "rpc_error" and m == "tools/call" and p.get("name") == "get_screenshot":
            print(json.dumps({"jsonrpc": "2.0", "id": r["id"],
                              "error": {"code": -32602, "message": "bad args"}}), flush=True); continue
        if mode == "noise": print("garbage {", flush=True); print(json.dumps({"id": 999, "result": {}}), flush=True)
        if m == "initialize": res = {"capabilities": {}}
        elif m == "tools/list": res = {"tools": [{"name": n, "inputSchema": SCHEMAS[n]} for n in names]}
        else:
            n = p["name"]
            res = txt({})
            if n == "load_media" and mode == "invalid_image": res = {"isError": True, "content": []}
            if n == "controller_button" and mode == "invalid_args" and p["arguments"].get("button") == "bogus":
                res = {"isError": True, "content": []}
            if n == "get_screenshot": res = shot()
        print(json.dumps({"jsonrpc": "2.0", "id": r["id"], "result": res}), flush=True)
''' % (TINY_PNG_B64, LARGE_PNG_B64, TRUNCATED_B64, NON_IMAGE_B64, BAD_CRC_B64,
       RED_NO_IDAT_B64, RED_BAD_IDAT_B64, RED_SHORT_IDAT_B64, RED_INTERLACED_B64))


class McpScreenshot(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.bin = self.dir / "fake"
        self.bin.write_text(FAKE)
        self.bin.chmod(self.bin.stat().st_mode | stat.S_IXUSR)
        self.rom = self.dir / REGISTRY_ROM_NAME
        self.rom.write_bytes(b"\0" * 8192)
        self.slots = self.dir / "slots"

    def run_mode(self, mode, **kw):
        os.environ["FAKE_MODE"] = mode
        self.addCleanup(os.environ.pop, "FAKE_MODE", None)
        kw.setdefault("fixture_root", str(self.dir))
        kw.setdefault("slot_dir", str(self.slots))
        return s.run_session(self.bin, self.rom, **kw)

    @POSIX_FAKE
    def test_good_cold_and_warm_synthetic(self):
        status, reason, ev = self.run_mode("good", per_step=3)
        self.assertEqual((status, reason), ("PASS", "ok"))
        self.assertEqual(ev["cycles"], ["cold", "warm"])
        self.assertEqual(len(ev["screenshots"]), 4)  # 2 schedule steps x cold/warm
        self.assertTrue(all(e["bytes"] > 0 for e in ev["screenshots"]))
        self.assertTrue(ev["process_terminated"])
        self.assertFalse(ev.get("cleanup_timeout", False))
        self.assertNotIn("file", ev["screenshots"][0])  # discarded unless a shot dir is given
        self.assertEqual(ev["fixture_id"], REGISTRY_ROM_NAME)

    @POSIX_FAKE
    def test_alternate_image_encodings_accepted(self):
        for mode in ("data_url", "int_list", "large_png"):
            with self.subTest(mode):
                self.assertEqual(self.run_mode(mode)[:2], ("PASS", "ok"))

    @POSIX_FAKE
    def test_shots_saved_locally_only(self):
        shots = self.dir / "shots"
        status, reason, ev = self.run_mode("good", out_dir=str(shots))
        self.assertEqual((status, reason), ("PASS", "ok"))
        files = sorted(shots.glob("screenshot-*.png"))
        self.assertEqual(len(files), 4)
        self.assertTrue(files[0].read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual([e["file"] for e in ev["screenshots"]],
                         [f.name for f in sorted(shots.glob("screenshot-*"))])

    @POSIX_FAKE
    def test_shot_dir_inside_repo_or_relative_rejected(self):
        repo_shots = Path(s.__file__).resolve().parents[1] / "tmp-shots-should-not-exist"
        self.assertEqual(self.run_mode("good", out_dir=str(repo_shots))[:2],
                         ("FAIL", "output_dir_inside_repo"))
        self.assertFalse(repo_shots.exists())
        self.assertEqual(self.run_mode("good", out_dir="relative/shots")[:2],
                         ("FAIL", "output_dir_must_be_absolute"))

    def test_missing_binary_is_blocked_not_pass(self):
        self.assertEqual(s.run_session(self.dir / "nope", self.rom,
                                       fixture_root=str(self.dir),
                                       slot_dir=str(self.slots))[:2],
                         ("BLOCKED", "geargrafx_standalone_missing"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(s.main(["--binary", str(self.dir / "nope"),
                                     "--rom", str(self.rom),
                                     "--fixture-root", str(self.dir),
                                     "--slot-dir", str(self.slots)]), 3)
        self.assertEqual(out.getvalue(), "BLOCKED: geargrafx_standalone_missing\n")

    @POSIX_FAKE
    def test_required_tool_absent_and_schema_mismatch_fail(self):
        self.assertEqual(self.run_mode("missing_tool")[:2], ("FAIL", "missing_tools:get_screenshot"))
        self.assertEqual(self.run_mode("schema")[:2], ("FAIL", "schema_mismatch:controller_button"))

    @POSIX_FAKE
    def test_invalid_button_args_rejected(self):
        bad = [{"button": "bogus", "action": "press"}]
        self.assertEqual(self.run_mode("invalid_args", schedule=bad)[:2],
                         ("FAIL", "controller_button_error"))

    @POSIX_FAKE
    def test_invalid_image_rejected(self):
        for mode, why in (("bad_image", "invalid_screenshot"), ("empty_image", "invalid_screenshot"),
                          ("no_field", "invalid_screenshot"), ("non_image", "invalid_screenshot"),
                          ("truncated", "invalid_screenshot"), ("bad_crc", "invalid_screenshot"),
                          ("no_idat", "invalid_screenshot"),
                          ("bad_idat_payload", "invalid_screenshot"),
                          ("short_idat", "invalid_screenshot"),
                          ("interlaced", "invalid_screenshot"),
                          ("bad_data_url", "invalid_screenshot"),
                          ("int_garbage", "invalid_screenshot")):
            with self.subTest(mode):
                self.assertEqual(self.run_mode(mode)[:2], ("FAIL", why))

    def test_parse_image_validates_png_structure(self):
        # 1x1 fixture PNG and a larger generated PNG are accepted ...
        self.assertTrue(s.parse_image({"image": TINY_PNG_B64}).startswith(b"\x89PNG"))
        large_b64 = base64.b64encode(LARGE_PNG).decode()
        self.assertTrue(s.parse_image({"image": large_b64}).startswith(b"\x89PNG"))
        self.assertEqual(s.parse_image({"bytes": list(TINY_PNG)}), TINY_PNG)
        self.assertTrue(s.parse_image({"image": base64.b64encode(MULTI_IDAT).decode()}))
        # ... while RED-A (no IDAT), RED-B (corrupt zlib, good CRC), short IDAT,
        # interlaced, ancillary-after-IDAT, non-images, truncated headers, bad
        # CRCs, and int-list garbage are not.
        self.assertIsNone(s.parse_image({"image": RED_NO_IDAT_B64}))
        self.assertFalse(s._is_valid_png(RED_NO_IDAT))
        self.assertIsNone(s.parse_image({"image": RED_BAD_IDAT_B64}))
        self.assertFalse(s._is_valid_png(RED_BAD_IDAT))
        self.assertIsNone(s.parse_image({"image": RED_SHORT_IDAT_B64}))
        self.assertFalse(s._is_valid_png(RED_SHORT_IDAT))
        self.assertIsNone(s.parse_image({"image": RED_INTERLACED_B64}))
        self.assertFalse(s._is_valid_png(RED_INTERLACED))
        self.assertIsNone(s.parse_image({"image": RED_ANCILLARY_B64}))
        self.assertFalse(s._is_valid_png(RED_ANCILLARY))
        self.assertIsNone(s.parse_image({"data": NON_IMAGE_B64}))
        self.assertIsNone(s.parse_image({"data": TRUNCATED_B64}))
        self.assertIsNone(s.parse_image({"data": BAD_CRC_B64}))
        self.assertIsNone(s.parse_image({"bytes": [137, 80, 78, 71]}))
        self.assertIsNone(s.parse_image({"bytes": [1, 999]}))
        absurd = bytearray(TINY_PNG)
        absurd[16:20] = struct.pack(">I", 9000)  # absurd IHDR width
        # CRC recomputed so only the dimension bound rejects it
        ihdr_crc = zlib.crc32(b"IHDR" + bytes(absurd[16:29])) & 0xFFFFFFFF
        absurd[29:33] = struct.pack(">I", ihdr_crc)
        self.assertIsNone(s.parse_image({"image": base64.b64encode(bytes(absurd)).decode()}))
        self.assertIsNone(s.parse_image({}))
        self.assertIsNone(s.parse_image({"data": "!!!"}))
        self.assertIsNone(s.parse_image({"data": ""}))
        self.assertIsNone(s.parse_image({"screenshot": "data:image/png;base64"}))

    @POSIX_FAKE
    def test_oversize_image_rejected_bounded(self):
        pidfile = self.dir / "pid"
        os.environ["FAKE_PIDFILE"] = str(pidfile)
        self.addCleanup(os.environ.pop, "FAKE_PIDFILE", None)
        status, reason, ev = self.run_mode("big_image", per_step=10)
        self.assertEqual((status, reason), ("FAIL", "screenshot_too_large"))
        self.assertTrue(ev["process_terminated"])
        self.assertNotAlive(int(pidfile.read_text()))

    @POSIX_FAKE
    def test_rpc_error_and_malformed_call_result_fail(self):
        self.assertEqual(self.run_mode("rpc_error")[:2], ("FAIL", "tools/call_rpc_error"))
        self.assertEqual(self.run_mode("bad_call_result")[:2], ("FAIL", "tools/call_malformed_result"))

    @POSIX_FAKE
    def test_malformed_tools_list_fails_cleanly(self):
        self.assertEqual(self.run_mode("bad_result")[:2], ("FAIL", "tools/list_malformed_result"))
        self.assertEqual(self.run_mode("bad_tools")[:2], ("FAIL", "malformed_tools_list"))

    @POSIX_FAKE
    def test_oversize_line_and_flood_are_bounded(self):
        status, reason, ev = self.run_mode("oversize", per_step=10)
        self.assertEqual((status, reason), ("FAIL", "oversized_response"))
        self.assertTrue(ev["process_terminated"])
        status, reason, ev = self.run_mode("flood", per_step=10)
        self.assertEqual((status, reason), ("FAIL", "response_overflow"))
        self.assertTrue(ev["process_terminated"])

    @POSIX_FAKE
    def test_per_request_timeout_kills_and_reaps(self):
        pidfile = self.dir / "pid"
        os.environ["FAKE_PIDFILE"] = str(pidfile)
        self.addCleanup(os.environ.pop, "FAKE_PIDFILE", None)
        status, reason, ev = self.run_mode("hang", per_step=0.3)
        self.assertEqual((status, reason), ("TIMEOUT", "tools/list_timeout"))
        self.assertTrue(ev["process_terminated"])
        self.assertFalse(ev.get("cleanup_timeout", False))
        self.assertNotAlive(int(pidfile.read_text()))

    @POSIX_FAKE
    def test_overall_deadline_fails_even_when_requests_progress(self):
        status, reason, ev = self.run_mode("slow", per_step=5, overall=0.5)
        self.assertEqual(status, "TIMEOUT")  # overall_timeout or a budgeted per-RPC timeout
        self.assertTrue(reason.endswith("_timeout"))
        self.assertTrue(ev["process_terminated"])

    @POSIX_FAKE
    def test_initialize_expiry_is_overall_timeout(self):
        status, reason, ev = self.run_mode("good", per_step=5, overall=1e-9)
        self.assertEqual((status, reason), ("TIMEOUT", "overall_timeout"))

    @POSIX_FAKE
    def test_final_screenshot_crossing_deadline_is_not_pass(self):
        status, reason, ev = self.run_mode("slow_shot", per_step=5, overall=1)
        self.assertEqual(status, "TIMEOUT")  # overall_timeout or a budgeted tools/call timeout
        self.assertTrue(reason.endswith("_timeout"))
        self.assertNotEqual((status, reason), ("PASS", "ok"))

    def test_invalid_timeouts_rejected(self):
        import math
        for ps, ov in ((float("nan"), 60.0), (5.0, float("nan")), (float("inf"), 60.0),
                       (5.0, float("inf")), (0.0, 60.0), (5.0, 0.0),
                       (-1.0, 60.0), (5.0, -2.0)):
            with self.subTest(per_step=ps, overall=ov):
                self.assertEqual(s.run_session(self.bin, self.rom, per_step=ps, overall=ov,
                                               fixture_root=str(self.dir),
                                               slot_dir=str(self.slots))[:2],
                                 ("FAIL", "invalid_timeout"))

    @POSIX_FAKE
    def test_unexpected_eof_vs_child_exit_failure(self):
        self.assertEqual(self.run_mode("die", per_step=3)[:2], ("FAIL", "process_exited"))
        self.assertEqual(self.run_mode("die1", per_step=3)[:2], ("FAIL", "child_exit_failure"))

    # R3-2: mandatory slot allocator.
    def test_no_slot_is_blocked_with_zero_spawns(self):
        with mock.patch.object(s.base, "Client", side_effect=AssertionError("must not spawn")):
            status, reason, ev = s.run_session(self.bin, self.rom, slot_dir=None,
                                               fixture_root=str(self.dir))
        self.assertEqual((status, reason), ("BLOCKED", "slot_required"))
        self.assertEqual(ev, {})

    @POSIX_FAKE
    def test_slot_acquired_and_released(self):
        state = self.dir / "slots2"
        status, reason, ev = self.run_mode("good", slot_dir=str(state), owner="w1")
        self.assertEqual((status, reason), ("PASS", "ok"))
        self.assertTrue(ev.get("slot_released"))
        self.assertNotIn("slot_quarantined", ev)
        self.assertEqual(list(state.glob("slot-*.lock")), [])
        held = slots.acquire(str(state), "w2")  # releasable again: the run released it
        slots.release(str(state), held["slot"], "w2")

    @POSIX_FAKE
    def test_slot_unavailable_is_blocked(self):
        state = self.dir / "slots"
        state.mkdir()
        held = [slots.acquire(str(state), f"other{i}") for i in range(slots.MAX_SLOTS)]
        self.addCleanup(lambda: [slots.release(str(state), h["slot"], h["owner"]) for h in held])
        self.assertEqual(self.run_mode("good", slot_dir=str(state), owner="w1")[:2],
                         ("BLOCKED", "slot_unavailable"))

    @POSIX_FAKE
    def test_pool_full_spawns_nothing(self):
        state = self.dir / "full"
        state.mkdir()
        held = [slots.acquire(str(state), f"o{i}") for i in range(slots.MAX_SLOTS)]
        self.addCleanup(lambda: [slots.release(str(state), h["slot"], h["owner"]) for h in held])
        with mock.patch.object(s.base, "Client", side_effect=AssertionError("must not spawn")):
            status, reason, ev = s.run_session(self.bin, self.rom, slot_dir=str(state),
                                               owner="w1", fixture_root=str(self.dir))
        self.assertEqual((status, reason), ("BLOCKED", "slot_unavailable"))
        self.assertEqual(ev, {})
        self.assertEqual(len(list(state.glob("slot-*.lock"))), slots.MAX_SLOTS)

    @POSIX_FAKE
    def test_pool_full_cli_is_blocked_exit_3(self):
        state = self.dir / "fullcli"
        state.mkdir()
        held = [slots.acquire(str(state), f"o{i}") for i in range(slots.MAX_SLOTS)]
        self.addCleanup(lambda: [slots.release(str(state), h["slot"], h["owner"]) for h in held])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = s.main(["--binary", str(self.bin), "--rom", str(self.rom),
                         "--fixture-root", str(self.dir), "--slot-dir", str(state)])
        self.assertEqual(rc, 3)
        self.assertEqual(out.getvalue(), "BLOCKED: slot_unavailable\n")

    @POSIX_FAKE
    def test_multi_worktree_sharing(self):
        state = self.dir / "shared"
        first = slots.acquire(str(state), "worktree-a")
        self.addCleanup(lambda: slots.release(str(state), first["slot"], "worktree-a")
                        if Path(first["lock"]).exists() else None)
        second = None
        try:
            second = slots.acquire(str(state), "worktree-b")
        except slots.SlotError:
            second = None
        # With MAX_SLOTS=2 the second acquire succeeds; fill the pool then prove
        # a third contender (another worktree) is BLOCKED with zero spawns.
        extra = []
        if second is not None:
            extra.append(second)
            with mock.patch.object(s.base, "Client",
                                   side_effect=AssertionError("must not spawn")):
                status, reason, _ = s.run_session(
                    self.bin, self.rom, slot_dir=str(state), owner="worktree-c",
                    fixture_root=str(self.dir))
            self.assertEqual((status, reason), ("BLOCKED", "slot_unavailable"))
            slots.release(str(state), second["slot"], "worktree-b")
            extra.clear()
        else:
            with mock.patch.object(s.base, "Client",
                                   side_effect=AssertionError("must not spawn")):
                status, reason, _ = s.run_session(
                    self.bin, self.rom, slot_dir=str(state), owner="worktree-b",
                    fixture_root=str(self.dir))
            self.assertEqual((status, reason), ("BLOCKED", "slot_unavailable"))

    def test_no_cli_bypass_flags(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as ctx:
                s.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        help_text = out.getvalue()
        for flag in ("--no-slot", "--no-limit", "--unbounded", "--fake-slots",
                     "--slot-module", "no_slot", "fake_slot"):
            self.assertNotIn(flag, help_text)
        src = Path(s.__file__).read_text()
        self.assertNotIn("O_TRUNC", src)
        for flag in ("--no-slot", "--no-limit", "--unbounded", "--fake-slots"):
            self.assertNotIn(flag, src)

    def test_slots_seam_is_test_only(self):
        import inspect
        params = inspect.signature(s.run_session).parameters
        self.assertIn("_slots", params)  # opt-in code parameter only
        src = Path(s.__file__).read_text()
        self.assertNotIn("--slot-module", src)
        self.assertNotIn("--fake-slots", src)

    @POSIX_FAKE
    def test_unconfirmed_exit_quarantines_slot(self):
        state = self.dir / "slots"
        with mock.patch.object(s.base.Client, "close", return_value=False):
            status, reason, ev = self.run_mode("good", slot_dir=str(state), owner="qw")
        self.assertEqual((status, reason), ("FAIL", "process_not_terminated"))
        self.assertTrue(ev.get("slot_quarantined"))
        self.assertFalse(ev.get("slot_released", True))
        self.assertEqual(ev.get("slot_owner"), "qw")
        self.assertTrue(ev.get("slot_path"))
        # Lock file is left in place for recovery; the pool slot is NOT released.
        self.assertTrue(Path(ev["slot_path"]).exists())
        self.assertEqual(len(list(state.glob("slot-*.lock"))), 1)

    @POSIX_FAKE
    def test_spawn_failure_after_acquire_releases_slot(self):
        state = self.dir / "slots"
        bad = self.dir / "bad"
        bad.write_text("not an executable format")
        bad.chmod(0o755)
        status, reason, ev = s.run_session(bad, self.rom, slot_dir=str(state), owner="w9",
                                           fixture_root=str(self.dir))
        self.assertEqual((status, reason), ("FAIL", "protocol_error"))
        self.assertTrue(ev.get("slot_released"))
        self.assertNotIn("slot_quarantined", ev)
        self.assertEqual(list(state.glob("slot-*.lock")), [])

    def test_slot_owner_mismatch_rejected(self):
        state = self.dir / "slots"
        held = slots.acquire(str(state), "owner-a")
        self.addCleanup(lambda: slots.release(str(state), held["slot"], "owner-a"))
        with self.assertRaises(slots.SlotError):
            slots.release(str(state), held["slot"], "owner-b")

    @POSIX_FAKE
    def test_profile_isolation_and_foreign_process_untouched(self):
        before = self.rom.read_bytes()
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        before_locks = set()
        state = self.dir / "slots"
        status, reason, ev = self.run_mode("good", slot_dir=str(state), owner="w1")
        self.assertEqual((status, reason), ("PASS", "ok"))
        self.assertEqual(self.rom.read_bytes(), before)  # fixture untouched
        self.assertEqual(other.poll(), None)  # foreign process not reaped/killed
        self.assertEqual(set(state.glob("slot-*.lock")), before_locks)

    @POSIX_FAKE
    def test_non_protocol_noise_and_foreign_ids_ignored(self):
        self.assertEqual(self.run_mode("noise")[:2], ("PASS", "ok"))

    def test_non_executable_spawn_failure_is_fail_not_traceback(self):
        bad = self.dir / "bad"
        bad.write_text("not an executable format")
        bad.chmod(0o755)
        self.assertEqual(s.run_session(bad, self.rom, fixture_root=str(self.dir),
                                       slot_dir=str(self.slots))[:2],
                         ("FAIL", "protocol_error"))

    def test_oversize_schedule_rejected_finite(self):
        big = [{"button": "run", "action": "press"}] * (s.MAX_SCHEDULE_STEPS + 1)
        self.assertEqual(s.run_session(self.bin, self.rom, schedule=big,
                                       fixture_root=str(self.dir),
                                       slot_dir=str(self.slots))[:2],
                         ("FAIL", "invalid_schedule"))

    # R3-3: trusted-fixture provenance (name-based registry, tmpdir only).
    def test_rom_outside_allowlist_rejected_without_read(self):
        outside = self.dir / "outside.pce"
        outside.write_bytes(b"\0" * 64)
        status, reason, _ = s.run_session(self.bin, outside,
                                           slot_dir=str(self.slots))  # no fixture_root
        self.assertEqual((status, reason), ("FAIL", "rom_not_allowlisted"))

    def test_broad_fixture_root_rejected(self):
        roots = ["/", str(Path.home())]
        parent = Path.home().resolve().parent
        if str(parent) not in ("/", str(Path.home().resolve())):
            # home-ancestor (e.g. /home when home is /home/user) must also fail:
            # it covers the whole user tree. R3 review MAJOR finding.
            roots.append(str(parent))
        for root in roots:
            with self.subTest(root=root):
                status, reason, _ = s.run_session(
                    self.bin, self.rom, fixture_root=root, slot_dir=str(self.slots))
                self.assertEqual((status, reason), ("FAIL", "invalid_fixture_root"))

    def test_is_broad_fixture_root_units(self):
        from pathlib import Path as P
        repo = P(s.__file__).resolve().parents[1]
        home = P.home().resolve()
        self.assertTrue(s._is_broad_fixture_root(P("/"), repo))
        self.assertTrue(s._is_broad_fixture_root(home, repo))
        if str(home.parent) != "/":
            self.assertTrue(s._is_broad_fixture_root(home.parent, repo))
        self.assertFalse(s._is_broad_fixture_root(P("/tmp"), repo))

    def test_repo_root_fixture_root_rejected(self):
        repo = Path(s.__file__).resolve().parents[1]
        status, reason, _ = s.run_session(
            self.bin, self.rom, fixture_root=str(repo), slot_dir=str(self.slots))
        self.assertEqual((status, reason), ("FAIL", "invalid_fixture_root"))

    def test_unregistered_dummy_rejected(self):
        proot = self.dir / "unreg"
        proot.mkdir()
        dummy = proot / "unregistered-dummy.pce"
        dummy.write_bytes(b"\0" * 8192)  # right size, wrong name: never trusted
        status, reason, _ = s.run_session(self.bin, dummy, fixture_root=str(proot),
                                          slot_dir=str(self.slots))
        self.assertEqual((status, reason), ("FAIL", "rom_not_trusted"))

    def test_unregistered_build_shaped_name_rejected(self):
        proot = self.dir / "unreg2"
        proot.mkdir()
        dummy = proot / "wrong-name.pce"
        dummy.write_bytes(b"\0" * 64)  # renamed non-synthetic bytes
        status, reason, _ = s.run_session(self.bin, dummy, fixture_root=str(proot),
                                          slot_dir=str(self.slots))
        self.assertEqual(status, "FAIL")
        self.assertIn(reason, ("rom_not_trusted", "rom_bad_size"))

    def test_wrong_size_registered_name_rejected(self):
        proot = self.dir / "badsize"
        proot.mkdir()
        bad = proot / REGISTRY_ROM_NAME
        bad.write_bytes(b"\0" * 64)  # registered name, wrong size
        status, reason, _ = s.run_session(self.bin, bad, fixture_root=str(proot),
                                          slot_dir=str(self.slots))
        self.assertEqual((status, reason), ("FAIL", "rom_bad_size"))

    def test_post_auth_swap_detected(self):
        proot = self.dir / "swap"
        proot.mkdir()
        target = proot / REGISTRY_ROM_NAME
        target.write_bytes(b"\x01" * 8192)
        resolved, _data, _fid, file_id = s._authenticate_rom(target, str(proot))
        target.write_bytes(b"\x02" * 8192)  # same size, new mtime/ino
        with self.assertRaises(s.Fail) as ctx:
            s._recheck_rom_identity(resolved, file_id)
        self.assertEqual(ctx.exception.reason, "rom_changed_during_load")

    @POSIX_FAKE
    def test_post_auth_swap_aborts_session(self):
        proot = self.dir / "swaprun"
        proot.mkdir()
        target = proot / REGISTRY_ROM_NAME
        target.write_bytes(b"\x03" * 8192)
        real_client = s.base.Client

        def swapping_client(*args, **kwargs):
            target.write_bytes(b"\x04" * 8192)  # swap after auth, before load_media
            return real_client(*args, **kwargs)

        with mock.patch.object(s.base, "Client", side_effect=swapping_client):
            status, reason, _ = s.run_session(
                self.bin, target, fixture_root=str(proot), slot_dir=str(self.slots))
        self.assertEqual((status, reason), ("FAIL", "rom_changed_during_load"))

    def test_protected_rom_dir_rejected_by_name(self):
        proot = self.dir / "allow"
        proot.mkdir()
        romdir = proot / "rom"
        romdir.mkdir()
        evil = romdir / "evil.pce"
        evil.write_bytes(b"\0" * 64)
        opened = []
        real_open = os.open

        def spy_open(path, *args, **kwargs):
            opened.append(str(path))
            return real_open(path, *args, **kwargs)

        with mock.patch.object(s.os, "open", side_effect=spy_open):
            status, reason, _ = s.run_session(self.bin, evil, fixture_root=str(proot),
                                              slot_dir=str(self.slots))
        self.assertEqual((status, reason), ("FAIL", "protected_media_path"))
        self.assertEqual(opened, [])  # never opened/read

    def test_protected_syscard_name_rejected_by_name(self):
        proot = self.dir / "allow2"
        proot.mkdir()
        evil = proot / "my-syscard3.pce"
        evil.write_bytes(b"\0" * 64)
        opened = []
        real_open = os.open

        def spy_open(path, *args, **kwargs):
            opened.append(str(path))
            return real_open(path, *args, **kwargs)

        with mock.patch.object(s.os, "open", side_effect=spy_open):
            status, reason, _ = s.run_session(self.bin, evil, fixture_root=str(proot),
                                              slot_dir=str(self.slots))
        self.assertEqual((status, reason), ("FAIL", "protected_media_path"))
        self.assertEqual(opened, [])  # never opened/read

    def test_symlink_escape_rejected(self):
        proot = self.dir / "allow3"
        proot.mkdir()
        outside = self.dir / "secret-outside.pce"
        outside.write_bytes(b"\0" * 64)
        link = proot / "link.pce"
        link.symlink_to(outside)
        status, reason, _ = s.run_session(self.bin, link, fixture_root=str(proot),
                                          slot_dir=str(self.slots))
        self.assertEqual(status, "FAIL")
        self.assertIn(reason, ("rom_not_allowlisted", "protected_media_path"))

    def test_hardlink_rejected(self):
        proot = self.dir / "hardlink"
        proot.mkdir()
        target = proot / REGISTRY_ROM_NAME
        target.write_bytes(b"\0" * 8192)
        alias = proot / "alias-tmp.pce"
        os.link(target, alias)  # target now has nlink 2
        self.assertEqual(target.stat().st_nlink, 2)
        status, reason, _ = s.run_session(self.bin, target, fixture_root=str(proot),
                                          slot_dir=str(self.slots))
        # A hardlinked fixture (nlink > 1) must not be trusted.
        self.assertEqual((status, reason), ("FAIL", "rom_not_trusted"))

    def test_path_traversal_rejected(self):
        proot = self.dir / "allow4"
        proot.mkdir()
        (proot / "ok.pce").write_bytes(b"\0" * 64)
        traversal = proot / ".." / REGISTRY_ROM_NAME  # resolves outside proot
        status, reason, _ = s.run_session(self.bin, traversal, fixture_root=str(proot),
                                          slot_dir=str(self.slots))
        self.assertEqual((status, reason), ("FAIL", "rom_not_allowlisted"))

    @POSIX_FAKE
    def test_evidence_hygiene_no_private_paths(self):
        out_path = self.dir / "ev-hygiene.json"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = s.main(["--binary", str(self.bin), "--rom", str(self.rom),
                         "--fixture-root", str(self.dir),
                         "--slot-dir", str(self.slots),
                         "--output", str(out_path)])
        self.assertEqual(rc, 0)
        text = out_path.read_text()
        doc = json.loads(text)
        self.assertEqual(doc["fixture_id"], REGISTRY_ROM_NAME)
        blob = json.dumps(doc)
        home = str(Path.home())
        self.assertNotIn(home, blob)
        self.assertNotIn("/home/", blob)
        self.assertNotIn(str(self.dir), blob)

    @POSIX_FAKE
    def test_preexisting_output_symlink_rejected(self):
        shots = self.dir / "shotslink"
        target = self.dir / "realshots"
        target.mkdir()
        shots.symlink_to(target)
        self.assertEqual(self.run_mode("good", out_dir=str(shots))[:2],
                         ("FAIL", "output_symlink_rejected"))

    @POSIX_FAKE
    def test_preexisting_screenshot_symlink_not_followed(self):
        shots = self.dir / "shots2"
        shots.mkdir()
        victim = self.dir / "victim.bin"
        victim.write_bytes(b"victim")
        (shots / "screenshot-cold-00.png").symlink_to(victim)
        status, reason, _ = self.run_mode("good", out_dir=str(shots))
        self.assertEqual(status, "FAIL")
        self.assertIn(reason, ("shot_output_symlink", "shot_write_failed"))
        self.assertEqual(victim.read_bytes(), b"victim")  # symlink target untouched

    # R3-4: exclusive evidence writer (tmpdir only, no Geargrafx needed for most).
    def _main_good(self, extra):
        os.environ["FAKE_MODE"] = "good"
        self.addCleanup(os.environ.pop, "FAKE_MODE", None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = s.main(["--binary", str(self.bin), "--rom", str(self.rom),
                         "--fixture-root", str(self.dir),
                         "--slot-dir", str(self.slots)] + extra)
        return rc, out.getvalue()

    @POSIX_FAKE
    def test_evidence_fresh_output_ok(self):
        out_path = self.dir / "ev-fresh.json"
        rc, _ = self._main_good(["--output", str(out_path)])
        self.assertEqual(rc, 0)
        doc = json.loads(out_path.read_text())
        self.assertEqual((doc["status"], doc["reason"]), ("PASS", "ok"))
        self.assertTrue(out_path.read_bytes().endswith(b"\n"))
        self.assertEqual(stat.S_IMODE(out_path.stat().st_mode) & 0o777, 0o600)

    @POSIX_FAKE
    def test_evidence_preexisting_regular_file_preserved(self):
        out_path = self.dir / "ev-exists.json"
        sentinel = b"SENTINEL-1\n"
        out_path.write_bytes(sentinel)
        before_stat = out_path.stat()
        rc, stdout = self._main_good(["--output", str(out_path)])
        self.assertEqual(rc, 1)
        self.assertIn("evidence_exists_no_overwrite", stdout)
        self.assertEqual(out_path.read_bytes(), sentinel)
        after_stat = out_path.stat()
        self.assertEqual((after_stat.st_ino, after_stat.st_mtime_ns),
                         (before_stat.st_ino, before_stat.st_mtime_ns))

    @POSIX_FAKE
    def test_evidence_symlink_rejected_valid_target(self):
        victim = self.dir / "ev-victim.json"
        victim.write_bytes(b"victim\n")
        link = self.dir / "ev-link.json"
        link.symlink_to(victim)
        rc, stdout = self._main_good(["--output", str(link)])
        self.assertEqual(rc, 1)
        self.assertTrue(link.is_symlink())  # untouched, still a symlink
        self.assertEqual(victim.read_bytes(), b"victim\n")

    @POSIX_FAKE
    def test_evidence_dangling_symlink_rejected(self):
        ghost = self.dir / "ghost.json"
        link = self.dir / "ev-dangling.json"
        link.symlink_to(ghost)
        rc, _ = self._main_good(["--output", str(link)])
        self.assertEqual(rc, 1)
        self.assertTrue(link.is_symlink())
        self.assertFalse(ghost.exists())

    @POSIX_FAKE
    def test_evidence_hardlink_preserved(self):
        original = self.dir / "ev-orig.json"
        original.write_bytes(b"SENTINEL-HL\n")
        link = self.dir / "ev-hl.json"
        os.link(original, link)
        nlink_before = original.stat().st_nlink
        rc, stdout = self._main_good(["--output", str(link)])
        self.assertEqual(rc, 1)
        self.assertIn("evidence_exists_no_overwrite", stdout)
        self.assertEqual(original.read_bytes(), b"SENTINEL-HL\n")
        self.assertEqual(link.read_bytes(), b"SENTINEL-HL\n")
        self.assertEqual(original.stat().st_nlink, nlink_before)

    @POSIX_FAKE
    def test_evidence_hostile_parent_rejected(self):
        realdir = self.dir / "ev-realdir"
        realdir.mkdir()
        parent_link = self.dir / "ev-parent-link"
        parent_link.symlink_to(realdir)
        rc, _ = self._main_good(["--output", str(parent_link / "ev.json")])
        self.assertEqual(rc, 1)
        self.assertEqual(list(realdir.glob("*.json")), [])

    def test_evidence_output_inside_repo_rejected(self):
        repo_out = Path(s.__file__).resolve().parents[1] / "tmp-evidence-should-not-exist.json"
        nested = Path(s.__file__).resolve().parents[1] / "build" / "tmp-ev-nested.json"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = s.main(["--binary", str(self.bin), "--rom", str(self.rom),
                         "--fixture-root", str(self.dir),
                         "--slot-dir", str(self.slots), "--output", str(repo_out)])
        self.assertEqual(rc, 1)
        self.assertFalse(repo_out.exists())
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            rc2 = s.main(["--binary", str(self.bin), "--rom", str(self.rom),
                          "--fixture-root", str(self.dir),
                          "--slot-dir", str(self.slots), "--output", str(nested)])
        self.assertEqual(rc2, 1)
        self.assertFalse(nested.exists())

    @POSIX_FAKE
    def test_evidence_unwritable_dest_is_fail(self):
        dest = self.dir / "ev-unwritable" / "ev.json"  # missing parent: no mkdir -p
        rc, stdout = self._main_good(["--output", str(dest)])
        self.assertEqual(rc, 1)
        self.assertFalse(dest.exists())
        self.assertIn("PASS", stdout)  # session status still printed, not a traceback

    def assertNotAlive(self, pid):
        try:
            os.kill(pid, 0)
        except OSError:
            return
        self.fail(f"child {pid} still alive")

    @POSIX_FAKE
    def test_live_argv_carries_headless_stdio_portable_flags(self):
        argv_file = self.dir / "argv.json"
        wrapper = self.dir / "argvwrap"
        wrapper.write_text("#!/usr/bin/env python3\nimport json, os, subprocess, sys\n"
                           f"open({str(argv_file)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
                           f"os.execv({str(self.bin)!r}, [os.environ.get('FAKE_ARGV0', 'fake')] + sys.argv[1:])\n")
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
        os.environ["FAKE_ARGV0"] = str(self.bin)
        self.addCleanup(os.environ.pop, "FAKE_ARGV0", None)
        os.environ["FAKE_MODE"] = "good"
        self.addCleanup(os.environ.pop, "FAKE_MODE", None)
        # The copy step duplicates the wrapper; argv flows to the exec target.
        self.assertEqual(s.run_session(wrapper, self.rom, per_step=3,
                                       fixture_root=str(self.dir),
                                       slot_dir=str(self.slots))[:2], ("PASS", "ok"))
        argv = json.loads(argv_file.read_text())
        self.assertIn("--headless", argv)
        self.assertIn("--mcp-stdio", argv)
        self.assertIn("--portable", argv)

    def test_missing_rom_is_fail_not_traceback(self):
        missing = self.dir / REGISTRY_ROM_NAME
        # Use a separate empty root so the name is registered but the file is absent.
        proot = self.dir / "missingroot"
        proot.mkdir()
        absent = proot / REGISTRY_ROM_NAME
        self.assertFalse(absent.exists())
        self.assertEqual(s.run_session(self.bin, absent, fixture_root=str(proot),
                                       slot_dir=str(self.slots))[:2],
                         ("FAIL", "rom_unreadable"))
        _ = missing  # self.rom itself exists; this pins the registry name only

    def test_unwritable_shot_dir_is_fail(self):
        self.assertEqual(s.run_session(self.bin, self.rom, out_dir="/proc/cant-write-here",
                                       fixture_root=str(self.dir),
                                       slot_dir=str(self.slots))[:2],
                         ("FAIL", "shot_dir_unwritable"))

    @POSIX_FAKE
    def test_binary_copy_failure_is_fail(self):
        with mock.patch.object(s.shutil, "copy2", side_effect=OSError("disk")):
            self.assertEqual(self.run_mode("good")[:2], ("FAIL", "binary_copy_failed"))

    @POSIX_FAKE
    def test_slot_release_failure_is_fail(self):
        state = self.dir / "slots"
        with mock.patch.object(s.slots, "release", side_effect=slots.SlotError("lost")):
            status, reason, ev = self.run_mode("good", slot_dir=str(state), owner="w1")
        self.assertEqual((status, reason), ("FAIL", "slot_release_failed"))
        self.assertFalse(ev.get("slot_released", True))


if __name__ == "__main__":
    unittest.main()
