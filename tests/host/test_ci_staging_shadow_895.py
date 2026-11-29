"""Host unit tests for the shadow-mode staging planner (Issue #895, schema v2).

Static only: no cc65, no Geargrafx core, no private media, no network.
Every test must RUN (never SKIP): a skip is never reported as success.

Safety properties pinned here (all fail-closed):
- Auto level reuses the canonical map (first-match, fallback L3); map
  failure -> L3. Only A/M records receive the map verdict.
- D/R/T/unknown/missing/malformed records, lexical-unsafe paths, legacy
  path-only input (status unverified), oversized input -> L3.
- docs-only stays L3 (fast path disabled without Owner approval).
- labels can only escalate (union/max); low labels are refused, recorded.
- ci:L4 is additive-only, never a substitute for L3.
- unknown ci:* labels force L3.
- fingerprint preimage has typed field boundaries (B3): changed/labels,
  sha/base, newlines/tabs, statuses, schema/pins are all separated.
- plan carries binding evidence (sha/base/fingerprint/pins/partial flag).
"""

import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import ci_staging_shadow as SH  # noqa: E402


def M(path, orig=None):
    return {"status": "M", "path": path, "orig": orig}


def D(path):
    return {"status": "D", "path": path}


class CanonicalContractTest(unittest.TestCase):
    """B1: shadow auto classification must not undercut the canonical floor."""

    def test_canonical_l3_tools_paths(self):
        for f in ["tools/ci_sharding.py", "tools/contracts.py", "tools/build_rom.py"]:
            with self.subTest(path=f):
                self.assertEqual(SH.classify_auto([M(f)])[0], "L3")

    def test_canonical_l3_linker_and_spec(self):
        self.assertEqual(SH.classify_auto([M("src/x.cfg")])[0], "L3")
        self.assertEqual(SH.classify_auto([M("spec/foo.json")])[0], "L3")

    def test_canonical_l3_future_slots_and_unknown_src(self):
        self.assertEqual(SH.classify_auto([M("src/overrides/slot_99.s")])[0], "L3")
        self.assertEqual(SH.classify_auto([M("src/x.s")])[0], "L3")
        self.assertEqual(SH.classify_auto([M("tools/foo.py")])[0], "L3")

    def test_canonical_l3_guard_host_test(self):
        self.assertEqual(
            SH.classify_auto([M("tests/host/test_api_halt_classify.py")])[0], "L3"
        )

    def test_canonical_l1_exact_slot_maintained(self):
        level, reasons = SH.classify_auto([M("src/overrides/slot_1E.s")])
        self.assertEqual(level, "L1")
        self.assertTrue(any("dev-slot-1E" in r for r in reasons))

    def test_canonical_l2_exact_diag_maintained(self):
        level, _ = SH.classify_auto([M("tests/host/test_cdread.py")])
        self.assertEqual(level, "L2")

    def test_unclassified_falls_back_l3(self):
        self.assertEqual(SH.classify_auto([M("mystery/file.zzz")])[0], "L3")

    def test_mixed_changes_take_max(self):
        level, _ = SH.classify_auto([M("src/overrides/slot_1E.s"), M("tools/foo.py")])
        self.assertEqual(level, "L3")

    def test_map_load_failure_is_l3(self):
        level, reasons = SH.classify_auto([M("src/x.s")], map_path="/nonexistent.json")
        self.assertEqual(level, "L3")
        self.assertTrue(any("unreadable" in r for r in reasons))

    def test_map_l4_scope_enforced_as_l3_plan(self):
        level, _ = SH.classify_auto([M("whatever")])
        self.assertIn(level, ("L1", "L2", "L3"))  # never L4 from the planner


