"""Issue #835 item B-1: Pair-1 historical boundary focused regression.

Compares the pre-$35 overlapping 16 configs against the post-$35
(stub-$35) overlapping 16 configs, byte for byte, with the same DEV
input and the same pinned toolchain. The two trees are extracted with
``git archive`` of the pinned SHAs into isolated temp dirs (never
worktrees, never the repository); nothing is committed, no commercial
media and no ./rom/ content is touched at any point.

Evidence basis: tests/fixtures/pair1_b1_evidence.json (16 old/new
SHA256 pairs, DEV input identity, pins, method). The opt-in test below
re-executes the comparison mechanically and cross-checks the rebuilt
ROMs against the vendored SHAs, so a tampered evidence file cannot
pass silently.

Execution is explicit opt-in: set OSS_PCE_RUN_PAIR1=1 (requires full
git history containing both SHAs plus the pinned cc65 toolchain;
takes minutes). Without opt-in the test SKIPs with an explicit reason
-- never a vacuous PASS. With opt-in, every problem (missing config,
build failure, input mismatch, byte difference) FAILS; nothing is
converted to SKIP or PASS.

Synthetic RED proofs (always run, no opt-in needed) exercise the same
comparison oracle used by the opt-in test:
identical input GREENs; a 1-byte flip, a non-$35-byte flip, a missing
config and a mismatched DEV input are all rejected.
"""
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_PATH = ROOT / "tests" / "fixtures" / "pair1_b1_evidence.json"

OPT_IN_ENV = "OSS_PCE_RUN_PAIR1"
ROM_SIZE = 262144


def load_evidence():
    with open(EVIDENCE_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def compare_roms(old_bytes, new_bytes):
    """Byte-compare two ROM images. Returns (identical, diff_count).

    Raises ValueError on missing/empty inputs (a dropped config is a
    harness failure, never a silent pass).
    """
    if not old_bytes or not new_bytes:
        raise ValueError("comparison needs both ROM images (missing config)")
    if len(old_bytes) != len(new_bytes):
        return False, -1
    diffs = sum(1 for a, b in zip(old_bytes, new_bytes) if a != b)
    return diffs == 0, diffs


def check_dev_input(testcase, built_sha256, pinned_sha256):
    testcase.assertEqual(
        built_sha256, pinned_sha256,
        "DEV input identity broken (different input, no comparison)")


def check_config(testcase, config_id, old_bytes, new_bytes,
                 expected_old_sha256, expected_new_sha256):
    if not old_bytes or not new_bytes:
        raise ValueError(
            f"{config_id}: missing ROM image (config dropped)")
    testcase.assertEqual(len(old_bytes), ROM_SIZE,
                         f"{config_id}: old ROM size changed")
    testcase.assertEqual(len(new_bytes), ROM_SIZE,
                         f"{config_id}: new ROM size changed")
    testcase.assertEqual(hashlib.sha256(old_bytes).hexdigest(),
                         expected_old_sha256,
                         f"{config_id}: old rebuild != evidence")
    testcase.assertEqual(hashlib.sha256(new_bytes).hexdigest(),
                         expected_new_sha256,
                         f"{config_id}: new rebuild != evidence")
    identical, diffs = compare_roms(old_bytes, new_bytes)
    testcase.assertTrue(
        identical,
        f"{config_id}: ROMs differ ({diffs} bytes)")


def _git(args, **kwargs):
    proc = subprocess.run(["git", "-C", str(ROOT)] + args,
                          capture_output=True, text=True, timeout=600,
                          **kwargs)
    if proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {proc.stderr[-2000:]}")
    return proc.stdout


def _extract_tree(sha, dest):
    dest.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["git", "-C", str(ROOT), "archive", sha],
                          capture_output=True, timeout=600)
    if proc.returncode != 0:
        raise AssertionError(
            f"git archive {sha} failed: "
            f"{proc.stderr.decode('utf-8', 'replace')[-2000:]}")
    if not proc.stdout:
        raise AssertionError(f"git archive {sha} produced no output")
    with tempfile.NamedTemporaryFile(suffix=".tar") as tmp:
        tmp.write(proc.stdout)
        tmp.flush()
        with tarfile.open(tmp.name) as tar:
            tar.extractall(dest)


