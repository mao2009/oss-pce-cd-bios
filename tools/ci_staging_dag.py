"""Static DAG for the staging executor's parallel mode (Issue #1033).

Resources are tracked at resource level (path/tool/cache level) with an
explicit read (R) vs write (W) distinction: two commands may run in parallel
only when every shared resource is read by both sides. A shared resource
where at least one side writes forces serialisation. Unknown commands and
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
    """Resources a command touches; conflict (with a write) => cannot run in parallel."""
    target = _make_target(command)
    if target in ("build", "test", "test-real-core", "rom-provenance",
                  "dev-release-gate-blocked"):
        # Universal isolators: build rewrites build/ fixtures; test
        # transitively depends on build outputs and its host-test side
        # effects are unproven; test-real-core runs the full integration
        # suite (torn-read risk); rom-provenance --reproduce refuses
        # overwrite; dev-release-gate-blocked runs build_rom
        # --release-gate. None may share a wave. The proof that would
        # suffice to drop `test` from this list: measured per-command
        # write-set snapshots showing `test` writes only an isolated
        # directory disjoint from every other target's write set, plus
        # evidence that its host-test side effects (cwd, env, tmp files)
        # cannot overlap another command's resources.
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
        if target == "check":
            # PROVEN SAFE (supervisor-verified): `check` and
            # `verify-build-diff` share a wave because
            # verify_build_diff.py rebuilds ROMs from sources into unique
            # tempfile.TemporaryDirectory (never reads build/debug,
            # build/release, build/check, or bios-dev) and `check` writes
            # only its own build/check dir; their only shared resources
            # are reads.
            rs.add(_w("tmpdir:check"))
        elif target == "verify-build-diff":
            rs.add(_w("tmpdir:verify-build-diff"))
        elif target == "dev-integration":
            rs.add(_r("build/debug"))  # base ROMs read
            rs.add(_w("read-hazard:dev-integration"))
            rs.add(_w("geargrafx"))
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
    different waves. Also: every wave holding a universal isolator has
    length 1, and resource sets within a wave are pairwise disjoint.
    Returns True or raises AssertionError."""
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
    # universal isolator waves length 1
    for wave in ws:
        for idx in wave:
            if "*" in resource_set(FULL_L3_SEQUENCE[idx], idx):
                assert len(wave) == 1, (
                    f"universal isolator {FULL_L3_SEQUENCE[idx]['make']} "
                    f"shares a wave: {wave}")
    # pairwise resource sets within each wave must not conflict
    for wave in ws:
        rss = [resource_set(FULL_L3_SEQUENCE[idx], idx) for idx in wave]
        for i in range(len(rss)):
            for j in range(i + 1, len(rss)):
                assert not resources_conflict(rss[i], rss[j]), (
                    f"conflicting resources in wave: {rss[i]} & {rss[j]}")
    return True
