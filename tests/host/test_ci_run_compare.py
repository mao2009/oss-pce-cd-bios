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
        cmp.fetch_run_meta = lambda run_id, repo=None: {
            "head_sha": "stub" + run_id, "status": "completed",
            "conclusion": "success", "run_attempt": 1}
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
    """`gh api` has no -R/--repo flag: repo rides in the API path."""
    def _stub_jobs(self, calls, payload='{"jobs": []}'):
        import subprocess as sp
        real = sp.run

        def fake(cmd, **kwargs):
            if "-R" in cmd or "--repo" in cmd:
                raise AssertionError(
                    f"wrong CLI spec: gh api takes no -R/--repo: {cmd}")
            calls.append(cmd)

            class R:
                returncode = 0
                stderr = ""
                stdout = payload
            return R()
        return real, fake

    def _stub_meta(self, calls, payload):
        import subprocess as sp
        real = sp.run

        def fake(cmd, **kwargs):
            if "-R" in cmd or "--repo" in cmd:
                raise AssertionError(
                    f"wrong CLI spec: gh api takes no -R/--repo: {cmd}")
            calls.append(cmd)

            class R:
                returncode = 0
                stderr = ""
            r = R()
            r.stdout = payload
            return r
        return real, fake

    def test_explicit_repo_in_path_without_r_flag(self):
        import subprocess as sp
        calls = []
        real, fake = self._stub_jobs(calls)
        sp.run = fake
        try:
            cmp.fetch_jobs("999", repo="other/repo")
        finally:
            sp.run = real
        self.assertNotIn("-R", calls[0])
        self.assertNotIn("--repo", calls[0])
        self.assertEqual(calls[0][:2], ["gh", "api"])
        api_path = [a for a in calls[0] if a.startswith("repos/")][0]
        self.assertIn("repos/other/repo/actions/runs/999/jobs", api_path)
        self.assertNotIn("mao2009", api_path)
        self.assertIn("--paginate", calls[0])

    def test_default_repo_in_path_without_r_flag(self):
        import subprocess as sp
        calls = []
        real, fake = self._stub_jobs(calls)
        sp.run = fake
        try:
            cmp.fetch_jobs("999")
        finally:
            sp.run = real
        self.assertNotIn("-R", calls[0])
        self.assertNotIn("--repo", calls[0])
        self.assertEqual(calls[0][:2], ["gh", "api"])
        api_path = [a for a in calls[0] if a.startswith("repos/")][0]
        self.assertIn(
            f"repos/{cmp.DEFAULT_REPO}/actions/runs/999/jobs", api_path)

    def test_run_meta_paths_without_r_flag(self):
        import subprocess as sp
        for repo, expect in (("other/repo",
                              "repos/other/repo/actions/runs/999"),
                             (None,
                              f"repos/{cmp.DEFAULT_REPO}/" +
                              "actions/runs/999")):
            calls = []
            real, fake = self._stub_meta(
                calls, '{"head_sha": "abcdef123456", '
                       '"status": "completed", '
                       '"conclusion": "success", "run_attempt": 1}')
            sp.run = fake
            try:
                meta = cmp.fetch_run_meta("999", repo=repo)
            finally:
                sp.run = real
            self.assertEqual(meta["head_sha"], "abcdef1")
            self.assertEqual(meta["status"], "completed")
            self.assertNotIn("-R", calls[0])
            self.assertNotIn("--repo", calls[0])
            self.assertEqual(calls[0][:2], ["gh", "api"])
            api_path = [a for a in calls[0] if a.startswith("repos/")][0]
            self.assertIn(expect, api_path)

    def test_generated_argv_uses_only_supported_gh_api_flags(self):
        # CLI-compat proof beyond mocks: every flag the tool emits must
        # exist in `gh api --help` (which documents no -R/--repo).
        import subprocess as sp
        help_text = sp.run(["gh", "api", "--help"],
                           capture_output=True, text=True,
                           timeout=60).stdout
        flags_section = help_text.split("FLAGS")[1].split("EXAMPLES")[0]
        self.assertNotIn("-R", flags_section)
        self.assertNotIn("--repo", flags_section)
        for potion in (["gh", "api",
                        "repos/other/repo/actions/runs/999/jobs",
                        "--paginate"],
                       ["gh", "api",
                        "repos/other/repo/actions/runs/999"]):
            for token in potion:
                if token.startswith("--"):
                    self.assertIn(token, flags_section,
                                  msg=f"{token} missing from gh api --help")


