"""Lane H provenance leftovers (Refs #1025): T1/T2/T3 + promotion gate (host-only).

Covers the #1045 FOLLOW_UP items transferred to #1025:
- T1 non-git manifest refused as canonical evidence (diagnostics-only);
- T2 manifest.mode vs run_conditions.mode consistency in both gates;
- T3 closed input-path alphabet (absolute/traversal/out-of-scope refused);
plus per-bank SHA-256, per-variant refusal, multi-API map completeness,
real toolchain mapping, generalized commit/tree linkage, and the
machine-checkable multibank->normal DEV promotion gate (which never
promotes genuine ABI/release gates).

Explicit ValueError checks only (no assert gates), so everything here must
also pass under `python -O`.
"""
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_multibank_experimental import (  # noqa: E402
    PROFILE_ID,
    REQUIRED_MULTIBANK_INPUTS,
    _is_hex64,
    _validate_multibank_key,
    multibank_inputs,
    verify_multibank_manifest,
    verify_multibank_map,
)
from build_rom import overrides  # noqa: E402
from environment import DEPENDENCIES, requires_cc65  # noqa: E402
from multibank_link import manifest_bank_sha_fields, recorded_bank_sha_fields  # noqa: E402


def _trusted_manifest(output_dir: Path) -> dict:
    from build_multibank_experimental import run_profile
    run_profile(output_dir, "debug")
    return json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))


def _clean_for_positive(manifest: dict) -> dict:
    normalized = copy.deepcopy(manifest)
    normalized["working_tree_dirty"] = False
    return normalized


class ClosedAlphabetTests(unittest.TestCase):
    def test_required_keys_in_alphabet(self):
        for key in REQUIRED_MULTIBANK_INPUTS:
            with self.subTest(key=key):
                self.assertIsNotNone(_validate_multibank_key(key))

    def test_override_keys_in_alphabet(self):
        self.assertEqual(_validate_multibank_key("src/overrides/slot_1E.s"), "override")
        self.assertEqual(_validate_multibank_key("src/overrides/slot_3F.s"), "override")

    def test_legit_include_keys_pass(self):
        self.assertEqual(_validate_multibank_key("include:src/ex_bcdbin.s"), "include")
        self.assertEqual(_validate_multibank_key("include:src/overrides/extra.inc"), "include")

    def test_absolute_traversal_out_of_scope_refused(self):
        for bad in ("/etc/passwd", "C:\\Windows\\x", "../evil.s",
                    "src/../../evil.s", "include:/etc/passwd",
                    "include:/tmp/abs.s", "include:../evil.s",
                    "include:src/../../evil.s", "include:src\\evil.s",
                    "include:", "evil", "", "src/overrides/evil.s",
                    "src/overrides/slot_ZZ.s", "include:src//x.s"):
            with self.subTest(key=bad):
                self.assertIsNone(_validate_multibank_key(bad), msg=bad)

    def test_build_inputs_reject_out_of_scope_include(self):
        ov = {k: v for k, v in overrides().items() if k != 0x3F}
        with self.assertRaises(ValueError):
            multibank_inputs(ov, frozenset({Path("/etc/passwd")}))
        with self.assertRaises(ValueError):
            multibank_inputs(ov, frozenset({(ROOT / ".." / "evil.s").resolve()}))

    def test_no_assert_in_new_helpers(self):
        for path, names in (
            (ROOT / "tools" / "build_multibank_experimental.py",
             ("_validate_multibank_key", "_resolve_multibank_input",
              "verify_multibank_map", "multibank_inputs")),
            (ROOT / "tools" / "multibank_promotion_gate.py", ("assess_promotion",)),
            (ROOT / "tests" / "integration" / "geargrafx_multibank_3f.py",
             ("verify_bank_shas", "link_execution_evidence")),
        ):
            text = Path(path).read_text(encoding="utf-8")
            for name in names:
                with self.subTest(helper=name):
                    self.assertIn(f"def {name}(", text)
            for line in text.splitlines():
                code = line.split("#", 1)[0].strip()
                if code.startswith("assert "):
                    self.fail(f"{path.name} must not use assert: {line!r}")


