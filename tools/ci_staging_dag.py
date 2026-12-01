"""Static DAG for the staging executor's parallel mode (Issue #1033).

Resources are tracked at resource level (path/tool/cache level) with an
explicit read (R) vs write (W) distinction: two commands may run in parallel
only when every shared resource is read by both sides.  A shared resource
where at least one side writes forces serialisation.  Unknown commands and
unproven hazards stay serial (fail-closed).

Only disjointness that was *measured* (see the per-command write-set
snapshots taken for the eight FULL_L3_SEQUENCE targets) is encoded here.
Anything not measured -- or measured to overlap -- stays serial. The
regression test in tests/host/test_ci_staging_parallel*.py re-validates
that every pair this module declares non-conflicting has disjoint
measured write sets.
"""
import os
from pathlib import Path

# Measured top-level write-sets per L3 make target (relative to repo root).
# Empty set means the command was observed to make no tracked/untracked
# changes to the build tree (idempotent / read-only for our purposes).
MEASURED_WRITE_SETS = {
    "build": frozenset(),
    "test": frozenset(),
    "test-real-core": frozenset({
        "build/debug/core-harness",
        "build/debug/dev-boot-internal",
        "build/debug/g5-harness",
        "build/debug/geargrafx-evidence.json",
        "build/debug/getver-observation",
        "build/debug/ipl-loader-l5",
    }),  # bios-dev dropped: no new files under it (measured 104 new, 0 modified)
    "check": frozenset({"build/check"}),
    "verify-build-diff": frozenset(),
    "rom-provenance": frozenset({"build/rom-provenance"}),
    "dev-integration": frozenset({
        "build/debug/bios-dev",
        "build/debug/contract-probes",
    }),
    "dev-release-gate-blocked": frozenset(),
}


def _make_target(command):
    if not isinstance(command, dict):
        return None
    if isinstance(command.get("make"), str) and len(command) == 1:
        return command["make"]
    argv = command.get("argv")
    if (isinstance(argv, list) and len(argv) == 2 and argv[0] == "make"
            and isinstance(argv[1], str)):
        return argv[1]
    return None


def _w(resource):
    return "W:" + resource


def _r(resource):
    return "R:" + resource


def _is_write(token):
    return token == "*" or str(token).startswith("W:")


def _base(token):
    token = str(token)
    if token.startswith("R:") or token.startswith("W:"):
        return token[2:]
    return token


def _paths_overlap(a, b):
    """Path-prefix aware overlap: a parent path conflicts with any child."""
    if "/" not in a and "/" not in b:
        return a == b
    a_parts = a.split("/")
    b_parts = b.split("/")
    n = min(len(a_parts), len(b_parts))
    return a_parts[:n] == b_parts[:n]


def resources_conflict(left, right):
    """True when two resource sets cannot run in parallel."""
    if "*" in left or "*" in right:
        return True
    for a in left:
        for b in right:
            if _paths_overlap(_base(a), _base(b)) and (_is_write(a) or _is_write(b)):
                return True
    return False


def resource_set(command, index=0):
    """Resources a command touches; overlap (with a write) => cannot run in parallel."""
    target = _make_target(command)
    if target == "build":
        # `make build` rewrites build/ fixtures; running it concurrently
        # with anything else that reads/writes build/ is unsafe.
        return {"*"}
    if target == "rom-provenance":
        # --reproduce refuses to overwrite an existing workdir; exclusive.
        return {"*"}
    if target == "dev-release-gate-blocked":
        # runs build_rom --release-gate; keep serial (unproven).
        return {"*"}
    if target is not None and target in MEASURED_WRITE_SETS:
        rs = set()
        # Measured write sets are writes.
        for path in MEASURED_WRITE_SETS[target]:
            rs.add(_w(path))
        # Common read-only shared resources (read+read parallel).
        rs.add(_r("cc65"))
        rs.add(_r("git"))
        rs.add(_r("tools_dir"))

        if target == "test":
            rs.add(_r("build/debug"))
            rs.add(_w("read-hazard:test/test-real-core"))
        elif target == "test-real-core":
            rs.add(_r("build/debug"))          # base ROMs read
            rs.add(_w("read-hazard:test/test-real-core"))
            rs.add(_w("read-hazard:dev-integration"))
            rs.add(_w("tmpdir:test-real-core"))
            rs.add(_w("geargrafx"))
        elif target == "check":
            rs.add(_w("build/check"))
            rs.add(_w("tmpdir:check"))
        elif target == "verify-build-diff":
            # Rebuilds debug+release smoke ROMs in temp dirs (not repo);
            # touches tmpdirs, pinned cc65, git metadata (read), sources.
            rs.add(_w("tmpdir:verify-build-diff"))
        elif target == "dev-integration":
            rs.add(_w("build/debug/bios-dev"))
            rs.add(_w("build/debug/contract-probes"))
            rs.add(_r("build/debug"))            # base ROMs read
            rs.add(_w("read-hazard:dev-integration"))
            rs.add(_w("geargrafx"))
        # Read/write hazard (unproven) already encoded by the shared
        # read-hazard:* write tokens above and by build/debug path overlap.
        return rs
    # Unmeasured / unknown: serialise against everything.
    return {"*"}


def waves(commands):
    """Greedy wave grouping: commands with non-conflicting resource sets share
    a wave; conflicting (or unmeasured) commands start a new wave."""
    result = []
    current = []
    current_resources = set()
    current_universal = False
    for index, command in enumerate(commands):
        rs = resource_set(command, index)
        universal = "*" in rs
        conflict = False
        if current:
            if universal or current_universal:
                conflict = True
            else:
                conflict = resources_conflict(rs, current_resources)
        if current and conflict:
            result.append(current)
            current = [index]
            current_resources = set(rs)
            current_universal = universal
        else:
            current.append(index)
            current_resources |= rs
            current_universal = current_universal or universal
    if current:
        result.append(current)
    return result


def validate_disjointness():
    """Re-validate the measured write-sets against the wave schedule:
    any two L3 targets whose measured write-sets intersect must land in
    different waves. Returns True or raises AssertionError."""
    try:
        from test_staging_select import FULL_L3_SEQUENCE
    except Exception:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        from test_staging_select import FULL_L3_SEQUENCE
    ws = waves(FULL_L3_SEQUENCE)
    pos = {}
    for wi, wave in enumerate(ws):
        for idx in wave:
            pos[FULL_L3_SEQUENCE[idx]["make"]] = wi
    for a in MEASURED_WRITE_SETS:
        for b in MEASURED_WRITE_SETS:
            if a == b:
                continue
            if MEASURED_WRITE_SETS[a] & MEASURED_WRITE_SETS[b]:
                assert pos[a] != pos[b], (
                    f"{a} and {b} share measured write-set but are in "
                    f"the same wave")
    return True