class RunLevelCompletionTests(unittest.TestCase):
    """Job-level complete alone must not compare as complete."""
    def _done_jobs(self):
        return [
            _job("a", "2026-11-29T07:33:06Z",
                 "2026-11-29T07:38:06Z"),
            _job("b", "2026-11-29T07:33:06Z",
                 "2026-11-29T07:35:06Z"),
        ]

    def _summarize_with_meta(self, jobs, run_meta):
        summary = cmp.summarize_jobs(jobs)
        summary["run_id"] = "1"
        summary["head_sha"] = run_meta.get("head_sha", "?")
        cmp.apply_run_gate(summary, run_meta)
        return summary

    def test_jobs_done_but_run_in_progress_is_not_complete(self):
        summary = self._summarize_with_meta(
            self._done_jobs(),
            {"head_sha": "aaa1111", "status": "in_progress",
             "conclusion": None, "run_attempt": 1})
        # Job-level alone would say complete; the run gate must clear it.
        self.assertTrue(cmp.summarize_jobs(self._done_jobs())["complete"])
        self.assertFalse(summary["complete"])
        other = self._summarize_with_meta(
            self._done_jobs(),
            {"head_sha": "bbb2222", "status": "completed",
             "conclusion": "success", "run_attempt": 1})
        text = cmp.compare_runs([summary, other])
        self.assertIn("n/a", text)
        self.assertIn("PARTIAL", text)

    def test_run_meta_fetch_failure_is_not_complete(self):
        import subprocess as sp
        real = sp.run

        def fake_fail(cmd, **kwargs):
            if "-R" in cmd or "--repo" in cmd:
                raise AssertionError(
                    f"wrong CLI spec: gh api takes no -R/--repo: {cmd}")

            class R:
                returncode = 1
                stderr = "boom"
                stdout = ""
            return R()
        sp.run = fake_fail
        try:
            meta = cmp.fetch_run_meta("999")
        finally:
            sp.run = real
        self.assertEqual(meta["status"], "unknown")
        self.assertEqual(meta["head_sha"], "?")
        summary = self._summarize_with_meta(self._done_jobs(), meta)
        self.assertFalse(summary["complete"])
        other = self._summarize_with_meta(
            self._done_jobs(),
            {"head_sha": "bbb2222", "status": "completed",
             "conclusion": "success", "run_attempt": 1})
        text = cmp.compare_runs([summary, other])
        self.assertIn("n/a", text)

    def test_partial_coverage_is_not_complete(self):
        jobs = self._done_jobs() + [
            _job("pending", None, None, conclusion=None,
                 status="in_progress"),
        ]
        summary = self._summarize_with_meta(
            jobs, {"head_sha": "aaa1111", "status": "completed",
                   "conclusion": "failure", "run_attempt": 1})
        self.assertFalse(summary["complete"])
        other = self._summarize_with_meta(
            self._done_jobs(),
            {"head_sha": "bbb2222", "status": "completed",
             "conclusion": "success", "run_attempt": 1})
        text = cmp.compare_runs([summary, other])
        self.assertIn("n/a", text)

    def test_two_completed_runs_compare_with_deltas(self):
        base = self._summarize_with_meta(
            self._done_jobs(),
            {"head_sha": "aaa1111", "status": "completed",
             "conclusion": "success", "run_attempt": 1})
        current = self._summarize_with_meta(
            [_job("a", "2026-11-29T07:33:06Z",
                  "2026-11-29T07:36:06Z"),
             _job("b", "2026-11-29T07:33:06Z",
                  "2026-11-29T07:35:06Z")],
            {"head_sha": "bbb2222", "status": "completed",
             "conclusion": "success", "run_attempt": 1})
        self.assertTrue(base["complete"])
        self.assertTrue(current["complete"])
        text = cmp.compare_runs([base, current])
        self.assertIn("| a | 300 | 180 | -120 | -40.0% |", text)
        wall_line = [ln for ln in text.splitlines()
                   if ln.startswith("| total wall |")][0]
        self.assertNotIn("n/a", wall_line)


