"""Host tests for PCE BiosDevKit adapter (Round 62)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import biosdevkit_pce_adapter as adapter

SYNTHETIC_EVIDENCE = {
    "mode": "debug",
    "rom_sha256": "a" * 64,
    "geargrafx_revision": "deadbeef" * 5,
    "cases": {
        "cd_base": {"slot": "$02", "entry": "$E006", "expected": "TRAP",
                    "reason": "ipl_payload_halt", "pc": 0x3010, "x": 0x02,
                    "sentinels": [0, 0], "ipl": {"code": 0, "stage": 8}},
        "ex_getver": {"slot": "$1E", "entry": "$E05A", "expected": "RETURN",
                      "reason": "ipl_payload_halt", "pc": 0x3010, "x": 0x03,
                      "sentinels": [171, 205], "ipl": {"code": 0, "stage": 8}},
        "key_bios_ex_memopen": {"slot": "$4A", "entry": "$E0DE", "expected": "TRAP",
                                "reason": "ipl_payload_halt", "pc": 0x3010, "x": 0x4A,
                                "sentinels": [0, 0], "ipl": {"code": 0, "stage": 8}},
        "bm_files": {"slot": "$1D", "entry": "$E057", "expected": "TRAP",
                     "reason": "ipl_payload_halt", "pc": 0x3010, "x": 0x1D,
                     "sentinels": [0, 0], "ipl": {"code": 0, "stage": 8}},
    },
}


class TestBuildTraceEvents(unittest.TestCase):
    def test_single_run_id_monotonic(self):
        run_id = "abc123"
        events = adapter.build_trace_events(SYNTHETIC_EVIDENCE, "a" * 64, "b" * 40, run_id)
        run_ids = {e["run_id"] for e in events}
        self.assertEqual(run_ids, {run_id})
        seqs = [e["sequence"] for e in events]
        self.assertEqual(seqs, list(range(len(events))))

    def test_return_produces_bios_return(self):
        events = adapter.build_trace_events(SYNTHETIC_EVIDENCE, "a" * 64, "b" * 40, "r")
        returns = [e for e in events if e["event"] == "bios_return"]
        self.assertEqual(len(returns), 1)
        self.assertIn("pc", returns[0]["registers"])
        self.assertIn("x", returns[0]["registers"])

    def test_trap_produces_device_event_halt(self):
        events = adapter.build_trace_events(SYNTHETIC_EVIDENCE, "a" * 64, "b" * 40, "r")
        halts = [e for e in events if e.get("details", {}).get("name") == "api_unimplemented_halt"]
        self.assertEqual(len(halts), 3)


class TestCheckRomMatch(unittest.TestCase):
    def test_mismatch_detected(self):
        self.assertFalse(adapter.check_rom_match(SYNTHETIC_EVIDENCE, "b" * 64))
        self.assertTrue(adapter.check_rom_match(SYNTHETIC_EVIDENCE, "a" * 64))


class TestManifestLines(unittest.TestCase):
    def test_format(self):
        lines = adapter.manifest_lines([("1" * 64, "trace.jsonl"), ("2" * 64, "test-evidence-v3.json")])
        self.assertEqual(lines[0], "1" * 64 + "  trace.jsonl")
        self.assertEqual(lines[1], "2" * 64 + "  test-evidence-v3.json")


class TestV3NotRun(unittest.TestCase):
    def test_valid_reason_and_revision(self):
        v3 = adapter.build_test_evidence_v3(
            "NOT_RUN", "DISABLED",
            rom_sha256="a" * 64, source_revision="0" * 40,
            run_id="r", biosdevkit_validation="NOT_RUN",
        )
        self.assertEqual(v3["result"], "NOT_RUN")
        self.assertEqual(v3["reason"], "DISABLED")
        self.assertIn(v3["reason"], adapter.NOT_RUN_REASONS)
        self.assertEqual(len(v3["source_revision"]), 40)
        self.assertTrue(all(c in "0123456789abcdef" for c in v3["source_revision"]))


class TestMissingRomPath(unittest.TestCase):
    def test_returns_blocked_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            rom = tdp / "missing.pce"
            out = tdp / "out"
            old_argv = sys.argv
            sys.argv = ["x", "--rom", str(rom), "--out-dir", str(out), "--source-revision", "0" * 40]
            try:
                rc = adapter.main()
            finally:
                sys.argv = old_argv
            self.assertEqual(rc, 2)
            v3 = json.loads((out / "test-evidence-v3.json").read_text())
            self.assertEqual(v3["result"], "BLOCKED")
            self.assertEqual(v3["reason"], "INPUT_UNAVAILABLE")


class TestReviewFixesRound62(unittest.TestCase):
    def test_unknown_source_coerces_fail_to_blocked(self):
        # F-004: all-zero source_revision may only accompany BLOCKED
        self.assertEqual(adapter.coerce_blocked("FAIL", "MISMATCH", True),
                         ("BLOCKED", "MISMATCH"))
        self.assertEqual(adapter.coerce_blocked("FAIL", "MISMATCH", False),
                         ("FAIL", "MISMATCH"))
        self.assertEqual(adapter.coerce_blocked("PASS", None, True),
                         ("BLOCKED", "INPUT_UNAVAILABLE"))

    def test_explicit_missing_bdk_fails_closed(self):
        # F-005
        self.assertTrue(adapter.bdk_explicit_missing("/nope/biosdevkit", False))
        self.assertFalse(adapter.bdk_explicit_missing(None, False))
        self.assertFalse(adapter.bdk_explicit_missing("/x/biosdevkit", True))

    def test_return_with_unexpected_sentinels_still_recorded(self):
        # F-007: RETURN outcome event must not be silently dropped
        import copy
        ev = copy.deepcopy(SYNTHETIC_EVIDENCE)
        ev["cases"]["ex_getver"]["sentinels"] = [1, 2]
        events = adapter.build_trace_events(ev, "a" * 64, "b" * 40, "r")
        returns = [e for e in events if e["event"] == "bios_return"]
        self.assertEqual(len(returns), 1)
        self.assertEqual(returns[0]["details"]["sentinels"], "0102")

    def test_unknown_expected_raises(self):
        # F-007: unknown expected values must fail, not vanish from the trace
        import copy
        ev = copy.deepcopy(SYNTHETIC_EVIDENCE)
        ev["cases"]["cd_base"]["expected"] = "MAYBE"
        with self.assertRaises(ValueError):
            adapter.build_trace_events(ev, "a" * 64, "b" * 40, "r")

    def test_explicit_missing_bdk_main_blocked_before_harness(self):
        # F-005 end-to-end: explicit missing binary -> exit 2 BLOCKED, no harness run
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            rc = adapter.main(["--biosdevkit", "/definitely/missing-bdk-r62",
                               "--out-dir", str(out),
                               "--source-revision", "c" * 40])
            self.assertEqual(rc, 2)
            v3 = json.loads((out / "test-evidence-v3.json").read_text())
            self.assertEqual(v3["result"], "BLOCKED")
            self.assertEqual(v3["reason"], "INPUT_UNAVAILABLE")


class TestCr6203Cr6204(unittest.TestCase):
    def test_trace_labels_aggregate_not_continuous(self):
        events = adapter.build_trace_events(SYNTHETIC_EVIDENCE, "a" * 64, "b" * 40, "r")
        start = events[0]["details"]
        self.assertEqual(start["session_kind"], "aggregate_of_independent_cases")
        self.assertIs(start["continuous_execution"], False)
        self.assertEqual(start["case_order"], "slot_sorted_not_chronological")

    def test_v3_distinguishes_expected_pin_from_verified(self):
        v3 = adapter.build_test_evidence_v3(
            "PASS", None, rom_sha256="a" * 64, source_revision="b" * 40,
            run_id="r", biosdevkit_validation="PASS",
            biosdevkit_binary_sha256="c" * 64, biosdevkit_version="biosdevkit 0.1.0")
        obs = {o["key"]: o["value"] for o in v3["observations"]}
        self.assertEqual(obs["biosdevkit_commit_pin"], adapter.BDK_COMMIT_PIN)
        self.assertEqual(obs["biosdevkit_commit_pin_status"], "EXPECTED_NOT_VERIFIED_BY_BINARY")
        self.assertEqual(obs["biosdevkit_version"], "biosdevkit 0.1.0")
        self.assertEqual(obs["biosdevkit_binary_sha256"], "c" * 64)


DEFAULT_ROM_CR62 = ROOT / "build" / "debug" / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
STAGE6_EVIDENCE_CR62 = ROOT / "build" / "debug" / "stage6-api-entry" / "evidence.json"


@unittest.skipUnless(DEFAULT_ROM_CR62.is_file(), "default rom missing")
class TestStaleValidStage6EvidenceNotReusedCR6201(unittest.TestCase):
    def test_preplaced_valid_evidence_not_consumed_when_harness_writes_nothing(self):
        # CR62-01 end-to-end (R63 review CR62-R4): a stale VALID stage6
        # evidence.json pre-placed before the run must never be adopted.
        import hashlib
        import subprocess
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            rom_sha = hashlib.sha256(DEFAULT_ROM_CR62.read_bytes()).hexdigest()
            saved = STAGE6_EVIDENCE_CR62.read_bytes() if STAGE6_EVIDENCE_CR62.exists() else None
            real_run = subprocess.run
            try:
                STAGE6_EVIDENCE_CR62.parent.mkdir(parents=True, exist_ok=True)
                stale = {"status": "PASS", "rom_sha256": rom_sha,
                         "geargrafx_revision": "deadbeef" * 5, "cases": {}}
                STAGE6_EVIDENCE_CR62.write_text(json.dumps(stale), encoding="utf-8")

                def fake_run(cmd, *a, **k):
                    if (isinstance(cmd, (list, tuple)) and len(cmd) >= 2
                            and "geargrafx_stage6_api_entry.py" in str(cmd[1])):
                        return subprocess.CompletedProcess(cmd, 0)  # writes nothing
                    return real_run(cmd, *a, **k)

                with patch.object(adapter.subprocess, "run", side_effect=fake_run):
                    rc = adapter.main(["--out-dir", str(out), "--source-revision", "c" * 40])
                self.assertEqual(rc, 1)
                v3 = json.loads((out / "test-evidence-v3.json").read_text())
                self.assertEqual(v3["result"], "FAIL")
            finally:
                if saved is None:
                    try:
                        STAGE6_EVIDENCE_CR62.unlink()
                    except FileNotFoundError:
                        pass
                else:
                    STAGE6_EVIDENCE_CR62.write_bytes(saved)


if __name__ == "__main__":
    unittest.main()


DEFAULT_ROM_CR62 = ROOT / "build" / "debug" / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
STAGE6_EVIDENCE_CR62 = ROOT / "build" / "debug" / "stage6-api-entry" / "evidence.json"


class TestResolveSourceRevisionCR6202(unittest.TestCase):
    def test_explicit_all_zero_blocked(self):
        self.assertEqual(adapter.resolve_source_revision("0" * 40, lambda: "c" * 40),
                         ("0" * 40, True))

    def test_explicit_valid_not_blocked(self):
        self.assertEqual(adapter.resolve_source_revision("c" * 40, lambda: "0" * 40),
                         ("c" * 40, False))

    def test_explicit_bad_format_blocked(self):
        self.assertEqual(adapter.resolve_source_revision("zzz", lambda: "c" * 40),
                         ("0" * 40, True))

    def test_auto_all_zero_blocked(self):
        self.assertEqual(adapter.resolve_source_revision(None, lambda: "0" * 40),
                         ("0" * 40, True))

    def test_auto_valid_not_blocked(self):
        self.assertEqual(adapter.resolve_source_revision(None, lambda: "c" * 40),
                         ("c" * 40, False))


class TestInvalidateStaleOutputsCR6201(unittest.TestCase):
    def test_removes_only_known_files(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            for name in adapter.STALE_OUTPUT_NAMES:
                (out / name).write_text("stale", encoding="utf-8")
            (out / "keep.txt").write_text("keep", encoding="utf-8")
            stage6 = Path(td) / "stage6" / "evidence.json"
            stage6.parent.mkdir()
            stage6.write_text("stale", encoding="utf-8")
            adapter.invalidate_stale_outputs(out, stage6)
            for name in adapter.STALE_OUTPUT_NAMES:
                self.assertFalse((out / name).exists(), name)
            self.assertFalse(stage6.exists())
            self.assertTrue((out / "keep.txt").exists())


class TestStalePassInvalidationCR6201(unittest.TestCase):
    def test_stale_pass_and_manifest_gone_on_missing_rom(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            out.mkdir()
            (out / "test-evidence-v3.json").write_text(json.dumps({"result": "PASS"}))
            (out / "MANIFEST.sha256").write_text("deadbeef  x\n")
            rom = Path(td) / "missing.pce"
            rc = adapter.main(["--rom", str(rom), "--out-dir", str(out),
                               "--source-revision", "c" * 40])
            self.assertEqual(rc, 2)
            v3 = json.loads((out / "test-evidence-v3.json").read_text())
            self.assertEqual(v3["result"], "BLOCKED")
            self.assertFalse((out / "MANIFEST.sha256").exists())


@unittest.skipUnless(DEFAULT_ROM_CR62.is_file(), "default rom missing")
class TestCorruptStage6CannotPassCR6201(unittest.TestCase):
    def test_corrupt_stage6_evidence_cannot_pass(self):
        import subprocess
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            saved = STAGE6_EVIDENCE_CR62.read_bytes() if STAGE6_EVIDENCE_CR62.exists() else None
            real_run = subprocess.run
            try:
                def fake_run(cmd, *a, **k):
                    if (isinstance(cmd, (list, tuple)) and len(cmd) >= 2
                            and "geargrafx_stage6_api_entry.py" in str(cmd[1])):
                        STAGE6_EVIDENCE_CR62.parent.mkdir(parents=True, exist_ok=True)
                        STAGE6_EVIDENCE_CR62.write_text("{not json", encoding="utf-8")
                        return subprocess.CompletedProcess(cmd, 0)
                    return real_run(cmd, *a, **k)

                with patch.object(adapter.subprocess, "run", side_effect=fake_run):
                    rc = adapter.main(["--out-dir", str(out), "--source-revision", "c" * 40])
                self.assertNotEqual(rc, 0)
                v3 = json.loads((out / "test-evidence-v3.json").read_text())
                self.assertEqual(v3["result"], "FAIL")
                self.assertEqual(v3.get("reason"), "INVALID_INPUT")
            finally:
                if saved is None:
                    try:
                        STAGE6_EVIDENCE_CR62.unlink()
                    except FileNotFoundError:
                        pass
                else:
                    STAGE6_EVIDENCE_CR62.write_bytes(saved)


@unittest.skipUnless(DEFAULT_ROM_CR62.is_file(), "default rom missing")
class TestAllZeroSourceRevisionCannotPassCR6202(unittest.TestCase):
    def test_explicit_all_zero_never_passes(self):
        import hashlib
        import subprocess
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            rom_sha = hashlib.sha256(DEFAULT_ROM_CR62.read_bytes()).hexdigest()
            saved = STAGE6_EVIDENCE_CR62.read_bytes() if STAGE6_EVIDENCE_CR62.exists() else None
            real_run = subprocess.run
            try:
                def fake_run(cmd, *a, **k):
                    if (isinstance(cmd, (list, tuple)) and len(cmd) >= 2
                            and "geargrafx_stage6_api_entry.py" in str(cmd[1])):
                        STAGE6_EVIDENCE_CR62.parent.mkdir(parents=True, exist_ok=True)
                        ev = {
                            "status": "PASS",
                            "rom_sha256": rom_sha,
                            "geargrafx_revision": "deadbeef" * 5,
                            "cases": {},
                        }
                        STAGE6_EVIDENCE_CR62.write_text(json.dumps(ev), encoding="utf-8")
                        return subprocess.CompletedProcess(cmd, 0)
                    return real_run(cmd, *a, **k)

                with patch.object(adapter.subprocess, "run", side_effect=fake_run):
                    rc = adapter.main(["--out-dir", str(out),
                                       "--source-revision", "0" * 40])
                self.assertEqual(rc, 2)
                v3 = json.loads((out / "test-evidence-v3.json").read_text())
                self.assertEqual(v3["result"], "BLOCKED")
                self.assertEqual(v3.get("reason"), "INPUT_UNAVAILABLE")
            finally:
                if saved is None:
                    try:
                        STAGE6_EVIDENCE_CR62.unlink()
                    except FileNotFoundError:
                        pass
                else:
                    STAGE6_EVIDENCE_CR62.write_bytes(saved)


class TestCr6301InvalidationFailsClosed(unittest.TestCase):
    def test_helper_raises_on_permission_error_and_tolerates_missing(self):
        import tempfile
        from pathlib import Path as _P
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            out = _P(td)
            # missing files tolerated
            self.assertIsNone(adapter.invalidate_stale_outputs(out))
            (out / "test-evidence-v3.json").write_text('{"result": "PASS"}')
            real_unlink = _P.unlink

            def denying_unlink(self_p, *a, **k):
                if self_p.name == "test-evidence-v3.json":
                    raise PermissionError(13, "Permission denied", str(self_p))
                return real_unlink(self_p, *a, **k)

            with patch.object(_P, "unlink", denying_unlink):
                with self.assertRaises(adapter.StaleOutputInvalidationError):
                    adapter.invalidate_stale_outputs(out)

    def test_main_never_runs_harness_when_invalidation_fails(self):
        import contextlib
        import io
        import subprocess
        import tempfile
        from pathlib import Path as _P
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            out = _P(td) / "out"
            out.mkdir(parents=True)
            (out / "test-evidence-v3.json").write_text(
                json.dumps({"schema_version": 3, "result": "PASS"}))
            (out / "MANIFEST.sha256").write_text("stale\n")
            real_unlink = _P.unlink

            def denying_unlink(self_p, *a, **k):
                if self_p.name == "test-evidence-v3.json":
                    raise PermissionError(13, "Permission denied", str(self_p))
                return real_unlink(self_p, *a, **k)

            harness_calls = []

            def fake_run(cmd, *a, **k):
                harness_calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0)

            err = io.StringIO()
            with patch.object(_P, "unlink", denying_unlink), \
                    patch.object(adapter.subprocess, "run", side_effect=fake_run), \
                    contextlib.redirect_stderr(err):
                rc = adapter.main(["--out-dir", str(out),
                                   "--source-revision", "c" * 40])
            self.assertEqual(rc, 2)
            self.assertEqual(harness_calls, [], "harness must not run when invalidation fails")
            self.assertIn("failed to invalidate stale output", err.getvalue())
            v3 = json.loads((out / "test-evidence-v3.json").read_text())
            self.assertEqual(v3["result"], "BLOCKED")

    @unittest.skipUnless(DEFAULT_ROM_CR62.is_file(), "default rom missing")
    def test_pre_harness_stage6_invalidation_failure_blocks(self):
        import contextlib
        import io
        import subprocess
        import tempfile
        from pathlib import Path as _P
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            out = _P(td) / "out"
            saved = STAGE6_EVIDENCE_CR62.read_bytes() if STAGE6_EVIDENCE_CR62.exists() else None
            real_unlink = _P.unlink
            try:
                STAGE6_EVIDENCE_CR62.parent.mkdir(parents=True, exist_ok=True)
                STAGE6_EVIDENCE_CR62.write_text('{"status": "PASS"}')
                calls = {"n": 0}

                def denying_unlink(self_p, *a, **k):
                    if "stage6-api-entry" in str(self_p):
                        calls["n"] += 1
                        raise PermissionError(13, "Permission denied", str(self_p))
                    return real_unlink(self_p, *a, **k)

                harness_calls = []

                def fake_run(cmd, *a, **k):
                    harness_calls.append(cmd)
                    return subprocess.CompletedProcess(cmd, 0)

                err = io.StringIO()
                with patch.object(_P, "unlink", denying_unlink), \
                        patch.object(adapter.subprocess, "run", side_effect=fake_run), \
                        contextlib.redirect_stderr(err):
                    rc = adapter.main(["--out-dir", str(out),
                                       "--source-revision", "c" * 40])
                self.assertEqual(rc, 2)
                self.assertGreaterEqual(calls["n"], 1)
                self.assertEqual(harness_calls, [], "harness must not run")
                self.assertIn("failed to invalidate stale output", err.getvalue())
            finally:
                if saved is None:
                    try:
                        STAGE6_EVIDENCE_CR62.unlink()
                    except FileNotFoundError:
                        pass
                else:
                    STAGE6_EVIDENCE_CR62.write_bytes(saved)


class TestCr6301AtomicBlockedOverwrite(unittest.TestCase):
    def test_stale_pass_replaced_even_when_direct_unlink_and_write_denied(self):
        # R64 review residual: unlink denied AND direct write to the stale
        # v3 name denied -> atomic temp+replace must still leave BLOCKED.
        import contextlib
        import io
        import tempfile
        from pathlib import Path as _P
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            out = _P(td) / "out"
            out.mkdir(parents=True)
            v3p = out / "test-evidence-v3.json"
            v3p.write_text(json.dumps({"schema_version": 3, "result": "PASS"}))
            (out / "MANIFEST.sha256").write_text("stale\n")
            real_unlink = _P.unlink
            real_write_text = _P.write_text

            def denying_unlink(self_p, *a, **k):
                if self_p.name == "test-evidence-v3.json":
                    raise PermissionError(13, "denied", str(self_p))
                return real_unlink(self_p, *a, **k)

            def denying_write(self_p, data, *a, **k):
                if self_p.name == "test-evidence-v3.json":
                    raise PermissionError(13, "denied", str(self_p))
                return real_write_text(self_p, data, *a, **k)

            err = io.StringIO()
            with patch.object(_P, "unlink", denying_unlink), \
                    patch.object(_P, "write_text", denying_write), \
                    contextlib.redirect_stderr(err):
                rc = adapter.main(["--out-dir", str(out),
                                   "--source-revision", "c" * 40])
            self.assertEqual(rc, 2)
            v3 = json.loads(v3p.read_text())
            self.assertEqual(v3["result"], "BLOCKED")
            self.assertIn("failed to invalidate stale output", err.getvalue())
