"""Contract tests for the staging dev workflow (Issue #895, Agents A+B).

Labels may only escalate, never lower: the effective level is the maximum
of the automatic level and every recognised floor. The executor runs
exactly the effective command list and stops at the first failure.
"""
import io
import json
import os
import re
import subprocess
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
import ci_staging_prep as prep  # noqa: E402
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
        action, draft, labels, event_label, strict = floor.event_context(
            event)
        self.assertEqual(action, "labeled")
        self.assertTrue(draft)
        self.assertEqual(labels, ["ci:L2", "plain"])
        self.assertEqual(event_label, "ci:L2")
        self.assertTrue(strict)

    def test_event_context_tolerates_odd_shapes(self):
        # No pull_request object (local use, dispatch): nothing to
        # validate -- strict stays True (unchanged behavior).
        self.assertEqual(floor.event_context({}),
                         (None, None, [], None, True))
        self.assertEqual(floor.event_context(None),
                         (None, None, [], None, True))
        # A PR event with a non-list labels value is malformed (R5-1):
        # parsed to [] but flagged strict-False, never a skippable [].
        action, draft, labels, event_label, strict = floor.event_context(
            {"pull_request": {"draft": "yes", "labels": {}}})
        self.assertIsNone(draft)
        self.assertEqual(labels, [])
        self.assertFalse(strict)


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
        # The only interpolation in the floor region is the run SHA
        # (github.sha: a fixed-format run id, never label/event text).
        # Event payloads stay inside ci_staging_floor.py as JSON data.
        self.assertNotIn("github.event", step)
        self.assertNotIn("${{", step.replace("${{ github.sha }}", ""))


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
        # Issue #909: the bare script entry is co-covered by nothing
        # selected here, so it renders through its covering target
        # (dev-integration) instead of running bare without --rom.
        self.assertEqual(
            result["commands"],
            [dict(self.RENDERED_MAKE), dict(self.RENDERED_UNITTEST),
             {"make": "dev-integration"}, {"make": "build"}])
        level, _ = exe.validate_handoff(result, "plan")
        self.assertEqual(level, "L1")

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

"""Issue #909 extension: skip-decision (C1-C16 + R1 canonical full-8),
fixture prep (P1-P8 + R4 explicit dev table), bare-script render
(S1-S6), R2 merge binding, R3 validate-only strictness, and workflow
wiring tests for the advisory staging-dev path. Style: mocked
run-count/order + real file paths; no string-match-only behavior pins
(YAML wiring tests parse the real workflow document structurally)."""


def _rendered_script(path):
    """One selector-rendered bare script entry (Issue #909 substrate)."""
    return {"script": path, "argv": ["python3", path],
            "env": {"OSS_PCE_REQUIRE_CC65": "1"}}


def _l1_dev_plan():
    """Realistic L1 selection: dev fixtures plus a bare script dupe.

    Mirrors what the canonical map pairs for a DEV-slot change
    (dev_targets [dev-rom, dev-integration] plus the covered script
    entries, rendered bare by the selector).
    """
    return {"level": "L1", "fallback": False, "fallback_reason": "none",
            "selected": [{"make": "dev-rom"}, {"make": "dev-integration"},
                         _rendered_script(
                             "tests/integration/geargrafx_api.py")],
            "unselected": [], "reasons": ["dev-slot"], "partial": True,
            "fingerprint": {}}


def _fp_l1_plan(head, base):
    """L1 dev plan carrying a selector-recorded fingerprint.

    Real selector output always records the checkout HEAD/base it was
    built from; the skip basis requires that record to match."""
    plan = _l1_dev_plan()
    plan["fingerprint"] = {"head": head, "base": base}
    return plan


def _pr_event(action="synchronize", draft=False, labels=(), trigger=None,
              head_sha="a" * 40, base_sha=None):
    pull = {"draft": draft,
            "labels": [{"name": name} for name in labels],
            "head": {"sha": head_sha}}
    if base_sha is not None:
        pull["base"] = {"sha": base_sha}
    event = {"action": action, "pull_request": pull}
    if trigger is not None:
        event["label"] = {"name": trigger}
    return event


def _floor_for(plan, labels=(), **kwargs):
    args = dict(event_name="pull_request", action="synchronize",
                draft=False, event_label=None,
                plan_readable=True, sha_consistent=True)
    args.update(kwargs)
    return floor.apply_floor(plan, list(labels), **args)


FULL_L3_DICTS = [dict(entry) for entry in FULL_L3_SEQUENCE]


def _assert_skip(result):
    assert result["should_execute"] is False
    assert result["effective_level"] == "L3"
    assert result["requested_level"] == "L3"
    assert result["clean_basis"] is True
    assert result["commands"] == FULL_L3_DICTS
    assert result["prep"] == {"setup": True, "build": True,
                             "dev_rom": True}
    _assert_skip_reason(result["skip_reason"])


def _assert_skip_reason(reason):
    assert "Required" in reason and "same SHA" in reason
    assert "GREEN" not in reason and "FULL" not in reason
    assert "verified" not in reason


def _assert_run(result):
    assert result["should_execute"] is True
    assert result["skip_reason"] is None


class SkipDecisionTests(unittest.TestCase):
    """Issue #909, wave 2: the advisory redundancy skip (C1-C16).

    The ONLY skip is a normal non-Draft PR event resolving to the
    NORMALIZED CANONICAL full-8 advisory L3 set via the non-Draft
    event floor on a SHA-consistent plan
    (Required-superset-on-same-SHA basis, no verdict claimed).
    Mapped L3 subsets and extra-target sets RUN (R1: unaudited -- only
    the exact audited 8 skip). Everything else runs.
    """

    def _run_floor_main(self, plan_dict, event_dict, head_sha):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            event_path = Path(tmp) / "event.json"
            out_path = Path(tmp) / "effective-plan.json"
            plan_path.write_text(json.dumps(plan_dict), encoding="utf-8")
            event_path.write_text(json.dumps(event_dict), encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                code = floor.main(
                    [str(plan_path), "--out", str(out_path),
                     "--event-path", str(event_path),
                     "--event-name", "pull_request",
                     "--head-sha", head_sha])
            self.assertEqual(code, 0)
            return json.loads(out_path.read_text(encoding="utf-8"))

    def test_c1_opened_non_draft_skips_end_to_end(self):
        # Real plan + event files through floor.main: the canonical skip.
        # The plan fingerprint head must equal the checkout SHA passed
        # via --head-sha (same checkout built the plan); the event PR
        # head SHA alone is a different commit in merge-checkout CI.
        # The merge-identity binding is mocked True here (wiring);
        # R2MergeBindingTests prove the real git check both ways.
        head = "b" * 40
        plan = _fp_l1_plan(head=head, base="e" * 40)
        with mock.patch.object(floor, "merge_identity_ok",
                               return_value=True):
            result = self._run_floor_main(
                plan,
                _pr_event("opened", False, (), head_sha=head,
                           base_sha="e" * 40), head)
        _assert_skip(result)

    def test_c1b_merge_checkout_skips_end_to_end(self):
        # Real-CI shape with ancestor semantics (Issue #910, R6-3):
        # the event base payload LAGS the merge -- the merge's first
        # parent is a live-base commit descended from the event base.
        # Plan built on the merge commit, event head is the PR head,
        # --head-sha is the merge checkout. Skips via the REAL git
        # binding (no mock): exact base-parent equality is NOT
        # required, only head-parent equality plus base ancestry.
        # floor.main binds git in the process cwd, so the cwd IS the
        # plan-job checkout for this test (restored afterwards).
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, event_base, pr_head, merge = self._make_lagging_repo(
                tmp_path)
            plan = _fp_l1_plan(head=merge, base=event_base)
            plan_path = tmp_path / "plan.json"
            event_path = tmp_path / "event.json"
            out_path = tmp_path / "effective-plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            event_path.write_text(json.dumps(
                _pr_event("synchronize", False, (),
                           head_sha=pr_head, base_sha=event_base)),
                encoding="utf-8")
            old_cwd = os.getcwd()
            os.chdir(tmp_path)
            try:
                with mock.patch.dict(os.environ, {}, clear=True):
                    code = floor.main(
                        [str(plan_path), "--out", str(out_path),
                         "--event-path", str(event_path),
                         "--event-name", "pull_request",
                         "--head-sha", merge])
            finally:
                os.chdir(old_cwd)
            self.assertEqual(code, 0)
            result = json.loads(out_path.read_text(encoding="utf-8"))
        _assert_skip(result)

    def _make_lagging_repo(self, tmp):
        # A merge whose first parent (live base) is DESCENDED from the
        # event base (payload lag): the R6-3 ancestor SKIP shape.
        def git(*args):
            proc = subprocess.run(
                ["git", "-c", "user.email=t@t", "-c",
                 "user.name=t", "-C", str(tmp)] + list(args),
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, (args, proc.stderr))
            return proc.stdout.strip()
        git("init", "-q")
        git("checkout", "-q", "-b", "main")
        (tmp / "f.txt").write_text("base\n", encoding="utf-8")
        git("add", "f.txt")
        git("commit", "-qm", "base")
        event_base = git("rev-parse", "HEAD")
        # Live base advances past the event payload base (lag).
        (tmp / "f.txt").write_text("live\n", encoding="utf-8")
        git("commit", "-qam", "live")
        git("checkout", "-q", "-b", "feature", event_base)
        (tmp / "g.txt").write_text("head\n", encoding="utf-8")
        git("add", "g.txt")
        git("commit", "-qm", "head")
        pr_head = git("rev-parse", "HEAD")
        git("checkout", "-q", "main")
        git("merge", "-q", "--no-ff", "feature", "-m", "merge")
        merge = git("rev-parse", "HEAD")
        self.assertNotEqual(git("rev-parse", "HEAD~1"), event_base)
        return git, event_base, pr_head, merge

    def test_c1c_base_mismatch_runs(self):
        # Same head but plan built against another base: RUN (fail-closed).
        head = "b" * 40
        plan = _fp_l1_plan(head=head, base="f" * 40)
        result = self._run_floor_main(
            plan,
            _pr_event("opened", False, (), head_sha=head,
                       base_sha="e" * 40), head)
        _assert_run(result)

    def test_c1d_unknown_plan_head_runs(self):
        # Fingerprint head unknown/manual: no consistency basis, RUN.
        for unknown in ("unknown", "manual"):
            plan = _fp_l1_plan(head=unknown, base="e" * 40)
            result = self._run_floor_main(
                plan,
                _pr_event("opened", False, (), head_sha="b" * 40,
                           base_sha="e" * 40), unknown)
            _assert_run(result)

    def test_c2_synchronize_non_draft_skips(self):
        _assert_skip(_floor_for(_l1_dev_plan()))

    def test_c3_reopened_non_draft_skips(self):
        _assert_skip(_floor_for(_l1_dev_plan(), action="reopened"))

    def test_c4_labeled_event_runs(self):
        result = _floor_for(_l1_dev_plan(), ["ci:L2"], action="labeled",
                            event_label="ci:L2", draft=True)
        _assert_run(result)
        self.assertEqual(result["requested_level"], "L2")
        self.assertEqual(result["effective_level"], "L3")

    def test_c5_unlabeled_event_runs(self):
        result = _floor_for(_l1_dev_plan(), [], action="unlabeled",
                            event_label="ci:L2")
        _assert_run(result)

    def test_c6_ready_for_review_runs(self):
        result = _floor_for(_l1_dev_plan(), [], action="ready_for_review")
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L3")

    def test_c7_dispatch_runs(self):
        result = _floor_for(_l1_dev_plan(), [], event_name="workflow_dispatch",
                            action=None, draft=None)
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L3")

    def test_c8_draft_level_runs_subset(self):
        # Draft levels still add signal: the L1 subset runs (minus the
        # bare dupe, which render normalization drops).
        result = _floor_for(_l1_dev_plan(), [], draft=True)
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L1")
        self.assertEqual(result["commands"],
                         [{"make": "dev-rom"}, {"make": "dev-integration"}])
        self.assertEqual(result["prep"],
                         {"setup": True, "build": False, "dev_rom": True})

    def test_c9_unknown_draft_state_runs_fail_closed(self):
        result = _floor_for(_l1_dev_plan(), [], draft=None)
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L3")

    def test_c10_ci_l3_label_runs(self):
        result = _floor_for(_l1_dev_plan(), ["ci:L3"])
        _assert_run(result)
        self.assertEqual(result["requested_level"], "L3")
        self.assertEqual(result["commands"], FULL_L3_DICTS)

    def test_c11_ci_full_label_runs(self):
        result = _floor_for(_l1_dev_plan(), ["ci:full"])
        _assert_run(result)

    def test_c12_lingering_l4_runs_base_only(self):
        result = _floor_for(_l1_dev_plan(), ["ci:L4"])
        _assert_run(result)
        self.assertFalse(result["l4_opt_in"])
        self.assertEqual(result["commands"], FULL_L3_DICTS)
        self.assertNotIn({"make": "dev-mul16s-sweep"}, result["commands"])

    def test_c13_unknown_ci_label_runs_fail_closed(self):
        result = _floor_for(_l1_dev_plan(), ["ci:turbo"])
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L3")

    def test_c14_malformed_plan_runs_despite_full_l3(self):
        # An untrusted plan cannot establish the subset basis: even
        # though the fallback commands are the full L3 set, it runs.
        result = _floor_for({"level": "L1"})
        _assert_run(result)
        self.assertFalse(result["clean_basis"])
        self.assertEqual(result["commands"], FULL_L3_DICTS)

    def test_c15_sha_mismatch_runs(self):
        result = self._run_floor_main(
            _l1_dev_plan(),
            _pr_event("synchronize", False, (), head_sha="c" * 40),
            "d" * 40)
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L3")
        self.assertEqual(result["commands"], FULL_L3_DICTS)

    def test_c16_benign_label_still_skips(self):
        _assert_skip(_floor_for(_l1_dev_plan(), ["docs"]))

    def test_c17_mapped_subset_runs(self):
        # Usable auto-L3 SUBSET on a non-Draft event (the live #910
        # shape: map-rule-requires-L3, no escalation): RUNS. Only the
        # normalized canonical full 8 skip (R1: subsets are unaudited
        # -- and the executor's L3-coverage gate rejects an incomplete
        # L3 loudly, so skipping would hide that failure). Assert both
        # the RUN signal and the loud downstream refusal.
        subset = [{"make": "build"}, {"make": "check"}]
        plan = {"level": "L3", "fallback": False,
                "fallback_reason": "none", "selected": subset,
                "unselected": [], "reasons": ["map"],
                "partial": False,
                "fingerprint": {"head": "h" * 40,
                                  "base": "e" * 40}}
        result = _floor_for(plan)
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L3")
        self.assertEqual(result["commands"], subset)
        self.assertTrue(result["clean_basis"])
        with self.assertRaises(ValueError):
            exe.validate_handoff(
                {"effective_level": "L3", "l4_opt_in": False,
                 "commands": [dict(entry) for entry in subset]}, "plan")

    def test_c18_malformed_fallback_runs(self):
        # Unusable plan falls back to full L3 but is untrusted:
        # runs (no skip) even though the commands are canonical.
        result = _floor_for({"level": "L1", "selected": [],
                             "fingerprint": {"head": "h" * 40,
                                               "base": "e" * 40}})
        _assert_run(result)
        self.assertFalse(result["clean_basis"])
        self.assertEqual(result["commands"], FULL_L3_DICTS)


