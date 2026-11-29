"""Host tests for tools/api_path_compare.py (synthetic fixtures only, no media).

Each test builds synthetic structural event logs in memory. No ./rom/ access,
no emulator, no commercial data. Refusal paths (CONTAMINATION,
CONDITION_MISMATCH, CORRUPT) are负例: the comparator must refuse instead of
comparing, and the CLI must not create or update the output file on refusal.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import api_path_compare as C  # noqa: E402


def ev(seq, slot, kind="entry"):
    return {"seq": seq, "slot": slot, "kind": kind}


COND = {"bios_variant": "DEV", "budget_steps": 1000, "mode": "synthetic", "section": "P2"}
COND_OTHER = {"bios_variant": "DEV", "budget_steps": 2000, "mode": "synthetic", "section": "P2"}


class NormalizeTest(unittest.TestCase):
    def test_valid_passthrough(self):
        self.assertEqual(C.normalize([ev(0, 2), ev(1, 3, "return")]),
                         [ev(0, 2), ev(1, 3, "return")])

    def test_empty_is_empty_not_success(self):
        self.assertEqual(C.normalize([]), [])
        desc = C.describe([])
        self.assertTrue(desc["empty"])

    def test_duplicate_seq_corrupt(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([ev(0, 2), ev(0, 3)])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_sparse_seq_corrupt(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([ev(0, 2), ev(2, 3)])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_bad_slot_corrupt(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([ev(0, 81)])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_unknown_key_corrupt(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([{"seq": 0, "slot": 2, "kind": "entry", "bogus": 1}])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_contamination_title_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([{"seq": 0, "slot": 2, "kind": "entry", "title": "X"}])
        self.assertEqual(ctx.exception.verdict, "CONTAMINATION")

    def test_contamination_nested_hash_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([{"seq": 0, "slot": 2, "kind": "entry",
                           "regs": {"a": 1, "sha256": "abc"}}])
        self.assertEqual(ctx.exception.verdict, "CONTAMINATION")

    def test_contamination_dump_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.normalize([{"seq": 0, "slot": 2, "kind": "entry", "dump": "00ff"}])
        self.assertEqual(ctx.exception.verdict, "CONTAMINATION")


class CompareTest(unittest.TestCase):
    def test_identical_match(self):
        log = [ev(0, 2), ev(1, 2, "return")]
        res = C.compare(log, [dict(e) for e in log], COND, dict(COND))
        self.assertEqual(res["verdict"], "MATCH")
        self.assertEqual(res["diffs"], [])
        self.assertIsNone(res["first_divergence"])

    def test_missing_event(self):
        res = C.compare([ev(0, 2), ev(1, 3)], [ev(0, 2)], COND, dict(COND))
        self.assertEqual(res["verdict"], "DIFFER")
        self.assertEqual(res["first_divergence"]["class"], "MISSING_EVENT")
        self.assertEqual(res["first_divergence"]["slot"], 3)

    def test_extra_event(self):
        res = C.compare([ev(0, 2)], [ev(0, 2), ev(1, 3)], COND, dict(COND))
        self.assertEqual(res["first_divergence"]["class"], "EXTRA_EVENT")

    def test_order_swap_single_diff(self):
        base = [ev(0, 2), ev(1, 3)]
        obs = [ev(0, 3), ev(1, 2)]
        res = C.compare(base, obs, COND, dict(COND))
        swaps = [d for d in res["diffs"] if d["class"] == "ORDER_SWAP"]
        self.assertEqual(len(swaps), 1)
        self.assertEqual(res["first_divergence"]["class"], "ORDER_SWAP")

    def test_slot_mismatch(self):
        res = C.compare([ev(0, 2)], [ev(0, 3)], COND, dict(COND))
        self.assertEqual(res["first_divergence"]["class"], "SLOT_MISMATCH")
        self.assertEqual(res["first_divergence"]["slot_base"], 2)
        self.assertEqual(res["first_divergence"]["slot_obs"], 3)

    def test_incomplete_call(self):
        base = [ev(0, 2), ev(1, 2, "return")]
        obs = [ev(0, 2)]
        res = C.compare(base, obs, COND, dict(COND))
        kinds = {d["class"] for d in res["diffs"]}
        self.assertIn("INCOMPLETE_CALL", kinds)

    def test_nested_depth_reported(self):
        nested = [ev(0, 2), ev(1, 3), ev(2, 3, "return"), ev(3, 2, "return")]
        flat = [ev(0, 2), ev(1, 2, "return"), ev(2, 3), ev(3, 3, "return")]
        res = C.compare(nested, [dict(e) for e in flat], COND, dict(COND))
        nest = [d for d in res["diffs"] if d["class"] == "NEST"]
        self.assertEqual(len(nest), 1)
        self.assertEqual(nest[0]["depth_base"], 2)
        self.assertEqual(nest[0]["depth_obs"], 1)

    def test_identical_nested_is_match_with_depth(self):
        log = [ev(0, 2), ev(1, 3), ev(2, 3, "return"), ev(3, 2, "return")]
        res = C.compare(log, [dict(e) for e in log], COND, dict(COND))
        self.assertEqual(res["verdict"], "MATCH")
        self.assertEqual(res["base"]["max_depth"], 2)

    def test_irq_interleave(self):
        base = [ev(0, 2), ev(1, 2, "return")]
        obs = [ev(0, 2), ev(1, 5, "irq"), ev(2, 2, "return")]
        res = C.compare(base, obs, COND, dict(COND))
        kinds = {d["class"] for d in res["diffs"]}
        self.assertIn("IRQ_INTERLEAVE", kinds)

    def test_timeout_never_success(self):
        base = [ev(0, 2, "timeout")]
        obs = [ev(0, 2, "timeout")]
        res = C.compare(base, [dict(e) for e in base], COND, dict(COND))
        kinds = {d["class"] for d in res["diffs"]}
        self.assertIn("TIMEOUT", kinds)
        self.assertEqual(res["verdict"], "TIMEOUT")
        # Mixed timeout vs completed run is also never MATCH.
        res2 = C.compare(base, [ev(0, 2)], COND, dict(COND))
        self.assertNotEqual(res2["verdict"], "MATCH")

    def test_empty_verdict_not_success(self):
        res = C.compare([], [], COND, dict(COND))
        self.assertEqual(res["verdict"], "EMPTY")

    def test_condition_mismatch_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.compare([ev(0, 2)], [ev(0, 2)], COND, COND_OTHER)
        self.assertEqual(ctx.exception.verdict, "CONDITION_MISMATCH")

    def test_condition_key_shape_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            C.compare([ev(0, 2)], [ev(0, 2)], COND, {"bios_variant": "DEV"})
        self.assertEqual(ctx.exception.verdict, "CONDITION_MISMATCH")

    def test_output_has_no_passthrough_notes(self):
        # Even allowed regs never leak: output carries only whitelisted summary fields.
        log = [{"seq": 0, "slot": 2, "kind": "entry", "regs": {"a": 1, "x": 2}}]
        res = C.compare(log, [dict(e) for e in log], COND, dict(COND))
        self.assertNotIn("regs", json.dumps(res))


class ReproducibilityTest(unittest.TestCase):
    def test_stable_three_runs(self):
        log = [ev(0, 2), ev(1, 2, "return")]
        runs = [[dict(e) for e in log] for _ in range(3)]
        res = C.reproducibility(runs, COND)
        self.assertEqual(res["verdict"], "STABLE")
        self.assertEqual(res["stable_prefix"], 2)

    def test_flaky_run_flagged(self):
        good = [ev(0, 2), ev(1, 2, "return")]
        bad = [ev(0, 2), ev(1, 3, "return")]
        res = C.reproducibility([good, [dict(e) for e in good], bad], COND)
        self.assertEqual(res["verdict"], "FLAKY")
        self.assertIn(1, res["flaky_seqs"])

    def test_empty_run_never_stable(self):
        res = C.reproducibility([[ev(0, 2)], []], COND)
        self.assertEqual(res["verdict"], "EMPTY")

    def test_single_run_refused(self):
        with self.assertRaises(C.Refusal):
            C.reproducibility([[ev(0, 2)]], COND)


class AggregateTest(unittest.TestCase):
    def test_counts_and_first_section(self):
        runs = {
            "P0": [ev(0, 2), ev(1, 2, "return")],
            "P2": [ev(0, 2), ev(1, 0x1D), ev(2, 0x1D, "return"), ev(3, 2, "return")],
        }
        res = C.aggregate(runs)
        by_slot = {r["slot"]: r for r in res["slots"]}
        self.assertEqual(by_slot[2]["calls"], 2)
        self.assertEqual(by_slot[2]["sections"], ["P0", "P2"])
        self.assertEqual(by_slot[0x1D]["sections"], ["P2"])

    def test_unknown_section_refused(self):
        with self.assertRaises(C.Refusal):
            C.aggregate({"PX": [ev(0, 2)]})


class CliTest(unittest.TestCase):
    def _write(self, path, doc):
        Path(path).write_text(json.dumps(doc), encoding="utf-8")

    def test_cli_match_writes_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            doc = {"condition": COND, "events": [ev(0, 2)]}
            self._write(base, doc)
            self._write(obs, doc)
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(out.exists())
            self.assertEqual(json.loads(out.read_text())["verdict"], "MATCH")

    def test_cli_refusal_writes_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            self._write(base, {"condition": COND,
                               "events": [{"seq": 0, "slot": 2, "kind": "entry", "title": "X"}]})
            self._write(obs, {"condition": COND, "events": [ev(0, 2)]})
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("CONTAMINATION", proc.stderr)
            self.assertFalse(out.exists())

    def test_cli_condition_mismatch_writes_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            obs = Path(tmp) / "obs.json"
            out = Path(tmp) / "out.json"
            self._write(base, {"condition": COND, "events": [ev(0, 2)]})
            self._write(obs, {"condition": COND_OTHER, "events": [ev(0, 2)]})
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "api_path_compare.py"),
                                   "--base", str(base), "--obs", str(obs), "--out", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("CONDITION_MISMATCH", proc.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
