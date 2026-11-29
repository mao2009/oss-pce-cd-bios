"""Host unit tests for the shadow-mode staging planner (Issue #895, schema v3).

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
import os
import shutil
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
        p = SH.plan([M("src/x")], [], sha="s", base="b")
        base_fp = p["fingerprint"]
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
            "auto_level": p["auto_level"],
            "effective_level": p["effective_level"],
            "capped": False,
            "map_id": p["map_id"],
            "map_error": None,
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


def _mutated_map(tmp_path, mutate):
    """Write a mutated copy of the canonical map; return its path."""
    import copy
    data = copy.deepcopy(json.loads((ROOT / "tools/test_staging_map.json").read_text()))
    mutate(data)
    target = tmp_path / "map.json"
    target.write_text(json.dumps(data))
    return str(target)


class CanonicalValidationTest(unittest.TestCase):
    """R3-1: maps the canonical selector refuses are fail-closed L3."""

    def test_bad_schema_version_is_l3(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as P
            mp = _mutated_map(P(tmp), lambda m: m.update(schema_version=999))
            p = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b", map_path=mp)
            self.assertEqual(p["auto_level"], "L3")
            self.assertEqual(p["map_error"], "MapInvalid")
            self.assertTrue(p["map_id"].startswith("invalid:"))

    def test_missing_fallback_is_l3(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as P
            mp = _mutated_map(P(tmp), lambda m: m.pop("fallback", None))
            p = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b", map_path=mp)
            self.assertEqual(p["auto_level"], "L3")
            self.assertEqual(p["map_error"], "MapInvalid")

    def test_entries_only_map_is_l3(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as P
            data = json.loads((ROOT / "tools/test_staging_map.json").read_text())
            target = P(tmp) / "map.json"
            target.write_text(json.dumps({"entries": data["entries"]}))
            p = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b",
                          map_path=str(target))
            self.assertEqual(p["auto_level"], "L3")
            self.assertEqual(p["map_error"], "MapInvalid")

    def test_bad_required_checks_is_l3(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as P
            mp = _mutated_map(P(tmp), lambda m: m.update(required_checks=["bogus"]))
            p = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b", map_path=mp)
            self.assertEqual(p["auto_level"], "L3")
            self.assertEqual(p["map_error"], "MapInvalid")

    def test_fallback_order_violation_is_l3(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as P
            def move_first(m):
                m["entries"] = [m["entries"][-1]] + m["entries"][:-1]
            mp = _mutated_map(P(tmp), move_first)
            p = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b", map_path=mp)
            self.assertEqual(p["auto_level"], "L3")
            self.assertEqual(p["map_error"], "MapInvalid")

    def test_missing_map_is_l3_with_missing_identity(self):
        p = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b",
                      map_path="/nonexistent-map.json")
        self.assertEqual(p["auto_level"], "L3")
        self.assertEqual(p["map_error"], "MapMissing")
        self.assertEqual(p["map_id"], "missing")

    def test_valid_map_l1_l2_maintained(self):
        self.assertEqual(SH.classify_auto([M("src/overrides/slot_1E.s")])[0], "L1")
        self.assertEqual(SH.classify_auto([M("tests/host/test_cdread.py")])[0], "L2")


class FingerprintIdentityTest(unittest.TestCase):
    """R3-2: different effective plans never share a fingerprint."""

    def test_single_vs_capped_dedup_distinguished(self):
        rec = M("src/overrides/slot_1E.s")
        a = SH.plan([rec], [], sha="s", base="b")
        b = SH.plan([rec] * (SH.MAX_RECORDS + 1), [], sha="s", base="b")
        self.assertEqual(a["effective_level"], "L1")
        self.assertEqual(b["effective_level"], "L3")
        self.assertTrue(b["capped"])
        self.assertNotEqual(a["fingerprint"], b["fingerprint"])

    def test_cap_boundaries(self):
        rec = M("src/overrides/slot_1E.s")
        at = SH.MAX_RECORDS
        below = SH.plan([rec] * (at - 1), [], sha="s", base="b")
        exact = SH.plan([rec] * at, [], sha="s", base="b")
        over = SH.plan([rec] * (at + 1), [], sha="s", base="b")
        self.assertFalse(below["capped"])
        self.assertFalse(exact["capped"])
        self.assertTrue(over["capped"])
        self.assertEqual(over["effective_level"], "L3")
        self.assertNotEqual(exact["fingerprint"], over["fingerprint"])
        self.assertEqual(below["fingerprint"], exact["fingerprint"])

    def test_valid_vs_missing_map_distinguished(self):
        rec = [M("src/overrides/slot_1E.s")]
        a = SH.plan(rec, [], sha="s", base="b")
        b = SH.plan(rec, [], sha="s", base="b", map_path="/nonexistent-map.json")
        self.assertEqual((a["effective_level"], b["effective_level"]), ("L1", "L3"))
        self.assertNotEqual(a["fingerprint"], b["fingerprint"])

    def test_different_valid_maps_distinguished(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as P
            def demote(m):
                for e in m["entries"]:
                    if e.get("id") == "dev-slot-1E":
                        e["level"] = "L2"
            mp = _mutated_map(P(tmp), demote)
            a = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b")
            b = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b", map_path=mp)
            self.assertEqual((a["auto_level"], b["auto_level"]), ("L1", "L2"))
            self.assertNotEqual(a["fingerprint"], b["fingerprint"])
            self.assertNotEqual(a["map_id"], b["map_id"])

    def test_missing_vs_invalid_map_distinguished(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as P
            mp = _mutated_map(P(tmp), lambda m: m.update(schema_version=999))
            a = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b",
                          map_path="/nonexistent-map.json")
            b = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b", map_path=mp)
            self.assertEqual((a["auto_level"], b["auto_level"]), ("L3", "L3"))
            self.assertNotEqual(a["fingerprint"], b["fingerprint"])

    def test_outcome_bound_in_preimage(self):
        a = SH.plan([M("src/overrides/slot_1E.s")], ["ci:L3"], sha="s", base="b")
        b = SH.plan([M("src/overrides/slot_1E.s")], [], sha="s", base="b")
        self.assertEqual((a["auto_level"], b["auto_level"]), ("L1", "L1"))
        self.assertNotEqual(a["effective_level"], b["effective_level"])
        self.assertNotEqual(a["fingerprint"], b["fingerprint"])


class SafeReadBoundaryTest(unittest.TestCase):
    """R4-1: no read happens before refusal; single safe snapshot."""

    def test_shadow_never_calls_read_api_directly(self):
        import ast
        tree = ast.parse((ROOT / "tools/ci_staging_shadow.py").read_text())
        calls = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                if isinstance(f, ast.Attribute):
                    calls.add(f.attr)
                elif isinstance(f, ast.Name):
                    calls.add(f.id)
        for banned in ("read_bytes", "read_text", "open"):
            self.assertNotIn(banned, calls)

    def test_forbidden_specs_zero_reads(self):
        import pathlib
        from unittest import mock
        for spec in ["rom/x.json", "../escape.json", "a/../b.json",
                      "nul\0byte.json", ""]:
            with self.subTest(spec=spec):
                with mock.patch.object(pathlib.Path, "read_bytes",
                                        side_effect=AssertionError("read")) as m:
                    p = SH.plan([M("src/overrides/slot_1E.s")], [],
                                sha="s", base="b", map_path=spec or "/")
                # empty spec becomes "/" (non-lexical) or is refused pre-read
                self.assertEqual(p["auto_level"], "L3")
                self.assertEqual(m.call_count, 0)

    def test_symlink_final_zero_content_reads(self):
        import pathlib
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            real = os.path.join(tmp, "real.json")
            link = os.path.join(tmp, "link.json")
            shutil.copy(str(ROOT / "tools/test_staging_map.json"), real)
            os.symlink(real, link)
            with mock.patch.object(pathlib.Path, "read_bytes",
                                    side_effect=AssertionError("read")) as m:
                p = SH.plan([M("src/overrides/slot_1E.s")], [],
                            sha="s", base="b", map_path=link)
            self.assertEqual(p["auto_level"], "L3")
            self.assertEqual(m.call_count, 0)

    def test_symlink_parent_zero_content_reads(self):
        import pathlib
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            realdir = os.path.join(tmp, "realdir")
            os.mkdir(realdir)
            shutil.copy(str(ROOT / "tools/test_staging_map.json"),
                        os.path.join(realdir, "map.json"))
            linkdir = os.path.join(tmp, "linkdir")
            os.symlink(realdir, linkdir)
            with mock.patch.object(pathlib.Path, "read_bytes",
                                    side_effect=AssertionError("read")) as m:
                p = SH.plan([M("src/overrides/slot_1E.s")], [],
                            sha="s", base="b",
                            map_path=os.path.join(linkdir, "map.json"))
            self.assertEqual(p["auto_level"], "L3")
            self.assertEqual(m.call_count, 0)

    def test_fifo_refused_without_read_or_hang(self):
        import pathlib
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            fifo = os.path.join(tmp, "map.json")
            os.mkfifo(fifo)
            with mock.patch.object(pathlib.Path, "read_bytes",
                                    side_effect=AssertionError("read")) as m:
                p = SH.plan([M("src/overrides/slot_1E.s")], [],
                            sha="s", base="b", map_path=fifo)
            self.assertEqual(p["auto_level"], "L3")
            self.assertEqual(m.call_count, 0)

    def test_single_safe_read_shared_bytes(self):
        import tempfile
        from unittest import mock
        import test_staging_select as SEL
        raw = (ROOT / "tools/test_staging_map.json").read_bytes()
        seen = {}
        orig_read = SEL._read_bytes_strict
        orig_load = SEL.CanonicalJsonMapLoader.load_bytes

        def spy_read(spec, repo=None):
            seen.setdefault("specs", []).append(str(spec))
            return orig_read(spec, repo)

        def spy_load(self, b, source="<bytes>", repo=None):
            seen["validated"] = b
            return orig_load(self, b, source=source, repo=repo)

        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "map.json")
            shutil.copy(str(ROOT / "tools/test_staging_map.json"), target)
            with mock.patch.object(SEL, "_read_bytes_strict", spy_read), \
                 mock.patch.object(SEL.CanonicalJsonMapLoader, "load_bytes", spy_load):
                p = SH.plan([M("src/overrides/slot_1E.s")], [],
                            sha="s", base="b", map_path=target)
        self.assertEqual(p["auto_level"], "L1")
        # exactly one safe read of the MAP spec (canonical ledger/Makefile
        # reads inside validation are pre-existing trusted-repo behavior)
        map_reads = [s for s in seen.get("specs", []) if s == target]
        self.assertEqual(len(map_reads), 1)
        import hashlib
        self.assertEqual(p["map_id"], "valid:" + hashlib.sha256(raw).hexdigest()[:16])
        # validated bytes hash equals the hashed identity
        self.assertEqual(hashlib.sha256(seen["validated"]).hexdigest()[:16],
                         p["map_id"].split(":", 1)[1])


class ZeroCommandEscalationTest(unittest.TestCase):
    """R4-2: zero-command L1/L2 entries escalate to L3 like select()."""

    def _emptied_1e_map(self, tmp):
        import copy
        data = copy.deepcopy(json.loads((ROOT / "tools/test_staging_map.json").read_text()))
        for e in data["entries"]:
            if e.get("id") == "dev-slot-1E":
                for k in ("host", "integration_scripts", "dev_targets", "static_units"):
                    e["tests"][k] = []
        target = os.path.join(tmp, "map.json")
        with open(target, "w") as fh:
            json.dump(data, fh)
        return target

    def test_zero_command_entry_escalates_l3(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            mp = self._emptied_1e_map(tmp)
            p = SH.plan([M("src/overrides/slot_1E.s")], [],
                          sha="s", base="b", map_path=mp)
            self.assertEqual(p["auto_level"], "L3")
            self.assertTrue(any("zero verification commands" in r for r in p["reasons"]))

    def test_sibling_entries_unaffected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            mp = self._emptied_1e_map(tmp)
            self.assertEqual(
                SH.plan([M("src/overrides/slot_21.s")], [],
                        sha="s", base="b", map_path=mp)["auto_level"], "L1")
            self.assertEqual(
                SH.plan([M("tests/host/test_cdread.py")], [],
                        sha="s", base="b", map_path=mp)["auto_level"], "L2")

    def test_zero_command_mixed_with_other_changes(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            mp = self._emptied_1e_map(tmp)
            p = SH.plan([M("src/overrides/slot_1E.s"),
                           M("tests/host/test_cdread.py")],
                          [], sha="s", base="b", map_path=mp)
            self.assertEqual(p["auto_level"], "L3")

    def test_real_map_l1_l2_maintained(self):
        self.assertEqual(SH.classify_auto([M("src/overrides/slot_1E.s")])[0], "L1")
        self.assertEqual(SH.classify_auto([M("tests/host/test_cdread.py")])[0], "L2")


def _run_cli(args, stdin_data=None):
    """Run the planner CLI in-process; return the parsed plan dict."""
    import io
    from unittest import mock
    from ci_staging_shadow import main as cli_main
    out = io.StringIO()
    old_in = sys.stdin
    if stdin_data is not None:
        sys.stdin = io.StringIO(stdin_data)
    try:
        with mock.patch("sys.stdout", out):
            rc = cli_main(args)
    finally:
        sys.stdin = old_in
    assert rc == 0
    return json.loads(out.getvalue())


class CliBoundaryTest(unittest.TestCase):
    """R5-1: both CLI file options use the canonical safe-read boundary.

    Counting (delegating) spies are used so the old bypass would actually
    read the file: a refused spec must show zero read calls AND L3, while
    an accepted file shows exactly one safe read of its own spec.
    """

    def _counted_cli(self, args, stdin_data=None):
        import pathlib
        from unittest import mock
        seen_text, seen_bytes = [], []
        orig_text, orig_bytes = pathlib.Path.read_text, pathlib.Path.read_bytes

        def text_spy(self, *a, **k):
            seen_text.append(str(self))
            return orig_text(self, *a, **k)

        def bytes_spy(self):
            seen_bytes.append(str(self))
            return orig_bytes(self)

        with mock.patch.object(pathlib.Path, "read_text", text_spy), \
             mock.patch.object(pathlib.Path, "read_bytes", bytes_spy):
            out = _run_cli(args, stdin_data)
        return out, seen_text, seen_bytes

    def _assert_refused(self, out, seen_text, seen_bytes, specs):
        for spec in specs:
            with self.subTest(spec=spec):
                self.assertEqual([c for c in seen_text if spec in c], [])
                self.assertEqual([c for c in seen_bytes if spec in c], [])
        self.assertEqual(out["effective_level"], "L3")
        self.assertTrue(out["planner_error"])

    def test_cli_forbidden_specs_zero_reads(self):
        for spec in ["rom/x.json", "../escape.json", "a/../b.json",
                     "nul\0byte.json"]:
            for opt in ("--records", "--files"):
                with self.subTest(opt=opt, spec=spec):
                    out, text, data = self._counted_cli([opt, spec, "--json"])
                    self._assert_refused(out, text, data, [spec])

    def test_cli_dotdot_existing_file_not_read(self):
        # A dotdot spec resolving to a REAL file: the old code read it.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sub = os.path.join(tmp, "sub")
            os.mkdir(sub)
            real = os.path.join(tmp, "evil.json")
            with open(real, "w") as fh:
                fh.write(json.dumps([M("src/overrides/slot_1E.s")]))
            spec = os.path.join(sub, "..", "evil.json")
            for opt in ("--records", "--files"):
                with self.subTest(opt=opt):
                    out, text, data = self._counted_cli([opt, spec, "--json"])
                    self._assert_refused(out, text, data, ["evil.json"])

    def test_cli_symlinks_zero_reads(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            real = os.path.join(tmp, "real.json")
            with open(real, "w") as fh:
                fh.write(json.dumps([M("src/overrides/slot_1E.s")]))
            link = os.path.join(tmp, "link.json")
            os.symlink(real, link)
            linkdir = os.path.join(tmp, "linkdir")
            os.symlink(tmp, linkdir)
            nested = os.path.join(linkdir, "real.json")
            for opt in ("--records", "--files"):
                with self.subTest(opt=opt, target="final"):
                    out, text, data = self._counted_cli([opt, link, "--json"])
                    self._assert_refused(out, text, data, [link])
                with self.subTest(opt=opt, target="parent"):
                    out, text, data = self._counted_cli([opt, nested, "--json"])
                    self._assert_refused(out, text, data, [linkdir])

    def test_cli_fifo_dir_missing_zero_reads_no_hang(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            fifo = os.path.join(tmp, "pipe.json")
            os.mkfifo(fifo)
            cases = [
                ["--records", fifo], ["--files", fifo],
                ["--records", tmp], ["--files", tmp],
                ["--records", os.path.join(tmp, "absent.json")],
                ["--files", os.path.join(tmp, "absent.json")],
            ]
            for args in cases:
                with self.subTest(args=args):
                    out, text, data = self._counted_cli(args + ["--json"])
                    self._assert_refused(out, text, data, [args[1]])

    def test_cli_valid_file_single_safe_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            rec_path = os.path.join(tmp, "in.json")
            with open(rec_path, "w") as fh:
                fh.write(json.dumps([M("src/overrides/slot_1E.s")]))
            list_path = os.path.join(tmp, "in.txt")
            with open(list_path, "w") as fh:
                fh.write("src/overrides/slot_1E.s\n")
            r, r_text, r_data = self._counted_cli(["--records", rec_path, "--json"])
            f, f_text, f_data = self._counted_cli(["--files", list_path, "--json"])
            # no direct text reads at all; exactly one safe bytes read each
            self.assertEqual(r_text, [])
            self.assertEqual(f_text, [])
            self.assertEqual([c for c in r_data if c == rec_path].__len__(), 1)
            self.assertEqual([c for c in f_data if c == list_path].__len__(), 1)
            self.assertEqual(r["auto_level"], "L1")
            self.assertEqual(f["effective_level"], "L3")  # legacy path-only
            self.assertFalse(r["planner_error"])

    def test_cli_stdin_preserved(self):
        out = _run_cli(
            ["--records", "-", "--json"],
            stdin_data=json.dumps([M("src/overrides/slot_1E.s")]),
        )
        self.assertEqual(out["auto_level"], "L1")
        out2 = _run_cli(["--json"], stdin_data="src/overrides/slot_1E.s\n")
        self.assertEqual(out2["effective_level"], "L3")

    def test_cli_bad_json_and_encoding(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.json")
            with open(bad, "w") as fh:
                fh.write("{not json")
            out = _run_cli(["--records", bad, "--json"])
            self.assertEqual(out["effective_level"], "L3")
            self.assertTrue(out["planner_error"])
            latin = os.path.join(tmp, "latin.txt")
            with open(latin, "wb") as fh:
                fh.write("src/overrides/slot_1E.s\xff\n".encode("latin-1"))
            out2 = _run_cli(["--files", latin, "--json"])
            self.assertEqual(out2["effective_level"], "L3")
            self.assertTrue(out2["planner_error"])


if __name__ == "__main__":
    unittest.main()
