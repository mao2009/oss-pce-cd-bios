"""Staging split for the monolithic ``make test-real-core`` step (Issue #1038, lane F).

Serial baseline (reported in #1038): an L3 staging run spends 1671s in
``test-real-core`` (82% of the L3 wall), 356s in ``test`` and 159s in
``dev-integration``. Required CI already distributes the same integration
unittest set over ``rc-0``..``rc-3`` (``tools/ci_sharding.py``
``INTEGRATION_SHARDS``, balanced by measured module wall time); the
staging executor still runs it as one serial ``make test-real-core`` step.
This module expands that single staging command into independent groups
and re-aggregates them fail-closed::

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

Advisory status (not Required-equivalent): identity verification in the
DIAGNOSTIC helpers of this module is OPTIONAL (``aggregate(identity=None)``
skips binding) and exists only for smoke-evidence handoff; a staging GREEN
is NOT a Required GREEN. There is no smoke-evidence handoff here and no
Required-equivalence claim.

Runtime wiring (Issue #1038, lane G): the WIRED path -- ``run_split``,
invoked by the staging executor (``tools/ci_staging_execute.py``) for the
single ``test-real-core`` plan entry -- ALWAYS binds the runtime identity:
``expected_runtime_identity`` builds the expected {sha, run_id, run_attempt,
toolchain} from the ambient run (``GITHUB_*`` in CI, else the checkout HEAD
plus the evidence writer's ``local`` convention) and the pinned
``tools/dependencies.json`` revisions, and the aggregation rejects stale
(evidence sha != checkout sha), foreign (another run_id/attempt or
toolchain pins), and missing (unresolvable sha/pins) evidence. The wired
path never passes ``identity=None``; the unbound form stays available only
for the diagnostic ``aggregate`` CLI above. Groups run in isolated
git worktrees pinned to the expected sha (one runner per worktree, exactly
as Required CI's one-runner-per-job layout), so no two groups share
``build/``, ``build/debug/``, or evidence paths.

Shared-state / artifact races between runners:
- Every group writes a DISTINCT evidence path
  (``<root>/shard-<id>/evidence.json``); artifact names are staging-scoped
  (``intermediate-staging-rc-*``) so they can never collide with the
  Required ``intermediate-shard-*`` artifacts.
- Fixtures (``make build``) are built ONCE before the split; split groups
  only read them.
- Parallel co-located execution on one checkout is NOT offered:
  integration tests write shared ``build/debug`` files, so parallel groups
  require isolated checkouts (one runner per group, exactly as Required CI
  does). ``plan_parallel_groups`` is serial by default (fail-closed).

Dependencies (read-only reuse, no duplicates):
- Shard membership + runners + aggregation checks: ``tools/ci_sharding.py``
  (Required CI, Issue #846) -- imported, never copied, never edited by
  this lane (one-way reuse: staging delegates to the Required runners;
  Required CI never imports staging).
- Cross-command waves (``build``/``test``/``check``/...) : owned by #1041
  (``agent/ci-staging-parallel``, ``tools/ci_staging_dag.py``). This lane
  takes no position on cross-command scheduling and edits no DAG,
  vocabulary, Makefile, or Required workflow file. The single
  ``test-real-core`` entry keeps its universal-isolator wave (it is the
  only entry in its wave), so the wired split below never shares a wave
  with another command.
- Resource classification fixes: owned by #1040
  (``agent/ci-w2-r1-resourcefix``). This module adds no resource sets.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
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


SPLIT_GROUP_IDS = ("direct",) + STAGING_SHARD_IDS

# Local-evidence convention: ``tools/ci_sharding._base_evidence`` records
# run_id "local" / run_attempt "1" when the CI ambient variables are
# absent. The wired runtime identity below uses the identical fallback so a
# genuine same-environment local run binds exactly, while evidence carried
# over from any other run (different run_id/attempt, sha, or pins) still
# mismatches and is rejected.
_LOCAL_RUN_ID = "local"
_LOCAL_RUN_ATTEMPT = "1"

# Default parallelism of the module-disjoint shard wave (isolated
# worktrees; mirrors the four Required-CI shard jobs on a 4-vCPU runner).
SPLIT_JOBS_DEFAULT = 4

# Per-phase subprocess cap (matches the 1800s unit cap inside
# ``tools/ci_sharding.py``).
_PHASE_TIMEOUT_S = 1800


def _pinned_tool_pins(repo_root):
    """Pinned {cc65, geargrafx} revisions for one checkout.

    Read from that checkout's versioned ``tools/dependencies.json`` (the
    same file ``ci_sharding._tool_pins`` reads in the runners), so every
    same-commit worktree agrees exactly. Raises ValueError when the pins
    are missing or the ``UNKNOWN`` fallback (fail-closed: never bind an
    identity whose toolchain half is unproven)."""
    try:
        with open(os.path.join(repo_root, "tools", "dependencies.json"),
                    encoding="utf-8") as fh:
            deps = json.load(fh)
        pins = {"cc65": deps.get("cc65", {}).get("revision", ""),
                "geargrafx": deps.get("geargrafx", {}).get("revision", "")}
    except (OSError, ValueError):
        pins = {}
    for tool in ("cc65", "geargrafx"):
        pin = pins.get(tool)
        if (not isinstance(pin, str) or not pin or pin == "UNKNOWN"):
            raise ValueError("cannot bind runtime identity: no pinned "
                             "toolchain revision for %s in %s" % (tool, repo_root))
    return pins


def _checkout_sha(repo_root):
    """HEAD sha of one checkout (empty string when unresolvable)."""
    try:
        proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_root,
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ""
    sha = proc.stdout.strip() if proc.returncode == 0 else ""
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha or "") else ""


def expected_runtime_identity(repo_root=None):
    """Expected run identity for the WIRED split path (never None).

    - ``sha``: ``GITHUB_SHA`` in CI, else the checkout HEAD. Must resolve
      (fail-closed: an unresolvable sha refuses before any group runs).
    - ``run_id`` / ``run_attempt``: the ambient ``GITHUB_RUN_ID`` /
      ``GITHUB_RUN_ATTEMPT``, else the evidence writer's ``local`` / ``1``
      convention (same-environment runs bind exactly; foreign evidence
      still mismatches).
    - ``toolchain``: pinned revisions from ``tools/dependencies.json``
      (missing/UNKNOWN pins refuse; never silently unbound).
    """
    root = repo_root or ROOT
    sha = os.environ.get("GITHUB_SHA", "") or _checkout_sha(root)
    if not sha:
        raise ValueError("cannot bind runtime identity: no GITHUB_SHA "
                         "and checkout HEAD unresolvable in %s "
                         "(refusing to aggregate blind)" % root)
    return {
        "sha": sha,
        "run_id": os.environ.get("GITHUB_RUN_ID", "") or _LOCAL_RUN_ID,
        "run_attempt": (os.environ.get("GITHUB_RUN_ATTEMPT", "")
                          or _LOCAL_RUN_ATTEMPT),
        "toolchain": _pinned_tool_pins(root),
    }


def _worktree_add(repo_root, path, sha):
    """Create a detached worktree at ``sha``; verify it HEADs ``sha``.

    Raises ValueError/OSError fail-closed (stale checkout never runs).
    The caller removes the worktree (``_worktree_remove``)."""
    proc = subprocess.run(
        ["git", "worktree", "add", "--detach", path, sha],
        cwd=repo_root, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise ValueError("git worktree add failed for %s: %s" %
                         (path, (proc.stdout + proc.stderr)[-500:]))
    got = _checkout_sha(path)
    if got != sha:
        raise ValueError("worktree %s HEADs %r, want %r (stale checkout; "
                         "refusing to run)" % (path, got, sha))
    return path


def _worktree_remove(repo_root, path):
    """Best-effort worktree removal (cleanup errors never mask verdicts)."""
    try:
        subprocess.run(["git", "worktree", "remove", "--force", path],
                       cwd=repo_root, capture_output=True, text=True,
                       timeout=300)
    except (OSError, subprocess.SubprocessError):
        pass


def _run_one_argv(argv, cwd, env):
    """Run one phase argv; return (exit_code_or_None, duration_s, note)."""
    start = time.monotonic()
    try:
        proc = subprocess.run(argv, cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=_PHASE_TIMEOUT_S)
    except subprocess.TimeoutExpired as error:
        duration = round(time.monotonic() - start, 3)
        return None, duration, "timed out after %ds" % _PHASE_TIMEOUT_S
    except OSError as error:
        duration = round(time.monotonic() - start, 3)
        return None, duration, "could not start: %s" % error
    duration = round(time.monotonic() - start, 3)
    note = (proc.stdout + proc.stderr)[-500:]
    return proc.returncode, duration, note


def _default_roots(repo_root):
    """Default out-of-repo roots (never inside the checkout).

    ``RUNNER_TEMP`` in CI (same convention as the staging-dev execute
    job), else a fresh ``tempfile`` directory. Both sit outside the repo
    so split side effects can never dirty the checkout's provenance
    checks."""
    base = os.environ.get("RUNNER_TEMP", "")
    if base and os.path.isdir(base):
        root = os.path.join(base, "staging-rc-split")
        os.makedirs(root, exist_ok=True)
        return root
    return tempfile.mkdtemp(prefix="staging-rc-split-")


def _absolutize_group(group, worktree):
    """Copy of a group with runner argv + evidence_out rooted at worktree."""
    item = dict(group)
    argv = list(group["argv"])
    for i, part in enumerate(argv):
        if part == "tools/ci_sharding.py":
            argv[i] = os.path.join(worktree, "tools", "ci_sharding.py")
    item["argv"] = argv
    out = group["evidence_out"]
    item["evidence_out"] = (out if os.path.isabs(out)
                              else os.path.join(worktree, out))
    return item


def run_split(repo_root=None, evidence_root=None, checkout_root=None,
              identity=None, jobs=SPLIT_JOBS_DEFAULT, groups=None,
              prepare=True, live_by_module=None, shards=None, env=None):
    """Execute the test-real-core split in isolated worktrees, fail-closed.

    - ``groups``: expansion under test (default: the monolithic
      ``{"make": "test-real-core"}`` expansion -- direct + rc-0..rc-3
      delegating to the pre-integrated ``ci_sharding`` runners Required
      CI uses). Raises ValueError for anything but the monolithic entry.
    - Checkouts: one detached ``git worktree`` per group pinned to the
      expected identity sha; every group builds (``make build``) and runs
      in its OWN worktree, so no two groups share ``build/``,
      ``build/debug/``, or evidence paths. Machine-scoped ``make setup``
      (toolchain dir lives outside checkouts) runs ONCE up front.
    - Identity: ALWAYS bound (default: ``expected_runtime_identity`` --
      same run/attempt/commit/toolchain). Stale (sha drift), foreign
      (other run/toolchain), and missing (unresolvable sha/pins)
      evidence is RED; the unbound ``identity=None`` aggregate form is
      refused on this path (diagnostic CLI only).
    - Schedule: the direct wave first (serial, mirrors ``make
      integration`` before ``make integration-test``), then the four
      module-disjoint shard groups share one wave (``jobs`` workers).
      Every group runs even after a sibling fails (Required-CI parity:
      all evidence present for the fail-closed union gate); the aggregate
      verdict still REDs.
    Returns a result mapping (``code`` 0 iff GREEN) with per-group phase
    timings, the aggregation verdict + problems, and the measured wall.
    Raises ValueError/OSError BEFORE running anything when the identity
    or the checkouts cannot be bound.
    """
    import concurrent.futures
    root = os.path.abspath(repo_root or ROOT)
    expansion = groups
    if expansion is None:
        expansion = expand_test_real_core({"make": TEST_REAL_CORE_TARGET})
    ordered = ([("direct", expansion["direct"])]
               + [(g["group_id"], g) for g in expansion["shards"]])
    if [gid for gid, _ in ordered] != list(SPLIT_GROUP_IDS):
        raise ValueError("run_split needs exactly direct + %s (got %s)" %
                         (sorted(STAGING_SHARD_IDS),
                          [gid for gid, _ in ordered]))
    expected = (dict(identity) if identity is not None
                else expected_runtime_identity(root))
    for field in ("sha", "run_id", "run_attempt"):
        if not isinstance(expected.get(field), str) or not expected.get(field):
            raise ValueError("run_split refuses unbound identity: no "
                             "expected %s (stale/foreign/missing evidence "
                             "must RED, never aggregate blind)" % field)
    pins = expected.get("toolchain", {})
    for tool in ("cc65", "geargrafx"):
        pin = pins.get(tool) if isinstance(pins, dict) else None
        if not isinstance(pin, str) or not pin or pin == "UNKNOWN":
            raise ValueError("run_split refuses unbound identity: no "
                             "expected toolchain pin for %s" % tool)
    top = checkout_root or _default_roots(root)
    if os.path.abspath(top) == root or os.path.abspath(top).startswith(
            root + os.sep):
        raise ValueError("checkout_root must live outside the repo "
                         "(got %s for repo %s)" % (top, root))
    checkouts_dir = os.path.join(top, "checkouts")
    evidence_dir = (evidence_root or os.path.join(top, "evidence"))
    os.makedirs(checkouts_dir, exist_ok=True)
    os.makedirs(evidence_dir, exist_ok=True)
    worktrees = {}
    try:
        for gid, _ in ordered:
            path = os.path.join(checkouts_dir, gid)
            if os.path.lexists(path):
                raise ValueError("checkout path already exists: %s "
                                 "(refusing to reuse a possibly stale "
                                 "workspace)" % path)
            worktrees[gid] = _worktree_add(root, path, expected["sha"])
    except Exception:
        for path in worktrees.values():
            _worktree_remove(root, path)
        raise
    run_env = dict(os.environ if env is None else env)
    if "OSS_PCE_REQUIRE_CC65" not in run_env:
        run_env["OSS_PCE_REQUIRE_CC65"] = "1"
    result_groups = {}
    wall_start = time.monotonic()
    setup_s = 0.0
    try:
        if prepare:
            code, setup_s, note = _run_one_argv(["make", "setup"], root,
                                                run_env)
            if code != 0:
                wall_s = round(time.monotonic() - wall_start, 3)
                return {"code": 1, "verdict": "RED",
                        "problems": ["setup failed (exit %r): %s"
                                       % (code, note[-200:])],
                        "groups": {}, "setup_s": setup_s,
                        "aggregation_s": 0.0, "wall_s": wall_s,
                        "evidence": [], "identity": expected,
                        "checkout_root": top}

        def _run_group(item):
            gid = item["gid"]
            wt = worktrees[gid]
            abs_item = _absolutize_group(item, wt)
            rec = {"group_id": gid, "worktree": wt,
                   "artifact_name": item["artifact_name"],
                   "runner_evidence": abs_item["evidence_out"]}
            if prepare:
                code, build_s, note = _run_one_argv(["make", "build"],
                                                    wt, run_env)
                rec["build_s"] = build_s
                rec["build_code"] = code
                rec["build_note"] = note[-200:]
                if code != 0:
                    rec.update(run_s=0.0, run_code=None,
                               run_note="skipped: fixture build failed",
                               evidence=None)
                    return rec
            else:
                rec.update(build_s=0.0, build_code=0, build_note="")
            code, run_s, note = _run_one_argv(abs_item["argv"], wt,
                                              run_env)
            rec.update(run_s=run_s, run_code=code,
                       run_note=note[-500:])
            return rec

        # Wave 1: direct (serial, manifest order). Wave 2: the four
        # module-disjoint shards share one wave (isolated worktrees).
        waves = plan_parallel_groups(expansion, isolated_checkouts=True)
        by_id = {gid: dict(g, gid=gid) for gid, g in ordered}
        for wave in waves:
            items = [by_id[gid] for gid in wave]
            if len(items) == 1:
                rec = _run_group(items[0])
                result_groups[rec["group_id"]] = rec
            else:
                with concurrent.futures.ThreadPoolExecutor(
                        max_workers=max(1, min(jobs, len(items)))) as pool:
                    for rec in pool.map(_run_group, items):
                        result_groups[rec["group_id"]] = rec
        # Collect evidence: each runner wrote exactly its own evidence
        # file inside its own worktree (distinct paths, never shared).
        # A group that produced no evidence file is reported by name;
        # aggregate_realcore REDs it as missing (never silently dropped).
        evidences = []
        evidence_paths = []
        for gid, _ in ordered:
            abs_out = result_groups[gid]["runner_evidence"]
            if os.path.isfile(abs_out):
                evidence_paths.append(abs_out)
                with open(abs_out, encoding="utf-8") as fh:
                    evidences.append(json.load(fh))
            else:
                evidence_paths.append(abs_out)  # inspected, reported missing
        agg_start = time.monotonic()
        problems = aggregate_realcore(
            evidences,
            live_by_module=(live_by_module if live_by_module is not None
                            else _live_ids_in(worktrees["rc-0"])),
            shards=dict(shards) if shards is not None else None,
            identity=expected)
        aggregation_s = round(time.monotonic() - agg_start, 3)
        # Mirror each collected evidence next to the result for inspection.
        for gid, path in zip([g for g, _ in ordered], evidence_paths):
            dest = os.path.join(evidence_dir, "evidence-%s.json" % gid)
            try:
                shutil.copyfile(path, dest)
                result_groups[gid]["evidence"] = dest
            except OSError:
                result_groups[gid]["evidence"] = path
        wall_s = round(time.monotonic() - wall_start, 3)
        verdict = "GREEN" if not problems else "RED"
        return {"code": 0 if not problems else 1, "verdict": verdict,
                "problems": problems, "groups": result_groups,
                "setup_s": setup_s, "aggregation_s": aggregation_s,
                "wall_s": wall_s, "evidence": evidence_paths,
                "identity": expected, "checkout_root": top}
    finally:
        for path in worktrees.values():
            _worktree_remove(root, path)


def _live_ids_in(worktree):
    """Independent live discover of tests/integration in one worktree."""
    probe = (
        "import json, unittest\n"
        "loader = unittest.TestLoader()\n"
        "suite = loader.discover('tests/integration', pattern='test_*.py')\n"
        "def walk(s):\n"
        "    import unittest as _u\n"
        "    for t in s:\n"
        "        if isinstance(t, _u.TestSuite):\n"
        "            yield from walk(t)\n"
        "        else:\n"
        "            yield t.id()\n"
        "print(json.dumps(sorted(set(walk(suite)))))\n")
    proc = subprocess.run([sys.executable, "-c", probe], cwd=worktree,
                          capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise ValueError("live discover failed in %s: %s"
                         % (worktree, proc.stderr[-500:]))
    try:
        ids = json.loads(proc.stdout)
    except ValueError as error:
        raise ValueError("live discover unparsable in %s: %s"
                         % (worktree, error))
    by_module = {}
    for i in ids:
        by_module.setdefault(i.split(".")[0], []).append(i)
    return {m: sorted(set(v)) for m, v in by_module.items()}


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
    p.add_argument("--evidence", nargs="+", required=True,
                   help="direct evidence + one evidence per shard")
    p.add_argument("--identity-json", default=None,
                   help="expected run identity JSON (else identity unbound)")
    p = sub.add_parser("timing", help="serial-vs-split wall arithmetic")
    p.add_argument("--evidence", nargs="+", required=True,
                   help="one shard evidence per split group")
    p.add_argument("--direct-evidence", default=None)
    p.add_argument("--overhead", type=float, default=0.0)
    p = sub.add_parser("run-split", help="wired split: isolated worktrees, "
                                            "runtime identity, fail-closed "
                                            "aggregation")
    p.add_argument("--repo", default=None,
                   help="repo checkout to split (default: this checkout)")
    p.add_argument("--checkout-root", default=None,
                   help="out-of-repo root for group worktrees "
                        "(default: $RUNNER_TEMP or a temp dir)")
    p.add_argument("--evidence-root", default=None,
                   help="out-of-repo root for mirrored evidence")
    p.add_argument("--identity-json", default=None,
                   help="expected run identity JSON (default: runtime)")
    p.add_argument("--jobs", type=int, default=SPLIT_JOBS_DEFAULT,
                   choices=(1, 2, 4),
                   help="shard-wave parallelism (default %d)"
                   % SPLIT_JOBS_DEFAULT)
    p.add_argument("--no-prepare", action="store_true",
                   help="skip the per-worktree make setup/build phases "
                        "(diagnostic only; the wired path prepares)")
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
    if args.command == "run-split":
        identity = None
        if args.identity_json is not None:
            with open(args.identity_json, encoding="utf-8") as fh:
                identity = json.load(fh)
        result = run_split(repo_root=args.repo,
                           evidence_root=args.evidence_root,
                           checkout_root=args.checkout_root,
                           identity=identity, jobs=args.jobs,
                           prepare=not args.no_prepare)
        for gid in ["direct"] + list(STAGING_SHARD_IDS):
            rec = result["groups"].get(gid, {})
            print("STAGING-RC %s: build=%.1fs run=%.1fs run_code=%s" % (
                gid, rec.get("build_s", -1.0), rec.get("run_s", -1.0),
                rec.get("run_code")))
        print("STAGING-RC setup=%.1fs aggregation=%.1fs wall=%.1fs "
              "verdict=%s" % (result["setup_s"],
                                result["aggregation_s"], result["wall_s"],
                                result["verdict"]))
        for problem in result["problems"]:
            print("STAGING-RC-REJECTED %s" % problem)
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return result["code"]
    raise AssertionError("unreachable")


if __name__ == "__main__":
    raise SystemExit(main())
