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


class IncompleteRunTests(unittest.TestCase):
    def test_partial_run_marks_incomplete(self):
        jobs = [
            _job("a", "2026-11-29T07:33:06Z", "2026-11-29T07:38:06Z"),
            _job("pending", None, None, conclusion=None,
                 status="in_progress"),
        ]
        summary = cmp.summarize_jobs(jobs)
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["jobs_measured"], 1)
        self.assertEqual(summary["jobs_total"], 2)

    def test_wall_uses_only_valid_pairs(self):
        jobs = [
            {"name": "a", "started_at": "2026-11-29T07:33:06Z",
             "completed_at": None, "conclusion": None,
             "status": "in_progress"},
            {"name": "b", "started_at": None,
             "completed_at": "2026-11-29T07:38:06Z",
             "conclusion": None, "status": "in_progress"},
        ]
        summary = cmp.summarize_jobs(jobs)
        self.assertIsNone(summary["wall_s"])
        self.assertIsNone(summary["runner_minutes"])
        self.assertFalse(summary["complete"])

    def test_incomplete_runs_render_na_deltas(self):
        base = {"run_id": "1", "head_sha": "aaa",
                "jobs": [{"name": "host", "duration_s": 600.0}],
                "wall_s": 840.0, "runner_minutes": 20.0,
                "jobs_measured": 1, "jobs_total": 2, "complete": False}
        current = {"run_id": "2", "head_sha": "bbb",
                   "jobs": [{"name": "host", "duration_s": 300.0}],
                   "wall_s": 700.0, "runner_minutes": 15.0,
                   "jobs_measured": 1, "jobs_total": 3, "complete": False}
        text = cmp.compare_runs([base, current])
        self.assertIn("| host | 600 | 300 | n/a | n/a |", text)
        self.assertNotIn("-50.0%", text)
        self.assertIn("PARTIAL", text)

    def test_baseline_only_job_shown_as_missing(self):
        base = {"run_id": "1", "head_sha": "aaa",
                "jobs": [{"name": "host", "duration_s": 600.0},
                         {"name": "gone", "duration_s": 10.0}],
                "wall_s": 840.0, "runner_minutes": 20.0,
                "jobs_measured": 2, "jobs_total": 2, "complete": True}
        current = {"run_id": "2", "head_sha": "bbb",
                   "jobs": [{"name": "host", "duration_s": 300.0}],
                   "wall_s": 700.0, "runner_minutes": 15.0,
                   "jobs_measured": 1, "jobs_total": 1, "complete": True}
        text = cmp.compare_runs([base, current])
        self.assertIn("| gone | 10 | n/a | n/a | n/a |", text)
        self.assertIn("| host | 600 | 300 | -300 | -50.0% |", text)


class PaginationTests(unittest.TestCase):
    def _stub(self, stdout, calls):
        import subprocess as sp
        real = sp.run

        def fake(cmd, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stderr = ""
            r = R()
            r.stdout = stdout
            return r
        return real, fake

    def test_multi_page_concatenated_json_gathered(self):
        import json as js
        import subprocess as sp
        page1 = js.dumps({"jobs": [_job(
            "a", "2026-11-29T07:33:06Z", "2026-11-29T07:34:06Z")]})
        page2 = js.dumps({"jobs": [_job(
            "b", "2026-11-29T07:33:06Z", "2026-11-29T07:35:06Z")]})
        calls = []
        real, fake = self._stub(page1 + chr(10) + page2, calls)
        sp.run = fake
        try:
            jobs = cmp.fetch_jobs("123")
            self.assertEqual([j["name"] for j in jobs], ["a", "b"])
        finally:
            sp.run = real

    def test_malformed_payload_raises_not_empty(self):
        import subprocess as sp
        for bad in ('{"total_count": 0}', '[]', '[{"nope": 1}]',
                    'not json at all', ''):
            calls = []
            real, fake = self._stub(bad, calls)
            sp.run = fake
            try:
                with self.assertRaises(RuntimeError, msg=bad):
                    cmp.fetch_jobs("123")
            finally:
                sp.run = real


class RepoFlagTests(unittest.TestCase):
    def test_repo_reflected_in_api_path(self):
        import subprocess as sp
        calls = []
        real = sp.run

        def fake(cmd, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stderr = ""
                stdout = '{"jobs": []}'
            return R()
        sp.run = fake
        try:
            cmp.fetch_jobs("999", repo="other/repo")
        finally:
            sp.run = real
        self.assertIn("-R", calls[0])
        api_path = [a for a in calls[0] if a.startswith("repos/")][0]
        self.assertIn("repos/other/repo/actions/runs/999/jobs", api_path)
        self.assertNotIn("mao2009", api_path)

    def test_repo_flag_consistent_for_run_meta(self):
        import subprocess as sp
        calls = []
        real = sp.run

        def fake(cmd, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stderr = ""
                stdout = '{"head_sha": "abcdef123456"}'
            return R()
        sp.run = fake
        try:
            sha = cmp.fetch_run_meta("999", repo="other/repo")
        finally:
            sp.run = real
        self.assertEqual(sha, "abcdef1")
        self.assertIn("-R", calls[0])
        api_path = [a for a in calls[0] if a.startswith("repos/")][0]
        self.assertIn("repos/other/repo/actions/runs/999", api_path)


if __name__ == "__main__":
    unittest.main()
