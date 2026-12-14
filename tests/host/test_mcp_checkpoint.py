"""SYNTHETIC tests of tools/mcp_checkpoint.py with a fake MCP stdio server.
Nothing here runs Geargrafx; a PASS here is NOT real standalone-core evidence.

The fake server's tool schemas and argument requirements mirror the upstream MCP server at the
pinned revision (platforms/shared/desktop/mcp/mcp_server.cpp): read_memory takes area/offset/size,
write_memory takes area/offset/bytes, and set_trace_log takes enabled. An earlier version of the
fake encoded guessed arguments (address/data/action), which hid the client mismatch (#1225).
"""
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import mcp_checkpoint as m  # noqa: E402

# The fake server is a "#!/usr/bin/env python3" script. Windows cannot exec it (WinError 193), so a
# test that starts it reports "protocol_error" there: a platform cause, not a Geargrafx one.
# Scope: tests decorated with POSIX_FAKE start the fake server and SKIP on Windows (run on Linux/WSL).
# Undecorated tests always run: those that start no fake server, and test_non_executable_spawn_failure_is_fail_not_traceback,
# which expects that same spawn failure on every platform. A SKIP is never counted as a PASS.
POSIX_FAKE = unittest.skipIf(os.name == "nt", "fake MCP server is a POSIX shebang script; run on Linux/WSL")

FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, sys, time
    mode = os.environ.get("FAKE_MODE", "good")
    def obj(required, props):
        return {"type": "object", "properties": props, "required": required}
    def empty():
        return {"type": "object", "properties": {}}
    # Mirrors mcp_server.cpp (pin b49ae82, unchanged at 1.8.10).
    schemas = {
        "load_media": obj(["file_path"], {"file_path": {"type": "string"}}),
        "debug_pause": empty(),
        "debug_reset": empty(),
        "debug_continue": empty(),
        "set_breakpoint": obj(["address"], {"address": {"type": "string"}}),
        "get_huc6280_status": empty(),
        "read_memory": obj(["area", "offset", "size"],
                           {"area": {"type": "integer"}, "offset": {"type": "string"}, "size": {"type": "integer"}}),
        "write_memory": obj(["area", "offset", "bytes"],
                            {"area": {"type": "integer"}, "offset": {"type": "string"}, "bytes": {"type": "string"}}),
        "set_trace_log": obj(["enabled"], {"enabled": {"type": "boolean"}, "output": {"type": "string"},
                                          "memory_size": {"type": "string"}}),
        "get_trace_log": empty(),
    }
    names = list(schemas)
    if mode == "missing_tool":
        names.remove("get_trace_log")
    # The real handlers index arguments[...] directly, so missing/wrong-typed arguments are errors.
    required_args = {
        "load_media": {"file_path": str},
        "set_breakpoint": {"address": str},
        "read_memory": {"area": int, "offset": str, "size": int},
        "write_memory": {"area": int, "offset": str, "bytes": str},
        "set_trace_log": {"enabled": bool},
    }
    st = {"pc": 0xFFFF}
    if os.environ.get("FAKE_PIDFILE"):
        open(os.environ["FAKE_PIDFILE"], "w").write(str(os.getpid()))
    def txt(o):
        return {"content": [{"type": "text", "text": json.dumps(o)}]}
    for line in sys.stdin:
        r = json.loads(line)
        if "id" not in r:
            continue
        m, p = r["method"], r.get("params", {})
        if mode == "hang" and m == "tools/list":
            time.sleep(60)
        if mode == "die" and m == "tools/list":
            os._exit(0)
        if mode == "oversize" and m == "tools/list":
            sys.stdout.write("x" * (3 << 20)); sys.stdout.flush(); time.sleep(60)
        if mode == "flood" and m == "tools/list":
            blob = json.dumps({"jsonrpc": "2.0", "id": 9999, "result": {}}) + "\\n"
            sys.stdout.write(blob * 400000); sys.stdout.flush(); time.sleep(60)
        if mode == "bad_result" and m == "tools/list":
            print(json.dumps({"jsonrpc": "2.0", "id": r["id"], "result": [1]}), flush=True); continue
        if mode == "bad_tools" and m == "tools/list":
            print(json.dumps({"jsonrpc": "2.0", "id": r["id"], "result": {"tools": [5]}}), flush=True); continue
        if mode == "noise":
            print("garbage {", flush=True); print(json.dumps({"id": 999, "result": {}}), flush=True)
        if m == "initialize":
            res = {"capabilities": {}}
        elif m == "tools/list":
            tools = [{"name": n, "inputSchema": schemas[n]} for n in names]
            if mode == "schema":
                tools[names.index("write_memory")]["inputSchema"] = empty()
            res = {"tools": tools}
        else:
            n = p["name"]
            a = p.get("arguments", {})
            if os.environ.get("FAKE_CALLS"):
                with open(os.environ["FAKE_CALLS"], "a") as f:
                    f.write(json.dumps({"name": n, "arguments": a}) + "\\n")
            spec = required_args.get(n, {})
            bad = [k for k, t in spec.items() if k not in a or type(a[k]) is not t]
            if bad:
                res = {"isError": True,
                       "content": [{"type": "text", "text": json.dumps({"error": "invalid arguments: " + ",".join(bad)})}]}
            else:
                res = txt({})
                if n == "load_media" and mode == "invalid_image":
                    res = {"isError": True, "content": []}
                if n == "debug_continue":
                    st["pc"] = 0xE031 if mode == "no_checkpoint" else 0xE030
                if n == "get_huc6280_status":
                    if mode == "mpr_legacy":
                        mpr = ["FF", "F8"] + ["00"] * 6
                    else:
                        mpr = [{"value": v, "index": i}
                               for i, v in enumerate(["FF", "00" if mode == "bad_mpr" else "F8"] + ["00"] * 6)]
                    res = txt({"PC": "%04X" % st["pc"], "MPR": mpr})
                if n == "read_memory":
                    res = txt({"area": a["area"], "offset": a["offset"],
                               "data": "50434521F85B" if mode == "bad_ram" else "50 43 45 21 F8 5A"})
                if n == "get_trace_log":
                    if mode == "trace_error":
                        res = txt({"error": "unavailable"})
                    elif mode == "trace_msg":
                        res = txt({"message": "trace disabled"})
                    elif mode == "trace_null":
                        res = txt({"entries": None})
                    elif mode == "empty_trace":
                        res = txt({"entries": []})
                    else:
                        res = txt({"entries": [{"pc": "E030"}]})
        print(json.dumps({"jsonrpc": "2.0", "id": r["id"], "result": res}), flush=True)
