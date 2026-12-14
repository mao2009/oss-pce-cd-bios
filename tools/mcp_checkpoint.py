#!/usr/bin/env python3
"""Bounded MCP stdio checkpoint client for standalone Geargrafx (Issue #103).

Outcomes: PASS / FAIL / TIMEOUT / BLOCKED. A missing binary is BLOCKED (exit 3), never PASS.
The tool schema is discovered via tools/list; arguments absent from a tool's inputSchema are
rejected (schema_mismatch) instead of being guessed. Only an originally built HuCARD fixture is
loaded; no emulator code is copied here (the GPL emulator stays an external binary).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time

EXPECTED_RAM = bytes.fromhex("50434521f85a")  # "PCE!" F8 5A
CHECKPOINT_PC = 0xE030
CHECKPOINT_ADDR = 0x2200  # scratch bytes in WRAM, away from the checkpoint code
CHECKPOINT_SIZE = 6
# Upstream MCP memory tools take (area, offset, size/bytes); offset is a 0-based hex string in
# area addressable units. SYSTEM RAM is area 0 (gui_debug_memory.h MEMORY_EDITOR_RAM = 0) and
# starts at CPU $2000, so CPU $2200 is SYSTEM RAM offset $0200 (see docs/evidence t4: WRAM
# 0x10 == $2010). Writing to SYSTEM RAM can never touch ROM/BIOS.
RAM_AREA = 0
RAM_CPU_BASE = 0x2000
CHECKPOINT_OFFSET = f"{CHECKPOINT_ADDR - RAM_CPU_BASE:04X}"
REQUIRED = ("load_media", "debug_pause", "debug_reset", "debug_continue", "set_breakpoint",
            "get_huc6280_status", "read_memory", "write_memory", "set_trace_log", "get_trace_log")


class Fail(Exception):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status, self.reason = status, reason


MAX_LINE = 1 << 20  # larger reply line = broken/hostile server: fail, don't buffer unboundedly
MAX_QUEUED_BYTES = 4 << 20  # buffered stdout cap: a flood of short lines cannot grow memory without bound
MAX_REPLY_BYTES = 4 << 20  # bytes consumed awaiting one reply; exceeding this is an explicit FAIL, not a hang
OVERSIZE = object()  # a single reply line exceeded MAX_LINE
OVERFLOW = object()  # the server produced more buffered output than this client will hold


class Client:
    """Newline-delimited JSON-RPC over a child's stdio; every send and every read has a deadline.

    Memory is bounded on both ends: one reply line may not exceed max_line, the pump holds at most
    max_queued bytes, and no request consumes more than max_reply bytes while waiting for its reply.
    A child that stops reading stdin cannot block a write forever: the write is bounded by the same deadline.
    Defaults are the checkpoint caps; image-bearing clients pass larger explicit caps.
    """

    def __init__(self, argv, cwd, max_line=MAX_LINE, max_queued=MAX_QUEUED_BYTES, max_reply=MAX_REPLY_BYTES):
        self.proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self._max_line, self._max_queued, self._max_reply = max_line, max_queued, max_reply
        self.lines, self.next_id, self.schemas = queue.Queue(), 0, {}
        self._lock = threading.Lock()
        self._queued = 0  # buffered stdout bytes not yet consumed by a request
        self._overflow = False
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        try:
            while True:
                line = self.proc.stdout.readline(self._max_line + 1)
                if not line:
                    break
                if len(line) > self._max_line and not line.endswith("\n"):
                    self._overflow = True
                    self.lines.put(OVERSIZE)
                    return
                with self._lock:
                    if self._queued + len(line) > self._max_queued:
                        self._overflow = True
                        self.lines.put(OVERFLOW)
                        return
                    self._queued += len(line)
                self.lines.put(line)
        except (OSError, ValueError):
            pass
        self.lines.put(None)

    def _write(self, payload, deadline):
        """Write the whole payload within the deadline; a child that never reads stdin cannot hang the client."""
        done, state = threading.Event(), {}

        def worker():
            try:
                self.proc.stdin.write(payload)
                self.proc.stdin.flush()
                state["ok"] = True
            except (OSError, ValueError):
                state["ok"] = False
            finally:
                done.set()

        threading.Thread(target=worker, daemon=True).start()
        if not done.wait(timeout=max(0.0, deadline - time.monotonic())):
            self._terminate()  # unblock the abandoned writer thread; close() reaps the child
            raise Fail("TIMEOUT", "write_timeout")
        if not state.get("ok"):
            raise Fail("FAIL", "process_exited")

    def _terminate(self):
        try:
            self.proc.kill()
        except OSError:
            pass

    def request(self, method, params=None, timeout=5.0):
        self.next_id += 1
        msg = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}
        deadline = time.monotonic() + timeout  # covers the send as well as the reply (#103 review MAJOR-2)
        self._write(json.dumps(msg) + "\n", deadline)
        received = 0
        while True:
            if self._overflow:
                raise Fail("FAIL", "response_overflow")
            try:
                line = self.lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise Fail("TIMEOUT", f"{method}_timeout")
            if line is None:
                raise Fail("FAIL", "process_exited")
            if line is OVERSIZE:
                raise Fail("FAIL", "oversized_response")
            if line is OVERFLOW:
                raise Fail("FAIL", "response_overflow")
            with self._lock:
                self._queued = max(0, self._queued - len(line))
            received += len(line)
            if received > self._max_reply:
                raise Fail("FAIL", "response_overflow")
            try:
                reply = json.loads(line)
            except ValueError:
                continue  # non-protocol noise on stdout
            if isinstance(reply, dict) and reply.get("id") == self.next_id:
                if "error" in reply:
                    raise Fail("FAIL", f"{method}_rpc_error")
                result = reply.get("result", {})
                if not isinstance(result, dict):
                    raise Fail("FAIL", f"{method}_malformed_result")
                return result

    def notify(self, method, timeout=5.0):
        deadline = time.monotonic() + timeout
        self._write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n", deadline)

    def call(self, name, args=None, timeout=5.0):
        args = args or {}
        props = self.schemas.get(name, {}).get("properties", {})
        if any(k not in props for k in args):
            raise Fail("FAIL", f"schema_mismatch:{name}")
        result = self.request("tools/call", {"name": name, "arguments": args}, timeout)
        if result.get("isError"):
            raise Fail("FAIL", f"{name}_error")
        text = "".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
        try:
            return json.loads(text)
        except ValueError:
            return text

    def close(self):
        """Stop the child; True only if it is verifiably gone."""
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                return False
        self.proc.stdout.close()
        return True


def find(obj, *names):
    """First value whose key matches a name (case-insensitive), searched recursively."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in names:
                return v
        for v in obj.values():
            r = find(v, *names)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find(v, *names)
            if r is not None:
                return r
    return None


