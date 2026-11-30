"""Regression tests for `make clean` checkout anchoring (issue #584).

The clean target must remove the build/ of the checkout that owns the
Makefile, wherever make is invoked from, and must refuse (fail-closed, no
deletion) when the owning checkout cannot be identified exactly -- notably
when the checkout path contains spaces (MAKEFILE_LIST is
whitespace-separated, so $(lastword ...) mis-resolves) or when multiple -f
makefiles make ownership ambiguous.

These tests drive REAL GNU make against copies of the repository Makefile
inside isolated temporary directories, so the real repository build/ (and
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


if __name__ == "__main__":
    unittest.main()
