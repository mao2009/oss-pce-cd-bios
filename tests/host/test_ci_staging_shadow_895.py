"""Host unit tests for the shadow-mode staging planner (Issue #895).

Static only: no cc65, no Geargrafx core, no private media, no network.
Every test must RUN (never SKIP): a skip is never reported as success.

Safety properties pinned here (all fail-closed):
- unknown / unclassified / deleted / renamed / empty input -> L3
- selector-adjacent, guard, ABI, provenance, pin, workflow paths -> L3
- docs-only stays L3 (fast path disabled without Owner approval)
- labels can only escalate (union/max); low labels are refused, recorded
- ci:L4 is additive-only, never a substitute for L3
- unknown ci:* labels force L3
- plan carries binding evidence (sha/base/fingerprint/pins/partial flag)
"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import ci_staging_shadow as SH  # noqa: E402


class ShadowAutoLevelTest(unittest.TestCase):
    def test_unknown_path_forces_l3(self):
        level, _ = SH.classify_auto(["unknown/path.xyz"])
        self.assertEqual(level, "L3")

    def test_empty_input_fail_closed_l3(self):
        p = SH.plan([], [], sha="abc", base="origin/main")
        self.assertEqual(p["effective_level"], "L3")
        self.assertTrue(p["partial"])
        self.assertEqual(p["full_required"], "L3")

    def test_delete_and_rename_markers_force_l3(self):
        self.assertEqual(SH.classify_auto(["old.txt\tnew.txt"])[0], "L3")
        self.assertEqual(SH.classify_auto(["a -> b"])[0], "L3")

    def test_safety_surface_forces_l3(self):
        for f in [
            ".github/workflows/ci.yml",
            "tools/test_staging_select.py",
            "tools/artifact_guard.py",
            "tools/setup.py",
            "tools/dependencies.json",
            "Makefile",
            "src/api_abi_table.s",
            "tools/provenance_check.py",
        ]:
            with self.subTest(path=f):
                self.assertEqual(SH.classify_auto([f])[0], "L3")

    def test_docs_only_stays_l3_fast_path_disabled(self):
        level, _ = SH.classify_auto(["docs/foo.md", "README.md"])
        self.assertEqual(level, "L3")

    def test_module_scoped_is_l1_floor(self):
        self.assertEqual(SH.classify_auto(["src/bios/cd_boot.s"])[0], "L1")

    def test_integration_scope_is_l2_floor(self):
        self.assertEqual(SH.classify_auto(["tests/integration/test_x.py"])[0], "L2")


class ShadowLabelContractTest(unittest.TestCase):
    def test_label_cannot_downgrade_auto(self):
        p = SH.plan(["tools/foo.py"], ["ci:L0"], sha="s", base="b")
        self.assertEqual(p["auto_level"], "L2")
        self.assertEqual(p["effective_level"], "L2")
        self.assertTrue(p["refusals"], "downgrade attempt must be recorded")

    def test_label_escalates(self):
        p = SH.plan(["src/x.s"], ["ci:L3"], sha="s", base="b")
        self.assertEqual(p["auto_level"], "L1")
        self.assertEqual(p["effective_level"], "L3")
        self.assertEqual(p["refusals"], [])

    def test_l4_is_additive_only(self):
        p = SH.plan(["src/x.s"], ["ci:L4"], sha="s", base="b")
        self.assertTrue(p["extended_additive"])
        self.assertEqual(p["effective_level"], "L1")
        p2 = SH.plan(["unknown/z"], ["ci:L4"], sha="s", base="b")
        self.assertEqual(p2["effective_level"], "L3")

    def test_unknown_ci_label_forces_l3(self):
        p = SH.plan(["src/x.s"], ["ci:turbo"], sha="s", base="b")
        self.assertEqual(p["effective_level"], "L3")
        self.assertIn("ci:turbo", p["unknown_labels"])

    def test_label_removal_never_below_auto(self):
        before = SH.plan(["tools/foo.py"], ["ci:L3"], sha="s", base="b")
        after = SH.plan(["tools/foo.py"], [], sha="s", base="b")
        self.assertEqual(before["auto_level"], "L2")
        self.assertEqual(after["effective_level"], "L2")


class ShadowEvidenceTest(unittest.TestCase):
    def test_evidence_binding_fields(self):
        p = SH.plan(["src/x.s"], ["ci:L2"], sha="deadbeef", base="origin/main")
        self.assertEqual(p["sha"], "deadbeef")
        self.assertEqual(p["base"], "origin/main")
        self.assertEqual(len(p["fingerprint"]), 32)
        self.assertEqual(p["pins"]["cc65"], "71746c829e77f74c2b601a7d16821170c2610df3")
        q = SH.plan(["src/x.s"], ["ci:L2"], sha="deadbeef", base="origin/main")
        r = SH.plan(["src/y.s"], ["ci:L2"], sha="deadbeef", base="origin/main")
        self.assertEqual(q["fingerprint"], p["fingerprint"])
        self.assertNotEqual(r["fingerprint"], p["fingerprint"])

    def test_planner_error_still_l3(self):
        p = SH.fail_closed_plan("boom", sha="s", base="b")
        self.assertEqual(p["effective_level"], "L3")
        self.assertTrue(p["planner_error"])

    def test_cli_json_roundtrip(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools/ci_staging_shadow.py"),
             "--labels", "ci:L0", "--sha", "abc", "--json"],
            input="src/x.s\n", capture_output=True, text=True,
            cwd=str(ROOT), timeout=60, check=False,
        )
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertEqual(out["effective_level"], "L1")
        self.assertTrue(out["refusals"])


if __name__ == "__main__":
    unittest.main()
