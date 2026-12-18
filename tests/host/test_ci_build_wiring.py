"""Build independence contract (Issues #895/#849, Agent D).

Each test-executing worker builds its own pinned toolchain and fixture
(`make setup` then its own fixture build, in order, before any test step).
Shared build artifacts are deliberately NOT reused across workers: same-SHA
rebuilds are cheap, while a shared artifact would couple evidence to a
single producer and weaken the independent-rebuild checks (static repro,
verify-full handoff re-verification). verify-full rebuilds after the gate
evaluation for the same reason. This test pins that shape so a silent
common-build shortcut cannot slip in; introducing shared artifacts
requires an explicit contract change with guard review.

Worker build inventory (what "its own fixture build" means per job):
- ci.yml workers (host-tests, integration-direct, real-core-shard-*,
  static-release, verify-full): an explicit `make build` step (the smoke
  fixture via tools/build.py). host-tests additionally runs `make dev-rom`;
  the extra build is allowed, the required `make build` must still exist.
- api-source.yml bios-dev-full: an explicit `make dev-rom` command inside
  the "Source inventory ..." step, before the `make dev-*` integration
  targets (each of which re-enters make and re-checks the dev-rom
  prerequisite, so every tested byte is still built in this job).
- core-harness.yml core-harness: an explicit `make dev-rom` step before the
  harness run (the harness script additionally self-assembles its overlay
  from source with the pinned toolchain and verifies the DEV ROM).
- core-harness.yml *-integration jobs: a `make <target>-integration` step
  whose Makefile rule carries a build prerequisite (grounded below against
  the Makefile dependency chain), except ipl-loader-integration whose two
  targets self-build their ROMs inside the test scripts with the pinned
  toolchain (grounded against ca65/ld65 usage in those scripts).
- core-bcdbin.yml bcdbin-core: no make-level build step by design; the
  `geargrafx_bcdbin.py` script assembles its ROM from source with the
  pinned toolchain set up in the same job (implicit internal build,
  grounded below). A future `make build`/`make dev-rom` step here would
  also satisfy the contract; deleting the script's internal assembly
  without adding one must turn this test RED.

What this contract does NOT cover (see also PR #902): a pinned-source
*toolchain* cache (memoizing `make setup` outputs such as cc65/Geargrafx
built from source, keyed by pinned SHAs) only restores toolchain *inputs*.
Every worker still runs `make setup` and then its own fixture build, and
tests only locally-built bytes. A toolchain cache hit must never
substitute for a fixture build step below, and no check here inspects
another branch's cache layout: consistency with PR #902 is by return text
only. This contract forbids shared *fixture* artifacts (prebuilt
.pce/ROM/evidence consumed as test input), not toolchain input caching.

Parsing rules (structured, conditions preserved): checks run on parsed YAML
`steps:` entries (PyYAML, already available per the supervisor fact; no new
dependency), never on raw-text substrings, so a comment-embedded string
such as `# run: make build`, an `echo "make build"` line, or a malformed
key such as `runs: make build` can never satisfy the build gate. Step
`if:` conditions are preserved: an unconditionally skipped step
(`if: false`, `if: ${{ false }}`) contributes no setup/build/test lines, so
a skipped setup or build is RED, never satisfied. A setup/build step with
`continue-on-error: true` is likewise not a gate (a tolerated failure is
not a build). Shell-level suppression is rejected per the current command
shapes: a setup/build/gate command line containing `||`, `&&`, or `;` is
RED (`run: make setup || true` succeeds even when the build fails; no
healthy setup/build/gate line in the current workflows chains commands).
The verify-full gate is verified by content, not by step name: every job in
verify-full's `needs:` must be checked with an exact
`test "${{ needs.X.result }}" = "success"` line in an enabled,
non-tolerated, unsuppressed step before setup (a gate whose run body was
replaced with `true`, given `continue-on-error`, or weakened to
`!= "failure"` is RED). Toolchain input-cache steps (`actions/cache`,
Issue #902) are allowed but input-only: every restored path must be a
SHA256-verified source archive (`*.tar.gz`); a cache restoring `build/`
products is RED. Mutation tests below pin each of those RED cases.

Complementary coverage (cited, not duplicated):
- tests/host/test_host_isolation.py pins the same gate substrings on raw
  text (`_assert_sharded_real_core_gate` asserts every gated
  `test "${{ needs.X.result }}" = "success"`; `dag_problems` pins the
  provenance gate and the gate-before-setup/build order), so a deleted
  gate line is RED there too; those text checks cannot see step-level
  `continue-on-error` or `|| true` on the gate step, which is why this
  module re-verifies the gate structurally (mutation proof for both was
  run during review R3 6102836389).
- tests/host/test_guard_migration_gate.py pins the full-SHA `uses:` shape
  for every workflow (including the cache pin); this module therefore
  checks only the input-only path shape, not the pin.
"""
import ast
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = [
    ".github/workflows/ci.yml",
    ".github/workflows/api-source.yml",
    ".github/workflows/core-harness.yml",
    ".github/workflows/core-bcdbin.yml",
]
MAKEFILE = ROOT / "Makefile"


def _load_jobs(workflow_path):
    """Parsed `jobs:` mapping for one workflow file (structured YAML)."""
    doc = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    jobs = (doc or {}).get("jobs")
    return jobs if isinstance(jobs, dict) else {}


