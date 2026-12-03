"""Issue #333 acceptance: host tests never fetch, build, need or run the real Geargrafx.

Real-Geargrafx tests live in tests/integration and run through `make test-real-core`
(`make integration` + `make integration-test`). `make test` is host-only and does not depend on them;
nightly.yml runs `make test` and `make test-real-core` as separate required steps.
ci.yml (Issue #895) runs the same host suite exactly once via
`ci_sharding.py run-host` with fail-closed evidence instead of a bare `make test`
step: identical discover scope, identical cc65 FAIL gate, no double execution.
"""
import ast
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
# Line-level execution paths: the Geargrafx fetch/build calls and a built-core presence check.
REAL_LINE = re.compile(r"""fetch\(\s*['"]geargrafx|build_geargrafx\(|core_path\(\)\.is_file\(\)""")
# A tests/integration Geargrafx script path (any spelling of the file name).
REAL_PATH = re.compile(r"geargrafx_\w+\.py")
LAUNCHERS = {"run", "Popen", "call", "check_call", "check_output", "system"}


def offenders_in(source):
    """Line numbers of real-Geargrafx execution paths in one Python source."""
    found = []
    tree = ast.parse(source)
    # Module-level names bound to a Geargrafx script path (e.g. INTEGRATION = ... / "geargrafx_x.py").
    real_names = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(c, ast.Constant) and isinstance(c.value, str) and REAL_PATH.search(c.value)
                for c in ast.walk(node.value)):
            real_names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in LAUNCHERS:
            for arg in ast.walk(node):
                if (isinstance(arg, ast.Constant) and isinstance(arg.value, str) and REAL_PATH.search(arg.value)) \
                        or (isinstance(arg, ast.Name) and arg.id in real_names):
                    found.append(node.lineno)
                    break
    for number, line in enumerate(source.splitlines(), 1):
        # read_text() of a generator script (a file read, not an execution) is allowed.
        if REAL_LINE.search(line) and "read_text" not in line:
            found.append(number)
    return sorted(found)


def real_core_step(workflow_text):
    """Text of the workflow step whose run: line is `make test-real-core` (None if absent)."""
    for block in re.split(r"(?m)^(?=\s*- name:)", workflow_text):
        if re.search(r"(?m)^\s*run: make test-real-core\s*$", block):
            return block
    return None


def real_core_jobs(workflow_text):
    """Text of each job (under `jobs:`) that has a step running `make test-real-core`."""
    jobs = re.split(r"(?m)^jobs:[ \t]*$", workflow_text)[-1]
    blocks = re.split(r"(?m)^(?=  [A-Za-z0-9_-]+:[ \t]*$)", jobs)
    return [block for block in blocks if re.search(r"(?m)^\s*run: make test-real-core\s*$", block)]


WORKER_JOBS = ["host-tests", "integration-direct", "static-release",
               "real-core-shard-0", "real-core-shard-1",
               "real-core-shard-2", "real-core-shard-3"]


