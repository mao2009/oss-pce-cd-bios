"""Staging split for the monolithic ``make test-real-core`` step (Issue #1038, lane F).

Serial baseline (reported in #1038): an L3 staging run spends 1671s in
``test-real-core`` (82% of the L3 wall), 356s in ``test`` and 159s in
``dev-integration``. Required CI already distributes the same integration
unittest set over ``rc-0``..``rc-3`` (``tools/ci_sharding.py``
``INTEGRATION_SHARDS``, balanced by measured module wall time); the
staging executor runs it as one serial ``make test-real-core`` step unless
explicitly deferred to this split. This module expands that single staging
command into independent groups and re-aggregates them fail-closed::

    {"make": "test-real-core"}
      -> run-direct (every DIRECT_UNIT, serial, manifest order: the
         ``make integration`` scripts share build/debug outputs and the
         smoke-evidence file, so they stay sequential)
      -> run-shard rc-0 .. rc-3 (module-disjoint by manifest; each writes
         only its own evidence file via the same runner Required CI uses)

Equivalence: shard membership and the runners are imported from
``ci_sharding`` (single source of truth, nothing copied), so the union of
the split groups is exactly the monolithic scope (``make integration`` +
full ``make integration-test`` discover). ``aggregate_realcore`` reuses
``ci_sharding``'s fail-closed checks; any dropped, duplicated, unknown, or
failed test, any unlisted SKIP, and any missing group is RED.

Advisory status (not Required-equivalent): identity verification in this
module is OPTIONAL for diagnostic CLI use (``identity=None`` skips binding).
The staging workflow binds the real SHA/run identity and authoritative
toolchain pins at aggregate time; a staging GREEN is NOT a Required GREEN.
There is no smoke-evidence handoff here and no Required-equivalence claim.

Shared-state / artifact races between runners:
- Every group writes a DISTINCT evidence path
  (``<root>/shard-<id>/evidence.json``); artifact names are staging-scoped
  (``intermediate-staging-rc-*``) so they can never collide with the
  Required ``intermediate-shard-*`` artifacts.
- Fixtures (``make build``) are built once in each isolated checkout before
  that checkout's group runs; no fixture directory is shared between jobs.
- Parallel co-located execution on one checkout is NOT offered:
  integration tests write shared ``build/debug`` files, so parallel groups
  require isolated checkouts (one runner per group, exactly as Required CI
  does). ``plan_parallel_groups`` is serial by default (fail-closed).

Dependencies (read-only reuse, no duplicates):
- Shard membership + runners + aggregation checks: ``tools/ci_sharding.py``
  (Required CI, Issue #846) -- imported, never copied.
- Cross-command waves (``build``/``test``/``check``/...) remain owned by
  #1033 (``tools/ci_staging_dag.py``). This module takes no position on
  cross-command scheduling; #1038 only defers the isolated real-core entry
  in the executor and fans it out in the advisory workflow.
- Resource classification fixes: owned by #1040
  (``agent/ci-w2-r1-resourcefix``). This module adds no resource sets.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
TOOLS = os.path.join(ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import ci_sharding as shard  # noqa: E402 (single source of truth, Issue #846)

STAGING_SHARD_IDS = tuple(sorted(shard.INTEGRATION_SHARDS))
STAGING_RC_ARTIFACT_PREFIX = "intermediate-staging-rc"
DEFAULT_EVIDENCE_ROOT = os.path.join("intermediate", "staging-rc")

# The monolithic staging command this module expands. Both the canonical
# {"make": ...} entry and its resolved ["make", ...] argv form are accepted
# so the planner and the executor agree on what "the test-real-core step" is.
TEST_REAL_CORE_TARGET = "test-real-core"
DEFERRED_REALCORE_MARKER = "deferred-to-split"


def deferred_plan_summary():
    """Canonical result note for a test-real-core entry deferred to split.

    The executor records this exact marker and the five independently
    scheduled group ids; keeping one definition prevents the serial handoff
    and the staging workflow documentation from drifting.
    """
    return "%s: %s -> %s" % (
        DEFERRED_REALCORE_MARKER, TEST_REAL_CORE_TARGET,
        ", ".join(("direct",) + STAGING_SHARD_IDS))


def is_test_real_core_command(command):
    """True iff the staging entry is exactly the monolithic test-real-core step."""
    if not isinstance(command, dict):
        return False
    if command.get("make") == TEST_REAL_CORE_TARGET and len(command) == 1:
        return True
    argv = command.get("argv")
    return (isinstance(argv, list) and len(argv) == 2
            and argv[0] == "make" and argv[1] == TEST_REAL_CORE_TARGET)


def _shard_evidence_out(evidence_root, shard_id):
    return os.path.join(evidence_root, "shard-%s" % shard_id, "evidence.json")


def expand_test_real_core(command, evidence_root=DEFAULT_EVIDENCE_ROOT):
    """Expand one staging test-real-core entry into independent run groups.

    Returns {"direct": {...}, "shards": [...]} where each group carries its
    shard/unit set, the exact argv to run, its isolated evidence path, and
    its staging-scoped artifact name. Raises ValueError for anything but
    the monolithic test-real-core entry (never silently narrows scope).
    """
    if not is_test_real_core_command(command):
        raise ValueError("expand_test_real_core only expands the monolithic "
                         "{'make': 'test-real-core'} entry, got %r" % (command,))
    groups = {
        "direct": {
            "group_id": "direct",
            "units": list(shard.DIRECT_UNITS),
            "argv": [sys.executable, "tools/ci_sharding.py", "run-direct",
                     "--evidence-out",
                     _shard_evidence_out(evidence_root, "direct")],
            "evidence_out": _shard_evidence_out(evidence_root, "direct"),
            "artifact_name": "%s-direct" % STAGING_RC_ARTIFACT_PREFIX,
        },
        "shards": [],
    }
    for shard_id in STAGING_SHARD_IDS:
        groups["shards"].append({
            "group_id": shard_id,
            "modules": list(shard.INTEGRATION_SHARDS[shard_id]),
            "argv": [sys.executable, "tools/ci_sharding.py", "run-shard",
                     "--shard", shard_id, "--evidence-out",
                     _shard_evidence_out(evidence_root, shard_id)],
            "evidence_out": _shard_evidence_out(evidence_root, shard_id),
            "artifact_name": "%s-%s" % (STAGING_RC_ARTIFACT_PREFIX, shard_id),
        })
    return groups


def plan_parallel_groups(expansion=None, evidence_root=DEFAULT_EVIDENCE_ROOT,
                         isolated_checkouts=False):
    """Wave plan for the expanded groups (list of waves of group ids).

    Default (fail-closed): every group runs in its own wave, ``direct``
    first to mirror ``make test-real-core`` order (``make integration``
    before ``make integration-test``). With ``isolated_checkouts=True``
    (one runner per group, as Required CI does) the four module-disjoint
    unittest shards share a wave after the serial ``direct`` wave. There is
    deliberately no co-located parallel mode: concurrent shards on one
    checkout would race on shared ``build/debug`` writes.
    """
    groups = ["direct"] + list(STAGING_SHARD_IDS)
    if expansion is not None:
        groups = (["direct"] + [g["group_id"] for g in expansion["shards"]])
    if isolated_checkouts:
        return [["direct"], [g for g in groups if g != "direct"]]
    return [[g] for g in groups]


def aggregate_realcore(evidence_list, live_by_module=None, shards=None,
                       identity=None):
    """Fail-closed aggregation over the split test-real-core groups.

    - ``evidence_list``: the ``direct`` evidence plus one evidence per shard
      (as produced by the expansion argv above).
    - ``live_by_module``: authoritative live IDs as {module: [ids]} (defaults
      to an independent live discover of tests/integration).
    - ``shards``: manifest mapping under test (defaults to
      ``INTEGRATION_SHARDS``; lets unit tests use a synthetic manifest).
    - ``identity``: expected {sha, run_id, run_attempt, toolchain{...}}
      binding (MAJOR 2, same shape as ``ci_sharding.aggregate``). When None,
      identity binding is skipped: staging aggregation is then advisory
      smoke evidence only, NOT Required-equivalent, and a staging GREEN
      must not be read as a Required GREEN. The real run-identity binding
      must happen at actual executor wiring time (executor owned by #1041).

    Returns a list of problems (empty == GREEN). Reuses ``ci_sharding``'s
    shape, planned-vs-expected, skip-allowlist, gate-stability, duplicate,
    and failure checks so staging accepts exactly what Required CI accepts,
    including the allowlisted whole-class SKIP contract: test IDs covered
    by an authorized ``setUpClass`` SKIP count as accounted-for in both the
    per-shard missing check and the final live-union check.
    """
    problems = []
    if not evidence_list:
        return ["no split-group evidence provided"]
    if shards is None:
        shards = shard.INTEGRATION_SHARDS
    for entry in evidence_list:
        problems.extend(shard._shape_problems(entry))
    if live_by_module is None:
        try:
            live_by_module = shard._live_ids_by_module()
        except Exception as error:  # fail-closed, never aggregate blind
            problems.append("live discover failed: %s" % error)
            live_by_module = {}
    else:
        live_by_module = (live_by_module if isinstance(live_by_module, dict)
                          else shard._group_by_module(live_by_module))
    if identity is not None:
        problems.extend(shard._check_identity(evidence_list, identity))
    by_id = {e.get("shard_id"): e for e in evidence_list}
    expected_shards = {"direct"} | set(shards)
    for missing in sorted(expected_shards - set(by_id)):
        problems.append("missing split-group evidence: %s" % missing)
    for sid in sorted(set(by_id)):
        if sid not in expected_shards:
            problems.append("unknown split-group evidence: %s" % sid)
    counts = {}
    for entry in evidence_list:
        counts[entry.get("shard_id")] = counts.get(entry.get("shard_id"), 0) + 1
    for sid in sorted(counts):
        if counts[sid] > 1:
            problems.append("duplicate split-group evidence: %s" % sid)
    for entry in evidence_list:
        if entry.get("failures") or entry.get("errors"):
            problems.append("group %s: reports failures=%s errors=%s"
                            % (entry.get("shard_id"), entry.get("failures"),
                               entry.get("errors")))
    # Direct group: planned units must equal the manifest and every unit must
    # have run GREEN (same contract as the Required direct shard).
    direct = by_id.get("direct")
    if direct is not None and direct.get("kind") == "integration-direct":
        if list(direct.get("planned_units", [])) != list(shard.DIRECT_UNITS):
            problems.append("direct: planned units do not match the manifest "
                            "(tampered or stale plan)")
        else:
            executed = [r["unit"] for r in direct.get("executed", [])]
            if len(executed) != len(set(executed)):
                problems.append("direct: duplicate executed units")
            for unit in executed:
                if unit not in shard.DIRECT_UNITS:
                    problems.append("direct: unknown unit executed: %s" % unit)
            for unit in shard.DIRECT_UNITS:
                if unit not in executed:
                    problems.append("direct: planned unit missing: %s" % unit)
            for record in direct.get("executed", []):
                if record.get("exit_code") != 0:
                    problems.append("direct: unit %s exit_code=%s"
                                    % (record.get("unit"),
                                       record.get("exit_code")))
    elif direct is not None:
        problems.append("direct: kind %r does not match group "
                        "(want 'integration-direct')" % (direct.get("kind"),))
    # Unittest shards: planned must equal the live manifest mapping, executed
    # must equal planned modulo the allowlisted skips (identical to Required).
    gated_shards = set()
    class_covered_ids = set()
    for sid in sorted(shards):
        entry = by_id.get(sid)
        if entry is None:
            continue  # already reported as missing above
        if entry.get("kind") != "integration-unittest":
            problems.append("shard %s: kind %r does not match shard "
                            "(want 'integration-unittest')"
                            % (sid, entry.get("kind")))
            continue
        expected = sorted(i for mod in shards.get(sid, [])
                          for i in live_by_module.get(mod, []))
        planned = list(entry.get("planned_ids", []))
        if sorted(planned) != sorted(expected) or len(planned) != len(expected):
            problems.append("shard %s: planned IDs do not match the live "
                            "manifest mapping (planned %d, expected %d; "
                            "tampered plan or coordinated omission)"
                            % (sid, len(planned), len(expected)))
            continue
        executed_ids = [r["id"] for r in entry.get("executed", [])]
        if len(executed_ids) != len(set(executed_ids)):
            problems.append("shard %s: duplicate executed test IDs" % sid)
        for rid in executed_ids:
            if rid.startswith("setUpClass ("):
                continue  # pseudo class-skip record; gated below
            if rid not in expected:
                problems.append("shard %s: executed ID not in expected set: %s"
                                % (sid, rid))
        results = {r["id"]: r for r in entry.get("executed", [])}
        pseudos = shard._pseudo_class_skip_record(entry.get("executed", []))
        pseudo_by_class = {}
        for class_name, reason in pseudos:
            rule = shard._match_allowed_class_skip(
                class_name, reason, entry.get("gate_states", {}))
            if rule is None:
                problems.append("shard %s: unlisted class-level SKIP %s: %r"
                                % (sid, class_name, reason))
            else:
                pseudo_by_class[class_name] = rule
                if rule.get("gate"):
                    gated_shards.add(sid)
        for pid in sorted(set(expected) - set(executed_ids)):
            pid_class = ".".join(pid.split(".")[:2])
            if pid_class in pseudo_by_class:
                # Authorized whole-class SKIP (same contract as Required
                # CI): the pseudo ``setUpClass`` record is the evidence, so
                # the covered IDs are accounted-for here and in the union
                # gate below. Unauthorized skips never reach this branch.
                class_covered_ids.add(pid)
                continue
            problems.append("shard %s: expected ID missing from executed: %s"
                            % (sid, pid))
        for rid, record in results.items():
            if rid.startswith("setUpClass ("):
                continue
            if rid not in expected:
                continue  # already reported above
            if record["result"] in ("fail", "error", "unexpected-success"):
                problems.append("shard %s: %s result=%s"
                                % (sid, rid, record["result"]))
            elif record["result"] == "skipped":
                rule = shard._match_allowed_skip(
                    rid, record.get("reason", ""), entry.get("gate_states", {}))
                if rule is not None:
                    if rule.get("gate"):
                        gated_shards.add(sid)
                    continue
                problems.append("shard %s: unlisted SKIP %s: %r"
                                % (sid, rid, record.get("reason", "")))
            elif record["result"] not in ("ok", "expected-failure"):
                problems.append("shard %s: %s unknown result %r"
                                % (sid, rid, record["result"]))
    for sid in sorted(gated_shards):
        entry = by_id.get(sid, {})
        if entry.get("gate_states", {}) != entry.get("gate_states_end", {}):
            problems.append("shard %s: gate changed during run; gated skip "
                            "timing unverifiable" % sid)
    # Union gate: every live ID executed exactly once across shards,
    # modulo IDs covered by an authorized whole-class SKIP (recorded above
    # via the same ``ci_sharding`` allowlist verification the per-shard
    # check uses). Unauthorized, duplicate, missing, unknown, and
    # gate-changed cases still RED through their own checks.
    seen_union = {}
    for entry in evidence_list:
        if entry.get("kind") != "integration-unittest":
            continue
        for record in entry.get("executed", []):
            rid = record.get("id")
            if isinstance(rid, str) and not rid.startswith("setUpClass ("):
                seen_union.setdefault(rid, []).append(entry.get("shard_id"))
    for rid, sids in sorted(seen_union.items()):
        if len(sids) > 1:
            problems.append("executed test ID in multiple shards %s: %s"
                            % (sids, rid))
    live_union = set()
    for ids in live_by_module.values():
        live_union.update(ids)
    for rid in sorted(live_union - set(seen_union) - class_covered_ids):
        problems.append("live test ID executed in no shard: %s" % rid)
    return problems


def serial_vs_split(shard_durations, direct_s=0.0, overhead_s=0.0):
    """Additive wall-clock arithmetic for the split (pure function).

    ``shard_durations`` maps shard_id -> measured seconds (e.g. each
    shard evidence's ``duration_s``); ``direct_s`` is the measured serial
    direct-phase wall; ``overhead_s`` is the measured aggregate overhead.
    Serial wall = direct + sum(shards); split wall (isolated runners) =
    direct + max(shards) + overhead. All inputs must be finite and >= 0.
    """
    for sid, value in shard_durations.items():
        if (not isinstance(value, (int, float)) or value != value or value < 0
                or value in (float("inf"), float("-inf"))):
            raise ValueError("bad duration for %s: %r" % (sid, value))
    for name, value in (("direct_s", direct_s), ("overhead_s", overhead_s)):
        if (not isinstance(value, (int, float)) or value != value or value < 0
                or value in (float("inf"), float("-inf"))):
            raise ValueError("bad %s: %r" % (name, value))
    if not shard_durations:
        raise ValueError("no shard durations given")
    serial_total = direct_s + sum(shard_durations.values())
    split_wall = direct_s + max(shard_durations.values()) + overhead_s
    return {
        "serial_total_s": round(serial_total, 3),
        "split_wall_s": round(split_wall, 3),
        "saved_s": round(serial_total - split_wall, 3),
        "speedup": round(serial_total / split_wall, 3) if split_wall else 0.0,
        "slowest_shard": max(shard_durations, key=lambda k: shard_durations[k]),
    }


def _read_durations(evidence_paths, direct_evidence_path=None):
    shards = {}
    for path in evidence_paths:
        with open(path, encoding="utf-8") as fh:
            entry = json.load(fh)
        if entry.get("kind") != "integration-unittest":
            raise ValueError("%s is not an integration-unittest evidence "
                             "(kind %r)" % (path, entry.get("kind")))
        shards[entry.get("shard_id")] = float(entry.get("duration_s", 0.0))
    direct_s = 0.0
    if direct_evidence_path is not None:
        with open(direct_evidence_path, encoding="utf-8") as fh:
            direct = json.load(fh)
        direct_s = float(sum(r.get("duration_s", 0.0)
                             for r in direct.get("executed", [])))
    return shards, direct_s


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("expand", help="print the split run groups as JSON")
    p.add_argument("--evidence-root", default=DEFAULT_EVIDENCE_ROOT)
    p.add_argument("--isolated-checkouts", action="store_true",
                   help=" runners are isolated: shards may share a wave")
    p = sub.add_parser("aggregate", help="fail-closed aggregation over evidences")
    # action="extend": the advisory workflow passes one --evidence flag per
    # split group; without extend, argparse "store" keeps only the last
    # flag and the aggregate would RED on the silently dropped groups
    # (live incident: dispatch run 46861492485 aggregated rc-3 alone).
    p.add_argument("--evidence", nargs="+", required=True,
                   action="extend",
                   help="direct evidence + one evidence per shard")
    p.add_argument("--identity-json", default=None,
                   help="expected run identity JSON (else identity unbound)")
    p = sub.add_parser("timing", help="serial-vs-split wall arithmetic")
    p.add_argument("--evidence", nargs="+", required=True,
                   action="extend",
                   help="one shard evidence per split group")
    p.add_argument("--direct-evidence", default=None)
    p.add_argument("--overhead", type=float, default=0.0)
    args = parser.parse_args(argv)
    if args.command == "expand":
        groups = expand_test_real_core({"make": TEST_REAL_CORE_TARGET},
                                       evidence_root=args.evidence_root)
        print(json.dumps({
            "groups": groups,
            "waves": plan_parallel_groups(
                groups, isolated_checkouts=args.isolated_checkouts),
        }, indent=2, sort_keys=True))
        return 0
    if args.command == "aggregate":
        evidences = []
        for path in args.evidence:
            with open(path, encoding="utf-8") as fh:
                evidences.append(json.load(fh))
        identity = None
        if args.identity_json is not None:
            with open(args.identity_json, encoding="utf-8") as fh:
                identity = json.load(fh)
        problems = aggregate_realcore(evidences, identity=identity)
        for problem in problems:
            print("STAGING-RC-REJECTED %s" % problem)
        return 1 if problems else 0
    if args.command == "timing":
        shards, direct_s = _read_durations(args.evidence, args.direct_evidence)
        result = serial_vs_split(shards, direct_s=direct_s,
                                 overhead_s=args.overhead)
        print(json.dumps(result, indent=2, sort_keys=True))
        print("serial %.1fs -> split wall %.1fs (saved %.1fs, %.2fx)" % (
            result["serial_total_s"], result["split_wall_s"],
            result["saved_s"], result["speedup"]))
        return 0
    raise AssertionError("unreachable")


if __name__ == "__main__":
    raise SystemExit(main())
