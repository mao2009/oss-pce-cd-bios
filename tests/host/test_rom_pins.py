"""Host tests for the shared ROM pin manifest and tools/rom_pins.py.

Covers the pin-management contract: an approved pin matches a fresh build,
one changed byte fails, a missing pin fails, a candidate alone never passes,
a pin reused by the wrong configuration fails, updates are refused without an
Owner approval reference, candidate generation leaves approved pins intact,
and a same-config rebuild is deterministic.

The builders are injected fakes here: these tests exercise pin bookkeeping,
not cc65. The real builds stay in the per-ROM pin tests.
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools")]

import rom_pins  # noqa: E402


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fake_builders(mapping):
    def build(config, directory):
        return mapping[config["key"]]

    return {"fake": build}


def entry(rom_id, pin, key, family=None):
    data = {
        "id": rom_id,
        "config": {"builder": "fake", "key": key},
        "sha256": pin,
        "generation": {"origin_commit": "test", "procedure": "fake builder"},
        "approval": {"reference": "test approval"},
    }
    if family:
        data["family"] = family
    return data


class RomPinsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pce-rom-pins-")
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def manifest(self, *entries):
        path = self.dir / "rom_pins.json"
        path.write_text(json.dumps({"schema": "pce-rom-pins-v1",
                                    "roms": list(entries)}) + "\n",
                        encoding="utf-8")
        return path

    def check(self, path, builders, ids=None, rebuilds=1):
        return rom_pins.check_manifest(rom_pins.load_manifest(path), ids,
                                       builders, rebuilds)

    def candidates(self, manifest, output, builders):
        return rom_pins.main(["--manifest", str(manifest), "candidates",
                              "--output", str(output)], builders)

    def test_approved_rom_matches(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        results = self.check(path, fake_builders({"a": b"A"}))
        self.assertEqual([r["status"] for r in results], [rom_pins.STATUS_MATCH])
        self.assertTrue(rom_pins.check_passed(results))

    def test_one_byte_change_fails(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        results = self.check(path, fake_builders({"a": b"B"}))
        self.assertEqual(results[0]["status"], rom_pins.STATUS_CHANGED)
        self.assertTrue(results[0]["needs_approval"])
        self.assertFalse(rom_pins.check_passed(results))

    def test_missing_pin_fails(self):
        path = self.manifest(entry("rom-a", None, "a"))
        results = self.check(path, fake_builders({"a": b"A"}))
        self.assertEqual(results[0]["status"], rom_pins.STATUS_MISSING)
        self.assertFalse(rom_pins.check_passed(results))

    def test_unapproved_candidate_only_fails_formal_check(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        before = path.read_text(encoding="utf-8")
        results = self.check(path, fake_builders({"a": b"B"}))
        self.assertFalse(rom_pins.check_passed(results))
        diff = rom_pins.pin_update_diff(results)
        self.assertIn("NEEDS_APPROVAL", diff)
        self.assertEqual(path.read_text(encoding="utf-8"), before,
                         "checking must never rewrite approved pins")

    def test_wrong_config_pin_reuse_fails(self):
        # rom-b reuses rom-a's approved pin although its build differs.
        path = self.manifest(entry("rom-a", sha(b"A"), "a"),
                             entry("rom-b", sha(b"A"), "b"))
        results = self.check(path, fake_builders({"a": b"A", "b": b"B"}))
        statuses = {r["id"]: r["status"] for r in results}
        self.assertEqual(statuses, {"rom-a": rom_pins.STATUS_MATCH,
                                    "rom-b": rom_pins.STATUS_CHANGED})
        self.assertFalse(rom_pins.check_passed(results))

    def test_update_without_owner_approval_is_refused(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        before = path.read_text(encoding="utf-8")
        with self.assertRaises(rom_pins.PinError):
            rom_pins.update_pin(path, "rom-a", sha(b"B"), "",
                                fake_builders({"a": b"B"}))
        with self.assertRaises(rom_pins.PinError):
            rom_pins.update_pin(path, "rom-a", sha(b"B"), "   ",
                                fake_builders({"a": b"B"}))
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_update_refuses_value_that_does_not_match_the_build(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        with self.assertRaises(rom_pins.PinError):
            rom_pins.update_pin(path, "rom-a", sha(b"B"), "round ruling 1.A",
                                fake_builders({"a": b"A"}))
        self.assertEqual(rom_pins.approved_sha("rom-a", path), sha(b"A"))

    def test_update_records_only_the_supplied_approved_value(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        rom_pins.update_pin(path, "rom-a", sha(b"B"), "  round ruling 1.A  ",
                            fake_builders({"a": b"B"}))
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["roms"][0]["sha256"], sha(b"B"))
        self.assertEqual(data["roms"][0]["approval"]["reference"], "round ruling 1.A")

    def test_manifest_without_approval_reference_is_rejected(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["roms"][0]["approval"]
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(rom_pins.PinError):
            rom_pins.load_manifest(path)

    def test_manifest_with_blank_approval_reference_is_rejected(self):
        for reference in ("", "   ", "\t\n"):
            with self.subTest(reference=reference):
                path = self.manifest(entry("rom-a", sha(b"A"), "a"))
                data = json.loads(path.read_text(encoding="utf-8"))
                data["roms"][0]["approval"]["reference"] = reference
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(rom_pins.PinError):
                    rom_pins.load_manifest(path)

    def test_candidate_generation_leaves_approved_pins_unchanged(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        before = path.read_text(encoding="utf-8")
        candidates = rom_pins.candidate_report(rom_pins.load_manifest(path),
                                               builders=fake_builders({"a": b"B"}))
        self.assertEqual(candidates[0]["candidate"], sha(b"B"))
        self.assertTrue(candidates[0]["needs_approval"])
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def assert_candidates_output_refused(self, manifest, output):
        before = manifest.read_bytes()
        code = self.candidates(manifest, output, fake_builders({"a": b"A"}))
        self.assertEqual(code, 1)
        self.assertEqual(manifest.read_bytes(), before,
                         "a refused --output must leave the approved manifest unchanged")

    def test_candidates_refuses_manifest_output_absolute(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        self.assert_candidates_output_refused(path, path)

    def test_candidates_refuses_manifest_output_relative(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        self.assert_candidates_output_refused(path, os.path.relpath(path, Path.cwd()))

    def test_candidates_refuses_manifest_output_through_symlink(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        link = self.dir / "manifest-link.json"
        link.symlink_to(path)
        self.assert_candidates_output_refused(path, link)

    def test_candidates_refuses_manifest_output_hardlink(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        link = self.dir / "manifest-hardlink.json"
        os.link(path, link)
        before = path.read_bytes()
        self.assert_candidates_output_refused(path, link)
        self.assertEqual(link.read_bytes(), before,
                         "the hardlink must still name the unchanged manifest")

    def test_candidates_refuses_manifest_output_with_unresolved_parent(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        output = self.dir / "missing" / ".." / "rom_pins.json"
        self.assertFalse(output.exists())
        self.assert_candidates_output_refused(path, output)

    def canonical_manifest(self):
        path = self.dir / "canonical" / "rom_pins.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({
            "schema": "pce-rom-pins-v1",
            "roms": [entry("canonical-rom", sha(b"C"), "c")]}) + "\n",
            encoding="utf-8")
        return path

    def assert_canonical_output_refused(self, make_output):
        # R4: selecting another manifest must not make the canonical manifest writable.
        selected = self.manifest(entry("rom-a", sha(b"A"), "a"))
        canonical = self.canonical_manifest()
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in (selected, canonical)}
        original = rom_pins.DEFAULT_MANIFEST
        rom_pins.DEFAULT_MANIFEST = canonical
        self.addCleanup(setattr, rom_pins, "DEFAULT_MANIFEST", original)
        output = make_output(canonical)
        code = self.candidates(selected, output, fake_builders({"a": b"A"}))
        self.assertEqual(code, 1)
        for path, digest in before.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest,
                             f"a refused --output must leave {path} unchanged")

    def test_candidates_refuses_canonical_manifest_output_absolute(self):
        self.assert_canonical_output_refused(lambda canonical: canonical)

    def test_candidates_refuses_canonical_manifest_output_relative(self):
        self.assert_canonical_output_refused(
            lambda canonical: os.path.relpath(canonical, Path.cwd()))

    def test_candidates_refuses_canonical_manifest_output_through_symlink(self):
        def make_output(canonical):
            link = self.dir / "canonical-link.json"
            link.symlink_to(canonical)
            return link
        self.assert_canonical_output_refused(make_output)

    def test_candidates_refuses_canonical_manifest_output_hardlink(self):
        def make_output(canonical):
            link = self.dir / "canonical-hardlink.json"
            os.link(canonical, link)
            return link
        self.assert_canonical_output_refused(make_output)

    def test_candidates_refuses_canonical_manifest_output_with_unresolved_parent(self):
        self.assert_canonical_output_refused(
            lambda canonical: canonical.parent / "missing" / ".." / "rom_pins.json")

    def test_candidates_writes_a_non_manifest_output(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        before = path.read_bytes()
        output = self.dir / "candidates.json"
        code = self.candidates(path, output, fake_builders({"a": b"A"}))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["roms"][0]
                         ["candidate"], sha(b"A"))
        self.assertEqual(path.read_bytes(), before)

    def test_same_config_rebuild_has_the_same_sha256(self):
        calls = {"n": 0}

        def build(config, directory):
            calls["n"] += 1
            return b"A"

        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        results = self.check(path, {"fake": build}, rebuilds=2)
        self.assertEqual(results[0]["status"], rom_pins.STATUS_MATCH)
        self.assertEqual(calls["n"], 2, "both rebuilds must actually run")

    def test_nondeterministic_rebuild_fails(self):
        calls = {"n": 0}

        def build(config, directory):
            calls["n"] += 1
            return b"A" if calls["n"] % 2 else b"B"

        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        results = self.check(path, {"fake": build}, rebuilds=2)
        self.assertEqual(results[0]["status"], rom_pins.STATUS_NONDETERMINISTIC)
        self.assertFalse(rom_pins.check_passed(results))

    def test_default_cli_mode_checks_and_never_writes(self):
        path = self.manifest(entry("rom-a", sha(b"A"), "a"))
        before = path.read_text(encoding="utf-8")
        code = rom_pins.main(["--manifest", str(path)], fake_builders({"a": b"B"}))
        self.assertEqual(code, 1)
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        self.assertEqual(rom_pins.main(["--manifest", str(path)],
                                       fake_builders({"a": b"A"})), 0)

    def test_manifest_has_one_source_per_rom(self):
        manifest = rom_pins.load_manifest()
        ids = [e["id"] for e in manifest["roms"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(rom_pins.family_pins("g5-stub-default")), 16)
        self.assertIn("default-ipl-loader", ids)
        self.assertIn("g5-expg-full", ids)
        for e in manifest["roms"]:
            self.assertEqual(len(e["sha256"]), 64, e["id"])
            self.assertTrue(e["approval"]["reference"], e["id"])
            self.assertTrue(e["generation"]["procedure"], e["id"])


if __name__ == "__main__":
    unittest.main()
