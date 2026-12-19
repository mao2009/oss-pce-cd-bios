import shutil
"""Issue #871 (parent #865, KIND K-5): CLI canonical-loader connection regression.

Host-only. No emulator, no BIOS build, no ROM, no reference JSR, no
commercial media, and no ./rom/ content is read at any point. Only the
committed production selector (tools/test_staging_select.py) is imported;
synthetic repos and maps live in temp dirs only. Mutants are in-memory
objects never written back to the repository.

Source: F-857-3 (PR #857 reviews 6094124363/6094302428, MAJOR/BLOCKER).
Root cause: run_selector/main defaulted to ProvisionalJsonMapLoader, so an
explicit --map carrying the canonical Task-A envelope still routed through
the provisional loader; the canonical path was never exercised and the L3
fallback hid the misrouting.

What this file pins (taxonomy docs/review-finding-taxonomy-865.md section 2 K-5):

* (a) default CLI connects to the canonical loader (first-match semantics,
  canonical map identity, L1 for a classified synthetic change);
* (b) provisional loader is test-only and explicitly opted (callers pass
  loader= explicitly; the normal CLI never starts it by default);
* (c) loader mismatch surfaces as an error, never silent L3 success: a
  provisional envelope via the canonical default and a canonical envelope
  via the provisional loader both raise MapError and select explicit
  full L3 (map-missing-or-inconsistent), never an L1 misread;
* RED proof: an F-857-3 mutant (default swapped back to the provisional
  loader) breaks the default-engagement pin.

Out of scope (covered elsewhere, not duplicated here): selector fail-closed
completeness (test_869, K-3), alias spellings and slot levels (test_872,
K-6), map schema/reference integrity (test_test_staging_map.py), rule
shadowing (test_868, K-2), selector end-to-end behaviour
(test_test_staging_select.py). This file asserts on the production CLI
wiring only, via synthetic in-repo fixtures plus one light subprocess E2E
(no heavyweight real-map runs).
"""
import copy
import inspect
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "tools"))

import test_staging_select as SEL  # noqa: E402

FULL_L3_ARGV = [["make", entry["make"]] for entry in SEL.FULL_L3_SEQUENCE]


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=str(repo), capture_output=True,
                          text=True, timeout=120)
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr[-2000:]}")
    return proc.stdout


def synthetic_ledger():
    return {"slots": [{"id": n, "candidate_name": f"SYN_{n:02d}"}
                      for n in range(81)]}


MAKEFILE_TEXT = """dev-rom:
\t@echo dev-rom
test:
\t@echo test
check:
\t@echo check
"""


def synthetic_slots(dev_source="src/overrides/slot_3F.s"):
    slots = []
    for number in range(81):
        if number == 0x3F:
            slots.append({
                "slot": number, "dev_implemented": True,
                "dev_source": dev_source, "level": "L1",
                "tests": {"host": [], "integration_scripts": [],
                          "dev_targets": ["dev-rom"], "static_units": []},
                "reason": f"fixture DEV slot ${number:02X}"})
        else:
            slots.append({
                "slot": number, "dev_implemented": False,
                "dev_source": None, "level": "L3",
                "tests": {"host": [], "integration_scripts": [],
                          "dev_targets": ["test"], "static_units": []},
                "reason": f"fixture slot ${number:02X}"})
    return slots


