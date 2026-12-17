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


class BiosBaselineTests(unittest.TestCase):
    def find(self, metadata=None, state=..., pages=None):
        calls = []
        pages = pages if pages is not None else [{"artifacts": [{"id": 1, "expired": False,
                                                                 "workflow_run": {"id": 1}}]}]
        run = {"status": "completed", "conclusion": "success",
               "path": nightly.BIOS.workflow_path, "head_branch": "main", "head_sha": SHA}
        run.update(metadata or {})

        def fake(*args):
            calls.append(args)
            if "--paginate" in args:
                return json.dumps(pages)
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
                   "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}
            with patch.dict(os.environ, env), \
                    patch("nightly.find_baseline", return_value=bios_state()) as find, \
                    patch("sys.argv", ["nightly.py", "--kind", "bios", "plan"]):
                nightly.main()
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


if __name__ == "__main__":
    unittest.main()