class TotalCountCoverageTests(unittest.TestCase):
    """R3: fetched count alone must not read complete; total_count wins."""
    def _stub(self, stdout):
        import subprocess as sp
        real = sp.run

        def fake(cmd, **kwargs):
            class R:
                returncode = 0
                stderr = ""
            r = R()
            r.stdout = stdout
            return r
        return real, fake

    def _done_job(self, name, job_id, attempt=None):
        job = dict(_job(name, "2026-11-29T07:33:06Z",
                        "2026-11-29T07:34:06Z"))
        job["id"] = job_id
        if attempt is not None:
            job["run_attempt"] = attempt
        return job

    def test_total_count_shortfall_raises(self):
        import json as js
        import subprocess as sp
        payload = js.dumps({"total_count": 2, "jobs": [
            self._done_job("a", 1)]})
        real, fake = self._stub(payload)
        sp.run = fake
        try:
            with self.assertRaises(RuntimeError):
                cmp.fetch_jobs("1")
        finally:
            sp.run = real

    def test_valid_plus_null_is_partial(self):
        jobs = [self._done_job("a", 1), None]
        summary = cmp.summarize_jobs(jobs)
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["jobs_invalid"], 1)
        self.assertEqual(summary["jobs_total"], 2)
        self.assertEqual(summary["jobs_measured"], 1)
        cmp.apply_run_gate(summary, {"head_sha": "aaa",
                                     "status": "completed",
                                     "conclusion": "success",
                                     "run_attempt": None})
        self.assertFalse(summary["complete"])
        other = cmp.summarize_jobs([self._done_job("a", 1)])
        other.update({"run_id": "2", "head_sha": "bbb"})
        cmp.apply_run_gate(other, {"head_sha": "bbb",
                                   "status": "completed",
                                   "conclusion": "success",
                                   "run_attempt": None})
        summary.update({"run_id": "1", "head_sha": "aaa"})
        text = cmp.compare_runs([summary, other])
        self.assertIn("PARTIAL", text)
        self.assertIn("n/a", text)

    def test_duplicate_job_ids_are_partial(self):
        jobs = [self._done_job("a", 7), self._done_job("a", 7)]
        summary = cmp.summarize_jobs(jobs)
        self.assertTrue(summary["has_duplicate_ids"])
        self.assertFalse(summary["complete"])
        summary.update({"run_id": "1", "head_sha": "aaa"})
        cmp.apply_run_gate(summary, {"head_sha": "aaa",
                                     "status": "completed",
                                     "conclusion": "success",
                                     "run_attempt": None})
        self.assertFalse(summary["complete"])
        other = cmp.summarize_jobs([self._done_job("a", 7)])
        other.update({"run_id": "2", "head_sha": "bbb"})
        cmp.apply_run_gate(other, {"head_sha": "bbb",
                                   "status": "completed",
                                   "conclusion": "success",
                                   "run_attempt": None})
        text = cmp.compare_runs([summary, other])
        self.assertIn("n/a", text)

    def test_total_count_mismatch_across_pages_raises(self):
        import json as js
        import subprocess as sp
        page1 = js.dumps({"total_count": 2, "jobs": [
            self._done_job("a", 1)]})
        page2 = js.dumps({"total_count": 3, "jobs": [
            self._done_job("b", 2)]})
        real, fake = self._stub(page1 + "\n" + page2)
        sp.run = fake
        try:
            with self.assertRaises(RuntimeError):
                cmp.fetch_jobs("1")
        finally:
            sp.run = real

    def test_completed_jobs_but_run_in_progress_stays_partial(self):
        jobs = [self._done_job("a", 1), self._done_job("b", 2)]
        summary = cmp.summarize_jobs(jobs)
        self.assertTrue(summary["complete"])
        summary.update({"run_id": "1", "head_sha": "aaa"})
        cmp.apply_run_gate(summary, {"head_sha": "aaa",
                                     "status": "in_progress",
                                     "conclusion": None,
                                     "run_attempt": 1})
        self.assertFalse(summary["complete"])
        other = cmp.summarize_jobs(jobs)
        other.update({"run_id": "2", "head_sha": "bbb"})
        cmp.apply_run_gate(other, {"head_sha": "bbb",
                                   "status": "completed",
                                   "conclusion": "success",
                                   "run_attempt": None})
        text = cmp.compare_runs([summary, other])
        self.assertIn("PARTIAL", text)
        self.assertIn("n/a", text)

    def test_healthy_multi_page_fetch_stays_complete(self):
        import json as js
        import subprocess as sp
        page1 = js.dumps({"total_count": 2, "jobs": [
            self._done_job("a", 1, attempt=1)]})
        page2 = js.dumps({"total_count": 2, "jobs": [
            self._done_job("b", 2, attempt=1)]})
        real, fake = self._stub(page1 + "\n" + page2)
        sp.run = fake
        try:
            jobs = cmp.fetch_jobs("1")
        finally:
            sp.run = real
        self.assertEqual([j["name"] for j in jobs], ["a", "b"])
        summary = cmp.summarize_jobs(jobs)
        summary.update({"run_id": "1", "head_sha": "aaa"})
        cmp.apply_run_gate(summary, {"head_sha": "aaa",
                                     "status": "completed",
                                     "conclusion": "success",
                                     "run_attempt": 1})
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["jobs_total"], 2)
        other = cmp.summarize_jobs([
            dict(self._done_job("a", 1, attempt=1),
                 started_at="2026-11-29T07:33:06Z",
                 completed_at="2026-11-29T07:36:06Z"),
            self._done_job("b", 2, attempt=1),
        ])
        other.update({"run_id": "2", "head_sha": "bbb"})
        cmp.apply_run_gate(other, {"head_sha": "bbb",
                                   "status": "completed",
                                   "conclusion": "success",
                                   "run_attempt": 1})
        text = cmp.compare_runs([summary, other])
        self.assertIn("| a | 60 | 180 | +120 | +200.0% |", text)