def num(v):
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        try:
            return int(v.removeprefix("$").removeprefix("0x"), 16)
        except ValueError:
            pass
    return None


def mpr_value(status, index):
    """MPR bank for index from get_huc6280_status; entries are {value, index} (mcp_debug_adapter.cpp)."""
    mpr = find(status, "mpr")
    if not isinstance(mpr, list):
        return None
    for entry in mpr:
        if isinstance(entry, dict) and num(entry.get("index")) == index:
            return num(entry.get("value"))
    return None


def parse_bytes(reply):
    v = reply if isinstance(reply, (list, str)) else find(reply, "data", "bytes", "hex", "values")
    if isinstance(v, str):
        try:
            return bytes.fromhex("".join(v.replace("0x", "").replace("$", "").split()))
        except ValueError:
            return None
    if isinstance(v, list) and all(isinstance(x, int) and 0 <= x < 256 for x in v):
        return bytes(v)
    return None


def checkpoint(c, deadline_s, label):
    """Reset to $E030 and assert actual PC/MPR1/RAM. Returns observation dict."""
    # warm run must not see stale RAM; bytes are whitespace-separated (the handler tokenizes on >>)
    c.call("write_memory", {"area": RAM_AREA, "offset": CHECKPOINT_OFFSET,
                            "bytes": " ".join(["00"] * CHECKPOINT_SIZE)})
    c.call("debug_reset")
    c.call("debug_continue")
    end = time.monotonic() + deadline_s
    while True:
        st = c.call("get_huc6280_status")
        pc = num(find(st, "pc"))
        if pc is None:
            raise Fail("FAIL", "unparsable_status")
        if pc == CHECKPOINT_PC:
            break
        if time.monotonic() > end:
            raise Fail("TIMEOUT", "checkpoint_not_reached")
        time.sleep(0.02)
    mpr1 = mpr_value(st, 1)
    if mpr1 != 0xF8:
        raise Fail("FAIL", f"mpr1_mismatch:{mpr1}")
    ram = parse_bytes(c.call("read_memory", {"area": RAM_AREA, "offset": CHECKPOINT_OFFSET,
                                             "size": CHECKPOINT_SIZE}))
    if ram != EXPECTED_RAM:
        raise Fail("FAIL", f"ram_mismatch:{ram.hex() if ram else None}")
    trace = c.call("get_trace_log")
    if isinstance(trace, dict) and "error" in trace:
        raise Fail("FAIL", "trace_error")  # an error reply is not a trace, however non-empty it looks
    # Field name unverified at the pin, but only an explicit non-empty list of entries counts as a trace:
    # a description string, an error object, {"entries": null} or a missing field must never pass (#103 MAJOR-1).
    entries = trace if isinstance(trace, list) else find(trace, "entries", "lines", "trace")
    if not isinstance(entries, list) or not entries or not all(isinstance(e, dict) for e in entries):
        raise Fail("FAIL", "empty_trace")
    return {"label": label, "pc": pc, "mpr1": mpr1, "ram": ram.hex(), "trace_nonempty": True}


