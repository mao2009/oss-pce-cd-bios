"""Contract tests for the staging dev workflow (Issue #895, Agents A+B).

Labels may only escalate, never lower: the effective level is the maximum
of the automatic level and every recognised floor. The executor runs
exactly the effective command list and stops at the first failure.
"""
import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ci_staging_execute as exe  # noqa: E402
import ci_staging_floor as floor  # noqa: E402
from test_staging_select import FULL_L3_SEQUENCE  # noqa: E402

WORKFLOW = ROOT / ".github/workflows/staging-dev.yml"

REQUIRED_CHECKS = ("bios-dev", "verify", "guard-bios-dev",
                   "guard-verify", "guard-core-harness", "guard-bcdbin-core")


def _plan(level="L1", selected=None):
    return {"level": level, "fallback": False, "fallback_reason": "none",
            "selected": [{"argv": ["true"]}] if selected is None else selected,
            "unselected": [], "reasons": [], "partial": True,
            "fingerprint": {}}


class FloorTests(unittest.TestCase):
    def test_no_labels_keeps_auto(self):
        level, reasons, l4 = floor.effective_level("L1", [])
        self.assertEqual(level, "L1")
        self.assertFalse(l4)

    def test_lower_label_never_lowers(self):
        level, _, _ = floor.effective_level("L2", ["ci:L0", "ci:L1"])
        self.assertEqual(level, "L2")

    def test_higher_label_escalates(self):
        level, _, _ = floor.effective_level("L0", ["ci:L2"])
        self.assertEqual(level, "L2")

    def test_conflicting_labels_resolve_to_highest(self):
        level, _, _ = floor.effective_level("L1", ["ci:L0", "ci:L2"])
        self.assertEqual(level, "L2")

    def test_full_label_means_l3(self):
        level, _, _ = floor.effective_level("L1", ["ci:full"])
        self.assertEqual(level, "L3")

    def test_unknown_ci_label_fails_closed(self):
        level, _, _ = floor.effective_level("L0", ["ci:turbo"])
        self.assertEqual(level, "L3")

    def test_unknown_auto_level_fails_closed(self):
        level, _, _ = floor.effective_level("L9", [])
        self.assertEqual(level, "L3")

    def test_l4_is_additive_opt_in(self):
        level, _, l4 = floor.effective_level("L1", ["ci:L4"])
        self.assertEqual(level, "L1")
        self.assertTrue(l4)

    def test_label_removal_recomputes(self):
        # Stateless: fewer labels never stick to a higher level.
        with_l3, _, _ = floor.effective_level("L1", ["ci:L3"])
        without, _, _ = floor.effective_level("L1", [])
        self.assertEqual(with_l3, "L3")
        self.assertEqual(without, "L1")

    def test_escalation_runs_full_l3_not_partial(self):
        effective = floor.apply_floor(_plan("L1"), ["ci:full"])
        self.assertEqual(effective["effective_level"], "L3")
        self.assertEqual(len(effective["commands"]), len(FULL_L3_SEQUENCE))

    def test_auto_level_keeps_selection(self):
        selected = [{"argv": ["true"]}, {"make": "check"}]
        effective = floor.apply_floor(_plan("L1", selected), [])
        self.assertEqual(effective["commands"], selected)

    def test_l4_appends_sweep(self):
        effective = floor.apply_floor(_plan("L1"), ["ci:L4"])
        self.assertTrue(effective["l4_opt_in"])
        self.assertEqual(effective["commands"][-1],
                         {"make": "dev-mul16s-sweep"})


