"""Hermetic host tests for scripts/fetch-desktop-deps-userspace.sh (R18 Track A + Wave-8 P1 + R19).

Every case isolates HOME/PREFIX in fresh temp dirs and shadows curl, tar,
cmake, pkg-config, gcc and g++ with fakes on PATH, so no test performs a
real network fetch or system mutation. The one real requirement is bash plus
coreutils/timeout from the host PATH (appended after the fake bin).

Covered contract (R17-4 plus R18-1 physical-path root refusal and R18-3
strict marker/prefix consistency, plus Wave-8 P1 fail-fast hardening,
plus R19 marker safety / shared post-verify / pre-mkdir ancestor walk /
reuse invalidation):
- fail-fast PREFIX handling (absolute-only, traversal /../ /./ refusal,
  leading-// collapse + trailing-slash loop-strip, symlink refusal,
  mkdir/cd/pwd plus physical==logical-canonical pwd -P check, whitespace-safe
  quoting, no download and no caller-CWD pollution on failure),
- version allowlist (SDL_VERSION/CMAKE_VERSION strict X.Y.Z before any
  mkdir/curl; traversal/flag-injection spellings BLOCKED with exit 1),
- pre-seeded child symlink guards (build-sdl, SDL3-$VERSION, tarballs
  refused before use; GNU tar strips leading / by default, no -P flag),
- pin/provenance truthfulness (READY prints the pkg-config-verified actual
  version; mismatches fail closed and never print READY),
- marker safety (R19-1: symlink/hardlink/non-regular markers BLOCK exit 1
  before any read, clobber never overrides; secure mktemp + atomic mv
  publish; reuse never rewrites the marker),
- shared post-verify (R19-2: reuse and post-install share one verifier;
  verification-impossible fails closed; install without a local pc never
  adopts an external same-version pc),
- pre-mkdir ancestor walk (R19-3: symlink/non-dir ancestors BLOCK before
  any mkdir; outside targets gain no child dir),
- reuse invalidation (R19-4: build entry removes the stale regular marker
  first; partial failure leaves no marker so the next request BLOCKs),
- cmake configure failure stops the run (stale marker invalidated, no READY).
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "fetch-desktop-deps-userspace.sh"
ENV_DOC = ROOT / "docs" / "development-environment.md"

BASH = shutil.which("bash") or "/bin/bash"
REAL_PATH = os.environ.get("PATH", "/usr/bin:/bin")

CANONICAL_VERSION = "3.2.28"
OLD_VERSION = "3.2.10"


FAKE_CURL = """#!/bin/bash
echo "curl $*" >> "${FAKE_LOG_DIR:-/tmp}/curl.log"
if [ "${MOCK_CURL_FAIL:-0}" = "1" ]; then echo "mock curl: injected failure" >&2; exit 1; fi
out=""
prev=""
for a in "$@"; do
  if [ "$prev" = "-o" ]; then out="$a"; fi
  prev="$a"
done
if [ -n "$out" ]; then : > "$out"; fi
exit 0
"""

FAKE_TAR = """#!/bin/bash
echo "tar $*" >> "${FAKE_LOG_DIR:-/tmp}/tar.log"
if [ "${MOCK_TAR_FAIL:-0}" = "1" ]; then echo "mock tar: injected failure" >&2; exit 1; fi
for a in "$@"; do
  case "$a" in
    cmake-*.tar.gz)
      ver="${a#cmake-}"; ver="${ver%.tar.gz}"
      mkdir -p "cmake-${ver}/bin"
      printf '#!/bin/bash\\nexit 0\\n' > "cmake-${ver}/bin/cmake"
      chmod +x "cmake-${ver}/bin/cmake" ;;
    SDL3-*.tar.gz)
      if [ "${MOCK_TAR_NO_SRCDIR:-0}" = "1" ]; then continue; fi
      ver="${a#SDL3-}"; ver="${ver%.tar.gz}"
      mkdir -p "SDL3-${ver}" ;;
  esac
done
exit 0
"""

FAKE_CMAKE = """#!/bin/bash
echo "cmake $*" >> "${FAKE_LOG_DIR:-/tmp}/cmake.log"
if [ "${MOCK_CMAKE_FAIL:-0}" = "1" ]; then echo "mock cmake: injected failure" >&2; exit 1; fi
prev=""
for a in "$@"; do
  if [ "$prev" = "-B" ]; then mkdir -p "$a"; fi
  prev="$a"
