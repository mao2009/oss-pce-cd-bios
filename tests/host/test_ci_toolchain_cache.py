"""Toolchain input-cache wiring contract (Issue #849, Agent C2).

Every job that builds the pinned toolchain from source (`make setup`)
restores the input cache first and then builds. The cache holds ONLY the
SHA256-verified source archives (`*.tar.gz` inputs to tools/setup.py):
tools/setup.py still verifies each archive checksum and rebuilds every
worker's toolchain from source, so a cache hit never skips verification
and never reuses another worker's generated binaries, objects, or shared
libraries. The cache key binds OS plus every input that changes the
toolchain bytes (pins, setup code, environment code) under an exact-match
key (no restore-keys), so a pin or code change misses safely and rebuilds
from source. No guard job may gain a cache step (trusted boundary), and
the cache pin is a full SHA.

All checks decode the workflow YAML structurally (a step with both `uses:`
and `run:` is invisible to text search but invalid to Actions), and the
mutation tests prove the checkers RED on a merged uses/run step and on a
tampered product-style cache path.
"""
import copy
from pathlib import Path
import unittest

try:
    import yaml
except ImportError as error:  # host-test dependency: these checks cannot run without it
    raise ImportError("PyYAML is required for this host test: pip install pyyaml") from error

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = [
    ".github/workflows/ci.yml",
    ".github/workflows/api-source.yml",
    ".github/workflows/core-harness.yml",
    ".github/workflows/core-bcdbin.yml",
]

CACHE_PIN = "actions/cache@d4323d4df104b026a6aa633fdb11d772146be0bf"
KEY_INPUTS = ("tools/dependencies.json", "tools/setup.py",
              "tools/environment.py")
GUARD_JOBS = {"guard-verify", "guard-bios-dev", "guard-core-harness",
              "guard-bcdbin-core", "verify", "bios-dev", "scope",
              "provenance", "planner"}
INPUT_ARCHIVE_GLOBS = ("cc65-*.tar.gz", "geargrafx-*.tar.gz",
                       "actionlint-*.tar.gz")

# Every job that runs `make setup` must carry exactly one input-cache step.
EXPECTED_CACHE_JOBS = {
    ".github/workflows/ci.yml": {
        "host-tests", "integration-direct", "real-core-shard-0",
        "real-core-shard-1", "real-core-shard-2", "real-core-shard-3",
        "static-release", "verify-full",
    },
    ".github/workflows/api-source.yml": {"bios-dev-full"},
    ".github/workflows/core-harness.yml": {
        "core-harness", "dev-boot-internal-integration",
        "dev-boot-transition-integration",
        "experimental-bios-boot-integration", "dev-ipl-boot-integration",
        "ipl-loader-integration", "dev-bios-ipl-loader-integration",
        "api-unimplemented-integration",
        "synthetic-track-select-integration",
    },
    ".github/workflows/core-bcdbin.yml": {"bcdbin-core"},
}