class StatusContractTest(unittest.TestCase):
    """B2: deletion/rename/status loss is fail-closed L3."""

    def test_modify_vs_delete_distinguished(self):
        self.assertEqual(SH.classify_auto([M("src/overrides/slot_1E.s")])[0], "L1")
        self.assertEqual(SH.classify_auto([D("src/overrides/slot_1E.s")])[0], "L3")

    def test_added_known_path_uses_map(self):
        self.assertEqual(
            SH.classify_auto([{"status": "A", "path": "src/overrides/slot_1E.s"}])[0],
            "L1",
        )

    def test_rename_typechange_unknown_are_l3(self):
        for rec in [
            {"status": "R", "path": "src/overrides/slot_1E.s", "orig": "src/old.s"},
            {"status": "T", "path": "src/overrides/slot_1E.s"},
            {"status": "unknown", "path": "src/overrides/slot_1E.s"},
        ]:
            with self.subTest(record=rec):
                self.assertEqual(SH.classify_auto([rec])[0], "L3")

    def test_rename_delete_add_pair_is_l3(self):
        recs = [D("src/old.s"), {"status": "A", "path": "src/overrides/slot_1E.s"}]
        self.assertEqual(SH.classify_auto(recs)[0], "L3")

    def test_legacy_path_only_is_unverified_l3(self):
        level, reasons = SH.classify_auto(["src/overrides/slot_1E.s"])
        self.assertEqual(level, "L3")
        self.assertTrue(any("unknown" in r for r in reasons))

    def test_malformed_records_are_l3(self):
        for bad in [
            {"status": "M"},  # missing path
            {"status": "M", "path": ""},  # empty path
            {"status": "M", "path": 123},  # non-string path
            {"status": "BOGUS", "path": "src/x.s"},  # unknown status
            42,  # non-record
            None,
        ]:
            with self.subTest(record=bad):
                self.assertEqual(SH.classify_auto([bad])[0], "L3")

    def test_lexically_unsafe_paths_are_l3(self):
        for p in ["/abs/path.s", "../escape.s", "a/../../b.s", "nul\0byte.s"]:
            with self.subTest(path=p):
                self.assertEqual(SH.classify_auto([M(p)])[0], "L3")

    def test_empty_input_is_l3(self):
        self.assertEqual(SH.classify_auto([])[0], "L3")

    def test_oversized_input_is_l3_not_truncated(self):
        big = [M(f"f{i}.s") for i in range(SH.MAX_RECORDS + 1)]
        level, reasons = SH.classify_auto(big)
        self.assertEqual(level, "L3")
        self.assertTrue(any("exceed cap" in r for r in reasons))


class LabelContractTest(unittest.TestCase):
    def test_label_cannot_downgrade_auto(self):
        p = SH.plan([M("tools/foo.py")], ["ci:L0"], sha="s", base="b")
        self.assertEqual(p["auto_level"], "L3")
        self.assertEqual(p["effective_level"], "L3")

    def test_label_escalates(self):
        p = SH.plan([M("src/overrides/slot_1E.s")], ["ci:L3"], sha="s", base="b")
        self.assertEqual(p["auto_level"], "L1")
        self.assertEqual(p["effective_level"], "L3")
        self.assertEqual(p["refusals"], [])

    def test_stateless_label_removal_falls_to_auto_floor(self):
        # Stateless planner: removal recomputes from auto only. Same-HEAD
        # escalation memory is a production-wiring concern tracked in #895,
        # not implemented here.
        before = SH.plan([M("tools/foo.py")], ["ci:L3"], sha="s", base="b")
        after = SH.plan([M("tools/foo.py")], [], sha="s", base="b")
        self.assertEqual(before["effective_level"], "L3")
        self.assertEqual(after["effective_level"], after["auto_level"])

    def test_l4_is_additive_only(self):
        p = SH.plan([M("src/overrides/slot_1E.s")], ["ci:L4"], sha="s", base="b")
        self.assertTrue(p["extended_additive"])
        self.assertEqual(p["effective_level"], "L1")
        p2 = SH.plan([M("mystery/z")], ["ci:L4"], sha="s", base="b")
        self.assertEqual(p2["effective_level"], "L3")

    def test_unknown_ci_label_forces_l3(self):
        p = SH.plan([M("src/overrides/slot_1E.s")], ["ci:turbo"], sha="s", base="b")
        self.assertEqual(p["effective_level"], "L3")
        self.assertIn("ci:turbo", p["unknown_labels"])

    def test_docs_only_stays_l3_fast_path_disabled(self):
        p = SH.plan([M("docs/foo.md"), M("README.md")], ["ci:L0"], sha="s", base="b")
        self.assertEqual(p["effective_level"], "L3")


