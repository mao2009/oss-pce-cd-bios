"""Host tests for tools/api_path_compare v2 (synthetic fixtures only).

Covers review B1-B4 RED->GREEN: comparison modes, completion tracking,
input-boundary validation, LCS alignment. No media, no emulator.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import api_path_compare as C  # noqa: E402


def ev(seq, slot, kind="entry", **extra):
    d = {"seq": seq, "slot": slot, "kind": kind}
    d.update(extra)
    return d


def cond(**over):
    c = {"bios_variant": "DEV", "scenario": "SYN-A", "core_pin": "b49ae82a",
         "budget_steps": 1000, "initial_state": "cold", "inputs": "none",
         "section": "P2", "method_version": "v2"}
    c.update(over)
    return c


def rec(events, terminal="COMPLETE", **cover):
    return {"condition": cond(**cover), "events": events, "terminal": terminal}


def ret(seq, slot):
    return ev(seq, slot, "return")


class ConditionModeTest(unittest.TestCase):
    """B1: SAME vs CROSS modes, condition types/values/required fields."""

    def test_same_identical_ok(self):
        log = [ev(0, 2), ret(1, 2)]
        res = C.compare(rec(log), rec([dict(e) for e in log]))
        self.assertEqual(res["verdict"], "MATCH")

    def test_same_bios_variant_differs_refused(self):
        log = [ev(0, 2), ret(1, 2)]
        with self.assertRaises(C.Refusal) as ctx:
            C.compare(rec(log), rec(log, bios_variant="COMPAT"))
        self.assertEqual(ctx.exception.verdict, "CONDITION_MISMATCH")

    def test_cross_bios_differs_ok(self):
        log = [ev(0, 2), ret(1, 2)]
        res = C.compare(rec(log), rec([dict(e) for e in log], bios_variant="COMPAT"),
                        mode="CROSS_BIOS_COMPARISON")
        self.assertEqual(res["verdict"], "MATCH")
        self.assertEqual(res["mode"], "CROSS_BIOS_COMPARISON")

    def test_cross_same_bios_refused(self):
        log = [ev(0, 2), ret(1, 2)]
        with self.assertRaises(C.Refusal) as ctx:
            C.compare(rec(log), rec(log), mode="CROSS_BIOS_COMPARISON")
        self.assertEqual(ctx.exception.verdict, "CONDITION_MISMATCH")

    def test_cross_other_field_mismatch_refused(self):
        log = [ev(0, 2), ret(1, 2)]
        with self.assertRaises(C.Refusal) as ctx:
            C.compare(rec(log), rec(log, budget_steps=2000, bios_variant="COMPAT"),
                        mode="CROSS_BIOS_COMPARISON")
        self.assertEqual(ctx.exception.verdict, "CONDITION_MISMATCH")

    def test_unknown_mode_refused(self):
        with self.assertRaises(C.Refusal):
            C.compare(rec([]), rec([]), mode="ANYTHING")

    def test_budget_bool_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.compare(rec([ev(0, 2)], terminal="TRUNCATED"),
                      rec([ev(0, 2)], terminal="TRUNCATED", budget_steps=True))
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_budget_zero_refused(self):
        with self.assertRaises(C.Refusal):
            C.validate_record(rec([ev(0, 2)], terminal="TRUNCATED", budget_steps=0))

    def test_empty_scenario_refused(self):
        with self.assertRaises(C.Refusal):
            C.validate_record(rec([ev(0, 2)], terminal="TRUNCATED", scenario=""))

    def test_hash_like_scenario_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record(rec([ev(0, 2)], terminal="TRUNCATED",
                                  scenario="a" * 64))
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_slash_scenario_refused(self):
        with self.assertRaises(C.Refusal):
            C.validate_record(rec([ev(0, 2)], terminal="TRUNCATED", scenario="rom/A"))

    def test_missing_condition_key_refused(self):
        bad = {"condition": {"bios_variant": "DEV"}, "events": [], "terminal": "EMPTY"}
        with self.assertRaises(C.Refusal):
            C.validate_record(bad)

    def test_condition_not_dict_refused(self):
        with self.assertRaises(C.Refusal):
            C.validate_record({"condition": [], "events": [], "terminal": "EMPTY"})

    def test_top_level_title_contamination(self):
        bad = {"condition": cond(), "events": [], "terminal": "EMPTY", "title": "X"}
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record(bad)
        self.assertEqual(ctx.exception.verdict, "CONTAMINATION")

    def test_top_level_unknown_key_corrupt(self):
        bad = {"condition": cond(), "events": [], "terminal": "EMPTY", "note": "x"}
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record(bad)
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_top_level_list_refused(self):
        with self.assertRaises(C.Refusal):
            C.validate_record([1, 2])


class CompletionTest(unittest.TestCase):
    """B2: completion vs structural agreement, anomaly classes."""

    def test_identical_timeout_is_timeout(self):
        log = [ev(0, 2), ev(1, 2, "timeout")]
        res = C.compare(rec(log, terminal="TIMEOUT"), rec([dict(e) for e in log], terminal="TIMEOUT"))
        self.assertEqual(res["verdict"], "TIMEOUT")
        self.assertIn("TIMEOUT", {d["class"] for d in res["diffs"]})

    def test_repro_timeout_never_stable(self):
        log = [ev(0, 2), ev(1, 2, "timeout")]
        res = C.reproducibility([rec(log, terminal="TIMEOUT"), rec([dict(e) for e in log], terminal="TIMEOUT")])
        self.assertEqual(res["verdict"], "TIMEOUT")

    def test_entry_only_never_match(self):
        log = [ev(0, 2)]
        res = C.compare(rec(log, terminal="TRUNCATED"), rec([dict(e) for e in log], terminal="TRUNCATED"))
        self.assertNotEqual(res["verdict"], "MATCH")
        self.assertEqual(res["verdict"], "PARTIAL")
        self.assertIn("INCOMPLETE_CALL", {d["class"] for d in res["diffs"]})

    def test_entry_only_repro_not_stable(self):
        log = [ev(0, 2)]
        res = C.reproducibility([rec(log, terminal="TRUNCATED"), rec([dict(e) for e in log], terminal="TRUNCATED")])
        self.assertNotEqual(res["verdict"], "STABLE")

    def test_return_before_entry_orphan(self):
        log = [ret(0, 2)]
        comp = C.completion(C.normalize(log))
        self.assertEqual(comp["state"], "ORPHAN_RETURN")
        res = C.compare(rec(log, terminal="TRUNCATED"), rec([dict(e) for e in log], terminal="TRUNCATED"))
        self.assertEqual(res["verdict"], "ANOMALY")
        self.assertIn("ORPHAN_RETURN", {d["class"] for d in res["diffs"]})

    def test_crossed_return(self):
        log = [ev(0, 2), ev(1, 3), ret(2, 2)]
        comp = C.completion(C.normalize(log))
        self.assertEqual(comp["state"], "CROSSED_RETURN")
        res = C.compare(rec(log, terminal="TRUNCATED"), rec([dict(e) for e in log], terminal="TRUNCATED"))
        self.assertEqual(res["verdict"], "ANOMALY")

    def test_proper_nesting_complete(self):
        log = [ev(0, 2), ev(1, 3), ret(2, 3), ret(3, 2)]
        res = C.compare(rec(log), rec([dict(e) for e in log]))
        self.assertEqual(res["verdict"], "MATCH")
        self.assertEqual(res["base"]["completion"]["max_depth"], 2)

    def test_tailcall_closes_current(self):
        log = [ev(0, 2), ev(1, 3, "tailcall"), ret(2, 3)]
        comp = C.completion(C.normalize(log))
        self.assertEqual(comp["state"], "COMPLETE")
        res = C.compare(rec(log), rec([dict(e) for e in log]))
        self.assertEqual(res["verdict"], "MATCH")

    def test_tailcall_open_is_incomplete(self):
        log = [ev(0, 2), ev(1, 3, "tailcall")]
        comp = C.completion(C.normalize(log))
        self.assertEqual(comp["state"], "INCOMPLETE")

    def test_section_boundary_truncated_partial(self):
        log = [ev(0, 2, section="P2"), ev(1, 3, section="P3")]
        res = C.compare(rec(log, terminal="TRUNCATED"), rec([dict(e) for e in log], terminal="TRUNCATED"))
        self.assertEqual(res["verdict"], "PARTIAL")

    def test_empty_verdict(self):
        res = C.compare(rec([], terminal="EMPTY"), rec([], terminal="EMPTY"))
        self.assertEqual(res["verdict"], "EMPTY")

    def test_empty_with_events_corrupt(self):
        with self.assertRaises(C.Refusal):
            C.validate_record({"condition": cond(), "events": [ev(0, 2)], "terminal": "EMPTY"})

    def test_complete_with_timeout_event_corrupt(self):
        with self.assertRaises(C.Refusal):
            C.validate_record(rec([ev(0, 2), ev(1, 2, "timeout")], terminal="COMPLETE"))

    def test_timeout_without_timeout_event_corrupt(self):
        with self.assertRaises(C.Refusal):
            C.validate_record(rec([ev(0, 2)], terminal="TIMEOUT"))

    def test_different_terminals_timeout(self):
        good = [ev(0, 2), ret(1, 2)]
        bad = [ev(0, 2), ev(1, 2, "timeout")]
        res = C.compare(rec(good), rec(bad, terminal="TIMEOUT"))
        self.assertEqual(res["verdict"], "TIMEOUT")

    def test_complete_vs_truncated_partial(self):
        good = [ev(0, 2), ret(1, 2)]
        part = [ev(0, 2)]
        res = C.compare(rec(good), rec(part, terminal="TRUNCATED"))
        self.assertEqual(res["verdict"], "PARTIAL")

    def test_stable_needs_all_complete_and_match(self):
        good = [ev(0, 2), ret(1, 2)]
        r = [rec([dict(e) for e in good]) for _ in range(3)]
        res = C.reproducibility(r)
        self.assertEqual(res["verdict"], "STABLE")
        self.assertEqual(res["stable_prefix"], 2)

    def test_repro_mixed_terminals_partial(self):
        good = [ev(0, 2), ret(1, 2)]
        part = [ev(0, 2)]
        res = C.reproducibility([rec(good), rec(good), rec(part, terminal="TRUNCATED")])
        self.assertEqual(res["verdict"], "PARTIAL")

    def test_repro_condition_per_run_checked(self):
        good = [ev(0, 2), ret(1, 2)]
        with self.assertRaises(C.Refusal) as ctx:
            C.reproducibility([rec(good), rec(good, budget_steps=9)])
        self.assertEqual(ctx.exception.verdict, "CONDITION_MISMATCH")

    def test_flaky_marks_seqs(self):
        good = [ev(0, 2), ret(1, 2)]
        bad = [ev(0, 3), ret(1, 3)]
        res = C.reproducibility([rec(good), rec([dict(e) for e in good]), rec(bad)])
        self.assertEqual(res["verdict"], "FLAKY")
        self.assertIn(0, res["flaky_seqs"])


class BoundaryTest(unittest.TestCase):
    """B3: every input boundary validated, fixed diagnostics, no file on refusal."""

    def test_nested_object_in_regs_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([{"seq": 0, "slot": 2, "kind": "entry", "regs": {"a": {"x": 1}}}])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_mpr_wrong_length(self):
        with self.assertRaises(C.Refusal):
            C.normalize([ev(0, 2, mpr=[0] * 7)])

    def test_mpr_string_element(self):
        with self.assertRaises(C.Refusal):
            C.normalize([ev(0, 2, mpr=[0] * 7 + ["0"])])

    def test_mpr_bool_element(self):
        with self.assertRaises(C.Refusal):
            C.normalize([ev(0, 2, mpr=[0] * 7 + [True])])

    def test_mpr_out_of_range(self):
        with self.assertRaises(C.Refusal):
            C.normalize([ev(0, 2, mpr=[0] * 7 + [256])])

    def test_regs_bool_value(self):
        with self.assertRaises(C.Refusal):
            C.normalize([ev(0, 2, regs={"a": True})])

    def test_slot_bool(self):
        with self.assertRaises(C.Refusal):
            C.normalize([ev(0, True)])

    def test_seq_bool(self):
        with self.assertRaises(C.Refusal):
            C.normalize([{"seq": False, "slot": 2, "kind": "entry"}])

    def test_kind_list_no_typeerror(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([{"seq": 0, "slot": 2, "kind": ["entry"]}])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_terminal_list_refused_not_typeerror(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record({"condition": cond(), "events": [], "terminal": []})
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_terminal_dict_refused_not_typeerror(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record({"condition": cond(), "events": [], "terminal": {}})
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_terminal_none_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record({"condition": cond(), "events": [], "terminal": None})
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_loads_strict_rejects_top_level_duplicate(self):
        with self.assertRaises(ValueError):
            C.loads_strict('{"terminal": "EMPTY", "terminal": "COMPLETE"}')

    def test_loads_strict_rejects_nested_duplicate(self):
        with self.assertRaises(ValueError):
            C.loads_strict('{"regs": {"a": 1, "a": 2}}')

    def test_loads_strict_accepts_valid(self):
        doc = C.loads_strict(json.dumps(rec([], terminal="EMPTY")))
        self.assertEqual(doc["terminal"], "EMPTY")

    def test_cli_duplicate_keys_fixed_diagnostic_output_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            out.write_text("PREVIOUS", encoding="utf-8")
            before = out.stat().st_mtime_ns
            time.sleep(0.02)
            base.write_text('{"condition": ' + json.dumps(cond())
                            + ', "events": [], "terminal": "EMPTY", "terminal": "COMPLETE"}',
                            encoding="utf-8")
            obs.write_text(json.dumps(rec([], terminal="EMPTY")), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "REFUSED CORRUPT\n")
            self.assertEqual(out.read_text(encoding="utf-8"), "PREVIOUS")
            self.assertEqual(out.stat().st_mtime_ns, before)

    def test_cli_nested_duplicate_keys_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            base.write_text('{"condition": ' + json.dumps(cond())
                            + ', "events": [{"seq": 0, "slot": 2, "kind": "entry",'
                            + ' "regs": {"a": 1, "a": 2}}], "terminal": "TRUNCATED"}',
                            encoding="utf-8")
            obs.write_text(json.dumps(rec([ev(0, 2)], terminal="TRUNCATED")), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "REFUSED CORRUPT\n")
            self.assertFalse(out.exists())

    def test_cli_duplicate_condition_hides_contamination_refused(self):
        # First "condition" carries a forbidden key; plain json.loads would
        # keep only the second (clean) value and bypass the scan.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            dirty = json.dumps(dict(cond(), title="X"))
            clean = json.dumps(cond())
            base.write_text('{"condition": ' + dirty + ', "condition": ' + clean
                            + ', "events": [], "terminal": "EMPTY"}', encoding="utf-8")
            obs.write_text(json.dumps(rec([], terminal="EMPTY")), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "REFUSED CORRUPT\n")
            self.assertFalse(out.exists())

    def test_kind_unknown(self):
        with self.assertRaises(C.Refusal):
            C.normalize([{"seq": 0, "slot": 2, "kind": "jump"}])

    def test_top_level_forbidden_title(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record({"condition": cond(), "events": [], "terminal": "EMPTY", "title": "X"})
        self.assertEqual(ctx.exception.verdict, "CONTAMINATION")

    def test_nested_forbidden_trace(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([{"seq": 0, "slot": 2, "kind": "entry", "regs": {"a": 1, "trace": []}}])
        self.assertEqual(ctx.exception.verdict, "CONTAMINATION")

    def test_oversized_log_refused(self):
        big = [ev(i, 2) for i in range(C.MAX_EVENTS + 1)]
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize(big)
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_timeout_not_last_corrupt(self):
        with self.assertRaises(C.Refusal):
            C.normalize([ev(0, 2, "timeout"), ev(1, 3)])

    def test_cli_invalid_json_fixed_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            good = Path(tmp) / "good.json"
            out = Path(tmp) / "out.json"
            bad.write_text("{not json", encoding="utf-8")
            good.write_text(json.dumps(rec([ev(0, 2)], terminal="TRUNCATED")), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(bad), "--obs", str(good), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "REFUSED CORRUPT\n")
            self.assertFalse(out.exists())

    def test_cli_stderr_has_no_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            base.write_text(json.dumps({"condition": cond(), "events": [{"seq": 0}],
                                        "terminal": "COMPLETE"}), encoding="utf-8")
            obs.write_text(json.dumps(rec([ev(0, 2)], terminal="TRUNCATED")), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertNotIn(str(tmp), proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(proc.stderr, "REFUSED CORRUPT\n")

    def test_cli_refusal_keeps_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            out.write_text("PREVIOUS", encoding="utf-8")
            before = out.stat().st_mtime_ns
            time.sleep(0.02)
            base.write_text(json.dumps({"condition": cond(), "events": [ev(0, 2)],
                                        "terminal": "COMPLETE"}), encoding="utf-8")
            obs.write_text("[]", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(out.read_text(encoding="utf-8"), "PREVIOUS")
            self.assertEqual(out.stat().st_mtime_ns, before)

    def test_cli_cross_mode_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = [ev(0, 2), ret(1, 2)]
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            base.write_text(json.dumps(rec(log)), encoding="utf-8")
            obs.write_text(json.dumps(rec(log, bios_variant="COMPAT")), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out),
                                   "--mode", "CROSS_BIOS_COMPARISON"],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(out.read_text())["verdict"], "MATCH")


class AlignmentTest(unittest.TestCase):
    """B4: insertion/deletion/substitution/order classification."""

    def pair(self, base, obs, **kw):
        kw.setdefault("mode", "SAME_BIOS_REPRODUCIBILITY")
        return C.compare(rec(base), rec(obs), **kw)

    def test_head_missing(self):
        base = [ev(0, 2), ret(1, 2), ev(2, 3), ret(3, 3)]
        obs = [ev(0, 2), ret(1, 2)]
        res = self.pair(base, [dict(e) for e in obs])
        missing = [d for d in res["diffs"] if d["class"] == "MISSING_EVENT"]
        self.assertEqual(len(missing), 2)
        self.assertEqual(res["first_divergence"]["class"], "MISSING_EVENT")

    def test_middle_missing(self):
        base = [ev(0, 2), ret(1, 2), ev(2, 3), ret(3, 3)]
        obs = [ev(0, 2), ret(1, 2)]
        res = self.pair(base, obs)
        self.assertEqual(res["verdict"], "DIFFER")

    def test_middle_insertion(self):
        base = [ev(0, 2), ret(1, 2)]
        obs = [ev(0, 2), ev(1, 5, "irq"), ret(2, 2)]
        res = self.pair(base, obs)
        kinds = {d["class"] for d in res["diffs"]}
        self.assertIn("EXTRA_EVENT", kinds)
        self.assertIn("IRQ_INTERLEAVE", kinds)

    def test_tail_insertion(self):
        base = [ev(0, 2), ret(1, 2)]
        obs = [ev(0, 2), ret(1, 2), ev(2, 3), ret(3, 3)]
        res = self.pair(base, obs)
        extra = [d for d in res["diffs"] if d["class"] == "EXTRA_EVENT"]
        self.assertEqual(len(extra), 2)

    def test_head_insertion(self):
        base = [ev(0, 2), ret(1, 2)]
        obs = [ev(0, 9), ret(1, 9), ev(2, 2), ret(3, 2)]
        res = self.pair(base, obs)
        extra = [d for d in res["diffs"] if d["class"] == "EXTRA_EVENT"]
        self.assertEqual(len(extra), 2)

    def test_repeated_call_count_diff(self):
        base = [ev(0, 0, "irq"), ev(1, 0, "irq"), ev(2, 0, "irq")]
        obs = [ev(0, 0, "irq")]
        res = self.pair(base, obs)
        reps = [d for d in res["diffs"] if d["class"] == "REPEAT_COUNT"]
        self.assertEqual(len(reps), 1)
        self.assertEqual(reps[0]["missing"], 2)

    def test_adjacent_swap_single(self):
        base = [ev(0, 2), ret(1, 2), ev(2, 3), ret(3, 3)]
        obs = [ev(0, 3), ret(1, 3), ev(2, 2), ret(3, 2)]
        res = self.pair(base, obs)
        swaps = [d for d in res["diffs"] if d["class"] == "ORDER_SWAP"]
        self.assertEqual(len(swaps), 1)
        self.assertEqual(res["first_divergence"]["class"], "ORDER_SWAP")

    def test_substitution_same_kind(self):
        base = [ev(0, 2), ret(1, 2)]
        obs = [ev(0, 3), ret(1, 3)]
        res = self.pair(base, obs)
        subs = [d for d in res["diffs"] if d["class"] == "SLOT_MISMATCH"]
        self.assertEqual(len(subs), 2)

    def test_same_api_nesting_depth_diff(self):
        base = [ev(0, 2), ev(1, 2), ret(2, 2), ret(3, 2)]
        obs = [ev(0, 2), ret(1, 2)]
        res = self.pair(base, obs)
        nest = [d for d in res["diffs"] if d["class"] == "NEST"]
        self.assertEqual(len(nest), 1)
        self.assertEqual((nest[0]["depth_base"], nest[0]["depth_obs"]), (2, 1))

    def test_multiple_simultaneous_diffs(self):
        base = [ev(0, 2), ret(1, 2), ev(2, 3), ret(3, 3)]
        obs = [ev(0, 4), ret(1, 4), ev(2, 2), ev(3, 5, "irq"), ret(4, 2)]
        res = self.pair(base, obs)
        self.assertEqual(res["verdict"], "DIFFER")
        self.assertGreaterEqual(len(res["diffs"]), 3)

    def test_scope_declared_and_match_is_path_only(self):
        log = [{"seq": 0, "slot": 2, "kind": "entry", "regs": {"a": 1}, "mpr": [0] * 8},
               {"seq": 1, "slot": 2, "kind": "return", "regs": {"a": 99}, "mpr": [1] * 8}]
        res = self.pair(log, [dict(e) for e in log])
        self.assertEqual(res["verdict"], "MATCH")
        self.assertIn("not ABI equivalence", res["scope"])
        self.assertIn("not compared", res["scope"])
        self.assertNotIn('"regs"', json.dumps(res))

    def test_b4_review_example_resync(self):
        # base entry/return(2),entry/return(3) vs obs entry/return(3):
        # must report the missing (2) call, not a wrong substitution.
        base = [ev(0, 2), ret(1, 2), ev(2, 3), ret(3, 3)]
        obs = [ev(0, 3), ret(1, 3)]
        res = self.pair(base, obs)
        missing = [d for d in res["diffs"] if d["class"] == "MISSING_EVENT"]
        self.assertTrue(any(d["slot"] == 2 for d in missing))
        subs = [d for d in res["diffs"] if d["class"] == "SLOT_MISMATCH"]
        self.assertEqual(subs, [])


class AggregateTest(unittest.TestCase):
    def test_states_distinguished(self):
        runs = {
            "P0": rec([ev(0, 2), ret(1, 2)], section="P0"),
            "P1": rec([], terminal="EMPTY", section="P1"),
            "P2": rec([ev(0, 3)], terminal="TRUNCATED", section="P2"),
            "P3": rec([ev(0, 4), ev(1, 4, "timeout")], terminal="TIMEOUT", section="P3"),
        }
        res = C.aggregate(runs)
        states = res["section_states"]
        self.assertEqual(states["P0"]["state"], "COMPLETE")
        self.assertEqual(states["P1"]["state"], "EMPTY")
        self.assertEqual(states["P2"]["state"], "PARTIAL")
        self.assertEqual(states["P3"]["state"], "TIMEOUT")
        self.assertIn("P4", res["unobserved_sections"])
        by_slot = {r["slot"]: r for r in res["slots"]}
        self.assertEqual(by_slot[3]["by_state"], {"PARTIAL": 1})

    def test_section_key_mismatch_refused(self):
        mismatched = {"condition": cond(section="P2"),
                        "events": [ev(0, 2), ret(1, 2)], "terminal": "COMPLETE"}
        with self.assertRaises(C.Refusal):
            C.aggregate({"P0": mismatched})

    def test_unknown_section_refused(self):
        with self.assertRaises(C.Refusal):
            C.aggregate({"PX": rec([], terminal="EMPTY")})


class R2RegressionTest(unittest.TestCase):
    """R2-1 timeout/terminal contradiction, R2-2 section-crossing upgrade refusal."""

    def test_timeout_event_with_budget_refused(self):
        log = [ev(0, 2), ev(1, 2, "timeout")]
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record(rec(log, terminal="BUDGET"))
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_timeout_event_with_truncated_refused(self):
        log = [ev(0, 2), ev(1, 2, "timeout")]
        with self.assertRaises(C.Refusal) as ctx:
            C.validate_record(rec(log, terminal="TRUNCATED"))
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_balanced_timeout_never_match(self):
        log = [ev(0, 2), ret(1, 2), ev(2, 2, "timeout")]
        res = C.compare(rec(log, terminal="TIMEOUT"), rec([dict(e) for e in log], terminal="TIMEOUT"))
        self.assertEqual(res["verdict"], "TIMEOUT")
        rep = C.reproducibility([rec(log, terminal="TIMEOUT"), rec([dict(e) for e in log], terminal="TIMEOUT")])
        self.assertEqual(rep["verdict"], "TIMEOUT")

    def test_section_crossing_complete_refused(self):
        log = [ev(0, 2, section="P2"), ev(1, 2, "return", section="P3")]
        bad = rec(log, terminal="COMPLETE")
        with self.assertRaises(C.Refusal):
            C.validate_record(bad)
        with self.assertRaises(C.Refusal):
            C.compare(bad, {"condition": dict(bad["condition"]), "events": [dict(e) for e in log], "terminal": "COMPLETE"})
        with self.assertRaises(C.Refusal):
            C.reproducibility([bad, bad])
        with self.assertRaises(C.Refusal):
            C.aggregate({"P2": bad})

    def test_section_crossing_truncated_stays_partial(self):
        log = [ev(0, 2, section="P2"), ev(1, 2, "return", section="P3")]
        res = C.compare(rec(log, terminal="TRUNCATED"), rec([dict(e) for e in log], terminal="TRUNCATED"))
        self.assertEqual(res["verdict"], "PARTIAL")

    def test_consistent_sections_complete_match(self):
        log = [ev(0, 2, section="P2"), ev(1, 2, "return", section="P2")]
        res = C.compare(rec(log), rec([dict(e) for e in log]))
        self.assertEqual(res["verdict"], "MATCH")


class ExactAlignmentR23Test(unittest.TestCase):
    """R2-3: exact LCS minimality (no SequenceMatcher), cap, safe fallback."""

    def pair(self, base, obs, **kw):
        kw.setdefault("mode", "SAME_BIOS_REPRODUCIBILITY")
        return C.compare(rec(base), rec(obs), **kw)

    def expand_slots(self, slots):
        evs = []
        seq = 0
        for sl in slots:
            evs.append(ev(seq, sl, "entry"))
            seq += 1
            evs.append(ret(seq, sl))
            seq += 1
        return evs

    def lcs_len(self, a, b):
        m, n = len(a), len(b)
        prev = [0] * (n + 1)
        for i in range(1, m + 1):
            cur = [0] * (n + 1)
            for j in range(1, n + 1):
                if a[i - 1] == b[j - 1]:
                    cur[j] = prev[j - 1] + 1
                else:
                    cur[j] = cur[j - 1] if cur[j - 1] > prev[j] else prev[j]
            prev = cur
        return prev[n]

    def edit_ops(self, res):
        missing = sum(1 for d in res["diffs"] if d["class"] == "MISSING_EVENT")
        extra = sum(1 for d in res["diffs"] if d["class"] == "EXTRA_EVENT")
        subs = sum(1 for d in res["diffs"] if d["class"] == "SLOT_MISMATCH")
        return missing + extra + 2 * subs

    def test_r23_repro_is_minimal(self):
        # R2-3 repro: base slots [0,1,0] vs obs [1,2,0] as entry/return pairs.
        # True LCS is 4 events (slot-1 pair + trailing slot-0 pair).
        base = self.expand_slots([0, 1, 0])
        obs = self.expand_slots([1, 2, 0])
        a = C._signatures(base)
        b = C._signatures(obs)
        self.assertEqual(self.lcs_len(a, b), 4)
        res = self.pair(base, obs)
        self.assertEqual(res["verdict"], "DIFFER")
        # Minimal insert+delete cost is 12 - 2*4 = 4.
        self.assertEqual(self.edit_ops(res), 4)
        missing = [d for d in res["diffs"] if d["class"] == "MISSING_EVENT"]
        extra = [d for d in res["diffs"] if d["class"] == "EXTRA_EVENT"]
        self.assertEqual(len(missing), 2)
        self.assertEqual(len(extra), 2)
        self.assertTrue(all(d["slot"] == 0 for d in missing))
        self.assertTrue(all(d["slot"] == 2 for d in extra))
        self.assertEqual([d for d in res["diffs"]
                          if d["class"] == "SLOT_MISMATCH"], [])
        # Shared slot-1 pair must not be reported missing/extra.
        self.assertFalse(any(d.get("slot") == 1 and d["class"] in
                             ("MISSING_EVENT", "EXTRA_EVENT")
                             for d in res["diffs"]))
        self.assertIn("exact-minimal", res["alignment"])

    def test_head_drop_is_minimal(self):
        base = self.expand_slots([9, 2])
        obs = self.expand_slots([2])
        res = self.pair(base, obs)
        missing = [d for d in res["diffs"] if d["class"] == "MISSING_EVENT"]
        self.assertEqual(len(missing), 2)
        self.assertTrue(all(d["slot"] == 9 for d in missing))
        self.assertEqual(self.edit_ops(res), 2)

    def test_middle_drop_is_minimal(self):
        base = self.expand_slots([2, 9, 3])
        obs = self.expand_slots([2, 3])
        res = self.pair(base, obs)
        missing = [d for d in res["diffs"] if d["class"] == "MISSING_EVENT"]
        self.assertEqual(len(missing), 2)
        self.assertTrue(all(d["slot"] == 9 for d in missing))
        self.assertEqual([d for d in res["diffs"]
                          if d["class"] == "SLOT_MISMATCH"], [])

    def test_tail_drop_is_minimal(self):
        base = self.expand_slots([2, 9])
        obs = self.expand_slots([2])
        res = self.pair(base, obs)
        missing = [d for d in res["diffs"] if d["class"] == "MISSING_EVENT"]
        self.assertEqual(len(missing), 2)
        self.assertTrue(all(d["slot"] == 9 for d in missing))

    def test_head_middle_tail_inserts_minimal(self):
        base = self.expand_slots([2])
        obs_head = self.expand_slots([9, 2])
        res = self.pair(base, obs_head)
        self.assertEqual(len([d for d in res["diffs"]
                              if d["class"] == "EXTRA_EVENT"]), 2)
        self.assertEqual(self.edit_ops(res), 2)
        base2 = self.expand_slots([2, 3])
        obs_mid = [ev(0, 2), ret(1, 2), ev(2, 9), ret(3, 9),
                   ev(4, 3), ret(5, 3)]
        res = self.pair(base2, obs_mid)
        extra = [d for d in res["diffs"] if d["class"] == "EXTRA_EVENT"]
        self.assertEqual(len(extra), 2)
        self.assertTrue(all(d["slot"] == 9 for d in extra))
        obs_tail = self.expand_slots([2, 9])
        res = self.pair(base, obs_tail)
        self.assertEqual(len([d for d in res["diffs"]
                              if d["class"] == "EXTRA_EVENT"]), 2)

    def test_substitution_kinds(self):
        base = [ev(0, 2), ret(1, 2)]
        obs = [ev(0, 3), ret(1, 3)]
        res = self.pair(base, obs)
        self.assertEqual(len([d for d in res["diffs"]
                              if d["class"] == "SLOT_MISMATCH"]), 2)
        # Different kinds pair as MISSING+EXTRA, not SLOT_MISMATCH.
        base2 = [ev(0, 2), ret(1, 2)]
        obs2 = [ev(0, 2, "irq"), ev(1, 2, "irq")]
        res2 = self.pair(base2, obs2)
        self.assertEqual([d for d in res2["diffs"]
                          if d["class"] == "SLOT_MISMATCH"], [])
        classes = {d["class"] for d in res2["diffs"]}
        self.assertIn("MISSING_EVENT", classes)
        self.assertIn("EXTRA_EVENT", classes)

    def test_order_swap_stays_exact(self):
        base = [ev(0, 2), ret(1, 2), ev(2, 3), ret(3, 3)]
        obs = [ev(0, 3), ret(1, 3), ev(2, 2), ret(3, 2)]
        res = self.pair(base, obs)
        swaps = [d for d in res["diffs"] if d["class"] == "ORDER_SWAP"]
        self.assertEqual(len(swaps), 1)
        self.assertFalse(any(d["class"] in ("MISSING_EVENT", "EXTRA_EVENT",
                                              "SLOT_MISMATCH")
                             for d in res["diffs"]))

    def test_repeat_count_and_multiple_optimals(self):
        base = [ev(0, 0, "irq"), ev(1, 0, "irq"), ev(2, 0, "irq")]
        obs = [ev(0, 0, "irq")]
        res = self.pair(base, obs)
        reps = [d for d in res["diffs"] if d["class"] == "REPEAT_COUNT"]
        self.assertEqual(len(reps), 1)
        self.assertEqual(reps[0]["missing"], 2)
        # Multiple optimals: [5,6,5] vs [6,5,6] (irq) has LCS 2 either way;
        # minimal insert+delete cost is 6 - 2*2 = 2 and the comparator must
        # realise one of the minimal scripts (deterministic, exact length).
        b2 = [ev(0, 5, "irq"), ev(1, 6, "irq"), ev(2, 5, "irq")]
        o2 = [ev(0, 6, "irq"), ev(1, 5, "irq"), ev(2, 6, "irq")]
        a = C._signatures(b2)
        b = C._signatures(o2)
        self.assertEqual(self.lcs_len(a, b), 2)
        res2 = self.pair(b2, o2)
        self.assertEqual(res2["verdict"], "DIFFER")
        self.assertEqual(self.edit_ops(res2), 2)
        self.assertIn("exact-minimal", res2["alignment"])

    def test_no_difflib_dependency(self):
        import inspect
        src = inspect.getsource(C)
        self.assertNotIn("import difflib", src)
        self.assertNotIn("SequenceMatcher", src)

    def test_large_identical_is_exact_match(self):
        n = 20000
        big = [ev(i, 0, "irq") for i in range(n)]
        start = time.monotonic()
        res = self.pair([dict(e) for e in big], [dict(e) for e in big])
        elapsed = time.monotonic() - start
        self.assertEqual(res["verdict"], "MATCH")
        self.assertEqual(res["diffs"], [])
        self.assertIn("exact-minimal", res["alignment"])
        self.assertLess(elapsed, 5.0)

    def test_large_pure_tail_insert_exact_without_dp(self):
        n = 20000
        big = [ev(i, 0, "irq") for i in range(n)]
        longer = [dict(e) for e in big] + [ev(n, 0, "irq")]
        start = time.monotonic()
        res = self.pair([dict(e) for e in big], longer)
        elapsed = time.monotonic() - start
        self.assertEqual(res["verdict"], "DIFFER")
        extra = [d for d in res["diffs"] if d["class"] == "EXTRA_EVENT"]
        self.assertEqual(len(extra), 1)
        self.assertNotIn("ALIGNMENT_CAPPED",
                         {d["class"] for d in res["diffs"]})
        self.assertLess(elapsed, 5.0)

    def test_complexity_cap_is_safe_never_success(self):
        n = 20000
        base = [ev(i, 0, "irq") for i in range(n)]
        obs = [ev(i, 1, "irq") for i in range(n)]
        self.assertGreater(len(base) * len(obs), C.MAX_ALIGN_CELLS)
        start = time.monotonic()
        res = self.pair(base, obs)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 5.0)
        self.assertNotEqual(res["verdict"], "MATCH")
        self.assertEqual(res["verdict"], "DIFFER")
        classes = {d["class"] for d in res["diffs"]}
        self.assertIn("ALIGNMENT_CAPPED", classes)
        self.assertIn("NOT established", res["alignment"])
        self.assertEqual(res["first_divergence"]["class"],
                         "ALIGNMENT_CAPPED")
        # Capped comparisons never report success via reproducibility either.
        rep = C.reproducibility([rec([dict(e) for e in base]),
                                 rec([dict(e) for e in base])])
        self.assertEqual(rep["verdict"], "STABLE")
        with self.assertRaises(C.Refusal):
            C.compare(rec(base), rec(obs, budget_steps=9999))

    def test_capped_differ_never_stable_in_reproducibility(self):
        # F1: ALIGNMENT_CAPPED markers carry no sequence keys, but a
        # pairwise DIFFER must still forbid STABLE.
        n = 20000
        base = [ev(i, 0, "irq") for i in range(n)]
        obs = [ev(i, 1, "irq") for i in range(n)]
        res = self.pair(base, obs)
        self.assertEqual(res["verdict"], "DIFFER")
        rep = C.reproducibility([rec([dict(e) for e in base]),
                                 rec([dict(e) for e in obs])])
        self.assertNotEqual(rep["verdict"], "STABLE")
        self.assertEqual(rep["verdict"], "FLAKY")
        # Seq-less FLAKY carries no flaky seqs; the stable prefix must be
        # the true common prefix (0 here), not the full event count.
        self.assertEqual(rep["flaky_seqs"], [])
        self.assertEqual(rep["stable_prefix"], 0)


if __name__ == "__main__":
    unittest.main()
