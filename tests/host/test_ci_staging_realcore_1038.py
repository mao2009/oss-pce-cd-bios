"""Contract tests for the staging test-real-core split (Issue #1038, lane F).

The monolithic staging ``{"make": "test-real-core"}`` step expands into
one serial ``direct`` group plus the four Required-CI unittest shards
(``rc-0``..``rc-3``), re-aggregated fail-closed. Synthetic evidence
fixtures and mocked execution only (no emulator, no builds, no private
media); every anomaly below must RED the aggregator.

Issue #1038 wires the approved executor deferral and advisory workflow
fan-out. Required workflows, shard membership/runners, DAG vocabulary,
and the Makefile remain read-only and are never duplicated here.
"""
import copy
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools")]

import ci_sharding as shard  # noqa: E402
import ci_staging_realcore as rc  # noqa: E402
from test_staging_select import FULL_L3_SEQUENCE  # noqa: E402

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


class DeferredPlanTests(unittest.TestCase):
    def test_deferred_marker_and_group_ids_are_exact(self):
        self.assertEqual(
            rc.DEFERRED_REALCORE_MARKER, "deferred-to-split")
        self.assertEqual(
            rc.deferred_plan_summary(),
            "deferred-to-split: test-real-core -> direct, rc-0, rc-1, rc-2, rc-3")
        self.assertEqual(rc.STAGING_SHARD_IDS,
                         ("rc-0", "rc-1", "rc-2", "rc-3"))

    def test_deferred_plan_preserves_the_monolithic_scope_union(self):
        groups = rc.expand_test_real_core({"make": "test-real-core"})
        split_ids = ["direct"] + [g["group_id"] for g in groups["shards"]]
        full_targets = [entry["make"] for entry in FULL_L3_SEQUENCE]
        deferred_targets = [target for target in full_targets
                            if target != rc.TEST_REAL_CORE_TARGET]
        # Replacing the one monolithic entry in place with exactly these
        # five groups leaves every other FULL_L3 target untouched.
        realcore_at = full_targets.index(rc.TEST_REAL_CORE_TARGET)
        expanded = (full_targets[:realcore_at] + split_ids
                    + full_targets[realcore_at + 1:])
        self.assertEqual(expanded[:realcore_at],
                         deferred_targets[:realcore_at])
        self.assertEqual(expanded[realcore_at:realcore_at + 5], split_ids)
        self.assertEqual(expanded[realcore_at + 5:],
                         deferred_targets[realcore_at:])
        self.assertEqual(split_ids,
                         ["direct"] + list(rc.STAGING_SHARD_IDS))
        # The real-core portion is also exactly the live unittest universe
        # plus the Required direct-unit manifest (no copied membership).
        live = shard._live_ids_by_module()
        split_ids_live = sorted(
            test_id
            for group in groups["shards"]
            for module in group["modules"]
            for test_id in live.get(module, []))
        self.assertEqual(split_ids_live,
                         sorted(test_id for ids in live.values()
                                for test_id in ids))
        self.assertEqual(groups["direct"]["units"], list(shard.DIRECT_UNITS))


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

    def test_identity_without_toolchain_pins_is_red(self):
        evs = _green_set()
        identity = {key: _IDENTITY[key]
                    for key in ("sha", "run_id", "run_attempt")}
        problems = rc.aggregate_realcore(
            evs, live_by_module=_live_by_module(evs),
            shards=dict(_SYNTHETIC_MANIFEST), identity=identity)
        self.assertTrue(any("toolchain pin" in problem
                            for problem in problems), problems)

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


