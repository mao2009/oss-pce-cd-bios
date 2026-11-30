"""Host tests for the environment mechanism: scripts/doctor.sh,
scripts/setup-system-deps.sh, tools/system_deps.json, and
docs/development-environment.md.

Mock vs clean-env distinction (read before extending this file):

- Mocked-PATH cases build a fake ``bin/`` shadowing selected commands
  (``uname``, ``dpkg``, ``python3``, ``sudo``, ``apt-get``, ``id``) and, where
  a tool must read as *absent*, a restricted ``PATH`` that omits it. These
  cases never touch the real system: installs are attempted only against a
  fake ``apt-get`` that logs and fails, and ``sudo`` is faked too.
- Exactly one clean-env case (``CleanEnvTests``) runs the real
  ``doctor.sh --check`` with the real ``PATH``. It is read-only (``--check``
  performs no installs by construction) and only asserts the exit code is one
  of 0/1/2, so it stays green on any host without asserting host state.

Every case isolates ``HOME`` and ``TOOLS_DIR`` in a fresh temp dir, and no
case performs a real system mutation (no real apt-get/sudo, no repo writes).
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
DOCTOR = ROOT / "scripts" / "doctor.sh"
SETUP_DEPS = ROOT / "scripts" / "setup-system-deps.sh"
SYSTEM_DEPS = ROOT / "tools" / "system_deps.json"
ENV_DOC = ROOT / "docs" / "development-environment.md"

BASH = shutil.which("bash") or "/bin/bash"
REAL_PATH = os.environ.get("PATH", "/usr/bin:/bin")


def write_stub(path, body):
    """Write an executable POSIX sh stub (no bashisms: it may run under a restricted PATH)."""
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def link_real(directory, names):
    """Symlink real host tools into a dir; return the names that were absent on this host."""
    missing = []
    for name in names:
        found = shutil.which(name)
        if found is None:
            missing.append(name)
            continue
        target = Path(directory) / name
        if not target.exists():
            os.symlink(found, target)
    return missing


class IsolatedCase(unittest.TestCase):
    """Fresh HOME/TOOLS_DIR per case; helpers for fake-PATH subprocess runs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.home = self.work / "home"
        self.tools_dir = self.work / "tools"
        self.home.mkdir()
        self.tools_dir.mkdir()
        self.fakebin = self.work / "fakebin"
        self.fakebin.mkdir()
        self.sysbin = self.work / "sysbin"
        self.sysbin.mkdir()
        env = {
            "HOME": str(self.home),
            "TOOLS_DIR": str(self.tools_dir),
        }
        self.env_patch = patch.dict(os.environ, env)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def run_script(self, script, args, path=None, cwd=None, extra_env=None):
        """Run a repo script with controlled PATH; return (returncode, stdout, stderr)."""
        env = {
            "HOME": str(self.home),
            "TOOLS_DIR": str(self.tools_dir),
            "PATH": path if path is not None else os.environ.get("PATH", REAL_PATH),
        }
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run(
            [BASH, str(script)] + list(args),
            env=env,
            cwd=str(cwd) if cwd is not None else str(self.work),
            capture_output=True,
            text=True,
            timeout=120,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def fake_path_with_real_path(self):
        """PATH with fakes first, then the real system PATH."""
        return os.pathsep.join([str(self.fakebin), REAL_PATH])

    def restricted_path(self, present=()):
        """PATH with fakes first, then only symlinked real tools (others read as absent)."""
        link_real(self.sysbin, ("bash", "python3", "dirname", "grep", "awk", "sort", "head",
                                "mktemp", "rm", "cat", "id") + tuple(present))
        return os.pathsep.join([str(self.fakebin), str(self.sysbin)])

    def stub_uname(self, sysname="Linux", machine="x86_64"):
        write_stub(self.fakebin / "uname",
                   'if [ "$1" = "-s" ]; then echo "%s"; elif [ "$1" = "-m" ]; then echo "%s";'
                   ' else /usr/bin/uname "$@"; fi\n' % (sysname, machine))

    def stub_dpkg(self, installed):
        """Fake dpkg: 'dpkg -s <pkg>' succeeds only for names in installed."""
        body = 'if [ "$1" = "-s" ]; then for want in %s; do if [ "$2" = "$want" ]; then echo "Status: install ok installed"; exit 0; fi; done; echo "dpkg-query: no packages found matching $2" >&2; exit 1; fi\nexit 1\n' % " ".join(installed)
        write_stub(self.fakebin / "dpkg", body)

    def required_names(self):
        with open(SYSTEM_DEPS, encoding="utf-8") as fh:
            data = json.load(fh)
        return [e["name"] for e in data["apt_packages"] if e.get("required")]


class SingleSourceTests(IsolatedCase):
    def test_system_deps_schema(self):
        with open(SYSTEM_DEPS, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["schema"], 1)
        self.assertTrue(data["apt_packages"])
        for entry in data["apt_packages"]:
            self.assertIsInstance(entry["name"], str)
            self.assertIsInstance(entry["purpose"], str)
            self.assertTrue(entry["min_version"] is None or isinstance(entry["min_version"], str))
            self.assertIsInstance(entry["required"], bool)
            self.assertIsInstance(entry["notes"], str)
        names = [e["name"] for e in data["apt_packages"]]
        self.assertEqual(len(names), len(set(names)), "duplicate package entries")
        self.assertIn("build-essential", names)
        cmake = next(e for e in data["apt_packages"] if e["name"] == "cmake")
        self.assertEqual(cmake["min_version"], "3.16")

    def test_scripts_read_single_source_without_duplicating_package_list(self):
        for script in (DOCTOR, SETUP_DEPS):
            text = script.read_text(encoding="utf-8")
            self.assertIn("system_deps.json", text)
            # Spot-check desktop entries: they must come from the JSON, not the shell.
            self.assertNotIn("libx11-dev", text)
            self.assertNotIn("libwayland-dev", text)

    def test_doc_references_source_instead_of_listing_packages(self):
        text = ENV_DOC.read_text(encoding="utf-8")
        self.assertIn("tools/system_deps.json", text)
        self.assertNotIn("libx11-dev", text)
        self.assertNotIn("libwayland-dev", text)
        self.assertIn("3.28.3", text)  # verified cmake stays documented
        self.assertIn("3.16", text)  # cmake floor stays documented


class MissingEnvTests(IsolatedCase):
    """Nothing installed: both scripts fail closed with a missing report."""

    def test_missing_env_reports_gaps(self):
        self.stub_uname()
        self.stub_dpkg([])
        path = self.restricted_path()
        rc, out, err = self.run_script(DOCTOR, ["--check"], path=path)
        self.assertEqual(rc, 1)
        self.assertIn("MISSING", err)
        rc, out, err = self.run_script(SETUP_DEPS, ["--check"], path=path)
        self.assertEqual(rc, 1)
        self.assertIn("MISSING", err)


class PartialEnvTests(IsolatedCase):
    """Some tools present: still missing, but fewer gaps than the empty env."""

    def test_partial_env_still_missing(self):
        self.stub_uname()
        self.stub_dpkg(["curl"])
        missing_tools = link_real(self.sysbin, ("gcc", "make"))
        if missing_tools:
            self.skipTest("host lacks gcc/make for the partial-env probe: %s" % missing_tools)
        path = self.restricted_path(present=("gcc", "make"))
        rc, out, err = self.run_script(DOCTOR, ["--check"], path=path)
        self.assertEqual(rc, 1)
        self.assertIn("MISSING", err)
        self.assertNotIn("gcc", err)  # present tools are not reported missing


class CompleteEnvTests(IsolatedCase):
    """Everything required present: exit 0 on a Linux x86_64 host."""

    def test_complete_env_passes(self):
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(DOCTOR, ["--check"], path=self.fake_path_with_real_path())
        self.assertEqual(rc, 0, msg="stdout=%s stderr=%s" % (out, err))
        self.assertIn("RESULT: OK", out)
        rc, out, err = self.run_script(SETUP_DEPS, ["--check"], path=self.fake_path_with_real_path())
        self.assertEqual(rc, 0, msg="stdout=%s stderr=%s" % (out, err))


class WrongVersionTests(IsolatedCase):
    """python3 too old: the version floor fails the gate even though all else passes."""

    def test_old_python_fails_doctor(self):
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        real_python = shutil.which("python3")
        self.assertIsNotNone(real_python)
        write_stub(self.fakebin / "python3",
                   'if [ "$1" = "--version" ]; then echo "Python 3.9.7"; exit 0; fi\nexec "%s" "$@"\n' % real_python)
        rc, out, err = self.run_script(DOCTOR, ["--check"], path=self.fake_path_with_real_path())
        self.assertEqual(rc, 1)
        self.assertIn("python3", err)


class UnsupportedOSTests(IsolatedCase):
    """Mocked non-Linux uname: exit 2, and --install attempts nothing."""

    def test_unsupported_os_exits_2_without_mutation(self):
        self.stub_uname(sysname="Darwin", machine="arm64")
        apt_log = self.work / "apt.log"
        write_stub(self.fakebin / "apt-get", 'echo "$@" >> "%s"; exit 0\n' % apt_log)
        for script in (DOCTOR, SETUP_DEPS):
            rc, out, err = self.run_script(script, ["--check"], path=self.fake_path_with_real_path())
            self.assertEqual(rc, 2, msg=str(script))
            self.assertIn("Linux", err)
        rc, out, err = self.run_script(SETUP_DEPS, ["--install"], path=self.fake_path_with_real_path())
        self.assertEqual(rc, 2)
        self.assertFalse(apt_log.exists(), "unsupported OS must not attempt any install")


class NoPermissionTests(IsolatedCase):
    """Non-root without working sudo: --install fails closed and never reaches apt-get."""

    def test_install_without_permission_reaches_no_apt(self):
        self.stub_uname()
        self.stub_dpkg([])  # something missing so install is attempted
        write_stub(self.fakebin / "id", 'echo 1000\n')
        write_stub(self.fakebin / "sudo", 'echo "sudo: permission denied" >&2; exit 1\n')
        apt_log = self.work / "apt.log"
        write_stub(self.fakebin / "apt-get", 'echo "$@" >> "%s"; exit 0\n' % apt_log)
        rc, out, err = self.run_script(SETUP_DEPS, ["--install"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertIn("sudo", err)
        self.assertFalse(apt_log.exists(), "apt-get must not run when sudo is unavailable")


class NetworkFailureTests(IsolatedCase):
    """apt-get update fails (mocked network outage): --install reports failure, no real mutation."""

    def test_install_network_failure_is_reported(self):
        self.stub_uname()
        self.stub_dpkg([])  # something missing so install is attempted
        write_stub(self.fakebin / "id", 'echo 1000\n')
        write_stub(self.fakebin / "sudo", 'exec "$@"\n')  # sudo "works", the network does not
        apt_log = self.work / "apt.log"
        write_stub(self.fakebin / "apt-get",
                   'echo "$@" >> "%s"\n'
                   'echo "Err: failed to fetch (mocked network outage)" >&2\n'
                   'exit 1\n' % apt_log)
        rc, out, err = self.run_script(SETUP_DEPS, ["--install"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertTrue(apt_log.exists())
        self.assertIn("update", apt_log.read_text(encoding="utf-8"))


class PathAndCwdTests(IsolatedCase):
    """Whitespace-bearing repo copies and foreign working directories still work."""

    def stage_whitespace_copy(self):
        stage = self.work / "white space" / "repo copy"
        (stage / "scripts").mkdir(parents=True)
        (stage / "tools").mkdir(parents=True)
        shutil.copy(DOCTOR, stage / "scripts" / "doctor.sh")
        shutil.copy(SETUP_DEPS, stage / "scripts" / "setup-system-deps.sh")
        shutil.copy(SYSTEM_DEPS, stage / "tools" / "system_deps.json")
        return stage

    def test_whitespace_path(self):
        stage = self.stage_whitespace_copy()
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "doctor.sh", ["--check"],
                                path=self.fake_path_with_real_path())
        self.assertEqual(rc, 0, msg="stdout=%s stderr=%s" % (out, err))

    def test_different_cwd(self):
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(DOCTOR, ["--check"], path=self.fake_path_with_real_path(),
                                cwd=Path(tempfile.gettempdir()))
        self.assertEqual(rc, 0, msg="stdout=%s stderr=%s" % (out, err))
        self.assertIn("RESULT: OK", out)


class IdempotencyTests(IsolatedCase):
    """Repeated checks agree; sessions neither write caches nor interfere."""

    def test_recheck_is_idempotent(self):
        self.stub_uname()
        self.stub_dpkg([])
        path = self.restricted_path()
        first = self.run_script(DOCTOR, ["--check"], path=path)
        second = self.run_script(DOCTOR, ["--check"], path=path)
        self.assertEqual(first, second)
        first = self.run_script(SETUP_DEPS, ["--check"], path=path)
        second = self.run_script(SETUP_DEPS, ["--check"], path=path)
        self.assertEqual(first, second)

    def test_cache_reuse_second_run_matches_first(self):
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        path = self.fake_path_with_real_path()
        for script in (DOCTOR, SETUP_DEPS):
            first = self.run_script(script, ["--check"], path=path)
            second = self.run_script(script, ["--check"], path=path)
            self.assertEqual(first, second)
            self.assertEqual(first[0], 0, msg=str(script))

    def test_cross_session_non_interference(self):
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        path = self.fake_path_with_real_path()
        first = self.run_script(DOCTOR, ["--check"], path=path)
        # A second, fully independent session (fresh HOME/TOOLS_DIR).
        other_home = self.work / "other-home"
        other_tools = self.work / "other-tools"
        other_home.mkdir()
        other_tools.mkdir()
        env = {"HOME": str(other_home), "TOOLS_DIR": str(other_tools), "PATH": path}
        proc = subprocess.run([BASH, str(DOCTOR), "--check"], env=env,
                              cwd=str(self.work), capture_output=True, text=True, timeout=120)
        second = (proc.returncode, proc.stdout, proc.stderr)
        self.assertEqual(first, second)
        self.assertEqual(list(other_home.iterdir()), [])
        self.assertEqual(list(other_tools.iterdir()), [])
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.tools_dir.iterdir()), [])


class DryRunTests(IsolatedCase):
    """--dry-run never mutates and previews the install command when gaps exist."""

    def test_dry_run_reports_without_mutating(self):
        self.stub_uname()
        self.stub_dpkg([])
        apt_log = self.work / "apt.log"
        write_stub(self.fakebin / "apt-get", 'echo "$@" >> "%s"; exit 0\n' % apt_log)
        path = self.restricted_path()
        rc, out, err = self.run_script(SETUP_DEPS, ["--dry-run"], path=path)
        self.assertEqual(rc, 1)
        self.assertIn("apt-get", out)
        self.assertFalse(apt_log.exists(), "--dry-run must not invoke apt-get")

    def test_doctor_install_mode_never_mutates(self):
        self.stub_uname()
        self.stub_dpkg([])
        apt_log = self.work / "apt.log"
        write_stub(self.fakebin / "apt-get", 'echo "$@" >> "%s"; exit 0\n' % apt_log)
        write_stub(self.fakebin / "sudo", 'echo "$@" >> "%s"; exit 0\n' % apt_log)
        path = self.restricted_path()
        rc, out, err = self.run_script(DOCTOR, ["--install"], path=path)
        self.assertEqual(rc, 1)
        self.assertIn("setup-system-deps.sh --install", out + err)
        self.assertFalse(apt_log.exists(), "doctor --install must never invoke apt-get/sudo")


class CleanEnvTests(IsolatedCase):
    """Clean-env (non-mocked) case: the real doctor runs read-only against this
    host. It asserts only the exit-code contract (0 ok / 1 missing / 2
    unsupported OS), never host state, so it is green on any machine."""

    def test_live_doctor_honors_exit_contract(self):
        rc, out, err = self.run_script(DOCTOR, ["--check"], path=REAL_PATH)
        self.assertIn(rc, (0, 1, 2))
        self.assertTrue(out.startswith("doctor.sh:"))
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.tools_dir.iterdir()), [])


