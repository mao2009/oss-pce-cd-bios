"""MOCK/interface tests of the Issue #6 trace harness. Fake probes are small Python scripts;
nothing here executes Geargrafx, so no result in this file is real-core evidence."""
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import subprocess
import tempfile
import textwrap
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests/integration"))
import geargrafx_harness as harness  # noqa: E402

CAP = 'CAP {"instruction_step":true,"cdrom_hardware":true,"cdrom_media":true,"disc_given":true}'
POSIX_PROCESS_GROUP = unittest.skipUnless(os.name == "posix", "POSIX process groups are required")
HALT = 64  # tools/build_cdread.py HALT_CONFIRM_STEPS
CHUNK = 1024 * 1024  # streaming read size the harness must use


def hit(name, cycle, tag="HIT"):
    return f'{tag} {json.dumps({"name": name, "cycle": cycle, "pc": 61440, "mpr": [255] * 8})}'


def run(name, cycle):
    return f'RUN {json.dumps({"name": name, "reason": name, "cycle": cycle, "pc": 1})}'


def run_ok(cycle, steps=HALT, arrival=10, drop=(), **overrides):
    """A RUN as the probe emits it after a confirmed cd_halt_ok: `steps` instructions on the label."""
    record = {"name": "cd_halt_ok", "reason": "cd_halt_ok", "cycle": cycle, "pc": 1, "step": arrival + steps,
              "halt_confirmed": True, "halted_after_step": arrival,
              "halt_confirmation_steps": steps, "halt_confirmation_required": HALT}
    record.update(overrides)
    for key in drop:
        del record[key]
    return f"RUN {json.dumps(record)}"


GOOD = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold"), hit("cd_halt_ok", "warm"), run_ok("warm")]


def finished(stdout, code=0):
    return {"status": None, "reason": None, "exit_code": code, "stdout": stdout, "stderr": "", "elapsed_s": 0}