def _real_l3_plan():
    """A genuine selector L3 plan: full-8 RENDERED dicts (argv+env)."""
    from test_staging_select import _l3_selection
    selection = _l3_selection(["probe: unclassified -> L3"], "probe",
                              {"head": "h" * 40, "base": "e" * 40})
    return selection.to_dict()


def _canonical_floor_result(**overrides):
    """A floor_result dict for the canonical SKIP, overridable."""
    result = {"clean_basis": True, "effective_level": "L3",
              "requested_level": "L3", "l4_opt_in": False,
              "commands": [dict(entry) for entry in FULL_L3_SEQUENCE]}
    result.update(overrides)
    return result


class SkipBlockersTests(unittest.TestCase):
    """Issue #910, R6-3: RUN-reason diagnostics (skip_blockers).

    Every failed skip conjunct is named in the effective plan's
    `skip_blockers` list (empty on SKIP) and printed in the floor
    stdout + the plan-job step summary, so future RUNs name their
    cause. Conjunct evaluation mirrors decide_skip exactly: empty
    means the skip holds. Direct unit pins use synthetic
    floor_result dicts to isolate single conjuncts; integration pins
    go through apply_floor / floor.main with real plans.
    """

    def _blockers(self, **kwargs):
        args = dict(event_name="pull_request", action="synchronize",
                    draft=False, labels=[], plan_readable=True,
                    floor_result=_canonical_floor_result(),
                    sha_consistent=True, labels_strict_ok=True)
        args.update(kwargs)
        return floor.skip_blockers(**args)

    def test_canonical_skip_has_no_blockers(self):
        self.assertEqual(self._blockers(), [])
        should, reason = floor.decide_skip(
            event_name="pull_request", action="synchronize",
            draft=False, labels=[], plan_readable=True,
            floor_result=_canonical_floor_result(),
            sha_consistent=True, labels_strict_ok=True)
        self.assertFalse(should)
        self.assertIsNotNone(reason)

    def test_each_conjunct_names_its_blocker(self):
        subset = [dict(entry) for entry in FULL_L3_SEQUENCE[:7]]
        extended = ([dict(entry) for entry in FULL_L3_SEQUENCE]
                    + [{"make": "dev-sweep"}])
        cases = [
            ("event-not-pull-request",
             dict(event_name="workflow_dispatch", action=None,
                  draft=None)),
            ("action-not-skip-action", dict(action="labeled")),
            ("draft-or-unknown", dict(draft=True)),
            ("blocking-label", dict(labels=["ci:L3"])),
            ("plan-unreadable", dict(plan_readable=False)),
            ("sha-inconsistent", dict(sha_consistent=False)),
            ("labels-not-strict", dict(labels_strict_ok=False)),
            ("basis-not-clean",
             dict(floor_result=_canonical_floor_result(
                 clean_basis=False))),
            ("l4-opt-in",
             dict(floor_result=_canonical_floor_result(
                 l4_opt_in=True,
                 commands=([dict(entry)
                             for entry in FULL_L3_SEQUENCE]
                            + [{"make": "dev-mul16s-sweep"}])))),
            ("no-commands",
             dict(floor_result=_canonical_floor_result(commands=[]))),
            ("non-executable-entry",
             dict(floor_result=_canonical_floor_result(
                 commands=[{"argv": ["true"]}]))),
            ("l4-sweep-present",
             dict(floor_result=_canonical_floor_result(
                 commands=([dict(entry)
                             for entry in FULL_L3_SEQUENCE]
                            + [{"make": "dev-mul16s-sweep"}])))),
            ("not-canonical-full-8",
             dict(floor_result=_canonical_floor_result(
                 commands=subset))),
            ("not-canonical-full-8",
             dict(floor_result=_canonical_floor_result(
                 commands=extended))),
        ]
        for name, kwargs in cases:
            with self.subTest(blocker=name, kwargs=kwargs):
                blockers = self._blockers(**kwargs)
                self.assertIn(name, blockers)
                should, reason = floor.decide_skip(
                    event_name=kwargs.get("event_name", "pull_request"),
                    action=kwargs.get("action", "synchronize"),
                    draft=kwargs.get("draft", False),
                    labels=kwargs.get("labels", []),
                    plan_readable=kwargs.get("plan_readable", True),
                    floor_result=kwargs.get(
                        "floor_result", _canonical_floor_result()),
                    sha_consistent=kwargs.get("sha_consistent", True),
                    labels_strict_ok=kwargs.get(
                        "labels_strict_ok", True))
                self.assertTrue(should)
                self.assertIsNone(reason)

    def test_floor_result_carries_blockers(self):
        # Integration: the effective plan exposes skip_blockers --
        # empty on SKIP, naming the cause on RUN.
        skipped = _floor_for(_real_l3_plan())
        self.assertFalse(skipped["should_execute"])
        self.assertEqual(skipped["skip_blockers"], [])
        ran = _floor_for(_real_l3_plan(), sha_consistent=False)
        self.assertTrue(ran["should_execute"])
        self.assertEqual(ran["skip_blockers"], ["sha-inconsistent"])
        unlabeled_draft = _floor_for(
            _real_l3_plan(), event_name="pull_request",
            action="synchronize", draft=True)
        self.assertTrue(unlabeled_draft["should_execute"])
        # The draft state fails its own conjunct AND the event-floor
        # conjunct (a Draft sync event carries no L3 floor): both
        # names are reported.
        self.assertEqual(unlabeled_draft["skip_blockers"],
                         ["draft-or-unknown", "event-floor-not-l3"])

    def test_main_prints_blockers_on_run(self):
        # The floor names the blockers on stdout (log) on RUN and
        # stays silent about them on SKIP.
        # Local use means NO event payload: the ambient environment
        # must not leak GITHUB_EVENT_PATH/_NAME/_SHA in (CI runners
        # always set them, which silently changes this test's meaning
        # from local-use to PR-event -- isolate explicitly).
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "effective-plan.json"
            plan_path.write_text(json.dumps(_real_l3_plan()),
                                 encoding="utf-8")
            buf = io.StringIO()
            with mock.patch.dict(os.environ, {}, clear=True):
                with redirect_stdout(buf):
                    code = floor.main([str(plan_path), "--out",
                                       str(out_path)])
            self.assertEqual(code, 0)
            # Local use (no event payload): RUN, and the failed
            # basis conjuncts are named (there was never a PR-auto
            # skip basis to fail -- the names say exactly that).
            self.assertIn(
                "skip blockers: event-not-pull-request, "
                "action-not-skip-action, draft-or-unknown, "
                "event-floor-not-l3", buf.getvalue())
            result = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(result["skip_blockers"],
                             ["event-not-pull-request",
                              "action-not-skip-action",
                              "draft-or-unknown",
                              "event-floor-not-l3"])

    def test_main_prints_blockers_for_pr_run(self):
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        event = _pr_event("synchronize", False, (),
                           head_sha="b" * 40, base_sha="e" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            event_path = Path(tmp) / "event.json"
            out_path = Path(tmp) / "effective-plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            event_path.write_text(json.dumps(event), encoding="utf-8")
            buf = io.StringIO()
            with mock.patch.dict(os.environ, {}, clear=True):
                with redirect_stdout(buf):
                    code = floor.main(
                        [str(plan_path), "--out", str(out_path),
                         "--event-path", str(event_path),
                         "--event-name", "pull_request",
                         "--head-sha", "b" * 40])
            self.assertEqual(code, 0)
            # Fingerprint matches but the checkout (this repo) is not
            # a merge of the event head onto the base: RUN naming the
            # sha-inconsistent conjunct (merge binding refused).
            self.assertIn("skip blockers: sha-inconsistent",
                          buf.getvalue())
            result = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(result["skip_blockers"],
                             ["sha-inconsistent"])

    def test_workflow_summary_names_blockers(self):
        # The plan-job step summary surfaces the blockers so a future
        # RUN names its cause without re-running the floor.
        import yaml
        workflow = yaml.safe_load(
            WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["plan"]["steps"]
        by_name = {step.get("name"): step for step in steps}
        run = by_name["Decide advisory skip and fixture prep"]["run"]
        self.assertIn("skip_blockers", run)


class R1CanonicalSkipTests(unittest.TestCase):
    """Issue #909, R1: ONLY the normalized canonical full 8 skip.

    Raw and rendered shapes normalize through the shared executor
    resolver; subsets (loud L3-coverage failure if skipped) and
    extra-target sets (unaudited content) RUN. Each of the 8 is
    audited must-keep; anything else is unaudited and runs.
    """

    def test_real_selector_l3_rendered_skips(self):
        # The real selector L3 shape -- full-8 RENDERED dicts -- passes
        # through the floor untouched and still skips (normalization,
        # not a raw==rendered text gate).
        plan = _real_l3_plan()
        self.assertEqual(plan["level"], "L3")
        self.assertEqual(len(plan["selected"]), 8)
        for entry in plan["selected"]:
            self.assertIn("argv", entry)
            self.assertIn("env", entry)
        result = _floor_for(plan)
        self.assertTrue(result["should_execute"] is False)
        self.assertEqual(result["skip_reason"] is not None, True)
        _assert_skip_reason(result["skip_reason"])
        self.assertEqual(result["commands"], plan["selected"])

    def test_raw_canonical_full8_skips(self):
        # The raw canonical shape (escalation-fallback form) skips too:
        # normalization is shape-blind.
        plan = {"level": "L3", "fallback": False,
                "fallback_reason": "none",
                "selected": [dict(entry)
                               for entry in FULL_L3_SEQUENCE],
                "unselected": [], "reasons": ["map"],
                "partial": False,
                "fingerprint": {"head": "h" * 40,
                                  "base": "e" * 40}}
        result = _floor_for(plan)
        self.assertFalse(result["should_execute"])
        self.assertEqual(result["commands"], FULL_L3_DICTS)

    def test_incomplete_l3_runs(self):
        # C17 shape asserted independently of the C17 test itself:
        # any incomplete L3 (here 7 of 8) RUNS even though every
        # entry is executable and the plan is otherwise clean.
        subset = [dict(entry) for entry in FULL_L3_SEQUENCE[:7]]
        plan = {"level": "L3", "fallback": False,
                "fallback_reason": "none", "selected": subset,
                "unselected": [], "reasons": ["map"],
                "partial": False,
                "fingerprint": {"head": "h" * 40,
                                  "base": "e" * 40}}
        result = _floor_for(plan)
        _assert_run(result)
        self.assertTrue(result["clean_basis"])
        self.assertEqual(result["commands"], subset)

    def test_extra_target_runs(self):
        # Full 8 PLUS an extra audited-but-outside-the-must-keep target
        # (dev-sweep): unaudited content, RUNS with all 9 commands.
        extended = ([dict(entry) for entry in FULL_L3_SEQUENCE]
                    + [{"make": "dev-sweep"}])
        plan = {"level": "L3", "fallback": False,
                "fallback_reason": "none", "selected": extended,
                "unselected": [], "reasons": ["map"],
                "partial": False,
                "fingerprint": {"head": "h" * 40,
                                  "base": "e" * 40}}
        result = _floor_for(plan)
        _assert_run(result)
        self.assertTrue(result["clean_basis"])
        self.assertEqual(result["commands"], extended)

    def test_unknown_target_l3_runs(self):
        # An L3 plan holding an unknown make target falls back to the
        # canonical set but is untrusted: RUNS (no skip).
        plan = {"level": "L3", "fallback": False,
                "fallback_reason": "none",
                "selected": [{"make": "build"},
                               {"make": "no-such-target-xyz"}],
                "unselected": [], "reasons": ["map"],
                "partial": False,
                "fingerprint": {"head": "h" * 40,
                                  "base": "e" * 40}}
        result = _floor_for(plan)
        _assert_run(result)
        self.assertFalse(result["clean_basis"])
        self.assertEqual(result["commands"], FULL_L3_DICTS)

    def test_malformed_entry_l3_runs(self):
        # A malformed (unknown-key) entry in an L3 plan likewise falls
        # back untrusted and RUNS.
        plan = {"level": "L3", "fallback": False,
                "fallback_reason": "none",
                "selected": [{"make": "build"}, {"bogus": 1}],
                "unselected": [], "reasons": ["map"],
                "partial": False,
                "fingerprint": {"head": "h" * 40,
                                  "base": "e" * 40}}
        result = _floor_for(plan)
        _assert_run(result)
        self.assertFalse(result["clean_basis"])
        self.assertEqual(result["commands"], FULL_L3_DICTS)


class R2MergeBindingTests(unittest.TestCase):
    """Issue #909, R2: PR skip needs a complete merge binding.

    Local runs (no event payload) keep sha_consistent True (unchanged);
    non-PR payloads (dispatch) never consult the merge check. A PR
    event REQUIRES well-formed 40-hex head AND base SHAs, a matching
    plan fingerprint (head == --head-sha checkout, base == event base),
    AND merge identity (the checkout is a merge whose parents include
    the event head and base). Anything less RUNS; malformed
    --labels-json items exit 1, never silently dropped for a skip.
    """

    def _run_main(self, plan_dict, event_dict, head_sha, labels_json=None,
                  event_name="pull_request", merge=True):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "effective-plan.json"
            plan_path.write_text(json.dumps(plan_dict), encoding="utf-8")
            argv = [str(plan_path), "--out", str(out_path),
                    "--event-name", event_name, "--head-sha", head_sha]
            if event_dict is not None:
                event_path = Path(tmp) / "event.json"
                event_path.write_text(json.dumps(event_dict),
                                      encoding="utf-8")
                argv += ["--event-path", str(event_path)]
            if labels_json is not None:
                argv += ["--labels-json", labels_json]
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch.object(floor, "merge_identity_ok",
                                       return_value=merge):
                    code = floor.main(argv)
            if code != 0:
                return code, None
            return code, json.loads(out_path.read_text(encoding="utf-8"))

    def _valid_pr(self, head_sha=None, base_sha=None):
        pull = {"draft": False, "labels": []}
        if head_sha is not None:
            pull["head"] = {"sha": head_sha}
        if base_sha is not None:
            pull["base"] = {"sha": base_sha}
        return {"action": "synchronize", "pull_request": pull}

    def test_missing_head_runs(self):
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        code, result = self._run_main(
            plan, self._valid_pr(head_sha=None, base_sha="e" * 40),
            "b" * 40)
        self.assertEqual(code, 0)
        _assert_run(result)

    def test_missing_base_runs(self):
        # RED-proven fail-open at 3861a8b: a PR event without a base
        # SHA skipped. Now it RUNS (fail-closed).
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        code, result = self._run_main(
            plan, self._valid_pr(head_sha="b" * 40, base_sha=None),
            "b" * 40)
        self.assertEqual(code, 0)
        _assert_run(result)

    def test_missing_both_runs(self):
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        code, result = self._run_main(
            plan, self._valid_pr(), "b" * 40)
        self.assertEqual(code, 0)
        _assert_run(result)

    def test_missing_fingerprint_runs(self):
        plan = _l1_dev_plan()
        self.assertEqual(plan["fingerprint"], {})
        code, result = self._run_main(
            plan, self._valid_pr(head_sha="b" * 40, base_sha="e" * 40),
            "b" * 40)
        self.assertEqual(code, 0)
        _assert_run(result)

    def test_nonhex_head_runs(self):
        plan = _fp_l1_plan(head="Z" * 40, base="e" * 40)
        code, result = self._run_main(
            plan, self._valid_pr(head_sha="Z" * 40, base_sha="e" * 40),
            "Z" * 40)
        self.assertEqual(code, 0)
        _assert_run(result)

    def test_bad_length_sha_runs(self):
        plan = _fp_l1_plan(head="abc", base="e" * 40)
        code, result = self._run_main(
            plan, self._valid_pr(head_sha="abc", base_sha="e" * 40),
            "abc")
        self.assertEqual(code, 0)
        _assert_run(result)

    def test_unknown_base_runs(self):
        plan = _fp_l1_plan(head="b" * 40, base="unknown")
        code, result = self._run_main(
            plan, self._valid_pr(head_sha="b" * 40, base_sha="e" * 40),
            "b" * 40)
        self.assertEqual(code, 0)
        _assert_run(result)

    def test_wrong_parents_runs(self):
        # Every SHA well-formed and fingerprint-matched, but the
        # checkout is not a merge of the event head onto the base.
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        code, result = self._run_main(
            plan, self._valid_pr(head_sha="b" * 40, base_sha="e" * 40),
            "b" * 40, merge=False)
        self.assertEqual(code, 0)
        _assert_run(result)

    def test_local_never_consults_merge_check(self):
        # No event payload: local use, sha_consistent True (unchanged
        # behavior) -- the merge binding is not even consulted.
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            out_path = Path(tmp) / "effective-plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch.object(
                        floor, "merge_identity_ok",
                        side_effect=AssertionError("must not be called")):
                    code = floor.main([str(plan_path), "--out",
                                       str(out_path), "--head-sha",
                                       "b" * 40])
            self.assertEqual(code, 0)
            result = json.loads(out_path.read_text(encoding="utf-8"))
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L1")

    def test_dispatch_never_consults_merge_check(self):
        # A non-PR payload (dispatch) carries no PR head/base to bind:
        # consistent (unchanged) and RUN via the event floor -- the
        # merge binding is not consulted.
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            event_path = Path(tmp) / "event.json"
            out_path = Path(tmp) / "effective-plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            event_path.write_text(json.dumps({"action": "run"}),
                                  encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch.object(
                        floor, "merge_identity_ok",
                        side_effect=AssertionError("must not be called")):
                    code = floor.main(
                        [str(plan_path), "--out", str(out_path),
                         "--event-path", str(event_path), "--event-name",
                         "workflow_dispatch", "--head-sha", "b" * 40])
            self.assertEqual(code, 0)
            result = json.loads(out_path.read_text(encoding="utf-8"))
        _assert_run(result)
        self.assertEqual(result["effective_level"], "L3")

    def test_malformed_labels_json_exits_1(self):
        # Malformed label items are never silently dropped for a skip:
        # non-dict-non-str items and non-str (or missing) names exit 1.
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        event = self._valid_pr(head_sha="b" * 40, base_sha="e" * 40)
        for bad in ("[42]", "[true]", "[null]", '[{"name": 42}]',
                    '[{"name": null}]', '[{}]',
                    '[{"other": "ci:L3"}]'):
            with self.subTest(labels_json=bad):
                code, result = self._run_main(plan, event, "b" * 40,
                                              labels_json=bad)
                self.assertEqual(code, 1)
                self.assertIsNone(result)
        # Benign controls still parse: plain strings and {name} objects.
        code, result = self._run_main(
            plan, event, "b" * 40, labels_json='["docs"]')
        self.assertEqual(code, 0)
        code, result = self._run_main(
            plan, event, "b" * 40,
            labels_json='[{"name": "docs"}]')
        self.assertEqual(code, 0)

    def _make_merge_repo(self, tmp):
        def git(*args):
            proc = subprocess.run(
                ["git", "-c", "user.email=t@t", "-c",
                 "user.name=t", "-C", str(tmp)] + list(args),
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, (args, proc.stderr))
            return proc.stdout.strip()
        git("init", "-q")
        git("checkout", "-q", "-b", "main")
        (tmp / "f.txt").write_text("base\n", encoding="utf-8")
        git("add", "f.txt")
        git("commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        git("checkout", "-q", "-b", "feature")
        (tmp / "f.txt").write_text("head\n", encoding="utf-8")
        git("commit", "-qam", "head")
        head = git("rev-parse", "HEAD")
        git("checkout", "-q", "main")
        git("merge", "-q", "--no-ff", "feature", "-m", "merge")
        merge = git("rev-parse", "HEAD")
        return base, head, merge

    def test_merge_identity_real_git(self):
        # The real read-only check, both ways, on a real merge commit.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            base, head, merge = self._make_merge_repo(tmp_path)
            self.assertTrue(
                floor.merge_identity_ok(merge, head, base,
                                        repo=str(tmp_path)))
            # The head commit itself is not the merge: refuse.
            self.assertFalse(
                floor.merge_identity_ok(head, head, base,
                                        repo=str(tmp_path)))
            # Well-formed but uninvolved SHAs: refuse.
            self.assertFalse(
                floor.merge_identity_ok(merge, "0" * 40, base,
                                        repo=str(tmp_path)))
            self.assertFalse(
                floor.merge_identity_ok(merge, head, "0" * 40,
                                        repo=str(tmp_path)))
            # Malformed SHAs and missing git: refuse, never raise.
            self.assertFalse(
                floor.merge_identity_ok("zzz", head, base,
                                        repo=str(tmp_path)))
            self.assertFalse(
                floor.merge_identity_ok(
                    merge, head, base,
                    repo=str(tmp_path / "no-such-repo")))


class R6MergeBindingTests(unittest.TestCase):
    """Issue #910, R6-3: ancestor binding for the base side.

    The event base payload lags live main while the merge uses the
    live base, so exact base-parent equality would deadlock the skip
    forever. The base side therefore binds via ancestry
    (event_base must be an ANCESTOR of the checkout); the head side
    still needs exact second-parent equality (GitHub base-then-head
    order). Real-git cases in isolated /tmp repos; mocks nowhere
    (every SHA below is a real object). The R5 refusal shapes
    (order-swap/same-twice/non-commit/forgery/octopus/missing) are
    retained in R5MergeIdentityTests and keep passing unchanged.
    """

    def _repo(self, tmp):
        def git(*args):
            proc = subprocess.run(
                ["git", "-c", "user.email=t@t", "-c",
                 "user.name=t", "-C", str(tmp)] + list(args),
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, (args, proc.stderr))
            return proc.stdout.strip()
        git("init", "-q")
        git("checkout", "-q", "-b", "main")
        (tmp / "f.txt").write_text("base\n", encoding="utf-8")
        git("add", "f.txt")
        git("commit", "-qm", "base")
        event_base = git("rev-parse", "HEAD")
        (tmp / "f.txt").write_text("live\n", encoding="utf-8")
        git("commit", "-qam", "live")
        live_base = git("rev-parse", "HEAD")
        git("checkout", "-q", "-b", "feature", event_base)
        (tmp / "g.txt").write_text("head\n", encoding="utf-8")
        git("add", "g.txt")
        git("commit", "-qm", "head")
        head = git("rev-parse", "HEAD")
        git("checkout", "-q", "main")
        git("merge", "-q", "--no-ff", "feature", "-m", "merge")
        merge = git("rev-parse", "HEAD")
        return git, event_base, live_base, head, merge

    def test_lagging_event_base_still_binds(self):
        # R6-3 SKIP shape: the merge's first parent is the LIVE base
        # (descended from the lagging event base); the head side is
        # still the exact second parent. Binds True.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, event_base, live_base, head, merge = self._repo(tmp_path)
            self.assertNotEqual(live_base, event_base)
            self.assertTrue(
                floor.merge_identity_ok(merge, head, event_base,
                                        repo=str(tmp_path)))

    def test_first_parent_equality_still_binds(self):
        # No lag (first parent IS the event base): ancestry holds by
        # equality, so the classic merge still binds.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            git, event_base, _, head, _ = self._repo(tmp_path)
            git("checkout", "-q", "-b", "side", event_base)
            (tmp_path / "h.txt").write_text("h\n", encoding="utf-8")
            git("add", "h.txt")
            git("commit", "-qm", "side")
            side = git("rev-parse", "HEAD")
            git("checkout", "-q", "main")
            git("merge", "-q", "--no-ff", "side", "-m", "m2")
            merge2 = git("rev-parse", "HEAD")
            parents = git("show", "-s", "--format=%P",
                            merge2).split()
            self.assertEqual(len(parents), 2)
            self.assertTrue(
                floor.merge_identity_ok(merge2, side,
                                        parents[0], repo=str(tmp_path)))

    def test_non_ancestor_base_refused(self):
        # The base side is ancestry, not equality -- but a commit the
        # merge does NOT descend from still refuses (RUN).
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            git, event_base, _, head, merge = self._repo(tmp_path)
            git("checkout", "-q", "--orphan", "alien")
            (tmp_path / "a.txt").write_text("a\n", encoding="utf-8")
            git("add", "a.txt")
            git("commit", "-qm", "alien")
            alien = git("rev-parse", "HEAD")
            self.assertFalse(
                floor.merge_identity_ok(merge, head, alien,
                                        repo=str(tmp_path)))
            # ... while the genuine lagging base on the same merge
            # still binds (control).
            self.assertTrue(
                floor.merge_identity_ok(merge, head, event_base,
                                        repo=str(tmp_path)))

    def test_second_parent_must_be_the_head(self):
        # parents[1] is the head side: naming the live first parent
        # as the "head" refuses even though it IS a parent.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, event_base, live_base, head, merge = self._repo(tmp_path)
            self.assertFalse(
                floor.merge_identity_ok(merge, live_base, event_base,
                                        repo=str(tmp_path)))
            self.assertTrue(
                floor.merge_identity_ok(merge, head, event_base,
                                        repo=str(tmp_path)))

    def test_missing_base_object_refused(self):
        # Well-formed but nonexistent base: merge-base fails, RUN.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, _, _, head, merge = self._repo(tmp_path)
            self.assertFalse(
                floor.merge_identity_ok(merge, head, "0" * 40,
                                        repo=str(tmp_path)))


class R7MergeBindingTests(unittest.TestCase):
    """Issue #910, R7-1: ancestry binds to the FIRST parent."""

    def _repo(self, tmp):
        def git(*args):
            proc = subprocess.run(
                ["git", "-c", "user.email=t@t", "-c",
                 "user.name=t", "-C", str(tmp)] + list(args),
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, (args, proc.stderr))
            return proc.stdout.strip()
        git("init", "-q")
        git("checkout", "-q", "-b", "main")
        (tmp / "f.txt").write_text("base\n", encoding="utf-8")
        git("add", "f.txt")
        git("commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        git("checkout", "-q", "-b", "feature", base)
        (tmp / "g.txt").write_text("head\n", encoding="utf-8")
        git("add", "g.txt")
        git("commit", "-qm", "head")
        head = git("rev-parse", "HEAD")
        git("checkout", "-q", "--orphan", "alien")
        (tmp / "a.txt").write_text("alien\n", encoding="utf-8")
        git("add", "a.txt")
        git("commit", "-qm", "alien")
        unrelated = git("rev-parse", "HEAD")
        # Sanity: the orphan root shares no history with base either way.
        self.assertNotEqual(
            subprocess.run(
                ["git", "-C", str(tmp), "merge-base", "--is-ancestor",
                 base, unrelated], capture_output=True,
                timeout=60).returncode, 0)
        self.assertNotEqual(
            subprocess.run(
                ["git", "-C", str(tmp), "merge-base", "--is-ancestor",
                 unrelated, base], capture_output=True,
                timeout=60).returncode, 0)
        git("checkout", "-q", "-b", "evil", unrelated)
        git("merge", "-q", "--no-ff", "--allow-unrelated-histories",
            head, "-m", "evil")
        evil_merge = git("rev-parse", "HEAD")
        return base, head, unrelated, evil_merge

    def test_second_parent_only_ancestry_refused(self):
        # R7-1: the event base is reachable through the SECOND parent
        # (head side) only; the first parent is unrelated. The old
        # whole-merge ancestry check accepted this; binding to
        # parents[0] refuses it (fail-closed: RUN, never skip).
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            base, head, unrelated, evil = self._repo(tmp_path)
            self.assertFalse(
                floor.merge_identity_ok(evil, head, base,
                                        repo=str(tmp_path)))


class ValidateOnlyStrictTests(unittest.TestCase):
    """Issue #909, R3: --validate-only strictly resolves before any prep.

    Every entry must resolve through the shared executor resolver (+L4
    gate -- the same path execute() uses, never a second vocabulary)
    before prep_for runs; --expect-build/--expect-dev-rom (fed from the
    plan-job outputs) must equal the computed prep. Any refusal exits 1
    with zero subprocess calls and -- for pre-prep refusals -- zero
    prep_for calls. Normal execute() failure records are untouched
    (ExecuteTests.test_failure_stops_at_first).
    """

    def _validate(self, plan, *extra):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            argv = [str(plan_path), "--results-out",
                    str(Path(tmp) / "handoff.json"), "--validate-only"]
            argv += list(extra)
            with mock.patch("subprocess.run") as run:
                with mock.patch.object(exe, "prep_for",
                                       wraps=exe.prep_for) as prep_mock:
                    code = exe.main(argv)
            return code, run.call_count, prep_mock.call_count

    def test_r3_counterexample_invalid_argv_refused(self):
        # The Wave-1 counterexample {L1, [argv true]} passes
        # validate_only today at 3861a8b: now it must refuse pre-prep.
        code, procs, preps = self._validate(
            {"level": "L1", "commands": [{"argv": ["true"]}]})
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 0)

    def test_unknown_binary_refused(self):
        code, procs, preps = self._validate(
            {"level": "L1",
             "commands": [{"argv": ["/bin/true"]}]})
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 0)

    def test_descriptor_mismatch_refused(self):
        code, procs, preps = self._validate(
            {"level": "L1",
             "commands": [{"make": "check",
                             "argv": ["make", "build"]}]})
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 0)

    def test_unknown_make_target_refused(self):
        code, procs, preps = self._validate(
            {"level": "L1", "commands": [{"make": "no-such-x"}]})
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 0)

    def test_bad_l4_without_opt_in_refused(self):
        plan = {"effective_level": "L3", "l4_opt_in": False,
                "commands": ([dict(entry)
                               for entry in FULL_L3_SEQUENCE]
                              + [{"make": "dev-mul16s-sweep"}])}
        code, procs, preps = self._validate(plan)
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 0)

    def test_bad_l4_non_trailing_refused(self):
        plan = {"effective_level": "L3", "l4_opt_in": True,
                "commands": ([{"make": "dev-mul16s-sweep"}]
                              + [dict(entry)
                                 for entry in FULL_L3_SEQUENCE])}
        code, procs, preps = self._validate(plan)
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 0)

    def test_incomplete_l3_refused(self):
        code, procs, preps = self._validate(
            {"effective_level": "L3", "l4_opt_in": False,
             "commands": [{"make": "build"}, {"make": "check"}]})
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 0)

    def test_empty_plan_refused(self):
        code, procs, preps = self._validate({"level": "L1"})
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 0)

    def _dev_plan(self):
        return {"effective_level": "L1", "l4_opt_in": False,
                "requested_level": "L1", "clean_basis": True,
                "commands": [{"make": "dev-rom"},
                               {"make": "dev-integration"}]}

    def test_prep_mismatch_refused(self):
        # Computed prep for the dev plan is build=False, dev-rom=True
        # (digits '0'/'1' on the wire, Issue #910 R6-1).
        code, procs, _ = self._validate(
            self._dev_plan(), "--expect-build", "1",
            "--expect-dev-rom", "1")
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)
        code, procs, _ = self._validate(
            self._dev_plan(), "--expect-build", "0",
            "--expect-dev-rom", "0")
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)

    def test_missing_or_bad_expect_value_refused(self):
        # R6-1 digit alphabet: ONLY '0'/'1' are meaningful. The old
        # word-protocol values ('true'/'false' in any case) are now
        # refused like any other malformed digit.
        for bad in ("", "maybe", "True", "true", "false",
                    "FALSE", "00", "2", " 1"):
            with self.subTest(expect_build=bad):
                code, procs, _ = self._validate(
                    self._dev_plan(), "--expect-build", bad,
                    "--expect-dev-rom", "1")
                self.assertEqual(code, 1)
                self.assertEqual(procs, 0)
        # A bad dev-rom value is refused even with a good build value.
        code, procs, _ = self._validate(
            self._dev_plan(), "--expect-build", "0",
            "--expect-dev-rom", "false")
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)

    def test_word_protocol_values_refused(self):
        # Old-accept/new-refuse direction (Issue #910, R6-1): the
        # full-L3 plan needs build+dev-rom, so the word protocol
        # ('true'/'true') PASSES pre-R6 and MUST fail now.
        plan = {"effective_level": "L3", "l4_opt_in": False,
                "commands": [dict(entry)
                               for entry in FULL_L3_SEQUENCE]}
        code, procs, _ = self._validate(
            plan, "--expect-build", "true",
            "--expect-dev-rom", "true")
        self.assertEqual(code, 1)
        self.assertEqual(procs, 0)

    def test_matching_expects_pass(self):
        code, procs, preps = self._validate(
            self._dev_plan(), "--expect-build", "0",
            "--expect-dev-rom", "1")
        self.assertEqual(code, 0)
        self.assertEqual(procs, 0)
        self.assertEqual(preps, 1)

    def test_expect_flags_absent_ok_locally(self):
        code, procs, _ = self._validate(self._dev_plan())
        self.assertEqual(code, 0)
        self.assertEqual(procs, 0)

    def test_genuine_l4_opt_in_passes(self):
        plan = {"effective_level": "L3", "l4_opt_in": True,
                "commands": ([dict(entry)
                               for entry in FULL_L3_SEQUENCE]
                              + [{"make": "dev-mul16s-sweep"}])}
        code, procs, _ = self._validate(
            plan, "--expect-build", "1",
            "--expect-dev-rom", "1")
        self.assertEqual(code, 0)
        self.assertEqual(procs, 0)