done
if [ "${1:-}" = "--install" ]; then
  if [ "${MOCK_INSTALL_NO_PC:-0}" = "1" ]; then echo "mock cmake: install ok, no local pc" >> "${FAKE_LOG_DIR:-/tmp}/cmake.log"; exit 0; fi
  ver="${SDL_VERSION:-3.2.28}"
  mkdir -p "${PREFIX}/lib/pkgconfig"
  printf 'prefix=%s\\nexec_prefix=${prefix}\\nlibdir=${prefix}/lib\\nincludedir=${prefix}/include\\nName: sdl3\\nDescription: mock SDL3\\nVersion: %s\\n' "$PREFIX" "$ver" > "${PREFIX}/lib/pkgconfig/sdl3.pc"
fi
exit 0
"""

FAKE_PKG_CONFIG = """#!/bin/bash
# Mock pkg-config: --exists/--modversion/--path/--variable=libdir for sdl3
# from PREFIX pc files first, then outer PKG_CONFIG_PATH entries (PREFIX
# shadows outer, as in the script).
find_pc() {
  local d
  for d in "${PREFIX}/lib/pkgconfig" "${PREFIX}/lib64/pkgconfig"; do
    if [ -f "$d/sdl3.pc" ]; then printf '%s' "$d/sdl3.pc"; return 0; fi
  done
  local IFS=':'
  local rest="${PKG_CONFIG_PATH:-}"
  # PREFIX entries were prepended by the script; skip them in the outer scan.
  local -a dirs=()
  read -ra dirs <<< "$rest" || true
  for d in ${dirs[@]+"${dirs[@]}"}; do
    case "$d" in
      "${PREFIX}"/lib/pkgconfig|"${PREFIX}"/lib64/pkgconfig) continue ;;
    esac
    if [ -f "$d/sdl3.pc" ]; then printf '%s' "$d/sdl3.pc"; return 0; fi
  done
  return 1
}
case "$*" in
  *--path*)
    if [ "${MOCK_PKG_FAIL_PATH:-0}" = "1" ]; then printf '%s\n' "${PREFIX}/lib/pkgconfig/sdl3.pc"; exit 1; fi
    if [ "${MOCK_PKG_EMPTY_PATH:-0}" = "1" ]; then exit 0; fi
    pc="$(find_pc)" || { echo "mock pkg-config: sdl3 not found" >&2; exit 1; }
    printf '%s\\n' "$pc"
    exit 0 ;;
  *--variable=libdir*)
    if [ "${MOCK_PKG_FAIL_LIBDIR:-0}" = "1" ]; then printf '%s\n' "${PREFIX}/lib"; exit 1; fi
    if [ "${MOCK_PKG_EMPTY_LIBDIR:-0}" = "1" ]; then exit 0; fi
    pc="$(find_pc)" || { echo "mock pkg-config: sdl3 not found" >&2; exit 1; }
    libdir="$(grep '^libdir=' "$pc" | head -n 1 | cut -d= -f2-)"
    if [ -z "$libdir" ]; then
      prefix_val="$(grep '^prefix=' "$pc" | head -n 1 | cut -d= -f2-)"
      libdir="${prefix_val}/lib"
    else
      prefix_val="$(grep '^prefix=' "$pc" | head -n 1 | cut -d= -f2-)"
      exec_prefix="$(grep '^exec_prefix=' "$pc" | head -n 1 | cut -d= -f2-)"
      if [ -z "$exec_prefix" ]; then exec_prefix="$prefix_val"; fi
      # Expand pkg-config variables the way real pkg-config would.
      exec_prefix="$(printf '%s' "$exec_prefix" | sed -e "s|\\${prefix}|${prefix_val}|g")"
      libdir="$(printf '%s' "$libdir" | sed -e "s|\\${exec_prefix}|${exec_prefix}|g" -e "s|\\${prefix}|${prefix_val}|g")"
    fi
    printf '%s\\n' "$libdir"
    exit 0 ;;
  *--exists*)
    if find_pc >/dev/null 2>&1; then exit 0; else exit 1; fi ;;
  *--modversion*)
    if [ "${MOCK_PKG_FAIL_MODVERSION:-0}" = "1" ]; then printf '%s\n' "${SDL_VERSION:-3.2.28}"; exit 1; fi
    pc="$(find_pc)" || { echo "mock pkg-config: sdl3 not found" >&2; exit 1; }
    grep '^Version:' "$pc" | head -n 1 | awk '{print $2}'
    exit 0 ;;
esac
exit 0
"""

FAKE_GCC = """#!/bin/bash
for a in "$@"; do
  case "$a" in
    -print-file-name=libGL.so)
      if [ "${MOCK_GL_PRESENT:-0}" = "1" ]; then echo "/usr/lib/x86_64-linux-gnu/libGL.so"; else echo "libGL.so"; fi
      exit 0 ;;
  esac