class ClassifyTests(unittest.TestCase):
    def check(self, lines, expect="cd_halt_ok", forbid=(), budget=None):
        return harness.classify(finished("\n".join(lines)), expect, forbid, budget)

    def test_pass_requires_confirmed_run_in_both_cycles(self):
        status, _, events = self.check(GOOD, budget=12_000_000)
        self.assertEqual(status, "PASS")
        self.assertEqual([e["tag"] for e in events], ["CAP", "HIT", "RUN", "HIT", "RUN"])

    def test_hit_without_run_is_not_pass(self):
        self.assertEqual(self.check([CAP, hit("cd_halt_ok", "cold"), hit("cd_halt_ok", "warm")])[0], "FAIL")

    def test_run_missing_in_one_cycle_is_fail(self):
        cold_only = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold"), hit("cd_halt_ok", "warm")]
        warm_only = [CAP, hit("cd_halt_ok", "cold"), hit("cd_halt_ok", "warm"), run_ok("warm")]
        for lines in (cold_only, warm_only):
            self.assertEqual(self.check(lines)[0], "FAIL", lines)

    def test_duplicate_or_reordered_runs_are_fail(self):
        duplicate = GOOD + [run_ok("cold")]
        reordered = [CAP, hit("cd_halt_ok", "cold"), hit("cd_halt_ok", "warm"), run_ok("warm"), run_ok("cold")]
        for lines in (duplicate, reordered):
            self.assertEqual(self.check(lines)[0], "FAIL", lines)

    def test_success_hit_with_failing_run_is_fail(self):
        for bad in (run("cd_halt_fail", "warm"), run("cd_unexpected_interrupt", "warm"), run("budget", "warm")):
            lines = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold"), hit("cd_halt_ok", "warm"), bad]
            self.assertEqual(self.check(lines)[0], "FAIL", bad)  # no forbid list needed

    def test_halt_confirmation_63_steps_is_fail_and_64_passes(self):
        short = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold", steps=63), hit("cd_halt_ok", "warm"),
                 run_ok("warm", steps=63)]
        status, reason, _ = self.check(short)
        self.assertEqual(status, "FAIL")
        self.assertIn("63", reason)
        self.assertEqual(self.check(GOOD)[0], "PASS")

    def test_halt_not_confirmed_or_inconsistent_steps_are_fail(self):
        cases = [{"halt_confirmed": False}, {"step": 10 + 63}, {"halted_after_step": -1},
                 {"halted_after_step": "10"}, {"step": "74"}, {"step": True},
                 {"halt_confirmation_required": 63}]
        for override in cases:
            lines = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold", **override), hit("cd_halt_ok", "warm"),
                     run_ok("warm")]
            self.assertEqual(self.check(lines)[0], "FAIL", override)
        dropped = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold", drop=("halt_confirmation_steps",)),
                   hit("cd_halt_ok", "warm"), run_ok("warm")]
        self.assertEqual(self.check(dropped)[0], "FAIL")

    def test_budget_exhaustion_and_instruction_count_outside_budget_are_fail(self):
        budget_stop = [CAP, hit("cd_halt_ok", "cold"), run("budget", "cold"), hit("cd_halt_ok", "warm"),
                       run_ok("warm")]
        status, reason, _ = self.check(budget_stop)
        self.assertEqual(status, "FAIL")
        self.assertIn("budget", reason)
        over = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold", arrival=10), hit("cd_halt_ok", "warm"),
                run_ok("warm")]
        self.assertEqual(harness.classify(finished("\n".join(over)), "cd_halt_ok", (), 50)[0], "FAIL")
        self.assertEqual(harness.classify(finished("\n".join(GOOD)), "cd_halt_ok", (), 74)[0], "PASS")

    def test_incomplete_capability_record_is_blocked(self):
        for cap in ('CAP {"instruction_step":true,"cdrom_hardware":true,"disc_given":true}',
                    'CAP {"instruction_step":true,"cdrom_hardware":true,"cdrom_media":false,"disc_given":true}',
                    'CAP {"instruction_step":true,"cdrom_hardware":true,"cdrom_media":true}'):
            self.assertEqual(self.check([cap] + GOOD[1:])[0], "BLOCKED", cap)
        self.assertEqual(self.check([CAP, CAP] + GOOD[1:])[0], "BLOCKED")

    def test_spoofed_success_labels_are_fail(self):
        spoof_phase = [CAP, 'PHASE {"name":"cd_halt_ok","cycle":"cold"}', hit("cd_halt_ok", "warm"),
                       run_ok("warm")]
        self.assertEqual(self.check(spoof_phase)[0], "FAIL")
        hit_after_run = [CAP, run_ok("cold"), hit("cd_halt_ok", "cold"), hit("cd_halt_ok", "warm"), run_ok("warm")]
        self.assertEqual(self.check(hit_after_run)[0], "FAIL")
        other_cycle = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold"), hit("cd_halt_ok", "hot"), run_ok("hot")]
        self.assertEqual(self.check(other_cycle)[0], "FAIL")

    def test_partial_evidence_never_yields_verified(self):
        partial = [CAP, hit("cd_halt_ok", "cold"), run_ok("cold", steps=63), hit("cd_halt_ok", "warm"), run_ok("warm")]
        status, _, _ = self.check(partial)
        self.assertFalse(harness.attestation(status, "a" * 64, "b" * 64, "cd_halt_ok")["verified"])

    def test_forbidden_label_and_budget_exhaustion_fail(self):
        forbidden = "\n".join([CAP, run("cd_halt_ok", "cold"), hit("cd_halt_fail", "cold")])
        self.assertEqual(harness.classify(finished(forbidden), "cd_halt_ok", ["cd_halt_fail"])[0], "FAIL")
        budget = "\n".join([CAP, hit("cd_halt_ok", "cold"), run("budget", "cold")])
        status, reason, _ = harness.classify(finished(budget), "cd_halt_ok")
        self.assertEqual(status, "FAIL")
        self.assertIn("budget", reason)

    def test_capability_block_and_exit_codes_never_pass(self):
        self.assertEqual(harness.classify(finished(run("cd_halt_ok", None)), "cd_halt_ok")[0], "BLOCKED")
        no_step = 'CAP {"instruction_step":false}\n' + run("cd_halt_ok", "cold")
        self.assertEqual(harness.classify(finished(no_step), "cd_halt_ok")[0], "BLOCKED")
        block = 'BLOCK {"reason":"no media"}\n' + CAP
        self.assertEqual(harness.classify(finished(block), "x")[:2], ("BLOCKED", "no media"))
        self.assertEqual(harness.classify(finished("", 6), "x")[0], "BLOCKED")
        self.assertEqual(harness.classify(finished("\n".join(GOOD), 7), "cd_halt_ok")[0], "BLOCKED")
        for code in (2, 3, 4, 5, 1, -9, 139):
            self.assertEqual(harness.classify(finished("\n".join(GOOD), code), "cd_halt_ok")[0], "FAIL", code)

    def test_unsupported_kind_never_passes_even_with_cdread_records(self):
        # The API probe has no RUN/HIT contract; a cdread-shaped PASS log must not leak to kind "api".
        ok_text = "\n".join(GOOD)
        self.assertEqual(harness.classify(finished(ok_text), "cd_halt_ok", (), None, kind="api")[0], "BLOCKED")
        self.assertEqual(harness.classify(finished(ok_text), "cd_halt_ok", (), None, kind="cdread")[0], "PASS")

    def test_api_probe_output_without_run_is_not_judged_as_cdread(self):
        # Shape of geargrafx_api_probe.cpp output: CAP/TRACE/OBS/BANK, no RUN and no HIT records.
        api_out = "\n".join([CAP, 'OBS {"phase":"loaded"}', 'TRACE {"phase":"cd_halt_ok"}',
                             'BANK {"mpr7":1,"physical_e000":8192,"byte_e000":255}'])
        self.assertEqual(self.check(api_out.split("\n"))[0], "FAIL")  # cdread judge: no RUN records
        self.assertEqual(harness.classify(finished(api_out), "cd_halt_ok", (), None, kind="api")[0], "BLOCKED")

    def test_malformed_record_is_fail(self):
        self.assertEqual(harness.classify(finished(CAP + "\nRUN {broken"), "x")[0], "FAIL")

    def test_timeout_result_is_fail_even_with_good_output(self):
        result = finished("\n".join(GOOD))
        result.update(status="FAIL", reason="timeout after 1s")
        self.assertEqual(harness.classify(result, "cd_halt_ok")[0], "FAIL")


class ParseRecordsTests(unittest.TestCase):
    """The line-leading tag is the only authority for event kind; the JSON body is data only."""

    def test_body_tag_cannot_turn_hit_into_run(self):
        spoof = 'HIT {"tag":"RUN","name":"cd_halt_ok","cycle":"cold","pc":61440,"mpr":[255,255,255,255,255,255,255,255]}'
        text = "\n".join([CAP, spoof, run_ok("cold"), hit("cd_halt_ok", "warm"), run_ok("warm")])
        with self.assertRaises(ValueError):
            harness.parse_records(text)
        self.assertEqual(harness.classify(finished(text), "cd_halt_ok")[0], "FAIL")

    def test_body_tag_cannot_turn_run_into_cap(self):
        spoof = run_ok("cold")[:-1] + ', "tag": "CAP"}'
        text = "\n".join([CAP, hit("cd_halt_ok", "cold"), spoof, hit("cd_halt_ok", "warm"), run_ok("warm")])
        with self.assertRaises(ValueError):
            harness.parse_records(text)
        self.assertEqual(harness.classify(finished(text), "cd_halt_ok")[0], "FAIL")

    def test_invalid_json_body_is_value_error(self):
        with self.assertRaises(ValueError):
            harness.parse_records(CAP + "\nHIT {not json")

    def test_non_dict_json_body_is_value_error(self):
        for body in ("[1,2]", "42", '"RUN"', "null"):
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    harness.parse_records(f"HIT {body}")
                self.assertEqual(harness.classify(finished(CAP + "\nHIT " + body), "cd_halt_ok")[0], "FAIL")


class RunJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def script(self, body):
        path = self.dir / "fake_probe.py"
        path.write_text(textwrap.dedent(body))
        return [sys.executable, str(path)]

    def test_timeout_is_fail_and_kills_the_process_group(self):
        marker = self.dir / "child-alive"
        command = self.script(f"""
            import subprocess, sys, time
            subprocess.Popen([sys.executable, "-c",
                "import time; time.sleep(1.5); open({str(marker)!r}, 'w').write('x')"])
            time.sleep(60)
        """)
        start = time.monotonic()
        result = harness.run_job(command, self.dir, 0.5)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual((result["status"], result["reason"]), ("FAIL", "timeout after 0.5s"))
        time.sleep(2)
        self.assertFalse(marker.exists(), "grandchild survived the job timeout")

    def test_completion_just_inside_timeout_is_not_timeout(self):
        result = harness.run_job(self.script(f"print({CAP!r})"), self.dir, 30)
        self.assertIsNone(result["status"])
        self.assertEqual(result["exit_code"], 0)

    def test_missing_executable_is_blocked(self):
        result = harness.run_job([str(self.dir / "no-such-probe")], self.dir, 5)
        self.assertEqual(result["status"], "BLOCKED")

    def test_job_profile_is_private(self):
        command = self.script("import json, os; print(json.dumps({k: os.environ.get(k) for k in "
                              "('HOME', 'TMPDIR', 'XDG_CONFIG_HOME', 'SECRET_FROM_PARENT')}))")
        with patch.dict(os.environ, {"SECRET_FROM_PARENT": "leak"}):
            env = json.loads(harness.run_job(command, self.dir, 30)["stdout"])
        self.assertEqual(env, {"HOME": str(self.dir), "TMPDIR": str(self.dir),
                               "XDG_CONFIG_HOME": str(self.dir), "SECRET_FROM_PARENT": None})


class StageAndLimitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.disc, self.dest = self.dir / "disc-src", self.dir / "job"
        self.disc.mkdir()
        self.dest.mkdir()
        (self.disc / "game.bin").write_bytes(b"track")
        (self.disc / "secret.bin").write_bytes(b"unrelated")
        (self.disc / "notes.txt").write_text("unrelated")
        self.cue = self.disc / "game.cue"
        self.cue.write_text('FILE "game.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')

    def test_only_cue_and_named_files_are_copied(self):
        self.assertEqual(harness.stage_disc(self.cue, self.dest), ["game.cue", "game.bin"])
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), ["game.bin", "game.cue"])

    def test_unsafe_names_are_refused(self):
        for name in ("../notes.txt", "/etc/passwd", "sub/game.bin", "..\\notes.txt", "C:evil.bin", ".."):
            self.cue.write_text(f'FILE "{name}" BINARY\n')
            with self.assertRaises(ValueError, msg=name):
                harness.stage_disc(self.cue, self.dest)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_cue_without_file_entry_and_missing_bin(self):
        self.cue.write_text("TRACK 01 MODE1/2352\n")
        with self.assertRaises(ValueError):
            harness.stage_disc(self.cue, self.dest)
        self.cue.write_text('FILE "absent.bin" BINARY\n')
        with self.assertRaises(FileNotFoundError):
            harness.stage_disc(self.cue, self.dest)

    def test_symlinked_data_file_or_cue_is_refused(self):
        link = self.disc / "link.bin"
        try:
            os.symlink(self.disc / "secret.bin", link)
        except OSError as error:  # Windows without symlink privilege
            self.skipTest(f"cannot create symlink: {error}")
        self.cue.write_text('FILE "link.bin" BINARY\n')
        with self.assertRaises(ValueError):
            harness.stage_disc(self.cue, self.dest)
        cue_link = self.dir / "linked.cue"
        os.symlink(self.cue, cue_link)
        with self.assertRaises(ValueError):
            harness.stage_disc(cue_link, self.dest)

    def test_output_over_cap_kills_job_and_is_fail(self):
        command = [sys.executable, "-c", "import sys\nwhile True: sys.stdout.write('x' * 4096)"]
        start = time.monotonic()
        result = harness.run_job(command, self.dir, 20, max_output=20_000)
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual((result["status"], result["reason"]), ("FAIL", "output exceeded 20000 bytes"))
        self.assertLessEqual(len(result["stdout"]), 20_000)

    def test_event_cap_is_fail(self):
        lines = "\n".join([CAP] + [run("x", "cold")] * 3)
        with patch.object(harness, "MAX_EVENTS", 3):
            with self.assertRaises(ValueError):
                harness.parse_records(lines)
            self.assertEqual(harness.classify(finished(lines), "x")[0], "FAIL")