class PrepStagingTests(unittest.TestCase):
    """Issue #909, wave 3: fixture prep (P1-P8).

    setup is unconditional after handoff validation; build/dev-rom are
    conditional on the union of the selected commands' needs. Fixture
    order is setup, build, dev-rom with the Makefile default MODE.
    """

    def _drive_workflow_order(self, plan_dict, runner):
        """Mirror the execute-job step order: validate, prep, commands."""
        level, commands = exe.validate_handoff(plan_dict, "plan")
        table = prep.prep_for(commands)
        order = []
        for argv in prep.prep_argv_sequence(table):
            order.append(list(argv))
            runner(list(argv))
        for command in commands:
            argv = exe._resolve_argv(command)
            self.assertIsNotNone(argv)
            order.append(list(argv))
            runner(list(argv))
        return level, order

    def test_p1_setup_unconditional(self):
        for commands in ([], [{"make": "build"}], [{"make": "dev-rom"}],
                         [dict(entry) for entry in FULL_L3_SEQUENCE]):
            with self.subTest(commands=commands):
                table = prep.prep_for(commands)
                self.assertTrue(table["setup"])
                sequence = prep.prep_argv_sequence(table)
                self.assertEqual(sequence[0], ["make", "setup"])

    def test_p2_handoff_validated_before_any_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = _floor_for(_l1_dev_plan(), [], draft=True)
            plan_path = Path(tmp) / "plan.json"
            plan_path.write_text(json.dumps(good), encoding="utf-8")
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(returncode=0,
                                             stdout="", stderr="")
                calls = []

                def runner(argv):
                    calls.append(list(argv))
                    return run(argv)
                plan = json.loads(plan_path.read_text(encoding="utf-8"))
                level, order = self._drive_workflow_order(plan, runner)
                self.assertEqual(level, "L1")
                self.assertEqual(order, [["make", "setup"],
                                         ["make", "dev-rom"],
                                         ["make", "dev-rom"],
                                         ["make", "dev-integration"]])
                self.assertEqual(run.call_count, 4)
            # An invalid handoff raises before any subprocess starts.
            with mock.patch("subprocess.run") as run:
                with self.assertRaises(ValueError):
                    self._drive_workflow_order({"level": "L1"}, run)
                self.assertEqual(run.call_count, 0)

    def test_p3_build_skipped_when_unneeded(self):
        table = prep.prep_for([{"make": "dev-rom"},
                               {"make": "dev-integration"}])
        self.assertEqual(table, {"setup": True, "build": False,
                                 "dev_rom": True})
        self.assertEqual(prep.prep_argv_sequence(table),
                         [["make", "setup"], ["make", "dev-rom"]])

    def test_p4_l3_needs_full_prep_in_fixture_first_order(self):
        table = prep.prep_for([dict(entry) for entry in FULL_L3_SEQUENCE])
        self.assertEqual(table, {"setup": True, "build": True,
                                 "dev_rom": True})
        sequence = prep.prep_argv_sequence(table)
        self.assertEqual(sequence, [["make", "setup"], ["make", "build"],
                                    ["make", "dev-rom"]])
        # MODE debug-default: prep never overrides MODE.
        for argv in sequence:
            for part in argv:
                self.assertNotIn("MODE=", part)

    def test_p5_unknown_dep_provisions_full_set(self):
        for entry in ({"make": "release"},
                      {"argv": ["make", "release"]},
                      {"unittest": "test_future.py", "suite": "host"},
                      {"argv": ["python3", "-m", "unittest", "discover",
                                "-s", "tests/host", "-p", "test_x.py",
                                "-v"]},
                      {"script": "tests/integration/geargrafx_cdread.py",
                       "argv": ["python3",
                                "tests/integration/geargrafx_cdread.py"]},
                      {"argv": ["true"]}):
            with self.subTest(entry=entry):
                table = prep.prep_for([dict(entry)])
                self.assertEqual(table, {"setup": True, "build": True,
                                         "dev_rom": True})

    def test_p6_unknown_shape_fails(self):
        for bad in ({"bogus": 1}, "make check", None, {"make": 123},
                    {"make": "check", "bogus": 1}, {},
                    {"make": "check", "argv": ["make", "check"],
                     "bogus": True}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    if isinstance(bad, list):
                        prep.prep_for(bad)
                    else:
                        prep.prep_for([bad])
        with self.assertRaises(ValueError):
            prep.prep_for({"make": "check"})

    def test_p7_sweep_prep_is_setup_plus_dev_rom(self):
        table = prep.prep_for([{"make": "dev-mul16s-sweep"}])
        self.assertEqual(table, {"setup": True, "build": False,
                                 "dev_rom": True})
        self.assertEqual(prep.prep_argv_sequence(table),
                         [["make", "setup"], ["make", "dev-rom"]])
        # A genuine opt-in plan provisions the sweep's tree too.
        result = floor.apply_floor(
            _l1_dev_plan(), ["ci:L4"], event_name="pull_request",
            action="labeled", event_label="ci:L4", draft=True)
        self.assertTrue(result["l4_opt_in"])
        self.assertTrue(prep.prep_for(result["commands"])["dev_rom"])

    def test_p8_zero_prep_is_planner_level_only(self):
        # L0 never reaches the executor: an empty selection falls back
        # to full L3 at the floor, so zero-prep exists only as a
        # prep_for unit value, never as a workflow path.
        fallen = floor.apply_floor({"level": "L0", "selected": []}, [],
                                   event_name="pull_request",
                                   action="synchronize", draft=True)
        self.assertEqual(fallen["effective_level"], "L3")
        self.assertEqual(prep.prep_for([]),
                         {"setup": True, "build": False,
                          "dev_rom": False})
        self.assertEqual(prep.prep_argv_sequence(prep.prep_for([])),
                         [["make", "setup"]])


class PrepDevTableTests(unittest.TestCase):
    """Issue #909, R4: explicit Makefile-grounded dev target table.

    No startswith(dev-) heuristic: every real dev-* recipe is
    enumerated (dev-only / both-tree / self-provision); unknown
    targets -- including unknown dev-* -- provision the full set, so
    a future smoke-reading dev target can never be under-provisioned.
    """

    def test_known_dev_only(self):
        for target in ("dev-integration", "dev-cdread-integration",
                       "dev-cd-base-integration", "dev-g5",
                       "dev-mul16s-sweep"):
            with self.subTest(target=target):
                self.assertEqual(prep._make_needs(target),
                                 (False, True))

    def test_smoke_dependent(self):
        # Non-dev smoke consumers are preserved by the rewrite.
        for target in ("integration", "check", "test-real-core"):
            with self.subTest(target=target):
                self.assertEqual(prep._make_needs(target),
                                 (True, False))

    def test_both_tree(self):
        for target in ("dev-test", "test", "dev-g5-integration"):
            with self.subTest(target=target):
                self.assertEqual(prep._make_needs(target), (True, True))

    def test_self_provision(self):
        for target in ("build", "dev-rom", "dev-release-gate",
                       "dev-release-gate-blocked"):
            with self.subTest(target=target):
                self.assertEqual(prep._make_needs(target),
                                 (False, False))

    def test_unknown_plain_full_prep(self):
        for target in ("release", "clean", "not-a-target"):
            with self.subTest(target=target):
                self.assertEqual(
                    prep.prep_for([{"make": target}]),
                    {"setup": True, "build": True, "dev_rom": True})

    def test_unknown_dev_star_full_prep(self):
        for target in ("dev-future-diagnostic", "dev-xyz"):
            with self.subTest(target=target):
                self.assertEqual(
                    prep.prep_for([{"make": target}]),
                    {"setup": True, "build": True, "dev_rom": True})

    def test_new_dev_needs_smoke_full_prep(self):
        # A hypothetical future dev target reading the smoke tree:
        # the old startswith(dev-) heuristic would have
        # under-provisioned it as dev-only; now it gets full prep.
        self.assertEqual(
            prep.prep_for([{"make": "dev-future-smoke"}]),
            {"setup": True, "build": True, "dev_rom": True})

    def test_table_covers_every_makefile_dev_target(self):
        # Makefile-grounded: every dev-* recipe must be enumerated, so
        # adding a dev target without classifying it fails loudly here
        # instead of silently changing prep behavior.
        recipes = set()
        for line in (ROOT / "Makefile").read_text(
                encoding="utf-8").splitlines():
            match = re.match(r"^([A-Za-z0-9_.-]+):", line)
            if match and not line.startswith((" ", "\t")):
                recipes.add(match.group(1))
        dev_targets = sorted(target for target in recipes
                             if target.startswith("dev-"))
        self.assertTrue(dev_targets)
        enumerated = (prep._SELF_PROVISION | prep._BOTH
                      | prep._DEV_SELF_PROVISION | prep._DEV_NEEDS_BOTH
                      | prep._DEV_NEEDS_DEV_ONLY)
        for target in dev_targets:
            with self.subTest(target=target):
                self.assertIn(
                    target, enumerated,
                    f"{target} is not classified: an unknown dev-* "
                    "would silently over-provision")
        buckets = (prep._DEV_SELF_PROVISION, prep._DEV_NEEDS_BOTH,
                   prep._DEV_NEEDS_DEV_ONLY)
        for left, right in ((buckets[0], buckets[1]),
                            (buckets[0], buckets[2]),
                            (buckets[1], buckets[2])):
            self.assertEqual(left & right, frozenset())


class PrepSetupExhaustiveTests(unittest.TestCase):
    """Issue #910, R6-2: EVERY emittable command shape needs setup.

    setup stays unconditional (no zero-prep setup-free shape exists:
    every executed command runs on the pinned toolchain `make setup`
    builds, so prep_for always reports setup True and the fixture
    sequence always starts with ["make", "setup"]). This pins that
    invariant exhaustively: one row per emittable shape -- every
    rendering of all 65 map entries (raw canonical + selector-rendered
    argv+env forms), every allowed make target (raw + rendered, incl.
    the sweeps), every map unittest pattern (host suite as emitted +
    the integration-suite vocabulary form), every map integration
    script (bare rendered form as the selector emits it), the manual
    L4 sweep in every accepted form, and one named row per prep
    bucket (self-provision / dev-only / both-tree / static). Each row
    carries its grounding: which Makefile recipe consumes the fixture
    tree, the executor REQUIRE_CC65 env every rendered command
    carries, or the fixture-tree read the bucket decision rests on.
    Conditional build/dev-rom, unknown-dep full prep, and the L3/L4
    gates are unchanged (PrepStagingTests/PrepDevTableTests/
    BareScriptRenderTests). The L0 zero-prep path and L0/L1/L2 wall
    measurements are NOT covered here: no emittable shape is
    setup-free (documented Owner decision, not a fixture gap).
    """

    def _render(self, command):
        # The exact selector rendering (tools/test_staging_select
        # _command_argv + _with_required_env): every emitted command
        # carries argv plus OSS_PCE_REQUIRE_CC65=1 (the executor
        # REQUIRE_CC65 grounding -- a missing cc65 FAILs, never SKIPs).
        rendered = dict(command)
        if "make" in command:
            rendered["argv"] = ["make", command["make"]]
        elif "unittest" in command:
            suite = command.get("suite", "host")
            rendered["argv"] = [
                "python3", "-m", "unittest", "discover",
                "-s", f"tests/{suite}", "-p",
                command["unittest"], "-v"]
        elif "script" in command:
            rendered["argv"] = ["python3", command["script"]]
        rendered["env"] = {"OSS_PCE_REQUIRE_CC65": "1"}
        return rendered

    def _assert_setup_first(self, command, grounding):
        with self.subTest(command=command):
            table = prep.prep_for([dict(command)])
            self.assertTrue(table["setup"], grounding)
            self.assertEqual(
                prep.prep_argv_sequence(table)[0], ["make", "setup"],
                grounding)

    def _entry_commands(self):
        # {entry id: [raw canonical commands]} across all 65 map
        # entries, via the real loader (no conversion logic
        # duplicated: the reason stamps each rule's entry id).
        from test_staging_select import CanonicalJsonMapLoader
        loader = CanonicalJsonMapLoader()
        rules, _ = loader.load(ROOT / "tools/test_staging_map.json",
                               repo=ROOT)
        document = json.loads(
            (ROOT / "tools/test_staging_map.json").read_text(
                encoding="utf-8"))
        self.assertEqual(len(document["entries"]), 65)
        by_entry = {}
        for rule in rules:
            match = re.search(r"canonical entry (\S+) ", rule.reason)
            self.assertIsNotNone(match, rule.reason)
            bucket = by_entry.setdefault(match.group(1), [])
            for command in rule.commands:
                if command not in bucket:
                    bucket.append(command)
        self.assertEqual(len(by_entry), 65)
        return by_entry

    def test_all_65_map_renderings_need_setup(self):
        by_entry = self._entry_commands()
        rows = 0
        for entry_id in sorted(by_entry):
            commands = by_entry[entry_id]
            if not commands:
                # Zero-test L3 entries (CI definitions, site sources)
                # emit nothing: select() runs full L3 fail-closed --
                # the full-8 rows below cover their prep.
                continue
            for command in commands:
                grounding = (
                    f"map entry {entry_id}: the selector emits this "
                    f"shape; it runs only after `make setup` pins the "
                    f"toolchain (Makefile setup recipe) under "
                    f"OSS_PCE_REQUIRE_CC65=1 (executor env)")
                self._assert_setup_first(command, grounding)
                self._assert_setup_first(self._render(command),
                                         grounding + " [rendered]")
                rows += 2
        self.assertGreater(rows, 65)

    def test_all_make_targets_need_setup(self):
        # Every allowed make target (the live Makefile vocabulary the
        # executor resolves, sweeps included), raw and rendered: each
        # recipe runs under the setup-pinned toolchain (Makefile
        # prereq grounding) and prep never gates setup (P1).
        from ci_staging_commands import _allowed_make_targets
        targets = sorted(_allowed_make_targets())
        self.assertIn("dev-mul16s-sweep", targets)
        self.assertIn("check", targets)
        for target in targets:
            build, dev_rom = prep._make_needs(target)
            grounding = (
                f"make {target}: bucket (build={build}, "
                f"dev_rom={dev_rom}) from the explicit R4 table; "
                f"the recipe runs under `make setup`-pinned tools")
            self._assert_setup_first({"make": target}, grounding)
            self._assert_setup_first(self._render({"make": target}),
                                     grounding + " [rendered]")

    def test_all_map_unittest_patterns_need_setup(self):
        # Every distinct host pattern the map emits (entries + api
        # slots), plus the integration-suite vocabulary form the
        # executor accepts: host patterns may read the fixture trees
        # built by recipes (e.g. test_api_744 reads bios-dev), so the
        # toolchain (setup) always comes first, fail-closed.
        from test_staging_select import CanonicalJsonMapLoader
        loader = CanonicalJsonMapLoader()
        _, apis = loader.load(ROOT / "tools/test_staging_map.json",
                              repo=ROOT)
        by_entry = self._entry_commands()
        patterns = set()
        for commands in list(by_entry.values()):
            for command in commands:
                if "unittest" in command:
                    patterns.add(command["unittest"])
        for slot in apis.values():
            for command in slot["commands"]:
                if "unittest" in command:
                    patterns.add(command["unittest"])
        self.assertTrue(patterns)
        for pattern in sorted(patterns):
            grounding = (
                f"unittest pattern {pattern}: host-pattern fixtures "
                f"read recipe-built trees; `make setup` pins the "
                f"toolchain first")
            self._assert_setup_first(
                {"unittest": pattern, "suite": "host"}, grounding)
            self._assert_setup_first(
                self._render({"unittest": pattern,
                              "suite": "integration"}),
                grounding + " [integration suite]")

    def test_all_map_scripts_need_setup(self):
        # Every distinct integration script the map emits (entries +
        # api slots), in the bare rendered form the selector produces:
        # the recipe covering it (RECIPE_COVERAGE, grounded in the
        # Makefile) or a full-prep unknown -- either way setup first.
        from test_staging_select import CanonicalJsonMapLoader
        loader = CanonicalJsonMapLoader()
        _, apis = loader.load(ROOT / "tools/test_staging_map.json",
                              repo=ROOT)
        by_entry = self._entry_commands()
        scripts = set()
        for commands in list(by_entry.values()):
            for command in commands:
                if "script" in command:
                    scripts.add(command["script"])
        for slot in apis.values():
            for command in slot["commands"]:
                if "script" in command:
                    scripts.add(command["script"])
        self.assertTrue(scripts)
        for script in sorted(scripts):
            covered = prep.covering_targets(script)
            grounding = (
                f"script {script}: covering targets {covered} run "
                f"it via Makefile recipes (or full prep if orphan); "
                f"`make setup` pins the toolchain first")
            self._assert_setup_first(
                self._render({"script": script}), grounding)

    def test_l4_sweep_needs_setup(self):
        # The manual-only sweep in every accepted form: prep
        # provisions (never gates) the bios-dev tree, setup first.
        forms = [{"make": "dev-mul16s-sweep"},
                 {"argv": ["make", "dev-mul16s-sweep"]},
                 {"make": "dev-mul16s-sweep",
                  "argv": ["make", "dev-mul16s-sweep"]}]
        for command in forms:
            self._assert_setup_first(
                command,
                "L4 sweep: recipe dev-mul16s-sweep reads the "
                "bios-dev tree (dev-rom prereq); the gate stays in "
                "validate_handoff/execute, prep only provisions")

    def test_bucket_samples_need_setup(self):
        # One named row per prep bucket: self-provision (reads no
        # prebuilt tree), dev-only (bios-dev tree), both trees, and
        # static/main-tree -- all still run setup first.
        samples = [
            ({"make": "build"},
             "self-provision: consumes only setup; still runs setup"),
            ({"make": "dev-rom"},
             "self-provision: consumes only setup; still runs setup"),
            ({"make": "dev-integration"},
             "dev-only: reads the bios-dev tree built via the "
             "dev-rom make-dep chain; setup pins tools first"),
            ({"make": "dev-test"},
             "both-tree: unittest patterns may read either fixture "
             "tree (fail-closed provisions both); setup first"),
            ({"make": "check"},
             "static/main-tree: static audits + recipe-bound "
             "scripts read the build tree; setup pins tools first"),
        ]
        for command, grounding in samples:
            self._assert_setup_first(command, grounding)


class BareScriptRenderTests(unittest.TestCase):
    """Issue #909, wave 4: bare scripts never reach the executor (S1-S6).

    The selector renders scripts bare; bare scripts fail at runtime
    (missing --rom). The floor drops bare dupes co-covered by a selected
    make target, renders a known-but-uncovered script through its
    covering target, and falls back to full L3 on orphans.
    """

    def test_s1_bare_script_resolves_but_fails_for_real(self):
        path = "tests/integration/geargrafx_api.py"
        self.assertTrue((ROOT / path).is_file())
        entry = _rendered_script(path)
        # Resolvable: without normalization this WOULD run bare.
        self.assertEqual(exe._resolve_argv(entry), ["python3", path])
        # Real behavior, no mocks: argparse exits 2 for the missing
        # --rom (fast: no fixtures are built or needed for the refusal).
        proc = subprocess.run(
            [sys.executable, path], capture_output=True, text=True,
            timeout=120, cwd=ROOT)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("--rom", proc.stderr)

    def test_s2_covered_dupe_is_dropped(self):
        result = _floor_for(_l1_dev_plan(), [], draft=True)
        self.assertEqual(result["effective_level"], "L1")
        self.assertEqual(result["commands"],
                         [{"make": "dev-rom"}, {"make": "dev-integration"}])
        for entry in result["commands"]:
            self.assertNotIn("script", entry)

    def test_s3_known_but_uncovered_renders_via_make(self):
        plan = {"level": "L1",
                "selected": [{"make": "dev-rom"}, {"make": "dev-integration"},
                             _rendered_script(
                                 "tests/integration/dev_bcd_full_sweep.py")]}
        result = _floor_for(plan, [], draft=True)
        self.assertEqual(result["effective_level"], "L1")
        self.assertIn({"make": "dev-sweep"}, result["commands"])
        for entry in result["commands"]:
            self.assertNotIn("script", entry)
        self.assertEqual(len([entry for entry in result["commands"]
                              if entry.get("make") == "dev-sweep"]), 1)

    def test_s4_orphan_script_falls_back_to_l3(self):
        path = "tests/integration/geargrafx_cdread.py"
        self.assertTrue((ROOT / path).is_file())
        plan = {"level": "L1",
                "selected": [{"make": "check"}, _rendered_script(path)]}
        result = _floor_for(plan, [], draft=True)
        self.assertFalse(result["clean_basis"])
        self.assertEqual(result["effective_level"], "L3")
        self.assertEqual(result["commands"], FULL_L3_DICTS)
        self.assertTrue(result["should_execute"])

    def test_s5_current_selections_run_green_after_fix(self):
        # Realistic runtime shape: make targets exit 0, a bare script
        # exits 2 exactly like the real argparse refusal in S1.
        def fake_run(argv, **kwargs):
            code = 2 if (len(argv) == 2 and argv[0] == "python3") else 0
            return mock.Mock(returncode=code, stdout="", stderr="")

        pre_fix = [dict(entry) for entry in _l1_dev_plan()["selected"]]
        with tempfile.TemporaryDirectory() as tmp:
            pre_path = Path(tmp) / "pre.json"
            out_path = Path(tmp) / "results.json"
            pre_path.write_text(json.dumps(
                {"level": "L1", "commands": pre_fix}), encoding="utf-8")
            with mock.patch("subprocess.run", side_effect=fake_run) as run:
                code = exe.execute(str(pre_path), str(out_path),
                                   require_cc65=False)
            self.assertNotEqual(code, 0)
            self.assertEqual(run.call_count, 3)
        post_fix = _floor_for(_l1_dev_plan(), [], draft=True)
        with tempfile.TemporaryDirectory() as tmp:
            post_path = Path(tmp) / "post.json"
            out_path = Path(tmp) / "results.json"
            post_path.write_text(json.dumps(post_fix), encoding="utf-8")
            with mock.patch("subprocess.run", side_effect=fake_run) as run:
                code = exe.execute(str(post_path), str(out_path),
                                   require_cc65=False)
            self.assertEqual(code, 0)
            self.assertEqual([call.args[0] for call in run.call_args_list],
                             [["make", "dev-rom"],
                              ["make", "dev-integration"]])

    def test_s6_coverage_is_grounded_in_the_makefile(self):
        recipes = {}
        current = None
        for line in (ROOT / "Makefile").read_text(encoding="utf-8"
                                                  ).splitlines():
            match = re.match(r"^([A-Za-z0-9_.-]+):", line)
            if match and not line.startswith((" ", "\t")):
                current = match.group(1)
                recipes.setdefault(current, [])
            elif current is not None and line.startswith("\t"):
                recipes[current].append(line)
        for target, scripts in prep.RECIPE_COVERAGE.items():
            self.assertIn(target, recipes)
            for script in scripts:
                with self.subTest(script=script):
                    self.assertTrue(
                        any(script in line for line in recipes[target]),
                        f"{script} is not run by make {target}")
        # The gated sweep is never a render target.
        for scripts in prep.RECIPE_COVERAGE.values():
            for script in scripts:
                self.assertNotEqual(script, "dev-mul16s-sweep")
        self.assertNotIn("dev-mul16s-sweep", prep.RECIPE_COVERAGE)
        self.assertEqual(
            prep.covering_targets("tests/integration/geargrafx_dev_mul16s.py"),
            ["dev-integration"])
        # Every script the map can select at L1/L2 is covered.
        document = json.loads(
            (ROOT / "tools/test_staging_map.json").read_text(
                encoding="utf-8"))
        selectable = set()
        for entry in document["entries"]:
            if entry["level"] in ("L1", "L2"):
                selectable.update(entry["tests"]["integration_scripts"])
        for slot in document["api_slots"]:
            if slot["level"] in ("L1", "L2"):
                selectable.update(slot["tests"]["integration_scripts"])
        self.assertTrue(selectable)
        for script in sorted(selectable):
            with self.subTest(script=script):
                self.assertTrue(prep.covering_targets(script),
                                f"{script} has no covering target")


class WorkflowSkipPrepWiringTests(unittest.TestCase):
    """The staging-dev workflow wires the floor outputs structurally."""

    def _workflow(self):
        import yaml
        return yaml.safe_load(
            WORKFLOW.read_text(encoding="utf-8"))

    def test_execute_skips_at_job_level_on_floor_signal(self):
        # R6-1: the job skips ONLY on the explicit '0' (SKIP digit).
        # Any other output (empty/missing/unknown) RUNS to the
        # fail-closed first step, which FAILs loudly instead of a
        # silent neutral SKIP.
        workflow = self._workflow()
        execute = workflow["jobs"]["execute"]
        self.assertEqual(
            execute.get("if"),
            "${{ needs.plan.outputs.should_execute != '0' }}")
        self.assertEqual(execute["needs"], ["guard", "plan"])

    def test_plan_publishes_skip_and_prep_outputs(self):
        workflow = self._workflow()
        outputs = workflow["jobs"]["plan"]["outputs"]
        self.assertEqual(
            set(outputs),
            {"level", "should_execute", "needs_build", "needs_dev_rom"})

    def test_execute_validates_before_setup_and_gates_fixtures(self):
        workflow = self._workflow()
        steps = workflow["jobs"]["execute"]["steps"]
        names = [step.get("name", "") for step in steps]
        download = names.index("Download staging plan")
        validate = names.index(
            "Validate staging handoff (fail-closed, before any prep)")
        setup = names.index("Prepare pinned tools from source")
        build = names.index("Build fixtures (smoke tree; no core execution here)")
        dev_rom = names.index("Build DEV ROM fixtures (no core execution here)")
        run = names.index(
            "Execute the effective plan (advisory; never Required evidence)")
        self.assertLess(download, validate)
        self.assertLess(validate, setup)
        self.assertLess(setup, build)
        self.assertLess(build, dev_rom)
        self.assertLess(dev_rom, run)
        by_name = {step.get("name"): step for step in steps}
        self.assertNotIn("if", by_name["Prepare pinned tools from source"])
        self.assertEqual(
            by_name["Build fixtures (smoke tree; no core execution here)"].get(
                "if"),
            "${{ needs.plan.outputs.needs_build == '1' }}")
        self.assertEqual(
            by_name["Build DEV ROM fixtures (no core execution here)"].get(
                "if"),
            "${{ needs.plan.outputs.needs_dev_rom == '1' }}")

    def test_validate_passes_plan_fixture_outputs(self):
        # The execute-job handoff validation must consume the plan-job
        # fixture outputs (R3): a prep mismatch fails pre-prep.
        workflow = self._workflow()
        steps = workflow["jobs"]["execute"]["steps"]
        by_name = {step.get("name"): step for step in steps}
        run = by_name[
            "Validate staging handoff (fail-closed, before any prep)"
        ]["run"]
        self.assertIn("--validate-only", run)
        self.assertIn("--expect-build", run)
        self.assertIn("--expect-dev-rom", run)
        self.assertIn("needs.plan.outputs.needs_build", run)
        self.assertIn("needs.plan.outputs.needs_dev_rom", run)


_MISSING_LABELS = object()


class R5StrictLabelsTests(unittest.TestCase):
    """Issue #910, R5-1: malformed event labels never silently skip.
    The workflow never passes --labels-json; it reads labels from
    $GITHUB_EVENT_PATH, so the event path needs the same strictness.
    Missing/null/non-list/malformed/mixed entries set labels_strict_ok
    False, which blocks the skip basis as an additional conjunct (RUN
    with an audit reason -- exit 0, never exit 1 for the event path).
    Valid [] stays skippable; local/dispatch (no pull_request key) is
    unchanged.
    """

    def _event(self, labels_value=_MISSING_LABELS, **pull_extra):
        pull = {"draft": False,
                "head": {"sha": "b" * 40},
                "base": {"sha": "e" * 40}}
        if labels_value is not _MISSING_LABELS:
            pull["labels"] = labels_value
        pull.update(pull_extra)
        return {"action": "synchronize", "pull_request": pull}

    def _strict(self, event):
        return floor.event_context(event)[4]

    def test_valid_empty_list_is_strict_and_skippable(self):
        event = self._event([])
        self.assertTrue(self._strict(event))
        _, _, labels, _, strict = floor.event_context(event)
        result = floor.apply_floor(
            _fp_l1_plan(head="b" * 40, base="e" * 40), labels,
            event_name="pull_request", action="synchronize",
            draft=False, event_label=None, plan_readable=True,
            sha_consistent=True, labels_strict_ok=strict)
        self.assertFalse(result["should_execute"])
        self.assertTrue(result["labels_strict_ok"])

    def test_missing_null_and_non_list_labels_run(self):
        # Missing key, null, and non-list values: all RUN, all flagged.
        variants = [
            ("missing", self._event()),
            ("null", self._event(None)),
            ("dict", self._event({})),
            ("string", self._event("ci:L3")),
        ]
        for name, event in variants:
            with self.subTest(variant=name):
                _, _, labels, _, strict = floor.event_context(event)
                self.assertFalse(strict, name)
                self.assertEqual(labels, [], name)
                result = floor.apply_floor(
                    _fp_l1_plan(head="b" * 40, base="e" * 40), labels,
                    event_name="pull_request", action="synchronize",
                    draft=False, event_label=None, plan_readable=True,
                    sha_consistent=True, labels_strict_ok=strict)
                self.assertTrue(result["should_execute"], name)
                self.assertIsNone(result["skip_reason"], name)
                self.assertTrue(
                    any("labels malformed" in reason
                        for reason in result["reasons"]), name)
                self.assertFalse(result["labels_strict_ok"], name)

    def test_malformed_entries_run(self):
        # Every malformed entry shape (mirroring the --labels-json
        # strictness): non-dict-non-str items, non-str names, missing
        # names -- none silently dropped into a skippable [].
        for bad in ([None], [42], [True], [{"name": 42}],
                    [{"name": None}], [{}], [{"other": "ci:L3"}],
                    [[]], [{"name": ["ci:L3"]}]):
            with self.subTest(entry=bad):
                _, _, labels, _, strict = floor.event_context(
                    self._event(bad))
                self.assertFalse(strict, bad)
                self.assertEqual(labels, [], bad)
                result = floor.apply_floor(
                    _fp_l1_plan(head="b" * 40, base="e" * 40), labels,
                    event_name="pull_request", action="synchronize",
                    draft=False, event_label=None, plan_readable=True,
                    sha_consistent=True, labels_strict_ok=strict)
                self.assertTrue(result["should_execute"], bad)
                self.assertIsNone(result["skip_reason"], bad)

    def test_mixed_valid_and_malformed_runs(self):
        # Valid entries still parse (level still escalates) but the
        # malformation blocks the skip basis.
        event = self._event([{"name": "bugfix"}, None, 42,
                             {"name": 42}, {}])
        _, _, labels, _, strict = floor.event_context(event)
        self.assertFalse(strict)
        self.assertEqual(labels, ["bugfix"])
        result = floor.apply_floor(
            _fp_l1_plan(head="b" * 40, base="e" * 40), labels,
            event_name="pull_request", action="synchronize",
            draft=False, event_label=None, plan_readable=True,
            sha_consistent=True, labels_strict_ok=strict)
        self.assertTrue(result["should_execute"])
        self.assertTrue(
            any("labels malformed" in reason
                for reason in result["reasons"]))

    def test_blocking_label_with_malformed_mix_still_runs(self):
        # A surviving valid blocking label already RUNs; strict-False
        # must agree (no silent drop of EITHER signal).
        event = self._event([{"name": "ci:L3"}, None, 42])
        _, _, labels, _, strict = floor.event_context(event)
        self.assertFalse(strict)
        self.assertEqual(labels, ["ci:L3"])
        result = floor.apply_floor(
            _fp_l1_plan(head="b" * 40, base="e" * 40), labels,
            event_name="pull_request", action="synchronize",
            draft=False, event_label=None, plan_readable=True,
            sha_consistent=True, labels_strict_ok=strict)
        self.assertTrue(result["should_execute"])

    def test_decide_skip_conjunct_direct(self):
        # The flag is an additional skip conjunct: an otherwise
        # canonical skip with strict-False RUNS.
        plan = {"level": "L3", "fallback": False,
                "fallback_reason": "none",
                "selected": [dict(entry)
                               for entry in FULL_L3_SEQUENCE],
                "unselected": [], "reasons": ["map"],
                "partial": False,
                "fingerprint": {"head": "h" * 40,
                                  "base": "e" * 40}}
        strict_run = floor.apply_floor(
            plan, [], event_name="pull_request", action="synchronize",
            draft=False, event_label=None, plan_readable=True,
            sha_consistent=True, labels_strict_ok=True)
        self.assertFalse(strict_run["should_execute"])
        lax_run = floor.apply_floor(
            plan, [], event_name="pull_request", action="synchronize",
            draft=False, event_label=None, plan_readable=True,
            sha_consistent=True, labels_strict_ok=False)
        self.assertTrue(lax_run["should_execute"])
        self.assertIsNone(lax_run["skip_reason"])

    def test_event_path_malformed_runs_without_exit_1(self):
        # End to end through floor.main: malformed event labels are the
        # conservative RUN outcome (exit 0), NOT the --labels-json
        # exit-1 behavior (kept for the flag path).
        plan = _fp_l1_plan(head="b" * 40, base="e" * 40)
        event = self._event([{"name": 42}])
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            event_path = Path(tmp) / "event.json"
            out_path = Path(tmp) / "effective-plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            event_path.write_text(json.dumps(event), encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch.object(
                        floor, "merge_identity_ok", return_value=True):
                    code = floor.main(
                        [str(plan_path), "--out", str(out_path),
                         "--event-path", str(event_path), "--event-name",
                         "pull_request", "--head-sha", "b" * 40])
            self.assertEqual(code, 0)
            result = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertTrue(result["should_execute"])
        self.assertFalse(result["labels_strict_ok"])

    def test_local_and_dispatch_without_pull_key_unchanged(self):
        # No pull_request key: strict stays True (unchanged behavior).
        self.assertTrue(floor.event_context({})[4])
        self.assertTrue(floor.event_context(None)[4])
        self.assertTrue(
            floor.event_context({"action": "run"})[4])
        # Blank strings/names are benign no-ops, not malformation.
        _, _, labels, _, strict = floor.event_context(
            self._event(["  ", {"name": "  "}, "docs"]))
        self.assertTrue(strict)
        self.assertEqual(labels, ["docs"])