BUILD_ORIG = """
import sys; sys.path.insert(0, "{tools}")
from pathlib import Path
from unittest.mock import patch
import build_rom
out = Path("{out}")
with patch("sys.argv", ["build_rom.py", "--mode", "debug", "--output", str(out)]):
    assert build_rom.main() == 0
print(out / "dev-only-not-compatible-syscard3.pce")
"""

BUILD_16 = """
import sys; sys.path.insert(0, "{tools}")
from pathlib import Path
import itertools, hashlib, json
import build_ipl_loader_g5_2base as b2
orig = Path("{orig}")
results = {{}}
for combo in itertools.product(["stub", "experimental"], repeat=4):
    cfg = dict(zip(("cd_4a", "cd_25", "cd_24", "cd_36"), combo))
    variant = "pair1-" + "".join("e" if v == "experimental" else "s" for v in combo)
    td = Path("{out}") / variant
    td.mkdir(parents=True, exist_ok=True)
    {extra}
    rom, syms = b2.build_ipl_loader_g5_rom(orig, td, 0x109, "debug", variant, ["-D", "IPL_PUBLIC"], track=2, **cfg)
    data = rom.read_bytes()
    (td / "rom.bin").write_bytes(data)
    results["-".join(combo)] = hashlib.sha256(data).hexdigest()
print(json.dumps(results, sort_keys=True))
"""


def _run_build(code, tools_dir, env):
    run_env = dict(env)
    run_env["TOOLS_DIR"] = os.environ.get("TOOLS_DIR", "")
    run_env["JOBS"] = os.environ.get("JOBS", "2")
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, timeout=1200, cwd=str(tools_dir),
                          env=run_env)
    if proc.returncode != 0:
        raise AssertionError(
            "historical build failed:\n" + proc.stdout[-2000:] +
            proc.stderr[-2000:])
    return proc.stdout


class Pair1OracleTest(unittest.TestCase):
    """Synthetic RED proofs for the comparison oracle (always run)."""

    def test_identical_inputs_green(self):
        blob = bytes(256)
        identical, diffs = compare_roms(blob, bytes(blob))
        self.assertTrue(identical)
        self.assertEqual(diffs, 0)

    def test_single_byte_flip_is_red(self):
        old = bytearray(256)
        new = bytearray(old)
        new[17] ^= 0x01
        identical, diffs = compare_roms(bytes(old), bytes(new))
        self.assertFalse(identical)
        self.assertEqual(diffs, 1)

    def test_non_35_vector_byte_flip_is_red(self):
        old = bytearray(256)
        new = bytearray(old)
        new[0x40] ^= 0xFF
        identical, diffs = compare_roms(bytes(old), bytes(new))
        self.assertFalse(identical)
        with self.assertRaises(AssertionError):
            check_config(self, "synth", bytes(old), bytes(new),
                         hashlib.sha256(bytes(old)).hexdigest(),
                         hashlib.sha256(bytes(old)).hexdigest())

    def test_missing_config_is_red(self):
        with self.assertRaises(ValueError):
            compare_roms(b"", bytes(16))
        with self.assertRaises(ValueError):
            check_config(self, "synth-missing", b"", bytes(16),
                         "x" * 64, "y" * 64)

    def test_different_dev_input_is_rejected(self):
        with self.assertRaises(AssertionError):
            check_dev_input(self, "a" * 64, "b" * 64)

    def test_evidence_file_is_self_consistent(self):
        evidence = load_evidence()
        self.assertEqual(len(evidence["configs"]), 16)
        self.assertEqual(evidence["result"]["differ"], 0)
        self.assertEqual(evidence["result"]["identical"], 16)
        self.assertEqual(evidence["result"]["total"], 16)
        for config in evidence["configs"]:
            self.assertTrue(config["byte_identical"])
            self.assertEqual(config["diff_bytes"], 0)
            self.assertEqual(len(config["pre_sha256"]), 64)
            self.assertEqual(len(config["post_sha256"]), 64)