class ExecuteTests(unittest.TestCase):
    def _run_plan(self, plan):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "results.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            code = exe.execute(str(plan_path), str(out_path),
                               require_cc65=False)
            return code, json.loads(out_path.read_text(encoding="utf-8"))

    def test_green_plan_runs_all(self):
        code, results = self._run_plan(
            {"level": "L0",
             "commands": [{"argv": ["true"]}, {"make": "check", "argv": ["true"]}]})
        # NOTE: {"make": ...} with argv uses argv; raw make resolution is
        # covered below without execution.
        self.assertEqual(code, 0)
        self.assertEqual(len(results["commands"]), 2)

    def test_progress_is_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "results.json"
            plan_path.write_text(json.dumps(
                {"level": "L0", "commands": [{"argv": ["true"]}]}),
                encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = exe.execute(str(plan_path), str(out_path),
                                   require_cc65=False)
            self.assertEqual(code, 0)
            self.assertIn("+ true", buf.getvalue())
            self.assertIn("= exit 0", buf.getvalue())

    def test_failure_stops_at_first(self):
        code, results = self._run_plan(
            {"level": "L0",
             "commands": [{"argv": ["false"]}, {"argv": ["true"]}]})
        self.assertNotEqual(code, 0)
        self.assertEqual(len(results["commands"]), 1)

    def test_raw_make_resolves_only_known_targets(self):
        self.assertEqual(exe._resolve_argv({"make": "check"}),
                         ["make", "check"])
        self.assertIsNone(exe._resolve_argv({"make": "no-such-target"}))
        self.assertIsNone(exe._resolve_argv({"make": "check", "x": 1}))
        self.assertIsNone(exe._resolve_argv({"script": "x.py"}))
        self.assertIsNone(exe._resolve_argv("make check"))

    def test_unexecutable_entry_fails_closed(self):
        code, results = self._run_plan(
            {"level": "L0", "commands": [{"make": "no-such-target"}]})
        self.assertEqual(code, 1)

    def test_missing_command_list_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            plan_path.write_text(json.dumps({"level": "L0"}),
                                 encoding="utf-8")
            with self.assertRaises(ValueError):
                exe.execute(str(plan_path), str(Path(tmp) / "r.json"),
                            require_cc65=False)


class WorkflowTests(unittest.TestCase):
    def _text(self):
        self.assertTrue(WORKFLOW.is_file(),
                        "staging-dev.yml must exist")
        return WORKFLOW.read_text(encoding="utf-8")

    def test_triggers_cover_label_and_ready_events(self):
        text = self._text()
        for event in ("opened", "synchronize", "reopened",
                      "ready_for_review", "labeled", "unlabeled"):
            self.assertIn(event, text)

    def test_execute_consumes_plan_and_guard(self):
        text = self._text()
        self.assertIn("needs: [guard, plan]", text)
        # Guard-compatible handoff: intermediate-* artifact with a
        # downloading consumer job.
        self.assertIn("name: intermediate-staging-plan-${{ github.sha }}",
                      text)
        self.assertIn("provenance_guard.py", text)

    def test_execute_keeps_tree_clean_for_reproduce(self):
        # rom-provenance --reproduce fails closed on a dirty tree. The
        # execute job must not create repo files before or during the
        # command run: plan download, results, and summary all live in
        # RUNNER_TEMP (only intermediate/ in the plan job, which builds
        # nothing, may stay in-repo for the guard upload).
        text = self._text()
        execute = text[text.index("      - name: Download staging plan"):
                       text.index("      - name: Download staging plan") +
                       3000]
        for filename in ("intake-plan", "staging-results.json",
                         "staging-summary.md", "effective-plan.json"):
            for line in execute.splitlines():
                if filename in line:
                    self.assertIn("runner.temp", line,
                                  f"repo file leaked: {line.strip()}")

    def test_no_required_check_names(self):
        text = self._text()
        jobs = re.findall(r"(?m)^  ([A-Za-z0-9_-]+):$", text)
        for required in REQUIRED_CHECKS:
            self.assertNotIn(required, jobs)

    def test_concurrency_matches_b2_contract(self):
        text = self._text()
        self.assertIn("github.event.pull_request.number || github.run_id",
                      text)
        self.assertIn("${{ github.event_name == 'pull_request' }}", text)

    def test_executor_and_floor_are_wired(self):
        text = self._text()
        self.assertIn("tools/ci_staging_execute.py", text)
        self.assertIn("tools/ci_staging_floor.py", text)
        self.assertIn("intermediate/effective-plan.json", text)


if __name__ == "__main__":
    unittest.main()