class ManifestGateLaneHTests(unittest.TestCase):
    @requires_cc65
    def test_trusted_manifest_has_bank_shas_and_passes(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            self.assertTrue(_is_hex64(manifest["bank0_sha256"]))
            self.assertTrue(_is_hex64(manifest["bank1_sha256"]))
            self.assertEqual(manifest["mode"], manifest["run_conditions"]["mode"])
            self.assertEqual(verify_multibank_manifest(manifest), manifest)

    @requires_cc65
    def test_t1_non_git_refused(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            non_git = copy.deepcopy(manifest)
            non_git["source_root_is_git_repo"] = False
            non_git["source_sha"] = None
            non_git["source_tree"] = None
            non_git["working_tree_dirty"] = None
            with self.assertRaises(ValueError):
                verify_multibank_manifest(non_git)
            # Even hash-correct non-git content is refused.
            non_git2 = copy.deepcopy(manifest)
            non_git2["source_root_is_git_repo"] = None
            with self.assertRaises(ValueError):
                verify_multibank_manifest(non_git2)

    @requires_cc65
    def test_t2_mode_mismatch_refused(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            mismatched = copy.deepcopy(manifest)
            mismatched["run_conditions"]["mode"] = (
                "release" if manifest["mode"] == "debug" else "debug")
            with self.assertRaises(ValueError):
                verify_multibank_manifest(mismatched)

    @requires_cc65
    def test_t3_extra_absolute_traversal_key_refused(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            for bad_key in ("../evil.s", "/etc/passwd",
                            "include:/etc/passwd", "include:../evil.s",
                            "evil", "src/overrides/evil.s"):
                with self.subTest(key=bad_key):
                    forged = copy.deepcopy(manifest)
                    forged["multibank_inputs_sha256"][bad_key] = "ab" * 32
                    with self.assertRaises(ValueError):
                        verify_multibank_manifest(forged)

    @requires_cc65
    def test_per_variant_wellformed_still_refused(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            variant = copy.deepcopy(manifest)
            variant["variant_sources_sha256"] = {"body": "ab" * 32}
            with self.assertRaises(ValueError):
                verify_multibank_manifest(variant)
            malformed = copy.deepcopy(manifest)
            malformed["variant_sources_sha256"] = {"body": "not-hex"}
            with self.assertRaises(ValueError):
                verify_multibank_manifest(malformed)

    @requires_cc65
    def test_map_completeness_enforced(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            # On-disk map parses.
            map_dict = json.loads((ROOT / "spec" / "multibank_map.json").read_text())
            self.assertEqual(verify_multibank_map(map_dict), map_dict)
            # Mapped slot missing from overridden_slots is refused.
            missing = copy.deepcopy(manifest)
            missing["overridden_slots"] = [s for s in missing["overridden_slots"] if s != 0x3F]
            with self.assertRaises(ValueError):
                verify_multibank_manifest(missing)
            # Broken map shapes refused directly.
            bad = copy.deepcopy(map_dict)
            bad["slots"] = {}
            with self.assertRaises(ValueError):
                verify_multibank_map(bad)
            bad2 = copy.deepcopy(map_dict)
            bad2["slots"]["ZZ"] = {"bank": 1, "dispatcher": "bank0",
                                  "body": "bank1", "entry": "0xE0BD"}
            with self.assertRaises(ValueError):
                verify_multibank_map(bad2)

    @requires_cc65
    def test_laneH_survives_python_O(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            payload = Path(td) / "laneH.json"
            payload.write_text(json.dumps({"good": manifest}), encoding="utf-8")
            probe = Path(td) / "probe_laneH_O.py"
            probe.write_text(
                "import json, copy, sys; sys.path.insert(0, 'tools')\n"
                "from build_multibank_experimental import verify_multibank_manifest\n"
                "import pathlib\n"
                f"pair = json.loads(pathlib.Path({str(payload)!r}).read_text())\n"
                "good = pair['good']\n"
                "verify_multibank_manifest(good)\n"
                "bad = copy.deepcopy(good)\n"
                "bad['source_root_is_git_repo'] = False\n"
                "try:\n"
                "    verify_multibank_manifest(bad)\n"
                "except ValueError:\n"
                "    pass\n"
                "else:\n"
                "    raise SystemExit('T1 non-git accepted under -O')\n"
                "bad = copy.deepcopy(good)\n"
                "bad['run_conditions']['mode'] = 'release' if good['mode'] == 'debug' else 'debug'\n"
                "try:\n"
                "    verify_multibank_manifest(bad)\n"
                "except ValueError:\n"
                "    pass\n"
                "else:\n"
                "    raise SystemExit('T2 mismatch accepted under -O')\n"
                "bad = copy.deepcopy(good)\n"
                "bad['multibank_inputs_sha256']['include:/etc/passwd'] = 'ab' * 32\n"
                "try:\n"
                "    verify_multibank_manifest(bad)\n"
                "except ValueError:\n"
                "    pass\n"
                "else:\n"
                "    raise SystemExit('T3 absolute accepted under -O')\n",
                encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-O", str(probe)],
                cwd=str(ROOT), capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, msg=result.stderr[-2000:])


class HarnessLinkageLaneHTests(unittest.TestCase):
    @requires_cc65
    def test_t2_harness_mode_mismatch_refused(self):
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from unittest import mock as _mock
        from geargrafx_multibank_3f import collect_run_provenance, git_state
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            git = git_state()
            clean_git = {"commit": git["commit"], "tree": manifest["source_tree"], "clean": True}
            with _mock.patch("geargrafx_multibank_3f.git_state", return_value=clean_git):
                mismatched = copy.deepcopy(manifest)
                mismatched["run_conditions"]["mode"] = (
                    "release" if manifest["mode"] == "debug" else "debug")
                with self.assertRaises(ValueError):
                    collect_run_provenance(
                        mismatched, manifest["rom_sha256"], manifest["rom_sha256"],
                        "ab" * 32, manifest["mode"], ["prog"])

    @requires_cc65
    def test_t1_harness_non_git_refused(self):
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from unittest import mock as _mock
        from geargrafx_multibank_3f import collect_run_provenance, git_state
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            git = git_state()
            clean_git = {"commit": git["commit"], "tree": manifest["source_tree"], "clean": True}
            with _mock.patch("geargrafx_multibank_3f.git_state", return_value=clean_git):
                non_git = copy.deepcopy(manifest)
                non_git["source_root_is_git_repo"] = False
                with self.assertRaises(ValueError):
                    collect_run_provenance(
                        non_git, manifest["rom_sha256"], manifest["rom_sha256"],
                        "ab" * 32, manifest["mode"], ["prog"])

    @requires_cc65
    def test_per_bank_shas_match_and_mismatch_refused(self):
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from geargrafx_multibank_3f import verify_bank_shas, verify_input_rom, guest, ENTRY
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            raw = _trusted_manifest(out)
            manifest = _clean_for_positive(raw)
            trusted = (out / "dev-multibank-experimental-not-compatible.pce").read_bytes()
            self.assertEqual(
                hashlib.sha256(trusted[:8192]).hexdigest(), manifest["bank0_sha256"])
            self.assertEqual(
                hashlib.sha256(trusted[8192:16384]).hexdigest(), manifest["bank1_sha256"])
            self.assertEqual(
                hashlib.sha256(trusted[3 * 8192:4 * 8192]).hexdigest(),
                manifest["bank3_sha256"])
            verified = verify_bank_shas(trusted, trusted, manifest)
            self.assertEqual(set(verified), set(recorded_bank_sha_fields(manifest)))
            self.assertEqual(verified["bank0_sha256"], manifest["bank0_sha256"])
            self.assertEqual(verified["bank3_sha256"], manifest["bank3_sha256"])
            code_len = len(guest(0xE000, ENTRY, 0, 0)[0])
            info = verify_input_rom(trusted, trusted, code_len)
            self.assertIn("reset", info)
            swapped = bytearray(trusted)
            swapped[:8192], swapped[8192:16384] = swapped[8192:16384], swapped[:8192]
            with self.assertRaises(ValueError):
                verify_bank_shas(bytes(swapped), trusted, manifest)
            # bank3 is a real used bank (slot $45) in both profiles.
            swapped3 = bytearray(trusted)
            swapped3[8192:16384], swapped3[3 * 8192:4 * 8192] = (
                trusted[3 * 8192:4 * 8192], trusted[8192:16384])
            with self.assertRaises(ValueError):
                verify_bank_shas(bytes(swapped3), trusted, manifest)


def _synthetic_manifest() -> dict:
    """Self-consistent manifest that passes verify_multibank_manifest without cc65."""
    try:
        from build_multibank_experimental import load_multibank_map
        map_slots = set(load_multibank_map().get('slots', {}).keys())
    except Exception:
        map_slots = {0x3F}
    ov = {k: v for k, v in overrides().items() if k not in map_slots}
    tracked = multibank_inputs(ov, frozenset())
    m = {
        "profile": PROFILE_ID,
        "mode": "debug",
        "map_path": "spec/multibank_map.json",
        "status": "development-diagnostic-not-compatible-bios",
        "release_eligible": False,
        "abi": "UNVERIFIED",
        "cc65_revision": DEPENDENCIES["cc65"]["revision"],
        "variant_sources_sha256": None,
        "rom_sha256": "ab" * 32,
        "bank0_sha256": "cd" * 32,
        "bank1_sha256": "ef" * 32,
        "source_root_is_git_repo": True,
        "source_sha": "11" * 20,
        "source_tree": "22" * 20,
        "working_tree_dirty": False,
        "tool_versions": {
            "ca65": f"ca65 V2.19 fake {DEPENDENCIES['cc65']['revision'][:9]}",
            "ld65": f"ld65 V2.19 fake {DEPENDENCIES['cc65']['revision'][:9]}",
        },
        "run_conditions": {
            "mode": "debug",
            "profile": PROFILE_ID,
            "python": sys.version.split()[0],
            "platform": sys.platform,
        },
        "multibank_inputs_sha256": {
            k: hashlib.sha256(Path(p).read_bytes()).hexdigest()
            for k, p in sorted(tracked.items())
        },
        "overridden_slots": sorted(set(ov) | set(map_slots)),
    }
    try:
        from build_multibank_experimental import load_multibank_map
        for b in sorted(load_multibank_map().get('banks', {}).keys()):
            if b > 1:
                m[f'bank{b}_sha256'] = (f'{b:02x}' * 32)[:64]
    except Exception:
        pass
    return m


def _expected_case(a: int, x: int, y: int, sp: int) -> dict:
    lo = (a * x) & 0xFF
    hi = (a * x >> 8) & 0xFF
    exp_p = 0x04 | 0x08 | 0x01 | (0x80 if a & 0x80 else 0) | (0x02 if a == 0 else 0)
    return {
        "a": a, "x": x, "y": y, "sp": sp,
        "expected": {"a": lo, "x": hi},
        "observed": {"a": lo, "x": hi, "y": y, "sp": sp,
                       "s20fe": 0xA5, "p": exp_p},
        "variant_sha256": "34" * 32,
    }


def _canonical_runner_sha256() -> str:
    runner = ROOT / "tests" / "integration" / "geargrafx_multibank_3f.py"
    return hashlib.sha256(runner.read_bytes()).hexdigest()


def _synthetic_evidence(manifest: dict, probe_sha: str = "12" * 32,
                        runner_sha: str | None = None) -> dict:
    import sys as _sys2
    sys.path.insert(0, str(ROOT / "tools"))
    from multibank_promotion_gate import REQUIRED_EVIDENCE_CASES
    cases = [_expected_case(a, x, y, sp)
             for (a, x, y, sp) in sorted(REQUIRED_EVIDENCE_CASES)]
    runner_sha = _canonical_runner_sha256() if runner_sha is None else runner_sha
    bank_fields = recorded_bank_sha_fields(manifest)
    prov = {
        "git": {"commit": manifest["source_sha"],
                 "tree": manifest["source_tree"], "clean": True},
        "manifest_link": {
            "source_sha": manifest["source_sha"],
            "source_tree": manifest["source_tree"],
            "rom_sha256": manifest["rom_sha256"],
            **{field: manifest[field] for field in bank_fields},
            "commit_match": True, "tree_match": True,
        },
        "rom": {"trusted_sha256": manifest["rom_sha256"],
                 "supplied_sha256": manifest["rom_sha256"],
                 "supplied_is_trusted": True},
        "probe_sha256": probe_sha,
        "runner_sha256": runner_sha,
        "tools": {
            "pinned": {"cc65": manifest["cc65_revision"]},
            "actual": {"ca65": manifest["tool_versions"]["ca65"],
                        "ld65": manifest["tool_versions"]["ld65"],
                        "python": manifest["run_conditions"]["python"],
                        "platform": manifest["run_conditions"]["platform"]},
        },
        "run": {"mode": manifest["mode"],
                 "python": manifest["run_conditions"]["python"],
                 "platform": manifest["run_conditions"]["platform"],
                 "argv": ["prog"]},
    }
    return {
        "provenance": prov,
        "cases": cases,
        "failures": [],
        "bank_shas": {field: manifest[field] for field in bank_fields},
        "probe_sha256": probe_sha,
        "runner_sha256": runner_sha,
        "trusted_sha256": manifest["rom_sha256"],
        "supplied_sha256": manifest["rom_sha256"],
        "mode": manifest["mode"],
    }


def _canonical_map() -> dict:
    return json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))


class PromotionGateTests(unittest.TestCase):
    @requires_cc65
    def test_promotion_needs_evidence_and_never_clears_abi(self):
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tools"))
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from unittest import mock as _mock
        from multibank_promotion_gate import assess_promotion
        from geargrafx_multibank_3f import collect_run_provenance, git_state
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            map_dict = json.loads((ROOT / "spec" / "multibank_map.json").read_text())
            # No evidence: blocked, but ABI/release still guarded.
            verdict = assess_promotion(manifest, map_dict, None)
            self.assertFalse(verdict["ready"])
            self.assertTrue(verdict["abi_release_guarded"])
            self.assertEqual(verdict["readiness"], "BLOCKED")
            self.assertTrue(any("execution evidence" in b for b in verdict["blockers"]))
            # Fully bound evidence: real provenance + full required cases.
            git = git_state()
            clean_git = {"commit": git["commit"],
                         "tree": manifest["source_tree"], "clean": True}
            with _mock.patch("geargrafx_multibank_3f.git_state", return_value=clean_git):
                probe = "ab" * 32
                prov = collect_run_provenance(
                    manifest, manifest["rom_sha256"], manifest["rom_sha256"],
                    probe, manifest["mode"], ["prog"])
            from multibank_promotion_gate import REQUIRED_EVIDENCE_CASES
            cases = [_expected_case(a, x, y, sp)
                     for (a, x, y, sp) in sorted(REQUIRED_EVIDENCE_CASES)]
            evidence = {
                "provenance": prov,
                "cases": cases,
                "failures": [],
                "bank_shas": {field: manifest[field]
                              for field in recorded_bank_sha_fields(manifest)},
                "probe_sha256": probe,
                "runner_sha256": prov["runner_sha256"],
                "trusted_sha256": manifest["rom_sha256"],
                "supplied_sha256": manifest["rom_sha256"],
                "mode": manifest["mode"],
            }
            verdict = assess_promotion(manifest, map_dict, evidence)
            self.assertTrue(verdict["ready"], msg=verdict["blockers"])
            self.assertTrue(verdict["abi_release_guarded"])
            self.assertEqual(verdict["readiness"], "MATERIALS_COMPLETE")
            # Hollow evidence from W4-05 must stay blocked even with a good manifest.
            hollow = {
                "provenance": {"manifest_link": {"commit_match": True, "tree_match": True}},
                "cases": [{}],
            }
            hollow_verdict = assess_promotion(manifest, map_dict, hollow)
            self.assertFalse(hollow_verdict["ready"])
            # Genuine gates can never be cleared here.
            bad = copy.deepcopy(manifest)
            bad["release_eligible"] = True
            verdict = assess_promotion(bad, map_dict, evidence)
            self.assertFalse(verdict["ready"])
            bad = copy.deepcopy(manifest)
            bad["abi"] = "VERIFIED"
            verdict = assess_promotion(bad, map_dict, evidence)
            self.assertFalse(verdict["ready"])
            # Mode mismatch and non-git are promotion blockers.
            bad = copy.deepcopy(manifest)
            bad["run_conditions"]["mode"] = "release" if manifest["mode"] == "debug" else "debug"
            self.assertFalse(assess_promotion(bad, map_dict, evidence)["ready"])

    def test_synthetic_positive_is_materials_complete_only(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        self.assertEqual(verify_multibank_manifest(manifest), manifest)
        evidence = _synthetic_evidence(manifest)
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertTrue(verdict["ready"], msg=verdict["blockers"])
        self.assertTrue(verdict["abi_release_guarded"])
        self.assertEqual(verdict["readiness"], "MATERIALS_COMPLETE")
        self.assertNotEqual(verdict["readiness"], "VERIFIED")

    def test_hollow_evidence_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        hollow = {
            "provenance": {"manifest_link": {"commit_match": True, "tree_match": True}},
            "cases": [{}],
        }
        verdict = assess_promotion(manifest, _canonical_map(), hollow)
        self.assertFalse(verdict["ready"])
        self.assertEqual(verdict["readiness"], "BLOCKED")
        joined = "\n".join(verdict["blockers"])
        self.assertIn("failures info missing", joined)
        self.assertIn("missing required case", joined)
        self.assertIn("recomputed", joined)

    def test_empty_cases_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        evidence["cases"] = []
        self.assertFalse(assess_promotion(manifest, _canonical_map(), evidence)["ready"])

    def test_missing_required_case_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        evidence["cases"] = evidence["cases"][:-1]
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("missing required case" in b for b in verdict["blockers"]))

    def test_stale_commit_tree_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        evidence["provenance"]["git"]["commit"] = "99" * 20
        self.assertFalse(assess_promotion(manifest, _canonical_map(), evidence)["ready"])
        evidence = _synthetic_evidence(manifest)
        evidence["provenance"]["git"]["tree"] = "99" * 20
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("tree SHA mismatch" in b for b in verdict["blockers"]))

    def test_rom_hash_mismatch_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        evidence["provenance"]["rom"]["trusted_sha256"] = "99" * 32
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("ROM SHA-256 mismatch" in b for b in verdict["blockers"]))

    def test_mode_mismatch_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        evidence["provenance"]["run"]["mode"] = "release"
        self.assertFalse(assess_promotion(manifest, _canonical_map(), evidence)["ready"])
        evidence = _synthetic_evidence(manifest)
        evidence["mode"] = "release"
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("mode mismatch" in b for b in verdict["blockers"]))

    def test_toolchain_mismatch_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        evidence["provenance"]["tools"]["actual"]["ca65"] = "ca65 BOGUS"
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("pinned cc65" in b for b in verdict["blockers"]))

    def test_missing_failure_info_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        del evidence["failures"]
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("failures info missing" in b for b in verdict["blockers"]))
        evidence = _synthetic_evidence(manifest)
        evidence["failures"] = ["boom"]
        self.assertFalse(assess_promotion(manifest, _canonical_map(), evidence)["ready"])

    def test_canonical_map_substitution_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        substituted = copy.deepcopy(_canonical_map())
        substituted["slots"]["00"] = {"bank": 0, "dispatcher": "bank0",
                                         "body": "bank0", "entry": "0xE000"}
        verdict = assess_promotion(manifest, substituted, evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("canonical manifest-bound map" in b for b in verdict["blockers"]))

    def test_wrong_observed_result_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        evidence["cases"][0]["observed"]["a"] ^= 0xFF
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])

    def test_missing_observed_p_refused(self):
        # W5-01 RED: remove p from each otherwise-valid synthetic positive case -> BLOCKED.
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        base = _synthetic_evidence(manifest)
        for idx, case in enumerate(base["cases"]):
            with self.subTest(case_index=idx, case=(case["a"], case["x"], case["y"], case["sp"])):
                evidence = copy.deepcopy(base)
                del evidence["cases"][idx]["observed"]["p"]
                verdict = assess_promotion(manifest, _canonical_map(), evidence)
                self.assertFalse(verdict["ready"])
                self.assertEqual(verdict["readiness"], "BLOCKED")
                self.assertTrue(any("observed missing p" in b for b in verdict["blockers"]),
                                msg=verdict["blockers"])

    def test_observed_p_wrong_type_range_mismatch_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        # wrong type
        evidence = _synthetic_evidence(manifest)
        evidence["cases"][0]["observed"]["p"] = "0x84"
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("observed p not a byte" in b for b in verdict["blockers"]),
                        msg=verdict["blockers"])
        # out of range
        evidence = _synthetic_evidence(manifest)
        evidence["cases"][0]["observed"]["p"] = 256
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("observed p not a byte" in b for b in verdict["blockers"]),
                        msg=verdict["blockers"])
        # mismatch (wrong P mask bits)
        evidence = _synthetic_evidence(manifest)
        evidence["cases"][0]["observed"]["p"] ^= 0x80  # flip N bit, inside 0xCF mask
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("observed P" in b and "mismatch" in b for b in verdict["blockers"]),
                        msg=verdict["blockers"])

    def test_manifest_exact_bank_field_set_enforced(self):
        # #1165: the manifest's per-bank fields must equal the map's bank set
        # exactly -- an undeclared bank field is refused, not ignored.
        manifest = _synthetic_manifest()
        self.assertEqual(verify_multibank_manifest(manifest), manifest)
        extra = copy.deepcopy(manifest)
        # bank7 is a declared bank now (code+data logo unit), so use bank8 for
        # the undeclared-bank case.
        extra["bank8_sha256"] = "ab" * 32
        with self.assertRaises(ValueError):
            verify_multibank_manifest(extra)
        missing = copy.deepcopy(manifest)
        del missing["bank2_sha256"]
        with self.assertRaises(ValueError):
            verify_multibank_manifest(missing)

    def test_every_map_bank_bound_in_evidence(self):
        # #1165: bank2/bank3 are no longer optional in the evidence path.
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        fields = manifest_bank_sha_fields(_canonical_map())
        self.assertIn("bank3_sha256", fields)
        self.assertTrue(assess_promotion(manifest, _canonical_map(), evidence)["ready"])
        for field in fields:
            with self.subTest(field=field, where="bank_shas"):
                bad = copy.deepcopy(evidence)
                bad["bank_shas"][field] = "99" * 32
                verdict = assess_promotion(manifest, _canonical_map(), bad)
                self.assertFalse(verdict["ready"])
                self.assertTrue(any(field in b for b in verdict["blockers"]),
                                msg=verdict["blockers"])
            with self.subTest(field=field, where="manifest_link"):
                bad = copy.deepcopy(evidence)
                bad["provenance"]["manifest_link"][field] = "99" * 32
                verdict = assess_promotion(manifest, _canonical_map(), bad)
                self.assertFalse(verdict["ready"])
                self.assertTrue(any(field in b for b in verdict["blockers"]),
                                msg=verdict["blockers"])
            with self.subTest(field=field, where="missing"):
                bad = copy.deepcopy(evidence)
                del bad["bank_shas"][field]
                verdict = assess_promotion(manifest, _canonical_map(), bad)
                self.assertFalse(verdict["ready"])
                self.assertTrue(any(field in b for b in verdict["blockers"]),
                                msg=verdict["blockers"])

    def test_per_bank_probe_mismatch_refused(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        evidence = _synthetic_evidence(manifest)
        evidence["bank_shas"]["bank0_sha256"] = "99" * 32
        self.assertFalse(assess_promotion(manifest, _canonical_map(), evidence)["ready"])
        evidence = _synthetic_evidence(manifest)
        evidence["probe_sha256"] = "99" * 32
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("probe SHA-256 mismatch" in b for b in verdict["blockers"]))

    def test_missing_runner_evidence_refused(self):
        # W5-02: missing runner hash is fail-closed (distinct from probe).
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        # Missing from provenance
        evidence = _synthetic_evidence(manifest)
        del evidence["provenance"]["runner_sha256"]
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("runner SHA-256 missing" in b for b in verdict["blockers"]),
                        msg=verdict["blockers"])
        # Missing at top-level
        evidence = _synthetic_evidence(manifest)
        del evidence["runner_sha256"]
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("top-level runner SHA-256 missing" in b for b in verdict["blockers"]),
                        msg=verdict["blockers"])
        # Missing both
        evidence = _synthetic_evidence(manifest)
        del evidence["provenance"]["runner_sha256"]
        del evidence["runner_sha256"]
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("runner SHA-256 missing" in b for b in verdict["blockers"]),
                        msg=verdict["blockers"])

    def test_stale_runner_evidence_refused(self):
        # W5-02: stale/mismatched runner evidence is fail-closed and never
        # confused with probe hash.
        sys.path.insert(0, str(ROOT / "tools"))
        from multibank_promotion_gate import assess_promotion
        manifest = _synthetic_manifest()
        stale = "99" * 32
        # Stale in provenance (canonical runner differs)
        evidence = _synthetic_evidence(manifest)
        evidence["provenance"]["runner_sha256"] = stale
        evidence["runner_sha256"] = stale
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("stale or untrusted runner evidence" in b for b in verdict["blockers"]),
                        msg=verdict["blockers"])
        # Top-level vs provenance mismatch
        evidence = _synthetic_evidence(manifest)
        evidence["runner_sha256"] = stale
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("runner SHA-256 mismatch (top-level vs provenance)" in b
                            for b in verdict["blockers"]), msg=verdict["blockers"])
        # Ensure probe hash is not confused: changing runner hash must not
        # satisfy runner checks via probe hash.
        evidence = _synthetic_evidence(manifest)
        evidence["provenance"]["runner_sha256"] = evidence["provenance"]["probe_sha256"]
        evidence["runner_sha256"] = evidence["probe_sha256"]
        verdict = assess_promotion(manifest, _canonical_map(), evidence)
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("runner" in b.lower() for b in verdict["blockers"]),
                        msg=verdict["blockers"])

    def test_required_cases_match_harness(self):
        sys.path.insert(0, str(ROOT / "tools"))
        sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from multibank_promotion_gate import REQUIRED_EVIDENCE_CASES
        import geargrafx_multibank_3f as harness
        expected = {(a, x, harness.Y_PRESET, 0xFF) for (a, x) in harness.CASES}
        expected |= {(0x12, 0x34, 0x00, 0xFF),
                     (0x25, 0x5B, harness.Y_PRESET, 0x0D),
                     (0x25, 0x5B, harness.Y_PRESET, 0x80)}
        self.assertEqual(set(REQUIRED_EVIDENCE_CASES), expected)

    def test_promotion_gate_survives_python_O(self):
        payload_dir = tempfile.mkdtemp()
        try:
            manifest = _synthetic_manifest()
            good = _synthetic_evidence(manifest)
            hollow = {
                "provenance": {"manifest_link": {"commit_match": True, "tree_match": True}},
                "cases": [{}],
            }
            missing_p = copy.deepcopy(good)
            del missing_p["cases"][0]["observed"]["p"]
            stale_runner = copy.deepcopy(good)
            stale_runner["runner_sha256"] = "99" * 32
            stale_runner["provenance"]["runner_sha256"] = "99" * 32
            missing_runner = copy.deepcopy(good)
            del missing_runner["runner_sha256"]
            del missing_runner["provenance"]["runner_sha256"]
            payload = Path(payload_dir) / "promotion_gate.json"
            payload.write_text(json.dumps({"manifest": manifest, "good": good,
                                           "hollow": hollow,
                                           "missing_p": missing_p,
                                           "stale_runner": stale_runner,
                                           "missing_runner": missing_runner,
                                           "map": _canonical_map()}), encoding="utf-8")
            probe = Path(payload_dir) / "probe_promotion_O.py"
            probe.write_text(
                "import json, sys; sys.path.insert(0, 'tools')\n"
                "from multibank_promotion_gate import assess_promotion\n"
                "import pathlib\n"
                f"pair = json.loads(pathlib.Path({str(payload)!r}).read_text())\n"
                "good_verdict = assess_promotion(pair['manifest'], pair['map'], pair['good'])\n"
                "if not good_verdict['ready']:\n"
                "    raise SystemExit(f'good evidence refused under -O: {good_verdict[\"blockers\"]}')\n"
                "for name in ('hollow', 'missing_p', 'stale_runner', 'missing_runner'):\n"
                "    verdict = assess_promotion(pair['manifest'], pair['map'], pair[name])\n"
                "    if verdict['ready']:\n"
                "        raise SystemExit(f'{name} evidence accepted under -O')\n",
                encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-O", str(probe)],
                cwd=str(ROOT), capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, msg=result.stderr[-2000:])
        finally:
            import shutil
            shutil.rmtree(payload_dir, ignore_errors=True)

    def test_no_assert_in_promotion_gate(self):
        text = (ROOT / "tools" / "multibank_promotion_gate.py").read_text(encoding="utf-8")
        self.assertIn("def assess_promotion(", text)
        self.assertIn("def _check_cases(", text)
        for line in text.splitlines():
            code = line.split("#", 1)[0].strip()
            if code.startswith("assert "):
                self.fail(f"promotion gate must not use assert: {line!r}")

    def test_promotion_doc_pins_no_promotion(self):
        text = (ROOT / "docs" / "1020-multibank-promotion-conditions.md").read_text()
        for phrase in ("promotes nothing", "separate PR", "never",
                       "diagnostics-only", "run_conditions.mode", "Closed key alphabet",
                       "bank0_sha256", "verify_multibank_map"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