def synthetic_canonical_doc():
    l1 = {"id": "fixture-slot-3F", "match_type": "exact",
          "match": "src/overrides/slot_3F.s", "level": "L1",
          "category": "dev-api-impl", "ci_class": "required-ci",
          "required_ci": True,
          "tests": {"host": [], "integration_scripts": [],
                    "dev_targets": ["dev-rom"], "static_units": []},
          "reason": "fixture DEV-implemented slot"}
    fallback = {"id": "fallback-unclassified", "match_type": "glob",
                "match": "**", "level": "L3",
                "category": "shared-code", "ci_class": "required-ci",
                "required_ci": True,
                "tests": {"host": [], "integration_scripts": [],
                          "dev_targets": ["test", "check"],
                          "static_units": []},
                "reason": "fixture catch-all"}
    return {"name": SEL.CANONICAL_MAP_NAME,
            "schema_version": SEL.CANONICAL_SCHEMA_VERSION,
            "base_commit": "9" * 40,
            "required_checks": sorted(SEL.REQUIRED_CI_CHECKS),
            "static_units_defined": ["make-check:contracts"],
            "entries": [l1, fallback],
            "fallback": copy.deepcopy(fallback),
            "api_slots": synthetic_slots()}


def synthetic_provisional_doc():
    return {"format": SEL.PROVISIONAL_FORMAT,
            "rules": [{"pattern": "src/overrides/*.s", "level": "L1",
                       "commands": [{"make": "dev-rom"}],
                       "reason": "k5 provisional fixture"}]}


def setup_synthetic_repo():
    """Synthetic repo with an in-repo canonical default map (light, tmp only).

    Returns (repo, baseline). The canonical default map is committed as
    tools/test_staging_map.json plus a committed provisional fixture at
    tools/provisional-fixture.json, so the only diff after baseline is the
    classified src change. Nothing touches ./rom or tracked paths.
    """
    repo = Path(tempfile.mkdtemp(prefix="k5-cli-loader-"))
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "k5-test")
    (repo / "src" / "overrides").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "overrides" / "slot_3F.s").write_text("initial\n")
    (repo / "spec").mkdir(parents=True, exist_ok=True)
    (repo / "tests" / "integration").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                repo / "tests" / "integration" / "ipl_loader_rom.s")
    (repo / "spec" / "api_slots.json").write_text(
        json.dumps(synthetic_ledger()))
    (repo / "Makefile").write_text(MAKEFILE_TEXT)
    (repo / "tools").mkdir(parents=True, exist_ok=True)
    (repo / "tools" / "test_staging_map.json").write_text(
        json.dumps(synthetic_canonical_doc()))
    (repo / "tools" / "provisional-fixture.json").write_text(
        json.dumps(synthetic_provisional_doc()))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "fixture baseline")
    baseline = git(repo, "rev-parse", "HEAD").strip()
    (repo / "src" / "overrides" / "slot_3F.s").write_text("changed\n")
    git(repo, "commit", "-qam", "change")
    return repo, baseline


def assert_canonical_l1(testcase, selection):
    testcase.assertEqual(selection.level, "L1")
    testcase.assertFalse(selection.fallback)
    testcase.assertEqual(selection.fallback_reason, "none")
    testcase.assertTrue(selection.partial)
    argv = [cmd["argv"] for cmd in selection.selected]
    testcase.assertIn(["make", "dev-rom"], argv)
    for cmd in selection.selected:
        testcase.assertEqual(cmd.get("env", {}).get(SEL.REQUIRE_CC65_ENV), "1")


def assert_full_l3(testcase, selection, reason_fragment):
    testcase.assertEqual(selection.level, "L3")
    testcase.assertTrue(selection.fallback)
    testcase.assertIn(reason_fragment, selection.fallback_reason)
    testcase.assertFalse(selection.partial)
    testcase.assertEqual(selection.unselected, [])
    testcase.assertEqual([cmd["argv"] for cmd in selection.selected],
                         FULL_L3_ARGV)


