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

Parsing rules (independent-review hardening): checks run on parsed YAML
`steps:` entries (`run:`/`uses:` keys), never on raw-text substrings, so a
comment-embedded string such as `# run: make build`, an `echo "make
build"` line, or a malformed key such as `runs: make build` can never
satisfy the build gate. Mutation tests below pin each of those RED cases.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = [
    ".github/workflows/ci.yml",
    ".github/workflows/api-source.yml",
    ".github/workflows/core-harness.yml",
    ".github/workflows/core-bcdbin.yml",
]
MAKEFILE = ROOT / "Makefile"


def _jobs(workflow_path):
    text = (ROOT / workflow_path).read_text(encoding="utf-8")
    names = re.findall(r"(?m)^  ([A-Za-z0-9_-]+):$", text)
    blocks = {}
    for i, name in enumerate(names):
        start = text.index(f"  {name}:")
        rest = [m.start() for m in
                re.finditer(r"(?m)^  [A-Za-z0-9_-]+:$", text)
                if m.start() > start]
        blocks[name] = text[start:(rest[0] if rest else len(text))]
    return blocks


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


_STEP_START = re.compile(r"^      -(\s|$)")
_ARTIFACT_FIELD = re.compile(r"(?m)^          (name|path):\s*(.+?)\s*$")


def _parse_step(chunk):
    """Parse one `- ...` step chunk into keys (indent-aware, comment-proof).

    Only `name:`/`uses:`/`run:` keys at step-key indent (6-8 spaces) are
    honoured. Deeper-indented lines belong to a block scalar (`run: |`)
    body or a `with:` mapping; a `# ...` comment line is never a key, and
    a malformed key such as `runs:` is ignored (fail-closed: the step then
    has no `run`, so the build gate cannot see it).
    """
    name = None
    uses = None
    run = None
    run_indent = None
    run_value = None
    for idx, line in enumerate(chunk):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        # First line carries the `- ` marker (`      - name: ...`).
        if idx == 0:
            dash = re.match(r"^(\s*)-\s*(.*)$", line)
            if dash:
                indent = len(dash.group(1))
                line = " " * indent + dash.group(2)
        if indent < 6 or indent > 8:
            continue
        key = re.match(r"^(name|uses|run):(.*)$", line.strip())
        if not key:
            continue
        kind, value = key.group(1), key.group(2)
        if kind == "name" and name is None:
            name = value.strip()
        elif kind == "uses" and uses is None:
            uses = value.strip()
        elif kind == "run" and run is None:
            run_indent = indent
            run_value = value
    if run_value is not None:
        marker = run_value.strip()
        if marker in ("|", "|-", "|+", ">", ">-", ">+"):
            body_lines = []
            for line in chunk[1:]:
                if not line.strip() or line.strip().startswith("#"):
                    if line.strip().startswith("#"):
                        continue
                    if not line.strip():
                        continue
                indent = len(line) - len(line.lstrip(" "))
                if indent > run_indent:
                    body_lines.append(line)
                # A dedent ends the block scalar; step keys were already read.
            run = "\n".join(body_lines)
            if marker.startswith(">"):
                run = run.replace("\n", " ")
        else:
            run = run_value.strip()
    artifact = {}
    for field, value in _ARTIFACT_FIELD.findall("\n".join(chunk)):
        artifact.setdefault(field, value)
    return {"name": name, "uses": uses, "run": run,
            "artifact_name": artifact.get("name"),
            "artifact_path": artifact.get("path")}


def _parse_steps(block):
    """Ordered parsed steps for one job block (empty when no `steps:`)."""
    lines = block.splitlines()
    try:
        start = next(i for i, line in enumerate(lines)
                     if re.match(r"^    steps:\s*$", line))
    except StopIteration:
        return []
    chunks = []
    for i in range(start + 1, len(lines)):
        if _STEP_START.match(lines[i]):
            chunks.append(i)
        elif re.match(r"^    [A-Za-z]", lines[i]):
            break
    steps = []
    for pos, begin in enumerate(chunks):
        end = chunks[pos + 1] if pos + 1 < len(chunks) else len(lines)
        steps.append(_parse_step(lines[begin:end]))
    return steps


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


def _setup_build_test_ok(steps, build_patterns, test_pat):
    """Setup/build/test contract on parsed steps.

    Requires `make setup` at command position, every build pattern after
    it (in order, so a deleted build or a build-before-setup reorder
    fails), and a test command at or after the final build line (same-line
    build+test, e.g. `make dev-ipl-boot-integration` or a self-building
    script invocation, satisfies `<=`; a test that only precedes the build
    does not).
    """
    flat = []
    for step in steps:
        if step.get("run") is None:
            continue
        for line in _code_lines(step["run"]):
            flat.append(line)
    try:
        setup_idx = next(i for i, line in enumerate(flat)
                         if _cmd_present(line, _SETUP_PAT))
    except StopIteration:
        return False
    cursor = setup_idx
    for pattern in build_patterns:
        try:
            cursor = next(i for i in range(cursor + 1, len(flat))
                          if _cmd_present(flat[i], pattern))
        except StopIteration:
            return False
    return any(_cmd_present(line, test_pat)
               for line in flat[cursor:])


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
    """True when a script assembles ROM bytes via the pinned toolchain."""
    text = (ROOT / path).read_text(encoding="utf-8")
    return "ca65" in text and "ld65" in text


def _download_steps(steps):
    return [step for step in steps
            if step.get("uses") and "download-artifact" in step["uses"]]