''')


class McpCheckpoint(unittest.TestCase):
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
        return m.run_session(self.bin, self.rom, **kw)

    @POSIX_FAKE
    def test_good_cold_and_warm_synthetic(self):
        status, reason, ev = self.run_mode("good", per_step=3)
        self.assertEqual((status, reason), ("PASS", "ok"))
        self.assertEqual([c["label"] for c in ev["checkpoints"]], ["cold", "warm"])
        self.assertTrue(ev["process_terminated"])

    @POSIX_FAKE
    def test_requests_use_real_upstream_argument_schema(self):
        calls = self.dir / "calls.jsonl"
        os.environ["FAKE_CALLS"] = str(calls)
        self.addCleanup(os.environ.pop, "FAKE_CALLS", None)
        self.assertEqual(self.run_mode("good", per_step=3)[:2], ("PASS", "ok"))
        by_name = {}
        for line in calls.read_text().splitlines():
            rec = json.loads(line)
            by_name.setdefault(rec["name"], []).append(rec["arguments"])
        self.assertEqual(by_name["set_trace_log"][0], {"enabled": True})
        write = by_name["write_memory"][0]
        self.assertEqual(set(write), {"area", "offset", "bytes"})
        self.assertIsInstance(write["area"], int)
        self.assertIsInstance(write["offset"], str)
        self.assertIsInstance(write["bytes"], str)
        read = by_name["read_memory"][0]
        self.assertEqual(set(read), {"area", "offset", "size"})
        self.assertEqual((read["area"], read["offset"]), (write["area"], write["offset"]))
        # SYSTEM RAM area 0; CPU $2200 is offset $0200 (WRAM base $2000); 6 bytes, space separated.
        self.assertEqual((write["area"], write["offset"]), (0, "0200"))
        self.assertEqual(read["size"], 6)
        self.assertEqual(write["bytes"].split(), ["00"] * 6)

    @POSIX_FAKE
    def test_old_guessed_arguments_are_rejected_by_real_schema(self):
        c = m.Client([str(self.bin)], str(self.dir))
        self.addCleanup(c.close)
        c.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                 "clientInfo": {"name": "t", "version": "0"}}, timeout=3)
        tools = c.request("tools/list", timeout=3)["tools"]
        c.schemas = {t["name"]: t.get("inputSchema") or {} for t in tools}
        for name, old in (("write_memory", {"address": "2200", "data": "00"}),
                          ("read_memory", {"address": "2200", "size": 6}),
                          ("set_trace_log", {"action": "start"})):
            with self.subTest(name):
                with self.assertRaises(m.Fail) as ctx:
                    c.call(name, old)
                self.assertEqual((ctx.exception.status, ctx.exception.reason), ("FAIL", f"schema_mismatch:{name}"))

    def test_missing_binary_is_blocked_not_pass(self):
        self.assertEqual(m.run_session(self.dir / "nope", self.rom)[:2], ("BLOCKED", "geargrafx_standalone_missing"))
        out = io.StringIO()  # main() prints its verdict; capture it so the host log stays clean, then assert it
        with contextlib.redirect_stdout(out):
            self.assertEqual(m.main(["--binary", str(self.dir / "nope"), "--rom", str(self.rom)]), 3)
        self.assertEqual(out.getvalue(), "BLOCKED: geargrafx_standalone_missing\n")

    @POSIX_FAKE
    def test_checkpoint_not_reached_times_out(self):
        self.assertEqual(self.run_mode("no_checkpoint", deadline_s=0.3)[:2], ("TIMEOUT", "checkpoint_not_reached"))

    @POSIX_FAKE
    def test_hung_server_times_out_and_is_killed(self):
        status, reason, ev = self.run_mode("hang", per_step=0.3)
        self.assertEqual((status, reason), ("TIMEOUT", "tools/list_timeout"))
        self.assertTrue(ev["process_terminated"])

    @POSIX_FAKE
    def test_wrong_mpr_ram_and_empty_trace_fail(self):
        for mode, why in (("bad_mpr", "mpr1_mismatch:0"), ("bad_ram", "ram_mismatch:50434521f85b"),
                          ("empty_trace", "empty_trace")):
            with self.subTest(mode):
                self.assertEqual(self.run_mode(mode)[:2], ("FAIL", why))

    @POSIX_FAKE
    def test_flat_mpr_list_is_not_accepted_as_real_schema(self):
        # Upstream MPR entries are {value, index}; a guessed flat string list must not pass.
        self.assertEqual(self.run_mode("mpr_legacy")[:2], ("FAIL", "mpr1_mismatch:None"))

    @POSIX_FAKE
    def test_non_trace_replies_never_pass_as_a_trace(self):
        # MAJOR-1 regression: an error dict, a description string or {"entries": null} is not a trace.
        for mode, why in (("trace_error", "trace_error"), ("trace_msg", "empty_trace"), ("trace_null", "empty_trace")):
            with self.subTest(mode):
                self.assertEqual(self.run_mode(mode)[:2], ("FAIL", why))

    @POSIX_FAKE
    def test_stdout_flood_is_bounded_and_fails_explicitly(self):
        # MINOR-1 regression: a flood of short lines must fail with a bounded buffer, not grow memory.
        status, reason, ev = self.run_mode("flood", per_step=5)
        self.assertEqual((status, reason), ("FAIL", "response_overflow"))
        self.assertTrue(ev["process_terminated"])

    @POSIX_FAKE
    def test_blocked_sender_write_is_deadline_bounded(self):
        # MAJOR-2 regression: a child that never reads stdin must not hang the request's write forever.
        child = self.dir / "sleeper"
        child.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(60)\n")
        child.chmod(0o755)
        c = m.Client([str(child)], str(self.dir))
        self.addCleanup(c.close)
        with self.assertRaises(m.Fail) as ctx:
            c.request("x", {"pad": "0" * (2 << 20)}, timeout=0.5)
        self.assertEqual((ctx.exception.status, ctx.exception.reason), ("TIMEOUT", "write_timeout"))

    @POSIX_FAKE
    def test_missing_tool_and_schema_mismatch_fail(self):
        self.assertEqual(self.run_mode("missing_tool")[:2], ("FAIL", "missing_tools:get_trace_log"))
        self.assertEqual(self.run_mode("schema")[:2], ("FAIL", "schema_mismatch:write_memory"))

    @POSIX_FAKE
    def test_invalid_image_rejected(self):
        self.assertEqual(self.run_mode("invalid_image")[:2], ("FAIL", "load_media_error"))

    @POSIX_FAKE
    def test_server_exit_mid_session_fails_without_hang(self):
        self.assertEqual(self.run_mode("die", per_step=3)[:2], ("FAIL", "process_exited"))

    @POSIX_FAKE
    def test_oversized_response_fails_bounded_and_child_killed(self):
        pidfile = self.dir / "pid"
        os.environ["FAKE_PIDFILE"] = str(pidfile)
        self.addCleanup(os.environ.pop, "FAKE_PIDFILE", None)
        status, reason, ev = self.run_mode("oversize", per_step=10)
        self.assertEqual((status, reason), ("FAIL", "oversized_response"))
        self.assertTrue(ev["process_terminated"])
        self.assertNotAlive(int(pidfile.read_text()))

    @POSIX_FAKE
    def test_timeout_leaves_no_orphan(self):
        pidfile = self.dir / "pid"
        os.environ["FAKE_PIDFILE"] = str(pidfile)
        self.addCleanup(os.environ.pop, "FAKE_PIDFILE", None)
        self.assertEqual(self.run_mode("hang", per_step=0.3)[:2], ("TIMEOUT", "tools/list_timeout"))
        self.assertNotAlive(int(pidfile.read_text()))

    def assertNotAlive(self, pid):
        try:
            os.kill(pid, 0)
        except OSError:
            return
        self.fail(f"child {pid} still alive")

    @POSIX_FAKE
    def test_malformed_shapes_fail_cleanly(self):
        self.assertEqual(self.run_mode("bad_result")[:2], ("FAIL", "tools/list_malformed_result"))
        self.assertEqual(self.run_mode("bad_tools")[:2], ("FAIL", "malformed_tools_list"))

    @POSIX_FAKE
    def test_non_protocol_noise_and_foreign_ids_ignored(self):
        self.assertEqual(self.run_mode("noise")[:2], ("PASS", "ok"))

    def test_non_executable_spawn_failure_is_fail_not_traceback(self):
        bad = self.dir / "bad"
        bad.write_text("not an executable format")
        bad.chmod(0o755)
        self.assertEqual(m.run_session(bad, self.rom)[:2], ("FAIL", "protocol_error"))

    def test_helpers_boundaries(self):
        self.assertEqual(m.parse_bytes({"data": "zz"}), None)
        self.assertEqual(m.parse_bytes([1, 256]), None)
        self.assertEqual(m.parse_bytes({"bytes": [80, 67]}), b"PC")
        self.assertEqual(m.num("$E030"), 0xE030)
        self.assertIsNone(m.num("xyz"))
        self.assertEqual(m.mpr_value({"MPR": [{"value": "F8", "index": 1}]}, 1), 0xF8)
        self.assertIsNone(m.mpr_value({"MPR": ["FF", "F8"]}, 1))


if __name__ == "__main__":
    unittest.main()
