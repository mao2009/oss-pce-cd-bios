"""Contract tests for the staging test-real-core split (Issue #1038, lane F).

The monolithic staging ``{"make": "test-real-core"}`` step expands into
one serial ``direct`` group plus the four Required-CI unittest shards
(``rc-0``..``rc-3``), re-aggregated fail-closed. Synthetic evidence
fixtures only (no emulator, no builds, no private media); every anomaly
below must RED the aggregator.

Lane scope (F+G): this module, ``tools/ci_staging_realcore.py``, and the
single-entry hook in ``tools/ci_staging_execute.py`` are the lane. No
DAG, vocabulary, workflow, or Makefile change lives here:
cross-command waves belong to #1041 (``agent/ci-staging-parallel``)
and resource classification to #1040 (``agent/ci-w2-r1-resourcefix``),
reused read-only, never duplicated. Required CI (``ci.yml``,
``ci_sharding.py``, ``Makefile``) never imports staging: the dependency
arrow is one-way, staging delegating to the pre-integrated Required
runners (``run-direct`` / ``run-shard``).
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools")]

import ci_sharding as shard  # noqa: E402
import ci_staging_realcore as rc  # noqa: E402

_SYNTHETIC_MANIFEST = {"rc-0": ["test_m_a"], "rc-1": ["test_m_b"],
                       "rc-2": ["test_m_c"], "rc-3": ["test_m_d"]}

_IDENTITY = {"sha": "abc123", "run_id": "run-1", "run_attempt": "1",
             "toolchain": {"cc65": "x", "geargrafx": "y"}}


def _ok_record(i, mod="test_m_a"):
    return {"id": "%s.Class.test_%02d" % (mod, i), "result": "ok",
            "reason": "", "duration_s": 0.1}


def _shard_evidence(shard_id, mod, n=3):
    planned = ["%s.Class.test_%02d" % (mod, i) for i in range(n)]
    return {
        "schema": 1, "manifest_version": 1, "sha": "abc123",
        "kind": "integration-unittest", "shard_id": shard_id,
        "run_id": "run-1", "run_attempt": "1",
        "toolchain": {"cc65": "x", "geargrafx": "y"},
        "gate_states": {}, "gate_states_end": {},
        "started": "2026-12-02T00:00:00Z",
        "planned_ids": list(planned),
        "executed": [_ok_record(i, mod) for i in range(n)],
        "failures": 0, "errors": 0, "duration_s": 1.0,
    }


def _direct_evidence():
    return {
        "schema": 1, "manifest_version": 1, "sha": "abc123",
        "kind": "integration-direct", "shard_id": "direct",
        "run_id": "run-1", "run_attempt": "1",
        "toolchain": {"cc65": "x", "geargrafx": "y"},
        "gate_states": {}, "started": "2026-12-02T00:00:00Z",
        "planned_units": list(shard.DIRECT_UNITS),
        "executed": [{"unit": u, "exit_code": 0, "duration_s": 0.1,
                      "note": ""} for u in shard.DIRECT_UNITS],
        "failures": 0, "errors": 0,
    }


def _green_set():
    evs = [_shard_evidence("rc-%d" % i, "test_m_%s" % c)
           for i, c in enumerate("abcd")]
    return [_direct_evidence()] + evs


def _live_by_module(evs):
    by_mod = {}
    for e in evs:
        if e.get("kind") != "integration-unittest":
            continue
        for i in e.get("planned_ids", []):
            by_mod.setdefault(i.split(".")[0], []).append(i)
    return {m: sorted(set(v)) for m, v in by_mod.items()}


class ExpansionTests(unittest.TestCase):
    def test_expands_only_test_real_core(self):
        groups = rc.expand_test_real_core({"make": "test-real-core"})
        self.assertEqual(groups["direct"]["group_id"], "direct")
        self.assertEqual([g["group_id"] for g in groups["shards"]],
                         ["rc-0", "rc-1", "rc-2", "rc-3"])
        with self.assertRaises(ValueError):
            rc.expand_test_real_core({"make": "test"})
        with self.assertRaises(ValueError):
            rc.expand_test_real_core({"make": "test-real-core",
                                      "extra": True})
        with self.assertRaises(ValueError):
            rc.expand_test_real_core("test-real-core")

    def test_shard_membership_is_the_required_manifest(self):
        groups = rc.expand_test_real_core({"make": "test-real-core"})
        for g in groups["shards"]:
            self.assertEqual(g["modules"],
                             list(shard.INTEGRATION_SHARDS[g["group_id"]]))

    def test_direct_group_covers_every_direct_unit_in_order(self):
        groups = rc.expand_test_real_core({"make": "test-real-core"})
        self.assertEqual(groups["direct"]["units"], list(shard.DIRECT_UNITS))

    def test_argv_delegates_to_the_required_runners(self):
        groups = rc.expand_test_real_core({"make": "test-real-core"},
                                          evidence_root="intermediate/staging-rc")
        for g in groups["shards"]:
            self.assertEqual(g["argv"][:4],
                             [sys.executable, "tools/ci_sharding.py",
                              "run-shard", "--shard"])
            self.assertEqual(g["argv"][4], g["group_id"])
            self.assertIn("--evidence-out", g["argv"])
        self.assertEqual(groups["direct"]["argv"][1:3],
                         ["tools/ci_sharding.py", "run-direct"])

    def test_evidence_paths_and_artifacts_are_isolated_and_staging_scoped(self):
        groups = rc.expand_test_real_core({"make": "test-real-core"})
        outs = ([groups["direct"]["evidence_out"]]
                + [g["evidence_out"] for g in groups["shards"]])
        self.assertEqual(len(set(outs)), len(outs))  # no shared artifact path
        names = ([groups["direct"]["artifact_name"]]
                 + [g["artifact_name"] for g in groups["shards"]])
        self.assertEqual(len(set(names)), len(names))
        for name in names:
            self.assertTrue(name.startswith(rc.STAGING_RC_ARTIFACT_PREFIX))
            self.assertNotIn("intermediate-shard-", name)  # Required prefix
        # No group writes the shared smoke-evidence path the serial recipe
        # owns; each writes only its own evidence file.
        for out in outs:
            self.assertFalse(out.endswith(shard.SMOKE_EVIDENCE_NAME))


class WavePlanTests(unittest.TestCase):
    def test_default_is_serial_direct_first(self):
        self.assertEqual(rc.plan_parallel_groups(),
                         [["direct"], ["rc-0"], ["rc-1"], ["rc-2"],
                          ["rc-3"]])

    def test_isolated_checkouts_share_one_shard_wave(self):
        self.assertEqual(rc.plan_parallel_groups(isolated_checkouts=True),
                         [["direct"], ["rc-0", "rc-1", "rc-2", "rc-3"]])

    def test_no_colocated_parallel_mode_exists(self):
        import inspect
        params = inspect.signature(rc.plan_parallel_groups).parameters
        self.assertNotIn("jobs", params)  # co-located --jobs is refused
        self.assertNotIn("parallel", params)


class EquivalenceTests(unittest.TestCase):
    def test_required_manifest_covers_live_tree(self):
        # Membership equivalence: the split plans exactly the live set --
        # an unclassified module fails here until it joins a shard in the
        # same PR that adds the test (same rule as Required CI).
        self.assertEqual(shard.check_manifest(), [])

    def test_expansion_union_is_the_live_universe(self):
        live = shard._live_ids_by_module()
        covered = sorted(i for mods in shard.INTEGRATION_SHARDS.values()
                         for m in mods for i in live.get(m, []))
        self.assertEqual(len(covered), sum(len(v) for v in live.values()))
        groups = rc.expand_test_real_core({"make": "test-real-core"})
        self.assertEqual(sorted(g["group_id"] for g in groups["shards"]),
                         sorted(shard.INTEGRATION_SHARDS))


class AggregateGreenTests(unittest.TestCase):
    def test_full_synthetic_split_is_green(self):
        evs = _green_set()
        self.assertEqual(rc.aggregate_realcore(
            evs, live_by_module=_live_by_module(evs),
            shards=dict(_SYNTHETIC_MANIFEST), identity=dict(_IDENTITY)), [])

    def test_identity_unbound_stays_green(self):
        evs = _green_set()
        self.assertEqual(rc.aggregate_realcore(
            evs, live_by_module=_live_by_module(evs),
            shards=dict(_SYNTHETIC_MANIFEST)), [])


class AggregateRedTests(unittest.TestCase):
    """Anomaly RED checks: each fault alone must RED the aggregator."""

    def _aggregate(self, evs):
        return rc.aggregate_realcore(
            evs, live_by_module=_live_by_module(_green_set()),
            shards=dict(_SYNTHETIC_MANIFEST), identity=dict(_IDENTITY))

    def test_missing_shard_is_red(self):
        evs = [e for e in _green_set() if e["shard_id"] != "rc-2"]
        problems = self._aggregate(evs)
        self.assertTrue(any("rc-2" in p for p in problems), problems)

    def test_missing_direct_group_is_red(self):
        evs = [e for e in _green_set() if e["shard_id"] != "direct"]
        problems = self._aggregate(evs)
        self.assertTrue(any("direct" in p for p in problems), problems)

    def test_empty_evidence_is_red(self):
        self.assertTrue(rc.aggregate_realcore([]))

    def test_failure_record_is_red(self):
        evs = _green_set()
        evs[1]["executed"][0] = dict(evs[1]["executed"][0], result="fail")
        evs[1]["failures"] = 1
        problems = self._aggregate(evs)
        self.assertTrue(any("fail" in p for p in problems), problems)

    def test_unlisted_skip_is_red(self):
        evs = _green_set()
        evs[2]["executed"][0] = dict(evs[2]["executed"][0],
                                    result="skipped", reason="mystery skip")
        problems = self._aggregate(evs)
        self.assertTrue(any("SKIP" in p for p in problems), problems)

    def test_tampered_plan_is_red(self):
        evs = _green_set()
        evs[3]["planned_ids"] = evs[3]["planned_ids"][:-1]
        evs[3]["executed"] = evs[3]["executed"][:-1]
        problems = self._aggregate(evs)
        self.assertTrue(any("planned" in p for p in problems), problems)

    def test_cross_shard_duplicate_is_red(self):
        evs = _green_set()
        evs[1]["executed"] = (evs[1]["executed"]
                              + [dict(evs[2]["executed"][0])])
        evs[1]["planned_ids"] = (evs[1]["planned_ids"]
                                 + [evs[2]["planned_ids"][0]])
        problems = self._aggregate(evs)
        self.assertTrue(any("multiple shards" in p or "planned" in p
                            for p in problems), problems)

    def test_failed_direct_unit_is_red(self):
        evs = _green_set()
        evs[0]["executed"][0] = dict(evs[0]["executed"][0], exit_code=1)
        evs[0]["failures"] = 1
        problems = self._aggregate(evs)
        self.assertTrue(any("direct" in p for p in problems), problems)

    def test_unknown_group_is_red(self):
        evs = _green_set() + [dict(_green_set()[1], shard_id="rc-9")]
        problems = self._aggregate(evs)
        self.assertTrue(any("rc-9" in p for p in problems), problems)


class ClassSkipUnionTests(unittest.TestCase):
    """R1 (PR #1047 review 6146597795, MEDIUM/MERGE_BLOCKER): the final
    live-union check must honor test IDs covered by an authorized
    whole-class SKIP, exactly like the per-shard missing check (and
    Required CI) does. Before the fix, a valid allowlisted ``setUpClass``
    SKIP passed per-shard but REDed the union gate."""

    _CLASS_MOD = "test_api_744_ipl_sel_boundary"
    _CLASS = ("test_api_744_ipl_sel_boundary."
              "BuilderRomBoundaryTest")
    _REASON = "needs make dev-rom output (synthetic staging check)"
    _MANIFEST = {"rc-0": ["test_m_a"], "rc-1": ["test_m_b"],
                 "rc-2": ["test_m_c"],
                 "rc-3": ["test_api_744_ipl_sel_boundary"]}
    _TRIPPED = {"dev_rom_present": False}
    _PRESENT = {"dev_rom_present": True}

    def _class_ids(self, n=3):
        return ["%s.BuilderRomBoundaryTest.test_%02d" % (self._CLASS_MOD, i)
                for i in range(n)]

    def _world(self, gate_start, gate_end=None, reason=None):
        reason = self._REASON if reason is None else reason
        evs = [_shard_evidence("rc-%d" % i, "test_m_%s" % c)
               for i, c in enumerate("abc")]
        planned = self._class_ids()
        rc3 = _shard_evidence("rc-3", self._CLASS_MOD)
        rc3["planned_ids"] = list(planned)
        rc3["executed"] = [{
            "id": "setUpClass (%s)" % self._CLASS,
            "result": "skipped", "reason": reason, "duration_s": 0.0}]
        rc3["gate_states"] = dict(gate_start)
        rc3["gate_states_end"] = dict(
            gate_end if gate_end is not None else gate_start)
        evs = [_direct_evidence()] + evs + [rc3]
        live = {}
        for mod in ("test_m_a", "test_m_b", "test_m_c"):
            live[mod] = ["%s.Class.test_%02d" % (mod, i) for i in range(3)]
        live[self._CLASS_MOD] = sorted(planned)
        return evs, live

    def _aggregate(self, evs, live):
        return rc.aggregate_realcore(
            evs, live_by_module=live, shards=dict(self._MANIFEST),
            identity=dict(_IDENTITY))

    def test_valid_class_skip_is_green(self):
        evs, live = self._world(dict(self._TRIPPED))
        self.assertEqual(self._aggregate(evs, live), [])

    def test_invalid_class_skip_stays_red(self):
        evs, live = self._world(dict(self._TRIPPED))
        rc0 = next(e for e in evs if e["shard_id"] == "rc-0")
        rc0["executed"] = ([r for r in rc0["executed"]
                              if r["id"] != rc0["planned_ids"][0]]
                             + [{"id": "setUpClass (test_m_a.Class)",
                                 "result": "skipped", "reason": "bogus",
                                 "duration_s": 0.0}])
        problems = self._aggregate(evs, live)
        self.assertTrue(any("unlisted class-level SKIP" in p
                            for p in problems), problems)

    def test_gate_state_mismatch_stays_red(self):
        # Gate not tripped (dev ROM present): the class rule does not apply.
        evs, live = self._world(dict(self._PRESENT))
        problems = self._aggregate(evs, live)
        self.assertTrue(any("unlisted class-level SKIP" in p
                            for p in problems), problems)

    def test_gate_changed_midrun_stays_red(self):
        evs, live = self._world(dict(self._TRIPPED),
                                gate_end=dict(self._PRESENT))
        problems = self._aggregate(evs, live)
        self.assertTrue(any("gate changed during run" in p
                            for p in problems), problems)

    def test_missing_id_disguised_as_skip_stays_red(self):
        # A dropped ID in a shard with NO class SKIP of its own must RED
        # both per-shard and the union gate, even beside a valid class
        # SKIP elsewhere.
        evs, live = self._world(dict(self._TRIPPED))
        rc0 = next(e for e in evs if e["shard_id"] == "rc-0")
        rc0["executed"] = [r for r in rc0["executed"]
                              if r["id"] != rc0["planned_ids"][0]]
        problems = self._aggregate(evs, live)
        self.assertTrue(any("expected ID missing from executed" in p
                            for p in problems), problems)
        self.assertTrue(any("executed in no shard" in p
                            for p in problems), problems)

    def test_duplicate_ids_stay_red(self):
        evs, live = self._world(dict(self._TRIPPED))
        rc1 = next(e for e in evs if e["shard_id"] == "rc-1")
        rc1["executed"] = rc1["executed"] + [dict(rc1["executed"][0])]
        problems = self._aggregate(evs, live)
        self.assertTrue(any("duplicate" in p for p in problems), problems)

    def test_missing_shard_stays_red(self):
        evs, live = self._world(dict(self._TRIPPED))
        evs = [e for e in evs if e["shard_id"] != "rc-2"]
        problems = self._aggregate(evs, live)
        self.assertTrue(any("rc-2" in p for p in problems), problems)


class TimingTests(unittest.TestCase):
    def test_serial_vs_split_arithmetic(self):
        result = rc.serial_vs_split({"rc-0": 100.0, "rc-1": 163.0,
                                     "rc-2": 150.0, "rc-3": 120.0},
                                    direct_s=60.0, overhead_s=5.0)
        self.assertAlmostEqual(result["serial_total_s"], 593.0)
        self.assertAlmostEqual(result["split_wall_s"], 228.0)
        self.assertAlmostEqual(result["saved_s"], 365.0)
        self.assertAlmostEqual(result["speedup"], round(593.0 / 228.0, 3))
        self.assertEqual(result["slowest_shard"], "rc-1")

    def test_split_never_exceeds_serial(self):
        result = rc.serial_vs_split({"rc-0": 10.0, "rc-1": 10.0})
        self.assertLessEqual(result["split_wall_s"], result["serial_total_s"])

    def test_bad_durations_raise(self):
        with self.assertRaises(ValueError):
            rc.serial_vs_split({})
        with self.assertRaises(ValueError):
            rc.serial_vs_split({"rc-0": -1.0})
        with self.assertRaises(ValueError):
            rc.serial_vs_split({"rc-0": float("nan")})

    def test_inf_durations_raise(self):
        # Non-finite walls would poison the additive arithmetic (inf serial
        # wall, nan savings); reject fail-closed instead (Refs #1038).
        with self.assertRaises(ValueError):
            rc.serial_vs_split({"rc-0": float("inf")})
        with self.assertRaises(ValueError):
            rc.serial_vs_split({"rc-0": 10.0}, direct_s=float("inf"))
        with self.assertRaises(ValueError):
            rc.serial_vs_split({"rc-0": 10.0}, overhead_s=float("-inf"))


class WiringContractTests(unittest.TestCase):
    """Lane G wiring contracts (supersede the lane-F non-interference guard).

    Lane F proved the split additive by asserting NO file outside
    ``tools/ci_staging_realcore.py`` names it. Lane G wires the executor
    hook, so that guard becomes a precise contract: Required CI stays
    staging-free (one-way reuse), the executor hook exists exactly once
    and routes ONLY the monolithic test-real-core entry, and the
handoff vocabulary is unchanged. Each contract below would fail on a
mere deletion of the guard (no hook) AND on an over-broad hook (scope
creep into other entries or Required files)."""

    def test_required_ci_stays_staging_free(self):
        # One-way reuse: staging delegates to the Required runners, but
        # Required CI never names staging (no reverse dependency, no
        # staging branch inside Required files).
        for rel in (".github/workflows/ci.yml",
                    "tools/ci_sharding.py", "Makefile"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("staging-rc", text, rel)
            self.assertNotIn("ci_staging_realcore", text, rel)

    def test_executor_hook_is_present_and_singular(self):
        # The hook lives in exactly one place: the executor imports the
        # splitter once and routes through _split_request at both run
        # paths (serial loop and parallel worker).
        import ci_staging_execute as exe
        self.assertTrue(hasattr(exe, "_split_request"))
        self.assertTrue(hasattr(exe, "_execute_split_entry"))
        text = (ROOT / "tools" / "ci_staging_execute.py").read_text(
            encoding="utf-8")
        self.assertIn("from ci_staging_realcore import (", text)
        self.assertEqual(text.count("if _split_request(command, argv):"), 1)
        self.assertEqual(
            text.count("if _split_request(selected[index], argv):"), 1)

    def test_only_test_real_core_routes_to_split(self):
        # Scope battery: exactly the monolithic entry splits; every other
        # entry -- including unresolvable ones (argv None is refused
        # loudly, never split) -- takes the regular subprocess path.
        import ci_staging_execute as exe
        argv = ["make", "test-real-core"]
        self.assertTrue(exe._split_request({"make": "test-real-core"},
                                            argv))
        self.assertTrue(exe._split_request({"argv": list(argv)}, argv))
        for command, other in [
                ({"make": "build"}, ["make", "build"]),
                ({"make": "test"}, ["make", "test"]),
                ({"make": "check"}, ["make", "check"]),
                ({"make": "test-real-core", "extra": True},
                 ["make", "test-real-core"]),
                ({"make": "test-real-core"}, None),
                ({"make": "no-such-target"}, None),
                ({"make": "dev-mul16s-sweep"},
                 ["make", "dev-mul16s-sweep"]),
                ({"unittest": "test_x.py"},
                 ["python3", "-m", "unittest", "discover", "-s",
                  "tests/host", "-p", "test_x.py", "-v"]),
                ({"script": "tests/integration/geargrafx_smoke.py"},
                 ["python3", "tests/integration/geargrafx_smoke.py"]),
                ("test-real-core", ["make", "test-real-core"]),
                (None, ["make", "build"]),
        ]:
            with self.subTest(command=command):
                self.assertFalse(exe._split_request(command, other))

    def test_split_entry_keeps_handoff_vocabulary(self):
        # Wiring changes WHERE the entry runs, never how it resolves or
        # what it covers: the handoff still sees the canonical argv and
        # L3 coverage still counts the entry.
        import ci_staging_execute as exe
        self.assertEqual(exe._resolve_argv({"make": "test-real-core"}),
                         ["make", "test-real-core"])
        self.assertIn("test-real-core",
                      exe._covered_make_targets([{"make": "build"},
                                                 {"make": "test-real-core"}]))

    def test_serial_execute_delegates_split_entry(self):
        # Behavioral: a plan holding the monolithic entry calls run_split
        # (not a serial `make test-real-core` subprocess) and records the
        # breakdown; a GREEN split exits 0 without spawning the monolith.
        import ci_staging_execute as exe
        plan = {"level": "L1",
                "commands": [{"make": "test-real-core"}]}
        fake = {"code": 0, "verdict": "GREEN", "problems": [],
                "setup_s": 0.1, "aggregation_s": 0.2, "wall_s": 1.5,
                "groups": {gid: {"build_s": 0.1, "run_s": 0.2,
                                   "run_code": 0, "evidence": "e"}
                            for gid in ("direct", "rc-0", "rc-1",
                                        "rc-2", "rc-3")}}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(rc, "run_split",
                                   return_value=dict(fake)) as split:
                with mock.patch("subprocess.run",
                                 side_effect=AssertionError(
                                     "monolith must not spawn")):
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=1)
            self.assertEqual(code, 0)
            split.assert_called_once()
            record = json.loads(r.read_text())["commands"][0]
            self.assertEqual(record["argv"], ["make", "test-real-core"])
            self.assertEqual(record["exit_code"], 0)
            self.assertIn("verdict=GREEN", record["note"])
            self.assertEqual(record["staging_split"]["verdict"], "GREEN")

    def test_parallel_execute_delegates_split_entry(self):
        # Same delegation on the parallel path (jobs=2), with the
        # universal-isolator wave intact (split entry alone in its wave).
        import ci_staging_execute as exe
        from ci_staging_dag import waves as dag_waves
        selected = [{"make": "test-real-core"}]
        self.assertEqual(dag_waves(selected), [[0]])
        plan = {"level": "L1", "commands": selected}
        fake = {"code": 0, "verdict": "GREEN", "problems": [],
                "setup_s": 0.1, "aggregation_s": 0.2, "wall_s": 1.5,
                "groups": {gid: {"build_s": 0.1, "run_s": 0.2,
                                   "run_code": 0, "evidence": "e"}
                            for gid in ("direct", "rc-0", "rc-1",
                                        "rc-2", "rc-3")}}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(rc, "run_split",
                                   return_value=dict(fake)):
                with mock.patch("subprocess.Popen",
                                 side_effect=AssertionError(
                                     "monolith must not spawn")):
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=2)
            self.assertEqual(code, 0)
            record = json.loads(r.read_text())["commands"][0]
            self.assertEqual(record["exit_code"], 0)
            self.assertEqual(record["staging_split"]["verdict"], "GREEN")

    def test_red_split_stops_serial_run(self):
        # Fail-closed preserved: a RED split stops the run exactly like a
        # nonzero exit, and later entries never run.
        import ci_staging_execute as exe
        plan = {"level": "L1", "commands": [{"make": "test-real-core"},
                                                {"make": "build"}]}
        fake = {"code": 1, "verdict": "RED",
                "problems": ["group rc-2: reports failures=1 errors=0"],
                "setup_s": 0.1, "aggregation_s": 0.2, "wall_s": 1.5,
                "groups": {}}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(rc, "run_split",
                                   return_value=dict(fake)):
                with mock.patch("subprocess.run",
                                 side_effect=AssertionError(
                                     "later entries must not run")):
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=1)
            self.assertNotEqual(code, 0)
            records = json.loads(r.read_text())["commands"]
            self.assertEqual(len(records), 1)
            self.assertNotEqual(records[0]["exit_code"], 0)
            self.assertIn("RED", records[0]["note"])

    def test_other_entries_still_use_subprocess(self):
        # No scope creep: a non-split entry still spawns its subprocess
        # and never touches run_split.
        import ci_staging_execute as exe
        plan = {"level": "L1", "commands": [{"make": "build"}]}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            r = Path(tmp) / "r.json"
            with mock.patch.object(rc, "run_split",
                                   side_effect=AssertionError(
                                       "non-split entry must not split")):
                with mock.patch("subprocess.run") as run:
                    run.side_effect = [mock.Mock(returncode=0, stdout="a",
                                                stderr="")]
                    code = exe.execute(str(p), str(r), require_cc65=False,
                                       jobs=1)
            self.assertEqual(code, 0)
            record = json.loads(r.read_text())["commands"][0]
            self.assertNotIn("staging_split", record)

class RuntimeWiringTests(unittest.TestCase):
    """Safety-proving tests for the WIRED path (lane G, Issue #1038).

    ``run_split`` end-to-end with stub runners in REAL same-commit git
    worktrees (created, verified, then removed by the wiring itself).
    Synthetic evidence only (no emulator; ``prepare=False`` skips builds
    except one test proving the default fixture path). Every anomaly --
    foreign run, stale sha, missing evidence, unbound identity -- must
    RED or refuse; isolation (distinct out-of-repo worktrees) is
    asserted from the runners' own recorded working directories."""

    # Stub runner: copies a spec evidence file to the group's own
    # evidence path and records its working directory in the sidecar.
    # argv: [python, -c, SCRIPT, spec_path, evidence_rel, sidecar_path]
    _COPY_SCRIPT = (
        "import json, os, sys\n"
        "spec, out, sidecar = sys.argv[1], sys.argv[2], sys.argv[3]\n"
        "os.makedirs(os.path.dirname(out) or '.', exist_ok=True)\n"
        "json.dump(json.load(open(spec)), open(out, 'w'), indent=2)\n"
        "open(sidecar, 'a').write(os.getcwd() + '\\n')\n")
    _SILENT_SCRIPT = (
        "import os, sys\n"
        "open(sys.argv[1], 'a').write(os.getcwd() + '\\n')\n")

    def _head(self):
        proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def _identity(self, sha=None, run_id="test-run-g", run_attempt="7"):
        pins = rc._pinned_tool_pins(str(ROOT))
        return {"sha": sha or self._head(), "run_id": run_id,
                "run_attempt": run_attempt, "toolchain": dict(pins)}

    def _specs(self, identity):
        """Spec evidence files (direct + 4 shards) under tmp; returns dir."""
        tmp = Path(tempfile.mkdtemp(prefix="laneG-specs-"))
        direct = {
            "schema": 1, "manifest_version": 1, "sha": identity["sha"],
            "kind": "integration-direct", "shard_id": "direct",
            "run_id": identity["run_id"],
            "run_attempt": identity["run_attempt"],
            "toolchain": dict(identity["toolchain"]),
            "gate_states": {}, "started": "2026-12-02T00:00:00Z",
            "planned_units": list(shard.DIRECT_UNITS),
            "executed": [{"unit": u, "exit_code": 0, "duration_s": 0.01,
                            "note": ""} for u in shard.DIRECT_UNITS],
            "failures": 0, "errors": 0,
        }
        (tmp / "direct.json").write_text(json.dumps(direct),
                                            encoding="utf-8")
        for i, mod in enumerate(("test_m_a", "test_m_b",
                                 "test_m_c", "test_m_d")):
            gid = "rc-%d" % i
            planned = ["%s.Class.test_%02d" % (mod, n) for n in range(2)]
            spec = {
                "schema": 1, "manifest_version": 1,
                "sha": identity["sha"], "kind": "integration-unittest",
                "shard_id": gid, "run_id": identity["run_id"],
                "run_attempt": identity["run_attempt"],
                "toolchain": dict(identity["toolchain"]),
                "gate_states": {}, "gate_states_end": {},
                "started": "2026-12-02T00:00:00Z",
                "planned_ids": list(planned),
                "executed": [{"id": pid, "result": "ok", "reason": "",
                               "duration_s": 0.01} for pid in planned],
                "failures": 0, "errors": 0, "duration_s": 0.5,
            }
            (tmp / ("%s.json" % gid)).write_text(json.dumps(spec),
                                                   encoding="utf-8")
        return tmp

    def _live(self):
        live = {}
        for mod in ("test_m_a", "test_m_b", "test_m_c", "test_m_d"):
            live[mod] = ["%s.Class.test_%02d" % (mod, n) for n in range(2)]
        return live

    def _groups(self, spec_dir, sidecar, silent=()):
        """Synthetic expansion shaped like expand_test_real_core output."""
        groups = {"direct": {
            "group_id": "direct",
            "artifact_name": "intermediate-staging-rc-direct",
            "evidence_out": "staging-ev-direct/evidence.json",
            "argv": [sys.executable, "-c", self._COPY_SCRIPT,
                       str(spec_dir / "direct.json"),
                       "staging-ev-direct/evidence.json", str(sidecar)]},
            "shards": []}
        for i in range(4):
            gid = "rc-%d" % i
            script = (self._SILENT_SCRIPT if gid in silent
                      else self._COPY_SCRIPT)
            argv = ([sys.executable, "-c", script]
                    + ([] if gid in silent else
                       [str(spec_dir / ("%s.json" % gid))]))
            argv += ["staging-ev-%s/evidence.json" % gid, str(sidecar)]
            groups["shards"].append({
                "group_id": gid,
                "artifact_name": "intermediate-staging-rc-%s" % gid,
                "evidence_out": "staging-ev-%s/evidence.json" % gid,
                "argv": argv})
        return groups

    def test_green_split_isolates_worktrees_and_binds_identity(self):
        identity = self._identity()
        spec_dir = self._specs(identity)
        with tempfile.TemporaryDirectory(prefix="laneG-top-") as top:
            sidecar = Path(top) / "cwd.log"
            groups = self._groups(spec_dir, sidecar)
            seen = {}
            real = rc.aggregate_realcore

            def spy(evidences, live_by_module=None, shards=None,
                    identity=None):
                seen["identity"] = identity
                return real(evidences, live_by_module=live_by_module,
                            shards=shards, identity=identity)

            with mock.patch.object(rc, "aggregate_realcore",
                                   side_effect=spy):
                result = rc.run_split(
                    repo_root=str(ROOT), checkout_root=top,
                    identity=identity, jobs=2, groups=groups,
                    prepare=False, live_by_module=self._live(),
                    shards=dict(_SYNTHETIC_MANIFEST))
            self.assertEqual(result["code"], 0, result["problems"])
            self.assertEqual(result["verdict"], "GREEN")
            # Identity was bound on the wired path (never None).
            self.assertEqual(seen.get("identity"), identity)
            # Five isolated out-of-repo worktrees, one runner each.
            cwds = sidecar.read_text(encoding="utf-8").split()
            self.assertEqual(len(cwds), 5)
            self.assertEqual(len(set(cwds)), 5)
            for cwd in cwds:
                self.assertTrue(cwd.startswith(top + os.sep), cwd)
                self.assertNotEqual(os.path.realpath(cwd),
                                    os.path.realpath(str(ROOT)))
                self.assertTrue(cwd.startswith(
                    os.path.join(top, "checkouts") + os.sep), cwd)
            # Worktrees removed afterwards; mirrored evidence kept.
            self.assertFalse(os.path.exists(os.path.join(top, "checkouts",
                                                          "direct")))
            for gid in ("direct", "rc-0", "rc-1", "rc-2", "rc-3"):
                rec = result["groups"][gid]
                self.assertTrue(os.path.isfile(rec["evidence"]), gid)
            self.assertEqual(result["checkout_root"], top)

    def test_foreign_run_id_is_red(self):
        identity = self._identity()
        spec_dir = self._specs(identity)
        foreign = json.loads((spec_dir / "rc-1.json").read_text())
        foreign["run_id"] = "another-run"
        (spec_dir / "rc-1.json").write_text(json.dumps(foreign))
        with tempfile.TemporaryDirectory(prefix="laneG-top-") as top:
            result = rc.run_split(
                repo_root=str(ROOT), checkout_root=top,
                identity=identity, jobs=2,
                groups=self._groups(spec_dir, Path(top) / "cwd.log"),
                prepare=False, live_by_module=self._live(),
                shards=dict(_SYNTHETIC_MANIFEST))
        self.assertEqual(result["verdict"], "RED")
        self.assertNotEqual(result["code"], 0)
        self.assertTrue(any("run_id" in p and "rc-1" in p
                            for p in result["problems"]),
                        result["problems"])

    def test_stale_sha_evidence_is_red(self):
        identity = self._identity()
        spec_dir = self._specs(identity)
        stale = json.loads((spec_dir / "rc-2.json").read_text())
        stale["sha"] = "0" * 40
        (spec_dir / "rc-2.json").write_text(json.dumps(stale))
        with tempfile.TemporaryDirectory(prefix="laneG-top-") as top:
            result = rc.run_split(
                repo_root=str(ROOT), checkout_root=top,
                identity=identity, jobs=2,
                groups=self._groups(spec_dir, Path(top) / "cwd.log"),
                prepare=False, live_by_module=self._live(),
                shards=dict(_SYNTHETIC_MANIFEST))
        self.assertEqual(result["verdict"], "RED")
        self.assertTrue(any("sha" in p and "rc-2" in p
                            for p in result["problems"]),
                        result["problems"])

    def test_missing_group_evidence_is_red(self):
        identity = self._identity()
        spec_dir = self._specs(identity)
        with tempfile.TemporaryDirectory(prefix="laneG-top-") as top:
            result = rc.run_split(
                repo_root=str(ROOT), checkout_root=top,
                identity=identity, jobs=2,
                groups=self._groups(spec_dir, Path(top) / "cwd.log",
                                    silent={"rc-3"}),
                prepare=False, live_by_module=self._live(),
                shards=dict(_SYNTHETIC_MANIFEST))
        self.assertEqual(result["verdict"], "RED")
        self.assertTrue(any("rc-3" in p
                            for p in result["problems"]),
                        result["problems"])

    def test_unbound_identity_is_refused_before_running(self):
        identity = self._identity()
        spec_dir = self._specs(identity)
        with tempfile.TemporaryDirectory(prefix="laneG-top-") as top:
            sidecar = Path(top) / "cwd.log"
            groups = self._groups(spec_dir, sidecar)
            for bad in (dict(identity, run_id=""),
                        dict(identity,
                             toolchain={"cc65": "UNKNOWN",
                                        "geargrafx": "UNKNOWN"})):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        rc.run_split(
                            repo_root=str(ROOT), checkout_root=top,
                            identity=bad, jobs=2, groups=groups,
                            prepare=False, live_by_module=self._live(),
                            shards=dict(_SYNTHETIC_MANIFEST))
            self.assertFalse(sidecar.exists(),
                             "refused binding must run no group")

    def test_nonexistent_sha_never_runs(self):
        identity = self._identity(sha="0" * 40)
        spec_dir = self._specs(self._identity())
        with tempfile.TemporaryDirectory(prefix="laneG-top-") as top:
            sidecar = Path(top) / "cwd.log"
            with self.assertRaises(ValueError):
                rc.run_split(
                    repo_root=str(ROOT), checkout_root=top,
                    identity=identity, jobs=2,
                    groups=self._groups(spec_dir, sidecar),
                    prepare=False, live_by_module=self._live(),
                    shards=dict(_SYNTHETIC_MANIFEST))
            self.assertFalse(sidecar.exists(),
                             "stale checkout must run no group")

    def test_checkout_root_inside_repo_is_refused(self):
        identity = self._identity()
        with self.assertRaises(ValueError):
            rc.run_split(repo_root=str(ROOT),
                         checkout_root=str(ROOT / "intermediate" / "x"),
                         identity=identity, groups=self._groups(
                             Path(tempfile.mkdtemp()), Path("/dev/null")),
                         prepare=False, live_by_module=self._live(),
                         shards=dict(_SYNTHETIC_MANIFEST))

    def test_default_prepare_path_is_green(self):
        # The real default path (per-worktree fixture builds through the
        # same `make build` recipe Required-CI workers run) with stub
        # runners: proves setup/build phases execute per isolated
        # checkout and still aggregate GREEN.
        identity = self._identity()
        spec_dir = self._specs(identity)
        with tempfile.TemporaryDirectory(prefix="laneG-top-") as top:
            result = rc.run_split(
                repo_root=str(ROOT), checkout_root=top,
                identity=identity, jobs=2,
                groups=self._groups(spec_dir, Path(top) / "cwd.log"),
                prepare=True, live_by_module=self._live(),
                shards=dict(_SYNTHETIC_MANIFEST))
        self.assertEqual(result["code"], 0, result["problems"])
        for gid in ("direct", "rc-0", "rc-1", "rc-2", "rc-3"):
            self.assertEqual(result["groups"][gid]["build_code"], 0, gid)

    def test_expand_cli_roundtrip(self):
        proc = subprocess.run(
            [sys.executable, "tools/ci_staging_realcore.py", "expand"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["waves"],
                         [["direct"], ["rc-0"], ["rc-1"], ["rc-2"],
                          ["rc-3"]])
        self.assertEqual(len(payload["groups"]["shards"]), 4)


if __name__ == "__main__":
    unittest.main()