def _normalize_step(raw):
    """Normalize one parsed YAML step mapping into the contract shape.

    Preserves the `if:`/`continue-on-error:` conditions R2-1 requires;
    artifact `name:`/`path:` come from the step's `with:` block (the
    download-artifact contract surface). Non-mapping steps and non-string
    `run:` values are fail-closed (no `run` to match).
    """
    empty = {"name": None, "uses": None, "run": None, "if": None,
             "continue-on-error": None,
             "artifact_name": None, "artifact_path": None}
    if not isinstance(raw, dict):
        return dict(empty)
    with_block = raw.get("with")
    if not isinstance(with_block, dict):
        with_block = {}
    run = raw.get("run")
    if not isinstance(run, str):
        run = None
    art_name = with_block.get("name")
    if not isinstance(art_name, str):
        art_name = raw.get("artifact_name")
    art_path = with_block.get("path")
    if not isinstance(art_path, str):
        art_path = raw.get("artifact_path")
    return {"name": raw.get("name"), "uses": raw.get("uses"), "run": run,
            "if": raw.get("if"),
            "continue-on-error": raw.get("continue-on-error"),
            "artifact_name": art_name, "artifact_path": art_path}


def _workflow_steps(workflow, job):
    """Normalized structured steps for one job (order-preserving)."""
    steps = _load_jobs(workflow).get(job, {}).get("steps") or []
    return [_normalize_step(step) for step in steps]


def _steps_from_text(text):
    """Normalized steps from a YAML `steps:` document (mutation fixtures).

    Parsed with the same PyYAML path as real workflows, so comment-only,
    malformed-key, and quoting mutants behave exactly as they would in a
    workflow file.
    """
    doc = yaml.safe_load(text)
    steps = (doc or {}).get("steps") or []
    return [_normalize_step(step) for step in steps]


_STATIC_SKIP = re.compile(
    r"^\s*(?:\$\{\{\s*false\s*\}\}|false|0|no|off|n)\s*$", re.IGNORECASE)


def _step_enabled(step):
    """True unless the step is unconditionally skipped via `if:`.

    Statically-false conditions (`if: false`, `if: ${{ false }}` and YAML
    falsy spellings) never run, so they contribute nothing to the gate.
    Dynamic conditions (`always()`, `needs.*`, comparisons) cannot be
    evaluated statically and count as enabled (fail-open: the step may run).
    """
    cond = step.get("if")
    if cond is None:
        return True
    if isinstance(cond, bool):
        return cond
    if isinstance(cond, (int, float)):
        return cond != 0
    text = str(cond)
    if not text.strip():
        return False
    return _STATIC_SKIP.match(text) is None


def _step_build_reliable(step):
    """True unless a setup/build failure would be tolerated.

    `continue-on-error: true` on a setup or build step means the job
    proceeds even when the build fails, so such a step cannot satisfy the
    "built in this job" gate.
    """
    coe = step.get("continue-on-error")
    if coe is True:
        return False
    if isinstance(coe, str) and coe.strip().lower() in ("true", "yes", "1"):
        return False
    return True


# Jobs that execute tests or build fixtures (workers + verify-full).
# Guard/publish/scope/advisory jobs are intentionally excluded.
WORKER_JOBS = {
    ".github/workflows/ci.yml": {"host-tests", "integration-direct",
                                 "real-core-shard-0", "real-core-shard-1",
                                 "real-core-shard-2", "real-core-shard-3",
                                 "static-release", "verify-full"},
    ".github/workflows/api-source.yml": {"bios-dev-full"},
    ".github/workflows/core-harness.yml": {"core-harness",
                                           "dev-boot-internal-integration",
                                           "dev-boot-transition-integration",
                                           "experimental-bios-boot-integration",
                                           "dev-ipl-boot-integration",
                                           "ipl-loader-integration",
                                           "dev-bios-ipl-loader-integration",
                                           "synthetic-track-select-integration"},
    ".github/workflows/core-bcdbin.yml": {"bcdbin-core"},
}

_SETUP_PAT = r"make\s+setup(?:\s|$)"
_MAKE_BUILD_PAT = r"make\s+build(?:\s|$)"
_MAKE_DEV_ROM_PAT = r"make\s+dev-rom(?:\s|$)"
# Test execution: sharded runners/aggregate, host unit discovery, real-core
# scripts, or make-driven integration targets. `make dev-rom` is a build,
# never a test (excluded via negative lookahead); pre-build static checks
# (contracts.py, --check-source) match here but only count when they appear
# *after* the build step.
_CI_TEST_PAT = r"(?:ci_sharding\.py\s+(?:run-|aggregate)|-m\s+unittest|geargrafx_)"
_DEV_TEST_PAT = (r"(?:-m\s+unittest|geargrafx_|contracts\.py|build_rom\.py|"
                 r"make\s+dev-(?!rom(?:\s|$))[\w-]+|make\s+(?:check|integration"
                 r"|mpr-bank-probe|ipl-loader-integration|experimental-[\w-]+"
                 r"|dev-release-gate\S*|test-real-core)(?:\s|$))")
_HARNESS_TEST_PAT = r"(?:geargrafx_|make\s+[\w-]*integration(?:\s|$)|make\s+mpr-bank-probe(?:\s|$))"
_BCDBIN_TEST_PAT = r"geargrafx_bcdbin\.py"

