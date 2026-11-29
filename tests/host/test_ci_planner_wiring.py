"""Planner-to-CI wiring contract (Issue #895, Agent A).

The shadow selector (tools/test_staging_select.py) is connected to the CI
execution path as an advisory `planner` job: it publishes the staging plan
for every run but never gates, skips, or selects jobs. These tests pin that
contract so the planner cannot silently gain gating power and the execution
path cannot silently diverge from the planner's vocabulary:

* ci.yml has a planner job that runs the selector and uploads its plan,
  and verify-full/verify never need it (advisory-only, no Required impact).
* The selector's REQUIRED_CI_CHECKS are exactly the six branch-ruleset
  checks, each present as a job in the workflow files.
* Every FULL_L3_SEQUENCE make target exists in the Makefile (the planner
  can only name commands that exist).
* The canonical map's required_checks match the selector (one vocabulary).
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import test_staging_select as selector  # noqa: E402

CI = ROOT / ".github/workflows/ci.yml"
WORKFLOWS = {
    "bios-dev": ROOT / ".github/workflows/api-source.yml",
    "verify": CI,
    "guard-bios-dev": ROOT / ".github/workflows/api-source.yml",
    "guard-verify": CI,
    "guard-core-harness": ROOT / ".github/workflows/core-harness.yml",
    "guard-bcdbin-core": ROOT / ".github/workflows/core-bcdbin.yml",
}

# The six branch-ruleset required checks (ruleset protect-main; changing
# this set needs an owner-approved ruleset change, never a code edit).
REQUIRED_CHECKS = ("bios-dev", "verify", "guard-bios-dev",
                   "guard-verify", "guard-core-harness", "guard-bcdbin-core")


class PlannerWiringTests(unittest.TestCase):
    def test_selector_required_checks_are_the_ruleset_six(self):
        self.assertEqual(tuple(selector.REQUIRED_CI_CHECKS), REQUIRED_CHECKS)

    def test_each_required_check_is_a_job_in_its_workflow(self):
        for check, workflow in WORKFLOWS.items():
            with self.subTest(check=check):
                text = workflow.read_text(encoding="utf-8")
                self.assertRegex(text, rf"(?m)^  {re.escape(check)}:\n",
                                 f"{workflow.name}: required check {check} "
                                 "is not a job")

    def test_planner_job_is_advisory_only(self):
        text = CI.read_text(encoding="utf-8")
        planner = re.search(r"(?m)^  planner:\n((?:    [^\n]*\n)+)", text)
        self.assertIsNotNone(planner, "ci.yml: planner job is missing")
        block_start = planner.start()
        next_job = re.search(r"(?m)^  [A-Za-z0-9_-]+:\n",
                             text[planner.end():])
        block = text[block_start:planner.end() +
                     (next_job.start() if next_job else len(text))]
        self.assertIn("tools/test_staging_select.py", block)
        self.assertIn("--repo", block)
        self.assertIn("--base", block)
        # Visible in the per-run job summary. No artifact upload: the
        # artifact guard requires every intermediate upload to have a
        # downloading consumer job, and no gate may consume an advisory
        # plan, so summary-only is the guard-compatible wiring.
        self.assertIn("GITHUB_STEP_SUMMARY", block)
        self.assertNotIn("upload-artifact", block)
        # Advisory: the gates must never need the planner.
        for gate in ("needs: [scope, verify-full]",
                     "needs: [scope, provenance, host-tests,"):
            self.assertIn(gate, text)
        self.assertNotIn("planner", text[
            text.index("  verify-full:"):text.index("  verify:")],
            "verify-full must not need the advisory planner")
        verify_block = text[text.index("  verify:\n"):]
        self.assertNotIn("needs: [scope, verify-full, planner]", verify_block)

    def test_full_l3_sequence_targets_exist_in_makefile(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        targets = set(re.findall(r"(?m)^([A-Za-z0-9_.-]+):", makefile))
        for command in selector.FULL_L3_SEQUENCE:
            with self.subTest(command=command):
                self.assertIn("make", command)
                self.assertIn(command["make"], targets,
                              f"planner L3 target make {command['make']} "
                              "is not a Makefile target")

    def test_canonical_map_required_checks_match_selector(self):
        import json
        document = json.loads(
            (ROOT / "tools/test_staging_map.json").read_text(
                encoding="utf-8"))
        self.assertEqual(set(document["required_checks"]),
                         set(selector.REQUIRED_CI_CHECKS))


if __name__ == "__main__":
    unittest.main()