done
exit 0
"""


def _write_fake(bin_dir, name, content):
    p = bin_dir / name
    p.write_text(content)
    p.chmod(0o755)
    return p


def _write_pc_file(prefix, version):
    pc_dir = Path(prefix) / "lib" / "pkgconfig"
    pc_dir.mkdir(parents=True, exist_ok=True)
    (pc_dir / "sdl3.pc").write_text(
        "prefix=%s\nexec_prefix=${prefix}\nlibdir=${prefix}/lib\n"
        "includedir=${prefix}/include\nName: sdl3\nDescription: mock SDL3\n"
        "Version: %s\n" % (prefix, version)
    )


def _write_pc_file_with_libdir(prefix, version, libdir):
    pc_dir = Path(prefix) / "lib" / "pkgconfig"
    pc_dir.mkdir(parents=True, exist_ok=True)
    (pc_dir / "sdl3.pc").write_text(
        "prefix=%s\nexec_prefix=${prefix}\nlibdir=%s\n"
        "includedir=${prefix}/include\nName: sdl3\nDescription: mock SDL3\n"
        "Version: %s\n" % (prefix, libdir, version)
    )


class FetchDesktopDepsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fetch-deps-test-")
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.fakebin = self.work / "fakebin"
        self.fakebin.mkdir()
        self.logdir = self.work / "logs"
        self.logdir.mkdir()
        self.caller = self.work / "caller"
        self.caller.mkdir()
        _write_fake(self.fakebin, "curl", FAKE_CURL)
        _write_fake(self.fakebin, "tar", FAKE_TAR)
        _write_fake(self.fakebin, "cmake", FAKE_CMAKE)
        _write_fake(self.fakebin, "pkg-config", FAKE_PKG_CONFIG)
        _write_fake(self.fakebin, "gcc", FAKE_GCC)
        _write_fake(self.fakebin, "g++", FAKE_GCC)

    def _run(self, prefix, extra_env=None, args=(), outer_pc_dir=None):
        env = {
            "PATH": str(self.fakebin) + os.pathsep + REAL_PATH,
            "HOME": str(self.work / "home"),
            "PREFIX": prefix,
            "SDL_VERSION": CANONICAL_VERSION,
            "JOBS": "1",
            "BUILD_TIMEOUT": "60",
            "FAKE_LOG_DIR": str(self.logdir),
            "PKG_CONFIG_PATH": str(outer_pc_dir) if outer_pc_dir else "",
            "LD_LIBRARY_PATH": "",
        }
        if extra_env:
            env.update(extra_env)
        (self.work / "home").mkdir(exist_ok=True)
        before = sorted(p.name for p in self.caller.iterdir())
        proc = subprocess.run(
            [BASH, str(SCRIPT)] + list(args),
            env=env,
            cwd=str(self.caller),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
        after = sorted(p.name for p in self.caller.iterdir())
        return proc, before, after

    def _log_exists(self, name):
        return (self.logdir / name).exists()

    def test_relative_prefix_refused_before_download(self):
        proc, before, after = self._run("relative/prefix")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("absolute", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_file_prefix_mkdir_fails_before_download(self):
        blocker = self.work / "blocker"
        blocker.write_text("not a dir")
        proc, before, after = self._run(str(blocker))
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_tar_failure_stops_without_cwd_pollution(self):
        prefix = str(self.work / "prefix-tar-fail")
        proc, before, after = self._run(
            prefix, extra_env={"MOCK_TAR_FAIL": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_cmake_configure_failure_stops_without_ready(self):
        prefix = str(self.work / "prefix-cmake-fail")
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_CMAKE_FAIL": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)

    def test_preseeded_outer_different_version_fails_no_false_ready(self):
        outer = self.work / "outer-pkg"
        outer.mkdir()
        (outer / "sdl3.pc").write_text(
            "prefix=/opt/outer\nexec_prefix=${prefix}\nName: sdl3\n"
            "Description: outer SDL3\nVersion: %s\n" % OLD_VERSION)
        prefix = str(self.work / "prefix-outer-seed")
        proc, _before, _after = self._run(prefix, outer_pc_dir=outer)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("mismatch", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "must stop before any download on version mismatch")

    def test_marker_mismatch_fails_closed_by_default(self):
        prefix = str(self.work / "prefix-stale")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, OLD_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n" % (OLD_VERSION, OLD_VERSION))
        proc, _before, _after = self._run(prefix)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("--allow-clobber", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "must not rebuild without opt-in")

    def test_marker_mismatch_allow_clobber_rebuilds_and_ready(self):
        prefix = str(self.work / "prefix-clobber")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, OLD_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n" % (OLD_VERSION, OLD_VERSION))
        proc, _before, _after = self._run(prefix, args=("--allow-clobber",))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            "DESKTOP-DEPS-READY: cmake + SDL3 %s" % CANONICAL_VERSION,
            proc.stdout)
        marker = Path(prefix, ".verified-sdl3").read_text()
        self.assertIn("version=%s" % CANONICAL_VERSION, marker)
        self.assertTrue(self._log_exists("curl.log"),
                        "opt-in rebuild must re-download")

    def test_matching_marker_reuses_prefix_without_download(self):
        prefix = str(self.work / "prefix-reuse")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n"
            % (CANONICAL_VERSION, CANONICAL_VERSION))
        proc, _before, _after = self._run(prefix)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            "DESKTOP-DEPS-READY: cmake + SDL3 %s" % CANONICAL_VERSION,
            proc.stdout)
        self.assertFalse(self._log_exists("curl.log"),
                         "matching marker must skip the download")
        self.assertFalse(self._log_exists("cmake.log"),
                         "matching marker must skip the rebuild")

    def test_fresh_prefix_builds_and_writes_marker_with_actual_version(self):
        prefix = str(self.work / "prefix-fresh")
        proc, _before, _after = self._run(prefix)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            "DESKTOP-DEPS-READY: cmake + SDL3 %s" % CANONICAL_VERSION,
            proc.stdout)
        marker = Path(prefix, ".verified-sdl3")
        self.assertTrue(marker.is_file())
        content = marker.read_text()
        self.assertIn("version=%s" % CANONICAL_VERSION, content)
        self.assertIn("rev=", content)
        self.assertTrue(self._log_exists("curl.log"))
        self.assertTrue(self._log_exists("cmake.log"))

    def test_symlink_prefix_refused_before_download(self):
        link = self.work / "linkroot"
        link.symlink_to("/")
        proc, before, after = self._run(str(link))
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertIn("symlink", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"),
                         "symlink PREFIX must stop before any download")
        self.assertFalse(self._log_exists("tar.log"))
        self.assertFalse(self._log_exists("cmake.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_double_slash_prefix_refused_as_physical_root(self):
        proc, before, after = self._run("//")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"),
                         "physical-root PREFIX must stop before any download")
        self.assertFalse(self._log_exists("tar.log"))
        self.assertFalse(self._log_exists("cmake.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_whitespace_prefix_builds(self):
        prefix = str(self.work / "prefix with space")
        proc, before, after = self._run(prefix)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            "DESKTOP-DEPS-READY: cmake + SDL3 %s" % CANONICAL_VERSION,
            proc.stdout)
        marker = Path(prefix, ".verified-sdl3")
        self.assertTrue(marker.is_file())
        self.assertIn("version=%s" % CANONICAL_VERSION, marker.read_text())

    def test_empty_rev_marker_fails_closed_and_clobber_rebuilds(self):
        prefix = str(self.work / "prefix-empty-rev")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=\n" % CANONICAL_VERSION)
        proc, _before, _after = self._run(prefix)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("--allow-clobber", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "empty rev must not rebuild without opt-in")
        proc2, _b2, _a2 = self._run(prefix, args=("--allow-clobber",))
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertIn("DESKTOP-DEPS-READY", proc2.stdout)
        marker = Path(prefix, ".verified-sdl3").read_text()
        self.assertIn("version=%s" % CANONICAL_VERSION, marker)
        self.assertNotIn("rev=\n", marker)
        self.assertTrue(self._log_exists("curl.log"))

    def test_missing_rev_marker_fails_closed(self):
        prefix = str(self.work / "prefix-missing-rev")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\n" % CANONICAL_VERSION)
        proc, _before, _after = self._run(prefix)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("--allow-clobber", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"))

    def test_garbage_rev_marker_fails_closed(self):
        prefix = str(self.work / "prefix-garbage-rev")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=bogus\n" % CANONICAL_VERSION)
        proc, _before, _after = self._run(prefix)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("--allow-clobber", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"))

    def test_canonical_git_rev_marker_reuses_without_download(self):
        prefix = str(self.work / "prefix-canonical-rev")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=7f3ae3d57459e59943a4ecfefc8f6277ec6bf540\n"
            % CANONICAL_VERSION)
        proc, _before, _after = self._run(prefix)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertFalse(self._log_exists("cmake.log"))

    def test_external_same_version_with_marker_fails_closed(self):
        outer = self.work / "outer-same"
        outer.mkdir()
        (outer / "sdl3.pc").write_text(
            "prefix=/opt/outer\nexec_prefix=${prefix}\nlibdir=/opt/outer/lib\n"
            "Name: sdl3\nDescription: outer SDL3\nVersion: %s\n"
            % CANONICAL_VERSION)
        prefix = str(self.work / "prefix-ext-same")
        Path(prefix).mkdir(parents=True)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n"
            % (CANONICAL_VERSION, CANONICAL_VERSION))
        proc, _before, _after = self._run(prefix, outer_pc_dir=outer)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("--allow-clobber", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "external SDL3 must not be adopted as READY")
        proc2, _b2, _a2 = self._run(
            prefix, outer_pc_dir=outer, args=("--allow-clobber",))
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertIn("DESKTOP-DEPS-READY", proc2.stdout)
        self.assertTrue(self._log_exists("curl.log"))

    def test_libdir_outside_prefix_fails_closed(self):
        prefix = str(self.work / "prefix-libdir-out")
        Path(prefix).mkdir(parents=True)
        _write_pc_file_with_libdir(prefix, CANONICAL_VERSION, "/opt/outer/lib")
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n"
            % (CANONICAL_VERSION, CANONICAL_VERSION))
        proc, _before, _after = self._run(prefix)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))

    def test_reuse_does_not_rewrite_marker(self):
        prefix = str(self.work / "prefix-reuse-nowrap")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        before_marker = ("version=%s\nrev=tarball:release-%s\n"
                         % (CANONICAL_VERSION, CANONICAL_VERSION))
        Path(prefix, ".verified-sdl3").write_text(before_marker)
        mtime_before = Path(prefix, ".verified-sdl3").stat().st_mtime_ns
        proc, _before, _after = self._run(prefix)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertEqual(Path(prefix, ".verified-sdl3").read_text(),
                         before_marker)
        self.assertEqual(Path(prefix, ".verified-sdl3").stat().st_mtime_ns,
                         mtime_before)

    def test_build_without_srcdir_blocked_never_synthesizes(self):
        prefix = str(self.work / "prefix-no-srcdir")
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_TAR_NO_SRCDIR": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(Path(prefix, ".verified-sdl3").exists(),
                         "absent source dir must never synthesize a marker")

    def test_rebuild_failure_invalidates_marker_no_reuse(self):
        # R19-4: build entry removes the stale regular marker first, so a
        # configure-time failure (MOCK_CMAKE_FAIL) leaves no marker
        # (history is only the logged old version string, not a file the
        # next request can reuse). This is NOT a partial-write install
        # failure; the true partial-write variant is tracked in issue #978.
        prefix = str(self.work / "prefix-rebuild-fail")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, OLD_VERSION)
        stale = ("version=%s\nrev=tarball:release-%s\n"
                 % (OLD_VERSION, OLD_VERSION))
        Path(prefix, ".verified-sdl3").write_text(stale)
        proc, _before, _after = self._run(
            prefix, args=("--allow-clobber",),
            extra_env={"MOCK_CMAKE_FAIL": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(Path(prefix, ".verified-sdl3").exists(),
                         "partial failure must leave no marker to reuse")
        self.assertIn(OLD_VERSION, proc.stdout + proc.stderr,
                      "old version history must be logged, not kept as a file")
        proc2, _b2, _a2 = self._run(
            prefix, extra_env={"SDL_VERSION": OLD_VERSION})
        self.assertNotEqual(proc2.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc2.stdout)

    def test_wave8_traversal_sdl_version_blocked_before_download(self):
        prefix = str(self.work / "prefix-ver-traversal")
        proc, before, after = self._run(
            prefix, extra_env={"SDL_VERSION": "../outside-probe"})
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"),
                         "traversal version must stop before any download")
        self.assertFalse(self._log_exists("tar.log"))
        self.assertFalse(self._log_exists("cmake.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")
        self.assertFalse((self.work / "outside-probe").exists())
        self.assertFalse(Path(prefix).exists())

    def test_wave8_non_numeric_sdl_version_blocked(self):
        prefix = str(self.work / "prefix-ver-nonnumeric")
        proc, before, after = self._run(
            prefix, extra_env={"SDL_VERSION": "latest"})
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_wave8_traversal_cmake_version_blocked_before_download(self):
        prefix = str(self.work / "prefix-cmake-ver")
        proc, before, after = self._run(
            prefix, extra_env={"CMAKE_VERSION": "../evil"})
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_wave8_parent_symlink_prefix_refused(self):
        real = self.work / "real-outside"
        real.mkdir()
        (self.work / "parent-link").symlink_to(real)
        prefix = str(self.work / "parent-link" / "child-prefix")
        outside_before = sorted(p.name for p in real.iterdir())
        proc, before, after = self._run(prefix)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"),
                         "symlink-parent PREFIX must stop before download")
        self.assertFalse(self._log_exists("tar.log"))
        self.assertFalse(self._log_exists("cmake.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")
        self.assertEqual(sorted(p.name for p in real.iterdir()),
                         outside_before,
                         "pre-mkdir walk must not create a child inside the symlink target")

    def test_wave8_dotdot_component_prefix_refused(self):
        base = self.work / "prefix-a"
        base.mkdir()
        prefix = str(base) + "/../prefix-a"
        proc, before, after = self._run(prefix)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_wave8_dot_component_prefix_refused(self):
        base = self.work / "prefix-b"
        base.mkdir()
        prefix = str(base) + "/./child"
        proc, before, after = self._run(prefix)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_wave8_trailing_slashes_canonicalized_builds(self):
        prefix = str(self.work / "prefix-trail") + "///"
        proc, _before, _after = self._run(prefix)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            "DESKTOP-DEPS-READY: cmake + SDL3 %s" % CANONICAL_VERSION,
            proc.stdout)
        canonical = prefix.rstrip("/")
        self.assertTrue((Path(canonical) / ".verified-sdl3").is_file())

    def test_wave8_leading_double_slash_collapses_builds(self):
        inner = str(self.work / "prefix-lead")
        prefix = "//" + inner.lstrip("/")
        proc, _before, _after = self._run(prefix)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("DESKTOP-DEPS-READY", proc.stdout)
        canonical = "/" + prefix.lstrip("/")
        self.assertTrue((Path(canonical) / ".verified-sdl3").is_file())

    def test_wave8_preseeded_build_sdl_symlink_refused(self):
        prefix = str(self.work / "prefix-child-build")
        Path(prefix).mkdir(parents=True)
        victim = self.work / "victim-build"
        victim.mkdir()
        (Path(prefix) / "build-sdl").symlink_to(victim)
        proc, before, after = self._run(prefix)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertIn("build-sdl", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_wave8_preseeded_srcdir_symlink_refused(self):
        prefix = str(self.work / "prefix-child-src")
        Path(prefix).mkdir(parents=True)
        victim = self.work / "victim-src"
        victim.mkdir()
        (Path(prefix) / ("SDL3-%s" % CANONICAL_VERSION)).symlink_to(victim)
        proc, before, after = self._run(prefix)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_wave8_preseeded_sdl_tarball_symlink_refused(self):
        prefix = str(self.work / "prefix-child-tar")
        Path(prefix).mkdir(parents=True)
        victim = self.work / "victim-tar"
        victim.mkdir()
        (victim / "planted").write_text("planted")
        (Path(prefix) / ("SDL3-%s.tar.gz" % CANONICAL_VERSION)).symlink_to(
            victim / "planted")
        proc, before, after = self._run(prefix)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_wave8_preseeded_cmake_tarball_symlink_refused(self):
        prefix = str(self.work / "prefix-child-cmake")
        Path(prefix).mkdir(parents=True)
        victim = self.work / "victim-ctar"
        victim.mkdir()
        (victim / "planted").write_text("planted")
        (Path(prefix) / "cmake-3.30.5.tar.gz").symlink_to(
            victim / "planted")
        proc, before, after = self._run(prefix)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")

    def test_r19_symlink_marker_blocked_even_with_clobber(self):
        prefix = str(self.work / "prefix-sym-marker")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        real = self.work / "real-marker"
        real.write_text("version=%s\nrev=tarball:release-%s\n"
                        % (CANONICAL_VERSION, CANONICAL_VERSION))
        (Path(prefix) / ".verified-sdl3").symlink_to(real)
        proc, before, after = self._run(prefix)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertIn("symlink", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"),
                         "symlink marker must BLOCK before any download")
        proc2, _b2, _a2 = self._run(prefix, args=("--allow-clobber",))
        self.assertEqual(proc2.returncode, 1)
        self.assertIn("BLOCKED", proc2.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc2.stdout)
        self.assertTrue((Path(prefix) / ".verified-sdl3").is_symlink(),
                        "clobber must not resolve an unsafe marker")

    def test_r19_hardlink_marker_blocked(self):
        prefix = str(self.work / "prefix-hard-marker")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        marker = Path(prefix, ".verified-sdl3")
        marker.write_text("version=%s\nrev=tarball:release-%s\n"
                          % (CANONICAL_VERSION, CANONICAL_VERSION))
        alias_path = self.work / "alias-marker"
        try:
            alias_path.hardlink_to(marker)
        except OSError as exc:
            self.skipTest("hardlinks unsupported here: %s" % exc)
        proc, _before, _after = self._run(prefix)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))

    def test_r19_nonregular_marker_blocked(self):
        prefix = str(self.work / "prefix-dir-marker")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        (Path(prefix) / ".verified-sdl3").mkdir()
        proc, _before, _after = self._run(prefix)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"),
                         "directory marker must BLOCK before any download")

    def test_r19_install_without_local_pc_blocked(self):
        # R19-2: a mock install that succeeds but creates no local pc must
        # not adopt an external same-version pc (fail closed, no marker).
        outer = self.work / "outer-no-local"
        outer.mkdir()
        (outer / "sdl3.pc").write_text(
            "prefix=/opt/outer\nexec_prefix=${prefix}\nlibdir=/opt/outer/lib\n"
            "Name: sdl3\nDescription: outer SDL3\nVersion: %s\n"
            % CANONICAL_VERSION)
        prefix = str(self.work / "prefix-no-local-pc")
        proc, _before, _after = self._run(
            prefix, outer_pc_dir=outer, args=("--allow-clobber",),
            extra_env={"MOCK_INSTALL_NO_PC": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(Path(prefix, ".verified-sdl3").exists(),
                         "unverifiable install must write no marker")

    def test_r20_empty_path_reuse_blocked(self):
        # R20-2: reuse path with a valid marker + local pc but an empty
        # `pkg-config --path sdl3` answer must BLOCK (no READY, no download).
        prefix = str(self.work / "prefix-r20-empty-path")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n"
            % (CANONICAL_VERSION, CANONICAL_VERSION))
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_PKG_EMPTY_PATH": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "empty --path reuse must stop before any download")

    def test_r20_empty_libdir_reuse_blocked(self):
        # R20-2: reuse path with a valid marker + local pc but an empty
        # `pkg-config --variable=libdir sdl3` answer must BLOCK
        # (no READY, no download).
        prefix = str(self.work / "prefix-r20-empty-libdir")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n"
            % (CANONICAL_VERSION, CANONICAL_VERSION))
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_PKG_EMPTY_LIBDIR": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "empty libdir reuse must stop before any download")

    def test_r20_empty_answers_post_install_blocked(self):
        # R20-2: post-install path with a successful mock install but empty
        # --path/--variable answers must BLOCK (no READY, no marker).
        prefix = str(self.work / "prefix-r20-empty-post")
        proc, _before, _after = self._run(
            prefix,
            extra_env={"MOCK_PKG_EMPTY_PATH": "1",
                       "MOCK_PKG_EMPTY_LIBDIR": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(Path(prefix, ".verified-sdl3").exists(),
                         "unverifiable post-install must write no marker")

    def test_r21_nonzero_path_reuse_blocked(self):
        # R21-1: reuse path with valid marker + local pc but
        # `pkg-config --path sdl3` printing a valid under-PREFIX path then
        # exiting nonzero must BLOCK (no READY, no download).
        prefix = str(self.work / "prefix-r21-fail-path-reuse")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n"
            % (CANONICAL_VERSION, CANONICAL_VERSION))
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_PKG_FAIL_PATH": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "nonzero --path reuse must stop before any download")

    def test_r21_nonzero_libdir_reuse_blocked(self):
        # R21-1: reuse path with `pkg-config --variable=libdir sdl3`
        # printing a valid under-PREFIX libdir then exiting nonzero must
        # BLOCK (no READY, no download).
        prefix = str(self.work / "prefix-r21-fail-libdir-reuse")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n"
            % (CANONICAL_VERSION, CANONICAL_VERSION))
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_PKG_FAIL_LIBDIR": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "nonzero libdir reuse must stop before any download")

    def test_r21_nonzero_modversion_reuse_blocked(self):
        # R21-1: reuse path with `pkg-config --modversion sdl3` printing
        # the requested version then exiting nonzero must BLOCK
        # (no READY, no download).
        prefix = str(self.work / "prefix-r21-fail-ver-reuse")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, CANONICAL_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n"
            % (CANONICAL_VERSION, CANONICAL_VERSION))
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_PKG_FAIL_MODVERSION": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(self._log_exists("curl.log"),
                         "nonzero --modversion reuse must stop before any download")

    def test_r21_nonzero_path_post_install_blocked_no_marker(self):
        # R21-1: post-install path with a successful mock install but
        # `pkg-config --path sdl3` exiting nonzero (valid stdout) must
        # BLOCK (no READY, no marker).
        prefix = str(self.work / "prefix-r21-fail-path-post")
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_PKG_FAIL_PATH": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(Path(prefix, ".verified-sdl3").exists(),
                         "unverifiable post-install must write no marker")

    def test_r21_nonzero_libdir_post_install_blocked_no_marker(self):
        # R21-1: post-install path with `pkg-config --variable=libdir sdl3`
        # exiting nonzero (valid stdout) must BLOCK (no READY, no marker).
        prefix = str(self.work / "prefix-r21-fail-libdir-post")
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_PKG_FAIL_LIBDIR": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(Path(prefix, ".verified-sdl3").exists(),
                         "unverifiable post-install must write no marker")

    def test_r21_nonzero_modversion_post_install_blocked_no_marker(self):
        # R21-1: post-install path with `pkg-config --modversion sdl3`
        # exiting nonzero (valid stdout) must BLOCK (no READY, no marker).
        prefix = str(self.work / "prefix-r21-fail-ver-post")
        proc, _before, _after = self._run(
            prefix, extra_env={"MOCK_PKG_FAIL_MODVERSION": "1"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertFalse(Path(prefix, ".verified-sdl3").exists(),
                         "unverifiable post-install must write no marker")

    def test_r19_partial_failure_next_request_blocked(self):
        # R19-4 two-invocation: seed A+marker, clobber-B with a
        # configure-time failure (MOCK_CMAKE_FAIL exercises the
        # stale-marker invalidation path, NOT a partial-write install
        # failure; the true partial-write variant is tracked in
        # issue #978), then request A must BLOCK (never READY).
        prefix = str(self.work / "prefix-two-inv")
        Path(prefix).mkdir(parents=True)
        _write_pc_file(prefix, OLD_VERSION)
        Path(prefix, ".verified-sdl3").write_text(
            "version=%s\nrev=tarball:release-%s\n" % (OLD_VERSION, OLD_VERSION))
        proc1, _b1, _a1 = self._run(
            prefix, args=("--allow-clobber",),
            extra_env={"MOCK_CMAKE_FAIL": "1"})
        self.assertNotEqual(proc1.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc1.stdout)
        self.assertFalse(Path(prefix, ".verified-sdl3").exists())
        proc2, _b2, _a2 = self._run(
            prefix, extra_env={"SDL_VERSION": OLD_VERSION})
        self.assertNotEqual(proc2.returncode, 0)
        self.assertNotIn("DESKTOP-DEPS-READY", proc2.stdout)
        self.assertIn("BLOCKED", proc2.stderr)

    def test_r19_file_ancestor_blocked_before_mkdir(self):
        blocker = self.work / "file-ancestor"
        blocker.write_text("not a dir")
        prefix = str(blocker / "child-prefix")
        proc, before, after = self._run(prefix)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("BLOCKED", proc.stderr)
        self.assertNotIn("DESKTOP-DEPS-READY", proc.stdout)
        self.assertFalse(self._log_exists("curl.log"))
        self.assertEqual(before, after, "caller CWD must be unpolluted")
        self.assertFalse(Path(prefix).exists())

    def test_script_has_wave8_p1_guards(self):
        text = SCRIPT.read_text()
        self.assertIn("^[0-9]+", text)
        self.assertIn("SDL_VERSION", text)
        self.assertIn("CMAKE_VERSION", text)
        self.assertIn("*/../*", text)
        self.assertIn('"${PREFIX#/}"', text)
        self.assertIn('[ "$_PHYSICAL_PWD" = "$PREFIX" ]', text)
        self.assertIn('[ -L "build-sdl" ]', text)
        self.assertIn('SDL3-$SDL_VERSION" ]', text)
        self.assertIn('cmake-$CMAKE_VERSION.tar.gz" ]', text)
        self.assertIn("strips leading /", text)
        self.assertNotIn("tar -P", text)

    def test_script_has_r19_guards(self):
        text = SCRIPT.read_text()
        self.assertIn("stat -c %h", text)
        self.assertIn("mktemp", text)
        self.assertIn('mv -- "$_MARKER_TMP" "$MARKER"', text)
        self.assertIn("_r19_verify_resolved_sdl3", text)
        self.assertIn("refusing symlink ancestor", text)
        self.assertIn("refusing symlink marker", text)
        self.assertIn("owner must remove it first", text)

    def test_script_has_failfast_pin_and_prefix_guards(self):
        text = SCRIPT.read_text()
        self.assertIn('mkdir -p "$PREFIX" ||', text)
        self.assertIn('cd "$PREFIX" ||', text)
        self.assertIn('"$(pwd)"', text)
        self.assertIn('"$(pwd -P)"', text)
        self.assertIn('[ -L "$PREFIX" ]', text)
        self.assertIn("must be absolute", text)
        self.assertIn(".verified-sdl3", text)
        self.assertIn("--modversion", text)
        self.assertIn("--path sdl3", text)
        self.assertIn("--variable=libdir", text)
        self.assertIn("tarball:release-$SDL_VERSION", text)
        self.assertIn("--allow-clobber", text)
        self.assertIn("DESKTOP-DEPS-READY: cmake + SDL3 $ACTUAL_SDL_VERSION",
                      text)
        self.assertNotIn('"/tmp/pce-sdl3', text)
        self.assertNotIn("'/tmp/pce-sdl3", text)

    def test_doc_sync_mentions_marker_and_fetch_suite(self):
        text = ENV_DOC.read_text()
        self.assertIn(".verified-sdl3", text)
        self.assertIn("fetch-desktop-deps-userspace", text)
        self.assertIn("test_fetch_desktop_deps", text)


if __name__ == "__main__":
    unittest.main()
