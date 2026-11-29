"""Contract tests for tools/ci_run_compare.py (read-only run comparison).

The collector never gates: unusable timestamps degrade to gaps, and the
tool reports what the jobs API exposes without inventing queue times or a
critical path it cannot see. Fixture-based (no network in tests).
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ci_run_compare as cmp  # noqa: E402


def _job(name, start, done, conclusion="success", status="completed"):
    return {"name": name, "started_at": start, "completed_at": done,
            "conclusion": conclusion, "status": status}


class CollectTests(unittest.TestCase):
    def test_summarize_computes_walls_and_runner_minutes(self):
        jobs = [
            _job("a", "2026-11-29T07:33:06Z", "2026-11-29T07:38:06Z"),
            _job("b", "2026-11-29T07:33:07Z", "2026-11-29T07:35:07Z"),
            _job("pending", None, None, conclusion=None,
                 status="in_progress"),
            _job("broken", "not-a-time", "2026-11-29T07:35:07Z"),
        ]
        summary = cmp.summarize_jobs(jobs)
        by_name = {r["name"]: r for r in summary["jobs"]}
        self.assertAlmostEqual(by_name["a"]["duration_s"], 300.0)
        self.assertAlmostEqual(by_name["b"]["duration_s"], 120.0)
        self.assertIsNone(by_name["pending"]["duration_s"])
        self.assertIsNone(by_name["broken"]["duration_s"])
        self.assertEqual(summary["jobs_measured"], 2)
        self.assertEqual(summary["jobs_total"], 4)
        self.assertAlmostEqual(summary["runner_minutes"], 7.0)
        self.assertAlmostEqual(summary["wall_s"], 300.0)

    def test_negative_clock_skew_is_a_gap(self):
        jobs = [_job("skew", "2026-11-29T08:00:00Z",
                     "2026-11-29T07:00:00Z")]
        summary = cmp.summarize_jobs(jobs)
        self.assertIsNone(summary["jobs"][0]["duration_s"])
        self.assertIsNone(summary["wall_s"])

    def test_compare_renders_deltas(self):
        base = {"run_id": "1", "head_sha": "aaa",
                "jobs": [{"name": "host", "duration_s": 600.0},
                         {"name": "gone", "duration_s": 10.0}],
                "wall_s": 840.0, "runner_minutes": 20.0}
        current = {"run_id": "2", "head_sha": "bbb",
                   "jobs": [{"name": "host", "duration_s": 300.0},
                            {"name": "new", "duration_s": 5.0}],
                   "wall_s": 700.0, "runner_minutes": 15.0}
        text = cmp.compare_runs([base, current])
        self.assertIn("| host | 600 | 300 | -300 | -50.0% |", text)
        self.assertIn("| new | n/a | 5 | n/a | n/a |", text)
        self.assertIn("total wall", text)
        self.assertIn("runner-minutes", text)
        with self.assertRaises(ValueError):
            cmp.compare_runs([base])

    def test_main_compares_stubbed_runs_end_to_end(self):
        fixture = [
            _job("host", "2026-11-29T07:33:06Z",
                 "2026-11-29T07:43:06Z"),
            _job("static", "2026-11-29T07:33:07Z",
                 "2026-11-29T07:35:07Z"),
        ]
        real_fetch = cmp.fetch_jobs
        real_meta = cmp.fetch_run_meta
        cmp.fetch_jobs = lambda run_id, repo=None: fixture
        cmp.fetch_run_meta = lambda run_id, repo=None: "stub" + run_id
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out = str(Path(tmp) / "compare.json")
                buf = io.StringIO()
                with redirect_stdout(buf):
                    code = cmp.main(["--run", "1", "--run", "2",
                                     "--compare", "--out", out])
                self.assertEqual(code, 0)
                text = buf.getvalue()
                self.assertIn("baseline: run 1 (stub1)", text)
                self.assertIn("current: run 2 (stub2)", text)
                self.assertIn("| host | 600 | 600 | +0 | +0.0% |", text)
                saved = json.loads(Path(out).read_text(encoding="utf-8"))
                self.assertEqual(len(saved), 2)
                self.assertAlmostEqual(saved[0]["wall_s"], 600.0)
        finally:
            cmp.fetch_jobs = real_fetch
            cmp.fetch_run_meta = real_meta


if __name__ == "__main__":
    unittest.main()
