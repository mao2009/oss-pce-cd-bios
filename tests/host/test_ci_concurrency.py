"""Concurrency group contract (Issue #895, review B2).

B2: a ref-only group lets a main push and a main workflow_dispatch share
one group, where a pending run can be replaced by a later one even with
cancel-in-progress=false. The contract below pins the fixed template:
PR runs share one group per workflow+PR (old HEAD cancels only there);
every non-PR run carries its own run_id so main and manual runs never
interfere.

The simulator mirrors GitHub expression semantics for the two shapes used
(`||` returns the first truthy operand or the last; a missing PR number
is falsy). Cases the real Actions fleet has not reproduced are synthetic
verification, clearly labelled as such (see the review instructions).
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = [
    ".github/workflows/ci.yml",
    ".github/workflows/api-source.yml",
    ".github/workflows/core-harness.yml",
    ".github/workflows/core-bcdbin.yml",
]

# The pre-B2 template (ref-only): kept here as the RED fixture proving the
# simulator detects the push/dispatch collision the review reported.
OLD_GROUP = "${{ github.workflow }}-${{ github.ref }}"
NEW_GROUP_SUBSTRINGS = ("github.workflow", "github.event.pull_request.number",
                        "github.run_id")


def _group_of(template, workflow, event_name, pr_number=None, run_id=None):
    """Resolve a group template the way GitHub would for one queued run.

    Only the expression shapes used by this repo are supported: a single
    `${{ a || b }}` fallback, `${{ github.workflow }}`, and
    `${{ github.event_name == 'pull_request' }}`. Anything else raises
    ValueError (a template change must extend this simulator explicitly).
    """
    def eval_expr(expr):
        expr = expr.strip()
        if expr == "github.workflow":
            return workflow
        if expr == "github.event_name == 'pull_request'":
            return "true" if event_name == "pull_request" else "false"
        if "||" in expr:
            parts = [p.strip() for p in expr.split("||")]
            if len(parts) != 2:
                raise ValueError(f"unsupported fallback shape: {expr!r}")
            for part in parts:
                value = eval_simple(part)
                if value:
                    return value
            return eval_simple(parts[-1])
        return eval_simple(expr)

    def eval_simple(expr):
        if expr == "github.workflow":
            return workflow
        if expr == "github.run_id":
            if run_id is None:
                raise ValueError("run_id is required in the simulation")
            return str(run_id)
        if expr == "github.ref":
            if event_name == "pull_request":
                return f"refs/pull/{pr_number}/merge"
            return "refs/heads/main"
        if expr == "github.event.pull_request.number":
            return "" if pr_number is None else str(pr_number)
        raise ValueError(f"unsupported expression: {expr!r}")

    out = []
    pos = 0
    for match in re.finditer(r"\$\{\{\s*(.*?)\s*\}\}", template):
        out.append(template[pos:match.start()])
        out.append(eval_expr(match.group(1)))
        pos = match.end()
    out.append(template[pos:])
    return "".join(out)


def _concurrency_of(workflow_path):
    text = (ROOT / workflow_path).read_text(encoding="utf-8")
    match = re.search(r"(?m)^concurrency:\n((?:  [^\n]*\n)+)", text)
    if match is None:
        raise AssertionError(f"{workflow_path}: top-level concurrency: missing")
    block = match.group(0)
    group = re.search(r"group:\s*(.+)", block).group(1).strip()
    cancel = re.search(r"cancel-in-progress:\s*(.+)", block).group(1).strip()
    return group, cancel


class ConcurrencyContractTests(unittest.TestCase):
    def test_all_four_workflows_use_the_split_template(self):
        for workflow in WORKFLOWS:
            with self.subTest(workflow=workflow):
                group, cancel = _concurrency_of(workflow)
                for needle in NEW_GROUP_SUBSTRINGS:
                    self.assertIn(needle, group,
                                  f"{workflow}: group must discriminate "
                                  "workflow + PR identity + run identity")
                self.assertNotIn("github.ref", group,
                                 f"{workflow}: ref-only groups collide "
                                 "push and dispatch on main (B2)")
                self.assertEqual(
                    cancel, "${{ github.event_name == 'pull_request' }}",
                    f"{workflow}: only PR runs may cancel")

    def test_same_pr_head_update_shares_group(self):
        group, _ = _concurrency_of(WORKFLOWS[0])
        old = _group_of(group, "CI", "pull_request", pr_number=897,
                        run_id=100)
        new = _group_of(group, "CI", "pull_request", pr_number=897,
                        run_id=101)
        self.assertEqual(old, new)

    def test_different_prs_do_not_interfere(self):
        group, _ = _concurrency_of(WORKFLOWS[0])
        one = _group_of(group, "CI", "pull_request", pr_number=897,
                        run_id=100)
        two = _group_of(group, "CI", "pull_request", pr_number=898,
                        run_id=100)
        self.assertNotEqual(one, two)

    def test_different_workflows_do_not_interfere(self):
        groups = [_concurrency_of(w)[0] for w in WORKFLOWS]
        resolved = [_group_of(g, f"workflow-{i}", "pull_request",
                              pr_number=897, run_id=100)
                    for i, g in enumerate(groups)]
        self.assertEqual(len(set(resolved)), len(resolved))

    def test_three_consecutive_main_pushes_are_independent(self):
        group, _ = _concurrency_of(WORKFLOWS[0])
        runs = [_group_of(group, "CI", "push", run_id=rid)
                for rid in (46230149195, 46231432990, 46231433001)]
        self.assertEqual(len(set(runs)), 3)

    def test_push_and_dispatch_do_not_share_a_group(self):
        group, _ = _concurrency_of(WORKFLOWS[0])
        push = _group_of(group, "CI", "push", run_id=46230149195)
        dispatch = _group_of(group, "CI", "workflow_dispatch",
                             run_id=46230149196)
        self.assertNotEqual(push, dispatch)

    def test_multiple_dispatches_are_independent(self):
        group, _ = _concurrency_of(WORKFLOWS[0])
        runs = [_group_of(group, "CI", "workflow_dispatch", run_id=rid)
                for rid in (1, 2, 3)]
        self.assertEqual(len(set(runs)), 3)

    def test_pr_and_non_pr_runs_do_not_interfere(self):
        group, _ = _concurrency_of(WORKFLOWS[0])
        pr = _group_of(group, "CI", "pull_request", pr_number=897,
                       run_id=46230149195)
        push = _group_of(group, "CI", "push", run_id=46231432990)
        self.assertNotEqual(pr, push)

    def test_old_template_collides_push_and_dispatch(self):
        # RED fixture: the pre-B2 ref-only template puts a main push and a
        # main dispatch in one group, which is exactly the pending-run
        # replacement the review reported.
        push = _group_of(OLD_GROUP, "CI", "push", run_id=46230149195)
        dispatch = _group_of(OLD_GROUP, "CI", "workflow_dispatch",
                             run_id=46230149196)
        self.assertEqual(push, dispatch)

    def test_cancelled_runs_cannot_report_success(self):
        # A cancelled old HEAD must never satisfy a Required check: every
        # gate asserts result == success. The only == "skipped" comparison
        # allowed is the documented docs-only branch, which additionally
        # requires scope success (and the fast path stays disabled, so it
        # is currently unreachable).
        for workflow in WORKFLOWS:
            text = (ROOT / workflow).read_text(encoding="utf-8")
            for match in re.finditer(
                    r'test "\$\{\{ needs\.[\w-]+\.result \}\}"'
                    r' (=|!=) "(\w+)"', text):
                op, value = match.group(1), match.group(2)
                with self.subTest(workflow=workflow, gate=match.group(0)):
                    if value == "skipped":
                        step_start = text.rfind("run: |", 0, match.start())
                        step = text[step_start:match.end() + 500]
                        self.assertIn("docs_only", step,
                                      "skipped is only valid via the "
                                      "validated docs-only scope")
                    else:
                        self.assertEqual((op, value), ("=", "success"))


if __name__ == "__main__":
    unittest.main()
