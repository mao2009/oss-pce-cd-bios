"""Hermetic host tests for scripts/fetch-desktop-deps-userspace.sh (Track D).

Every case isolates HOME/PREFIX in fresh temp dirs and shadows curl, tar,
cmake, pkg-config, gcc and g++ with fakes on PATH, so no test performs a
real network fetch or system mutation. The one real requirement is bash plus
coreutils/timeout from the host PATH (appended after the fake bin).

Covered contract (R17-4):
- fail-fast PREFIX handling (absolute-only, mkdir/cd/pwd explicit checks,
  no download and no caller-CWD pollution on failure),
- pin/provenance truthfulness (READY prints the pkg-config-verified actual
  version; mismatches fail closed and never print READY),
- marker-gated reuse (skip-build re-verifies; mismatch fails by default and
  rebuilds only with --allow-clobber),
- cmake configure failure stops the run.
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
  ver="${SDL_VERSION:-3.2.28}"
  mkdir -p "${PREFIX}/lib/pkgconfig"
  printf 'prefix=%s\\nexec_prefix=${prefix}\\nlibdir=${prefix}/lib\\nincludedir=${prefix}/include\\nName: sdl3\\nDescription: mock SDL3\\nVersion: %s\\n' "$PREFIX" "$ver" > "${PREFIX}/lib/pkgconfig/sdl3.pc"
fi
exit 0
"""

FAKE_PKG_CONFIG = """#!/bin/bash
# Mock pkg-config: --exists/--modversion for sdl3 from PREFIX pc files first,
# then outer PKG_CONFIG_PATH entries (PREFIX shadows outer, as in the script).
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
  *--exists*)
    if find_pc >/dev/null 2>&1; then exit 0; else exit 1; fi ;;
  *--modversion*)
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

    def test_script_has_failfast_pin_and_prefix_guards(self):
        text = SCRIPT.read_text()
        self.assertIn('mkdir -p "$PREFIX" ||', text)
        self.assertIn('cd "$PREFIX" ||', text)
        self.assertIn('"$(pwd)"', text)
        self.assertIn("must be absolute", text)
        self.assertIn(".verified-sdl3", text)
        self.assertIn("--modversion", text)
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