class WorkflowWiringTests(unittest.TestCase):
    def _workflow(self):
        import yaml
        return yaml.safe_load(
            (ROOT / ".github/workflows/staging-dev.yml").read_text(
                encoding="utf-8"))

    def test_five_isolated_groups_use_required_runners_and_scoped_artifacts(self):
        jobs = self._workflow()["jobs"]
        group_ids = ["direct"] + list(rc.STAGING_SHARD_IDS)
        for group_id in group_ids:
            with self.subTest(group_id=group_id):
                job_name = ("staging-rc-direct" if group_id == "direct"
                            else "staging-" + group_id)
                job = jobs[job_name]
                self.assertEqual(job["needs"], ["guard", "plan"])
                self.assertIn("level == 'L3'", job["if"])
                self.assertIn("should_execute == '1'", job["if"])
                self.assertEqual(job["timeout-minutes"], 30)
                checkout = job["steps"][0]
                self.assertEqual(checkout["with"]["fetch-depth"], 0)
                self.assertIs(checkout["with"]["persist-credentials"], False)
                runner = next(step for step in job["steps"]
                              if "tools/ci_sharding.py" in step.get("run", ""))
                if group_id == "direct":
                    self.assertIn("run-direct", runner["run"])
                else:
                    self.assertIn("run-shard --shard " + group_id,
                                  runner["run"])
                self.assertIn("--evidence-out intermediate/staging-rc/",
                              runner["run"])
                upload = next(step for step in job["steps"]
                              if "upload-artifact@" in step.get("uses", ""))
                self.assertEqual(
                    upload["with"]["name"],
                    "intermediate-staging-rc-%s-${{ github.sha }}" % group_id)
                self.assertEqual(upload["with"]["if-no-files-found"], "error")

    def test_aggregate_and_l3_only_executor_deferral_are_fail_closed(self):
        jobs = self._workflow()["jobs"]
        aggregate = jobs["staging-rc-aggregate"]
        self.assertEqual(
            aggregate["needs"],
            ["guard", "plan", "staging-rc-direct", "staging-rc-0",
             "staging-rc-1", "staging-rc-2", "staging-rc-3"])
        self.assertEqual(aggregate["timeout-minutes"], 10)
        self.assertIn("always()", aggregate["if"])
        first_step = aggregate["steps"][0]["run"]
        for group_id in ["direct"] + list(rc.STAGING_SHARD_IDS):
            job_name = ("staging-rc-direct" if group_id == "direct"
                        else "staging-" + group_id)
            self.assertIn('test "${{ needs.%s.result }}" = "success"'
                          % job_name, first_step)
        aggregate_run = "\n".join(
            step.get("run", "") for step in aggregate["steps"])
        self.assertIn("ci_staging_realcore.py aggregate", aggregate_run)
        self.assertIn("--identity-json", aggregate_run)
        execute_run = "\n".join(
            step.get("run", "") for step in jobs["execute"]["steps"])
        self.assertIn('= "L3"', execute_run)
        self.assertEqual(execute_run.count("--defer-realcore-to-split"), 2)


class NonInterferenceTests(unittest.TestCase):
    def test_required_manifest_and_workflow_remain_untouched(self):
        # The split reuses the Required runners read-only. The executor is
        # now an approved consumer of the shared deferred marker, while no
        # Required workflow/manifest/Makefile may gain staging scheduling.
        for rel in (".github/workflows/ci.yml",
                    "tools/ci_sharding.py", "Makefile"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("staging-rc", text, rel)
            self.assertNotIn("ci_staging_realcore", text, rel)
        executor = (ROOT / "tools/ci_staging_execute.py").read_text(
            encoding="utf-8")
        self.assertIn("from ci_staging_realcore import", executor)
        self.assertIn("deferred_plan_summary()", executor)

    def test_aggregate_cli_accepts_repeated_evidence_flags(self):
        # Live incident (dispatch run 46861492485): the advisory workflow
        # passes one --evidence flag per split group. With argparse "store"
        # only the last flag survived and the aggregate RED on the four
        # silently dropped groups. action="extend" must accumulate all.
        import tempfile
        import unittest.mock as mock
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name in ("direct", "rc-0", "rc-1", "rc-2", "rc-3"):
                path = os.path.join(tmp, name + ".json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"shard_id": name}, fh)
                paths.append(path)
            argv = ["aggregate"]
            for path in paths:
                argv += ["--evidence", path]
            with mock.patch.object(rc, "aggregate_realcore",
                                    return_value=[]) as agg:
                self.assertEqual(rc.main(argv), 0)
            self.assertEqual(agg.call_count, 1)
            (evidences,), kwargs = agg.call_args
            self.assertEqual(len(evidences), 5, evidences)
            self.assertEqual(sorted(e.get("shard_id") for e in evidences),
                             ["direct", "rc-0", "rc-1", "rc-2",
                              "rc-3"])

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