def run_session(binary, rom, per_step=5.0, deadline_s=10.0, cycles=("cold", "warm")):
    """Returns (status, reason, evidence). The binary is copied into a private --portable profile."""
    binary = Path(binary)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return "BLOCKED", "geargrafx_standalone_missing", {}
    evidence = {"rom_sha256": hashlib.sha256(Path(rom).read_bytes()).hexdigest(), "checkpoints": []}
    with tempfile.TemporaryDirectory(prefix="pce-mcp-") as profile:
        exe = shutil.copy2(binary, Path(profile) / "geargrafx")
        c = None
        try:
            c = Client([exe, "--headless", "--mcp-stdio", "--portable"], profile)
            c.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                     "clientInfo": {"name": "pce-checkpoint", "version": "0"}}, per_step)
            c.notify("notifications/initialized")
            tools = c.request("tools/list", timeout=per_step).get("tools", [])
            if not isinstance(tools, list) or not all(isinstance(t, dict) and isinstance(t.get("name"), str) for t in tools):
                raise Fail("FAIL", "malformed_tools_list")
            c.schemas = {t["name"]: t.get("inputSchema") or {} for t in tools}
            missing = [t for t in REQUIRED if t not in c.schemas]
            if missing:
                raise Fail("FAIL", "missing_tools:" + ",".join(missing))
            c.call("set_trace_log", {"enabled": True})
            c.call("debug_pause")
            c.call("load_media", {"file_path": str(Path(rom).resolve())})
            c.call("set_breakpoint", {"address": "E030"})
            for label in cycles:
                evidence["checkpoints"].append(checkpoint(c, deadline_s, label))
            status, reason = "PASS", "ok"
        except Fail as f:
            status, reason = f.status, f.reason
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            status, reason = "FAIL", "protocol_error"  # spawn failure or malformed reply shape
        finally:
            gone = c.close() if c else True
        if not gone:
            return "FAIL", "process_not_terminated", evidence
        evidence["process_terminated"] = True
        return status, reason, evidence


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", default=os.environ.get("GEARGRAFX_DESKTOP", ""))
    p.add_argument("--rom", required=True)
    p.add_argument("--output")
    a = p.parse_args(argv)
    status, reason, ev = run_session(a.binary or "/nonexistent", a.rom)
    out = {"status": status, "reason": reason, **ev}
    if a.output:
        Path(a.output).write_text(json.dumps(out, indent=2) + "\n")
    print(f"{status}: {reason}")
    return {"PASS": 0, "BLOCKED": 3}.get(status, 1)


if __name__ == "__main__":
    sys.exit(main())