# Per-worker build expectations: every pattern must match a real shell
# command after `make setup`; `make_targets` are additionally grounded
# against the Makefile prerequisite chain, `self_build_scripts` against
# in-script pinned-toolchain assembly.
BUILD_REQUIREMENTS = {
    ".github/workflows/ci.yml": {
        "default": {"build": [_MAKE_BUILD_PAT], "test": _CI_TEST_PAT,
                    "make_targets": [], "self_build_scripts": []},
    },
    ".github/workflows/api-source.yml": {
        "bios-dev-full": {"build": [_MAKE_DEV_ROM_PAT], "test": _DEV_TEST_PAT,
                          "make_targets": [], "self_build_scripts": []},
    },
    ".github/workflows/core-harness.yml": {
        "core-harness": {"build": [_MAKE_DEV_ROM_PAT],
                         "test": _HARNESS_TEST_PAT,
                         "make_targets": [], "self_build_scripts": []},
        "dev-boot-internal-integration": {
            "build": [r"make\s+dev-boot-internal-integration(?:\s|$)"],
            "test": _HARNESS_TEST_PAT,
            "make_targets": ["dev-boot-internal-integration"],
            "self_build_scripts": []},
        "dev-boot-transition-integration": {
            "build": [r"make\s+dev-boot-transition-integration(?:\s|$)"],
            "test": _HARNESS_TEST_PAT,
            "make_targets": ["dev-boot-transition-integration"],
            "self_build_scripts": []},
        "experimental-bios-boot-integration": {
            "build": [r"make\s+experimental-bios-boot-integration(?:\s|$)"],
            "test": _HARNESS_TEST_PAT,
            "make_targets": ["experimental-bios-boot-integration"],
            "self_build_scripts": []},
        "dev-ipl-boot-integration": {
            "build": [r"make\s+dev-ipl-boot-integration(?:\s|$)"],
            "test": _HARNESS_TEST_PAT,
            "make_targets": ["dev-ipl-boot-integration"],
            "self_build_scripts": []},
        "ipl-loader-integration": {
            "build": [r"make\s+mpr-bank-probe(?:\s|$)",
                      r"make\s+ipl-loader-integration(?:\s|$)"],
            "test": _HARNESS_TEST_PAT,
            "make_targets": [],
            "self_build_scripts": [
                "tests/integration/geargrafx_mpr_bank_probe.py",
                "tests/integration/geargrafx_ipl_loader.py"]},
        "dev-bios-ipl-loader-integration": {
            "build": [r"make\s+dev-bios-ipl-loader-integration(?:\s|$)"],
            "test": _HARNESS_TEST_PAT,
            "make_targets": ["dev-bios-ipl-loader-integration"],
            "self_build_scripts": []},
        "synthetic-track-select-integration": {
            "build": [r"make\s+dev-synthetic-track-select-integration(?:\s|$)"],
            "test": _HARNESS_TEST_PAT,
            "make_targets": ["dev-synthetic-track-select-integration"],
            "self_build_scripts": []},
    },
    ".github/workflows/core-bcdbin.yml": {
        "bcdbin-core": {"build": [_BCDBIN_TEST_PAT], "test": _BCDBIN_TEST_PAT,
                        "make_targets": [],
                        "self_build_scripts": [
                            "tests/integration/geargrafx_bcdbin.py"]},
    },
}

# Makefile targets that (transitively) provide a locally-built fixture.
BUILD_ROOTS = {"build", "dev-rom"}


def _requirement(workflow, job):
    table = BUILD_REQUIREMENTS[workflow]
    return table.get(job, table.get("default"))