class FingerprintContractTest(unittest.TestCase):
    """B3: typed field boundaries, determinism, advisory identity."""

    def test_field_boundary_collision_resolved(self):
        a = SH.plan(
            [{"status": "unknown", "path": "src/overrides/slot_1E.s"}],
            ["z"],
            sha="s",
            base="b",
        )
        b = SH.plan(
            [
                {"status": "unknown", "path": "src/overrides/slot_1E.s"},
                {"status": "unknown", "path": "z"},
            ],
            [],
            sha="s",
            base="b",
        )
        self.assertNotEqual(a["fingerprint"], b["fingerprint"])

    def test_newline_and_tab_inputs_separated(self):
        a = SH.plan([M("a\nb")], [], sha="s", base="b")
        b = SH.plan([M("a"), M("b")], [], sha="s", base="b")
        self.assertNotEqual(a["fingerprint"], b["fingerprint"])
        c = SH.plan([M("a\tb")], ["x\ty"], sha="s", base="b")
        d = SH.plan([M("a"), M("b")], ["x", "y"], sha="s", base="b")
        self.assertNotEqual(c["fingerprint"], d["fingerprint"])

    def test_status_difference_changes_identity(self):
        a = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b")
        b = SH.plan([D("src/overrides/slot_1E.s")], [], sha="s", base="b")
        self.assertNotEqual(a["fingerprint"], b["fingerprint"])

    def test_order_and_duplicates_deterministic(self):
        recs = [M("tools/foo.py"), M("src/overrides/slot_1E.s")]
        rev = list(reversed(recs))
        dup = recs + [M("src/overrides/slot_1E.s")]
        fp = lambda c: SH.plan(c, ["ci:L2", "ci:L2"], sha="s", base="b")["fingerprint"]
        self.assertEqual(fp(recs), fp(rev))
        self.assertEqual(fp(recs), fp(dup))

    def test_sha_base_schema_pins_bound(self):
        base_fp = SH.plan([M("src/x")], [], sha="s", base="b")["fingerprint"]
        self.assertNotEqual(
            base_fp, SH.plan([M("src/x")], [], sha="s2", base="b")["fingerprint"]
        )
        self.assertNotEqual(
            base_fp, SH.plan([M("src/x")], [], sha="s", base="b2")["fingerprint"]
        )
        # preimage shape is independently reconstructible (documents binding)
        preimage = {
            "schema": SH.SCHEMA,
            "sha": "s",
            "base": "b",
            "changed": [{"status": "M", "path": "src/x", "orig": None}],
            "labels": [],
            "pins": dict(SH.PINS),
        }
        blob = json.dumps(preimage, sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(base_fp, hashlib.sha256(blob).hexdigest()[:32])

    def test_advisory_identity_not_full_evidence(self):
        p = SH.plan([M("src/x")], [], sha="unresolved", base="b")
        self.assertTrue(p["partial"])
        self.assertEqual(p["full_required"], "L3")

    def test_planner_error_still_l3(self):
        p = SH.fail_closed_plan("boom", sha="s", base="b")
        self.assertEqual(p["effective_level"], "L3")
        self.assertTrue(p["planner_error"])


class CliContractTest(unittest.TestCase):
    def test_records_json_roundtrip(self):
        recs = json.dumps([M("src/overrides/slot_1E.s")])
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools/ci_staging_shadow.py"),
             "--records", "-", "--labels", "ci:L0", "--sha", "abc", "--json"],
            input=recs, capture_output=True, text=True,
            cwd=str(ROOT), timeout=60, check=False,
        )
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertEqual(out["auto_level"], "L1")
        self.assertEqual(out["effective_level"], "L1")
        self.assertTrue(out["refusals"])  # ci:L0 below auto L1

    def test_legacy_path_only_cli_is_l3(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools/ci_staging_shadow.py"),
             "--labels", "", "--sha", "abc", "--json"],
            input="src/overrides/slot_1E.s\n", capture_output=True, text=True,
            cwd=str(ROOT), timeout=60, check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)["effective_level"], "L3")

    def test_malformed_records_cli_fail_closed(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools/ci_staging_shadow.py"),
             "--records", "-", "--json"],
            input="{not json", capture_output=True, text=True,
            cwd=str(ROOT), timeout=60, check=False,
        )
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertEqual(out["effective_level"], "L3")
        self.assertTrue(out["planner_error"])


if __name__ == "__main__":
    unittest.main()