def load_workflow(workflow):
    with open(ROOT / workflow, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def steps_of(doc, job):
    return doc["jobs"][job].get("steps") or []


def cache_steps(doc, job):
    return [step for step in steps_of(doc, job)
            if CACHE_PIN in str(step.get("uses", ""))]


def check_step_exclusivity(doc, workflow="<doc>"):
    """No step may mix `uses:` and `run:` (Actions runs at most one)."""
    offenders = [f"{job}/{step.get('name', '?')}"
                 for job in doc["jobs"]
                 for step in steps_of(doc, job)
                 if "uses" in step and "run" in step]
    if offenders:
        raise AssertionError(
            f"{workflow}: steps mix uses and run: {sorted(offenders)}")


def check_prepare_bodies(doc, workflow="<doc>"):
    """Prepare steps keep their original build body (`run:`, never `uses:`)."""
    offenders = [f"{job}/{step.get('name', '?')}"
                 for job in doc["jobs"]
                 for step in steps_of(doc, job)
                 if str(step.get("name", "")).startswith("Prepare")
                 and ("uses" in step or "run" not in step)]
    if offenders:
        raise AssertionError(
            f"{workflow}: emptied or action-mixed Prepare step: "
            f"{sorted(offenders)}")


def check_input_only_cache(step, workflow="<doc>", job="<job>"):
    """The cache step restores only SHA256-verified source archives."""
    where = f"{workflow}/{job}"
    if "run" in step:
        raise AssertionError(f"{where}: cache step must not carry run:")
    with_block = step.get("with", {})
    paths = [line.strip() for line in
             str(with_block.get("path", "")).splitlines()
             if line.strip() and not line.strip().startswith("#")]
    if not paths:
        raise AssertionError(f"{where}: cache step has no path:")
    for path in paths:
        if not path.endswith(".tar.gz"):
            raise AssertionError(
                f"{where}: cache path restores generated products, "
                f"inputs only (*.tar.gz): {path!r}")
        for glob in INPUT_ARCHIVE_GLOBS:
            if path.endswith("/" + glob):
                break
        else:
            raise AssertionError(
                f"{where}: unexpected cache path (not a pinned source "
                f"archive): {path!r}")
    key = str(with_block.get("key", ""))
    if "runner.os" not in key:
        raise AssertionError(f"{where}: cache key must bind runner.os")
    for needle in KEY_INPUTS:
        if needle not in key:
            raise AssertionError(
                f"{where}: cache key must hash {needle}")
    if "hashFiles(" not in key:
        raise AssertionError(f"{where}: cache key must use hashFiles()")
    if "restore-keys" in with_block:
        raise AssertionError(
            f"{where}: restore-keys forbidden (exact match only; a stale "
            f"tree must never satisfy)")
    condition = str(step.get("if", ""))
    if "cache-hit" in condition:
        raise AssertionError(
            f"{where}: setup must run unconditionally (a cache hit must "
            f"never skip verification/builds)")


def check_setup_unconditional(step, workflow="<doc>", job="<job>"):
    """The `make setup` build step must run unconditionally (no `if:`).

    The real setup-skip violation lives here, not on the cache step: a
    cache-hit-gated (or `if: false`) condition on this step would skip
    checksum verification and source rebuilds on a cache hit. Any
    present `if:` key — string condition or YAML boolean — is rejected.
    """
    where = f"{workflow}/{job}"
    if "if" in step:
        raise AssertionError(
            f"{where}: make setup must run unconditionally (no `if:`; "
            f"a cache hit must never skip verification/builds; "
            f"found if={step.get('if')!r})")


def check_setup_job_wiring(doc, job, workflow="<doc>"):
    """One input-cache step (uses-only) strictly before `run: make setup`."""
    where = f"{workflow}/{job}"
    caches = cache_steps(doc, job)
    if len(caches) != 1:
        raise AssertionError(
            f"{where}: expected exactly 1 cache step, found {len(caches)}")
    order = [id(step) for step in steps_of(doc, job)]
    setups = [step for step in steps_of(doc, job)
              if step.get("run") == "make setup"]
    if not setups:
        raise AssertionError(f"{where}: no `run: make setup` step")
    for setup in setups:
        check_setup_unconditional(setup, workflow, job)
    if order.index(id(caches[0])) > order.index(id(setups[0])):
        raise AssertionError(f"{where}: cache must restore before setup")
    check_input_only_cache(caches[0], workflow, job)


def check_guard_job(doc, job, workflow="<doc>"):
    """Trusted guard jobs must not restore any cache."""
    if cache_steps(doc, job):
        raise AssertionError(
            f"{workflow}/{job}: guard job must not use actions/cache")


class ToolchainCacheStructureTests(unittest.TestCase):
    def test_no_step_mixes_uses_and_run(self):
        for workflow in WORKFLOWS:
            with self.subTest(workflow=workflow):
                check_step_exclusivity(load_workflow(workflow), workflow)

    def test_prepare_steps_keep_run_body(self):
        for workflow in WORKFLOWS:
            with self.subTest(workflow=workflow):
                check_prepare_bodies(load_workflow(workflow), workflow)

    def test_all_setup_jobs_wired_cache_before_setup(self):
        total = 0
        for workflow, jobs in EXPECTED_CACHE_JOBS.items():
            doc = load_workflow(workflow)
            for job in sorted(jobs):
                with self.subTest(workflow=workflow, job=job):
                    check_setup_job_wiring(doc, job, workflow)
                    total += 1
        expected = sum(len(jobs) for jobs in EXPECTED_CACHE_JOBS.values())
        self.assertEqual(total, expected, "every setup job must be wired")

    def test_no_unexpected_cache_steps(self):
        for workflow in WORKFLOWS:
            doc = load_workflow(workflow)
            with self.subTest(workflow=workflow):
                wired = {job for job in doc["jobs"]
                         if cache_steps(doc, job)}
                self.assertEqual(
                    wired, EXPECTED_CACHE_JOBS[workflow],
                    "cache steps only in the expected setup jobs")

    def test_cache_pin_is_full_sha(self):
        self.assertRegex(CACHE_PIN, r"actions/cache@[0-9a-f]{40}$")

    def test_no_job_level_env_is_added(self):
        # The artifact guard refuses job-level env (it could reroute the
        # guard's PATH/RUNNER_TEMP), so the cache uses the default
        # TOOLS_DIR location via uid-independent globs instead.
        for workflow in WORKFLOWS:
            text = (ROOT / workflow).read_text(encoding="utf-8")
            self.assertNotIn("TOOLS_DIR", text)

    def test_guard_jobs_have_no_cache(self):
        for workflow in WORKFLOWS:
            doc = load_workflow(workflow)
            for job in sorted(set(doc["jobs"]) & GUARD_JOBS):
                with self.subTest(workflow=workflow, job=job):
                    check_guard_job(doc, job, workflow)


class ToolchainCacheMutationTests(unittest.TestCase):
    """Each checker must RED on the exact violation it guards against."""

    def _doc(self):
        return load_workflow(".github/workflows/ci.yml"), "host-tests"

    def test_merged_uses_run_step_is_rejected(self):
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        steps = mutated["jobs"][job]["steps"]
        cache = next(step for step in steps
                     if CACHE_PIN in str(step.get("uses", "")))
        cache["run"] = "make setup"
        with self.assertRaises(AssertionError):
            check_step_exclusivity(mutated)

    def test_emptied_prepare_step_is_rejected(self):
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        steps = mutated["jobs"][job]["steps"]
        prepare = next(step for step in steps
                       if str(step.get("name", "")).startswith("Prepare"))
        del prepare["run"]
        with self.assertRaises(AssertionError):
            check_prepare_bodies(mutated)

    def test_bare_directory_cache_path_is_rejected(self):
        # The B2 product-cache violation: restoring the whole tools dir
        # reuses generated binaries/objects/shared libs without authenticity.
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        cache = cache_steps(mutated, job)[0]
        cache["with"]["path"] = "/tmp/oss-pce-cd-bios-tools-*"
        with self.assertRaises(AssertionError):
            check_input_only_cache(cache)

    def test_restore_keys_are_rejected(self):
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        cache = cache_steps(mutated, job)[0]
        cache["with"]["restore-keys"] = "toolchain-inputs-"
        with self.assertRaises(AssertionError):
            check_input_only_cache(cache)

    def test_unkeyed_toolchain_input_is_rejected(self):
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        cache = cache_steps(mutated, job)[0]
        cache["with"]["key"] = (
            "toolchain-inputs-${{ runner.os }}-"
            "${{ hashFiles('tools/dependencies.json') }}")
        with self.assertRaises(AssertionError):
            check_input_only_cache(cache)

    def test_setup_if_false_is_rejected(self):
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        setup = next(step for step in mutated["jobs"][job]["steps"]
                       if step.get("run") == "make setup")
        setup["if"] = False
        with self.assertRaises(AssertionError):
            check_setup_job_wiring(mutated, job)

    def test_cache_hit_gated_setup_is_rejected(self):
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        setup = next(step for step in mutated["jobs"][job]["steps"]
                       if step.get("run") == "make setup")
        setup["if"] = "steps.cache.outputs.cache-hit != 'true'"
        with self.assertRaises(AssertionError):
            check_setup_job_wiring(mutated, job)

    def test_deleted_setup_is_rejected(self):
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        mutated["jobs"][job]["steps"] = [
            step for step in mutated["jobs"][job]["steps"]
            if step.get("run") != "make setup"]
        with self.assertRaises(AssertionError):
            check_setup_job_wiring(mutated, job)

    def test_healthy_setup_stays_green(self):
        doc, job = self._doc()
        check_setup_job_wiring(doc, job)

    def test_reordered_cache_after_setup_is_rejected(self):
        doc, job = self._doc()
        mutated = copy.deepcopy(doc)
        steps = mutated["jobs"][job]["steps"]
        cache = next(step for step in steps
                     if CACHE_PIN in str(step.get("uses", "")))
        steps.remove(cache)
        setup_at = next(i for i, step in enumerate(steps)
                        if step.get("run") == "make setup")
        steps.insert(setup_at + 1, cache)
        with self.assertRaises(AssertionError):
            check_setup_job_wiring(mutated, job)

    def test_cache_in_guard_job_is_rejected(self):
        doc = load_workflow(".github/workflows/ci.yml")
        mutated = copy.deepcopy(doc)
        donor = cache_steps(mutated, "host-tests")[0]
        mutated["jobs"]["guard-verify"]["steps"].append(
            copy.deepcopy(donor))
        with self.assertRaises(AssertionError):
            check_guard_job(mutated, "guard-verify")


if __name__ == "__main__":
    unittest.main()
