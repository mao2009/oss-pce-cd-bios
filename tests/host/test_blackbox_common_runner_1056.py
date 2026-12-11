"""Host-only guards for Issue #1056 blackbox runner PoC.

No real Geargrafx core execution. Exercises case selection, judge logic,
batch isolation, and fail-closed behavior with synthetic records.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_MOD = None


def load_runner():
    global _MOD
    if _MOD is not None:
        return _MOD
    path = ROOT / "tests/integration/test_blackbox_common_runner_1056.py"
    spec = importlib.util.spec_from_file_location("bb_runner_1056_impl", path)
    mod = importlib.util.module_from_spec(spec)
    old_path = list(sys.path)
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = old_path
    _MOD = mod
    return mod


class TestCaseSelection(unittest.TestCase):
    def test_case_names_default(self):
        m = load_runner()
        self.assertEqual(m.case_names(), list(m.CASES.keys()))
        self.assertEqual(len(m.CASES), 5)

    def test_case_names_single(self):
        m = load_runner()
        self.assertEqual(m.case_names("math_3f"), ["math_3f"])

    def test_case_names_unknown_rejected(self):
        m = load_runner()
        with self.assertRaises(ValueError):
            m.case_names("nope")


def _make_pass_records(m, case, stub=0xE000):
    """Minimal synthetic records that satisfy judge() for a return case."""
    PRE_STACK_ADDR=m.PRE_STACK_ADDR; POST_STACK_ADDR=m.POST_STACK_ADDR; GUARD_COPY_ADDR=m.GUARD_COPY_ADDR
    WORK_COPY_ADDR=m.WORK_COPY_ADDR; REGS_ADDR=m.REGS_ADDR; MARKER_ADDR=m.MARKER_ADDR
    BUF_BASE=m.BUF_BASE; BUF_SIZE=m.BUF_SIZE; GUARD=m.GUARD; MARKER=m.MARKER
    recs = [{"tag": "CAP", "cycle": "cold", "instruction_step": True, "cdrom_media": True, "disc_given": True}]
    entry = 0xE000 + case["slot"] * 3
    for cycle in ("cold", "warm"):
        ram = bytearray(BUF_SIZE)
        # pre/post stack: identical, so no guard change
        pre = bytes(range(256))
        ram[PRE_STACK_ADDR - BUF_BASE:PRE_STACK_ADDR - BUF_BASE + 256] = pre
        ram[POST_STACK_ADDR - BUF_BASE:POST_STACK_ADDR - BUF_BASE + 256] = pre
        ram[GUARD_COPY_ADDR - BUF_BASE:GUARD_COPY_ADDR - BUF_BASE + 16] = GUARD
        work = bytearray(16)
        for a, v in case.get("work", {}).items():
            work[a - 0x2500] = v
        for a, v in case.get("expect", {}).get("ram", {}).items():
            work[a - 0x2500] = v
        ram[WORK_COPY_ADDR - BUF_BASE:WORK_COPY_ADDR - BUF_BASE + 16] = work
        after = {"a": case["expect"].get("a", case["a"]), "x": case["expect"].get("x", case["x"]),
                 "y": case["expect"].get("y", case["y"]), "p": case["expect"].get("p", case["p"]),
                 "sp": 0xFF, "mpr": [0xFF, 0xF8, 0, 0, 0, 0, 0, 0], "pc": 0x3100}
        # apply P mask
        if "p" in case["expect"]:
            mask = case["expect"].get("p_mask", 0xFF)
            after["p"] = (case["p"] & ~mask) | (case["expect"]["p"] & mask)
        ram[REGS_ADDR - BUF_BASE:REGS_ADDR - BUF_BASE + 5] = bytes((after["sp"], after["p"] | 0x10, after["a"], after["x"], after["y"]))
        ram[MARKER_ADDR - BUF_BASE] = MARKER
        recs.append({"tag": "RUN", "cycle": cycle, "reason": "cd_halt_ok", "halt_confirmed": True,
                     "apicall_truncated": False, "apicall_dropped": 0,
                     "buffer_hex": ram.hex(), **{k: after[k] for k in ("pc","a","x","y","p","sp","mpr")}})
        recs.append({"tag": "APICALL", "cycle": cycle, "entry_pc": entry, "caller_pc": 0x3050,
                     "in_table": True, "slot": case["slot"], "sp_delta": 2,
                     "sp_before": 0xFF, "sp_after": 0xFD, "mpr": [0xFF,0xF8,0,0,0,0,0,0],
                     "return_matches_caller": True, "stack_check": "MATCH"})
        recs.append({"tag": "HIT", "cycle": cycle, "name": "bb_call", "pc": 0x3050,
                     "a": case["a"], "x": case["x"], "y": case["y"], "p": case["p"], "sp": 0xFF,
                     "mpr": [0xFF,0xF8,0,0,0,0,0,0], "buffer_head_hex": "00"*32})
        recs.append({"tag": "HIT", "cycle": cycle, "name": "bb_after", **{k: after[k] for k in ("pc","a","x","y","p","sp","mpr")}})
    return recs


def _make_unimpl_records(m, case, stub=0xE000):
    """Minimal synthetic records that satisfy judge() for an unimplemented/stub case."""
    PRE_STACK_ADDR=m.PRE_STACK_ADDR; POST_STACK_ADDR=m.POST_STACK_ADDR; GUARD_COPY_ADDR=m.GUARD_COPY_ADDR
    WORK_COPY_ADDR=m.WORK_COPY_ADDR; REGS_ADDR=m.REGS_ADDR; MARKER_ADDR=m.MARKER_ADDR
    BUF_BASE=m.BUF_BASE; BUF_SIZE=m.BUF_SIZE; GUARD=m.GUARD; MARKER=m.MARKER
    recs = [{"tag": "CAP", "cycle": "cold", "instruction_step": True, "cdrom_media": True, "disc_given": True}]
    entry = 0xE000 + case["slot"] * 3
    for cycle in ("cold", "warm"):
        ram = bytearray(BUF_SIZE)
        pre = bytes(range(256))
        ram[PRE_STACK_ADDR - BUF_BASE:PRE_STACK_ADDR - BUF_BASE + 256] = pre
        ram[POST_STACK_ADDR - BUF_BASE:POST_STACK_ADDR - BUF_BASE + 256] = pre
        ram[GUARD_COPY_ADDR - BUF_BASE:GUARD_COPY_ADDR - BUF_BASE + 16] = GUARD
        # no marker written
        recs.append({"tag": "RUN", "cycle": cycle, "reason": "api_unimplemented", "halt_confirmed": True,
                     "apicall_truncated": False, "apicall_dropped": 0,
                     "x": case["slot"], "pc": stub, "buffer_hex": ram.hex(),
                     "a": 0, "y": 0, "p": 0, "sp": 0xFF, "mpr": [0xFF,0xF8,0,0,0,0,0,0]})
        recs.append({"tag": "APICALL", "cycle": cycle, "entry_pc": entry, "caller_pc": 0x3050,
                     "in_table": True, "slot": case["slot"], "sp_delta": 2,
                     "sp_before": 0xFF, "sp_after": 0xFD, "mpr": [0xFF,0xF8,0,0,0,0,0,0],
                     "return_matches_caller": True, "stack_check": "MATCH"})
    return recs


class TestBatchIsolation(unittest.TestCase):
    def test_blocked_cases_no_real_core(self):
        m = load_runner()
        results = m.run_cases(real_core=False)
        self.assertEqual(len(results), 5)
        self.assertTrue(all(r["status"] == "BLOCKED" for r in results))

    def test_mock_seam_single_batch_order_isolation(self):
        m = load_runner()
        calls = []

        def fake_build(folder, name, case):
            (folder / "dummy.bin").write_bytes(b"\x00")
            return b"\x00", {"payload_halt": 0x3100, "bb_call": 0x3050, "bb_after": 0x3060}

        def fake_exec(probe, bios, cue, labels, folder, budget, timeout):
            calls.append(folder.name)
            case = m.CASES[folder.name]
            # Fresh records per execution - no shared mutable state.
            return None, None, _make_pass_records(m, case, stub=0xE000), {"exit_code": 0}

        def stable(r):
            # Compare contractual/deterministic fields only (exclude non-deterministic paths/ids).
            return {
                "case": r.get("case"),
                "status": r.get("status"),
                "code": r.get("code"),
                "detail": r.get("detail"),
                "failures": r.get("failures"),
                "observations": r.get("observations"),
            }

        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1) A single, 2) B single
            single_a = m.run_prepared_cases(["math_3f"], root / "single_a", "p", "b", 0xE000, fake_exec, 3, 120, fake_build)
            single_b = m.run_prepared_cases(["ram_3e"], root / "single_b", "p", "b", 0xE000, fake_exec, 3, 120, fake_build)
            # 3) A->B forward, 4) B->A reverse
            fwd = m.run_prepared_cases(["math_3f", "ram_3e"], root / "fwd", "p", "b", 0xE000, fake_exec, 3, 120, fake_build)
            rev = m.run_prepared_cases(["ram_3e", "math_3f"], root / "rev", "p", "b", 0xE000, fake_exec, 3, 120, fake_build)

        self.assertEqual([r["status"] for r in single_a], ["PASS"], single_a)
        self.assertEqual([r["status"] for r in single_b], ["PASS"], single_b)
        self.assertEqual([r["status"] for r in fwd], ["PASS", "PASS"], fwd)
        self.assertEqual([r["status"] for r in rev], ["PASS", "PASS"], rev)

        by_case = {}
        for r in single_a + single_b + fwd + rev:
            by_case.setdefault(r["case"], []).append(stable(r))
        for case, items in by_case.items():
            self.assertGreaterEqual(len(items), 3, case)
            first = items[0]
            for other in items[1:]:
                self.assertEqual(first, other, case)

        # Order/isolation: each case executed in its own named folder in expected sequence.
        self.assertEqual(calls, ["math_3f", "ram_3e", "math_3f", "ram_3e", "ram_3e", "math_3f"])

    def test_per_case_failure_isolated(self):
        m = load_runner()
        def fake_build(folder, name, case):
            return b"\x00", {"payload_halt": 0x3100, "bb_call": 0x3050, "bb_after": 0x3060}
        def fake_exec(probe, bios, cue, labels, folder, budget, timeout):
            if folder.name == "math_3f":
                raise RuntimeError("boom")
            return "FAIL", "forced", [], {"exit_code": 1}
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            results = m.run_prepared_cases(["math_3f", "ram_3e"], Path(td), "p", "b", 0xE000, fake_exec, 3, 120, fake_build)
        self.assertEqual(results[0]["status"], "FAIL")
        self.assertIn("CASE_ERROR", results[0]["code"])
        self.assertEqual(results[1]["status"], "FAIL")
        self.assertEqual(results[1]["code"], "forced")

    def test_unknown_case_rejected(self):
        m = load_runner()
        with self.assertRaises(ValueError):
            m.run_cases("bogus", real_core=False)


class TestJudgeFailClosed(unittest.TestCase):
    def _base_cap(self):
        return {"tag": "CAP", "cycle": "cold", "instruction_step": True, "cdrom_media": True, "disc_given": True}

    def test_missing_caps_blocked(self):
        m = load_runner()
        verdict, detail, failures, obs = m.judge([], m.CASES["math_3f"], 0xE000)
        self.assertEqual(verdict, "BLOCKED")

    def test_missing_warm_run_fails(self):
        m = load_runner()
        records = [self._base_cap(), {"tag": "RUN", "cycle": "cold", "reason": "cd_halt_ok", "halt_confirmed": True}]
        verdict, detail, failures, obs = m.judge(records, m.CASES["math_3f"], 0xE000)
        self.assertEqual(verdict, "FAIL")

    def test_short_buffer_fails(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        for r in recs:
            if r.get("tag") == "RUN":
                r["buffer_hex"] = "00" * 16
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("short RAM capture" in f for f in failures))

    def test_invalid_buffer_hex_fails(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        for r in recs:
            if r.get("tag") == "RUN":
                r["buffer_hex"] = "ZZ"
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")

    def test_guard_corruption_fails(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        for r in recs:
            if r.get("tag") == "RUN":
                ram = bytearray(bytes.fromhex(r["buffer_hex"]))
                ram[m.GUARD_COPY_ADDR - m.BUF_BASE] ^= 0xFF
                r["buffer_hex"] = ram.hex()
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("guard region modified" in f for f in failures))

    def test_stack_guard_corruption_fails(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        for r in recs:
            if r.get("tag") == "RUN":
                ram = bytearray(bytes.fromhex(r["buffer_hex"]))
                # corrupt a byte outside active stack window (offset 0 is outside active for depth 5)
                ram[m.POST_STACK_ADDR - m.BUF_BASE] ^= 0x01
                r["buffer_hex"] = ram.hex()
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("stack guard changed" in f for f in failures))

    def test_register_mismatch_fails(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        for r in recs:
            if r.get("tag") == "HIT" and r.get("name") == "bb_after":
                r["a"] = (r.get("a", 0) ^ 0x01) & 0xFF
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")

    def test_bool_after_x_rejected(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        for r in recs:
            if r.get("tag") == "HIT" and r.get("name") == "bb_after":
                r["x"] = False  # bool must not be accepted as int
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("invalid after.x" in f for f in failures))

    def test_halt_confirmed_string_rejected(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        for r in recs:
            if r.get("tag") == "RUN":
                r["halt_confirmed"] = "false"  # truthy string must not pass
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")

    def test_apicall_truncated_rejected(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        recs[1]["apicall_truncated"] = True
        recs[1]["apicall_dropped"] = 1
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("truncated/dropped" in f for f in failures))

    def test_apicall_dropped_nonzero_rejected(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        recs[1]["apicall_dropped"] = 2
        verdict, _, _f, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")

    def test_apicall_dropped_bool_rejected(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        recs[1]["apicall_dropped"] = False
        verdict, _, _f, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")

    def test_apicall_truncated_missing_rejected(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        del recs[1]["apicall_truncated"]
        verdict, _, _f, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")

    def test_unimplemented_stub_normal_pass(self):
        m = load_runner()
        case = m.CASES["unimplemented_02"]
        recs = _make_unimpl_records(m, case, stub=0xE000)
        verdict, detail, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "PASS", (detail, failures))

    def test_unimplemented_jsr_mismatch_rejected(self):
        m = load_runner()
        case = m.CASES["unimplemented_02"]
        recs = _make_unimpl_records(m, case, stub=0xE000)
        for r in recs:
            if r.get("tag") == "APICALL":
                r["stack_check"] = "MISMATCH"
                r["return_matches_caller"] = False
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("JSR return/MPR1" in f for f in failures))

    def test_unimplemented_mpr1_wrong_rejected(self):
        m = load_runner()
        case = m.CASES["unimplemented_02"]
        recs = _make_unimpl_records(m, case, stub=0xE000)
        for r in recs:
            if r.get("tag") == "APICALL":
                r["mpr"] = [0xFF, 0x00, 0, 0, 0, 0, 0, 0]
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")

    def test_apicall_slot_mismatch_fails_return(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        for r in recs:
            if r.get("tag") == "APICALL":
                r["slot"] = case["slot"] + 1  # entry_pc still correct
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("APICALL slot mismatch" in f for f in failures))

    def test_apicall_slot_mismatch_fails_unimplemented(self):
        m = load_runner()
        case = m.CASES["unimplemented_02"]
        recs = _make_unimpl_records(m, case, stub=0xE000)
        for r in recs:
            if r.get("tag") == "APICALL":
                r["slot"] = 0x03  # keep entry_pc for slot 0x02
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("APICALL slot mismatch" in f for f in failures))

    def test_apicall_slot_invalid_type_or_missing_fails(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        for bad in [None, "2", True, False, 2.0, [2]]:
            recs = _make_pass_records(m, case)
            for r in recs:
                if r.get("tag") == "APICALL":
                    if bad is None:
                        r.pop("slot", None)
                    else:
                        r["slot"] = bad
            verdict, _, failures, _ = m.judge(recs, case, 0xE000)
            self.assertEqual(verdict, "FAIL", bad)
            self.assertTrue(any("APICALL slot mismatch" in f for f in failures), (bad, failures))

    def test_zero_apicalls_truncated_reports_diagnostics(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = [r for r in _make_pass_records(m, case) if r.get("tag") != "APICALL"]
        for r in recs:
            if r.get("tag") == "RUN":
                r["apicall_truncated"] = True
                r["apicall_dropped"] = 1
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("expected exactly one payload->BIOS transfer" in f for f in failures))
        self.assertTrue(any("apicall trace truncated/dropped" in f for f in failures))

    def test_zero_apicalls_dropped_reports_diagnostics(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = [r for r in _make_pass_records(m, case) if r.get("tag") != "APICALL"]
        for r in recs:
            if r.get("tag") == "RUN":
                r["apicall_dropped"] = 2
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("expected exactly one payload->BIOS transfer" in f for f in failures))
        self.assertTrue(any("apicall trace truncated/dropped" in f for f in failures))

    def test_multiple_apicalls_truncated_reports_diagnostics(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = _make_pass_records(m, case)
        extras = [dict(r) for r in recs if r.get("tag") == "APICALL"]
        recs = recs + extras
        for r in recs:
            if r.get("tag") == "RUN":
                r["apicall_truncated"] = True
                r["apicall_dropped"] = 1
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("expected exactly one payload->BIOS transfer" in f for f in failures))
        self.assertTrue(any("apicall trace truncated/dropped" in f for f in failures))

    def test_zero_apicalls_clean_trace_still_fails_without_trunc_diag(self):
        m = load_runner()
        case = m.CASES["math_3f"]
        recs = [r for r in _make_pass_records(m, case) if r.get("tag") != "APICALL"]
        verdict, _, failures, _ = m.judge(recs, case, 0xE000)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("expected exactly one payload->BIOS transfer" in f for f in failures))
        self.assertFalse(any("apicall trace truncated/dropped" in f for f in failures))


class TestCaseResultStates(unittest.TestCase):
    def test_non_real_core_results_are_blocked_environment(self):
        m = load_runner()
        results = m.run_cases(real_core=False)
        self.assertEqual(len(results), 5)
        for r in results:
            self.assertEqual(r["status"], "BLOCKED")
            self.assertEqual(r["result_state"], "BLOCKED_ENVIRONMENT")

    def test_run_limit_is_blocked_environment(self):
        m = load_runner()
        def fake_build(folder, name, case):
            raise AssertionError("run-limit case must not build")
        def fake_exec(*args):
            raise AssertionError("run-limit case must not execute")
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            results = m.run_prepared_cases(["math_3f"], Path(td), "p", "b", 0xE000,
                                           fake_exec, 0, 120, fake_build)
        self.assertEqual(results[0]["status"], "BLOCKED")
        self.assertEqual(results[0]["result_state"], "BLOCKED_ENVIRONMENT")

    def test_experimental_image_is_blocked_implementation(self):
        m = load_runner()
        def fake_build(folder, name, case):
            raise AssertionError("blocked case must not build")
        def fake_exec(*args):
            raise AssertionError("blocked case must not execute")
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            results = m.run_prepared_cases(["bankswitch_3f"], Path(td), "p", "b", 0xE000,
                                           fake_exec, 3, 120, fake_build)
        self.assertEqual(results[0]["status"], "BLOCKED")
        self.assertEqual(results[0]["result_state"], "BLOCKED_IMPLEMENTATION")

    def test_case_pass_is_case_level_only(self):
        m = load_runner()
        r = m._case_result("case-x", "PASS")
        self.assertEqual(r["result_state"], "PASS")
        self.assertEqual(r["status"], "PASS")
        self.assertNotIn("genuine_abi_verified", r)
        self.assertNotIn("release_eligible", r)

    def test_unknown_status_never_becomes_pass(self):
        m = load_runner()
        with self.assertRaises(ValueError):
            m._case_result("case-x", "MYSTERY")

    def test_explicit_result_state_must_match_status_classification(self):
        m = load_runner()
        for status, result_state in (("FAIL", "PASS"), ("BLOCKED", "PASS"),
                                     ("PASS", "FAIL")):
            with self.subTest(status=status, result_state=result_state):
                with self.assertRaises(ValueError) as ctx:
                    m._case_result("case-x", status, result_state=result_state)
                self.assertIsInstance(ctx.exception, m.CaseResultError)
        # A consistent explicit state is still accepted.
        r = m._case_result("case-x", "BLOCKED", "BLOCKED_ABI", result_state="BLOCKED_ABI")
        self.assertEqual(r["result_state"], "BLOCKED_ABI")


class TestMainExitCodes(unittest.TestCase):
    def _run_main(self, m, results):
        import io, contextlib
        old = m.run_cases
        m.run_cases = lambda *a, **k: results
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                return m.main([])
        finally:
            m.run_cases = old

    def test_all_pass_returns_zero(self):
        m = load_runner()
        self.assertEqual(self._run_main(m, [{"case": "x", "status": "PASS"}]), 0)

    def test_fail_returns_one(self):
        m = load_runner()
        self.assertEqual(self._run_main(m, [{"case": "x", "status": "FAIL"}]), 1)

    def test_blocked_only_returns_blocked(self):
        m = load_runner()
        self.assertEqual(self._run_main(m, [{"case": "x", "status": "BLOCKED"}]), m.EXIT["BLOCKED"])