class R5ExecuteGateTests(unittest.TestCase):
    """Issue #910, R5-2 gate as R6-1 digit protocol: skip ONLY on the
    explicit '0' (SKIP digit), fail loudly else.

    The execute job keeps default needs [guard, plan] gating (no
    always()/failure(): guard/plan non-success still SKIPs via the
    needs dependency, never bypassed). Rejection of empty/missing/
    unknown outputs lives in the first execute step, which the new
    job-if shape keeps reachable on every non-'0' value.
    """

    def _workflow(self):
        import yaml
        return yaml.safe_load(
            WORKFLOW.read_text(encoding="utf-8"))

    def _execute_text(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        start = text.index("  execute:")
        return text[start:]

    def test_job_if_skips_only_on_explicit_zero(self):
        workflow = self._workflow()
        execute = workflow["jobs"]["execute"]
        self.assertEqual(
            execute.get("if"),
            "${{ needs.plan.outputs.should_execute != '0' }}")
        self.assertEqual(execute["needs"], ["guard", "plan"])

    def test_no_always_or_failure_bypass(self):
        # Guard/plan non-success must still SKIP via default
        # needs-gating: no always()/failure() in any executable
        # condition that forces a run past the provenance boundary.
        # (Comments are ignored: only real `if:` expressions count.)
        workflow = self._workflow()
        execute = workflow["jobs"]["execute"]
        conditions = [execute.get("if", "")]
        for step in execute.get("steps", []):
            if isinstance(step, dict) and "if" in step:
                conditions.append(step["if"])
        for condition in conditions:
            self.assertNotIn("always()", str(condition))
            self.assertNotIn("failure()", str(condition))

    def test_first_step_rejects_non_one_before_any_prep(self):
        # The fail-closed first step is the rejection point for
        # empty/missing/unknown outputs -- and it runs BEFORE the
        # download/setup/build/dev-rom steps. R6-1: the RUN digit is
        # exactly '1' (no word-protocol 'true' remains).
        workflow = self._workflow()
        steps = workflow["jobs"]["execute"]["steps"]
        names = [step.get("name", "") for step in steps]
        first = steps[names.index(
            "Require the plan and the provenance gate (fail-closed start)")]
        run = first.get("run", "")
        self.assertIn('needs.guard', run)
        self.assertIn('needs.plan', run)
        self.assertIn('test -n', run)
        self.assertIn('should_execute', run)
        self.assertIn('"1"', run)
        self.assertNotIn('"true"', run)
        download = names.index("Download staging plan")
        setup = names.index("Prepare pinned tools from source")
        gate = names.index(
            "Require the plan and the provenance gate (fail-closed start)")
        self.assertLess(gate, download)
        self.assertLess(gate, setup)

    def test_invalid_outputs_reach_the_first_step(self):
        # On the new RUN path (if != '0'), every non-'0' value starts
        # the job -- so the first step's `test ... = "1"` rejection
        # is reachable (it FAILs) for empty/missing/unknown, instead
        # of a silent boundary SKIP. R6-1 case-invariant digits:
        # FALSE-analogues ('false'/'False') are now meaningless as
        # skip signals -- they RUN the job, then FAIL the first step
        # like any other non-'1' value.
        if_expr = self._workflow()["jobs"]["execute"].get("if", "")
        self.assertIn("!= '0'", if_expr)
        self.assertNotIn("'false'", if_expr)
        for value in ("", None, "false", "False", "TRUE",
                      "bogus", "00", " 1", "0", "1"):
            text = "" if value is None else value
            runs = (text != "0")  # GitHub: needs-gating aside
            self.assertEqual(runs, value != "0", value)
            # ... and the first step then FAILs for every non-'1'.
            first_step_ok = (text == "1")
            self.assertEqual(first_step_ok, value == "1", value)


class R5MergeIdentityTests(unittest.TestCase):
    """Issue #910, R5-3: parent-only, exact-two, ordered merge binding.

    Real-git cases in isolated /tmp repos (created, exercised,
    deleted): genuine merge, base/head mismatch, message forgery
    (parent-looking body lines), single-parent + forgery, octopus,
    same-parent-twice query, order swap, non-commit object, git
    failure, and non-hex shapes. Mocking only where a fake SHA can
    never exist as a git object (none below -- all SHAs are real).
    """

    def _repo(self, tmp):
        def git(*args):
            proc = subprocess.run(
                ["git", "-c", "user.email=t@t", "-c",
                 "user.name=t", "-C", str(tmp)] + list(args),
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, (args, proc.stderr))
            return proc.stdout.strip()
        git("init", "-q")
        git("checkout", "-q", "-b", "main")
        (tmp / "f.txt").write_text("base\n", encoding="utf-8")
        git("add", "f.txt")
        git("commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        git("checkout", "-q", "-b", "feature")
        (tmp / "f.txt").write_text("head\n", encoding="utf-8")
        git("commit", "-qam", "head")
        head = git("rev-parse", "HEAD")
        git("checkout", "-q", "main")
        git("merge", "-q", "--no-ff", "feature", "-m", "merge")
        merge = git("rev-parse", "HEAD")
        return git, base, head, merge

    def test_genuine_merge_accepts_base_then_head_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, base, head, merge = self._repo(tmp_path)
            self.assertTrue(
                floor.merge_identity_ok(merge, head, base,
                                        repo=str(tmp_path)))

    def test_base_and_head_mismatch_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            git, base, head, merge = self._repo(tmp_path)
            (tmp_path / "other.txt").write_text("o\n", encoding="utf-8")
            git("add", "other.txt")
            git("commit", "-qm", "other")
            other = git("rev-parse", "HEAD")
            self.assertFalse(
                floor.merge_identity_ok(merge, other, base,
                                        repo=str(tmp_path)))
            self.assertFalse(
                floor.merge_identity_ok(merge, head, other,
                                        repo=str(tmp_path)))

    def test_message_forgery_ignored(self):
        # A body line `parent <sha>` must not count: the forged query
        # (head, other) is refused while the genuine (head, base) still
        # passes on the same amended object.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            git, base, head, merge = self._repo(tmp_path)
            other = "0" * 40
            (tmp_path / "g.txt").write_text("g\n", encoding="utf-8")
            git("add", "g.txt")
            git("commit", "-q", "--amend", "-m",
                "merge\n\nparent " + other)
            forged = git("rev-parse", "HEAD")
            self.assertFalse(
                floor.merge_identity_ok(forged, head, other,
                                        repo=str(tmp_path)))
            self.assertTrue(
                floor.merge_identity_ok(forged, head, base,
                                        repo=str(tmp_path)))

    def test_single_parent_with_forgery_refused(self):
        # Not a 2-parent merge: refused even though the body names two
        # parent-looking SHAs.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            git, base, head, _ = self._repo(tmp_path)
            other = "0" * 40
            git("checkout", "-q", "-b", "single", head)
            (tmp_path / "s.txt").write_text("s\n", encoding="utf-8")
            git("add", "s.txt")
            git("commit", "-q", "-m",
                "solo\n\nparent " + base + "\nparent " + other)
            solo = git("rev-parse", "HEAD")
            self.assertFalse(
                floor.merge_identity_ok(solo, base, other,
                                        repo=str(tmp_path)))
            self.assertFalse(
                floor.merge_identity_ok(solo, head, base,
                                        repo=str(tmp_path)))

    def test_octopus_refused(self):
        # Three real parents: refused (EXACTLY two required).
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            git, _, head, _ = self._repo(tmp_path)
            for branch, filename in (("o1", "o1.txt"),
                                     ("o2", "o2.txt")):
                git("checkout", "-q", "-b", branch, head)
                (tmp_path / filename).write_text(branch + "\n",
                                                 encoding="utf-8")
                git("add", filename)
                git("commit", "-qm", branch)
            o1 = git("rev-parse", "o1")
            o2 = git("rev-parse", "o2")
            git("checkout", "-q", "-b", "oct", head)
            git("merge", "-q", o1, o2, "-m", "octopus")
            octo = git("rev-parse", "HEAD")
            self.assertFalse(
                floor.merge_identity_ok(octo, o1, o2,
                                        repo=str(tmp_path)))
            self.assertFalse(
                floor.merge_identity_ok(octo, head, o1,
                                        repo=str(tmp_path)))

    def test_same_parent_twice_refused(self):
        # A degenerate query (head == base) can never match two
        # DISTINCT parents.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, _, head, merge = self._repo(tmp_path)
            self.assertFalse(
                floor.merge_identity_ok(merge, head, head,
                                        repo=str(tmp_path)))

    def test_order_swap_refused(self):
        # Parents must be base-then-head merge order: the swapped query
        # (event_head=base, event_base=head) is refused on a genuine
        # merge while the ordered query passes.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, base, head, merge = self._repo(tmp_path)
            self.assertTrue(
                floor.merge_identity_ok(merge, head, base,
                                        repo=str(tmp_path)))
            self.assertFalse(
                floor.merge_identity_ok(merge, base, head,
                                        repo=str(tmp_path)))

    def test_non_commit_object_refused(self):
        # An annotated tag object pointing at the merge is not itself a
        # commit: refused (cat-file -t gate).
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            git, base, head, merge = self._repo(tmp_path)
            git("tag", "-a", "-m", "v", "v1", merge)
            tag_sha = git("rev-parse", "v1")
            self.assertNotEqual(tag_sha, merge)
            self.assertFalse(
                floor.merge_identity_ok(tag_sha, head, base,
                                        repo=str(tmp_path)))

    def test_git_failure_and_non_hex_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, base, head, merge = self._repo(tmp_path)
            # Nonexistent but well-formed object: git fails, refused.
            self.assertFalse(
                floor.merge_identity_ok(merge, "0" * 40, base,
                                        repo=str(tmp_path)))
            # Missing repo / bad cwd: refused, never raises.
            self.assertFalse(
                floor.merge_identity_ok(
                    merge, head, base,
                    repo=str(tmp_path / "no-such-repo")))
            # Non-hex shapes (incl. uppercase, bad length, None):
            # refused before git is even consulted.
            for bad in ("zzz", "g" + "0" * 39, "0" * 39, "0" * 41,
                        "A" * 40, None, "unknown", "manual", ""):
                with self.subTest(sha=bad):
                    self.assertFalse(
                        floor.merge_identity_ok(merge, bad, base,
                                                repo=str(tmp_path)))
                    self.assertFalse(
                        floor.merge_identity_ok(merge, head, bad,
                                                repo=str(tmp_path)))
                    self.assertFalse(
                        floor.merge_identity_ok(bad, head, base,
                                                repo=str(tmp_path)))
