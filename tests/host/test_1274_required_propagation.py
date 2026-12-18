"""Issue #1274 CR-01: the boot-transition real-core test must gate a Required context.

The test runs as a step of the required `core-harness` job. `guard-core-harness`
is the required context and must (a) depend on that job, (b) run with
`if: always()` so a skipped/failed dependency cannot skip the guard, and
(c) check each dependency's result with an exact `= "success"` comparison.

The mutation cases replay the shape that was MERGE_BLOCKER: the test in a
standalone job with no dependency from the guard. The checker rejects that
(RED), while the real workflow passes (GREEN).

Host-only: reads the workflow YAML; no build, no emulator.
"""
import copy
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "core-harness.yml"
GUARD = "guard-core-harness"
NEEDLE = "dev-boot-transition-integration"


def load():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _run_text(job):
    return "\n".join(str(step.get("run") or "") for step in job.get("steps") or [])


def _needs(job):
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def _closure(doc, job):
    seen, stack = set(), [job]
    while stack:
        for need in _needs(doc["jobs"][stack.pop()]):
            if need not in seen:
                seen.add(need)
                stack.append(need)
    return seen


def _disabled(step):
    flag = step.get("continue-on-error")
    if flag is True or (isinstance(flag, str) and flag.strip().lower() in ("true", "yes", "1")):
        return True
    condition = step.get("if")
    return isinstance(condition, str) and condition.strip().lower() in ("false", "0", "no")


def check(doc):
    """Return the list of propagation problems (empty is the only accepted result)."""
    problems = []
    jobs = doc.get("jobs") or {}
    runners = [name for name, job in jobs.items() if NEEDLE in _run_text(job)]
    if not runners:
        return [f"no job runs {NEEDLE}"]
    guard = jobs.get(GUARD)
    if not guard:
        return [f"required guard job {GUARD} is missing"]
    closure = _closure(doc, GUARD)
    for runner in runners:
        if runner not in closure:
            problems.append(f"{runner} is not a dependency of {GUARD}")
        for step in jobs[runner].get("steps") or []:
            if NEEDLE in str(step.get("run") or "") and _disabled(step):
                problems.append(f"{runner}: the {NEEDLE} step can be skipped or tolerated")
    if str(guard.get("if") or "").replace(" ", "") != "always()":
        problems.append(f"{GUARD} must run with if: always()")
    text = _run_text(guard)
    for need in _needs(guard):
        exact = re.search(rf'needs\.{re.escape(need)}\.result.*=\s*"success"', text)
        negated = re.search(rf'needs\.{re.escape(need)}\.result.*!=\s*"success"', text)
        if not exact or negated:
            problems.append(f"{GUARD} lacks an exact = \"success\" check for {need}")
    return problems


class RequiredPropagationTests(unittest.TestCase):
    def test_real_workflow_propagates(self):
        self.assertEqual(check(load()), [])

    def test_standalone_job_without_guard_dependency_is_rejected(self):
        # The previous configuration: the test ran in its own job that the
        # Required guard did not depend on.
        doc = load()
        core = doc["jobs"]["core-harness"]
        step = next(s for s in core["steps"] if NEEDLE in str(s.get("run") or ""))
        core["steps"].remove(step)
        doc["jobs"]["dev-boot-transition-integration"] = {
            "runs-on": "ubuntu-24.04", "steps": [step]}
        self.assertTrue(any("not a dependency" in p for p in check(doc)))

    def test_missing_guard_dependency_is_rejected(self):
        doc = load()
        doc["jobs"][GUARD]["needs"] = []
        self.assertTrue(any("not a dependency" in p for p in check(doc)))

    def test_guard_without_always_is_rejected(self):
        doc = load()
        doc["jobs"][GUARD].pop("if", None)
        self.assertTrue(any("always()" in p for p in check(doc)))

    def test_guard_negated_result_check_is_rejected(self):
        doc = load()
        for step in doc["jobs"][GUARD]["steps"]:
            if "needs.core-harness.result" in str(step.get("run") or ""):
                step["run"] = step["run"].replace('= "success"', '!= "failure"')
        self.assertTrue(any("success" in p for p in check(doc)))

    def test_tolerated_or_skipped_test_step_is_rejected(self):
        for key, value in (("continue-on-error", True), ("if", "false")):
            doc = load()
            step = next(s for s in doc["jobs"]["core-harness"]["steps"]
                        if NEEDLE in str(s.get("run") or ""))
            step[key] = value
            self.assertTrue(any("skipped or tolerated" in p for p in check(doc)), key)


if __name__ == "__main__":
    unittest.main()