def dag_problems(workflow_text):
    """Provenance-before-workers DAG contract (MAJOR 2) as data.

    Returns [] when the changed-content provenance guard precedes every
    build/test/upload worker and verify-full requires it; otherwise a list
    of human-readable problems. The positive CI test asserts [] on the real
    workflow file; negative tests mutate the text and assert the matching
    problem appears (proving the contract test would catch the omission)."""
    problems = []
    text = workflow_text
    prov = re.search(r"(?m)^  provenance:\n((?:    [^\n]*\n)+)", text)
    if prov is None:
        return ["provenance prerequisite job is missing"]
    header = prov.group(1)
    for perm in ("contents: read", "issues: read", "pull-requests: read"):
        if perm not in header:
            problems.append(f"provenance job is missing permission {perm}")
    body = text[prov.start():]
    next_job = re.search(r"(?m)^  [A-Za-z0-9_-]+:[ \t]*$", body[len(prov.group(0)):])
    prov_block = body[:len(prov.group(0)) + (next_job.start() if next_job else len(body))]
    for needle in ("tools/provenance_guard.py", "test_provenance_guard.py"):
        if needle not in prov_block:
            problems.append(f"provenance job is missing {needle}")
    for banned in ("make build", "make test", "make check", "upload-artifact",
                   "run-shard", "run-direct", "run-static", "run-host"):
        if banned in prov_block:
            problems.append(f"provenance job must not run worker work ({banned})")
    try:
        workflow = yaml.safe_load(text)
    except Exception as error:  # mutation tests may pass malformed YAML
        return [f"workflow YAML is invalid: {error}"]
    jobs = workflow.get("jobs") if isinstance(workflow, dict) else None
    if not isinstance(jobs, dict):
        return ["workflow jobs mapping is missing"]
    prov_job = jobs.get("provenance")
    if not isinstance(prov_job, dict):
        problems.append("provenance job is missing")
    else:
        raw_needs = prov_job.get("needs")
        if raw_needs is None:
            needs = []
        elif isinstance(raw_needs, str):
            needs = [raw_needs]
        elif isinstance(raw_needs, list):
            needs = raw_needs
        else:
            problems.append("provenance job must need exactly scope")
            needs = None
        if needs is not None:
            if not all(isinstance(n, str) for n in needs):
                problems.append("provenance job must need exactly scope")
            elif needs != ["scope"]:
                problems.append("provenance job must need exactly scope")
    for job in WORKER_JOBS:
        job_def = jobs.get(job)
        if not isinstance(job_def, dict):
            problems.append(f"worker {job} is missing")
            continue
        raw_needs = job_def.get("needs")
        if raw_needs is None:
            needs = []
        elif isinstance(raw_needs, str):
            needs = [raw_needs]
        elif isinstance(raw_needs, list):
            needs = raw_needs
        else:
            problems.append(f"worker {job} has invalid needs")
            continue
        if not all(isinstance(n, str) for n in needs):
            problems.append(f"worker {job} has invalid needs")
            continue
        if needs != ["provenance"]:
            if "provenance" not in needs:
                problems.append(f"worker {job} must need provenance")
            if "scope" in needs:
                problems.append(
                    f"worker {job} must not need scope directly "
                    "(provenance already gates scope)")
            extra = [n for n in needs if n not in {"provenance", "scope"}]
            if extra or (needs.count("provenance") != 1 and "provenance" in needs):
                problems.append(
                    f"worker {job} must depend only on provenance")
    if "provenance, host-tests" not in text:
        problems.append("verify-full must need provenance")
    if 'test "${{ needs.provenance.result }}" = "success"' not in text:
        problems.append("verify-full must require provenance success (not skip/cancel)")
    full = text[text.index("  verify-full:"):]
    req = full.find("Require all sharded gates to succeed")
    setup = full.find("run: make setup")
    build = full.find("run: make build")
    if req < 0:
        problems.append("verify-full must evaluate all gates explicitly")
    elif setup < 0 or build < 0 or not (req < setup < build):
        problems.append("verify-full must evaluate gates before setup/build")
    return problems


# Job-level keys sit at exactly 4 spaces under a job id; step keys are indented deeper.
JOB_LEVEL_CONTINUE_ON_ERROR = re.compile(r"(?m)^    continue-on-error:")
JOB_LEVEL_IF = re.compile(r"(?m)^    if:[ \t]*(.*?)[ \t]*$")
# Job-level if: expressions allowed on the real-core job, pinned exactly. nightly.yml's build job is skipped when
# main's SHA is unchanged (change-aware plan); no other workflow may guard the real-core job.
def _assert_sharded_real_core_gate(testcase, text, workflow):
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tools"))
        try:
            import ci_sharding as _sh
        finally:
            _sys.path.remove(str(ROOT / "tools"))
        shard_ids = sorted(_sh.INTEGRATION_SHARDS)
        testcase.assertEqual(shard_ids, ["rc-0", "rc-1", "rc-2", "rc-3"])
        # Every manifest shard has a CI job running exactly its slice.
        for sid in shard_ids:
            job = f"  real-core-shard-{sid.split('-')[1]}:\n"
            testcase.assertIn(job, text)
            testcase.assertIn(f"run: python3 tools/ci_sharding.py run-shard --shard {sid} "
                          f"--evidence-out intermediate/shard-{sid}/evidence.json", text)
        for job in ["host-tests", "integration-direct", "static-release",
                    "real-core-shard-0", "real-core-shard-1",
                    "real-core-shard-2", "real-core-shard-3"]:
            block = re.search(rf"(?m)^  {job}:\n((?:    [^\n]*\n|      [^\n]*\n|        [^\n]*\n)*)", text)
            testcase.assertIsNotNone(block, f"{workflow}: job {job} missing")
            testcase.assertEqual(JOB_LEVEL_CONTINUE_ON_ERROR.findall(block.group(0)), [],
                             f"{workflow}: job {job} is optional")
            # Shard jobs run unconditionally once scoped (no silent skip path):
            # the disabled docs_only fast path is enforced only by verify-full.
            testcase.assertEqual(JOB_LEVEL_IF.findall(block.group(0)), [],
                             f"{workflow}: job {job} must not carry a job-level if")
        # No sharding step may carry its own if:/continue-on-error (same
        # fail-closed rule). Steps start at 6-space `- ` items; the pattern
        # stays inside one step (continuation lines are 8+ spaces, never a
        # less-indented line and never another 6-space `- ` item).
        step_pat = (r"(?m)^      - (?:name|uses|run|with|id):[^\n]*\n"
                    r"(?:(?:      - (?:name|uses|run|with|id):[^\n]*|        [^\n]*)\n)*?"
                    r"        run: python3 tools/ci_sharding\.py[^\n]*")
        sharding_steps = re.findall(step_pat, text)
        testcase.assertTrue(sharding_steps, f"{workflow}: no sharding steps found")
        for step in sharding_steps:
            testcase.assertNotRegex(step, r"(?m)^ +continue-on-error:",
                                f"{workflow}: sharding step is optional")
            testcase.assertNotRegex(step, r"(?m)^        if:",
                                f"{workflow}: sharding step is guarded by if:")
        # The aggregate requires every shard explicitly and validates the manifest.
        testcase.assertIn("run: python3 tools/ci_sharding.py aggregate --evidence "
                      ".intake-shard-host/evidence.json .intake-shard-direct/evidence.json "
                      ".intake-shard-static/evidence.json .intake-shard-rc-0/evidence.json "
                      ".intake-shard-rc-1/evidence.json .intake-shard-rc-2/evidence.json "
                      ".intake-shard-rc-3/evidence.json", text)
        for gated in ["host-tests", "integration-direct", "static-release",
                      "real-core-shard-0", "real-core-shard-1",
                      "real-core-shard-2", "real-core-shard-3"]:
            testcase.assertIn(f'test "${{{{ needs.{gated}.result }}}}" = "success"', text)
        # The provenance gate precedes every worker and is required by the
        # aggregate (MAJOR 2); failure/cancel/skip never permits execution.
        testcase.assertIn('test "${{ needs.provenance.result }}" = "success"', text)

