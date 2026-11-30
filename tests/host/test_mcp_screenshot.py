"""SYNTHETIC tests of tools/mcp_screenshot.py with a fake MCP stdio server.
Nothing here runs Geargrafx; a PASS here is NOT real-core evidence."""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import mcp_screenshot as s  # noqa: E402
import geargrafx_slots as slots  # noqa: E402

POSIX_FAKE = unittest.skipIf(os.name == "nt", "fake MCP server is a POSIX shebang script; run on Linux/WSL")

TINY_PNG_B64 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
                "hKmMIQAAAABJRU5ErkJggg==")

FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import base64, json, os, sys, time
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
    def txt(o): return {"content": [{"type": "text", "text": json.dumps(o)}]}
    def shot():
        if mode == "bad_image": return txt({"data": "!!!not-base64!!!"})
        if mode == "empty_image": return txt({"data": ""})
        if mode == "no_field": return txt({"note": "no image here"})
        if mode == "big_image":
            return txt({"data": base64.b64encode(b"\\x00" * ((4 << 20) + 16)).decode()})
        if mode == "data_url": return txt({"screenshot": "data:image/png;base64," + PNG})
        if mode == "int_list": return txt({"bytes": [137, 80, 78, 71]})
        return txt({"image": PNG})
    for line in sys.stdin:
        r = json.loads(line)
        if "id" not in r: continue
        m, p = r["method"], r.get("params", {})
        if mode == "hang" and m == "tools/list": time.sleep(60)
        if mode == "slow": time.sleep(0.4)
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
''' % TINY_PNG_B64)


class McpScreenshot(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.bin = self.dir / "fake"
        self.bin.write_text(FAKE)
        self.bin.chmod(self.bin.stat().st_mode | stat.S_IXUSR)
        self.rom = self.dir / "smoke.pce"
        self.rom.write_bytes(b"\0" * 8192)

    def run_mode(self, mode, **kw):
        os.environ["FAKE_MODE"] = mode
        self.addCleanup(os.environ.pop, "FAKE_MODE", None)
        return s.run_session(self.bin, self.rom, **kw)

    @POSIX_FAKE
    def test_good_cold_and_warm_synthetic(self):
        status, reason, ev = self.run_mode("good", per_step=3)
        self.assertEqual((status, reason), ("PASS", "ok"))
        self.assertEqual(ev["cycles"], ["cold", "warm"])
        self.assertEqual(len(ev["screenshots"]), 4)  # 2 schedule steps x cold/warm
        self.assertTrue(all(e["bytes"] > 0 for e in ev["screenshots"]))
        self.assertTrue(ev["process_terminated"])
        self.assertNotIn("file", ev["screenshots"][0])  # discarded unless a shot dir is given

    @POSIX_FAKE
    def test_alternate_image_encodings_accepted(self):
        for mode in ("data_url", "int_list"):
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
        self.assertEqual(s.run_session(self.dir / "nope", self.rom)[:2],
                         ("BLOCKED", "geargrafx_standalone_missing"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(s.main(["--binary", str(self.dir / "nope"),
                                     "--rom", str(self.rom)]), 3)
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
                          ("no_field", "invalid_screenshot")):
            with self.subTest(mode):
                self.assertEqual(self.run_mode(mode)[:2], ("FAIL", why))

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
        self.assertNotAlive(int(pidfile.read_text()))

    @POSIX_FAKE
    def test_overall_deadline_fails_even_when_requests_progress(self):
        status, reason, ev = self.run_mode("slow", per_step=5, overall=0.5)
        self.assertEqual((status, reason), ("TIMEOUT", "overall_timeout"))
        self.assertTrue(ev["process_terminated"])

    @POSIX_FAKE
    def test_unexpected_eof_vs_child_exit_failure(self):
        self.assertEqual(self.run_mode("die", per_step=3)[:2], ("FAIL", "process_exited"))
        self.assertEqual(self.run_mode("die1", per_step=3)[:2], ("FAIL", "child_exit_failure"))

    @POSIX_FAKE
    def test_slot_acquired_and_released(self):
        state = self.dir / "slots"
        status, reason, ev = self.run_mode("good", slot_dir=str(state), owner="w1")
        self.assertEqual((status, reason), ("PASS", "ok"))
        self.assertTrue(ev.get("slot_released"))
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
        self.assertEqual(s.run_session(bad, self.rom)[:2], ("FAIL", "protocol_error"))

    def test_oversize_schedule_rejected_finite(self):
        big = [{"button": "run", "action": "press"}] * (s.MAX_SCHEDULE_STEPS + 1)
        self.assertEqual(s.run_session(self.bin, self.rom, schedule=big)[:2],
                         ("FAIL", "invalid_schedule"))

    def test_parse_image_boundaries(self):
        self.assertIsNone(s.parse_image({}))
        self.assertIsNone(s.parse_image({"data": "!!!"}))
        self.assertIsNone(s.parse_image({"data": ""}))
        self.assertIsNone(s.parse_image({"screenshot": "data:image/png;base64"}))
        raw = s.parse_image({"image": TINY_PNG_B64})
        self.assertTrue(raw.startswith(b"\x89PNG"))
        self.assertEqual(s.parse_image({"bytes": [137, 80]}), b"\x89P")
        self.assertIsNone(s.parse_image({"bytes": [1, 999]}))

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
        self.assertEqual(s.run_session(wrapper, self.rom, per_step=3)[:2], ("PASS", "ok"))
        argv = json.loads(argv_file.read_text())
        self.assertIn("--headless", argv)
        self.assertIn("--mcp-stdio", argv)
        self.assertIn("--portable", argv)

    def test_missing_rom_is_fail_not_traceback(self):
        self.assertEqual(s.run_session(self.bin, self.dir / "nope.pce")[:2],
                         ("FAIL", "rom_unreadable"))

    def test_unwritable_shot_dir_is_fail(self):
        self.assertEqual(s.run_session(self.bin, self.rom, out_dir="/proc/cant-write-here")[:2],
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
