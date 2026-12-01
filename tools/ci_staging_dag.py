"""Static DAG for the staging executor's parallel mode (Issue #1033).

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


def resource_set(command, index=0):
    """Resources a command touches; overlap => cannot run in parallel."""
    target = _make_target(command)
    if target in ("build", "test-real-core", "rom-provenance",
                  "dev-release-gate-blocked"):
        # Universal isolators: build rewrites build/ fixtures; test-real-core
        # runs the full integration suite (torn-read risk); rom-provenance
        # --reproduce refuses overwrite; dev-release-gate-blocked runs
        # build_rom --release-gate. None may share a wave.
        return {"*"}
    if target is not None and target in MEASURED_WRITE_SETS:
        rs = set(MEASURED_WRITE_SETS[target])
        if target in ("test", "dev-integration"):
            rs.add("read-hazard:bios-dev-base")
        # Read/write hazard (Makefile L38-40 test-real-core runs
        # `make integration` over tests/integration, some of which read
        # build/debug/bios-dev base ROMs; dev-integration L198+ reads
        # the same base ROM and writes contract-probes/*). Write sets
        # are disjoint (verified), but read hazard is unproven, so keep
        # serial per "resolve ambiguities toward more serial".
        if target in ("test", "test-real-core"):
            rs.add("read-hazard:test/test-real-core")
        if target == "test-real-core":
            rs.add("read-hazard:dev-integration")
        if target == "dev-integration":
            rs.add("read-hazard:test-real-core")
        return rs
    # Unmeasured / unknown: serialise against everything.
    return {"*"}


def waves(commands):
    """Greedy wave grouping: commands with disjoint resource sets share
    a wave; overlapping (or unmeasured) commands start a new wave."""
    result = []
    current = []
    current_resources = set()
    current_universal = False
    for index, command in enumerate(commands):
        rs = resource_set(command, index)
        universal = "*" in rs
        if current and (universal or current_universal or (rs & current_resources)):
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
    # pairwise disjoint resource sets within each wave
    for wave in ws:
        rss = [resource_set(FULL_L3_SEQUENCE[idx], idx) for idx in wave]
        for i in range(len(rss)):
            for j in range(i + 1, len(rss)):
                assert not (rss[i] & rss[j]), (
                    f"overlapping resources in wave: {rss[i]} & {rss[j]}")
    return True