ALLOWED_JOB_IF = {
    ".github/workflows/nightly.yml": {"needs.plan.outputs.build == 'true'"},
    ".github/workflows/ci.yml": {"needs.scope.outputs.docs_only != 'true'"},
}


class DetectorTests(unittest.TestCase):
    def test_detects_job_level_guards_on_real_core_job(self):
        text = "jobs:\n  verify:\n    continue-on-error: true\n    steps:\n      - name: x\n        run: make test-real-core\n"
        jobs = real_core_jobs(text)
        self.assertEqual(len(jobs), 1)
        self.assertTrue(JOB_LEVEL_CONTINUE_ON_ERROR.search(jobs[0]))
        guarded = text.replace("    steps:", "    if: github.event_name == 'push'\n    steps:")
        self.assertEqual(JOB_LEVEL_IF.findall(real_core_jobs(guarded)[0]), ["github.event_name == 'push'"])
        clean = text.replace("    continue-on-error: true\n", "")
        self.assertEqual(JOB_LEVEL_CONTINUE_ON_ERROR.findall(real_core_jobs(clean)[0]), [])
        self.assertEqual(JOB_LEVEL_IF.findall(real_core_jobs(clean)[0]), [])

    def test_detects_direct_launch_of_geargrafx_integration_script(self):
        cases = [
            'subprocess.run([sys.executable, str(ROOT / "tests/integration/geargrafx_bcdbin.py")])\n',
            'SCRIPT = ROOT / "tests/integration" / "geargrafx_smoke.py"\nsubprocess.run([sys.executable, str(SCRIPT)])\n',
            'subprocess.Popen(["python", "tests/integration/geargrafx_api.py"])\n',
            'subprocess.run([sys.executable,\n                 str(ROOT / "tests/integration/geargrafx_st_bypass.py")])\n',
        ]
        for source in cases:
            with self.subTest(source=source):
                self.assertTrue(offenders_in(source))

    def test_ignores_reads_and_docstrings(self):
        cases = [
            'text = (ROOT / "tests/integration/geargrafx_cdread.py").read_text(encoding="utf-8")\n',
            '"""Shape as tests/integration/geargrafx_cdread.py writes it."""\n',
        ]
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(offenders_in(source), [])

    def test_detects_fetch_build_and_core_presence(self):
        for source in ["bootstrap.fetch('geargrafx')\n", "bootstrap.build_geargrafx(d, 1)\n",
                       "self.assertTrue(core_path().is_file())\n"]:
            with self.subTest(source=source):
                self.assertTrue(offenders_in(source))