def _plain_worker_no_foreign(steps):
    """Plain workers test only what they built: no downloads at all.

    The scan covers the whole job (not just the pre-build prefix), so a
    post-build, pre-test `download-artifact` overwrite fails the gate.
    """
    if _download_steps(steps):
        return False
    for step in steps:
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
    artifact), and any other artifact name/path shape.
    """
    flat = []
    for step in steps:
        if step.get("run") is None:
            continue
        flat.extend(_code_lines(step["run"]))
    try:
        build_idx = next(i for i, line in enumerate(flat)
                         if _cmd_present(line, _MAKE_BUILD_PAT))
    except StopIteration:
        return False
    step_of_line = []
    for idx, step in enumerate(steps):
        if step.get("run") is None:
            continue
        step_of_line.extend([idx] * len(_code_lines(step["run"])))
    build_step = step_of_line[build_idx] if step_of_line else 0
    downloads = _download_steps(steps)
    if not downloads:
        return False
    for pos, step in enumerate(steps):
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
        # the provenance-DAG contract); every other worker sets up first.
        for workflow, jobs in WORKER_JOBS.items():
            blocks = _jobs(workflow)
            for name in jobs:
                if name == "verify-full":
                    continue
                with self.subTest(workflow=workflow, job=name):
                    self.assertIn(name, blocks)
                    req = _requirement(workflow, name)
                    steps = _parse_steps(blocks[name])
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
        text = (ROOT / ".github/workflows/ci.yml").read_text(
            encoding="utf-8")
        full = text[text.index("  verify-full:"):text.index("  verify:\n")]
        gate = full.index("Require all sharded gates to succeed")
        self.assertLess(gate, full.index("run: make setup"))
        self.assertLess(full.index("run: make setup"),
                        full.index("run: make build"))

    def test_no_shared_build_artifact_is_consumed(self):
        # No worker downloads a prebuilt fixture: every tested byte is
        # built in the job that tests it (plus the independent verify-full
        # rebuild). verify-full's shard-evidence downloads are the single
        # allowlisted exception (checked structurally, not by prefix
        # slice): evidence JSON into `.intake-shard-*` dirs, consumed by
        # `aggregate` next to the locally-built ROMs. A common-build
        # design must update this contract.
        for workflow, jobs in WORKER_JOBS.items():
            blocks = _jobs(workflow)
            for name in jobs:
                with self.subTest(workflow=workflow, job=name):
                    steps = _parse_steps(blocks[name])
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
        # B1 mutation guard: each mutant must be RED (False); only the
        # canonical shape is GREEN (True). These fixtures prove a deleted
        # build, a wrong order, a comment-embedded string, a malformed key,
        # and a quoted echo string cannot satisfy the gate.
        build = [_MAKE_BUILD_PAT]
        canon = ("    steps:\n"
                 "      - name: setup\n"
                 "        run: make setup\n"
                 "      - name: build\n"
                 "        run: make build\n"
                 "      - name: test\n"
                 "        run: python3 tools/ci_sharding.py run-host\n")
        self.assertTrue(_setup_build_test_ok(
            _parse_steps(canon), build, _CI_TEST_PAT))
        deleted = ("    steps:\n"
                   "      - name: setup\n"
                   "        run: make setup\n"
                   "      - name: test\n"
                   "        run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            _parse_steps(deleted), build, _CI_TEST_PAT))
        wrong_order = ("    steps:\n"
                       "      - name: setup\n"
                       "        run: make setup\n"
                       "      - name: test\n"
                       "        run: python3 tools/ci_sharding.py run-host\n"
                       "      - name: build\n"
                       "        run: make build\n")
        self.assertFalse(_setup_build_test_ok(
            _parse_steps(wrong_order), build, _CI_TEST_PAT))
        build_before_setup = ("    steps:\n"
                              "      - name: build\n"
                              "        run: make build\n"
                              "      - name: setup\n"
                              "        run: make setup\n"
                              "      - name: test\n"
                              "        run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            _parse_steps(build_before_setup), build, _CI_TEST_PAT))
        comment_only = ("    steps:\n"
                        "      - name: setup\n"
                        "        run: make setup\n"
                        "      # run: make build\n"
                        "      - name: test\n"
                        "        run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            _parse_steps(comment_only), build, _CI_TEST_PAT))
        malformed = ("    steps:\n"
                     "      - name: setup\n"
                     "        run: make setup\n"
                     "      - name: build\n"
                     "        runs: make build\n"
                     "      - name: test\n"
                     "        run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            _parse_steps(malformed), build, _CI_TEST_PAT))
        echo_string = ("    steps:\n"
                       "      - name: setup\n"
                       "        run: make setup\n"
                       "      - name: build\n"
                       "        run: echo \"make build\"\n"
                       "      - name: test\n"
                       "        run: python3 tools/ci_sharding.py run-host\n")
        self.assertFalse(_setup_build_test_ok(
            _parse_steps(echo_string), build, _CI_TEST_PAT))
        # Makefile grounding is load-bearing for implicit builds:
        # `mpr-bank-probe` has no build prerequisite (its script
        # self-builds instead), so the chain check must be RED for it.
        self.assertFalse(_reaches_local_build("mpr-bank-probe"))
        self.assertTrue(_reaches_local_build(
            "dev-boot-internal-integration"))
        self.assertTrue(_script_self_builds(
            "tests/integration/geargrafx_mpr_bank_probe.py"))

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