class K5DefaultEngagesCanonicalTest(unittest.TestCase):
    def test_default_without_loader_matches_explicit_canonical(self):
        repo, baseline = setup_synthetic_repo()
        defaulted, _ = SEL.run_selector(str(repo), baseline)
        explicit, _ = SEL.run_selector(
            str(repo), baseline,
            map_path="tools/test_staging_map.json",
            loader=SEL.CanonicalJsonMapLoader(repo=str(repo)))
        assert_canonical_l1(self, defaulted)
        assert_canonical_l1(self, explicit)
        self.assertEqual([c["argv"] for c in defaulted.selected],
                         [c["argv"] for c in explicit.selected])
        self.assertIn(SEL.CANONICAL_MAP_NAME,
                      defaulted.fingerprint["map_id"])
        self.assertNotEqual(defaulted.fingerprint["map_sha256"], "unknown")

    def test_default_loader_is_canonical_first_match(self):
        repo, baseline = setup_synthetic_repo()
        selection, _ = SEL.run_selector(str(repo), baseline)
        # Canonical semantics: first-match-wins, not provisional max.
        self.assertEqual(
            getattr(SEL.CanonicalJsonMapLoader, "match_mode"), "first-match")
        self.assertEqual(
            getattr(SEL.ProvisionalJsonMapLoader, "match_mode"), "max")
        assert_canonical_l1(self, selection)

    def test_default_provisional_map_is_rejected_not_misread(self):
        # Isolation: a provisional envelope via the normal CLI default is
        # inconsistent to the canonical loader -> explicit full L3.
        repo, baseline = setup_synthetic_repo()
        selection, _ = SEL.run_selector(
            str(repo), baseline, map_path="tools/provisional-fixture.json")
        assert_full_l3(self, selection, "map-missing-or-inconsistent")


class K5ProvisionalIsolatedTest(unittest.TestCase):
    def test_provisional_loader_rejects_canonical_tag(self):
        repo, baseline = setup_synthetic_repo()
        canonical_path = str(repo / "tools" / "test_staging_map.json")
        with self.assertRaises(SEL.MapError) as caught:
            SEL.ProvisionalJsonMapLoader().load(canonical_path)
        self.assertIn("canonical", str(caught.exception).lower())

    def test_canonical_loader_rejects_provisional_tag(self):
        repo, _ = setup_synthetic_repo()
        provisional_path = str(repo / "tools" / "provisional-fixture.json")
        with self.assertRaises(SEL.MapError) as caught:
            SEL.CanonicalJsonMapLoader().load(
                provisional_path, repo=str(repo))
        self.assertIn("provisional", str(caught.exception).lower())

    def test_explicit_provisional_on_canonical_selects_explicit_l3(self):
        # Mismatch never silently succeeds: explicit provisional loader on
        # a canonical document is an error -> explicit full L3.
        repo, baseline = setup_synthetic_repo()
        selection, _ = SEL.run_selector(
            str(repo), baseline, map_path="tools/test_staging_map.json",
            loader=SEL.ProvisionalJsonMapLoader())
        assert_full_l3(self, selection, "map-missing-or-inconsistent")

    def test_explicit_provisional_fixture_needs_explicit_loader(self):
        # The provisional fixture only succeeds with its explicit loader.
        repo, baseline = setup_synthetic_repo()
        provisional_path = str(repo / "tools" / "provisional-fixture.json")
        explicit, _ = SEL.run_selector(
            str(repo), baseline, map_path=provisional_path,
            loader=SEL.ProvisionalJsonMapLoader())
        self.assertEqual(explicit.level, "L1")
        self.assertFalse(explicit.fallback)


class K5MismatchNeverSilentTest(unittest.TestCase):
    def test_mismatch_is_explicit_l3_with_identity_unknown(self):
        repo, baseline = setup_synthetic_repo()
        selection, _ = SEL.run_selector(
            str(repo), baseline, map_path="tools/provisional-fixture.json")
        assert_full_l3(self, selection, "map-missing-or-inconsistent")
        # Fingerprint records the refusal, never a silent success identity.
        self.assertEqual(selection.fingerprint["level"], "L3")

    def test_canonical_success_carries_canonical_identity(self):
        repo, baseline = setup_synthetic_repo()
        selection, _ = SEL.run_selector(str(repo), baseline)
        assert_canonical_l1(self, selection)
        self.assertIn(SEL.CANONICAL_MAP_NAME,
                      selection.fingerprint["map_id"])
        self.assertEqual(selection.fingerprint["level"], "L1")


