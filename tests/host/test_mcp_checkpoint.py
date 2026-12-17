"""SYNTHETIC tests of tools/mcp_checkpoint.py with a fake MCP stdio server.
Nothing here runs Geargrafx; a PASS here is NOT real standalone-core evidence.

The fake server's tool schemas and argument requirements mirror the upstream MCP server at the
pinned revision (platforms/shared/desktop/mcp/mcp_server.cpp): read_memory takes area/offset/size,
write_memory takes area/offset/bytes, and set_trace_log takes enabled. An earlier version of the
fake encoded guessed arguments (address/data/action), which hid the client mismatch (#1225).

The fake is a small state machine (#1229 R5-06), not fixed replies. It tracks media loaded,
running/paused, reset generation, breakpoints, RAM contents, trace enabled, trace entries with a
monotonic sequence, and the checkpoint PC. It follows the pinned upstream behavior derived from
source: load_media and debug_reset stop `tracing` and clear the trace buffer (TraceLogger::Reset
keeps the sequence counter), preserve RAM and breakpoints, and restart the CPU at the reset
vector; write_memory mutates RAM; trace entries are only recorded while tracing is enabled;
debug_continue only reaches the checkpoint when media is loaded, a reset happened and the
breakpoint is installed.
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
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import mcp_checkpoint as m  # noqa: E402

# The fake server is a "#!/usr/bin/env python3" script. Windows cannot exec it (WinError 193), so a
# test that starts it reports "protocol_error" there: a platform cause, not a Geargrafx one.
# Scope: tests decorated with POSIX_FAKE start the fake server and SKIP on Windows (run on Linux/WSL).
# Undecorated tests always run: those that start no fake server, and test_non_executable_spawn_failure_is_fail_not_traceback,
# which expects that same spawn failure on every platform. A SKIP is never counted as a PASS.
POSIX_FAKE = unittest.skipIf(os.name == "nt", "fake MCP server is a POSIX shebang script; run on Linux/WSL")

# Synthetic HuCARD program for the real-MCP cold/warm run (#1229). It is a plain 8 KB HuCard:
# bank 0 is mapped at CPU $E000-$FFFF after reset (MPR7=0), so the reset vector lives at file
# offset $1FFE. The code sets MPR1=$F8 (WRAM), writes "PCE!" F8 5A to CPU $2200 (SYSTEM RAM
# area 0, offset $0200), then loops at $E030 where the checkpoint breakpoint stops.
CHECKPOINT_LOOP = 0xE030
_HUCARD_CODE = bytes.fromhex(
    "A9F8" "5302"          # E000: LDA #$F8 ; TAM #2   -> MPR1 = $F8 (WRAM)
    "A950" "8D0022"        # E004: LDA #$50 ; STA $2200
    "A943" "8D0122"
    "A945" "8D0222"
    "A921" "8D0322"
    "A9F8" "8D0422"
    "A95A" "8D0522"
)


def build_synthetic_hucard():
    """Return an 8 KB HuCard image: code at $E000, reset vector -> $E000, loop at $E030."""
    rom = bytearray(b"\xEA" * 0x2000)
    rom[0:len(_HUCARD_CODE)] = _HUCARD_CODE
    assert CHECKPOINT_LOOP == 0xE030
    rom[CHECKPOINT_LOOP - 0xE000:CHECKPOINT_LOOP - 0xE000 + 2] = b"\x80\xFE"  # BRA $E030
    rom[0x1FFE:0x2000] = (0xE000).to_bytes(2, "little")  # HuC6280 reset vector
    return bytes(rom)


FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, sys, time
    mode = os.environ.get("FAKE_MODE", "good")
    def obj(required, props):
        return {"type": "object", "properties": props, "required": required}
    def empty():
        return {"type": "object", "properties": {}}
    # Mirrors mcp_server.cpp (pin 0a74ecf).
    schemas = {
        "load_media": obj(["file_path"], {"file_path": {"type": "string"}}),
        "debug_pause": empty(),
        "debug_reset": empty(),
        "debug_continue": empty(),
        "set_breakpoint": obj(["address"], {"address": {"type": "string"}}),
        "list_breakpoints": empty(),
        "debug_get_status": empty(),
        "get_huc6280_status": empty(),
        "read_memory": obj(["area", "offset", "size"],
                           {"area": {"type": "integer"}, "offset": {"type": "string"}, "size": {"type": "integer"}}),
        "write_memory": obj(["area", "offset", "bytes"],
                            {"area": {"type": "integer"}, "offset": {"type": "string"}, "bytes": {"type": "string"}}),
        "set_trace_log": obj(["enabled"], {"enabled": {"type": "boolean"}, "output": {"type": "string"},
                                          "memory_size": {"type": "string"}}),
        "get_trace_log": obj([], {"start": {"type": "integer"}, "count": {"type": "integer"}}),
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
    # State machine (R5-06): the pinned server's observable state.
    st = {"media": False, "paused": True, "reset_gen": 0, "bps": [], "ram": bytearray(0x8000),
          "trace_on": False, "entries": [], "seq": 0, "pc": 0xFFFF, "mpr1": 0xAA,
          "at_bp": False, "runs": 0}
    if os.environ.get("FAKE_PIDFILE"):
        open(os.environ["FAKE_PIDFILE"], "w").write(str(os.getpid()))
    def txt(o):
        return {"content": [{"type": "text", "text": json.dumps(o)}]}
    def err(msg):
        return {"isError": True, "content": [{"type": "text", "text": json.dumps({"error": msg})}]}
    def reset_cpu(first=False):
        # emu_reset/emu_load_media_async: trace stop+clear, RAM preserved (save/load roundtrip),
        # breakpoints preserved, PC = reset vector.
        st["reset_gen"] += 1
        st["paused"] = True
        st["at_bp"] = False
        st["pc"] = 0xE000
        st["mpr1"] = 0xAA
        st["trace_on"] = False
        keep = mode == "stale_trace_reset" or (mode == "warm_reuse_trace" and st["runs"] >= 1)
        if not keep:
            st["entries"] = []
        if first:
            st["ram"] = bytearray(0x8000)
    def run_program():
        warm = st["runs"] >= 1
        st["runs"] += 1
        for i in range(12):
            if st["trace_on"]:
                st["seq"] += 1
                st["entries"].append("E%03X  LDA #$00" % (0xE000 + i * 2))
        if mode != "bad_mpr":
            st["mpr1"] = 0xF8
        if not (mode == "warm_no_ram_write" and warm):
            st["ram"][0x0200:0x0206] = bytes.fromhex("50434521F85B" if mode == "bad_ram" else "50434521F85A")
        st["pc"] = 0xE030
        if 0xE030 in st["bps"]:
            st["paused"] = True
            st["at_bp"] = True
        else:
            st["paused"] = False
            st["at_bp"] = False
            st["pc"] = 0xE031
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
            blob = json.dumps({"jsonrpc": "2.0", "id": 9999, "result": {}}) + chr(10)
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
                    print(json.dumps({"name": n, "arguments": a}), file=f)
            spec = required_args.get(n, {})
            bad = [k for k, t in spec.items() if k not in a or type(a[k]) is not t]
            if bad:
                res = err("invalid arguments: " + ",".join(bad))
            elif n == "load_media":
                if mode == "invalid_image":
                    res = err("Failed to load media file")
                else:
                    st["media"] = True
                    reset_cpu(first=True)
                    res = txt({"success": True, "file_path": a["file_path"], "is_cdrom": False})
                    if mode == "load_no_success":
                        res = txt({"file_path": a["file_path"]})
            elif n == "debug_pause":
                st["paused"] = True
                st["at_bp"] = False
                res = txt({"success": True})
            elif n == "debug_reset":
                if mode == "reset_error":
                    res = err("reset failed")
                else:
                    reset_cpu()
                    res = txt({"success": True})
            elif n == "debug_continue":
                if mode == "continue_error":
                    res = err("cannot continue")
                else:
                    if st["media"] and st["pc"] == 0xE000:
                        run_program()
                    elif st["media"] and 0xE030 in st["bps"]:
                        st["paused"] = True; st["at_bp"] = True; st["pc"] = 0xE030
                    if mode == "fake_pc_without_stop":
                        st["pc"] = 0xE030; st["paused"] = False; st["at_bp"] = False
                    if mode == "no_checkpoint":
                        st["pc"] = 0xE031; st["paused"] = False; st["at_bp"] = False
                    res = txt({"success": True})
            elif n == "set_breakpoint":
                if mode == "breakpoint_error":
                    res = err("invalid address")
                else:
                    if mode != "no_breakpoint":
                        st["bps"].append(0xE030)
                    res = txt({"success": True, "address": a["address"], "memory_area": "cpu_addr"})
            elif n == "list_breakpoints":
                bps = [{"enabled": True, "type": "CPU", "address": "E030",
                        "read": False, "write": False, "execute": True}
                       for _ in st["bps"]]
                if mode == "list_bp_mixed_error":
                    res = txt({"error": "listing failed", "breakpoints": bps})
                elif mode == "bp_missing_enabled":
                    res = txt({"breakpoints": [{k: v for k, v in bp.items() if k != "enabled"}
                                               for bp in bps]})
                elif mode == "bp_bad_address_type":
                    res = txt({"breakpoints": [dict(bp, address=0xE030) for bp in bps]})
                elif mode == "bp_bad_execute_type":
                    res = txt({"breakpoints": [dict(bp, execute="true") for bp in bps]})
                elif mode == "bp_bad_enabled_type":
                    res = txt({"breakpoints": [dict(bp, enabled="true") for bp in bps]})
                else:
                    res = txt({"breakpoints": bps})
            elif n == "debug_get_status":
                o = {"paused": st["paused"], "at_breakpoint": st["at_bp"]}
                if st["paused"]:
                    o["pc"] = "%04X" % st["pc"]
                res = txt(o)
            elif n == "get_huc6280_status":
                if mode == "mpr_legacy":
                    mpr = ["FF", "F8"] + ["00"] * 6
                else:
                    mpr = [{"value": v, "index": i}
                           for i, v in enumerate(["FF", "%02X" % st["mpr1"]] + ["00"] * 6)]
                res = txt({"PC": "%04X" % st["pc"], "MPR": mpr})
            elif n == "read_memory":
                off = int(a["offset"], 16)
                size = a["size"]
                if mode == "read_mixed_error" or (mode == "read_mixed_error_warm" and st["runs"] >= 2):
                    # The data would parse to the expected RAM contents; only the error makes it invalid.
                    res = txt({"error": "read failed", "area": a["area"], "offset": a["offset"],
                               "data": "50 43 45 21 F8 5A"})
                elif mode == "read_error" or a["area"] != 0 or off + size > len(st["ram"]):
                    res = err("invalid memory range")
                else:
                    data = st["ram"][off:off + size]
                    res = txt({"area": a["area"], "offset": a["offset"],
                               "data": " ".join("%02X" % b for b in data)})
            elif n == "write_memory":
                off = int(a["offset"], 16)
                data = bytes(int(x, 16) for x in a["bytes"].split())
                if mode == "write_mixed_error":
                    # success, the right count, and the bytes are applied: only the error is wrong.
                    st["ram"][off:off + len(data)] = data
                    res = txt({"success": True, "error": "write failed", "area": a["area"],
                               "offset": a["offset"], "bytes_written": len(data)})
                elif mode == "write_error" or a["area"] != 0 or off + len(data) > len(st["ram"]):
                    res = err("invalid memory range")
                else:
                    st["ram"][off:off + len(data)] = data
                    written = len(data) - 1 if mode == "short_write" else len(data)
                    res = txt({"success": written > 0, "area": a["area"], "offset": a["offset"],
                               "bytes_written": written})
            elif n == "set_trace_log":
                if a["enabled"]:
                    if mode == "trace_set_error":
                        res = err("cannot start trace")
                    elif mode == "trace_status_missing":
                        res = txt({})
                    elif mode == "trace_disabled":
                        res = txt({"status": "started"})
                    else:
                        st["trace_on"] = True
                        res = txt({"status": "started", "total_entries": len(st["entries"])})
                else:
                    st["trace_on"] = False
                    res = txt({"status": "stopped", "total_entries": len(st["entries"])})
            elif n == "get_trace_log":
                count = a.get("count", 100)
                if mode == "trace_error":
                    res = txt({"error": "unavailable"})
                elif mode == "trace_msg":
                    res = txt({"message": "trace disabled"})
                elif mode == "trace_null":
                    res = txt({"lines": None})
                elif mode == "empty_trace":
                    res = txt({"total_entries": 0, "total_logged": st["seq"], "oldest_sequence": st["seq"],
                               "start": st["seq"], "next_sequence": st["seq"], "count": 0,
                               "overrun": False, "lines": []})
                else:
                    total = st["seq"]; retained = len(st["entries"]); oldest = total - retained
                    lines = st["entries"][-count:] if count > 0 else []
                    o = {"total_entries": retained, "total_logged": total, "oldest_sequence": oldest,
                         "start": oldest, "next_sequence": total, "count": len(lines),
                         "overrun": False, "lines": lines}
                    if mode == "trace_no_seq":
                        o.pop("oldest_sequence"); o.pop("next_sequence")
                    if mode == "trace_count_mismatch":
                        o["count"] = len(lines) + 1
                    if mode == "trace_bad_window":
                        # oldest > next and start before the window, but count still matches lines.
                        o["oldest_sequence"] = o["next_sequence"] + 1
                        o["start"] = 0
                    if mode == "trace_blank_lines":
                        # count is preserved; every line is empty or whitespace-only.
                        o["lines"] = [" \t" if i % 2 else "" for i in range(o["count"])]
                    res = txt(o)
            else:
                res = err("unknown tool")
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
        self.rom.write_bytes(build_synthetic_hucard())

    def run_mode(self, mode, **kw):
        os.environ["FAKE_MODE"] = mode
        self.addCleanup(os.environ.pop, "FAKE_MODE", None)
        return m.run_session(self.bin, self.rom, **kw)

    def mutated(self, attr, replacement, mode, **kw):
        with mock.patch.object(m, attr, replacement):
            return self.run_mode(mode, **kw)

    @POSIX_FAKE
    def test_good_cold_and_warm_synthetic(self):
        status, reason, ev = self.run_mode("good", per_step=3)
        self.assertEqual((status, reason), ("PASS", "ok"))
        self.assertEqual([c["label"] for c in ev["checkpoints"]], ["cold", "warm"])
        # The warm cycle must be traced after the cold one: sequence baselines increase.
        cold, warm = ev["checkpoints"]
        self.assertGreater(warm["trace_baseline"], cold["trace_baseline"])
        self.assertTrue(ev["process_terminated"])

    @POSIX_FAKE
    def test_requests_use_real_upstream_argument_schema_and_restart_trace(self):
        calls = self.dir / "calls.jsonl"
        os.environ["FAKE_CALLS"] = str(calls)
        self.addCleanup(os.environ.pop, "FAKE_CALLS", None)
        self.assertEqual(self.run_mode("good", per_step=3)[:2], ("PASS", "ok"))
        records = [json.loads(line) for line in calls.read_text().splitlines()]
        by_name = {}
        for rec in records:
            by_name.setdefault(rec["name"], []).append(rec["arguments"])
        self.assertTrue(by_name["set_trace_log"])
        self.assertTrue(all(a == {"enabled": True} for a in by_name["set_trace_log"]))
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
        # load stops/clears the trace, and every debug_continue is preceded by a trace restart
        # after the most recent debug_reset.
        names = [r["name"] for r in records]
        self.assertLess(names.index("load_media"), names.index("set_breakpoint"))
        self.assertLess(names.index("load_media"), names.index("set_trace_log"))
        for i, rec in enumerate(records):
            if rec["name"] != "debug_continue":
                continue
            prior = [r["name"] for r in records[:i]]
            self.assertGreater(max(j for j, x in enumerate(prior) if x == "set_trace_log"),
                               max(j for j, x in enumerate(prior) if x == "debug_reset"))
        self.assertEqual(names.count("debug_continue"), 2)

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
    def test_pc_without_actual_stop_is_not_a_checkpoint(self):
        # A PC that reads $E030 while the core is still running must never be accepted.
        self.assertEqual(self.run_mode("fake_pc_without_stop", deadline_s=0.3)[:2],
                         ("TIMEOUT", "checkpoint_not_reached"))

    @POSIX_FAKE
    def test_hung_server_times_out_and_is_killed(self):
        status, reason, ev = self.run_mode("hang", per_step=0.3)
        self.assertEqual((status, reason), ("TIMEOUT", "tools/list_timeout"))
        self.assertTrue(ev["process_terminated"])

    @POSIX_FAKE
    def test_wrong_mpr_ram_and_empty_trace_fail(self):
        status, reason, _ = self.run_mode("bad_mpr")
        self.assertEqual(status, "FAIL")
        self.assertTrue(reason.startswith("mpr1_mismatch:"), reason)
        self.assertEqual(self.run_mode("bad_ram")[:2], ("FAIL", "ram_mismatch:50434521f85b"))
        self.assertEqual(self.run_mode("empty_trace")[:2], ("FAIL", "empty_trace"))

    @POSIX_FAKE
    def test_flat_mpr_list_is_not_accepted_as_real_schema(self):
        # Upstream MPR entries are {value, index}; a guessed flat string list must not pass.
        self.assertEqual(self.run_mode("mpr_legacy")[:2], ("FAIL", "mpr1_mismatch:None"))

    @POSIX_FAKE
    def test_non_trace_replies_never_pass_as_a_trace(self):
        # MAJOR-1 regression: an error dict, a description string or {"lines": null} is not a trace.
        for mode, why in (("trace_error", "trace_error"), ("trace_msg", "unparsable_trace"),
                          ("trace_null", "unparsable_trace")):
            with self.subTest(mode):
                self.assertEqual(self.run_mode(mode)[:2], ("FAIL", why))

    @POSIX_FAKE
    def test_stale_trace_after_reset_is_rejected(self):
        # The buffer still holds pre-reset entries: sequence numbers prove they are stale.
        self.assertEqual(self.run_mode("stale_trace_reset")[:2], ("FAIL", "stale_trace"))

    @POSIX_FAKE
    def test_warm_cycle_cannot_reuse_cold_trace(self):
        self.assertEqual(self.run_mode("warm_reuse_trace")[:2], ("FAIL", "stale_trace"))

    @POSIX_FAKE
    def test_trace_disabled_is_never_accepted(self):
        # set_trace_log claims "started" but no entry is recorded: an empty trace must fail.
        self.assertEqual(self.run_mode("trace_disabled")[:2], ("FAIL", "empty_trace"))

    @POSIX_FAKE
    def test_missing_breakpoint_is_detected(self):
        self.assertEqual(self.run_mode("no_breakpoint")[:2], ("FAIL", "breakpoint_missing"))

    @POSIX_FAKE
    def test_trace_reply_missing_sequence_fails_closed(self):
        self.assertEqual(self.run_mode("trace_no_seq")[:2], ("FAIL", "unparsable_trace"))

    @POSIX_FAKE
    def test_trace_count_must_match_lines(self):
        self.assertEqual(self.run_mode("trace_count_mismatch")[:2], ("FAIL", "inconsistent_trace"))

    def trace_reply(self, **overrides):
        reply = {"lines": ["E000  LDA #$00"], "count": 1, "oldest_sequence": 10,
                 "start": 10, "next_sequence": 11}
        reply.update(overrides)
        return reply

    def verify_trace(self, baseline=10, **overrides):
        stub = mock.Mock()
        stub.call.return_value = self.trace_reply(**overrides)
        return m._verify_trace_fresh(stub, baseline)

    def test_valid_trace_window_still_passes(self):
        # A retained window may start before the requested one: oldest < start is valid.
        self.assertEqual(self.verify_trace(oldest_sequence=10, start=11, next_sequence=13,
                                           count=2, lines=["a", "b"]), ["a", "b"])
        self.assertEqual(self.verify_trace(baseline=10), ["E000  LDA #$00"])

    def test_trace_window_with_contradictory_sequences_is_rejected(self):
        for overrides in (
            {"oldest_sequence": 12, "start": 11, "next_sequence": 11},  # oldest > next
            {"oldest_sequence": 12, "start": 9, "next_sequence": 12},   # oldest > start
            {"count": 2, "lines": ["a", "b"], "next_sequence": 13},    # span != count
            {"start": 12, "next_sequence": 11},                          # start >= next
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises(m.Fail) as ctx:
                    self.verify_trace(**overrides)
                self.assertEqual((ctx.exception.status, ctx.exception.reason),
                                 ("FAIL", "inconsistent_trace"))

    def test_trace_lines_must_not_be_empty_or_whitespace_only(self):
        for lines in ([""], ["   "], ["\t\n"], ["E000  NOP", "  "]):
            with self.subTest(lines=lines):
                with self.assertRaises(m.Fail) as ctx:
                    self.verify_trace(lines=lines, count=len(lines))
                self.assertEqual(ctx.exception.reason, "empty_trace")

    def test_trace_numbers_must_be_strict_nonnegative_integers(self):
        for field in ("count", "oldest_sequence", "start", "next_sequence"):
            for bad in (True, -1, "1"):
                with self.subTest(field=field, bad=bad):
                    with self.assertRaises(m.Fail) as ctx:
                        self.verify_trace(**{field: bad})
                    self.assertEqual(ctx.exception.reason, "inconsistent_trace")

    def test_trace_baseline_rejects_non_strict_sequence(self):
        for bad in (True, -1, "5"):
            stub = mock.Mock()
            stub.call.return_value = {"next_sequence": bad}
            with self.subTest(bad=bad):
                with self.assertRaises(m.Fail) as ctx:
                    m._trace_baseline(stub)
                self.assertEqual(ctx.exception.reason, "unparsable_trace")

    def test_trace_window_older_than_baseline_is_stale(self):
        with self.assertRaises(m.Fail) as ctx:
            self.verify_trace(baseline=10, oldest_sequence=5, start=5, next_sequence=6)
        self.assertEqual(ctx.exception.reason, "stale_trace")

    @POSIX_FAKE
    def test_malformed_trace_replies_never_report_pass(self):
        # End-to-end false-PASS regression: the mutation keeps count == len(lines) and a
        # sequence newer than the baseline, so only window/line validation can reject it.
        self.assertEqual(self.run_mode("trace_bad_window")[:2], ("FAIL", "inconsistent_trace"))
        self.assertEqual(self.run_mode("trace_blank_lines")[:2], ("FAIL", "empty_trace"))

    @POSIX_FAKE
    def test_warm_checkpoint_that_does_not_rewrite_ram_fails(self):
        self.assertEqual(self.run_mode("warm_no_ram_write")[:2], ("FAIL", "ram_mismatch:000000000000"))

    @POSIX_FAKE
    def test_error_replies_are_never_success(self):
        for mode, why in (
            ("invalid_image", "load_media_error"),
            ("load_no_success", "load_media_not_success"),
            ("breakpoint_error", "set_breakpoint_error"),
            ("reset_error", "debug_reset_error"),
            ("write_error", "write_memory_error"),
            ("continue_error", "debug_continue_error"),
            ("trace_set_error", "set_trace_log_error"),
            ("trace_status_missing", "trace_not_started"),
            ("short_write", "ram_init_failed"),
        ):
            with self.subTest(mode):
                self.assertEqual(self.run_mode(mode)[:2], ("FAIL", why))

    @POSIX_FAKE
    def test_read_memory_error_with_valid_data_is_rejected(self):
        # CR-01: parse_bytes() recursively finds "data" even inside an explicit error object.
        # Cold: the first checkpoint read is a mixed error reply.
        self.assertEqual(self.run_mode("read_mixed_error", per_step=3)[:2],
                         ("FAIL", "read_memory_error"))
        # Warm: the cold cycle succeeds and only the warm read is mixed.
        status, reason, ev = self.run_mode("read_mixed_error_warm", per_step=3)
        self.assertEqual((status, reason), ("FAIL", "read_memory_error"))
        self.assertEqual([c["label"] for c in ev["checkpoints"]], ["cold"])

    @POSIX_FAKE
    def test_write_memory_error_with_success_and_count_is_rejected(self):
        # success=true and bytes_written=6 are not enough when the reply also says error.
        self.assertEqual(self.run_mode("write_mixed_error")[:2], ("FAIL", "write_memory_error"))

    @POSIX_FAKE
    def test_list_breakpoints_error_with_valid_list_is_rejected(self):
        self.assertEqual(self.run_mode("list_bp_mixed_error")[:2],
                         ("FAIL", "list_breakpoints_error"))

    @POSIX_FAKE
    def test_breakpoint_missing_enabled_is_not_defaulted_true(self):
        # mcp_server.cpp always emits "enabled"; a missing field must not be read as True.
        self.assertEqual(self.run_mode("bp_missing_enabled")[:2],
                         ("FAIL", "unparsable_breakpoints"))

    @POSIX_FAKE
    def test_breakpoint_field_types_are_validated(self):
        for mode in ("bp_bad_address_type", "bp_bad_execute_type", "bp_bad_enabled_type"):
            with self.subTest(mode):
                self.assertEqual(self.run_mode(mode)[:2], ("FAIL", "unparsable_breakpoints"))

    def test_valid_upstream_shaped_breakpoint_is_accepted(self):
        # No false rejection: the exact shape mcp_server.cpp emits for a CPU execute breakpoint.
        stub = mock.Mock()
        stub.call.return_value = {"breakpoints": [
            {"enabled": True, "type": "CPU", "address": "E030",
             "read": False, "write": False, "execute": True}]}
        self.assertIsNone(m._verify_breakpoint(stub))

    def test_parse_bytes_rejects_explicit_error_object(self):
        self.assertIsNone(m.parse_bytes({"error": "read failed", "data": "50434521F85A"}))
        self.assertEqual(m.parse_bytes({"data": "50 43 45 21 F8 5A"}), m.EXPECTED_RAM)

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

    def test_synthetic_hucard_fixture_shape(self):
        rom = build_synthetic_hucard()
        self.assertEqual(len(rom), 0x2000)
        self.assertEqual(rom[0x1FFE:0x2000], b"\x00\xE0")
        self.assertEqual(rom[0x30:0x32], b"\x80\xFE")
        self.assertEqual(rom[0:4], bytes.fromhex("A9F85302"))

    # --- R5-06 mutation checks: each guard is load-bearing; the mutation is only in the test. ---
    @POSIX_FAKE
    def test_mutation_missing_trace_reenable_is_caught(self):
        self.assertEqual(self.run_mode("good")[:2], ("PASS", "ok"))
        self.assertNotEqual(self.mutated("_enable_trace", lambda c: None, "good")[:2], ("PASS", "ok"))

    @POSIX_FAKE
    def test_mutation_missing_ram_init_is_caught(self):
        # Without the zero-initialization a warm checkpoint that never rewrites RAM would pass on
        # the cold cycle's leftover value; with it the same scenario fails.
        self.assertEqual(self.run_mode("warm_no_ram_write")[:2], ("FAIL", "ram_mismatch:000000000000"))
        self.assertEqual(self.mutated("_initialize_checkpoint_ram", lambda c: None,
                                      "warm_no_ram_write")[:2], ("PASS", "ok"))

    @POSIX_FAKE
    def test_mutation_missing_reset_is_caught(self):
        self.assertEqual(self.run_mode("good")[:2], ("PASS", "ok"))
        self.assertNotEqual(self.mutated("_reset_checkpoint", lambda c: None, "good")[:2], ("PASS", "ok"))

    @POSIX_FAKE
    def test_mutation_missing_checkpoint_verification_is_caught(self):
        # With verification removed the wrong-RAM fake would be accepted, so the check is what
        # rejects it.
        with mock.patch.object(m, "_verify_checkpoint", lambda c, st, dbg: (0xF8, m.EXPECTED_RAM)):
            self.assertEqual(self.run_mode("bad_ram")[:2], ("PASS", "ok"))
        self.assertEqual(self.run_mode("bad_ram")[:2], ("FAIL", "ram_mismatch:50434521f85b"))

    @POSIX_FAKE
    def test_mutation_missing_trace_freshness_is_caught(self):
        with mock.patch.object(m, "_verify_trace_fresh", lambda c, baseline: ["stale"]):
            self.assertEqual(self.run_mode("stale_trace_reset")[:2], ("PASS", "ok"))
        self.assertEqual(self.run_mode("stale_trace_reset")[:2], ("FAIL", "stale_trace"))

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
