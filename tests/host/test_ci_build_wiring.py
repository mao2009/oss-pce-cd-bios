"""Build independence contract (Issues #895/#849, Agent D).

Each test-executing worker builds its own pinned toolchain and fixture
(`make setup` then `make build`, in order, before any test step). Shared
build artifacts are deliberately NOT reused across workers: same-SHA
rebuilds are cheap, while a shared artifact would couple evidence to a
single producer and weaken the independent-rebuild checks (static repro,
verify-full handoff re-verification). verify-full rebuilds after the gate
evaluation for the same reason. This test pins that shape so a silent
common-build shortcut cannot slip in; introducing shared artifacts
requires an explicit contract change with guard review.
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
                    block = blocks[name]
                    self.assertIn("run: make setup", block)
                    setup_at = block.index("run: make setup")
                    other_runs = [m.start() for m in re.finditer(
                        r"(?m)^ +run: (?!make setup\b)", block)]
                    self.assertTrue(other_runs,
                                    "worker must run build/test steps")
                    self.assertLess(setup_at, min(other_runs),
                                    "setup must precede every build/test")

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
        # rebuild). A common-build design must update this contract.
        for workflow, jobs in WORKER_JOBS.items():
            blocks = _jobs(workflow)
            for name in jobs:
                with self.subTest(workflow=workflow, job=name):
                    self.assertNotIn("download-artifact",
                                     blocks[name].split("run: make build")[0]
                                     if "run: make build" in blocks[name]
                                     else blocks[name])


if __name__ == "__main__":
    unittest.main()