class HostIsolationTests(unittest.TestCase):
    def test_host_tests_do_not_fetch_build_need_or_run_real_geargrafx(self):
        offenders = []
        for path in sorted((ROOT / "tests/host").glob("*.py")):
            if path.name == Path(__file__).name:
                continue
            for number in offenders_in(path.read_text(encoding="utf-8")):
                offenders.append(f"{path.name}:{number}")
        self.assertEqual(offenders, [], "real Geargrafx fetch/build/need/run found in tests/host")

    def test_make_test_is_host_only_and_real_core_gate_is_separate(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        recipe = re.search(r"^test:[^\n]*\n((?:\t[^\n]*\n)+)", makefile, re.M)
        self.assertIsNotNone(recipe, "Makefile test target not found")
        self.assertNotIn("integration", recipe.group(1), "make test must not need Geargrafx")
        real = re.search(r"^test-real-core:[^\n]*\n((?:\t[^\n]*\n)+)", makefile, re.M)
        self.assertIsNotNone(real, "Makefile test-real-core target not found")
        self.assertIn("$(MAKE) integration-test", real.group(1))
        self.assertIn("$(MAKE) integration ", real.group(1))
        self.assertRegex(makefile, r"(?m)^integration-test:\n\t[^\n]*discover -s tests/integration")

    def test_ci_required_job_runs_host_and_real_core_gates(self):
        for workflow in (".github/workflows/ci.yml", ".github/workflows/nightly.yml"):
            with self.subTest(workflow=workflow):
                text = (ROOT / workflow).read_text(encoding="utf-8")
                if workflow == ".github/workflows/nightly.yml":
                    self.assertRegex(text, r"run: make test\n")
                else:
                    # ci.yml (Issue #895 host dedup): the host suite runs
                    # exactly once via run-host with fail-closed evidence.
                    # A bare `make test` step would re-run the identical
                    # discover scope (same test IDs, same cc65 FAIL gate),
                    # so it must stay out of the sharded path.
                    self.assertNotRegex(text, r"(?m)^\s*run: make test\s*$",
                                        f"{workflow}: bare make test double-runs the host suite")
                    self.assertIn("tools/ci_sharding.py run-host --evidence-out", text)
                    # run-host must keep the full `make test` scope: the
                    # default-pattern discover over tests/host.
                    sharding = (ROOT / "tools/ci_sharding.py").read_text(encoding="utf-8")
                    self.assertIn('loader.discover("tests/host")', sharding)
                    # Gate stability: run-host records a start/end gate on
                    # the DEV ROM file while host tests self-provision it
                    # mid-suite when absent. The job must pre-build dev-rom
                    # so the gate is deterministically present throughout
                    # (previously the unrecorded first `make test` execution
                    # absorbed that side effect). No core is executed.
                    host_block = re.search(
                        r"(?m)^  host-tests:\n(?:    [^\n]*\n|      [^\n]*\n|        [^\n]*\n)*",
                        text).group(0)
                    self.assertIn("run: make dev-rom", host_block)
                    self.assertLess(host_block.index("run: make dev-rom"),
                                    host_block.index("ci_sharding.py run-host"),
                                    f"{workflow}: dev-rom must build before run-host")
                if workflow == ".github/workflows/nightly.yml":
                    self.assertRegex(text, r"run: make test-real-core\n")
                    step = real_core_step(text)
                    self.assertIsNotNone(step, f"{workflow}: no step runs make test-real-core")
                    # The real-core gate must be required: no continue-on-error, no if: guard on its step.
                    self.assertNotRegex(step, r"(?m)^\s*(?:-\s+)?continue-on-error:", f"{workflow}: real-core step is optional")
                    self.assertNotRegex(step, r"(?m)^\s*(?:-\s+)?if:", f"{workflow}: real-core step is guarded by if:")
                    # A job-level continue-on-error or if: on the job that holds the step makes the gate optional too.
                    jobs = real_core_jobs(text)
                    self.assertTrue(jobs, f"{workflow}: no job runs make test-real-core")
                    for job in jobs:
                        self.assertEqual(JOB_LEVEL_CONTINUE_ON_ERROR.findall(job), [],
                                         f"{workflow}: job running make test-real-core is optional")
                        self.assertLessEqual(set(JOB_LEVEL_IF.findall(job)), ALLOWED_JOB_IF.get(workflow, set()),
                                             f"{workflow}: job running make test-real-core is guarded by if:")
                else:
                    # ci.yml runs the sharded real-core gate (Issue #846): the serial
                    # `make test-real-core` step is replaced by shard jobs plus a
                    # fail-closed aggregate. The serial form must not come back
                    # silently alongside the shards (double run / divergence).
                    self.assertNotRegex(text, r"run: make test-real-core\n",
                                        f"{workflow}: serial make test-real-core must stay replaced by shards")
                    _assert_sharded_real_core_gate(self, text, workflow)


    def test_documentation_fast_path_disabled_and_full_result_required(self):
        for workflow, required, full, gate in (
                (".github/workflows/api-source.yml", "bios-dev", "bios-dev-full",
                 "bios-dev-release-gate-blocked"),):
            with self.subTest(workflow=workflow):
                text = (ROOT / workflow).read_text(encoding="utf-8")
                self.assertIn(f"  {gate}:\n    needs: scope\n    if: needs.scope.outputs.docs_only != 'true'", text)
                # bios-dev-full depends on the release-refusal gate so guarded
                # publication/attestation cannot bypass it.
                self.assertIn(f"  {full}:\n", text)
                wf = yaml.safe_load(text)
                self.assertEqual(wf["jobs"][full]["needs"], ["scope", gate])
                self.assertEqual(wf["jobs"][full]["if"],
                                 "needs.scope.outputs.docs_only != 'true'")
                self.assertIn(f"  {required}:\n", text)
                self.assertIn(f"    needs: [scope, {full}, {gate}]\n    if: always()\n", text)
                self.assertIn('test "${{ needs.scope.result }}" = "success"', text)
                self.assertIn(f'test "${{{{ needs.{full}.result }}}}" = "success"', text)
                self.assertIn(f'test "${{{{ needs.{full}.result }}}}" = "skipped"', text)
                self.assertIn(f'test "${{{{ needs.{gate}.result }}}}" = "success"', text)
                self.assertIn(f'test "${{{{ needs.{gate}.result }}}}" = "skipped"', text)
                # Disabled fast path: the only value written to docs_only is false. The Markdown contract tests that read
                # docs/*.md run only in the full job, so no change may be classified documentation-only.
                self.assertIn('echo "docs_only=false" >> "$GITHUB_OUTPUT"', text)
                self.assertNotIn("docs_only=true", text)
        # ci.yml runs the sharded gate (Issue #846): verify-full aggregates the
        # shard jobs, and `verify` still enforces scope + verify-full.
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertEqual([], dag_problems(text), dag_problems(text))
        self.assertIn("    needs: [scope, provenance, host-tests, integration-direct, static-release, "
                      "real-core-shard-0, real-core-shard-1, real-core-shard-2, real-core-shard-3]\n"
                      "    if: always() && needs.scope.outputs.docs_only != 'true'", text)
        self.assertIn("  verify:\n", text)
        self.assertIn("    needs: [scope, verify-full]\n    if: always()\n", text)
        self.assertIn('test "${{ needs.scope.result }}" = "success"', text)
        self.assertIn('test "${{ needs.verify-full.result }}" = "success"', text)
        for gated in ["host-tests", "integration-direct", "static-release",
                      "real-core-shard-0", "real-core-shard-1",
                      "real-core-shard-2", "real-core-shard-3"]:
            self.assertIn(f'test "${{{{ needs.{gated}.result }}}}" = "success"', text)
        self.assertIn('echo "docs_only=false" >> "$GITHUB_OUTPUT"', text)
        self.assertNotIn("docs_only=true", text)


class ReleaseGateSplitWiringTests(unittest.TestCase):
    """Issue #1035 Seam A: the self-provisioning gate is isolated, not omitted."""

    @classmethod
    def setUpClass(cls):
        cls.text = (ROOT / ".github/workflows/api-source.yml").read_text(encoding="utf-8")
        cls.jobs = yaml.safe_load(cls.text)["jobs"]
        cls.full = cls.jobs["bios-dev-full"]
        cls.gate = cls.jobs["bios-dev-release-gate-blocked"]
        cls.aggregate = cls.jobs["bios-dev"]
        cls.guard = cls.jobs["guard-bios-dev"]

    def test_gate_job_is_minimal_and_self_provisioning(self):
        self.assertEqual(self.gate["needs"], "scope")
        self.assertEqual(self.gate["if"], "needs.scope.outputs.docs_only != 'true'")
        self.assertEqual(self.gate["runs-on"], "ubuntu-24.04")
        self.assertGreaterEqual(self.gate["timeout-minutes"], 5)
        self.assertLessEqual(self.gate["timeout-minutes"], 10)
        self.assertEqual(self.gate["permissions"], {"contents": "read"})
        self.assertNotIn("continue-on-error", self.gate)
        self.assertEqual(self.gate["steps"], [
            {"uses": "actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683",
             "with": {"persist-credentials": False}},
            {"name": "Incomplete firmware must be refused by the release gate (exit 3 + BLOCKED only)",
             "run": "make dev-release-gate-blocked"},
        ])

    def test_gate_runs_once_only_in_extracted_job(self):
        runs = [(name, step.get("run"))
                for name, job in self.jobs.items()
                for step in job.get("steps", [])
                if step.get("run") == "make dev-release-gate-blocked"]
        self.assertEqual(runs, [("bios-dev-release-gate-blocked", "make dev-release-gate-blocked")])
        self.assertNotIn("make dev-release-gate-blocked", str(self.full))

    def test_required_aggregate_and_publication_chain_fail_closed(self):
        # bios-dev is the Required name aggregate; guard-bios-dev is the
        # publication/attestation gate. The release-refusal gate is enforced
        # through bios-dev-full's dependency chain so a failed/cancelled/skipped
        # gate cannot publish evidence or be bypassed by main-push attestation,
        # while keeping guard-bios-dev compatible with the trusted artifact guard.
        self.assertEqual(set(self.aggregate["needs"]), {"scope", "bios-dev-full",
                                                       "bios-dev-release-gate-blocked"})
        self.assertEqual(self.aggregate["if"], "always()")
        self.assertEqual(self.aggregate["permissions"], {"contents": "read"})
        self.assertNotIn("continue-on-error", self.aggregate)
        self.assertEqual(len(self.aggregate["steps"]), 1)

        self.assertEqual(set(self.full["needs"]),
                         {"scope", "bios-dev-release-gate-blocked"})
        self.assertEqual(self.full["if"],
                         "needs.scope.outputs.docs_only != 'true'")

        self.assertEqual(self.guard["needs"], "bios-dev-full")
        self.assertEqual(self.guard["if"], "always()")
        self.assertEqual(self.guard["permissions"], {"contents": "read"})
        self.assertNotIn("continue-on-error", self.guard)
        guard_runs = [s.get("run", "") for s in self.guard.get("steps", [])]
        self.assertTrue(any(
            (s.get("run") or "").strip() == 'test "${{ needs.bios-dev-full.result }}" = "success"'
            for s in self.guard.get("steps", [])),
            "guard-bios-dev must require bios-dev-full success at the trusted gate")
        self.assertIn("intermediate-bios-dev-${{ github.sha }}",
                      str(self.guard))
        self.assertIn("Save diagnostic ROM and evidence, no linked GPL executable",
                      str(self.guard))

        gate_refs = self.text.count("needs.bios-dev-release-gate-blocked.result")
        self.assertEqual(gate_refs, 2,
                         "bios-dev aggregate should be the only gate-result consumer")

    def test_split_gate_blocks_publication_and_attestation_by_dependency_chain(self):
        # Structural fail-closed proof: guard-bios-dev refuses publication unless
        # bios-dev-full succeeded; bios-dev-full cannot start when the split gate
        # fails/cancels/is skipped (default needs behavior, no always()).
        self.assertEqual(self.guard["needs"], "bios-dev-full")
        gate_step = self.guard["steps"][3]
        self.assertEqual(
            (gate_step.get("run") or "").strip(),
            'test "${{ needs.bios-dev-full.result }}" = "success"')
        self.assertEqual(set(self.full["needs"]),
                         {"scope", "bios-dev-release-gate-blocked"})
        self.assertNotIn("always()", str(self.full.get("if", "")))
        self.assertNotIn("!cancelled()", str(self.full.get("if", "")))
        self.assertEqual(self.jobs["attest-cdread"]["needs"], "guard-bios-dev")
        # Simulate the trusted guard gate: publication only on bios-dev-full success.
        shell = shutil.which("sh") or shutil.which("bash")
        if not shell:
            self.skipTest("no POSIX shell available to run the guard gate command")
        gate_run = gate_step["run"]
        for full_result, expected in [("success", True), ("failure", False),
                                      ("cancelled", False), ("skipped", False)]:
            with self.subTest(full_result=full_result):
                cmd = gate_run.replace("${{ needs.bios-dev-full.result }}", full_result)
                self.assertNotIn("${{", cmd)
                result = subprocess.run([shell, "-e", "-c", cmd],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, expected,
                                 result.stdout + result.stderr)

    def test_attestation_requires_guard_and_main_push_only(self):
        attest = self.jobs["attest-cdread"]
        self.assertEqual(attest["needs"], "guard-bios-dev")
        self.assertEqual(
            attest["if"],
            "github.event_name == 'push' && github.ref == 'refs/heads/main'")
        self.assertEqual(attest["permissions"],
                         {"id-token": "write", "attestations": "write"})
        self.assertNotIn("continue-on-error", attest)
        # No other job may sign or publish the guarded intermediate/final names.
        signing_jobs = {"attest-cdread", "attest-cdread-verdict"}
        for name, job in self.jobs.items():
            if name in signing_jobs:
                continue
            perms = job.get("permissions", {})
            self.assertNotEqual(perms.get("id-token"), "write",
                                f"{name} must not gain id-token write")
            self.assertNotEqual(perms.get("attestations"), "write",
                                f"{name} must not gain attestations write")

    def test_aggregate_fails_closed_on_every_union_result(self):
        shell = shutil.which("sh") or shutil.which("bash")
        if not shell:
            self.skipTest("no POSIX shell available to run the aggregate gate command")
        script = self.aggregate["steps"][0]["run"]
        cases = [
            ("success", "false", "success", "success", True),
            ("success", "false", "failure", "success", False),
            ("success", "false", "cancelled", "success", False),
            ("success", "false", "skipped", "success", False),
            ("success", "false", "success", "failure", False),
            ("success", "false", "success", "cancelled", False),
            ("success", "false", "success", "skipped", False),
            ("failure", "false", "success", "success", False),
            ("cancelled", "false", "success", "success", False),
            ("success", "true", "skipped", "skipped", True),
            ("success", "true", "success", "skipped", False),
            ("success", "true", "skipped", "success", False),
            ("success", "true", "failure", "failure", False),
        ]
        for scope, docs_only, full, gate, expected in cases:
            with self.subTest(scope=scope, docs_only=docs_only, full=full, gate=gate):
                command = script
                values = {"scope": scope, "bios-dev-full": full,
                          "bios-dev-release-gate-blocked": gate}
                for name, value in values.items():
                    expression = "${{ needs." + name + ".result }}"
                    self.assertIn(expression, command)
                    command = command.replace(expression, value)
                command = command.replace("${{ needs.scope.outputs.docs_only }}", docs_only)
                self.assertNotIn("${{", command)
                result = subprocess.run([shell, "-e", "-c", command], capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, expected, result.stdout + result.stderr)


class ProvenanceDagTests(unittest.TestCase):
    """MAJOR 2: provenance guard precedes every build/test/upload worker.

    The positive test asserts the real workflow satisfies dag_problems();
    each negative test mutates a copy and asserts the matching problem
    appears, proving the contract catches the omission (a rejected change
    must never be processed before the guard rejects it)."""

    def _text(self):
        return (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")

    def test_dag_green(self):
        self.assertEqual([], dag_problems(self._text()))

    def test_worker_missing_provenance_red(self):
        text = self._text().replace(
            "  static-release:\n    needs: provenance\n",
            "  static-release:\n    needs: scope\n", 1)
        problems = dag_problems(text)
        self.assertTrue(any("static-release" in p and "provenance" in p
                            for p in problems), problems)

    def test_some_workers_bypass_red(self):
        text = self._text().replace("\n    needs: provenance\n",
                                      "\n    needs: scope\n")
        problems = dag_problems(text)
        self.assertEqual(len(WORKER_JOBS),
                         sum(1 for p in problems if "must need" in p), problems)

    def test_verify_full_missing_provenance_need_red(self):
        text = self._text().replace("[scope, provenance, host-tests",
                                      "[scope, host-tests", 1)
        self.assertIn("verify-full must need provenance",
                      dag_problems(text))

    def test_verify_full_allows_provenance_skip_red(self):
        text = self._text().replace(
            'test "${{ needs.provenance.result }}" = "success"',
            'test "${{ needs.provenance.result }}" != "failure"', 1)
        self.assertIn("verify-full must require provenance success "
                      "(not skip/cancel)", dag_problems(text))

    def test_provenance_job_does_worker_work_red(self):
        text = self._text().replace(
            "python3 -m unittest discover -s tests/host -p 'test_provenance_guard.py' -v",
            "python3 -m unittest discover -s tests/host -p 'test_provenance_guard.py' -v\n          make build", 1)
        self.assertTrue(any("must not run worker work" in p
                            for p in dag_problems(text)))

    def test_provenance_job_missing_red(self):
        text = re.sub(r"(?m)^  provenance:\n(?:    [^\n]*\n)+", "", self._text(),
                        count=1)
        self.assertIn("provenance prerequisite job is missing",
                      dag_problems(text))

    def test_provenance_needs_exact_scope_scalar_green(self):
        text = self._text()  # baseline: scalar needs: scope
        self.assertEqual([], dag_problems(text))

    def test_provenance_needs_exact_scope_list_green(self):
        text = self._text().replace(
            "\n    needs: scope\n",
            "\n    needs: [scope]\n", 1)
        self.assertEqual([], dag_problems(text))

    def test_provenance_needs_scope_shadow_red(self):
        text = self._text().replace(
            "\n    needs: scope\n",
            "\n    needs: scope-shadow\n", 1)
        self.assertIn("provenance job must need exactly scope",
                      dag_problems(text))

    def test_provenance_needs_unrelated_with_scope_comment_red(self):
        text = self._text().replace(
            "\n    needs: scope\n",
            "\n    needs: unrelated  # scope\n", 1)
        self.assertIn("provenance job must need exactly scope",
                      dag_problems(text))

    def test_provenance_needs_scope_shadow_list_red(self):
        text = self._text().replace(
            "\n    needs: scope\n",
            "\n    needs: [scope-shadow]\n", 1)
        self.assertIn("provenance job must need exactly scope",
                      dag_problems(text))

    def test_provenance_needs_missing_red(self):
        text = self._text().replace(
            "\n    needs: scope\n",
            "\n", 1)
        self.assertIn("provenance job must need exactly scope",
                      dag_problems(text))

    def test_provenance_needs_invalid_type_red(self):
        text = self._text().replace(
            "\n    needs: scope\n",
            "\n    needs: {bad: scope}\n", 1)
        self.assertIn("provenance job must need exactly scope",
                      dag_problems(text))

    def test_provenance_needs_extra_dependency_red(self):
        text = self._text().replace(
            "\n    needs: scope\n",
            "\n    needs: [scope, planner]\n", 1)
        self.assertIn("provenance job must need exactly scope",
                      dag_problems(text))

    def test_worker_missing_entirely_red(self):
        text = self._text().replace(
            "  static-release:\n    needs: provenance\n",
            "  static-release-renamed:\n    needs: provenance\n", 1)
        problems = dag_problems(text)
        self.assertTrue(any("static-release" in p and "missing" in p
                            for p in problems), problems)

    def test_worker_needs_provenance_lookalike_red(self):
        text = self._text().replace(
            "  static-release:\n    needs: provenance\n",
            "  static-release:\n    needs: provenance-shadow\n", 1)
        problems = dag_problems(text)
        self.assertTrue(any("static-release" in p and "provenance" in p
                            for p in problems), problems)
        self.assertTrue(any("must depend only on provenance" in p
                            for p in problems), problems)

    def test_worker_needs_unrelated_with_provenance_comment_red(self):
        # YAML strips comments; the dependency ID must be exact, not hidden in text.
        text = self._text().replace(
            "  static-release:\n    needs: provenance\n",
            "  static-release:\n    needs: unrelated  # provenance\n", 1)
        problems = dag_problems(text)
        self.assertTrue(any("static-release" in p and "provenance" in p
                            for p in problems), problems)

    def test_worker_needs_list_with_lookalike_red(self):
        text = self._text().replace(
            "  static-release:\n    needs: provenance\n",
            "  static-release:\n    needs: [provenance-shadow]\n", 1)
        problems = dag_problems(text)
        self.assertTrue(any("static-release" in p
                            for p in problems), problems)

    def test_provenance_failure_rejects_workers_and_verify_full(self):
        # Workers must depend on provenance so a provenance failure/cancel/skip
        # prevents them from running; verify-full must also require success.
        text = self._text()
        self.assertEqual([], dag_problems(text))
        # Removing the provenance dependency from a worker is RED.
        bypass = text.replace(
            "  static-release:\n    needs: provenance\n",
            "  static-release:\n    needs: scope\n", 1)
        self.assertTrue(dag_problems(bypass))
        # Making verify-full accept non-success provenance is RED.
        weak = text.replace(
            'test "${{ needs.provenance.result }}" = "success"',
            'test "${{ needs.provenance.result }}" != "failure"', 1)
        self.assertIn("verify-full must require provenance success "
                      "(not skip/cancel)", dag_problems(weak))

    def test_verify_full_rejects_failure_cancelled_skipped(self):
        base = self._text()
        for bad in ("failure", "cancelled", "skipped"):
            text = base.replace(
                'test "${{ needs.provenance.result }}" = "success"',
                f'test "${{{{ needs.provenance.result }}}}" = "{bad}"', 1)
            problems = dag_problems(text)
            self.assertTrue(any("provenance success" in p for p in problems),
                            (bad, problems))

    def test_verify_full_builds_before_gates_red(self):
        # The gate evaluation must precede setup/build in verify-full, so a
        # rejected change is never built there either (serial boundary parity).
        text = self._text()
        full = text[text.index("  verify-full:"):]
        req_start = full.index(
            "      - name: Require all sharded gates to succeed")
        req_end = full.index("      - name: Prepare pinned tools from source")
        req_block = full[req_start:req_end]
        self.assertIn('needs.provenance.result', req_block)
        # Negative: move the whole gate step after setup+build.
        build_end = full.index("      - name: Download shard evidence (host)")
        moved = full[:req_start] + full[req_end:build_end] + req_block + full[build_end:]
        self.assertIn("verify-full must evaluate gates before setup/build",
                      dag_problems(text.replace(full, moved)))


if __name__ == "__main__":
    unittest.main()