class Pair1BoundaryTest(unittest.TestCase):
    """Opt-in mechanical re-execution of the Pair-1 comparison."""

    def test_pair1_boundary_reproduces(self):
        if os.environ.get(OPT_IN_ENV) != "1":
            self.skipTest(
                f"explicit opt-in only: set {OPT_IN_ENV}=1 (needs full "
                "git history with both SHAs plus the pinned cc65 "
                "toolchain; takes minutes)")
        evidence = load_evidence()
        old_sha = evidence["pre"]["sha"]
        new_sha = evidence["post"]["sha"]
        for sha in (old_sha, new_sha):
            kind = _git(["cat-file", "-t", sha]).strip()
            self.assertEqual(kind, "commit", f"{sha} unavailable")
        for tree in ("pre", "post"):
            deps = json.loads(_git(
                ["show", f"{evidence[tree]['sha']}:tools/dependencies.json"]))
            self.assertEqual(
                deps["cc65"]["revision"][:9],
                evidence[tree]["cc65_revision"][:9],
                f"{tree} cc65 pin changed")
        with tempfile.TemporaryDirectory(prefix="pair1-old-") as old_dir, \
                tempfile.TemporaryDirectory(prefix="pair1-new-") as new_dir:
            old_root, new_root = Path(old_dir), Path(new_dir)
            _extract_tree(old_sha, old_root)
            _extract_tree(new_sha, new_root)
            env = dict(os.environ)
            old_orig = _run_build(
                BUILD_ORIG.format(tools=old_root / "tools",
                                  out=old_root / "orig-out"),
                old_root / "tools", env).strip().splitlines()[-1]
            new_orig = _run_build(
                BUILD_ORIG.format(tools=new_root / "tools",
                                  out=new_root / "orig-out"),
                new_root / "tools", env).strip().splitlines()[-1]
            old_orig_sha = hashlib.sha256(
                Path(old_orig).read_bytes()).hexdigest()
            new_orig_sha = hashlib.sha256(
                Path(new_orig).read_bytes()).hexdigest()
            check_dev_input(self, old_orig_sha,
                            evidence["dev_input"]["sha256"])
            check_dev_input(self, new_orig_sha,
                            evidence["dev_input"]["sha256"])
            old_json = _run_build(
                BUILD_16.format(tools=old_root / "tools",
                                orig=old_orig, out=old_root / "m16",
                                extra=""),
                old_root / "tools", env).strip().splitlines()[-1]
            new_json = _run_build(
                BUILD_16.format(tools=new_root / "tools",
                                orig=new_orig, out=new_root / "m16",
                                extra='cfg["cd_35"] = "stub"'),
                new_root / "tools", env).strip().splitlines()[-1]
            old_built, new_built = json.loads(old_json), json.loads(new_json)
            by_id = {c["id"]: c for c in evidence["configs"]}
            self.assertEqual(sorted(old_built), sorted(by_id))
            self.assertEqual(sorted(new_built), sorted(by_id))
            for config_id in sorted(by_id):
                with self.subTest(config=config_id):
                    old_bin = (old_root / "m16" /
                               ("pair1-" + "".join(
                                   "e" if v == "experimental" else "s"
                                   for v in config_id.split("-"))) /
                               "rom.bin").read_bytes()
                    new_bin = (new_root / "m16" /
                               ("pair1-" + "".join(
                                   "e" if v == "experimental" else "s"
                                   for v in config_id.split("-"))) /
                               "rom.bin").read_bytes()
                    check_config(self, config_id, old_bin, new_bin,
                                 by_id[config_id]["pre_sha256"],
                                 by_id[config_id]["post_sha256"])


if __name__ == "__main__":
    unittest.main()