class K5WiringTest(unittest.TestCase):
    def test_run_selector_default_starts_canonical(self):
        source = inspect.getsource(SEL.run_selector)
        self.assertIn("CanonicalJsonMapLoader", source)
        # The normal path constructs the canonical loader when no explicit
        # loader is given; the provisional loader is never the default.
        self.assertIn("active_loader", source)
        self.assertIn("CanonicalJsonMapLoader(repo=repo)", source)
        self.assertNotIn("ProvisionalJsonMapLoader", source)

    def test_main_never_passes_provisional_loader(self):
        source = inspect.getsource(SEL.main)
        self.assertNotIn("ProvisionalJsonMapLoader", source)
        # main() delegates without a loader argument, so run_selector
        # takes its canonical default.
        self.assertIn("run_selector(", source)


class K5RedProofTest(unittest.TestCase):
    def test_f8573_provisional_default_mutant_breaks_canonical_pin(self):
        # RED: F-857-3 reintroduced -- default swapped to provisional.
        repo, baseline = setup_synthetic_repo()
        mutant, _ = SEL.run_selector(
            str(repo), baseline, map_path="tools/test_staging_map.json",
            loader=SEL.ProvisionalJsonMapLoader())
        with self.assertRaises(AssertionError):
            assert_canonical_l1(self, mutant)
        assert_full_l3(self, mutant, "map-missing-or-inconsistent")

    def test_f8573_mutant_misreads_provisional_as_success(self):
        # RED complement: the mutant reads the provisional fixture as L1
        # where the fixed default must fail closed to explicit L3.
        repo, baseline = setup_synthetic_repo()
        fixed, _ = SEL.run_selector(
            str(repo), baseline, map_path="tools/provisional-fixture.json")
        mutant, _ = SEL.run_selector(
            str(repo), baseline, map_path="tools/provisional-fixture.json",
            loader=SEL.ProvisionalJsonMapLoader())
        assert_full_l3(self, fixed, "map-missing-or-inconsistent")
        with self.assertRaises(AssertionError):
            assert_full_l3(self, mutant, "map-missing-or-inconsistent")
        self.assertEqual(mutant.level, "L1")


class K5SubprocessLightE2ETest(unittest.TestCase):
    def test_default_cli_subprocess_engages_canonical(self):
        # Light E2E: default invocation (no --map, no loader flag) against
        # the synthetic in-repo canonical map. No heavyweight real-map copy.
        repo, baseline = setup_synthetic_repo()
        cli = [sys.executable, str(ROOT / "tools" / "test_staging_select.py"),
               "--repo", str(repo), "--base", baseline, "--json"]
        proc = subprocess.run(cli, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["level"], "L1")
        self.assertFalse(payload["fallback"])
        argv = [cmd["argv"] for cmd in payload["selected"]]
        self.assertIn(["make", "dev-rom"], argv)
        self.assertIn(SEL.CANONICAL_MAP_NAME, payload["fingerprint"]["map_id"])

    def test_default_cli_with_provisional_map_fails_closed(self):
        # Light E2E mismatch: default CLI with a repo-relative provisional
        # map fails closed to explicit L3, never silent success.
        repo, baseline = setup_synthetic_repo()
        cli = [sys.executable, str(ROOT / "tools" / "test_staging_select.py"),
               "--repo", str(repo), "--base", baseline, "--json",
               "--map", "tools/provisional-fixture.json"]
        proc = subprocess.run(cli, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["level"], "L3")
        self.assertTrue(payload["fallback"])
        self.assertIn("map-missing-or-inconsistent",
                      payload["fallback_reason"])


if __name__ == "__main__":
    unittest.main()