class SsotFailClosedTests(IsolatedCase):
    """R17-2: SSOT producer failures fail closed (no empty-array proceed)."""

    def stage_repo(self, deps_text=None):
        stage = self.work / "ssot-stage"
        (stage / "scripts").mkdir(parents=True, exist_ok=True)
        (stage / "tools").mkdir(parents=True, exist_ok=True)
        shutil.copy(DOCTOR, stage / "scripts" / "doctor.sh")
        shutil.copy(SETUP_DEPS, stage / "scripts" / "setup-system-deps.sh")
        if deps_text is not None:
            (stage / "tools" / "system_deps.json").write_text(deps_text, encoding="utf-8")
        return stage

    def test_setup_missing_ssot_fails(self):
        stage = self.stage_repo(deps_text=None)
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "setup-system-deps.sh",
                                        ["--check"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("OK: all required", out)

    def test_doctor_missing_ssot_fails(self):
        stage = self.stage_repo(deps_text=None)
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "doctor.sh",
                                        ["--check"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("RESULT: OK", out)

    def test_setup_corrupt_json_fails(self):
        stage = self.stage_repo(deps_text="{invalid json\n")
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "setup-system-deps.sh",
                                        ["--check"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("OK: all required", out)

    def test_doctor_corrupt_json_fails(self):
        stage = self.stage_repo(deps_text="{invalid json\n")
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "doctor.sh",
                                        ["--check"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("RESULT: OK", out)

    def test_setup_schema_mismatch_fails(self):
        bad = json.dumps({"schema": 999, "apt_packages": [{"name": "curl", "required": True}]})
        stage = self.stage_repo(deps_text=bad)
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "setup-system-deps.sh",
                                        ["--check"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("OK: all required", out)

    def test_doctor_schema_mismatch_fails(self):
        bad = json.dumps({"schema": 999, "apt_packages": [{"name": "curl", "required": True}]})
        stage = self.stage_repo(deps_text=bad)
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "doctor.sh",
                                        ["--check"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("RESULT: OK", out)

    def test_setup_entry_mismatch_fails(self):
        bad = json.dumps({"schema": 1, "apt_packages": [{"name": "curl"}]})
        stage = self.stage_repo(deps_text=bad)
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "setup-system-deps.sh",
                                        ["--check"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("OK: all required", out)

    def test_doctor_entry_mismatch_fails(self):
        bad = json.dumps({"schema": 1, "apt_packages": [{"name": "curl"}]})
        stage = self.stage_repo(deps_text=bad)
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(stage / "scripts" / "doctor.sh",
                                        ["--check"], path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("RESULT: OK", out)

    def test_setup_python_failure_fail_closed(self):
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        write_stub(self.fakebin / "python3",
                   'echo "curl"\nexit 1\n')
        rc, out, err = self.run_script(SETUP_DEPS, ["--check"],
                                        path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("OK: all required", out)

    def test_doctor_python_failure_fail_closed(self):
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        write_stub(self.fakebin / "python3",
                   'if [ "$1" = "--version" ]; then echo "Python 3.11.0"; exit 0; fi\n'
                   'echo "curl"\nexit 1\n')
        rc, out, err = self.run_script(DOCTOR, ["--check"],
                                        path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        self.assertNotIn("RESULT: OK", out)


class MktempGuardTests(IsolatedCase):
    """R17-3: mktemp failure skips optional compile probes safely (no gcc compile)."""

    def test_doctor_mktemp_failure_skips_probes_safely(self):
        self.stub_uname()
        self.stub_dpkg(self.required_names())
        real_mktemp = shutil.which("mktemp") or "/usr/bin/mktemp"
        write_stub(self.fakebin / "mktemp",
                   'if [ "$1" = "-d" ]; then echo "mktemp: mocked failure" >&2; exit 1; fi\n'
                   'exec "/usr/bin/mktemp" "$@"\n')
        gcc_log = self.work / "gcc.log"
        write_stub(self.fakebin / "gcc",
                   'echo "$@" >> "%s"\n'
                   'if [ "$1" = "--version" ]; then echo "gcc (mock) 13.2.0"; exit 0; fi\n'
                   'exit 0\n' % gcc_log)
        write_stub(self.fakebin / "pkg-config",
                   'if [ "$1" = "--exists" ]; then exit 0; fi\n'
                   'if [ "$1" = "--modversion" ]; then echo "3.2.0"; exit 0; fi\n'
                   'if [ "$1" = "--version" ]; then echo "0.29.2"; exit 0; fi\n'
                   'echo "3.2.0"; exit 0\n')
        path = self.restricted_path(present=("g++", "make", "curl", "git", "ar"))
        rc, out, err = self.run_script(DOCTOR, ["--check"], path=path)
        self.assertEqual(rc, 0, msg="stdout=%s stderr=%s" % (out, err))
        combined = out + err
        self.assertIn("skipped", combined.lower())
        self.assertTrue(gcc_log.exists(), "gcc version probe should still run")
        logged = gcc_log.read_text(encoding="utf-8")
        self.assertNotIn("-lGL", logged)
        self.assertNotIn("s.c", logged)


class AptChainTests(IsolatedCase):
    """R17-5: apt-get update failure never reaches install (root and sudo paths)."""

    def _apt_update_fails(self):
        apt_log = self.work / "apt.log"
        write_stub(self.fakebin / "apt-get",
                   'echo "$@" >> "%s"\n'
                   'if [ "$1" = "update" ]; then echo "Err: mocked network outage" >&2; exit 1; fi\n'
                   'exit 0\n' % apt_log)
        return apt_log

    def test_update_failure_never_installs_root(self):
        self.stub_uname()
        self.stub_dpkg([])
        write_stub(self.fakebin / "id", 'echo 0\n')
        apt_log = self._apt_update_fails()
        rc, out, err = self.run_script(SETUP_DEPS, ["--install"],
                                        path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        logged = apt_log.read_text(encoding="utf-8") if apt_log.exists() else ""
        self.assertIn("update", logged)
        self.assertNotIn("install", logged)

    def test_update_failure_never_installs_sudo(self):
        self.stub_uname()
        self.stub_dpkg([])
        write_stub(self.fakebin / "id", 'echo 1000\n')
        write_stub(self.fakebin / "sudo", 'exec "$@"\n')
        apt_log = self._apt_update_fails()
        rc, out, err = self.run_script(SETUP_DEPS, ["--install"],
                                        path=self.fake_path_with_real_path())
        self.assertNotEqual(rc, 0)
        logged = apt_log.read_text(encoding="utf-8") if apt_log.exists() else ""
        self.assertIn("update", logged)
        self.assertNotIn("install", logged)



class RequiredNonemptyTests(IsolatedCase):
    """R18-2: an SSOT with zero required entries fails closed (no empty pass).

    Empty ``apt_packages`` and all-``required: false`` fixtures must fail in
    both scripts; a mixed fixture (one required + one optional) still
    resolves. Install-mode cases assert the mocked apt-get is never reached
    on either the root or the sudo path."""

    EMPTY_LIST = json.dumps({"schema": 1, "apt_packages": []})
    ALL_OPTIONAL = json.dumps({
        "schema": 1,
        "apt_packages": [{"name": "curl", "purpose": "p",
                             "min_version": None, "required": False, "notes": "n"}],
    })
    MIXED = json.dumps({
        "schema": 1,
        "apt_packages": [
            {"name": "curl", "purpose": "p", "min_version": None,
             "required": True, "notes": "n"},
            {"name": "cmake", "purpose": "p", "min_version": None,
             "required": False, "notes": "n"},
        ],
    })

    def stage_repo(self, deps_text):
        stage = self.work / "req-nonempty-stage"
        (stage / "scripts").mkdir(parents=True, exist_ok=True)
        (stage / "tools").mkdir(parents=True, exist_ok=True)
        shutil.copy(DOCTOR, stage / "scripts" / "doctor.sh")
        shutil.copy(SETUP_DEPS, stage / "scripts" / "setup-system-deps.sh")
        (stage / "tools" / "system_deps.json").write_text(deps_text, encoding="utf-8")
        return stage

    def stub_apt_logger(self):
        apt_log = self.work / "apt.log"
        write_stub(self.fakebin / "apt-get", 'echo "$@" >> "%s"\nexit 0\n' % apt_log)
        return apt_log

    def test_setup_empty_list_fails_check_and_dry_run(self):
        stage = self.stage_repo(self.EMPTY_LIST)
        self.stub_uname()
        self.stub_dpkg([])
        for mode in (["--check"], ["--dry-run"]):
            rc, out, err = self.run_script(stage / "scripts" / "setup-system-deps.sh",
                                            mode, path=self.fake_path_with_real_path())
            self.assertNotEqual(rc, 0, msg=str(mode))
            self.assertIn("no required entries", err)
            self.assertNotIn("OK: all required", out)

    def test_setup_all_optional_fails_closed_root_and_sudo(self):
        for uid, sudo_body in (("echo 0\n", None), ("echo 1000\n", 'exec "$@"\n')):
            with self.subTest(uid=uid):
                stage = self.stage_repo(self.ALL_OPTIONAL)
                self.stub_uname()
                self.stub_dpkg([])
                write_stub(self.fakebin / "id", uid)
                if sudo_body is not None:
                    write_stub(self.fakebin / "sudo", sudo_body)
                apt_log = self.stub_apt_logger()
                rc, out, err = self.run_script(stage / "scripts" / "setup-system-deps.sh",
                                                ["--install"],
                                                path=self.fake_path_with_real_path())
                self.assertNotEqual(rc, 0)
                self.assertIn("no required entries", err)
                self.assertFalse(apt_log.exists(),
                                 "empty-required --install must never reach apt-get")

    def test_doctor_empty_and_all_optional_fail(self):
        self.stub_uname()
        self.stub_dpkg([])
        for deps_text in (self.EMPTY_LIST, self.ALL_OPTIONAL):
            with self.subTest(deps=deps_text[:40]):
                stage = self.stage_repo(deps_text)
                rc, out, err = self.run_script(stage / "scripts" / "doctor.sh",
                                                ["--check"],
                                                path=self.fake_path_with_real_path())
                self.assertNotEqual(rc, 0)
                self.assertIn("no required entries", err)
                self.assertNotIn("RESULT: OK", out)

    def test_positive_mixed_fixture_still_resolves(self):
        stage = self.stage_repo(self.MIXED)
        self.stub_uname()
        self.stub_dpkg(["curl"])
        rc, out, err = self.run_script(stage / "scripts" / "setup-system-deps.sh",
                                        ["--check"],
                                        path=self.fake_path_with_real_path())
        self.assertEqual(rc, 0, msg="stdout=%s stderr=%s" % (out, err))
        rc, out, err = self.run_script(stage / "scripts" / "doctor.sh",
                                        ["--check"],
                                        path=self.fake_path_with_real_path())
        self.assertEqual(rc, 0, msg="stdout=%s stderr=%s" % (out, err))
        self.assertIn("RESULT: OK", out)


class SetupArchGateTests(IsolatedCase):
    """Wave-8 P1: setup-system-deps.sh requires Linux x86_64 (mirrors doctor.sh).

    A non-x86_64 arch (mocked ``uname -m`` only) exits 2 before any
    dpkg/apt probe or mutation; x86_64 still resolves. Mock-only: installs
    are attempted only against a fake ``apt-get`` that logs."""

    def test_setup_arch_mismatch_exits_2_without_probe_or_mutation(self):
        self.stub_uname(sysname="Linux", machine="aarch64")
        dpkg_log = self.work / "dpkg.log"
        apt_log = self.work / "apt.log"
        write_stub(self.fakebin / "dpkg", 'echo "$@" >> "%s"\nexit 1\n' % dpkg_log)
        write_stub(self.fakebin / "apt-get", 'echo "$@" >> "%s"\nexit 0\n' % apt_log)
        # Parity: doctor.sh already gates on arch; setup must match it.
        rc, out, err = self.run_script(DOCTOR, ["--check"],
                                        path=self.fake_path_with_real_path())
        self.assertEqual(rc, 2, msg="stdout=%s stderr=%s" % (out, err))
        self.assertIn("Linux x86_64", err)
        for mode in (["--check"], ["--dry-run"], ["--install"]):
            rc, out, err = self.run_script(SETUP_DEPS, mode,
                                            path=self.fake_path_with_real_path())
            self.assertEqual(rc, 2, msg=str(mode))
            self.assertIn("Linux x86_64", err)
        self.assertFalse(dpkg_log.exists(), "arch gate must precede any dpkg probe")
        self.assertFalse(apt_log.exists(), "arch gate must precede any apt-get mutation")

    def test_setup_arch_x86_64_still_passes(self):
        self.stub_uname(sysname="Linux", machine="x86_64")
        self.stub_dpkg(self.required_names())
        rc, out, err = self.run_script(SETUP_DEPS, ["--check"],
                                        path=self.fake_path_with_real_path())
        self.assertEqual(rc, 0, msg="stdout=%s stderr=%s" % (out, err))


if __name__ == "__main__":
    unittest.main()