def _code_lines(body):
    """Shell code lines of a `run:` body: full-line comments dropped.

    Comment-embedded strings (`# run: make build`) therefore never satisfy
    the build gate; inline trailing comments are harmless because command
    matching is anchored at command position (see `_cmd_present`).
    """
    lines = []
    for line in (body or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(line)
    return lines


def _cmd_present(line, pattern):
    """True when `pattern` matches at shell command position.

    `echo "make build"` / `printf ...` lines are ignored so quoted
    build strings cannot satisfy the gate; otherwise the match must start
    the line or follow a command separator (`;`, `&`, `|`, `(`, `{`, `/`
    for script paths such as `python3 tests/.../geargrafx_x.py`).
    """
    stripped = line.strip()
    if (not stripped or stripped.startswith("#")
            or stripped.startswith("echo ")
            or stripped.startswith("echo\"")
            or stripped.startswith("printf ")):
        return False
    return re.search(r"(?:^|[\s;&|({/])" + pattern, line) is not None


# Shell-level failure suppression (R3 6102836389a): `run: make setup ||
# true` (or `&&`/`;` chaining) succeeds even when the build fails, and the
# `continue-on-error` screen above cannot see it. Per the current workflow
# command shapes every setup/build/gate line is a single command containing
# none of `||`, `&&`, `;` (the one single-pipe `| tee` capture on an
# integration build/test line runs under `set -euo pipefail`, so a failure
# still fails the step and stays allowed here). Any of those three tokens on
# a setup/build/gate command line is therefore RED. This is deliberately
# not a shell interpreter: evasions outside these tokens are out of scope.
_SUPPRESSED_TOKENS = ("||", "&&", ";")


def _line_suppressed(line):
    """True when a command line chains past its own failure."""
    return any(token in line for token in _SUPPRESSED_TOKENS)


def _cmd_reliable(line, pattern):
    """True when `pattern` matches at command position without suppression."""
    return _cmd_present(line, pattern) and not _line_suppressed(line)


def _setup_build_test_ok(steps, build_patterns, test_pat):
    """Setup/build/test contract on structured steps (order + conditions).

    Requires `make setup` at command position in an enabled, reliable,
    unsuppressed line, every build pattern after it in an enabled,
    reliable, unsuppressed line (in order, so a deleted build, a
    build-before-setup reorder, a skipped (`if: false`) setup/build, a
    `continue-on-error` setup/build, or a `make setup || true` /
    `make build || true` shell suppression fails), and a test command at
    or after the final build line (same-line build+test, e.g.
    `make dev-ipl-boot-integration` or a self-building script invocation,
    satisfies `<=`; a test that only precedes the build does not).
    """
    flat = []
    for step in steps:
        if not _step_enabled(step) or step.get("run") is None:
            continue
        reliable = _step_build_reliable(step)
        for line in _code_lines(step["run"]):
            flat.append((line, reliable))
    try:
        setup_idx = next(i for i, (line, reliable) in enumerate(flat)
                         if reliable and _cmd_reliable(line, _SETUP_PAT))
    except StopIteration:
        return False
    cursor = setup_idx
    for pattern in build_patterns:
        try:
            cursor = next(i for i in range(cursor + 1, len(flat))
                          if flat[i][1]
                          and _cmd_reliable(flat[i][0], pattern))
        except StopIteration:
            return False
    return any(_cmd_reliable(line, test_pat) for line, _ in flat[cursor:])


def _verify_full_gate_order_ok(steps):
    """verify-full evaluates gates before its independent rebuild.

    Structured equivalent of the old raw-text index check: the "sharded
    gates" gate step, then `make setup`, then `make build`, in step order
    (a gate that exists only as a `#` comment is not a step and fails).
    Setup/build must be enabled, reliable, and unsuppressed, as in
    `_setup_build_test_ok`. Gate *content* (that the gate really checks
    every need with failure propagation) is verified separately by
    `_verify_full_gate_checks_ok`; this function pins only the order.
    """
    live = [step for step in steps if _step_enabled(step)]
    gate_idx = next(
        (i for i, step in enumerate(live)
         if "sharded gates" in (step.get("name") or "")),
        None)
    if gate_idx is None:
        return False
    flat = []
    for pos, step in enumerate(live):
        if step.get("run") is None:
            continue
        reliable = _step_build_reliable(step)
        for line in _code_lines(step["run"]):
            flat.append((pos, line, reliable))
    try:
        setup_pos = next(
            pos for pos, line, reliable in flat
            if reliable and pos > gate_idx
            and _cmd_reliable(line, _SETUP_PAT))
    except StopIteration:
        return False
    try:
        next(pos for pos, line, reliable in flat
             if reliable and pos > setup_pos
             and _cmd_reliable(line, _MAKE_BUILD_PAT))
    except StopIteration:
        return False
    return True


# The gate must really check every need with failure propagation (R3
# 6102836389b, R4 6102962827): the operator must be exactly `= "success"`
# (`!= "failure"` passes on skipped/cancelled, so a weakened comparison is
# RED), the check lines must sit in enabled, non-tolerated
# (`continue-on-error`-free), unsuppressed steps strictly before the setup
# step, and every pre-setup `run:` code line must be either an exact gate
# check or an explicitly safe `set` line (a gate whose run body was replaced
# with `true`, weakened to `!=`, suppressed, skipped, moved after setup, or
# padded with an in-body propagation killer such as `set +e` + trailing
# `true` covers nothing and is RED). Coverage is fail-closed on the job's
# own `needs:`: adding a need without gating on it is RED; extra checks are
# allowed. This is not a shell interpreter: only the exact `test` shape
# below plus the enumerated safe `set` shapes pass; any other executable
# statement in the gate window is RED.
_GATE_CHECK_RE = re.compile(
    r"^\s*test\s+\"\$\{\{\s*needs\.([\w-]+)\.result\s*\}\}\""
    r"\s*=\s*\"success\"\s*(?:#.*)?$")


# Explicitly safe gate-window `set` lines (R4 6102962827). These enforce
# (never relax) real failure propagation: `errexit` (`-e`) fails the step on
# the first failing `test`, `pipefail` fails it on a piped failure. Any
# other executable statement in the gate window -- notably `set +e`,
# `set +o <opt>`, bare `true`/`:`/`exit 0`/`echo`, or any chaining outside
# the exact `test` shape above -- masks a failing gate and is RED. Only the
# enumerated shapes pass; this is deliberately not a shell interpreter.
_GATE_SAFE_SET_RE = re.compile(
    r"^\s*set\s+(?:-euo\s+pipefail|-eu|-e|-o\s+errexit|-o\s+pipefail)"
    r"\s*(?:#.*)?$")


def _verify_full_gate_checks_ok(steps, required_needs):
    """True when every need is gated with `= "success"` before setup."""
    setup_pos = None
    flat = []
    for pos, step in enumerate(steps):
        if not _step_enabled(step) or step.get("run") is None:
            continue
        reliable = _step_build_reliable(step)
        for line in _code_lines(step["run"]):
            flat.append((pos, line, reliable))
            if (setup_pos is None and reliable
                    and _cmd_reliable(line, _SETUP_PAT)):
                setup_pos = pos
    if setup_pos is None:
        return False
    checked = set()
    for pos, line, reliable in flat:
        if pos >= setup_pos:
            continue
        # Gate window must preserve real failure propagation (R4
        # 6102962827): an unreliable (continue-on-error) pre-setup run
        # step, a chained/suppressed line, or any executable statement
        # outside the safe gate form masks a failing `test` and is RED.
        if not reliable:
            return False
        if _line_suppressed(line):
            return False
        match = _GATE_CHECK_RE.match(line)
        if match:
            checked.add(match.group(1))
            continue
        if _GATE_SAFE_SET_RE.match(line):
            continue
        return False
    return set(required_needs) <= checked


def _cache_steps_input_only(steps):
    """True when every `actions/cache` step restores only source inputs.

    Issue #902 fixed shape: the toolchain input cache holds only the
    SHA256-verified source archives (`*.tar.gz` inputs to tools/setup.py),
    so a cache hit still verifies checksums and rebuilds from source. A
    cache step carrying a `run:` body, restoring no path, or restoring any
    non-archive path (notably a `build/`/evidence product, i.e. shared
    fixture bytes) is RED; jobs without cache steps pass vacuously.
    Unconditionally skipped (`if: false`) steps never run and contribute
    nothing. The full-SHA `uses:` pin is owned by
    test_guard_migration_gate and is not re-checked here.
    """
    live = [step for step in steps if _step_enabled(step)]
    for step in live:
        if "actions/cache" not in (step.get("uses") or ""):
            continue
        if step.get("run") is not None:
            return False
        path = step.get("artifact_path")
        if not isinstance(path, str) or not path.strip():
            return False
        lines = [line.strip() for line in path.splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        if not lines:
            return False
        for line in lines:
            if not line.endswith(".tar.gz"):
                return False
            if ("build/" in line or line.startswith("intermediate")
                    or ".intake" in line):
                return False
    return True


def _make_rule_deps(target):
    text = MAKEFILE.read_text(encoding="utf-8")
    deps = []
    for line in text.splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+):(.*)$", line)
        if match and match.group(1) == target:
            raw = match.group(2).split("#", 1)[0]
            deps.extend(raw.split())
    return deps


def _reaches_local_build(target):
    """True when the Makefile prerequisite chain reaches a build root."""
    seen = set()
    stack = [target]
    while stack:
        current = stack.pop()
        if current in BUILD_ROOTS:
            return True
        if current in seen:
            continue
        seen.add(current)
        stack.extend(_make_rule_deps(current))
    return False


def _script_self_builds(path):
    """True when a script really assembles ROM bytes via the pinned toolchain.

    AST-grounded against the actual call structure shared by the three
    target scripts (`geargrafx_mpr_bank_probe.py`, `geargrafx_ipl_loader.py`,
    `geargrafx_bcdbin.py`): executable code must call `executable("ca65")`
    AND `executable("ld65")` (resolving the pinned tools) AND invoke
    `subprocess.run(...)` (performing the assembly). Bare comments,
    docstrings, and unused string literals (`x = "ca65"`) are not calls and
    never satisfy this gate; an unparseable script is fail-closed (False).
    No new engines: stdlib `ast` only.
    """
    try:
        text = (ROOT / path).read_text(encoding="utf-8")
    except OSError:
        return False
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    saw_ca65 = saw_ld65 = saw_runner = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == "executable":
            for arg in node.args:
                if isinstance(arg, ast.Constant) and arg.value == "ca65":
                    saw_ca65 = True
                elif isinstance(arg, ast.Constant) and arg.value == "ld65":
                    saw_ld65 = True
        elif (isinstance(func, ast.Attribute)
                and func.attr in ("run", "call", "check_call",
                                  "check_output", "Popen")
                and isinstance(func.value, ast.Name)
                and func.value.id == "subprocess"):
            saw_runner = True
    return saw_ca65 and saw_ld65 and saw_runner


def _download_steps(steps):
    return [step for step in steps
            if step.get("uses") and "download-artifact" in step["uses"]]


def _plain_worker_no_foreign(steps):
    """Plain workers test only what they built: no downloads at all.

    The scan covers every enabled step in the whole job (not just the
    pre-build prefix), so a post-build, pre-test `download-artifact`
    overwrite fails the gate. Unconditionally skipped (`if: false`) steps
    never run and contribute nothing.
    """
    live = [step for step in steps if _step_enabled(step)]
    if _download_steps(live):
        return False
    for step in live:
        for line in _code_lines(step.get("run") or ""):
            if ("download-artifact" in line or ".intake" in line
                    or "intermediate-shard" in line):
                return False
    return True


def _verify_full_handoff_ok(steps):
    """verify-full's legitimate evidence handoff (and only that).

    Allowed: `intermediate-shard-*` evidence downloads into `.intake-shard-*`
    dirs *after* the local rebuild, consumed by `aggregate` alongside the
    locally-built `--smoke-rom/--static-rom build/...` ROMs, plus the
    byte-identical `.json` evidence restore into `build/debug/`.
    Forbidden: any download targeting `build/` or `intermediate/`, any
    `.intake` -> `build/` copy carrying `.pce` bytes (a worker's
    independently-built fixture must never be replaced by an external
    artifact), and any other artifact name/path shape. Only enabled steps
    count: a skipped download neither satisfies nor violates the handoff.
    """
    live = [step for step in steps if _step_enabled(step)]
    flat = []
    for step in live:
        if step.get("run") is None:
            continue
        flat.extend(_code_lines(step["run"]))
    try:
        build_idx = next(i for i, line in enumerate(flat)
                         if _cmd_present(line, _MAKE_BUILD_PAT))
    except StopIteration:
        return False
    step_of_line = []
    for idx, step in enumerate(live):
        if step.get("run") is None:
            continue
        step_of_line.extend([idx] * len(_code_lines(step["run"])))
    build_step = step_of_line[build_idx] if step_of_line else 0
    downloads = _download_steps(live)
    if not downloads:
        return False
    for pos, step in enumerate(live):
        if step not in downloads:
            continue
        if pos <= build_step:
            return False
        if not re.match(r"^intermediate-shard-[\w.\-]+-"
                        r"\$\{\{\s*github\.sha\s*\}\}$",
                        step.get("artifact_name") or ""):
            return False
        path = step.get("artifact_path") or ""
        if not path.startswith(".intake-shard-"):
            return False
        if "build/" in path or path.startswith("intermediate"):
            return False
    if not any("aggregate" in line and ".intake-shard-" in line
               and ("--smoke-rom build/" in line
                    or "--static-rom build/" in line)
               for line in flat):
        return False
    for line in flat:
        if (".intake" in line and "build/" in line and ".pce" in line
                and re.search(r"(?:^|[\s;&|({])"
                              r"(?:sudo\s+)?(cp|mv|rsync)\b", line)):
            return False
    return True


class BuildIndependenceTests(unittest.TestCase):
    def test_workers_build_before_test(self):
        # verify-full evaluates gates before setup by design (covered by
        # the structured gate-order test below); every other worker sets
        # up first.
        for workflow, jobs in WORKER_JOBS.items():
            available = _load_jobs(workflow)
            for name in jobs:
                if name == "verify-full":
                    continue
                with self.subTest(workflow=workflow, job=name):
                    self.assertIn(name, available)
                    req = _requirement(workflow, name)
                    steps = _workflow_steps(workflow, name)
                    self.assertTrue(
                        _setup_build_test_ok(
                            steps, req["build"], req["test"]),
                        f"{name}: make setup, then its fixture build "
                        f"({req['build']}), then a test step, in order")

    def test_worker_build_methods_are_grounded(self):
        # The per-worker inventory above is not free text: make-driven
        # builds must resolve through the Makefile prerequisite chain to a
        # local build root, and script-internal builds must assemble ROM
        # bytes with the pinned toolchain (ca65/ld65) in the same job.
        self.assertTrue(MAKEFILE.exists())
        for target in ("setup", "build", "dev-rom"):
            with self.subTest(target=target):
                self.assertIn(
                    target,
                    re.findall(r"(?m)^([A-Za-z0-9_.-]+):",
                               MAKEFILE.read_text(encoding="utf-8")))
        for workflow, jobs in WORKER_JOBS.items():
            for name in jobs:
                req = _requirement(workflow, name)
                for target in req["make_targets"]:
                    with self.subTest(kind="makefile", job=name,
                                      target=target):
                        self.assertTrue(
                            _reaches_local_build(target),
                            f"{target} must reach a local build root")
                for script in req["self_build_scripts"]:
                    with self.subTest(kind="self-build", job=name,
                                      script=script):
                        self.assertTrue(
                            _script_self_builds(script),
                            f"{script} must assemble ROM bytes in-job")

    def test_verify_full_rebuilds_after_gates(self):
        # Structured gate order: the sharded-gates evaluation step precedes
        # `make setup`, which precedes `make build` (comments cannot satisfy
        # any position; see the mutation test below).
        steps = _workflow_steps(".github/workflows/ci.yml", "verify-full")
        self.assertTrue(steps)
        self.assertTrue(
            _verify_full_gate_order_ok(steps),
            "verify-full must evaluate sharded gates before make "
            "setup, then make build")

    def test_verify_full_gate_checks_all_needs(self):
        # Gate content, not just gate order/name: every job in
        # verify-full's `needs:` must be checked with an exact
        # `test "${{ needs.X.result }}" = "success"` line in an enabled,
        # non-tolerated, unsuppressed step before setup (RED cases live in
        # the content-mutation test below).
        jobs = _load_jobs(".github/workflows/ci.yml")
        needs = jobs["verify-full"].get("needs") or []
        self.assertTrue(needs)
        steps = _workflow_steps(".github/workflows/ci.yml", "verify-full")
        self.assertTrue(
            _verify_full_gate_checks_ok(steps, needs),
            "verify-full must gate every need with = \"success\" "
            "before setup")

    def test_toolchain_cache_is_input_only_when_present(self):
        # Issue #902: the pinned toolchain input cache is allowlisted, but
        # input-only. Every `actions/cache` step in a worker job must
        # restore only SHA256-verified source archives (`*.tar.gz`); a
        # cache restoring `build/`/evidence products (shared fixture bytes)
        # is RED. Jobs without cache steps pass vacuously, so this tree
        # (no cache steps) and latest-main (input-cache steps) both pass.
        for workflow, jobs in WORKER_JOBS.items():
            for name in jobs:
                with self.subTest(workflow=workflow, job=name):
                    self.assertTrue(
                        _cache_steps_input_only(
                            _workflow_steps(workflow, name)),
                        f"{name}: a toolchain cache may only restore "
                        "source inputs, never built products")
        healthy = [{
            "name": "Restore pinned toolchain input cache",
            "uses": "actions/cache@d4323d4df104b026a6aa633fdb11d772"
                      "146be0bf",
            "run": None, "if": None, "continue-on-error": None,
            "artifact_name": None,
            "artifact_path": (
                "/tmp/oss-pce-cd-bios-tools-*/cc65-*.tar.gz\n"
                "/tmp/oss-pce-cd-bios-tools-*/geargrafx-*.tar.gz\n"
                "/tmp/oss-pce-cd-bios-tools-*/actionlint-*.tar.gz"),
        }]
        self.assertTrue(_cache_steps_input_only(healthy))
        product = [dict(
            healthy[0], artifact_path="build/debug")]
        self.assertFalse(_cache_steps_input_only(product))
        archive_dir = [dict(
            healthy[0],
            artifact_path="/tmp/oss-pce-cd-bios-tools-*/cc65-*.tar\n"
                            "/tmp/oss-pce-cd-bios-tools-*/bin/")]
        self.assertFalse(_cache_steps_input_only(archive_dir))
        mixed_body = [dict(healthy[0], run="make setup")]
        self.assertFalse(_cache_steps_input_only(mixed_body))

    def test_no_shared_build_artifact_is_consumed(self):
        # No worker downloads a prebuilt fixture: every tested byte is
        # built in the job that tests it (plus the independent verify-full
        # rebuild). verify-full's shard-evidence downloads are the single
        # allowlisted exception (checked structurally, not by prefix
        # slice): evidence JSON into `.intake-shard-*` dirs, consumed by
        # `aggregate` next to the locally-built ROMs. A common-build
        # design must update this contract.
        for workflow, jobs in WORKER_JOBS.items():
            for name in jobs:
                with self.subTest(workflow=workflow, job=name):
                    steps = _workflow_steps(workflow, name)
                    if name == "verify-full":
                        self.assertTrue(
                            _verify_full_handoff_ok(steps),
                            "verify-full may only hand over shard evidence, "
                            "never a prebuilt fixture")
                    else:
                        self.assertTrue(
                            _plain_worker_no_foreign(steps),
                            f"{name} must test only what it built: no "
                            "downloaded fixture anywhere in the job")

    def test_build_contract_mutations(self):
        # R2-1 mutation guard: each mutant must be RED (False); only the
        # canonical shape is GREEN (True). Fixtures are parsed with the
        # same PyYAML path as real workflows, so a comment-embedded build,
        # a malformed key, a skipped (`if: false`) or tolerated
        # (`continue-on-error`) setup/build, a shell-suppressed
        # (`|| true`, `&&`, `;`) setup/build, and a quoted echo string
        # cannot satisfy the gate.
        build = [_MAKE_BUILD_PAT]
        canon = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    run: make build\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertTrue(_setup_build_test_ok(
            canon, build, _CI_TEST_PAT))
        deleted = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            deleted, build, _CI_TEST_PAT))
        wrong_order = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n"
            "  - name: build\n"
            "    run: make build\n")
        self.assertFalse(_setup_build_test_ok(
            wrong_order, build, _CI_TEST_PAT))
        build_before_setup = _steps_from_text(
            "steps:\n"
            "  - name: build\n"
            "    run: make build\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            build_before_setup, build, _CI_TEST_PAT))
        setup_skipped = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    if: false\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    run: make build\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            setup_skipped, build, _CI_TEST_PAT))
        build_skipped = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    if: ${{ false }}\n"
            "    run: make build\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            build_skipped, build, _CI_TEST_PAT))
        build_tolerated = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    continue-on-error: true\n"
            "    run: make build\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            build_tolerated, build, _CI_TEST_PAT))
        setup_tolerated = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    continue-on-error: true\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    run: make build\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            setup_tolerated, build, _CI_TEST_PAT))
        setup_suppressed = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup || true\n"
            "  - name: build\n"
            "    run: make build\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            setup_suppressed, build, _CI_TEST_PAT))
        build_suppressed = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    run: make build || true\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            build_suppressed, build, _CI_TEST_PAT))
        build_chained = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    run: make build; true\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            build_chained, build, _CI_TEST_PAT))
        build_anded = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    run: make build && true\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            build_anded, build, _CI_TEST_PAT))
        comment_only = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  # - name: build\n"
            "  #   run: make build\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            comment_only, build, _CI_TEST_PAT))
        malformed = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    runs: make build\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            malformed, build, _CI_TEST_PAT))
        echo_string = _steps_from_text(
            "steps:\n"
            "  - name: setup\n"
            "    run: make setup\n"
            "  - name: build\n"
            "    run: echo \"make build\"\n"
            "  - name: test\n"
            "    run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            echo_string, build, _CI_TEST_PAT))
        # Makefile grounding is load-bearing for implicit builds:
        # `mpr-bank-probe` has no build prerequisite (its script
        # self-builds instead), so the chain check must be RED for it.
        self.assertFalse(_reaches_local_build("mpr-bank-probe"))
        self.assertTrue(_reaches_local_build(
            "dev-boot-internal-integration"))
        self.assertTrue(_script_self_builds(
            "tests/integration/geargrafx_mpr_bank_probe.py"))

    def test_verify_full_gate_order_mutations(self):
        # The gate evaluation must be a real step before the rebuild: a
        # gate that exists only as a `#` comment (or is missing, or runs
        # after setup) is RED; the canonical gate-setup-build order is
        # GREEN.
        gate_comment_only = _steps_from_text(
            "steps:\n"
            "  # Require all sharded gates to succeed\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_order_ok(gate_comment_only))
        gate_after_setup = _steps_from_text(
            "steps:\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: test x = success\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_order_ok(gate_after_setup))
        gate_setup_build = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: test x = success\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertTrue(
            _verify_full_gate_order_ok(gate_setup_build))

    def test_verify_full_gate_content_mutations(self):
        # R3 6102836389b + R4 6102962827: the gate must REALLY check
        # required needs.result lines with failure propagation, and every
        # pre-setup run line must be either an exact gate check or an
        # explicitly safe `set` line. A gate whose run body was replaced
        # with `true`, that tolerates failure, that drops a need, that
        # weakens `=` to `!=`, that suppresses a line, that disables
        # errexit (`set +e`) with a trailing `true`, that carries a
        # mid-gate propagation killer, that appends any other executable
        # statement, that is skipped, or whose checks moved after setup is
        # RED; the canonical gate and explicitly safe `set` headers are
        # GREEN. Fixtures use a two-need job to stay readable; the
        # all-needs GREEN case runs against the real workflow above.
        needs = ["scope", "host-tests"]
        canon = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = \"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertTrue(_verify_full_gate_checks_ok(canon, needs))
        gate_true = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: true\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(_verify_full_gate_checks_ok(gate_true, needs))
        gate_tolerated = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    continue-on-error: true\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_checks_ok(gate_tolerated, needs))
        dropped_need = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: test \"${{ needs.scope.result }}\" = \"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_checks_ok(dropped_need, needs))
        weakened = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" != \"failure\"\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(_verify_full_gate_checks_ok(weakened, needs))
        suppressed = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" = \"success\" "
            "|| true\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(_verify_full_gate_checks_ok(suppressed, needs))
        gate_skipped = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    if: false\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = \"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_checks_ok(gate_skipped, needs))
        moved_after_setup = _steps_from_text(
            "steps:\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = \"success\"\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_checks_ok(moved_after_setup, needs))
        # R4 6102962827: in-body propagation killers are RED even though
        # all needs.result lines are present. `set +e` disables errexit so
        # a failing `test` no longer fails the step, and the trailing
        # `true` makes the masked failure exit 0.
        killer_set_e_true = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      set +e\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "      true\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_checks_ok(killer_set_e_true, needs))
        mid_gate_killer = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      set +e\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_checks_ok(mid_gate_killer, needs))
        trailing_true = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "      true\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_checks_ok(trailing_true, needs))
        extra_echo = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "      echo done\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertFalse(
            _verify_full_gate_checks_ok(extra_echo, needs))
        # Explicitly safe `set` headers preserve propagation and stay
        # GREEN; full-line comments are already dropped by `_code_lines`.
        safe_strict = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      set -euo pipefail\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertTrue(_verify_full_gate_checks_ok(safe_strict, needs))
        safe_pipefail = _steps_from_text(
            "steps:\n"
            "  - name: Require all sharded gates to succeed\n"
            "    run: |\n"
            "      set -o pipefail\n"
            "      test \"${{ needs.scope.result }}\" = \"success\"\n"
            "      test \"${{ needs.host-tests.result }}\" = "
            "\"success\"\n"
            "  - name: Prepare pinned tools from source\n"
            "    run: make setup\n"
            "  - name: Build original HuCARD fixture\n"
            "    run: make build\n")
        self.assertTrue(
            _verify_full_gate_checks_ok(safe_pipefail, needs))

    def test_self_build_grounding_mutations(self):
        # R2-2 mutation guard: the AST call-structure gate accepts the
        # actual assembly shape of all three target scripts and rejects
        # comment-only, docstring-only, and unused-string-only mutants.
        for script in ("tests/integration/geargrafx_mpr_bank_probe.py",
                       "tests/integration/geargrafx_ipl_loader.py",
                       "tests/integration/geargrafx_bcdbin.py"):
            with self.subTest(script=script):
                self.assertTrue(_script_self_builds(script))
        import tempfile
        mutants = {
            "comment-only": "# assembles ROM bytes with ca65 and ld65\n",
            "docstring-only": '"""Assembles ROM bytes with ca65 and ld65."""\n',
            "unused-strings": 'CA65 = "ca65"\nLD65 = "ld65"\n',
            "no-runner": ('from environment import executable\n'
                          'CA65 = executable("ca65")\n'
                          'LD65 = executable("ld65")\n'),
            "no-linker": ('import subprocess\n'
                          'from environment import executable\n'
                          'subprocess.run([executable("ca65"), "a.s"])\n'),
        }
        with tempfile.TemporaryDirectory(
                prefix="pce-self-build-mutants-") as tmp:
            for label, source in mutants.items():
                with self.subTest(mutant=label):
                    probe = Path(tmp) / f"{label.replace('-', '_')}.py"
                    probe.write_text(source, encoding="utf-8")
                    self.assertFalse(_script_self_builds(str(probe)))

    def test_artifact_contract_mutations(self):
        # B2 mutation guard: a post-build pre-test download overwrite of a
        # worker fixture must be RED; the canonical verify-full evidence
        # handoff must stay GREEN; fixture-shaped variants must be RED.
        evil_worker = [
            {"name": "setup", "uses": None, "run": "make setup",
             "artifact_name": None, "artifact_path": None},
            {"name": "build", "uses": None, "run": "make build",
             "artifact_name": None, "artifact_path": None},
            {"name": "fetch", "uses": "actions/download-artifact@v4",
             "run": None, "artifact_name": "prebuilt-fixture-${{ github.sha }}",
             "artifact_path": "build/debug"},
            {"name": "test", "uses": None,
             "run": "python3 tools/ci_sharding.py run-host",
             "artifact_name": None, "artifact_path": None},
        ]
        self.assertFalse(_plain_worker_no_foreign(evil_worker))
        canonical_handoff = [
            {"name": "setup", "uses": None, "run": "make setup",
             "artifact_name": None, "artifact_path": None},
            {"name": "build", "uses": None, "run": "make build",
             "artifact_name": None, "artifact_path": None},
            {"name": "dl", "uses": "actions/download-artifact@v4",
             "run": None,
             "artifact_name": "intermediate-shard-host-${{ github.sha }}",
             "artifact_path": ".intake-shard-host"},
            {"name": "aggregate", "uses": None,
             "run": ("python3 tools/ci_sharding.py aggregate --evidence "
                     ".intake-shard-host/evidence.json "
                     "--smoke-rom build/debug/smoke-test-not-bios.pce"),
             "artifact_name": None, "artifact_path": None},
            {"name": "restore", "uses": None,
             "run": ("cp .intake-shard-direct/geargrafx-evidence.json "
                     "build/debug/geargrafx-evidence.json"),
             "artifact_name": None, "artifact_path": None},
        ]
        self.assertTrue(_verify_full_handoff_ok(canonical_handoff))
        fixture_shaped = [
            dict(canonical_handoff[0]),
            dict(canonical_handoff[1]),
            {"name": "dl", "uses": "actions/download-artifact@v4",
             "run": None,
             "artifact_name": "intermediate-ci-fixture-${{ github.sha }}",
             "artifact_path": "build/debug"},
            dict(canonical_handoff[3]),
        ]
        self.assertFalse(_verify_full_handoff_ok(fixture_shaped))
        pce_overwrite = [
            dict(canonical_handoff[0]),
            dict(canonical_handoff[1]),
            dict(canonical_handoff[2]),
            dict(canonical_handoff[3]),
            {"name": "restore", "uses": None,
             "run": ("cp .intake-shard-direct/smoke-test-not-bios.pce "
                     "build/debug/smoke-test-not-bios.pce"),
             "artifact_name": None, "artifact_path": None},
        ]
        self.assertFalse(_verify_full_handoff_ok(pce_overwrite))


if __name__ == "__main__":
    unittest.main()
