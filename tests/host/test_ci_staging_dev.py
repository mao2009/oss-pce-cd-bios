"""Contract tests for the staging dev workflow (Issue #895, Agents A+B).

Labels may only escalate, never lower: the effective level is the maximum
of the automatic level and every recognised floor. The executor runs
exactly the effective command list and stops at the first failure.
"""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ci_staging_execute as exe  # noqa: E402
import ci_staging_floor as floor  # noqa: E402
from test_staging_select import FULL_L3_SEQUENCE  # noqa: E402

WORKFLOW = ROOT / ".github/workflows/staging-dev.yml"

REQUIRED_CHECKS = ("bios-dev", "verify", "guard-bios-dev",
                   "guard-verify", "guard-core-harness", "guard-bcdbin-core")


CANON_MAKE = {"make": "check"}


def _plan(level="L1", selected=None):
    return {"level": level, "fallback": False, "fallback_reason": "none",
            "selected": [dict(CANON_MAKE)] if selected is None else selected,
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
        selected = [{"make": "build"}, {"make": "check"}]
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
        # Canonical commands only; execution itself is mocked so the
        # contract test stays hermetic (real make targets run in CI).
        plan = {"level": "L0",
                "commands": [{"make": "build"}, {"make": "check"}]}
        with mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            code, results = self._run_plan(plan)
        self.assertEqual(code, 0)
        self.assertEqual(len(results["commands"]), 2)
        self.assertEqual([c["argv"] for c in results["commands"]],
                         [["make", "build"], ["make", "check"]])

    def test_progress_is_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "results.json"
            plan_path.write_text(json.dumps(
                {"level": "L0", "commands": [{"make": "check"}]}),
                encoding="utf-8")
            buf = io.StringIO()
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(returncode=0,
                                             stdout="", stderr="")
                with redirect_stdout(buf):
                    code = exe.execute(str(plan_path), str(out_path),
                                       require_cc65=False)
            self.assertEqual(code, 0)
            self.assertIn("+ make check", buf.getvalue())
            self.assertIn("= exit 0", buf.getvalue())

    def test_failure_stops_at_first(self):
        plan = {"level": "L0",
                "commands": [{"make": "build"}, {"make": "check"}]}
        with mock.patch("subprocess.run") as run:
            run.side_effect = [mock.Mock(returncode=1, stdout="", stderr=""),
                               mock.Mock(returncode=0, stdout="", stderr="")]
            code, results = self._run_plan(plan)
        self.assertNotEqual(code, 0)
        self.assertEqual(len(results["commands"]), 1)

    def test_raw_make_resolves_only_known_targets(self):
        self.assertEqual(exe._resolve_argv({"make": "check"}),
                         ["make", "check"])
        self.assertIsNone(exe._resolve_argv({"make": "no-such-target"}))
        self.assertIsNone(exe._resolve_argv({"make": "check", "x": 1}))
        self.assertIsNone(exe._resolve_argv({"script": "x.py"}))
        self.assertIsNone(exe._resolve_argv("make check"))

    def test_noncanonical_argv_rejected_without_executing(self):
        # R2-2: arbitrary binaries, unknown targets/scripts, extra args,
        # and descriptor mismatches never resolve -- and never run.
        bad = [{"argv": ["true"]},
               {"argv": ["make", "no-such-target"]},
               {"argv": ["python3", "tests/host/evil.py"]},
               {"argv": ["python3", "/tmp/evil.py"]},
               {"argv": ["python3", "tests/integration/geargrafx_api.py",
                          "--evil"]},
               {"argv": ["python3", "tests/integration/geargrafx_api.py",
                          "; rm -rf /"]},
               {"argv": ["python3", "tests/integration/does-not-exist.py"]},
               {"make": "check", "argv": ["true"]},
               {"make": "check", "argv": ["make", "build"]}]
        for entry in bad:
            with self.subTest(entry=entry):
                self.assertIsNone(exe._resolve_argv(entry))
        with mock.patch("subprocess.run") as run:
            code, results = self._run_plan(
                {"level": "L0", "commands": [{"argv": ["true"]}]})
        self.assertNotEqual(code, 0)
        run.assert_not_called()
        self.assertIsNone(results["commands"][0]["argv"])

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


class EventFloorTests(unittest.TestCase):
    """B2: event kind + draft state set an explicit floor (Issue #895)."""
    def test_ready_for_review_is_l3(self):
        level, _, _ = floor.effective_level(
            "L1", [], event_name="pull_request",
            action="ready_for_review", draft=False)
        self.assertEqual(level, "L3")

    def test_non_draft_pr_is_l3(self):
        level, _, _ = floor.effective_level(
            "L1", [], event_name="pull_request",
            action="synchronize", draft=False)
        self.assertEqual(level, "L3")

    def test_manual_dispatch_is_l3(self):
        level, _, _ = floor.effective_level(
            "L1", [], event_name="workflow_dispatch",
            action=None, draft=None)
        self.assertEqual(level, "L3")

    def test_draft_pr_uses_auto(self):
        level, _, _ = floor.effective_level(
            "L1", [], event_name="pull_request",
            action="synchronize", draft=True)
        self.assertEqual(level, "L1")

    def test_draft_pr_label_still_escalates(self):
        level, _, _ = floor.effective_level(
            "L1", ["ci:L2"], event_name="pull_request",
            action="synchronize", draft=True)
        self.assertEqual(level, "L2")

    def test_labels_never_lower_event_floor(self):
        level, _, _ = floor.effective_level(
            "L1", ["ci:L0", "ci:L1"], event_name="pull_request",
            action="synchronize", draft=False)
        self.assertEqual(level, "L3")

    def test_unknown_draft_state_fails_closed(self):
        level, _, _ = floor.effective_level(
            "L1", [], event_name="pull_request",
            action="synchronize", draft=None)
        self.assertEqual(level, "L3")

    def test_event_context_reads_payload(self):
        event = {"action": "labeled",
                 "pull_request": {
                     "draft": True,
                     "labels": [{"name": "ci:L2"}, "plain"]},
                 "label": {"name": "ci:L2"}}
        action, draft, labels, event_label = floor.event_context(event)
        self.assertEqual(action, "labeled")
        self.assertTrue(draft)
        self.assertEqual(labels, ["ci:L2", "plain"])
        self.assertEqual(event_label, "ci:L2")

    def test_event_context_tolerates_odd_shapes(self):
        self.assertEqual(floor.event_context({}),
                         (None, None, [], None))
        self.assertEqual(floor.event_context(None),
                         (None, None, [], None))
        action, draft, labels, event_label = floor.event_context(
            {"pull_request": {"draft": "yes", "labels": {}}})
        self.assertIsNone(draft)
        self.assertEqual(labels, [])


class InjectionSafetyTests(unittest.TestCase):
    """B1: hostile label text stays data (Issue #895)."""
    NASTY = ["it's-quoted", 'say "hi"', "line1\nline2",
             "$(touch PWNED)", "`reboot`", "semi;colon",
             "brace-${{ github.token }}", "pipe|amp&hash#"]

    def _payload(self, labels, action="synchronize", draft=True,
                 trigger=None):
        event = {"action": action,
                 "pull_request": {
                     "draft": draft,
                     "labels": [{"name": name} for name in labels]}}
        if trigger is not None:
            event["label"] = {"name": trigger}
        return event

    def _run_floor(self, tmp, event, auto="L1"):
        plan_path = Path(tmp) / "plan.json"
        out_path = Path(tmp) / "effective.json"
        event_path = Path(tmp) / "event.json"
        plan_path.write_text(json.dumps(
            {"level": auto, "selected": [{"make": "check"}]}),
            encoding="utf-8")
        event_path.write_text(json.dumps(event), encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GITHUB_EVENT_PATH", None)
            os.environ.pop("GITHUB_EVENT_NAME", None)
            code = floor.main([str(plan_path), "--out", str(out_path),
                               "--event-path", str(event_path),
                               "--event-name", "pull_request"])
        self.assertEqual(code, 0)
        return json.loads(out_path.read_text(encoding="utf-8"))

    def test_hostile_labels_round_trip_as_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run_floor(tmp, self._payload(self.NASTY))
            self.assertEqual(result["labels"], self.NASTY)
            self.assertEqual(result["effective_level"], "L1")
            # Nothing was executed or interpolated: the $(...) marker
            # must not exist anywhere near the run.
            self.assertFalse((Path(tmp) / "PWNED").exists())

    def test_hostile_trigger_label_stays_data(self):
        trigger = "x'; $(touch PWNED2) -- '"
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run_floor(
                tmp, self._payload([trigger], action="labeled",
                                   trigger=trigger))
            self.assertIn(trigger, result["labels"])
            self.assertFalse((Path(tmp) / "PWNED2").exists())

    def test_event_path_env_var_is_read_as_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "effective.json"
            event_path = Path(tmp) / "event.json"
            plan_path.write_text(json.dumps(
                {"level": "L1",
                 "selected": [{"make": "check"}]}),
                encoding="utf-8")
            event_path.write_text(json.dumps(
                self._payload(["o'clock", "a\nb", "$(x)"])),
                encoding="utf-8")
            env = {"GITHUB_EVENT_PATH": str(event_path),
                   "GITHUB_EVENT_NAME": "pull_request"}
            with mock.patch.dict(os.environ, env):
                code = floor.main([str(plan_path), "--out",
                                   str(out_path)])
            self.assertEqual(code, 0)
            result = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(result["labels"],
                             ["o'clock", "a\nb", "$(x)"])

    def test_bad_event_payload_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            plan_path.write_text(json.dumps(
                {"level": "L1",
                 "selected": [{"make": "check"}]}),
                encoding="utf-8")
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("GITHUB_EVENT_PATH", None)
                os.environ.pop("GITHUB_EVENT_NAME", None)
                code = floor.main(
                    [str(plan_path), "--out", str(tmp) + "/o.json",
                     "--event-path", str(bad),
                     "--event-name", "pull_request"])
            self.assertEqual(code, 1)

    def test_workflow_embeds_no_event_strings_in_shell(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("toJSON", text)
        step = text[text.index("id: floor"):
                    text.index("Upload staging plan")]
        self.assertNotIn("${{", step)


class FailClosedFloorTests(unittest.TestCase):
    """B3: bad plans fall back to full L3, never silent GREEN."""
    def _fallback(self, plan, **kwargs):
        result = floor.apply_floor(plan, [], **kwargs)
        self.assertEqual(result["effective_level"], "L3")
        self.assertEqual(result["commands"],
                         [dict(entry) for entry in FULL_L3_SEQUENCE])
        return result

    def test_unknown_level_runs_full_l3(self):
        self._fallback({"level": "L9",
                       "selected": [{"make": "check"}]})

    def test_non_dict_plan_runs_full_l3(self):
        self._fallback(None)
        self._fallback([{"argv": ["true"]}])

    def test_empty_selection_runs_full_l3(self):
        self._fallback({"level": "L1", "selected": []})

    def test_missing_selection_runs_full_l3(self):
        self._fallback({"level": "L1"})

    def test_non_list_selection_runs_full_l3(self):
        self._fallback({"level": "L1", "selected": "true"})

    def test_bad_entries_run_full_l3(self):
        for bad in ("make check", {"make": "no-such-target"},
                    {"make": "check", "x": 1}, {"script": "x.py"},
                    {"argv": []}, {"argv": ["true"]},
                    {"argv": ["true", ""]},
                    {"argv": ["make", "no-such-target"]},
                    {"argv": ["python3", "tests/host/evil.py"]},
                    {"argv": ["python3",
                              "tests/integration/geargrafx_api.py",
                              "--evil"]},
                    {"make": "check", "argv": ["true"]}):
            with self.subTest(bad=bad):
                self._fallback({"level": "L1",
                               "selected": [bad, {"make": "check"}]})

    def test_entry_check_matches_executor(self):
        entries = [{"argv": ["true"]}, {"argv": []},
                   {"argv": ["a", ""]}, {"argv": "x"},
                   {"argv": ["make", "check"]},
                   {"make": "check", "argv": ["make", "check"],
                    "env": {"OSS_PCE_REQUIRE_CC65": "1"}},
                   {"make": "check"}, {"make": "nope"},
                   {"make": "check", "x": 1}, {"script": "x.py"},
                   "make check", None, {}, {"make": 123}]
        for entry in entries:
            with self.subTest(entry=entry):
                self.assertEqual(
                    floor._entry_executable(entry),
                    exe._resolve_argv(entry) is not None)

    def test_valid_selection_still_passes_through(self):
        selected = [{"make": "build"}, {"make": "check"}]
        result = floor.apply_floor(_plan("L1", selected), [],
                                   event_name="pull_request",
                                   action="synchronize", draft=True)
        self.assertEqual(result["effective_level"], "L1")
        self.assertEqual(result["commands"], selected)


class ExecutorHandoffTests(unittest.TestCase):
    """B3: the executor runs the declared effective level, fail-closed."""
    def test_empty_commands_never_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            plan_path.write_text(json.dumps(
                {"effective_level": "L1", "commands": []}),
                encoding="utf-8")
            with self.assertRaises(ValueError):
                exe.execute(str(plan_path), str(Path(tmp) / "r.json"),
                            require_cc65=False)

    def test_unknown_level_rejected(self):
        with self.assertRaises(ValueError):
            exe.validate_handoff({"level": "L9",
                                  "commands": [{"argv": ["true"]}]},
                                 "plan")

    def test_bad_entry_fails_loud_not_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "results.json"
            plan_path.write_text(json.dumps(
                {"level": "L1",
                 "commands": [{"make": "no-such-target"}]}),
                encoding="utf-8")
            code = exe.execute(str(plan_path), str(out_path),
                               require_cc65=False)
            self.assertNotEqual(code, 0)
            results = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertIsNone(results["commands"][0]["argv"])

    def test_l3_must_cover_full_sequence(self):
        with self.assertRaises(ValueError):
            exe.validate_handoff({"effective_level": "L3",
                                  "commands": [{"argv": ["true"]}]},
                                 "plan")
        level, commands = exe.validate_handoff(
            floor.apply_floor(_plan("L1"), ["ci:full"]), "plan")
        self.assertEqual(level, "L3")
        self.assertEqual(len(commands), len(FULL_L3_SEQUENCE))

    def test_l3_plus_l4_sweep_validates(self):
        result = floor.apply_floor(_plan("L1"), ["ci:L4"],
                                   event_name="pull_request",
                                   action="labeled",
                                   event_label="ci:L4", draft=True)
        level, commands = exe.validate_handoff(result, "plan")
        self.assertEqual(level, "L1")
        self.assertEqual(commands[-1], {"make": "dev-mul16s-sweep"})

    def test_executor_runs_effective_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "results.json"
            plan_path.write_text(json.dumps(
                {"auto_level": "L0", "effective_level": "L1",
                 "commands": [{"make": "check"}]}),
                encoding="utf-8")
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(returncode=0,
                                             stdout="", stderr="")
                code = exe.execute(str(plan_path), str(out_path),
                                   require_cc65=False)
            self.assertEqual(code, 0)
            results = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(results["level"], "L1")
            self.assertTrue(results["advisory_only"])


class L4EventMatrixTests(unittest.TestCase):
    """B4: L4 runs only on the explicit opt-in event, additive to L3."""
    def _l4(self, labels, **kwargs):
        return floor.apply_floor(_plan("L1"), labels, **kwargs)

    def test_labeled_l4_runs_on_draft(self):
        result = self._l4(["ci:L4"], event_name="pull_request",
                          action="labeled", event_label="ci:L4",
                          draft=True)
        self.assertTrue(result["l4_opt_in"])
        self.assertEqual(result["effective_level"], "L1")
        self.assertEqual(result["commands"][-1],
                         {"make": "dev-mul16s-sweep"})

    def test_synchronize_does_not_rerun_l4(self):
        result = self._l4(["ci:L4"], event_name="pull_request",
                          action="synchronize", event_label=None,
                          draft=True)
        self.assertFalse(result["l4_opt_in"])
        self.assertNotIn({"make": "dev-mul16s-sweep"},
                         result["commands"])

    def test_removal_clears_l4(self):
        result = self._l4([], event_name="pull_request",
                          action="unlabeled", event_label="ci:L4",
                          draft=True)
        self.assertFalse(result["l4_opt_in"])

    def test_unrelated_label_does_not_trigger_l4(self):
        result = self._l4(["ci:L4", "ci:L2"], event_name="pull_request",
                          action="labeled", event_label="ci:L2",
                          draft=True)
        self.assertFalse(result["l4_opt_in"])
        # R2-1: escalated above auto, so the full-L3 sequence runs and
        # the declared level is L3 (the requested floor stays visible).
        self.assertEqual(result["requested_level"], "L2")
        self.assertEqual(result["effective_level"], "L3")
        self.assertEqual(result["commands"],
                         [dict(entry) for entry in FULL_L3_SEQUENCE])

    def test_readd_rearms_l4(self):
        off = self._l4([], event_name="pull_request",
                       action="unlabeled", event_label="ci:L4",
                       draft=True)
        on = self._l4(["ci:L4"], event_name="pull_request",
                      action="labeled", event_label="ci:L4",
                      draft=True)
        self.assertFalse(off["l4_opt_in"])
        self.assertTrue(on["l4_opt_in"])

    def test_legacy_label_without_event_still_opts_in(self):
        result = self._l4(["ci:L4"])
        self.assertTrue(result["l4_opt_in"])

    def test_l4_is_in_addition_to_l3_never_substitute(self):
        result = self._l4(["ci:L4"], event_name="pull_request",
                          action="labeled", event_label="ci:L4",
                          draft=False)
        self.assertEqual(result["effective_level"], "L3")
        self.assertTrue(result["l4_opt_in"])
        self.assertEqual(
            result["commands"][:-1],
            [dict(entry) for entry in FULL_L3_SEQUENCE])
        self.assertEqual(result["commands"][-1],
                         {"make": "dev-mul16s-sweep"})

class EscalationDeclaresL3Tests(unittest.TestCase):
    """R2-1: declared level == command set == reported result, always.

    The floor cannot regenerate a genuine L1/L2 set, so any escalation
    above auto runs the full local-L3 sequence and declares L3. The
    pre-fallback floor stays visible as requested_level for audit.
    """
    def _escalated(self, auto, labels, **kwargs):
        result = floor.apply_floor(_plan(auto), labels, **kwargs)
        self.assertEqual(result["commands"],
                         [dict(entry) for entry in FULL_L3_SEQUENCE])
        self.assertEqual(result["effective_level"], "L3")
        level, commands = exe.validate_handoff(result, "plan")
        self.assertEqual(level, "L3")
        self.assertEqual(len(commands), len(FULL_L3_SEQUENCE))
        return result

    def test_l0_to_l1_escalation_declares_l3(self):
        result = self._escalated("L0", ["ci:L1"])
        self.assertEqual(result["requested_level"], "L1")

    def test_l0_to_l2_escalation_declares_l3(self):
        result = self._escalated("L0", ["ci:L2"])
        self.assertEqual(result["requested_level"], "L2")

    def test_l1_to_l2_escalation_declares_l3(self):
        result = self._escalated("L1", ["ci:L2"])
        self.assertEqual(result["requested_level"], "L2")

    def test_l1_to_l3_escalation_declares_l3(self):
        result = self._escalated("L1", ["ci:L3"])
        self.assertEqual(result["requested_level"], "L3")

    def test_ready_for_review_runs_full_l3(self):
        result = self._escalated("L1", [], event_name="pull_request",
                                 action="ready_for_review", draft=False)
        self.assertEqual(result["requested_level"], "L3")

    def test_workflow_dispatch_runs_full_l3(self):
        result = self._escalated("L1", [], event_name="workflow_dispatch",
                                 action=None, draft=None)
        self.assertEqual(result["requested_level"], "L3")

    def test_non_draft_pr_runs_full_l3(self):
        result = self._escalated("L1", ["ci:L0"], event_name="pull_request",
                                 action="synchronize", draft=False)
        self.assertEqual(result["requested_level"], "L3")

    def test_label_removal_recomputes_commands(self):
        selected = [{"make": "build"}, {"make": "check"}]
        with_floor = floor.apply_floor(_plan("L1", selected), ["ci:L3"])
        self.assertEqual(with_floor["effective_level"], "L3")
        self.assertEqual(with_floor["commands"],
                         [dict(entry) for entry in FULL_L3_SEQUENCE])
        without = floor.apply_floor(_plan("L1", selected), [])
        self.assertEqual(without["effective_level"], "L1")
        self.assertEqual(without["requested_level"], "L1")
        self.assertEqual(without["commands"], selected)


class ArgvVocabularyTests(unittest.TestCase):
    """R2-2: one shared vocabulary contract in floor and executor."""
    RENDERED_MAKE = {"make": "check", "argv": ["make", "check"],
                     "env": {"OSS_PCE_REQUIRE_CC65": "1"}}
    RENDERED_UNITTEST = {
        "unittest": "test_api_contracts.py", "suite": "host",
        "argv": ["python3", "-m", "unittest", "discover",
                 "-s", "tests/host", "-p", "test_api_contracts.py", "-v"],
        "env": {"OSS_PCE_REQUIRE_CC65": "1"}}
    RENDERED_SCRIPT = {
        "script": "tests/integration/geargrafx_api.py",
        "argv": ["python3", "tests/integration/geargrafx_api.py"],
        "env": {"OSS_PCE_REQUIRE_CC65": "1"}}

    def test_arbitrary_binary_rejected(self):
        for entry in ({"argv": ["true"]}, {"argv": ["false"]},
                      {"argv": ["echo", "hi"]}, {"argv": ["/bin/true"]}):
            with self.subTest(entry=entry):
                self.assertIsNone(exe._resolve_argv(entry))
                self.assertFalse(floor._entry_executable(entry))
                result = floor.apply_floor(_plan("L1", [entry]), [])
                self.assertEqual(result["effective_level"], "L3")
                self.assertEqual(result["commands"],
                                 [dict(e) for e in FULL_L3_SEQUENCE])

    def test_unknown_make_target_rejected(self):
        entry = {"argv": ["make", "no-such-target"]}
        self.assertIsNone(exe._resolve_argv(entry))
        self.assertIsNone(exe._resolve_argv({"make": "no-such-target"}))
        self.assertFalse(floor._entry_executable(entry))

    def test_unlisted_script_rejected(self):
        for script in ("tests/host/evil.py", "/tmp/evil.py",
                       "tests/integration/../../etc/evil.py",
                       "tests/integration/does-not-exist.py",
                       "other/dir/x.py"):
            with self.subTest(script=script):
                entry = {"argv": ["python3", script]}
                self.assertIsNone(exe._resolve_argv(entry))
                self.assertFalse(floor._entry_executable(entry))

    def test_bad_args_rejected(self):
        base = ["python3", "tests/integration/geargrafx_api.py"]
        for argv in (base + ["--evil"], base + ["; rm -rf /"],
                     base + ["$(touch PWNED)"], base + [""],
                     ["make", "check", "extra"],
                     ["python3", "-m", "unittest", "discover",
                      "-s", "tests/host", "-p", "../evil.py", "-v"],
                     ["python3", "-m", "unittest", "discover",
                      "-s", "tests/host", "-p", "a;b.py", "-v"]):
            with self.subTest(argv=argv):
                self.assertIsNone(exe._resolve_argv({"argv": argv}))

    def test_descriptor_mismatch_rejected(self):
        self.assertIsNone(exe._resolve_argv(
            {"make": "check", "argv": ["true"]}))
        self.assertIsNone(exe._resolve_argv(
            {"make": "check", "argv": ["make", "build"]}))

    def test_empty_command_list_rejected(self):
        result = floor.apply_floor({"level": "L1", "selected": []}, [])
        self.assertEqual(result["effective_level"], "L3")
        with self.assertRaises(ValueError):
            exe.validate_handoff({"effective_level": "L1",
                                  "commands": []}, "plan")

    def test_l3_missing_mandatory_command_rejected(self):
        with self.assertRaises(ValueError):
            exe.validate_handoff(
                {"effective_level": "L3",
                 "commands": [{"make": "check",
                              "argv": ["make", "check"]}]}, "plan")

    def test_l4_without_opt_in_appends_nothing(self):
        result = floor.apply_floor(
            _plan("L1"), ["ci:L4"], event_name="pull_request",
            action="synchronize", event_label=None, draft=True)
        self.assertFalse(result["l4_opt_in"])
        self.assertNotIn({"make": "dev-mul16s-sweep"}, result["commands"])
        level, _ = exe.validate_handoff(result, "plan")
        self.assertEqual(level, result["effective_level"])

    def test_all_canonical_selector_forms_pass(self):
        # R3: the manual-only L4 sweep is NOT a normal L0-L3 form; it
        # resolves only with the explicit L4 gate (allow_l4=True).
        entries = [dict(self.RENDERED_MAKE), dict(self.RENDERED_UNITTEST),
                   dict(self.RENDERED_SCRIPT), {"make": "build"}]
        for entry in entries:
            with self.subTest(entry=entry):
                self.assertIsNotNone(exe._resolve_argv(entry))
                self.assertTrue(floor._entry_executable(entry))
        result = floor.apply_floor(_plan("L1", [dict(e) for e in entries]),
                                   [], event_name="pull_request",
                                   action="synchronize", draft=True)
        self.assertEqual(result["effective_level"], "L1")
        self.assertEqual(result["commands"], entries)
        level, _ = exe.validate_handoff(result, "plan")

    def test_l4_sweep_needs_explicit_gate(self):
        # R3: one shared contract -- normal validation rejects the
        # sweep in raw and argv forms; only allow_l4=True resolves it.
        from ci_staging_commands import is_l4_sweep  # noqa: E402
        for entry in ({"make": "dev-mul16s-sweep"},
                      {"argv": ["make", "dev-mul16s-sweep"]},
                      {"make": "dev-mul16s-sweep",
                       "argv": ["make", "dev-mul16s-sweep"]}):
            with self.subTest(entry=entry):
                self.assertTrue(is_l4_sweep(entry))
                self.assertIsNone(exe._resolve_argv(entry))
                self.assertFalse(floor._entry_executable(entry))
                self.assertIsNotNone(
                    exe._resolve_argv(entry, allow_l4=True))
        # Malformed sweep attempts stay unexecutable even with the gate.
        for bad in ({"make": "dev-mul16s-sweep", "argv": ["true"]},
                    {"make": "dev-mul16s-sweep",
                     "argv": ["make", "build"]},
                    {"make": "dev-mul16s-sweep", "x": 1}):
            with self.subTest(bad=bad):
                self.assertTrue(is_l4_sweep(bad))
                self.assertIsNone(exe._resolve_argv(bad, allow_l4=True))

    def test_l4_sweep_in_selection_falls_back_to_l3(self):
        # R3 (1)(3): a Draft/sync/no-labels L0 plan holding the sweep
        # (raw or argv form) is unusable -> canonical full-L3 fallback.
        for sweep in ({"make": "dev-mul16s-sweep"},
                      {"argv": ["make", "dev-mul16s-sweep"]}):
            with self.subTest(sweep=sweep):
                result = floor.apply_floor(
                    _plan("L0", [{"make": "check"}, dict(sweep)]), [],
                    event_name="pull_request", action="synchronize",
                    draft=True)
                self.assertEqual(result["effective_level"], "L3")
                self.assertEqual(result["commands"],
                                 [dict(e) for e in FULL_L3_SEQUENCE])
                level, _ = exe.validate_handoff(result, "plan")
                self.assertEqual(level, "L3")

    def test_l4_sweep_without_opt_in_rejected_by_executor(self):
        # R3 (2): L3 base plus an appended sweep without opt-in raises.
        with self.assertRaises(ValueError):
            exe.validate_handoff(
                {"effective_level": "L3", "l4_opt_in": False,
                 "commands": ([dict(e) for e in FULL_L3_SEQUENCE]
                                + [{"make": "dev-mul16s-sweep"}])},
                "plan")
        with self.assertRaises(ValueError):
            exe.validate_handoff(
                {"effective_level": "L1", "l4_opt_in": False,
                 "commands": [{"make": "check"},
                                {"argv": ["make",
                                         "dev-mul16s-sweep"]}]},
                "plan")

    def test_l4_gate_rejects_duplicates_and_non_trailing(self):
        # R3 (4)(5): genuine opt-in allows exactly ONE trailing sweep.
        base = [{"make": "check"}]
        with self.assertRaises(ValueError):
            exe.validate_handoff(
                {"effective_level": "L1", "l4_opt_in": True,
                 "commands": base + [{"make": "dev-mul16s-sweep"},
                                       {"make": "dev-mul16s-sweep"}]},
                "plan")
        with self.assertRaises(ValueError):
            exe.validate_handoff(
                {"effective_level": "L1", "l4_opt_in": True,
                 "commands": [{"make": "dev-mul16s-sweep"},
                                {"make": "check"}]},
                "plan")
        # Genuine opt-in: exactly one trailing sweep validates and runs.
        level, commands = exe.validate_handoff(
            {"effective_level": "L1", "l4_opt_in": True,
             "commands": base + [{"make": "dev-mul16s-sweep"}]},
            "plan")
        self.assertEqual(level, "L1")
        self.assertEqual(commands[-1], {"make": "dev-mul16s-sweep"})

    def test_l4_malformed_opt_in_never_opts_in(self):
        # R3 (6): only the boolean True opts in; "true"/1 stay closed.
        for bad_opt_in in ("true", "1", 1, ["ci:L4"]):
            with self.subTest(bad_opt_in=bad_opt_in):
                with self.assertRaises(ValueError):
                    exe.validate_handoff(
                        {"effective_level": "L1",
                         "l4_opt_in": bad_opt_in,
                         "commands": [{"make": "check"},
                                        {"make": "dev-mul16s-sweep"}]},
                        "plan")

    def test_l4_genuine_opt_in_runs_single_trailing_sweep(self):
        # R3 (7): the explicit labeled: ci:L4 event appends exactly one
        # trailing sweep and the handoff validates at the required level.
        result = floor.apply_floor(
            _plan("L1"), ["ci:L4"], event_name="pull_request",
            action="labeled", event_label="ci:L4", draft=True)
        self.assertTrue(result["l4_opt_in"])
        self.assertEqual(result["commands"][-1],
                         {"make": "dev-mul16s-sweep"})
        self.assertEqual(
            sum(1 for e in result["commands"]
                if e.get("make") == "dev-mul16s-sweep"), 1)
        level, commands = exe.validate_handoff(result, "plan")
        self.assertEqual(level, result["effective_level"])
        self.assertEqual(commands[-1], {"make": "dev-mul16s-sweep"})

    def test_l4_opt_in_without_sweep_rejected_at_l1(self):
        # R4 Case A (L1): strict opt-in holds zero sweeps, so the
        # handoff and the executor path both reject pre-execution
        # with zero subprocess calls (never GREEN without the sweep).
        plan = {"effective_level": "L1", "l4_opt_in": True,
                "commands": [{"make": "check"}]}
        with self.assertRaises(ValueError):
            exe.validate_handoff(plan, "plan")
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "results.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(returncode=0,
                                             stdout="", stderr="")
                with self.assertRaises(ValueError):
                    exe.execute(str(plan_path), str(out_path),
                                require_cc65=False)
                self.assertEqual(run.call_count, 0)

    def test_l4_opt_in_without_sweep_rejected_at_l3(self):
        # R4 Case B (L3): full-L3 coverage alone does not satisfy a
        # strict opt-in; zero sweeps still rejects pre-execution with
        # zero subprocess calls.
        plan = {"effective_level": "L3", "l4_opt_in": True,
                "commands": [dict(entry)
                               for entry in FULL_L3_SEQUENCE]}
        with self.assertRaises(ValueError):
            exe.validate_handoff(plan, "plan")
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "results.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(returncode=0,
                                             stdout="", stderr="")
                with self.assertRaises(ValueError):
                    exe.execute(str(plan_path), str(out_path),
                                require_cc65=False)
                self.assertEqual(run.call_count, 0)


if __name__ == "__main__":
    unittest.main()