class AttemptMixingTests(unittest.TestCase):
    """Re-run snapshots must not mix attempts."""
    def _stub(self, stdout):
        import subprocess as sp
        real = sp.run

        def fake(cmd, **kwargs):
            class R:
                returncode = 0
                stderr = ""
            r = R()
            r.stdout = stdout
            return r
        return real, fake

    def test_mixed_run_attempt_across_pages_raises(self):
        import json as js
        import subprocess as sp
        mk = lambda i, attempt: dict(
            _job(f"j{i}", "2026-11-29T07:33:06Z",
                 "2026-11-29T07:34:06Z"),
            **{"id": i, "run_attempt": attempt})
        page1 = js.dumps({"total_count": 2, "jobs": [mk(1, 1)]})
        page2 = js.dumps({"total_count": 2, "jobs": [mk(2, 2)]})
        real, fake = self._stub(page1 + "\n" + page2)
        sp.run = fake
        try:
            with self.assertRaises(RuntimeError):
                cmp.fetch_jobs("1")
        finally:
            sp.run = real

    def test_jobs_attempt_vs_meta_attempt_mismatch_is_partial(self):
        job = dict(_job("a", "2026-11-29T07:33:06Z",
                        "2026-11-29T07:34:06Z"),
                   **{"id": 1, "run_attempt": 1})
        summary = cmp.summarize_jobs([job])
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["job_run_attempt"], 1)
        summary.update({"run_id": "1", "head_sha": "aaa"})
        cmp.apply_run_gate(summary, {"head_sha": "aaa",
                                     "status": "completed",
                                     "conclusion": "success",
                                     "run_attempt": 2})
        self.assertFalse(summary["complete"])


if __name__ == "__main__":
    unittest.main()