class StreamingDigestTests(unittest.TestCase):
    """Digests are streamed in CHUNK_BYTES reads; no input is ever held whole in memory."""

    class Zeros:
        """A virtual file of `size` zero bytes that records every read size; it allocates no disk."""
        ZERO = bytes(CHUNK)

        def __init__(self, size):
            self.left = size

        def read(self, n=-1):
            take = min(n, self.left)
            self.left -= take
            return self.ZERO[:take]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.no_whole_reads = patch.object(Path, "read_bytes", side_effect=AssertionError("read_bytes used"))
        self.no_whole_reads.start()
        self.addCleanup(self.no_whole_reads.stop)

    def test_chunk_size_is_one_mib(self):
        self.assertEqual(getattr(harness, "CHUNK_BYTES", None), CHUNK)

    def test_sha256_matches_whole_file_digest(self):
        data = os.urandom(2 * CHUNK + 123)  # spans several chunks
        path = self.dir / "multi.bin"
        path.write_bytes(data)
        reads = []
        self.assertEqual(harness.sha256(path, reads), hashlib.sha256(data).hexdigest())
        self.assertEqual(sum(reads), len(data))

    def test_fixture_digest_matches_concatenation_in_cue_order(self):
        disc = self.dir / "disc"
        disc.mkdir()
        first, second = os.urandom(CHUNK + 7), os.urandom(31)
        (disc / "a.bin").write_bytes(first)
        (disc / "b.bin").write_bytes(second)
        expected = hashlib.sha256(first + second).hexdigest()
        reads = []
        self.assertEqual(harness.fixture_digest(disc, ["a.bin", "b.bin"], reads), expected)
        self.assertEqual(sum(reads), CHUNK + 7 + 31)

    def test_reads_stay_bounded_as_the_file_grows(self):
        for size in (3 * CHUNK + 5, 256 * CHUNK):  # 256 MiB virtual file
            reads = []
            digest = harness._update_digest(hashlib.sha256(), self.Zeros(size), reads)
            if size < 8 * CHUNK:  # value check only where the reference fits comfortably
                self.assertEqual(digest.hexdigest(), hashlib.sha256(bytes(size)).hexdigest())
            self.assertEqual(sum(reads), size)
            self.assertLessEqual(max(reads), CHUNK)  # memory per read never grows with the file
            self.assertEqual(len(reads), -(-size // CHUNK))

    def test_describe_file_uses_streaming_hash(self):
        path = self.dir / "rom.pce"
        path.write_bytes(bytes(8192))
        self.assertEqual(harness.describe_file(path, rom=True)["sha256"], hashlib.sha256(bytes(8192)).hexdigest())


class ArtifactPolicyTests(unittest.TestCase):
    def test_attestation_is_hash_only_and_verified_only_on_pass(self):
        ok = harness.attestation("PASS", "a" * 64, "b" * 64, "cd_halt_ok")
        self.assertEqual(set(ok), {"verified", "rom_sha256", "fixture_sha256", "emulator_commit", "checkpoints"})
        self.assertTrue(ok["verified"])
        self.assertEqual(ok["checkpoints"], [{"name": "cd_halt_ok", "observed": "cd_halt_ok"}])
        self.assertEqual(len(ok["emulator_commit"]), 40)
        failed = harness.attestation("FAIL", "a" * 64, "b" * 64, "cd_halt_ok")
        self.assertFalse(failed["verified"])
        self.assertEqual(failed["checkpoints"], [])

    def test_trace_outputs_are_not_uploaded_by_ci(self):
        root = Path(__file__).resolve().parents[2]
        for workflow in (root / ".github/workflows").glob("*.yml"):
            text = workflow.read_text(encoding="utf-8")
            for block in text.split("uses: actions/upload-artifact")[1:]:
                paths = block.split("if-no-files-found")[0]
                self.assertNotIn("trace", paths, workflow.name)
                self.assertNotIn(".bin", paths, workflow.name)
                self.assertNotIn("rom/", paths, workflow.name)


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"TOOLS_DIR": str(self.dir / "tools"), "GEARGRAFX_CORE": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_missing_emulator_is_blocked(self):
        report = harness.doctor()
        self.assertEqual(report["libretro_core"]["status"], "BLOCKED")
        self.assertEqual(report["debugger_build"]["status"], "BLOCKED")
        self.assertEqual(report["rom"]["status"], "SKIP")
        self.assertEqual(report["status"], "BLOCKED")

    def test_input_files_hash_and_invalid_sizes(self):
        good, empty, odd = self.dir / "a.pce", self.dir / "b.pce", self.dir / "c.pce"
        good.write_bytes(bytes(8192))
        empty.write_bytes(b"")
        odd.write_bytes(bytes(8193))
        self.assertEqual(harness.describe_file(good, rom=True)["status"], "READY")
        self.assertEqual(len(harness.describe_file(good, rom=True)["sha256"]), 64)
        self.assertEqual(harness.describe_file(empty, rom=True)["status"], "FAIL")
        self.assertEqual(harness.describe_file(odd, rom=True)["status"], "FAIL")
        self.assertEqual(harness.describe_file(self.dir / "absent")["status"], "BLOCKED")
        self.assertEqual(harness.doctor(rom=odd)["status"], "FAIL")  # invalid input outranks BLOCKED

    def test_trace_without_emulator_is_blocked_not_run(self):
        rom, cue, labels = self.dir / "r.pce", self.dir / "d.cue", self.dir / "l.txt"
        rom.write_bytes(bytes(8192))
        cue.write_text("x")
        labels.write_text("x 1")
        out = self.dir / "log.json"
        code = harness.main(["trace", "--rom", str(rom), "--cue", str(cue), "--labels", str(labels),
                             "--expect", "x", "--output", str(out)])
        log = json.loads(out.read_text())
        self.assertEqual((code, log["status"], log["evidence"]), (3, "BLOCKED", "NOT_RUN"))

    def test_api_kind_is_not_supported_and_never_probed(self):
        rom, cue, labels = self.dir / "r.pce", self.dir / "d.cue", self.dir / "l.txt"
        rom.write_bytes(bytes(8192))
        cue.write_text("x")
        labels.write_text("x 1")
        out = self.dir / "api.json"
        with patch.object(harness, "doctor", return_value={"status": "PASS"}), \
                patch("geargrafx_api.compile_probe", side_effect=AssertionError("api probe was built")):
            code = harness.main(["trace", "--kind", "api", "--rom", str(rom), "--cue", str(cue),
                                 "--labels", str(labels), "--expect", "x", "--output", str(out)])
        log = json.loads(out.read_text())
        self.assertEqual((code, log["status"], log["evidence"]), (3, "BLOCKED", "NOT_RUN"))
        self.assertIn("NOT_SUPPORTED", log["reason"])

    def test_step_budget_bounds(self):
        rom = self.dir / "r.pce"
        rom.write_bytes(bytes(8192))
        with patch.object(harness, "doctor", return_value={"status": "PASS"}):
            for steps, kind in ((0, "cdread"), (200_000_001, "cdread")):
                args = harness.argparse.Namespace(rom=rom, cue=rom, labels=rom, kind=kind, expect="x",
                                                  forbid=[], steps=steps, timeout=1, keep_job=False)
                self.assertEqual(harness.trace(args)["status"], "FAIL", (steps, kind))

    def test_trace_never_attributes_the_selected_normal_core_version_to_the_probe(self):
        # CR-04: the executed artifact is the generated probe. The selected normal libretro
        # core is a different artifact: its version claim must not be attributed to the probe,
        # and it must not be loaded in-process (no bounded/crash-isolated query).
        import ctypes
        rom, cue, labels = self.dir / "r.pce", self.dir / "d.cue", self.dir / "l.txt"
        rom.write_bytes(bytes(8192))
        (self.dir / "track.bin").write_bytes(b"track")
        cue.write_text('FILE "track.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        labels.write_text("x 1")
        normal = self.dir / "unrelated-normal-core.so"
        normal.write_bytes(b"not the probe")
        probe = self.dir / "probe"
        probe.write_bytes(b"generated probe")
        calls = []

        class Provenance:
            def evidence_fields(self):
                return {}

        def fake_identify(**kwargs):
            calls.append(kwargs)
            return Provenance()

        completed = {"status": None, "reason": None, "exit_code": 0, "stdout": "",
                     "stderr": "", "elapsed_s": 0.0}
        args = harness.argparse.Namespace(rom=rom, cue=cue, labels=labels, kind="cdread",
                                          expect="x", forbid=[], steps=10, timeout=1, keep_job=False)
        report = {"status": "PASS", "rom": {"sha256": "a" * 64},
                  "libretro_core": {"status": "READY", "path": str(normal)}}
        with patch.object(harness, "doctor", return_value=report), \
                patch("geargrafx_api.compile_probe", return_value=probe), \
                patch("geargrafx_api.load_probe_build_identity",
                      return_value=(object(), {"platforms/libretro/core.o": self.dir / "core.o"})), \
                patch("geargrafx_api.reload_probe_build_record"), \
                patch.object(harness, "run_job", return_value=completed), \
                patch.object(harness, "classify", return_value=("PASS", "ok", [])), \
                patch.object(harness, "identify_core", side_effect=fake_identify), \
                patch.object(ctypes, "CDLL", side_effect=AssertionError("loaded a core in-process")):
            log = harness.trace(args)
        probe_calls = [call for call in calls if call.get("core_path") == probe]
        self.assertEqual(len(probe_calls), 1)
        self.assertIsNone(probe_calls[0].get("runtime_version"))
        self.assertNotIn("core_runtime_version", log)
        self.assertEqual(log["status"], "PASS")



class ProbeBuildRecordTests(unittest.TestCase):
    """The probe build record binds a generated probe to the exact objects that were linked."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.dependency = self.dir / ("geargrafx-" + "1" * 40)
        self.root = self.dependency.with_name(self.dependency.name + "-debugger")
        self.object = self.root / "platforms/libretro/core.o"
        self.object.parent.mkdir(parents=True)
        self.object.write_bytes(b"debugger object")
        (self.object.parent / "Makefile").write_text("OBJECTS = core.o\n")
        self.probe = self.dir / "probe"
        self.probe.write_bytes(b"generated probe")
        from geargrafx_api import probe_build_record_path
        self.record_path = probe_build_record_path(self.probe)
        # The loader requires the trusted instruction-debugger root; these cases own a
        # synthetic tree, so the dependency lookup is pointed at it (the root check itself is
        # still exercised: see test_record_cannot_choose_its_own_makefile_root).
        trusted = patch("geargrafx_api.dependency_dir", return_value=self.dependency)
        trusted.start()
        self.addCleanup(trusted.stop)

    def write_record(self, **overrides):
        from geargrafx_api import PROBE_BUILD_SCHEMA, file_sha256
        record = {"schema": PROBE_BUILD_SCHEMA, "probe_sha256": file_sha256(self.probe),
                  "source_root": str(self.root.resolve()),
                  "objects": {"platforms/libretro/core.o": file_sha256(self.object)},
                  "objects_order": ["platforms/libretro/core.o"]}
        record.update(overrides)
        self.record_path.write_text(json.dumps(record))

    def load(self):
        from geargrafx_api import load_probe_build_record
        return load_probe_build_record(self.probe)

    def test_valid_record_returns_the_linked_objects(self):
        self.write_record()
        self.assertEqual(self.load(), {"platforms/libretro/core.o": self.object})

    def test_substituted_probe_is_refused(self):
        self.write_record()
        self.probe.write_bytes(b"other probe")
        with self.assertRaisesRegex(ValueError, "substituted"):
            self.load()

    def test_changed_object_is_refused(self):
        self.write_record()
        self.object.write_bytes(b"rebuilt object")
        with self.assertRaisesRegex(ValueError, "changed after"):
            self.load()

    def test_missing_or_corrupt_record_is_refused(self):
        with self.assertRaisesRegex(ValueError, "unreadable"):
            self.load()
        self.record_path.write_text("{broken")
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            self.load()
        self.record_path.write_text(json.dumps({"schema": "other"}))
        with self.assertRaisesRegex(ValueError, "keys must be exactly"):
            self.load()

    def test_duplicate_json_keys_are_refused(self):
        self.record_path.write_text('{"schema": "a", "schema": "b"}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.load()

    def test_non_utf8_and_excessive_nesting_are_refused(self):
        self.record_path.write_bytes(b"\xff\xfe")
        with self.assertRaisesRegex(ValueError, "not UTF-8"):
            self.load()
        self.record_path.write_text("[" * 10000 + "]" * 10000)
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            self.load()

    def test_oversized_record_is_refused(self):
        from geargrafx_api import PROBE_BUILD_RECORD_LIMIT
        self.record_path.write_bytes(b" " * (PROBE_BUILD_RECORD_LIMIT + 1))
        with self.assertRaisesRegex(ValueError, "too large"):
            self.load()

    def test_schema_and_value_types_are_strict(self):
        cases = [
            {"schema": None}, {"schema": "pce-probe-build-v1"},
            {"probe_sha256": None}, {"probe_sha256": "a" * 63}, {"probe_sha256": "A" * 64},
            {"source_root": None}, {"source_root": 1}, {"source_root": "relative"},
            {"source_root": str(self.root) + "/../geargrafx-debugger"},
            {"objects": None}, {"objects": []}, {"objects": 1}, {"objects": True}, {"objects": {}},
            {"objects": {"platforms/libretro/core.o": None}},
            {"objects": {"platforms/libretro/core.o": "a" * 64}},
            {"objects_order": None}, {"objects_order": []}, {"objects_order": "x"},
            {"objects_order": [1]}, {"unknown": 1},
        ]
        for override in cases:
            with self.subTest(override=override):
                self.write_record(**override)
                with self.assertRaises(ValueError):
                    self.load()

    def test_escaping_object_paths_are_refused(self):
        digest = "a" * 64
        for relative in ("../escape.o", "/absolute.o", "platforms/../../escape.o", "a\\b.o"):
            with self.subTest(relative=relative):
                self.write_record(objects={relative: digest}, objects_order=[relative])
                with self.assertRaisesRegex(ValueError, "artifact path|must stay relative"):
                    self.load()

    def test_symlink_escape_is_refused(self):
        from geargrafx_api import file_sha256
        outside = self.dir / "outside.o"
        outside.write_bytes(b"outside")
        link = self.root / "platforms/libretro/escape.o"
        link.symlink_to(outside)
        self.write_record(objects={"platforms/libretro/escape.o": file_sha256(outside)},
                          objects_order=["platforms/libretro/escape.o"])
        with self.assertRaisesRegex(ValueError, "symlink|escapes"):
            self.load()

    def test_replacement_at_the_same_paths_is_refused_after_execution(self):
        # CR-01: a concurrent build can install a new probe and a new internally consistent
        # record at the same paths. The path mapping is then equal, but the verified identity
        # (probe digest, ordered object digests, root) is not, so the post-run check refuses.
        from geargrafx_api import load_probe_build_identity, reload_probe_build_record
        self.write_record()
        identity, linked = load_probe_build_identity(self.probe)
        self.probe.write_bytes(b"rebuilt probe")
        self.write_record()  # consistent with the new probe: same paths, different bytes
        new_identity, new_linked = load_probe_build_identity(self.probe)
        self.assertEqual(linked, new_linked)  # path equality alone would accept this
        self.assertNotEqual(identity, new_identity)
        with self.assertRaisesRegex(ValueError, "identity changed"):
            reload_probe_build_record(self.probe, identity)

    def test_record_cannot_choose_its_own_makefile_root(self):
        # CR-02: the record's source_root is not the trusted debugger root. An alternate tree
        # with a copied legitimate object and a subset Makefile is rejected even though the
        # genuine manifest exists, and before the alternate Makefile is ever invoked.
        from core_provenance import (build_manifest, required_revision,
                                     required_source_sha256, write_manifest)
        from geargrafx_api import file_sha256
        alternate = self.dir / "alternate-tree"
        (alternate / "platforms/libretro").mkdir(parents=True)
        copied = alternate / "platforms/libretro/core.o"
        copied.write_bytes(self.object.read_bytes())
        (alternate / "platforms/libretro/Makefile").write_text("OBJECTS = core.o\n")
        write_manifest(self.root / ".core-provenance.json",
                       build_manifest(required_revision(), required_source_sha256(),
                                      {"platforms/libretro/core.o": file_sha256(self.object)}))
        self.write_record(source_root=str(alternate.resolve()))
        with patch("geargrafx_api.libretro_objects",
                   side_effect=AssertionError("make was invoked on the record-selected root")):
            with self.assertRaisesRegex(ValueError, "trusted instruction-debugger dependency root"):
                self.load()

    def test_partial_extra_reordered_and_duplicate_sets_are_refused(self):
        from geargrafx_api import file_sha256
        extra = self.root / "platforms/libretro/extra.o"
        extra.write_bytes(b"extra object")
        third = self.root / "platforms/libretro/third.o"
        third.write_bytes(b"third object")
        core = "platforms/libretro/core.o"
        extra_rel = "platforms/libretro/extra.o"
        (self.object.parent / "Makefile").write_text(f"OBJECTS = core.o extra.o\n")
        cases = [
            # partial: canonical has core + extra, the record only core.
            {"objects": {core: file_sha256(self.object)}, "objects_order": [core]},
            # extra: canonical has core + extra, the record adds a third.
            {"objects": {core: file_sha256(self.object), extra_rel: file_sha256(extra),
                         "platforms/libretro/third.o": file_sha256(third)},
             "objects_order": [core, extra_rel, "platforms/libretro/third.o"]},
            # reordered: same set, wrong canonical order.
            {"objects": {core: file_sha256(self.object), extra_rel: file_sha256(extra)},
             "objects_order": [extra_rel, core]},
            # duplicate order entry.
            {"objects": {core: file_sha256(self.object)}, "objects_order": [core, core]},
        ]
        for override in cases:
            with self.subTest(override=override):
                self.write_record(**override)
                with self.assertRaisesRegex(ValueError, "canonical|duplicate|exactly match"):
                    self.load()

    def test_canonical_makefile_query_timeout_is_blocked(self):
        self.write_record()
        with patch("geargrafx_api.libretro_objects",
                   side_effect=subprocess.TimeoutExpired(["make"], 1)):
            with self.assertRaisesRegex(ValueError, "TIMEOUT"):
                self.load()

    def test_normal_setup_run_evidence_path_is_formal(self):
        # The manifest is resolved beside the linked inputs (no GEARGRAFX_CORE_MANIFEST) and
        # the generated probe is identified through them.
        from core_provenance import (build_manifest, identify_core, required_revision,
                                     required_source_sha256, write_manifest)
        from geargrafx_api import file_sha256
        self.write_record()
        write_manifest(self.root / ".core-provenance.json",
                       build_manifest(required_revision(), required_source_sha256(),
                                      {"platforms/libretro/core.o": file_sha256(self.object)}))
        prov = identify_core(core_path=self.probe, linked_artifacts=self.load(), environ={})
        self.assertEqual((prov.status, prov.validation_scope), ("IDENTIFIED", "FORMAL"))
        self.assertEqual(prov.artifact_role, "generated-probe")

    def test_normal_core_manifest_is_not_formal_for_the_probe(self):
        from core_provenance import (build_manifest, identify_core, required_revision,
                                     required_source_sha256, write_manifest)
        self.write_record()
        write_manifest(self.root / ".core-provenance.json",
                       build_manifest(required_revision(), required_source_sha256(),
                                      {"platforms/libretro/geargrafx_libretro.so": "a" * 64}))
        prov = identify_core(core_path=self.probe, linked_artifacts=self.load(), environ={})
        self.assertEqual((prov.status, prov.validation_scope), ("REFUSED", "UNKNOWN"))


class ProbeBuildTests(unittest.TestCase):
    """compile_probe binds the record to the snapshot bytes actually linked (R5-01/R5-02/R5-07)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.fake_dependency = self.dir / ("geargrafx-" + "1" * 40)
        self.root = self.fake_dependency.with_name(self.fake_dependency.name + "-debugger")
        (self.root / "platforms/libretro").mkdir(parents=True)
        (self.root / "src").mkdir()
        self.objects = [self.root / "platforms/libretro/a.o", self.root / "platforms/libretro/b.o"]
        for index, path in enumerate(self.objects):
            path.write_bytes(f"object {index}".encode())
        self.target = self.dir / "geargrafx-api-probe"
        for owner, name, value in ((ga := __import__("geargrafx_api"), "dependency_dir", self.fake_dependency),
                                   (ga.shutil, "which", "/usr/bin/g++")):
            patcher = patch.object(owner, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self):
        return json.loads(Path(str(self.target) + ".build.json").read_text())

    def success(self, cmd, **kwargs):
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"probe bytes")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def compile(self, objects=None, build=None):
        import geargrafx_api as ga
        with patch.object(ga, "libretro_objects", return_value=self.objects if objects is None else objects), \
                patch.object(ga, "build_command", side_effect=build or self.success):
            return ga.compile_probe(self.dir)

    def test_record_matches_the_canonical_set_and_order(self):
        self.assertEqual(self.compile(), self.target)
        record = self.record()
        relative = [path.relative_to(self.root).as_posix() for path in self.objects]
        self.assertEqual(record["objects_order"], relative)
        self.assertEqual(set(record["objects"]), set(relative))
        from geargrafx_api import file_sha256
        self.assertEqual(record["objects"][relative[0]], file_sha256(self.objects[0]))

    def test_empty_duplicate_and_escaping_object_sets_are_refused(self):
        outside = self.dir / "outside.o"
        outside.write_bytes(b"outside")
        link = self.root / "platforms/libretro/link.o"
        link.symlink_to(outside)
        for objects in ([], [self.objects[0], self.objects[0]], [outside], [link]):
            with self.subTest(objects=objects):
                with self.assertRaises(ValueError):
                    self.compile(objects=objects)
                self.assertFalse(self.target.exists())
                self.assertFalse(Path(str(self.target) + ".build.json").exists())

    def test_in_link_substitution_does_not_desynchronise_the_record(self):
        """A barrier, not a sleep: the object is replaced while the linker is running."""
        import geargrafx_api as ga
        ready, replaced = threading.Event(), threading.Event()
        linked = {}

        def mutate():
            self.assertTrue(ready.wait(5))
            self.objects[0].write_bytes(b"substituted during link")
            replaced.set()

        def build(cmd, **kwargs):
            paths = [Path(arg) for arg in cmd if str(arg).endswith(".o")]
            ready.set()
            self.assertTrue(replaced.wait(5))
            # What the linker reads: the files it was handed, after the original was replaced.
            linked.update({path.name: path.read_bytes() for path in paths})
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"probe bytes")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        thread = threading.Thread(target=mutate)
        thread.start()
        try:
            self.compile(build=build)
        finally:
            thread.join(5)
        self.assertFalse(thread.is_alive())
        record = self.record()
        first = self.objects[0].relative_to(self.root).as_posix()
        # The record describes the bytes linked, not the post-link contents of the live path.
        self.assertEqual(record["objects"][first], hashlib.sha256(linked["a.o"]).hexdigest())
        self.assertNotEqual(record["objects"][first],
                            hashlib.sha256(self.objects[0].read_bytes()).hexdigest())

    def test_failed_or_timed_out_build_never_reuses_an_old_record_or_probe(self):
        import geargrafx_api as ga
        self.target.write_bytes(b"old probe")
        Path(str(self.target) + ".build.json").write_text("{\"old\": true}")
        for error in (ga.ProbeBuildError(1, ["g++"], "boom"),
                      ga.ProbeBuildTimeout(["g++"], 1, "")):
            with self.subTest(error=type(error).__name__):
                self.target.write_bytes(b"old probe")
                Path(str(self.target) + ".build.json").write_text("{\"old\": true}")

                def fail(cmd, **kwargs):
                    raise error

                with self.assertRaises(type(error)):
                    self.compile(build=fail)
                self.assertFalse(self.target.exists())
                self.assertFalse(Path(str(self.target) + ".build.json").exists())

    def test_libretro_objects_timeout_is_a_blocking_timeout(self):
        import geargrafx_api as ga
        with patch.object(ga, "libretro_objects",
                          side_effect=subprocess.TimeoutExpired(["make"], 1)):
            with self.assertRaisesRegex(ga.ProbeBuildTimeout, "TIMEOUT"):
                ga.compile_probe(self.dir)

    def test_failed_preflight_invalidates_the_previous_managed_pair(self):
        # CR-03: the stale probe/record is removed before fallible preflight, so a missing
        # compiler, a failed/timed-out canonical query or an invalid canonical set can never
        # leave the previous pair reusable as valid output.
        import geargrafx_api as ga

        def seed():
            self.target.write_bytes(b"old probe")
            Path(str(self.target) + ".build.json").write_text('{"old": true}')

        cases = [
            ("missing compiler",
             lambda: patch.object(ga.shutil, "which", return_value=None),
             ValueError, "missing g++"),
            ("canonical query failed",
             lambda: patch.object(ga, "libretro_objects",
                                  side_effect=subprocess.CalledProcessError(2, ["make"], stderr="boom")),
             ga.ProbeBuildError, "probe build failed"),
            ("canonical query timed out",
             lambda: patch.object(ga, "libretro_objects",
                                  side_effect=subprocess.TimeoutExpired(["make"], 1)),
             ga.ProbeBuildTimeout, "TIMEOUT"),
            ("invalid canonical set",
             lambda: patch.object(ga, "libretro_objects", return_value=[]),
             ValueError, "object"),
        ]
        for name, setup_case, error, message in cases:
            with self.subTest(name):
                seed()
                with setup_case():
                    with self.assertRaisesRegex(error, message):
                        ga.compile_probe(self.dir)
                self.assertFalse(self.target.exists(), name)
                self.assertFalse(Path(str(self.target) + ".build.json").exists(), name)

    def test_build_command_timeout_kills_the_process_group(self):
        import geargrafx_api as ga
        class Process:
            pid = 4242
            returncode = None
            stdout = stderr = None

            def communicate(self, timeout=None):
                if timeout is not None and self.returncode is None:
                    raise subprocess.TimeoutExpired(["g++"], timeout)
                self.returncode = -9
                return ("partial", "partial error")

            def wait(self, timeout=None):
                self.returncode = -9
                return -9

        with patch.object(ga.subprocess, "Popen", return_value=Process()), \
                patch.object(ga.os, "killpg") as kill:
            with self.assertRaisesRegex(ga.ProbeBuildTimeout, "TIMEOUT"):
                ga.build_command(["g++"], timeout=7)
        kill.assert_called_once_with(4242, ga.signal.SIGKILL)

    def test_build_command_returns_output_and_raises_on_ordinary_failure(self):
        import geargrafx_api as ga
        done = ga.build_command([sys.executable, "-c",
                                 "import sys; print('out'); print('err', file=sys.stderr)"], timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip(), done.stderr.strip()), (0, "out", "err"))
        with self.assertRaises(ga.ProbeBuildError) as caught:
            ga.build_command([sys.executable, "-c",
                              "import sys; sys.stderr.write('boom'); sys.exit(3)"], timeout=60)
        self.assertEqual(caught.exception.returncode, 3)
        self.assertIn("boom", str(caught.exception))

    # A grandchild that inherits the captured stdout/stderr pipes outlives the direct child:
    # the leader is gone (and reaped) while the pipes stay open, so a getpgid()-based kill misses it.
    GRANDCHILD_KEEPS_PIPES = textwrap.dedent("""
        import subprocess, sys
        grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        open(sys.argv[1], "w").write(str(grandchild.pid))
    """)

    # The grandchild escapes the build's session/process group with setsid(), so killing that
    # group can never reach it; only a bounded drain keeps the caller from blocking forever.
    ESCAPED_GRANDCHILD_KEEPS_PIPES = textwrap.dedent("""
        import subprocess, sys
        inner = "import os, sys, time; os.setsid(); open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(120)"
        subprocess.Popen([sys.executable, "-c", inner, sys.argv[1]])
    """)

    def _kill_pidfile(self, pidfile):
        try:
            os.kill(int(Path(pidfile).read_text()), signal.SIGKILL)
        except (OSError, ValueError):
            pass

    def _run_with_hang_guard(self, call, pidfile, guard_s):
        """Run call() in a thread; on a hang kill the descendant so the suite is never stuck."""
        outcome = {}

        def run():
            try:
                call()
            except BaseException as error:  # noqa: BLE001 - recorded for the assertion
                outcome["error"] = error

        worker = threading.Thread(target=run)
        worker.start()
        worker.join(guard_s)
        hung = worker.is_alive()
        self._kill_pidfile(pidfile)  # unblocks a leaked pipe on the unfixed code
        worker.join(5)
        return hung, outcome

    @POSIX_PROCESS_GROUP
    def test_build_command_timeout_kills_a_descendant_that_keeps_the_pipes(self):
        # The leader is gone and already reaped (getpgid would fail) while a descendant still
        # holds the captured pipes: the reaped-leader state is forced because CPython keeps the
        # exited leader a zombie until someone waits on it.
        import geargrafx_api as ga
        pidfile = self.dir / "grandchild.pid"
        command = [sys.executable, "-c", self.GRANDCHILD_KEEPS_PIPES, str(pidfile)]
        with patch.object(ga.os, "getpgid", side_effect=ProcessLookupError):
            hung, outcome = self._run_with_hang_guard(lambda: ga.build_command(command, timeout=1),
                                                      pidfile, guard_s=5)
        self.assertFalse(hung, "build_command hung after the leader exited and a descendant kept the pipes")
        self.assertIsInstance(outcome.get("error"), ga.ProbeBuildTimeout)

    @POSIX_PROCESS_GROUP
    def test_build_command_timeout_drain_is_bounded_when_a_descendant_escapes(self):
        import geargrafx_api as ga
        pidfile = self.dir / "escaped.pid"
        command = [sys.executable, "-c", self.ESCAPED_GRANDCHILD_KEEPS_PIPES, str(pidfile)]
        with patch.object(ga, "FINAL_DRAIN_TIMEOUT_S", 0.5, create=True):
            hung, outcome = self._run_with_hang_guard(lambda: ga.build_command(command, timeout=1),
                                                      pidfile, guard_s=5)
        self.assertFalse(hung, "build_command blocked forever on a descendant that escaped the group")
        self.assertIsInstance(outcome.get("error"), ga.ProbeBuildTimeout)

    def test_shared_streaming_hash_implementation(self):
        import core_provenance as cp
        import geargrafx_api as ga
        self.assertIs(ga.sha256_file, cp.sha256_file)
        path = self.dir / "digest.bin"
        path.write_bytes(b"x" * (1024 * 1024 + 3))
        self.assertEqual(ga.file_sha256(path), hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
