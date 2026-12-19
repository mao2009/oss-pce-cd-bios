import shutil
"""BIOS DEV Nightly state kind (separate from the HuCARD fixture Nightly)."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import nightly  # noqa: E402

SHA = "a" * 40
OTHER = "b" * 40


def bios_state(sha=SHA):
    return {
        "schema": nightly.BIOS_SCHEMA, "source_ref": "main", "source_sha": sha,
        "status": nightly.BIOS_STATUS,
        "roms": [
            {"profile": "dev-multibank", "rom": "build/debug/bios-dev/x.pce",
             "rom_sha256": "c" * 64, "rom_bytes": nightly.BIOS_ROM_BYTES, "published": True},
            {"profile": "multibank-experimental", "rom": "build/debug/bios-dev-multibank/y.pce",
             "rom_sha256": "d" * 64, "rom_bytes": nightly.BIOS_ROM_BYTES, "published": False},
        ],
        "abi": "UNVERIFIED", "release_eligible": False, "release_gate": "BLOCKED",
    }


def fixture_state(sha=SHA):
    return {"schema": nightly.SCHEMA, "source_ref": "main", "source_sha": sha,
            "rom_sha256": "c" * 64, "status": nightly.STATUS}


class BiosStateTests(unittest.TestCase):
    def test_valid_state_is_accepted(self):
        self.assertTrue(nightly.valid_bios_state(bios_state()))

    def test_safety_or_identity_mutations_are_rejected(self):
        mutations = (
            {"schema": "other"}, {"source_ref": "feature"}, {"source_sha": "bad"},
            {"status": "release"}, {"abi": "VERIFIED"}, {"release_eligible": True},
            {"release_gate": "ALLOWED"}, {"roms": []},
        )
        for change in mutations:
            with self.subTest(change=change):
                self.assertFalse(nightly.valid_bios_state({**bios_state(), **change}))
        for field in bios_state():
            incomplete = bios_state()
            incomplete.pop(field)
            with self.subTest(missing=field):
                self.assertFalse(nightly.valid_bios_state(incomplete))

    def test_every_rom_entry_is_checked(self):
        def mutate(index, change):
            state = bios_state()
            state["roms"][index].update(change)
            return state

        for state in (
            mutate(0, {"rom_sha256": "bad"}), mutate(0, {"rom_bytes": 8192}),
            mutate(0, {"published": False}), mutate(1, {"published": True}),
            mutate(0, {"profile": "g5-experimental"}), mutate(1, {"profile": "dev-multibank"}),
            {**bios_state(), "roms": bios_state()["roms"][:1]},
        ):
            with self.subTest(state=state):
                self.assertFalse(nightly.valid_bios_state(state))

    def test_kinds_never_accept_each_other(self):
        self.assertFalse(nightly.valid_state(bios_state()))
        self.assertFalse(nightly.valid_bios_state(fixture_state()))

    def test_decide_is_success_and_sha_only(self):
        self.assertTrue(nightly.decide(SHA, None, nightly.BIOS))
        self.assertFalse(nightly.decide(SHA, bios_state(), nightly.BIOS))
        self.assertTrue(nightly.decide(OTHER, bios_state(), nightly.BIOS))
        self.assertTrue(nightly.decide(SHA, fixture_state(), nightly.BIOS))
        with self.assertRaises(ValueError):
            nightly.decide("invalid", bios_state(), nightly.BIOS)


def public_inventory(run_id=1, sha=SHA, expired=False, name=None, head_branch="main",
                     repository_id=7, head_repository_id=7):
    return [{"artifacts": [{
        "id": 9, "name": name or f"nightly-bios-dev-{sha}", "expired": expired,
        "workflow_run": {"id": run_id, "head_sha": sha, "head_branch": head_branch,
                         "repository_id": repository_id,
                         "head_repository_id": head_repository_id}}]}]


class BiosBaselineTests(unittest.TestCase):
    def find(self, metadata=None, state=..., state_pages=None, public_pages=..., public_error=None):
        calls = []
        state_pages = state_pages if state_pages is not None else [
            {"artifacts": [{"id": 1, "expired": False, "workflow_run": {"id": 1}}]}]
        public_pages = public_inventory() if public_pages is ... else public_pages
        run = {"id": 1, "status": "completed", "conclusion": "success",
               "path": nightly.BIOS.workflow_path, "head_branch": "main", "head_sha": SHA,
               "repository": {"id": 7}}
        run.update(metadata or {})

        def fake(*args):
            calls.append(args)
            if "--paginate" in args:
                endpoint = args[-1]
                if "name=nightly-bios-success-state" in endpoint:
                    return json.dumps(state_pages)
                if "name=nightly-bios-dev-" in endpoint:
                    if public_error is not None:
                        raise public_error
                    return json.dumps(public_pages)
                raise AssertionError(endpoint)
            if args[0] == "api":
                return json.dumps(run)
            self.assertEqual(nightly.BIOS.state_artifact, args[args.index("--name") + 1])
            directory = Path(args[args.index("--dir") + 1])
            (directory / nightly.BIOS.state_file).write_text(
                json.dumps(bios_state() if state is ... else state))
            return ""

        with patch("nightly.gh", side_effect=fake):
            result = nightly.find_baseline("owner/repo", "999", nightly.BIOS)
        return result, calls

    def test_queries_and_downloads_only_the_bios_state_artifact(self):
        result, calls = self.find()
        self.assertEqual(bios_state(), result)
        self.assertIn("name=nightly-bios-success-state", " ".join(calls[0]))
        downloads = [call for call in calls if "--name" in call]
        self.assertEqual(1, len(downloads))
        self.assertEqual("nightly-bios-success-state", downloads[0][downloads[0].index("--name") + 1])

    def test_wrong_workflow_branch_or_failed_run_is_ignored(self):
        for metadata in ({"path": ".github/workflows/nightly.yml"}, {"head_branch": "feature"},
                         {"conclusion": "failure"}, {"conclusion": "cancelled"}, {"status": "in_progress"}):
            with self.subTest(metadata=metadata):
                self.assertIsNone(self.find(metadata=metadata)[0])

    def test_invalid_state_is_ignored(self):
        for state in (None, "{broken", [], {**bios_state(), "abi": "VERIFIED"},
                      {**bios_state(), "source_sha": OTHER}):
            with self.subTest(state=state):
                self.assertIsNone(self.find(state=state)[0])

    def test_api_failure_is_indeterminate(self):
        with patch("nightly.gh", side_effect=OSError("network")):
            with self.assertRaisesRegex(ValueError, "indeterminate"):
                nightly.find_baseline("owner/repo", "999", nightly.BIOS)

    def test_public_artifact_from_the_owning_run_is_required_to_skip(self):
        self.assertEqual(bios_state(), self.find()[0])
        for pages in ([], [{"artifacts": []}]):
            with self.subTest(pages=pages):
                self.assertIsNone(self.find(public_pages=pages)[0])

    def test_expired_public_artifact_forces_rebuild(self):
        self.assertIsNone(self.find(public_pages=public_inventory(expired=True))[0])

    def test_public_artifact_must_match_run_and_sha_identity(self):
        for pages in (public_inventory(run_id=2), public_inventory(sha=OTHER),
                      public_inventory(name=f"nightly-bios-dev-{OTHER}"),
                      public_inventory(head_branch="feature"),
                      public_inventory(repository_id=8),
                      public_inventory(head_repository_id=8)):
            with self.subTest(pages=pages):
                self.assertIsNone(self.find(public_pages=pages)[0])

    def test_public_artifact_inventory_failure_is_indeterminate(self):
        with self.assertRaisesRegex(ValueError, "indeterminate"):
            self.find(public_error=OSError("network"))

    def test_malformed_public_inventory_is_indeterminate(self):
        for pages in ({}, [{"artifacts": None}], [None],
                      [{"artifacts": [{"name": "x"}]}],
                      [{"artifacts": [{"name": f"nightly-bios-dev-{SHA}", "expired": False,
                                       "workflow_run": {}}]}]):
            with self.subTest(pages=pages):
                with self.assertRaisesRegex(ValueError, "indeterminate"):
                    self.find(public_pages=pages)

    def test_no_public_rom_bytes_are_downloaded(self):
        _, calls = self.find()
        names = [call[call.index("--name") + 1] for call in calls if "--name" in call]
        self.assertEqual(["nightly-bios-success-state"], names)


class RequiredCiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        workflows = self.root / ".github/workflows"
        workflows.mkdir(parents=True)
        (workflows / "push.yml").write_text(
            "on:\n  push:\n    branches: [main]\njobs:\n  verify:\n    runs-on: x\n"
            "    steps:\n      - run: true\n")
        (workflows / "pr.yml").write_text(
            "on: [pull_request]\njobs:\n  guard-pr:\n    runs-on: x\n"
            "    steps:\n      - run: true\n")

    def tearDown(self):
        self.temp.cleanup()

    def verify(self, rules=None, runs=None, checks=None, api_error=None, run_pages=None,
               jobs_by_run=None):
        rules = rules if rules is not None else [{
            "type": "required_status_checks", "parameters": {"required_status_checks": [
                {"context": "verify"}, {"context": "guard-pr"}]}}]
        runs = runs if runs is not None else [{
            "id": 1, "head_sha": SHA, "head_branch": "main", "event": "push",
            "status": "completed", "path": ".github/workflows/push.yml"}]
        checks = checks if checks is not None else [{
            "id": 1, "name": "verify", "status": "completed", "conclusion": "success",
            "head_sha": SHA, "run_id": 1}]

        def fake(*args):
            endpoint = args[-1]
            if api_error is not None:
                raise api_error
            if "rules/branches/main" in endpoint:
                return rules
            if "/actions/runs?" in endpoint:
                return run_pages if run_pages is not None else [{"workflow_runs": runs}]
            if "/jobs?" in endpoint:
                if jobs_by_run is not None:
                    run_id = int(endpoint.split("/runs/")[1].split("/")[0])
                    return jobs_by_run.get(run_id, [])
                return [{"jobs": checks}]
            raise AssertionError(endpoint)

        with patch("nightly.api", side_effect=fake):
            return nightly.verify_required_ci("owner/repo", SHA, root=self.root)

    def test_all_push_checks_succeed_and_pr_only_check_is_not_applicable(self):
        result = self.verify()
        self.assertEqual(["verify"], result["verified_push"])
        self.assertEqual(["guard-pr"], result["not_applicable_push"])

    def test_other_sha_run_is_refused(self):
        runs = [{"id": 1, "head_sha": OTHER, "head_branch": "main", "event": "push",
                 "status": "completed", "path": ".github/workflows/push.yml"}]
        with self.assertRaises(ValueError):
            self.verify(runs=runs)

    def test_pending_run_is_refused(self):
        runs = [{"id": 1, "head_sha": SHA, "head_branch": "main", "event": "push",
                 "status": "in_progress", "path": ".github/workflows/push.yml"}]
        with self.assertRaisesRegex(ValueError, "still in_progress"):
            self.verify(runs=runs)

    def test_failed_cancelled_or_skipped_check_is_refused(self):
        for conclusion in ("failure", "cancelled", "skipped", "neutral", None):
            with self.subTest(conclusion=conclusion):
                checks = [{"id": 1, "name": "verify", "status": "completed", "conclusion": conclusion,
                           "head_sha": SHA, "run_id": 1}]
                with self.assertRaises(ValueError):
                    self.verify(checks=checks)

    def test_missing_required_check_is_refused(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            self.verify(checks=[])

    def test_unrelated_workflow_check_does_not_satisfy(self):
        # The required "verify" context lives in another (for example PR) run, which is
        # never queried: jobs are read only from the main push runs.
        checks = [{"id": 1, "name": "scope", "status": "completed", "conclusion": "success",
                   "head_sha": SHA, "run_id": 1}]
        with self.assertRaisesRegex(ValueError, "missing"):
            self.verify(checks=checks)

    def test_latest_check_decides_after_a_rerun(self):
        checks = [
            {"id": 1, "name": "verify", "status": "completed", "conclusion": "success",
             "head_sha": SHA, "run_id": 1},
            {"id": 2, "name": "verify", "status": "completed", "conclusion": "failure",
             "head_sha": SHA, "run_id": 1},
        ]
        with self.assertRaises(ValueError):
            self.verify(checks=checks)

    def test_api_failure_is_not_a_skip(self):
        with self.assertRaisesRegex(ValueError, "indeterminate"):
            self.verify(api_error=ValueError("GitHub API unavailable/invalid response; Nightly decision indeterminate"))

    def test_required_check_with_no_defining_workflow_is_refused(self):
        rules = [{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "unknown"}]}}]
        with self.assertRaisesRegex(ValueError, "not defined"):
            self.verify(rules=rules)

    def test_push_workflow_that_ignores_main_is_not_applicable(self):
        path = self.root / ".github/workflows/push.yml"
        path.write_text("on:\n  push:\n    branches-ignore: [main]\njobs:\n  verify:\n"
                        "    runs-on: x\n    steps:\n      - run: true\n")
        result = self.verify(checks=[])
        self.assertEqual(["guard-pr", "verify"], result["not_applicable_push"])

    def test_tag_only_push_workflow_is_not_applicable_to_main(self):
        (self.root / ".github/workflows/push.yml").write_text(
            "on:\n  push:\n    tags: [v*]\njobs:\n  verify:\n    runs-on: x\n"
            "    steps:\n      - run: true\n")
        result = self.verify(checks=[])
        self.assertIn("verify", result["not_applicable_push"])

    def test_empty_push_branch_filter_is_refused(self):
        (self.root / ".github/workflows/push.yml").write_text(
            "on:\n  push:\n    branches: []\njobs:\n  verify:\n    runs-on: x\n"
            "    steps:\n      - run: true\n")
        with self.assertRaises(ValueError):
            self.verify()

    def test_bare_push_trigger_is_applicable_to_main(self):
        (self.root / ".github/workflows/push.yml").write_text(
            "on:\n  push:\njobs:\n  verify:\n    runs-on: x\n    steps:\n      - run: true\n")
        result = self.verify()
        self.assertIn("verify", result["verified_push"])

    def test_a_missing_or_invalid_runs_page_is_refused(self):
        good = {"workflow_runs": [{"id": 1, "head_sha": SHA, "head_branch": "main",
                                  "event": "push", "status": "completed", "path": "x"}]}
        for pages in ([good, {}], [{"workflow_runs": None}], [{"workflow_runs": {}}], [None]):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                self.verify(run_pages=pages)

    def test_job_from_another_run_is_refused(self):
        runs = [{"id": 1, "head_sha": SHA, "head_branch": "main", "event": "push",
                 "status": "completed", "path": "x"},
                {"id": 2, "head_sha": SHA, "head_branch": "main", "event": "push",
                 "status": "completed", "path": "y"}]
        foreign = {"id": 1, "name": "verify", "status": "completed", "conclusion": "success",
                   "head_sha": SHA, "run_id": 2}
        with self.assertRaisesRegex(ValueError, "not the queried run"):
            self.verify(runs=runs, jobs_by_run={1: [{"jobs": [foreign]}], 2: [{"jobs": []}]})

    def test_job_run_id_missing_or_wrong_type_is_refused(self):
        base = {"id": 1, "name": "verify", "status": "completed", "conclusion": "success",
                "head_sha": SHA, "run_id": 1}
        for job in ({key: value for key, value in base.items() if key != "run_id"},
                    {**base, "run_id": "1"}, {**base, "run_id": None}):
            with self.subTest(job=job), self.assertRaises(ValueError):
                self.verify(checks=[job])

    def test_job_from_another_sha_is_refused(self):
        job = {"id": 1, "name": "verify", "status": "completed", "conclusion": "success",
               "head_sha": OTHER, "run_id": 1}
        with self.assertRaises(ValueError):
            self.verify(checks=[job])

    def test_multiple_pages_and_multiple_runs_are_accepted(self):
        runs = [{"id": 1, "head_sha": SHA, "head_branch": "main", "event": "push",
                 "status": "completed", "path": "x"},
                {"id": 2, "head_sha": SHA, "head_branch": "main", "event": "push",
                 "status": "completed", "path": "y"}]
        job = {"id": 1, "name": "verify", "status": "completed", "conclusion": "success",
               "head_sha": SHA, "run_id": 1}
        other_job = {**job, "id": 2, "run_id": 2}
        result = self.verify(
            run_pages=[{"workflow_runs": [runs[0]]}, {"workflow_runs": [runs[1]]}],
            jobs_by_run={1: [{"jobs": [job]}], 2: [{"jobs": [other_job]}]})
        self.assertEqual(["verify"], result["verified_push"])

    def test_malformed_run_payload_is_refused(self):
        for runs in ([{}], [{"id": 1, "head_sha": SHA, "head_branch": "main", "event": "pull_request",
                             "status": "completed", "path": "x"}]):
            with self.subTest(runs=runs):
                with self.assertRaises(ValueError):
                    self.verify(runs=runs)

    def test_no_push_run_is_refused(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            self.verify(runs=[])


class BiosRecordTests(unittest.TestCase):
    def build(self, root, directory_profile, sha=SHA, **manifest_overrides):
        directory = root / ("bios-dev" if directory_profile == "dev-multibank" else "bios-dev-multibank")
        directory.mkdir(parents=True, exist_ok=True)
        rom = directory / "image.pce"
        rom.write_bytes(b"\x01" * nightly.BIOS_ROM_BYTES)
        manifest = {
            "source_sha": sha, "working_tree_dirty": False,
            "status": "development-diagnostic-not-compatible-bios", "mode": "debug",
            "profile": directory_profile, "abi": "UNVERIFIED", "release_eligible": False,
            "rom_bytes": nightly.BIOS_ROM_BYTES,
            "rom_sha256": hashlib.sha256(rom.read_bytes()).hexdigest(),
            "cc65_revision": "pinned", "tool_versions": {"ca65": "v", "ld65": "v"},
        }
        manifest.update(manifest_overrides)
        (directory / "manifest.json").write_text(json.dumps(manifest))
        return directory

    def record(self, root, build_dirs, gate="BLOCKED: test gate"):
        cwd = os.getcwd()
        os.chdir(root)
        try:
            with patch("nightly.release_gate", return_value=gate):
                nightly.record_bios(build_dirs, SHA)
        finally:
            os.chdir(cwd)
        return json.loads((root / "build" / nightly.BIOS.state_file).read_text())

    def test_valid_record_writes_a_trustworthy_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = self.record(root, [self.build(root, "dev-multibank"),
                                       self.build(root, "multibank-experimental")])
            self.assertTrue(nightly.valid_bios_state(state))
            self.assertEqual(["dev-multibank", "multibank-experimental"],
                             [entry["profile"] for entry in state["roms"]])
            self.assertEqual([True, False], [entry["published"] for entry in state["roms"]])
            self.assertEqual("BLOCKED", state["release_gate"])
            self.assertEqual("BLOCKED: test gate", state["release_gate_message"])
            self.assertFalse(state["release_eligible"])
            self.assertEqual("UNVERIFIED", state["abi"])
            self.assertIn("NOT A RELEASE", state["warning"])
            self.assertIn("NOT_APPLICABLE", state["rom_pins"]["status"])

    def test_bad_builds_are_refused(self):
        cases = (
            {"working_tree_dirty": True}, {"source_sha": OTHER}, {"abi": "VERIFIED"},
            {"release_eligible": True}, {"mode": "release"}, {"status": "release"},
            {"rom_sha256": "0" * 64}, {"rom_bytes": 8192}, {"profile": "g5-experimental"},
        )
        for change in cases:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with self.assertRaises(ValueError):
                    self.record(root, [self.build(root, "dev-multibank", **change),
                                       self.build(root, "multibank-experimental")])

    def test_profile_must_match_its_build_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                self.record(root, [self.build(root, "dev-multibank", profile="multibank-experimental"),
                                   self.build(root, "multibank-experimental", profile="dev-multibank")])

    def test_incomplete_duplicate_or_missing_builds_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                self.record(root, [self.build(root, "dev-multibank")])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                self.record(root, [self.build(root, "dev-multibank"),
                                   self.build(root, "dev-multibank")])
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                self.record(Path(directory), [])

    def test_plan_kind_selects_the_bios_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            output, summary = Path(directory) / "output", Path(directory) / "summary"
            env = {"SOURCE_SHA": SHA, "GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "999",
                   "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary),
                   "GITHUB_REF": "refs/heads/main", "GITHUB_SHA": SHA}
            with patch.dict(os.environ, env), \
                    patch("nightly.verify_required_ci") as verify, \
                    patch("nightly.find_baseline", return_value=bios_state()) as find, \
                    patch("sys.argv", ["nightly.py", "--kind", "bios", "plan",
                                       "--ref", "refs/heads/main", "--event-sha", SHA]):
                nightly.main()
            self.assertEqual(("owner/repo", SHA), verify.call_args.args)
            self.assertEqual((nightly.BIOS,), find.call_args.args[2:])
            self.assertIn("build=false", output.read_text())


class FixtureCompatibilityTests(unittest.TestCase):
    def test_fixture_record_bytes_are_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "build/debug").mkdir(parents=True)
            (root / "build/debug/manifest.json").write_text(json.dumps(
                {"source_sha": SHA, "working_tree_dirty": False, "rom_sha256": "c" * 64}))
            cwd = os.getcwd()
            os.chdir(root)
            try:
                nightly.record_fixture(SHA)
            finally:
                os.chdir(cwd)
            expected = ("{\n"
                        f'  "schema": "{nightly.SCHEMA}",\n'
                        '  "source_ref": "main",\n'
                        f'  "source_sha": "{SHA}",\n'
                        '  "rom_sha256": "' + "c" * 64 + '",\n'
                        '  "status": "smoke-fixture-not-bios"\n'
                        "}\n")
            self.assertEqual(expected, (root / "build/nightly-state.json").read_text())



class PinDetectionTests(unittest.TestCase):
    def pin_state(self, manifest):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "spec").mkdir()
            (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                        root / "tests" / "integration" / "ipl_loader_rom.s")
            (root / "spec/rom_pins.json").write_text(json.dumps(manifest))
            with patch.object(nightly, "ROOT", root):
                return nightly._pin_state([{"rom": "build/debug/bios-dev/x.pce"}])

    def test_dev_pin_identities_are_refused(self):
        for pin in (
            {"id": "default-dev", "family": "other", "config": {"builder": "default_ipl_loader"}},
            {"id": "x", "family": "other", "config": {"builder": "build_rom"}},
            {"id": "x", "family": "dev-multibank", "config": {}},
            {"id": "x", "family": "other", "config": {"variant": "multibank-experimental"}},
        ):
            with self.subTest(pin=pin):
                with self.assertRaises(ValueError):
                    self.pin_state({"schema": "pce-rom-pins-v1", "roms": [pin]})

    def test_existing_ipl_loader_pins_are_not_dev_pins(self):
        state = self.pin_state({"schema": "pce-rom-pins-v1", "roms": [
            {"id": "default-ipl-loader", "family": "default", "config": {"builder": "default_ipl_loader"}},
            {"id": "g5-stub-default/stub", "family": "g5-stub-default", "config": {"builder": "g5_ipl_loader"}},
        ]})
        self.assertIn("NOT_APPLICABLE", state["status"])

    def test_malformed_pin_manifest_fails_closed(self):
        for manifest in ({}, {"roms": None}, {"roms": [1]}, [], "x", {"roms": [{}]}):
            with self.subTest(manifest=manifest):
                with self.assertRaises(ValueError):
                    self.pin_state(manifest)


class MainRefTests(unittest.TestCase):
    def plan(self, ref="refs/heads/main", event_sha=SHA, env_ref=None, env_sha=None,
             arguments=None, source_sha=SHA):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            summary = Path(directory) / "summary"
            env = {"SOURCE_SHA": source_sha, "GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "999",
                   "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary),
                   "GITHUB_REF": env_ref if env_ref is not None else ref,
                   "GITHUB_SHA": env_sha if env_sha is not None else event_sha}
            argv = ["nightly.py", "--kind", "bios", "plan"] + (arguments if arguments is not None else
                    ["--ref", ref, "--event-sha", event_sha])
            with patch.dict(os.environ, env), patch("nightly.verify_required_ci"), \
                    patch("nightly.find_baseline", return_value=None), patch("sys.argv", argv):
                nightly.main()
            return output.read_text()

    def test_main_ref_is_accepted_for_schedule_and_dispatch(self):
        self.assertIn(f"source_sha={SHA}", self.plan())

    def test_branch_and_tag_refs_are_refused(self):
        for ref in ("refs/heads/feature", "refs/tags/v1.0.0", "main"):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                self.plan(ref=ref)

    def test_event_sha_must_match_the_checkout(self):
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.plan(event_sha=OTHER)

    def test_moving_main_cannot_replace_the_event_sha(self):
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.plan(event_sha=SHA, source_sha=OTHER)

    def test_cli_values_cannot_disagree_with_the_environment(self):
        with self.assertRaisesRegex(ValueError, "disagrees with GITHUB_REF"):
            self.plan(ref="refs/heads/main", env_ref="refs/heads/feature")
        with self.assertRaisesRegex(ValueError, "disagrees with GITHUB_SHA"):
            self.plan(event_sha=SHA, env_sha=OTHER)

    def test_bios_plan_requires_explicit_ref_and_event_sha(self):
        with self.assertRaisesRegex(ValueError, "requires --ref and --event-sha"):
            self.plan(arguments=[])

    def test_fixture_plan_keeps_its_historical_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            env = {"SOURCE_SHA": SHA, "GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "999",
                   "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(Path(directory) / "summary"),
                   "GITHUB_REF": "refs/tags/v1", "GITHUB_SHA": OTHER}
            with patch.dict(os.environ, env), patch("nightly.find_baseline", return_value=None), \
                    patch("sys.argv", ["nightly.py", "plan"]):
                nightly.main()
            self.assertIn(f"source_sha={SHA}", output.read_text())

    def test_invalid_ci_response_writes_no_plan_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            env = {"SOURCE_SHA": SHA, "GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "999",
                   "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(Path(directory) / "summary"),
                   "GITHUB_REF": "refs/heads/main", "GITHUB_SHA": SHA}
            argv = ["nightly.py", "--kind", "bios", "plan", "--ref", "refs/heads/main",
                    "--event-sha", SHA]
            with patch.dict(os.environ, env), \
                    patch("nightly.verify_required_ci", side_effect=ValueError("invalid CI response")), \
                    patch("nightly.find_baseline", return_value=None), patch("sys.argv", argv):
                with self.assertRaises(ValueError):
                    nightly.main()
            self.assertFalse(output.exists())

    def test_workflow_pins_the_event_sha_and_the_planned_build_sha(self):
        text = (ROOT / ".github/workflows/nightly-bios.yml").read_text(encoding="utf-8")
        self.assertIn("ref: ${{ github.sha }}", text)
        self.assertIn('test "$(git rev-parse HEAD)" = "${{ github.sha }}"', text)
        self.assertIn('test "$(git rev-parse HEAD)" = "${{ needs.plan.outputs.source_sha }}"', text)
        self.assertIn('--ref "$GITHUB_REF" --event-sha "$GITHUB_SHA"', text)
        self.assertIn('--event-sha "$GITHUB_SHA"', text)


if __name__ == "__main__":
    unittest.main()
