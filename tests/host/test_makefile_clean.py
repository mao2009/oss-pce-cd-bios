"""Regression tests for `make clean` checkout anchoring (issue #584).

The clean target must remove the build/ of the checkout that owns the
Makefile, wherever make is invoked from, and must refuse (fail-closed, no
deletion) when the owning checkout cannot be identified exactly -- notably
when the checkout path contains spaces (MAKEFILE_LIST is
whitespace-separated, so $(lastword ...) mis-resolves), when it contains '$'
(which the shell would expand inside the old double-quoted recipe), when
multiple -f makefiles make ownership ambiguous, when MAKEFILE_LIST is
overridden on the command line or via -e (which would redirect the anchor
onto an alien checkout), or when an external
REPO_ROOT / PCE_CLEAN_* override tries to redirect deletion.

These tests drive REAL GNU make against copies of the repository Makefile
(plus tools/clean.py, which the clean recipe resolves through the
protected PCE_CLEAN_TOOL environment entry) inside isolated temporary
directories, so the real repository build/ (and
other sessions' artifacts) are never touched: every fixture lives under
tempfile.TemporaryDirectory, every make invocation uses -f pointing at a
/tmp copy (never at the repository Makefile), and every cwd is inside /tmp.
A sentinel alien Makefile plus a protected build/ assert that an unrelated
directory is never deleted.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MAKE = shutil.which("make")


def _copy_repo_makefile(checkout: Path) -> Path:
    checkout.mkdir(parents=True, exist_ok=True)
    dest = checkout / "Makefile"
    dest.write_bytes((REPO / "Makefile").read_bytes())
    tools = checkout / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "clean.py").write_bytes((REPO / "tools" / "clean.py").read_bytes())
    return dest


def _run_make(args, cwd):
    return subprocess.run(
        [MAKE, *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=120,
    )


@unittest.skipUnless(MAKE, "GNU make is required for clean-target regression tests")
class CleanTargetTests(unittest.TestCase):
    def test_absolute_makefile_from_invoker_cwd_removes_checkout_build(self):
        """make -f <abs checkout Makefile> clean from another cwd removes checkout build only."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkout = tmp / "checkout"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            invoker = tmp / "elsewhere"
            (invoker / "build").mkdir(parents=True)
            (invoker / "build" / "precious.txt").write_text("not ours")
            result = _run_make(["-f", str(checkout / "Makefile"), "clean"], cwd=invoker)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertFalse((checkout / "build").exists())
            self.assertTrue((invoker / "build" / "precious.txt").is_file())

    def test_relative_makefile_path_removes_checkout_build(self):
        """Relative -f path from a parent directory still cleans the owning checkout."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkout = tmp / "real"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            invoker = tmp / "invoker"
            (invoker / "build").mkdir(parents=True)
            (invoker / "build" / "precious.txt").write_text("not ours")
            result = _run_make(["-f", "real/Makefile", "clean"], cwd=tmp)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertFalse((checkout / "build").exists())
            self.assertTrue((invoker / "build" / "precious.txt").is_file())

    def test_make_C_flag_cleans_target_checkout(self):
        """make -C <checkout> clean removes that checkout's build, not the invoker's."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkout = tmp / "checkout"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            invoker = tmp / "invoker"
            invoker.mkdir(parents=True)
            result = _run_make(["-C", str(checkout), "clean"], cwd=invoker)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertFalse((checkout / "build").exists())

    def test_default_clean_in_checkout_cwd(self):
        """Bare `make clean` with cwd inside the checkout removes ./build."""
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp, "checkout")
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            result = _run_make(["clean"], cwd=checkout)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertFalse((checkout / "build").exists())

    def test_space_path_absolute_refuses_and_preserves_build(self):
        """A checkout path with spaces is unidentifiable: clean must fail with nothing deleted."""
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp, "my checkout")
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            invoker = Path(tmp, "invoker")
            (invoker / "build").mkdir(parents=True)
            (invoker / "build" / "precious.txt").write_text("not ours")
            result = _run_make(["-f", str(checkout / "Makefile"), "clean"], cwd=invoker)
            self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((checkout / "build" / "artifact.bin").is_file())
            self.assertTrue((invoker / "build" / "precious.txt").is_file())

    def test_relative_space_path_with_alien_makefile_refuses(self):
        """R2 repro: relative space -f plus an unrelated checkout/Makefile must not delete alien build/."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # R2 layout: the real checkout path contains a space, so the old
            # $(lastword ...) truncated it onto victim/checkout/ and the alien
            # sentinel there let clean delete the wrong build/. The fix must
            # refuse with both builds preserved.
            real_checkout = tmp / "real checkout"
            _copy_repo_makefile(real_checkout)
            (real_checkout / "build").mkdir(parents=True)
            (real_checkout / "build" / "artifact.bin").write_bytes(b"x")
            victim = tmp / "victim"
            alien = victim / "checkout"
            alien.mkdir(parents=True)
            (alien / "Makefile").write_text("all:\n\t@echo alien\n", encoding="utf-8")
            (alien / "build").mkdir(parents=True)
            (alien / "build" / "precious.txt").write_text("not ours")
            result = _run_make(["-f", "../real checkout/Makefile", "clean"], cwd=victim)
            self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((real_checkout / "build" / "artifact.bin").is_file())
            self.assertTrue((alien / "build" / "precious.txt").is_file())

    def test_symlinked_checkout_cleans_real_build(self):
        """A symlinked path to a space-free checkout still cleans the real build, preserving the invoker."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkout = tmp / "checkout"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            link = tmp / "link-checkout"
            invoker = tmp / "invoker"
            (invoker / "build").mkdir(parents=True)
            (invoker / "build" / "precious.txt").write_text("not ours")
            try:
                os.symlink(checkout, link, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable: {exc}")
            result = _run_make(["-f", str(link / "Makefile"), "clean"], cwd=invoker)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertFalse((checkout / "build").exists())
            self.assertTrue((invoker / "build" / "precious.txt").is_file())

    def test_dollar_home_checkout_refuses_and_preserves_both_builds(self):
        """R3-1a: a literal '$' in the checkout name must not shell-expand onto an alien build/."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # Layout from the R3 review: the real checkout is literally named
            # `real$HOME`; with HOME='' the old double-quoted recipe expanded
            # the deletion target to the adjacent `real/` checkout (which
            # holds a sentinel Makefile) and deleted the alien build/ with
            # exit 0. The fix must refuse with both builds preserved.
            # (No shell is involved in the invocation: args go straight to
            # GNU make, and HOME is cleared only for the make process.)
            real_checkout = tmp / "real$HOME"
            _copy_repo_makefile(real_checkout)
            (real_checkout / "build").mkdir(parents=True)
            (real_checkout / "build" / "artifact.bin").write_bytes(b"x")
            alien = tmp / "real"
            _copy_repo_makefile(alien)
            (alien / "build").mkdir(parents=True)
            (alien / "build" / "precious.txt").write_text("not ours")
            env = dict(os.environ, HOME="")
            result = subprocess.run(
                [MAKE, "-f", str(real_checkout / "Makefile"), "clean"],
                cwd=str(tmp),
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
            self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((real_checkout / "build" / "artifact.bin").is_file())
            self.assertTrue((alien / "build" / "precious.txt").is_file())

    def test_command_line_repo_root_override_is_ignored(self):
        """R3-1b: `make REPO_ROOT=<alien>/ clean` must not redirect deletion."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkout = tmp / "real"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            alien = tmp / "alien"
            _copy_repo_makefile(alien)
            (alien / "build").mkdir(parents=True)
            (alien / "build" / "precious.txt").write_text("not ours")
            # The old recipe let the command line override the in-Makefile
            # REPO_ROOT assignment, so this deleted the alien build/ with
            # exit 0. `override' pins the in-Makefile value: the owning
            # checkout is cleaned and the alien is preserved.
            result = _run_make(
                ["-f", str(checkout / "Makefile"), "clean",
                 "REPO_ROOT=%s/" % alien],
                cwd=tmp,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertFalse((checkout / "build").exists())
            self.assertTrue((alien / "build" / "precious.txt").is_file())

    def test_internal_carrier_overrides_are_ignored(self):
        """PCE_CLEAN_* command-line and -e environment overrides must not redirect deletion."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for variant in ("cmdline", "dash_e"):
                checkout = tmp / ("real-%s" % variant)
                _copy_repo_makefile(checkout)
                (checkout / "build").mkdir(parents=True)
                (checkout / "build" / "artifact.bin").write_bytes(b"x")
                alien = tmp / ("alien-%s" % variant)
                _copy_repo_makefile(alien)
                (alien / "build").mkdir(parents=True)
                (alien / "build" / "precious.txt").write_text("not ours")
                if variant == "cmdline":
                    args = ["-f", str(checkout / "Makefile"), "clean",
                            "PCE_CLEAN_ANCHOR=%s/" % alien,
                            "PCE_CLEAN_TOOL=%s/tools/clean.py" % alien,
                            "REPO_ROOT=%s/" % alien]
                    result = _run_make(args, cwd=tmp)
                else:
                    env = dict(os.environ,
                               PCE_CLEAN_ANCHOR="%s/" % alien,
                               PCE_CLEAN_TOOL="%s/tools/clean.py" % alien,
                               PCE_CLEAN_WORDS="1",
                               REPO_ROOT="%s/" % alien)
                    result = subprocess.run(
                        [MAKE, "-e", "-f", str(checkout / "Makefile"), "clean"],
                        cwd=str(tmp),
                        capture_output=True,
                        text=True,
                        timeout=120,
                        env=env,
                    )
                self.assertEqual(0, result.returncode,
                                 "%s: %s" % (variant, result.stderr))
                self.assertFalse((checkout / "build").exists(), variant)
                self.assertTrue((alien / "build" / "precious.txt").is_file(), variant)

    def test_backtick_dirname_cleans_without_shell_evaluation(self):
        """A space-free backtick dirname is cleaned exactly; no command substitution may run."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # No spaces, so MAKEFILE_LIST stays one word and the anchor is
            # exact. The payload is a bare command name (no argument fits
            # without a space): if the recipe ever re-parsed the path as
            # shell code, the shell would try to run `touchMARKER`, fail
            # with "command not found", and delete nothing. Exact env
            # passing cleans the owning build with exit 0 instead.
            checkout = tmp / "bt`touchMARKER`end"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            invoker = tmp / "invoker"
            (invoker / "build").mkdir(parents=True)
            (invoker / "build" / "precious.txt").write_text("not ours")
            result = _run_make(["-f", str(checkout / "Makefile"), "clean"], cwd=invoker)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertNotIn("touchMARKER", result.stderr)
            self.assertFalse((checkout / "build").exists())
            self.assertTrue((invoker / "build" / "precious.txt").is_file())

    def test_makefile_list_cmdline_override_is_refused(self):
        """R4-1a: `make MAKEFILE_LIST=<alien>/ clean` must not redirect deletion."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkout = tmp / "real"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            alien = tmp / "alien"
            _copy_repo_makefile(alien)
            (alien / "build").mkdir(parents=True)
            (alien / "build" / "precious.txt").write_text("not ours")
            # MAKEFILE_LIST is command-line-overridable: without an origin
            # check the anchor and tool both resolve onto the alien
            # checkout and delete its build with exit 0. The fix refuses
            # with both builds preserved.
            result = _run_make(
                ["-f", str(checkout / "Makefile"), "clean",
                 "MAKEFILE_LIST=%s/Makefile" % alien],
                cwd=tmp,
            )
            self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((checkout / "build" / "artifact.bin").is_file())
            self.assertTrue((alien / "build" / "precious.txt").is_file())

    def test_makefile_list_env_override_is_refused(self):
        """R4-1b: `MAKEFILE_LIST=<alien>/ make -e clean` must not redirect deletion."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkout = tmp / "real"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            alien = tmp / "alien"
            _copy_repo_makefile(alien)
            (alien / "build").mkdir(parents=True)
            (alien / "build" / "precious.txt").write_text("not ours")
            env = dict(os.environ, MAKEFILE_LIST="%s/Makefile" % alien)
            result = subprocess.run(
                [MAKE, "-e", "-f", str(checkout / "Makefile"), "clean"],
                cwd=str(tmp),
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
            self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((checkout / "build" / "artifact.bin").is_file())
            self.assertTrue((alien / "build" / "precious.txt").is_file())

    def test_single_quote_dirname_cleans_correctly(self):
        """A single-quote dirname is cleaned exactly (quote audit: no breakout)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            checkout = tmp / "squote'dir"
            _copy_repo_makefile(checkout)
            (checkout / "build").mkdir(parents=True)
            (checkout / "build" / "artifact.bin").write_bytes(b"x")
            invoker = tmp / "invoker"
            (invoker / "build").mkdir(parents=True)
            (invoker / "build" / "precious.txt").write_text("not ours")
            result = _run_make(["-f", str(checkout / "Makefile"), "clean"], cwd=invoker)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertFalse((checkout / "build").exists())
            self.assertTrue((invoker / "build" / "precious.txt").is_file())


if __name__ == "__main__":
    unittest.main()
