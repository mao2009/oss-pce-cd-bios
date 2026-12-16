"""Host tests for the append-only ROM pin generation history.

Covers the history contract in spec/rom_pin_history.json: a valid record per
generation, unknown concepts recorded as null with a reason, no duplicate or
conflicting records, exact pin-id coverage, and the rule that history is
evidence only -- it can never authorize or change a pin in spec/rom_pins.json.

The history validator is independent of tools/rom_pins.py; these tests import
both only to prove that the approval path is unchanged.
"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools")]

import rom_pin_history  # noqa: E402
import rom_pins  # noqa: E402


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_entry(rom_id, pin, key="a", lineage="62726951"):
    return {
        "id": rom_id,
        "config": {"builder": "fake", "key": key},
        "sha256": pin,
        "generation": {"origin_commit": lineage, "procedure": "fake builder"},
        "approval": {"reference": "test approval"},
    }


def manifest(*entries):
    return {"schema": "pce-rom-pins-v1", "roms": list(entries)}


def record(pin, **overrides):
    data = {
        "pin_sha256": pin,
        "initial_manifest_lineage": "62726951",
        "build_source_commit": "a" * 40,
        "generation_conditions": {
            "config": {"builder": "fake"},
            "procedure": "fake builder",
            "pinned_cc65": "b" * 40,
            "cc65_revision": "cc65 2.19",
            "working_tree_dirty": False,
        },
        "pin_registration_commit": "c" * 40,
        "owner_approval": {
            "target_head": "d" * 40,
            "comment_url": "https://github.com/mao2009/oss-pce-cd-bios/pull/1254",
            "approved_sha256": pin,
            "ruling_date": "2026-12-15",
        },
        "main_sync_commits": ["e" * 40],
        "actual_merge_target_head": "f" * 40,
        "integration_commit": "1" * 40,
        "unknown_reasons": {},
    }
    for key, value in overrides.items():
        data[key] = value
    return data


def history(*ids_records):
    return {"schema": rom_pin_history.SCHEMA,
            "roms": dict(ids_records)}


class RomPinHistoryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pce-rom-pin-history-")
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def assert_invalid(self, data, manifest_data=None):
        with self.assertRaises(rom_pin_history.PinHistoryError):
            rom_pin_history.validate_history(data, manifest_data)

    def test_canonical_history_is_valid_and_covers_the_manifest(self):
        loaded = rom_pin_history.load_history()
        canonical_manifest = json.loads(
            (ROOT / "spec" / "rom_pins.json").read_text(encoding="utf-8"))
        rom_pin_history.validate_history(loaded, canonical_manifest)
        self.assertEqual(set(loaded["roms"]), {e["id"] for e in canonical_manifest["roms"]})

    def test_valid_non_empty_history_for_a_canonical_pin_is_accepted(self):
        # The first legitimate append must not be blocked. Work on an in-memory
        # copy so the canonical sidecar stays unbackfilled.
        loaded = rom_pin_history.load_history()
        canonical_manifest = json.loads(
            (ROOT / "spec" / "rom_pins.json").read_text(encoding="utf-8"))
        rom_id = canonical_manifest["roms"][0]["id"]
        pin = canonical_manifest["roms"][0]["sha256"]
        data = {"schema": loaded["schema"],
                "roms": {key: list(value) for key, value in loaded["roms"].items()}}
        data["roms"][rom_id] = [record(pin)]
        rom_pin_history.validate_history(data, canonical_manifest)
        self.assertEqual(rom_pin_history.history_inconsistencies(data, canonical_manifest), [])

    def test_valid_record_is_accepted(self):
        pin = sha(b"A")
        data = history(("rom-a", [record(pin)]))
        rom_pin_history.validate_history(data, manifest(manifest_entry("rom-a", pin)))

    def test_second_generation_is_append_only(self):
        first, second = sha(b"A"), sha(b"B")
        data = history(("rom-a", [record(first), record(second)]))
        rom_pin_history.validate_history(data, manifest(manifest_entry("rom-a", second)))

    def test_superseded_generation_is_not_an_inconsistency(self):
        # A was approved in an earlier generation; B is current and in the manifest.
        first, second = sha(b"A"), sha(b"B")
        data = history(("rom-a", [record(first), record(second)]))
        manifest_data = manifest(manifest_entry("rom-a", second))
        rom_pin_history.validate_history(data, manifest_data)
        self.assertEqual(rom_pin_history.history_inconsistencies(data, manifest_data), [])

    def test_only_the_latest_generation_is_compared(self):
        first, second = sha(b"A"), sha(b"B")
        data = history(("rom-a", [record(first), record(second)]))
        findings = rom_pin_history.history_inconsistencies(
            data, manifest(manifest_entry("rom-a", first)))
        self.assertEqual([(f["id"], f["index"], f["field"]) for f in findings],
                         [("rom-a", 1, "pin_sha256")])

    def test_approval_without_recorded_history_is_not_an_inconsistency(self):
        # The manifest may be updated before the generation is registered.
        pin = sha(b"A")
        data = history(("rom-a", []))
        manifest_data = manifest(manifest_entry("rom-a", pin))
        rom_pin_history.validate_history(data, manifest_data)
        self.assertEqual(rom_pin_history.history_inconsistencies(data, manifest_data), [])

    def test_null_concept_with_reason_is_accepted(self):
        pin = sha(b"A")
        data = history(("rom-a", [record(
            pin, build_source_commit=None,
            unknown_reasons={"build_source_commit": "checkout was not recorded"})]))
        rom_pin_history.validate_history(data, manifest(manifest_entry("rom-a", pin)))

    def test_null_concept_without_reason_is_rejected(self):
        pin = sha(b"A")
        self.assert_invalid(history(("rom-a", [record(pin, build_source_commit=None)])),
                            manifest(manifest_entry("rom-a", pin)))

    def test_reason_for_a_recorded_value_is_rejected(self):
        pin = sha(b"A")
        self.assert_invalid(history(("rom-a", [record(
            pin, unknown_reasons={"build_source_commit": "contradicts the value"})])),
            manifest(manifest_entry("rom-a", pin)))

    def test_unknown_reason_key_is_rejected(self):
        pin = sha(b"A")
        self.assert_invalid(history(("rom-a", [record(
            pin, unknown_reasons={"not_a_concept": "no such concept"})])),
            manifest(manifest_entry("rom-a", pin)))

    def test_short_commit_is_rejected_not_expanded(self):
        pin = sha(b"A")
        self.assert_invalid(history(("rom-a", [record(pin, build_source_commit="abcd1234")])),
                            manifest(manifest_entry("rom-a", pin)))

    def test_sha256_with_trailing_newline_is_rejected(self):
        pin = sha(b"A")
        self.assert_invalid(history(("rom-a", [record(pin + "\n")])),
                            manifest(manifest_entry("rom-a", pin)))

    def test_commit_with_trailing_newline_is_rejected(self):
        pin = sha(b"A")
        self.assert_invalid(
            history(("rom-a", [record(pin, build_source_commit="a" * 40 + "\n")])),
            manifest(manifest_entry("rom-a", pin)))

    def test_history_schema_is_required(self):
        pin = sha(b"A")
        data = history(("rom-a", []))
        data["schema"] = "not-pce-rom-pin-history-v1"
        self.assert_invalid(data, manifest(manifest_entry("rom-a", pin)))

    def test_manifest_and_history_cover_all_18_pins(self):
        loaded = rom_pin_history.load_history()
        canonical_manifest = json.loads(
            (ROOT / "spec" / "rom_pins.json").read_text(encoding="utf-8"))
        rom_pin_history.validate_history(loaded, canonical_manifest)
        self.assertEqual(len(canonical_manifest["roms"]), 18)
        self.assertEqual(len(loaded["roms"]), 18)
        self.assertEqual(set(loaded["roms"]),
                         {entry["id"] for entry in canonical_manifest["roms"]})

    def test_duplicate_generation_is_rejected(self):
        pin = sha(b"A")
        self.assert_invalid(history(("rom-a", [record(pin), record(pin)])),
                            manifest(manifest_entry("rom-a", pin)))

    def test_conflicting_approved_sha_is_rejected(self):
        pin, other = sha(b"A"), sha(b"B")
        bad = record(pin)
        bad["owner_approval"]["approved_sha256"] = other
        self.assert_invalid(history(("rom-a", [bad])),
                            manifest(manifest_entry("rom-a", pin)))

    def test_history_pin_ids_must_match_the_manifest(self):
        pin = sha(b"A")
        self.assert_invalid(history(("rom-a", [])), manifest(manifest_entry("rom-a", pin),
                                                              manifest_entry("rom-b", pin)))
        self.assert_invalid(history(("rom-a", []), ("rom-b", [])),
                            manifest(manifest_entry("rom-a", pin)))

    def test_manifest_schema_is_required(self):
        pin = sha(b"A")
        wrong = manifest(manifest_entry("rom-a", pin))
        wrong["schema"] = "not-pce-rom-pins-v1"
        self.assert_invalid(history(("rom-a", [])), wrong)

    def test_impossible_calendar_date_is_rejected(self):
        pin = sha(b"A")
        bad = record(pin)
        bad["owner_approval"]["ruling_date"] = "2026-13-99"
        self.assert_invalid(history(("rom-a", [bad])),
                            manifest(manifest_entry("rom-a", pin)))

    def test_approval_url_needs_an_https_host(self):
        pin = sha(b"A")
        bad = record(pin)
        bad["owner_approval"]["comment_url"] = "https://"
        self.assert_invalid(history(("rom-a", [bad])),
                            manifest(manifest_entry("rom-a", pin)))

    def test_history_cannot_change_approval(self):
        approved, candidate = sha(b"A"), sha(b"B")
        manifest_path = self.dir / "rom_pins.json"
        manifest_path.write_text(json.dumps(manifest(manifest_entry("rom-a", approved))) + "\n",
                                 encoding="utf-8")
        before = manifest_path.read_bytes()
        data = history(("rom-a", [record(candidate)]))
        rom_pin_history.validate_history(data, manifest(manifest_entry("rom-a", approved)))
        findings = rom_pin_history.history_inconsistencies(
            data, manifest(manifest_entry("rom-a", approved)))
        self.assertTrue(any(f["field"] == "pin_sha256" for f in findings))

        # The approval path still uses the manifest value, never the history.
        self.assertEqual(rom_pins.approved_sha("rom-a", manifest_path), approved)
        results = rom_pins.check_manifest(
            rom_pins.load_manifest(manifest_path),
            builders={"fake": lambda config, directory: b"B"})
        self.assertEqual(results[0]["status"], rom_pins.STATUS_CHANGED)
        self.assertTrue(results[0]["needs_approval"])
        self.assertEqual(manifest_path.read_bytes(), before,
                         "history must never rewrite the pin manifest")

    def test_origin_commit_matches_the_pre_change_baseline(self):
        # Captured at 96754168 (origin/main before #1261): every entry carries
        # the opaque #1236 manifest-lineage token. It is never a build source.
        manifest = json.loads((ROOT / "spec" / "rom_pins.json").read_text(encoding="utf-8"))
        self.assertEqual({e["generation"]["origin_commit"] for e in manifest["roms"]},
                         {"62726951"})

    def test_origin_commit_is_never_rewritten(self):
        manifest_path = ROOT / "spec" / "rom_pins.json"
        before = manifest_path.read_bytes()
        canonical = json.loads(before.decode("utf-8"))
        originals = {e["id"]: e["generation"]["origin_commit"] for e in canonical["roms"]}
        rom_id = canonical["roms"][0]["id"]
        pin = canonical["roms"][0]["sha256"]
        roms = {entry["id"]: [] for entry in canonical["roms"]}
        roms[rom_id] = [record(pin, initial_manifest_lineage="00000000")]
        data = history(*roms.items())
        rom_pin_history.validate_history(data, canonical)
        findings = rom_pin_history.history_inconsistencies(data, canonical)
        self.assertTrue(any(f["field"] == "initial_manifest_lineage" for f in findings))
        self.assertEqual(manifest_path.read_bytes(), before)
        after = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual({e["id"]: e["generation"]["origin_commit"] for e in after["roms"]},
                         originals)
        self.assertFalse(hasattr(rom_pin_history, "update_pin"),
                         "the history tool has no pin-writing code path")

    def test_cli_reports_valid_history(self):
        self.assertEqual(rom_pin_history.main([]), 0)

    def test_cli_reports_invalid_history(self):
        path = self.dir / "history.json"
        path.write_text("{}\n", encoding="utf-8")
        self.assertEqual(rom_pin_history.main(["--history", str(path)]), 1)


if __name__ == "__main__":
    unittest.main()
