"""Toolchain cache wiring contract (Issue #849, Agent C2).

Every job that builds the pinned toolchain from source (`make setup`)
must restore the exact-match cache first and resolve tools from the
cached directory. The cache key binds OS plus every input that changes
the toolchain bytes (pins, setup code, environment code), so a pin or
code change misses safely and rebuilds from source. No guard job may
gain a cache step (trusted boundary), and the cache pin is a full SHA.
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

CACHE_PIN = "actions/cache@d4323d4df104b026a6aa633fdb11d772146be0bf"
KEY_INPUTS = ("tools/dependencies.json", "tools/setup.py",
              "tools/environment.py")
GUARD_JOBS = {"guard-verify", "guard-bios-dev", "guard-core-harness",
              "guard-bcdbin-core", "verify", "bios-dev", "scope",
              "provenance", "planner"}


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


class ToolchainCacheTests(unittest.TestCase):
    def test_every_setup_job_restores_cache_first(self):
        for workflow in WORKFLOWS:
            for name, block in _jobs(workflow).items():
                if "run: make setup" not in block:
                    continue
                with self.subTest(workflow=workflow, job=name):
                    self.assertIn(CACHE_PIN, block)
                    setup_pos = block.index("run: make setup")
                    cache_pos = block.index(CACHE_PIN)
                    self.assertLess(cache_pos, setup_pos,
                                    "cache must restore before setup")

    def test_no_job_level_env_is_added(self):
        # The artifact guard refuses job-level env (it could reroute the
        # guard's PATH/RUNNER_TEMP), so the cache uses the default
        # TOOLS_DIR location via a uid-independent glob instead.
        for workflow in WORKFLOWS:
            text = (ROOT / workflow).read_text(encoding="utf-8")
            self.assertNotIn("TOOLS_DIR", text)

    def test_cache_path_uses_default_tools_dir_glob(self):
        # uid-suffixed default location; the glob keeps the workflow free
        # of uid assumptions and of refused job-level env.
        for workflow in WORKFLOWS:
            text = (ROOT / workflow).read_text(encoding="utf-8")
            if "actions/cache@" not in text:
                continue
            with self.subTest(workflow=workflow):
                self.assertIn("path: /tmp/oss-pce-cd-bios-tools-*", text)

    def test_cache_key_binds_toolchain_inputs(self):
        for workflow in WORKFLOWS:
            text = (ROOT / workflow).read_text(encoding="utf-8")
            if "actions/cache@" not in text:
                continue
            with self.subTest(workflow=workflow):
                for needle in KEY_INPUTS:
                    self.assertIn(needle, text)
                self.assertIn("hashFiles(", text)
                # No prefix restore-keys: a stale tree must never satisfy.
                self.assertNotIn("restore-keys", text)

    def test_guard_jobs_have_no_cache(self):
        for workflow in WORKFLOWS:
            for name, block in _jobs(workflow).items():
                if name in GUARD_JOBS:
                    with self.subTest(workflow=workflow, job=name):
                        self.assertNotIn("actions/cache@", block)


if __name__ == "__main__":
    unittest.main()
