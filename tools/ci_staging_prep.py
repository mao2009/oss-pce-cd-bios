"""Fixture prep and bare-script normalization for the dev staging path.

Issue #909 (waves 2+3+4): two advisory-path-only render steps shared by
tools/ci_staging_floor.py (effective-plan computation) and the
staging-dev workflow (conditional fixture steps).

1. Bare-script normalization (wave 4): the canonical map pairs L1 script
   entries with the make target that runs them properly (dev-integration
   runs every dev script with its required ``--rom``; the sweeps run
   theirs). The selector renders scripts bare (``["python3",
   "tests/integration/foo.py"]``), which fails at runtime -- argparse
   exits 2 for the missing ``--rom``. Normalization drops a bare entry
   when a co-selected make target covers the same script, otherwise
   renders the orphan through its covering make target. A script with no
   known covering target is reported as an orphan: the floor fails
   closed to full L3 rather than emitting a command that cannot run.
   Coverage is grounded in the Makefile recipes (see the
   ``_RECIPE_COVERAGE`` survey note below); the sweep target is never a
   render target for the non-full script form.

2. Fixture prep table (wave 3): per-command fixture needs. ``setup`` is
   unconditional (the workflow runs it after handoff validation with no
   gate). ``build``/``dev-rom`` are conditional on the union of the
   selected commands' needs. A well-formed entry whose needs are unknown
   (a make target outside the table, an unlisted script path) provisions
   the FULL fixture set (setup+build+dev-rom): over-provisioning only
   costs time, under-provisioning breaks the run. A malformed entry
   (not a dict, unknown keys, non-string target) raises ValueError
   (fail-closed: never guess prep for a command we cannot parse; the
   executor would refuse it later anyway -- catching it here keeps the
   failure before any fixture build).

Advisory path only: nothing here is Required evidence and nothing here
gates a Required check. MODE is never overridden: prep invokes bare
``make <target>`` so the Makefile default (debug) applies.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ci_staging_commands import is_l4_sweep  # noqa: E402 (shared R2-2 contract)

# Scripts each aggregator make target runs with proper arguments,
# surveyed from the Makefile recipes (Issue #909, wave 4):
#   dev-integration runs every geargrafx_dev_*.py + dev_getver_multi_input.py
#     + geargrafx_api.py with --rom build/<MODE>/bios-dev/...;
#   integration runs geargrafx_smoke.py, the reference guards, the mmio
#     traps/preblocks, irq_register, st_bypass and bcdbin (smoke-fixture
#     invocations with their required --rom/--output);
#   dev-sweep runs dev_bcd_full_sweep.py; dev-bcdbin-sweep runs
#     dev_bcdbin_full_sweep.py (positional ROM arg).
# The manual-only L4 sweep (dev-mul16s-sweep --full) is deliberately NOT
# a render target: a bare geargrafx_dev_mul16s.py normalizes through
# dev-integration (the non-full form), never through the gated sweep.
RECIPE_COVERAGE = {
    "dev-integration": frozenset({
        "tests/integration/dev_getver_multi_input.py",
        "tests/integration/geargrafx_api.py",
        "tests/integration/geargrafx_dev_bcd.py",
        "tests/integration/geargrafx_dev_scrsiz.py",
        "tests/integration/geargrafx_dev_ex_irqoff.py",
        "tests/integration/geargrafx_dev_bgon.py",
        "tests/integration/geargrafx_dev_bgoff.py",
        "tests/integration/geargrafx_dev_cos.py",
        "tests/integration/geargrafx_dev_div16s.py",
        "tests/integration/geargrafx_dev_div16u.py",
        "tests/integration/geargrafx_dev_ex_rnd.py",
        "tests/integration/geargrafx_dev_ex_setwrt.py",
        "tests/integration/geargrafx_dev_vdc_addr.py",
        "tests/integration/geargrafx_dev_joyrep.py",
        "tests/integration/geargrafx_dev_joysns.py",
        "tests/integration/geargrafx_dev_mul16s.py",
        "tests/integration/geargrafx_dev_mul16u.py",
        "tests/integration/geargrafx_dev_mul8s.py",
        "tests/integration/geargrafx_dev_mul8u.py",
        "tests/integration/geargrafx_dev_sin.py",
        "tests/integration/geargrafx_dev_sin_cos.py",
        "tests/integration/geargrafx_dev_sqrt.py",
    }),
    "integration": frozenset({
        "tests/integration/geargrafx_bcdbin.py",
        "tests/integration/geargrafx_irq_register.py",
        "tests/integration/geargrafx_mmio1804_preblock.py",
        "tests/integration/geargrafx_mmio1804_trap.py",
        "tests/integration/geargrafx_reference_guard.py",
        "tests/integration/geargrafx_reference_guard_issue173.py",
        "tests/integration/geargrafx_smoke.py",
        "tests/integration/geargrafx_st_bypass.py",
    }),
    "dev-sweep": frozenset({
        "tests/integration/dev_bcd_full_sweep.py",
    }),
    "dev-bcdbin-sweep": frozenset({
        "tests/integration/dev_bcdbin_full_sweep.py",
    }),
}
# Deterministic render order when a script is covered by more than one
# aggregator (today only geargrafx_dev_mul16s.py is double-covered by a
# non-gated target set; the gated sweep is not listed at all).
_RENDER_PREFERENCE = ("dev-integration", "integration",
                      "dev-sweep", "dev-bcdbin-sweep")

_DESCRIPTOR_KEYS = frozenset({"make", "unittest", "suite", "script", "env", "argv"})


def covering_targets(script):
    """Aggregator make targets whose recipe runs ``script`` (possibly empty)."""
    return [target for target in _RENDER_PREFERENCE
            if script in RECIPE_COVERAGE[target]]


def _selected_make_targets(commands):
    """Make targets the command list provisions (raw or rendered form)."""
    targets = set()
    for command in commands:
        if not isinstance(command, dict):
            continue
        target = command.get("make")
        if isinstance(target, str):
            targets.add(target)
        argv = command.get("argv")
        if (isinstance(argv, list) and len(argv) == 2
                and argv[0] == "make" and isinstance(argv[1], str)):
            targets.add(argv[1])
    return targets


def _is_bare_script(command):
    """True iff the entry is a script the executor would run bare.

    Rendered bare form only (``{"script": path, "argv": ["python3",
    path], ...}`` or legacy raw ``{"script": path}``): a script entry
    carrying extra argv fails the shared canonical contract upstream and
    never reaches normalization (floor usability already fell back to L3).
    """
    if not isinstance(command, dict):
        return False
    script = command.get("script")
    if not isinstance(script, str):
        return False
    argv = command.get("argv")
    if argv is None:
        return set(command) <= {"script"}
    return argv == ["python3", script]


def normalize_bare_scripts(commands):
    """Render-time normalization: (commands, orphan_found).

    Drops bare script dupes co-covered by a selected make target,
    renders an uncovered-but-known script through its covering target
    (deduped against already-selected targets), and reports scripts with
    no known covering target via ``orphan_found`` (the caller fails
    closed to full L3 -- a command that cannot run must never be
    emitted). Order-preserving; never touches make/unittest entries.
    """
    selected = _selected_make_targets(commands)
    normalized = []
    seen = set()
    orphan_found = False
    for command in commands:
        if not _is_bare_script(command):
            key = ("other", json.dumps(command, sort_keys=True,
                                       default=repr))
            if key not in seen:
                seen.add(key)
                normalized.append(dict(command) if isinstance(command, dict)
                                  else command)
            continue
        script = command["script"]
        covered = covering_targets(script)
        if any(target in selected for target in covered):
            # Co-covered dupe: the selected target already runs this
            # script with its required arguments; the bare form would
            # only re-run it to an argparse failure.
            continue
        if covered:
            rendered = {"make": covered[0]}
            key = ("make", covered[0])
            selected.add(covered[0])
            if key not in seen:
                seen.add(key)
                normalized.append(rendered)
            continue
        orphan_found = True
        normalized.append(dict(command))
    return normalized, orphan_found


# ---------------------------------------------------------------------------
# Fixture prep table (wave 3).
# ---------------------------------------------------------------------------

# Make targets whose fixture needs are established (Issue #909, waves 3+4).
# Needs are (build, dev_rom); setup is unconditional and not tabulated.
#   build/dev-rom  self-provision their own fixture tree (consume only
#                  setup): prep runs nothing extra for them alone.
#   dev-test / test run host unittest suites whose patterns may read
#             either fixture tree (evidence: test_api_744 reads bios-dev;
#             test_724*/artifact-guard tests read build/ outputs; some
#             tests self-build, some SkipTest, but per-test behavior is
#             not a contract), so both trees are provisioned fail-closed.
#   check family / integration family / *-integration diagnostics run
#             static audits or recipe-bound scripts against the build
#             tree.
#   dev-* targets are enumerated EXPLICITLY below (Issue #909, R4) --
#             no startswith(dev-) heuristic. Every dev-* recipe in the
#             Makefile is audited into exactly one bucket:
#     _DEV_SELF_PROVISION: recipes that read no prebuilt fixture tree
#             (release-gate probes run tools/build_rom.py --release-gate
#             directly; public-dev-gap style self-builds are NOT in this
#             bucket -- only targets proven fixture-free are listed).
#     _DEV_NEEDS_DEV_ONLY: recipes (or their --rom/--mode scripts and
#             tools/build_*.py builders) that read the bios-dev tree --
#             e.g. build_startup/build_cdread/build_cdda/
#             build_reset_entry/build_cdload_exec/build_cdreset/
#             build_dev_boot_internal all take the bios-dev ROM as their
#             base, and every dev-*-integration script reads either a
#             bios-dev ROM or a ROM self-built through a make-dep chain
#             rooted at dev-rom/dev-cdread/dev-cdda -- plus the make-dep
#             chain itself (a dev target depending on dev-rom expects
#             it built first, so prep provides it).
#     _DEV_NEEDS_BOTH: dev targets whose recipes run unittest-pattern
#             probes (either fixture tree may be read -- same rationale
#             as dev-test/test above).
#             dev-mul16s-sweep is listed in _DEV_NEEDS_DEV_ONLY (its
#             recipe needs the bios-dev tree) but is ALSO intercepted
#             first in prep_for: the L4 gate stays there, never here.
#             Non-dev-* dev-family targets (api-entry-integration,
#             slot02-return-integration, public-dev-gap-integration,
#             api-unimplemented-integration, experimental-*) are NOT
#             enumerated: they stay UNKNOWN (full prep, fail-closed
#             over-provision; they never appear in selector plans).
# Anything else well-formed -- a future target, BLOCKED release, clean,
# or any UNKNOWN dev-* (e.g. a future dev-future-smoke that reads the
# smoke tree: the old startswith heuristic would have UNDER-provisioned
# it as dev-only) -- is an UNKNOWN DEP: full setup+build+dev-rom
# (over-provision, never under-provision). A Makefile-grounding test
# pins this: every dev-* recipe in the Makefile must be enumerated.
_SELF_PROVISION = frozenset({
    "build",
    "dev-rom",
})
_BOTH = frozenset({
    "dev-test",
    "test",
})
_STATIC_OR_BUILD_TREE = frozenset({
    "test-real-core",
    "integration",
    "integration-test",
    "host-test",
    "check",
    "verify-build-diff",
    "rom-provenance",
})
_DEV_SELF_PROVISION = frozenset({
    "dev-release-gate",
    "dev-release-gate-blocked",
})
_DEV_NEEDS_BOTH = frozenset({
    "dev-g5-integration",
})
_DEV_NEEDS_DEV_ONLY = frozenset({
    "dev-integration",
    "dev-sweep",
    "dev-bcdbin-sweep",
    "dev-mul16s-sweep",
    "dev-startup",
    "dev-startup-integration",
    "dev-cdread",
    "dev-cdread-integration",
    "dev-synthetic-track-select-integration",
    "dev-cdra-compare",
    "dev-cdload-exec",
    "dev-cdload-exec-integration",
    "dev-boot-internal",
    "dev-boot-internal-integration",
    "dev-boot-transition-integration",
    "dev-ipl-connect-integration",
    "dev-cdreset",
    "dev-cdreset-integration",
    "dev-cdreset-api-integration",
    "dev-adreset-api-integration",
    "dev-cd-base-integration",
    "dev-trace-integration",
    "dev-frame-tracer-cd-integration",
    "dev-cdda",
    "dev-cdda-integration",
    "dev-cdda-scenarios-integration",
    "dev-cdsubq-integration",
    "dev-reset-entry",
    "dev-reset-entry-integration",
    "dev-cd-media-state",
    "dev-cd-media-state-integration",
    "dev-cd-stat-observation-integration",
    "dev-ipl-boot-integration",
    "dev-bios-ipl-loader-integration",
    "dev-g5",
})


def _make_needs(target):
    """(build, dev_rom) for one make target; unknown dep -> (True, True)."""
    if target in _SELF_PROVISION or target in _DEV_SELF_PROVISION:
        return False, False
    if target in _BOTH or target in _DEV_NEEDS_BOTH:
        return True, True
    if target in _STATIC_OR_BUILD_TREE:
        return True, False
    if target in _DEV_NEEDS_DEV_ONLY:
        return False, True
    return True, True


def _command_targets(command):
    """Make target names a single entry provisions (raw or argv form)."""
    found = []
    target = command.get("make")
    if isinstance(target, str) and target:
        found.append(target)
    argv = command.get("argv")
    if (isinstance(argv, list) and len(argv) == 2 and argv[0] == "make"
            and isinstance(argv[1], str) and argv[1]
            and argv[1] not in found):
        found.append(argv[1])
    return found


def prep_for(commands):
    """Fixture prep for an effective command list.

    Returns ``{"setup": True, "build": bool, "dev_rom": bool}``: the
    union of every entry's needs. ``setup`` is always True
    (unconditional after handoff validation). Empty input is zero-prep
    (L0 never reaches the executor; planner-level only). Unittest
    entries need both trees (a host pattern may read either fixture
    tree: fail-closed provisions both). Script entries provision their
    covering aggregator's tree, unknown scripts the full set. Raises
    ValueError on unknown SHAPE (never guess prep for an entry we
    cannot parse).
    """
    if not isinstance(commands, list):
        raise ValueError("prep commands must be a list "
                         "(fail-closed: unknown shape)")
    need_build = False
    need_dev_rom = False
    for command in commands:
        if not isinstance(command, dict):
            raise ValueError(f"prep entry {command!r} is not an object "
                             "(fail-closed: unknown shape)")
        if not set(command) <= _DESCRIPTOR_KEYS or not command:
            raise ValueError(f"prep entry {command!r} carries unknown keys "
                             "(fail-closed: unknown shape)")
        make = command.get("make")
        if make is not None and not (isinstance(make, str) and make):
            raise ValueError(f"prep entry {command!r} has a malformed "
                             "make target (fail-closed: unknown shape)")
        script = command.get("script")
        if script is not None and not (isinstance(script, str) and script):
            raise ValueError(f"prep entry {command!r} has a malformed "
                             "script path (fail-closed: unknown shape)")
        if is_l4_sweep(command):
            # Provisioning only, never gating: the L4 gate stays in
            # validate_handoff/execute. The sweep recipe needs the
            # bios-dev tree (setup+dev-rom, no main build).
            need_dev_rom = True
            continue
        targets = _command_targets(command)
        if targets:
            for target in targets:
                build, dev_rom = _make_needs(target)
                need_build = need_build or build
                need_dev_rom = need_dev_rom or dev_rom
            continue
        if "unittest" in command:
            need_build = True
            need_dev_rom = True
            continue
        if script is not None:
            covered = covering_targets(script)
            if not covered:
                need_build = True
                need_dev_rom = True
            else:
                for target in covered:
                    build, dev_rom = _make_needs(target)
                    need_build = need_build or build
                    need_dev_rom = need_dev_rom or dev_rom
            continue
        if "argv" in command:
            # Well-formed but unresolvable argv (the executor will refuse
            # it loudly later): unknown dep provisions the full set.
            need_build = True
            need_dev_rom = True
            continue
        raise ValueError(f"prep entry {command!r} names no command "
                         "(fail-closed: unknown shape)")
    return {"setup": True, "build": need_build, "dev_rom": need_dev_rom}


def prep_argv_sequence(prep):
    """Make argv sequence for a prep dict: fixture-first, MODE untouched.

    Always ``["make", "setup"]`` first (unconditional), then
    ``["make", "build"]`` and/or ``["make", "dev-rom"]`` per the table.
    No ``MODE=`` override is ever emitted: the Makefile default (debug)
    applies (MODE debug-default). Mirrors the execute-job prep steps.
    """
    sequence = [["make", "setup"]]
    if prep.get("build"):
        sequence.append(["make", "build"])
    if prep.get("dev_rom"):
        sequence.append(["make", "dev-rom"])
    return sequence
