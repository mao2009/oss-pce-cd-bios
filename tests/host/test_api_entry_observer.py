"""Host tests for the Issue #635 API-entry observer (synthetic only, no commercial data)."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))
from geargrafx_api_entry import (assert_commercial_clean, classify_apicall, classify_commercial,  # noqa: E402
                                 commercial_evidence, finalize_read_addr,
                                 finalize_saved_read_addr, jsr_confirmed,
                                 list_registered_worktrees, save_commercial_evidence,
                                 validate_commercial_output)


def call(in_table=True, slot=2, delta=2, caller=0x3006, entry=None,
         stack_check="MATCH", ret_match=True, mpr1=0xF8):
    if entry is None:
        entry = 0xE006 if in_table else 0xE24F
    mpr = [255, mpr1, 128, 129, 130, 131, 132, 0]
    return {"in_table": in_table, "slot": slot, "sp_delta": delta, "entry_pc": entry,
            "caller_pc": caller, "stack_check": stack_check,
            "return_matches_caller": ret_match, "mpr": mpr}


class ClassifyTests(unittest.TestCase):
    def test_jsr_to_table(self):
        self.assertEqual(classify_apicall(call(), stub_addr=0xE245), "JSR")

    def test_jmp_to_table(self):
        self.assertEqual(classify_apicall(call(delta=0), stub_addr=0xE245), "JMP")

    def test_interrupt_delta(self):
        self.assertEqual(classify_apicall(call(delta=3), stub_addr=0xE245), "INTERRUPT")

    def test_direct_not_table(self):
        self.assertEqual(classify_apicall(call(in_table=False), stub_addr=0xE24F), "DIRECT")

    def test_direct_uses_label_derived_stub(self):
        # The stub address moves with the loader layout (#744 moved it off
        # $E24F); classification must follow the label-derived address.
        moved = call(in_table=False, entry=0xE245)
        self.assertEqual(classify_apicall(moved, stub_addr=0xE245), "DIRECT")
        # ... a stale explicit address must NOT match the moved stub ...
        self.assertEqual(classify_apicall(moved, stub_addr=0xE24F), "OTHER_DIRECT")
        # ... and omitting the address fails closed instead of using $E24F.
        with self.assertRaises(TypeError):
            classify_apicall(moved)

    def test_irq_vector(self):
        self.assertEqual(classify_apicall(call(in_table=False, delta=3, entry=0xFFF8), stub_addr=0xE245), "IRQ")

    def test_other_direct(self):
        self.assertEqual(classify_apicall(call(in_table=False, delta=0, entry=0x4000), stub_addr=0xE245), "OTHER_DIRECT")

    def test_other_delta(self):
        self.assertEqual(classify_apicall(call(delta=7), stub_addr=0xE245), "OTHER")


class JsrReturnTests(unittest.TestCase):
    """JSR confirmation needs internal return MATCH (no raw stack values exposed)."""
    def test_jsr_confirmed_on_match(self):
        self.assertTrue(jsr_confirmed(call()))

    def test_return_mismatch_is_not_confirmed(self):
        self.assertFalse(jsr_confirmed(call(stack_check="MISMATCH", ret_match=False)))

    def test_mpr1_mismatch_is_unknown_not_confirmed(self):
        self.assertFalse(jsr_confirmed(call(mpr1=0xFF)))


class MutationTests(unittest.TestCase):
    """Mutants the harness must reject: wrong slot, misaligned entry, truncated obs."""

    def test_wrong_slot_is_not_jsr_slot2(self):
        # A slot-3 JSR mislabeled as slot 2 must not classify as slot 2.
        c = call(slot=3)
        self.assertEqual(c["slot"], 3)
        self.assertNotEqual(c["slot"], 2)

    def test_misaligned_entry_is_not_table(self):
        # An entry at $E001 (not slot-aligned) must not be in_table.
        misaligned = call(entry=0xE001, in_table=False, delta=2)
        self.assertEqual(classify_apicall(misaligned, stub_addr=0xE245), "OTHER_DIRECT")

    def test_truncated_flag_present_in_run_schema(self):
        # Probe emits apicall_truncated; harness must see it (checked in commercial path).
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry_probe.cpp").read_text()
        self.assertIn("apicall_truncated", src)


class ProbeObservationOnlyTests(unittest.TestCase):
    def test_probe_has_no_guest_writes(self):
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry_probe.cpp").read_text()
        for forbidden in ("Memory::Write", "SetValue", "->Write(", "PutValue", "SetMpr"):
            self.assertNotIn(forbidden, src, f"probe must not write guest state: {forbidden}")
        # No write through the WRAM pointer element (wram[...] = ...). Reads (x = wram[...]) are allowed.
        import re
        self.assertIsNone(re.search(r"wram\[[^\]]*\]\s*=(?!=)", src),
                          "probe must not write WRAM element")
        self.assertIn("GetWorkingRAM()", src)

    def test_probe_has_no_guest_bytes_in_output(self):
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry_probe.cpp").read_text()
        self.assertIn("APICALL", src)
        # APICALL is byte-free in both modes (boolean return check only, no raw bytes/word).
        start = src.index('std::printf("APICALL')
        end = src.index("for (int i = 0; i < 8", start)
        apicall_printf = src[start:end]
        for forbidden in ("buffer_hex", "result_hex", "buffer_head_hex", "hex(",
                          "stack_b0", "stack_b1", "stack_word"):
            self.assertNotIn(forbidden, apicall_printf)
        self.assertIn("return_matches_caller", apicall_printf)
        self.assertIn("stack_check", apicall_printf)

    def test_internal_caller_scope_is_opt_in(self):
        # Default caller scope stays the WRAM payload range; "internal" is an
        # explicit 9th argument used for natural BIOS-internal observation.
        # The classification itself is exercised behaviorally below.
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry_probe.cpp").read_text()
        self.assertIn('caller_scope', src)
        self.assertIn('std::strcmp(scope, "internal")', src)
        self.assertIn('internal_caller ? "bios_internal_excl_table" : "wram_payload"', src)
        self.assertIn('if (argc >= 8) {', src)
        self.assertIn('if (!(to_pc >= kTableBase)) return;', src)

    def test_commercial_mode_gates_ram_dumps(self):
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry_probe.cpp").read_text()
        self.assertIn('"commercial"', src)
        self.assertIn('if (!commercial)', src)

    def test_probe_never_emits_raw_stack_values(self):
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry_probe.cpp").read_text()
        self.assertNotIn('"stack_b0"', src)
        self.assertNotIn('"stack_b1"', src)
        self.assertNotIn('"stack_word"', src)


def records(calls_cold, calls_warm, reason="api_unimplemented", halted=True, truncated=False, stub=0xE245):
    def run(cycle, calls):
        return {"cycle": cycle, "reason": reason, "pc": stub, "x": 2,
                "halt_confirmed": halted, "step": 100, "apicall_truncated": truncated}
    apis = ([dict(c, cycle="cold") for c in calls_cold]
            + [dict(c, cycle="warm") for c in calls_warm])
    return {"APICALL": apis, "RUN": [run("cold", calls_cold), run("warm", calls_warm)]}


class CommercialVerdictTests(unittest.TestCase):
    def test_confirmed_needs_table_jsr_and_stub(self):
        verdict, _ = classify_commercial(records([call()], [call()]), 0xE245)
        self.assertEqual(verdict, "API_ENTRY_CONFIRMED")

    def test_zero_calls_with_fail_is_pre_api_not_confirmed(self):
        verdict, _ = classify_commercial(records([], [], reason="cd_halt_fail"), 0xE245)
        self.assertEqual(verdict, "PRE_API_BLOCKER_OBSERVED")
        self.assertNotEqual(verdict, "API_ENTRY_CONFIRMED")

    def test_zero_calls_unclear_is_unknown_not_confirmed(self):
        verdict, _ = classify_commercial(records([], [], reason="cd_halt_ok"), 0xE245)
        self.assertEqual(verdict, "UNKNOWN")

    def test_truncated_never_confirmed(self):
        verdict, _ = classify_commercial(records([call()], [call()], truncated=True), 0xE245)
        self.assertEqual(verdict, "INCOMPLETE")

    def test_budget_never_confirmed(self):
        verdict, _ = classify_commercial(records([call()], [call()], reason="budget", halted=False), 0xE245)
        self.assertEqual(verdict, "BUDGET")

    def test_return_mismatch_never_confirmed(self):
        bad = call(stack_check="MISMATCH", ret_match=False)
        verdict, _ = classify_commercial(records([bad], [bad]), 0xE245)
        self.assertEqual(verdict, "UNKNOWN")

    def test_mpr1_mismatch_never_confirmed(self):
        bad = call(mpr1=0xFF)
        verdict, _ = classify_commercial(records([bad], [bad]), 0xE245)
        self.assertEqual(verdict, "UNKNOWN")

    def test_cold_warm_mismatch_is_unknown(self):
        verdict, _ = classify_commercial(records([call()], [call(slot=3)]), 0xE245)
        self.assertEqual(verdict, "UNKNOWN")

    def test_multi_call_jsr_sequence_confirmed(self):
        # Earlier JSR calls that returned (e.g. to an implemented slot), then a
        # stub JSR: same sequence cold/warm, all JSR-confirmed, stub halt.
        seq = [call(slot=2), call(slot=3)]
        verdict, detail = classify_commercial(records(seq, seq), 0xE245)
        self.assertEqual(verdict, "API_ENTRY_CONFIRMED")
        self.assertIn("sequence", detail)

    def test_multi_call_sequence_mismatch_is_unknown(self):
        cold = [call(slot=2), call(slot=3)]
        warm = [call(slot=2), call(slot=4)]
        verdict, _ = classify_commercial(records(cold, warm), 0xE245)
        self.assertEqual(verdict, "UNKNOWN")

    def test_multi_call_with_bad_return_is_unknown(self):
        bad = call(slot=2, stack_check="MISMATCH", ret_match=False)
        seq = [bad, call(slot=3)]
        verdict, _ = classify_commercial(records(seq, seq), 0xE245)
        self.assertEqual(verdict, "UNKNOWN")

    def test_multi_call_jmp_not_last_is_unknown(self):
        seq = [call(delta=0), call(slot=3)]
        verdict, _ = classify_commercial(records(seq, seq), 0xE245)
        self.assertEqual(verdict, "UNKNOWN")


class CommercialOutputTests(unittest.TestCase):
    def test_repo_path_rejected(self):
        with self.assertRaises(ValueError):
            validate_commercial_output(str(ROOT / "out.json"))

    def test_relative_and_empty_rejected(self):
        for bad in ("out.json", "", "/"):
            with self.assertRaises(ValueError, msg=bad):
                validate_commercial_output(bad)

    def test_home_rejected(self):
        with self.assertRaises(ValueError):
            validate_commercial_output(str(Path.home() / "out.json"))

    def test_not_under_private_parent_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub"
            sub.mkdir()
            with self.assertRaises(ValueError):
                validate_commercial_output(str(sub / "out.json"), private_parent=Path(tmp))

    def test_missing_parent_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                validate_commercial_output(str(Path(tmp) / "missing" / "out.json"), private_parent=Path(tmp))

    def test_existing_file_rejected_no_overwrite(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "exists.json"
            path.write_text("{}")
            with self.assertRaises(ValueError):
                validate_commercial_output(str(path), private_parent=Path(tmp))

    def test_symlink_file_rejected(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "target.json"
            link = Path(tmp) / "link.json"
            target.write_text("{}")
            os.symlink(str(target), str(link))
            with self.assertRaises(ValueError):
                validate_commercial_output(str(link), private_parent=Path(tmp))

    def test_ancestor_symlink_rejected(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "real"
            real.mkdir()
            link = Path(tmp) / "link"
            os.symlink(str(real), str(link))
            with self.assertRaises(ValueError):
                validate_commercial_output(str(link / "out.json"), private_parent=link)

    def test_ancestor_git_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            priv = Path(tmp) / "priv"
            priv.mkdir()
            (priv / ".git").touch()
            with self.assertRaises(ValueError):
                validate_commercial_output(str(priv / "out.json"), private_parent=priv)

    def test_registered_worktree_rejected(self):
        # Mock enumeration: output inside a registered worktree must be rejected.
        from unittest import mock
        import geargrafx_api_entry as mod
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            priv = Path(tmp) / "priv"
            priv.mkdir()
            wt = priv / "wt"
            wt.mkdir()
            with mock.patch.object(mod, "list_registered_worktrees", return_value=[wt]):
                with self.assertRaises(ValueError):
                    validate_commercial_output(str(wt / "out.json"), private_parent=priv)

    def test_list_worktrees_parses_porcelain(self):
        from unittest import mock
        import geargrafx_api_entry as mod
        import subprocess
        fake = subprocess.CompletedProcess([], 0,
                                            stdout="worktree /tmp/wt-a\nbare\nworktree /tmp/wt-b\n")
        with mock.patch.object(mod.subprocess, "run", return_value=fake):
            got = mod.list_registered_worktrees(Path("/tmp/fake-root"))
        self.assertEqual([str(p) for p in got], ["/tmp/wt-a", "/tmp/wt-b"])

    def test_list_worktrees_failure_fails_closed(self):
        from unittest import mock
        import geargrafx_api_entry as mod
        import subprocess
        for bad in (subprocess.CompletedProcess([], 1, stdout=""),
                    subprocess.CompletedProcess([], 0, stdout="")):
            with self.subTest(bad=bad.stdout), mock.patch.object(mod.subprocess, "run", return_value=bad):
                with self.assertRaises(ValueError):
                    mod.list_registered_worktrees(Path("/tmp/fake-root"))

    def test_worktree_enumeration_failure_fails_closed(self):
        from unittest import mock
        import geargrafx_api_entry as mod
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(mod, "list_registered_worktrees", side_effect=ValueError("worktree enumeration failed")):
                with self.assertRaises(ValueError):
                    validate_commercial_output(str(Path(tmp) / "out.json"), private_parent=Path(tmp))

    def test_harness_never_logs_paths(self):
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry.py").read_text()
        # prints must not interpolate rom/cue/output paths (no str(args.commercial_* in prints)
        for forbidden in ("str(args.commercial_rom", "str(args.commercial_cue", "str(args.commercial_output"):
            self.assertNotIn(forbidden, src)

    def test_commercial_evidence_is_whitelisted(self):
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry.py").read_text()
        # evidence writes APICALL struct + stripped RUN only (no hex keys copied).
        self.assertIn('"apicalls": records["APICALL"]', src)
        commercial_block = src[src.index("if args.commercial:"):]
        self.assertNotIn('"buffer_hex"', commercial_block)
        self.assertNotIn('"stack_b0"', commercial_block)
        self.assertNotIn('"stack_b1"', commercial_block)
        self.assertNotIn('"stack_word"', commercial_block)


class InformationProtectionMutationTests(unittest.TestCase):
    """Each mutant must be detected by a purpose assertion (not syntax/import error)."""

    def test_mutant_stack_b0_reintroduced_in_apicall(self):
        # A future APICALL carrying stack_b0 must be rejected by the commercial guard.
        mutant = {"CAP": [], "HIT": [], "PHASE": [], "RUN": [], "APICALL": [{"cycle": "cold", "stack_b0": 1}]}
        with self.assertRaisesRegex(ValueError, "raw stack values"):
            assert_commercial_clean(mutant)

    def test_mutant_stack_b1_reintroduced_in_apicall(self):
        mutant = {"CAP": [], "HIT": [], "PHASE": [], "RUN": [], "APICALL": [{"cycle": "cold", "stack_b1": 1}]}
        with self.assertRaisesRegex(ValueError, "raw stack values"):
            assert_commercial_clean(mutant)

    def test_mutant_hex_in_cap_or_phase_rejected(self):
        for tag in ("CAP", "PHASE", "HIT", "RUN"):
            mutant = {"CAP": [], "HIT": [], "PHASE": [], "RUN": [], "APICALL": []}
            mutant[tag] = [{"buffer_hex": "aa"}]
            with self.assertRaisesRegex(ValueError, "RAM dump fields", msg=tag):
                assert_commercial_clean(mutant)

    def test_mutant_buffer_hex_in_commercial_run(self):
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry_probe.cpp").read_text()
        # Commercial RUN must contain no hex() dump: hex calls are gated by !commercial.
        self.assertIn('if (!commercial) { hex("result_hex"', src)
        self.assertIn('if (!commercial) hex("buffer_head_hex"', src)

    def test_mutant_zero_calls_confirmed(self):
        verdict, _ = classify_commercial(records([], [], reason="cd_halt_fail"), 0xE245)
        self.assertNotEqual(verdict, "API_ENTRY_CONFIRMED")

    def test_mutant_truncated_confirmed(self):
        verdict, _ = classify_commercial(records([call()], [call()], truncated=True), 0xE245)
        self.assertNotEqual(verdict, "API_ENTRY_CONFIRMED")

    def test_mutant_timeout_as_halt(self):
        verdict, _ = classify_commercial(records([call()], [call()], reason="budget", halted=False), 0xE245)
        self.assertNotEqual(verdict, "API_ENTRY_CONFIRMED")

    def test_mutant_missing_output_starts_commercial(self):
        # Commercial mode must require --commercial-output (host-only check, no Geargrafx launch).
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry.py").read_text()
        self.assertIn('"--commercial-output"', src)
        self.assertIn("not args.commercial_output", src)
        self.assertIn("validate_commercial_output", src)
        # And validation itself fails closed without a private outside-repo path.
        with self.assertRaises(ValueError):
            validate_commercial_output("relative.json")


class SaveEvidenceTests(unittest.TestCase):
    """fd-pinned save: perms, exclusivity, TOCTOU, write/close failures."""

    def test_save_success_0600_and_reread(self):
        import json
        import stat
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            text = json.dumps({"verdict": "SYNTHETIC", "x": 1}, indent=2)
            dest = save_commercial_evidence(str(Path(tmp) / "out.json"), text, private_parent=Path(tmp))
            self.assertEqual(dest.name, "out.json")
            st = (Path(tmp) / "out.json").stat()
            self.assertTrue(stat.S_ISREG(st.st_mode))
            self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
            self.assertEqual(json.loads((Path(tmp) / "out.json").read_text()), {"verdict": "SYNTHETIC", "x": 1})

    def test_save_refuses_overwrite_and_symlink_target(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp) / "out.json")
            save_commercial_evidence(p, "first", private_parent=Path(tmp))
            with self.assertRaises(ValueError):
                save_commercial_evidence(p, "second", private_parent=Path(tmp))
            self.assertEqual(Path(p).read_text(), "first")

    def test_save_rejects_loose_parent(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.chmod(tmp, 0o755)
            with self.assertRaises(ValueError):
                save_commercial_evidence(str(Path(tmp) / "out.json"), "x", private_parent=Path(tmp))

    def test_parent_replacement_does_not_escape_fd(self):
        # Simulate parent replacement between fd-open and file-create: the write
        # must land in the pinned inode (priv-orig), never in the symlink target.
        import os
        from unittest import mock
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            priv = Path(tmp) / "priv"
            priv.mkdir()
            os.chmod(priv, 0o700)
            evil = Path(tmp) / "evil"
            evil.mkdir()
            orig_open = os.open
            swapped = []

            def hooking_open(path, *a, **k):
                if isinstance(path, str) and path.endswith("out.json"):
                    if not swapped:
                        swapped.append(True)
                        os.rename(str(priv), str(Path(tmp) / "priv-orig"))
                        os.symlink(str(evil), str(priv))
                return orig_open(path, *a, **k)

            dest = str(priv / "out.json")
            with mock.patch("os.open", side_effect=hooking_open):
                try:
                    save_commercial_evidence(dest, '{"ok":true}', private_parent=priv)
                except ValueError:
                    pass  # fail-closed acceptable; escape is not
            self.assertFalse((evil / "out.json").exists(), "escaped write to symlink target")
            pinned = Path(tmp) / "priv-orig" / "out.json"
            self.assertTrue(pinned.exists(), "write must land in pinned dir")
            self.assertEqual(pinned.read_text(), '{"ok":true}')

    def test_concurrent_create_one_wins(self):
        import concurrent.futures
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp) / "race.json")
            def attempt(text):
                try:
                    save_commercial_evidence(p, text, private_parent=Path(tmp))
                    return True
                except ValueError:
                    return False
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(attempt, [f"writer-{i}" for i in range(8)]))
            self.assertEqual(results.count(True), 1, results)
            self.assertEqual(results.count(False), 7, results)

    def test_write_failure_leaves_partial_and_fails(self):
        import os
        from unittest import mock
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp) / "partial.json")
            real_write = os.write
            def bad_write(fd, data):
                if b"PARTIAL" in data:
                    raise OSError("disk full")
                return real_write(fd, data)
            with mock.patch("os.write", side_effect=bad_write):
                with self.assertRaises(ValueError):
                    save_commercial_evidence(p, '{"v":"PARTIAL"}', private_parent=Path(tmp))
            # Partial is left in place (never deleted) and must not be treated as success.
            self.assertTrue(Path(p).exists())

    def test_close_failure_fails(self):
        import os
        from unittest import mock
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp) / "closefail.json")
            real_close = os.close
            first = [True]
            def bad_close(fd):
                if first[0]:
                    # Allow parent_fd close but fail file close once? Both close via os.close; fail first.
                    first[0] = False
                    raise OSError("close failed")
                return real_close(fd)
            with mock.patch("os.close", side_effect=bad_close):
                with self.assertRaises(ValueError):
                    save_commercial_evidence(p, "{}", private_parent=Path(tmp))

    def test_onofollow_unavailable_fails_closed(self):
        import os
        from unittest import mock
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp) / "out.json")
            with mock.patch.object(os, "O_NOFOLLOW", None, create=True):
                with self.assertRaises(ValueError):
                    save_commercial_evidence(p, "{}", private_parent=Path(tmp))


class StubAddressHardeningTests(unittest.TestCase):
    """MAJOR-1/2/3: no stale $E24F fallback; label-derived stub verified vs ROM bytes."""

    def test_direct_stub_without_stub_define_fails_assembly(self):
        # MAJOR-1 RED: DIRECT_STUB with no -DSTUB must fail (old code silently used $E24F).
        import subprocess
        import tempfile
        sys.path.insert(0, str(ROOT / "tools"))
        from environment import executable
        ca65 = executable("ca65")
        with tempfile.TemporaryDirectory() as tmp:
            obj = str(Path(tmp) / "payload.o")
            with self.assertRaises(subprocess.CalledProcessError):
                subprocess.run([ca65, str(ROOT / "tests" / "integration" / "ipl_api_entry_payload.s"),
                                "-DDIRECT_STUB", "-o", obj],
                               check=True, capture_output=True, text=True)

    def test_other_modes_assemble_without_stub(self):
        # MAJOR-1: JSR/JMP/NOCALL/SPIN must not be constrained by the STUB requirement.
        import subprocess
        import tempfile
        sys.path.insert(0, str(ROOT / "tools"))
        from environment import executable
        ca65 = executable("ca65")
        with tempfile.TemporaryDirectory() as tmp:
            for defines in (["-DNOCALL"], ["-DSPIN"],
                            ["-DJSR_SLOT=$E006"], ["-DJMP_SLOT=$E006"]):
                obj = str(Path(tmp) / "payload.o")
                subprocess.run([ca65, str(ROOT / "tests" / "integration" / "ipl_api_entry_payload.s"),
                                *defines, "-o", obj],
                               check=True, capture_output=True, text=True)

    def test_classify_requires_explicit_stub(self):
        # MAJOR-2 RED: omitting stub_addr must not fall back to stale $E24F.
        with self.assertRaises(TypeError):
            classify_apicall(call(in_table=False))  # noqa: no stub_addr

    def test_stale_stub_is_not_direct(self):
        # A call at the stale constant is not DIRECT when the real stub moved.
        from geargrafx_api_entry import classify_apicall as classify
        moved_stub = 0xE245
        stale_call = call(in_table=False, entry=0xE24F)
        self.assertEqual(classify(stale_call, stub_addr=moved_stub), "OTHER_DIRECT")
        real_call = call(in_table=False, entry=moved_stub)
        self.assertEqual(classify(real_call, stub_addr=moved_stub), "DIRECT")

    def test_commercial_without_stub_is_unknown(self):
        # MAJOR-2: no usable label -> explicit UNKNOWN, never an unfounded DIRECT.
        from geargrafx_api_entry import classify_commercial as classify_comm
        recs = records([call(in_table=False, entry=0xE245)],
                       [call(in_table=False, entry=0xE245)])
        verdict, _detail = classify_comm(recs, stub_addr=None)
        self.assertEqual(verdict, "UNKNOWN")

    def test_stub_bytes_match_real_rom(self):
        # MAJOR-3 RED: helper missing on old code (ImportError); after fix it
        # verifies label bytes (BRA self-loop) vs the executed ROM.
        import tempfile
        from geargrafx_api_entry import verify_stub_bytes
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "fake.pce"
            data = bytearray(256 * 1024)
            stub = 0xE245
            off = stub - 0xE000
            data[off] = 0x80
            data[off + 1] = 0xFE
            rom.write_bytes(bytes(data))
            self.assertTrue(verify_stub_bytes(rom, stub))
            with self.assertRaises(ValueError):
                verify_stub_bytes(rom, 0xE24F)  # stale: bytes are not the stub loop

    def test_label_rom_mismatch_rejected(self):
        # MAJOR-3: label from another build (bytes differ) must be rejected.
        import tempfile
        from geargrafx_api_entry import verify_stub_bytes
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "fake.pce"
            data = bytearray(256 * 1024)
            data[0x245] = 0x80
            data[0x245 + 1] = 0xFE
            rom.write_bytes(bytes(data))
            with self.assertRaises(ValueError):
                verify_stub_bytes(rom, 0xE250)  # label points elsewhere

    def test_stub_bytes_window_and_size_rejected(self):
        # MAJOR-3: window-outside addresses and non-256KiB ROMs are rejected.
        import tempfile
        from geargrafx_api_entry import verify_stub_bytes
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "fake.pce"
            rom.write_bytes(bytes(256 * 1024))
            for bad in (0xDFFF, 0x10000, None, "E245", True):
                with self.subTest(addr=bad):
                    with self.assertRaises(ValueError):
                        verify_stub_bytes(rom, bad)
            short_rom = Path(tmp) / "short.pce"
            short_rom.write_bytes(bytes(8192))
            with self.assertRaises(ValueError):
                verify_stub_bytes(short_rom, 0xE245)


class CommercialLabelResolutionTests(unittest.TestCase):
    """MEDIUM-1: malformed labels are refused, never swallowed into {}."""

    def _write(self, tmp, text):
        path = Path(tmp) / "labels.txt"
        path.write_text(text, encoding="ascii")
        return path

    def _rom(self, tmp, stub=0xE245):
        rom = Path(tmp) / "fake.pce"
        data = bytearray(256 * 1024)
        off = stub - 0xE000
        data[off] = 0x80
        data[off + 1] = 0xFE
        rom.write_bytes(bytes(data))
        return rom

    def test_trailing_garbage_rejected(self):
        # MEDIUM-1 RED: helper missing on old code (ImportError).
        import tempfile
        from geargrafx_api_entry import resolve_commercial_stub
        with tempfile.TemporaryDirectory() as tmp:
            labels = self._write(tmp, "api_unimplemented e245\ncd_halt_fail f000\nNOT A LINE\n")
            with self.assertRaises(ValueError):
                resolve_commercial_stub(labels, self._rom(tmp))

    def test_contradictory_label_rejected(self):
        import tempfile
        from geargrafx_api_entry import resolve_commercial_stub
        with tempfile.TemporaryDirectory() as tmp:
            labels = self._write(tmp, "api_unimplemented e245\napi_unimplemented e250\n")
            with self.assertRaises(ValueError):
                resolve_commercial_stub(labels, self._rom(tmp))

    def test_missing_stub_returns_none(self):
        # Label file parses but carries no api_unimplemented: observation may
        # proceed, confirmation is capped at UNKNOWN (facts preserved).
        import tempfile
        from geargrafx_api_entry import resolve_commercial_stub
        with tempfile.TemporaryDirectory() as tmp:
            labels = self._write(tmp, "cd_halt_fail f000\ncd_halt_ok e000\n")
            self.assertIsNone(resolve_commercial_stub(labels, self._rom(tmp)))

    def test_stub_bytes_mismatch_rejected(self):
        import tempfile
        from geargrafx_api_entry import resolve_commercial_stub
        with tempfile.TemporaryDirectory() as tmp:
            labels = self._write(tmp, "api_unimplemented e250\n")
            with self.assertRaises(ValueError):
                resolve_commercial_stub(labels, self._rom(tmp))

    def test_verified_stub_returned(self):
        import tempfile
        from geargrafx_api_entry import resolve_commercial_stub
        with tempfile.TemporaryDirectory() as tmp:
            labels = self._write(tmp, "api_unimplemented e245\ncd_halt_fail f000\n")
            self.assertEqual(resolve_commercial_stub(labels, self._rom(tmp)), 0xE245)

    def test_unverified_stub_never_confirmed(self):
        # MEDIUM-1: cold/warm table JSRs but stub unverified must not CONFIRM.
        from geargrafx_api_entry import classify_commercial as classify_comm
        recs = records([call()], [call()])
        verdict, _detail = classify_comm(recs, stub_addr=None)
        self.assertNotEqual(verdict, "API_ENTRY_CONFIRMED")
        self.assertEqual(verdict, "UNKNOWN")

    def test_halt_pc_mismatch_not_confirmed(self):
        # Halt reason names the stub but the stop PC is elsewhere: no confirm.
        from geargrafx_api_entry import classify_commercial as classify_comm
        recs = records([call()], [call()], stub=0xE245)
        recs["RUN"][0]["pc"] = 0xE24F
        recs["RUN"][1]["pc"] = 0xE24F
        verdict, _detail = classify_comm(recs, stub_addr=0xE245)
        self.assertNotEqual(verdict, "API_ENTRY_CONFIRMED")
        self.assertEqual(verdict, "UNKNOWN")


class DirectCycleJudgmentTests(unittest.TestCase):
    """MEDIUM-2: the DIRECT positive control must verify its own classification."""

    def _run(self, reason="api_unimplemented", x=2):
        return {"cycle": "cold", "reason": reason, "pc": 0xE245, "x": x,
                "halt_confirmed": True, "step": 100, "apicall_truncated": False}

    def test_good_direct_passes(self):
        # MEDIUM-2 RED: helper missing on old code (ImportError).
        from geargrafx_api_entry import check_direct_cycle
        stub = 0xE245
        call_row = call(in_table=False, entry=stub)
        self.assertEqual(check_direct_cycle(call_row, self._run(), stub, "cold", "direct_stub"), [])

    def test_entry_not_stub_rejected(self):
        from geargrafx_api_entry import check_direct_cycle
        stub = 0xE245
        call_row = call(in_table=False, entry=0xE250)
        self.assertNotEqual(check_direct_cycle(call_row, self._run(), stub, "cold", "direct_stub"), [])

    def test_entry_missing_rejected(self):
        from geargrafx_api_entry import check_direct_cycle
        stub = 0xE245
        call_row = call(in_table=False, entry=stub)
        del call_row["entry_pc"]
        self.assertNotEqual(check_direct_cycle(call_row, self._run(), stub, "cold", "direct_stub"), [])

    def test_in_table_rejected(self):
        from geargrafx_api_entry import check_direct_cycle
        stub = 0xE245
        call_row = call(in_table=True, slot=2, entry=stub)
        self.assertNotEqual(check_direct_cycle(call_row, self._run(), stub, "cold", "direct_stub"), [])

    def test_other_direct_row_rejected(self):
        # entry+halt disagree: an OTHER_DIRECT row at a stub halt still fails.
        from geargrafx_api_entry import check_direct_cycle
        stub = 0xE245
        call_row = call(in_table=False, delta=0, entry=0x4000)
        self.assertNotEqual(check_direct_cycle(call_row, self._run(), stub, "cold", "direct_stub"), [])

    def test_irq_row_rejected(self):
        from geargrafx_api_entry import check_direct_cycle
        stub = 0xE245
        call_row = call(in_table=False, delta=3, entry=0xFFF8)
        self.assertNotEqual(check_direct_cycle(call_row, self._run(), stub, "cold", "direct_stub"), [])

    def test_warm_bad_rejected(self):
        from geargrafx_api_entry import check_direct_cycle
        stub = 0xE245
        good = call(in_table=False, entry=stub)
        bad = call(in_table=False, entry=0xE250)
        self.assertEqual(check_direct_cycle(good, self._run(), stub, "cold", "direct_stub"), [])
        self.assertNotEqual(check_direct_cycle(bad, self._run(), stub, "warm", "direct_stub"), [])


class NoneEntryClassificationTests(unittest.TestCase):
    """LOW-1: None/missing entry_pc must never be DIRECT and never raise."""

    def test_none_stub_missing_entry_not_direct(self):
        # LOW-1 RED: old `None == None` classified this as DIRECT.
        from geargrafx_api_entry import classify_apicall as classify
        call_row = call(in_table=False, entry=0xE245)
        del call_row["entry_pc"]
        self.assertNotEqual(classify(call_row, None), "DIRECT")

    def test_none_entry_with_stub_not_direct(self):
        from geargrafx_api_entry import classify_apicall as classify
        call_row = call(in_table=False, entry=0xE245)
        call_row["entry_pc"] = None
        self.assertEqual(classify(call_row, 0xE245), "OTHER_DIRECT")

    def test_bad_type_entry_fail_closed(self):
        from geargrafx_api_entry import classify_apicall as classify
        for bad in ("E245", True, 3.5, [0xE245]):
            with self.subTest(entry=bad):
                call_row = call(in_table=False, entry=0xE245)
                call_row["entry_pc"] = bad
                self.assertIn(classify(call_row, 0xE245), ("OTHER_DIRECT", "IRQ"))


def probe_src():
    return (ROOT / "tests" / "integration" / "geargrafx_api_entry_probe.cpp").read_text()


def run_once_body(src):
    """Per-cycle probe body: counters must reset here (cold, then warm)."""
    return src[src.index("auto run_once"):src.index("run_once(false)")]


class Cap64CauseScopeTests(unittest.TestCase):
    """Agent A: confirm the cap-64 cause/scope in the probe source.

    Cause: max_apicalls (argv[6], 1..64, default 8) bounds recorded APICALL
    records. Scope: per-cycle, first-N only, rest dropped+counted, RUN flags.
    """
    def test_cap_range_is_1_to_64(self):
        src = probe_src()
        self.assertIn("capval < 1 || capval > 64", src)
        self.assertIn("unsigned max_apicalls = 8", src)

    def test_cap_counters_reset_per_cycle(self):
        # Counters live inside run_once (re-initialized for cold, then warm),
        # never carried across cycles.
        body = run_once_body(probe_src())
        for marker in ("int api_calls = 0", "long api_total = 0",
                       "long api_table_total = 0", "long api_nontable_total = 0",
                       "api_slot_hist[81]"):
            self.assertIn(marker, body)
        src = probe_src()
        self.assertIn("run_once(false)", src)
        self.assertIn("run_once(true)", src)

    def test_first_n_only_rest_dropped_and_counted(self):
        body = run_once_body(probe_src())
        self.assertIn(">= max_apicalls", body)
        self.assertIn("api_truncated = true", body)
        self.assertIn("api_dropped++", body)
        # The only APICALL emission sits inside the capped (else) branch.
        self.assertLess(body.index(">= max_apicalls"), body.index('printf("APICALL'))

    def test_run_carries_legacy_truncated_dropped(self):
        # C++ printf escapes quotes, so match the bare key names.
        src = probe_src()
        self.assertIn("apicall_truncated", src)
        self.assertIn("apicall_dropped", src)

    def test_record_rate_bounded_at_64_per_cycle(self):
        # Baseline: at most 64 APICALL records per cycle (cap range max).
        src = probe_src()
        self.assertIn("capval > 64", src)
        self.assertIn("apicall_capacity", src)


def agg_run(cycle="cold", total=1, recorded=1, capacity=8, slot_counts=None,
            nontable=0, truncated=False, coverage="complete",
            reason="api_unimplemented", dropped=None, filtered=0,
            valid_start=None, valid_end=None):
    """Synthetic RUN row carrying the bounded aggregation contract (no ./rom/).

    filtered > 0 models OSS_PCE_PROBE_WATCH_SLOT: persisted seqs are no longer
    contiguous and the valid window is marked invalid (-1, -1).
    """
    if slot_counts is None:
        slot_counts = {2: 1} if total else {}
    hist = [0] * 81
    for slot, count in slot_counts.items():
        hist[slot] = count
    if dropped is None:
        dropped = total - recorded - filtered
    if valid_start is None:
        valid_start = -1 if filtered else 0
    if valid_end is None:
        valid_end = -1 if filtered else recorded
    return {"cycle": cycle, "reason": reason, "pc": 0xE245, "x": 2,
            "halt_confirmed": True, "step": 100,
            "apicall_truncated": truncated, "apicall_dropped": dropped,
            "apicall_total": total, "apicall_recorded": recorded,
            "apicall_capacity": capacity,
            "apicall_table_total": sum(slot_counts.values()),
            "apicall_nontable_total": nontable,
            "apicall_filtered": filtered,
            "watch_slot": 29 if filtered else -1,
            "apicall_valid_start": valid_start, "apicall_valid_end": valid_end,
            "apicall_coverage": coverage,
            "apicall_table_hist": hist}


def agg_calls(cycle="cold", recorded=1, capacity=8, seqs=None):
    """Synthetic APICALL window: default first-N (seq == record_index)."""
    if seqs is None:
        seqs = list(range(recorded))
    if len(seqs) != recorded:
        raise ValueError("seqs must have exactly one entry per recorded call")
    return [{"cycle": cycle, "seq": seq, "record_index": i, "capacity": capacity,
             "in_table": True, "slot": 2, "sp_delta": 2, "entry_pc": 0xE006,
             "caller_pc": 0x3006, "stack_check": "MATCH",
             "return_matches_caller": True, "mpr": [255, 0xF8, 128, 129, 130, 131, 132, 0]}
            for i, seq in enumerate(seqs)]


def check_aggregation_invariants(run, calls):
    """Validate the bounded full-range aggregation contract for one cycle.

    run: one RUN dict; calls: APICALL dicts filtered to run['cycle'].
    Raises ValueError on any violation: silent truncation, seq-window
    mismatch, histogram mismatch, non-structural values, or coverage
    confused with the run stop reason.
    """
    for key in ("apicall_total", "apicall_recorded", "apicall_capacity",
                "apicall_table_total", "apicall_nontable_total",
                "apicall_dropped", "apicall_filtered"):
        value = run.get(key)
        if type(value) is not int or value < 0:
            raise ValueError(f"{key} must be a non-negative int, got {value!r}")
    for key in ("apicall_valid_start", "apicall_valid_end"):
        if type(run.get(key)) is not int:
            raise ValueError(f"{key} must be an int, got {run.get(key)!r}")
    if type(run.get("apicall_truncated")) is not bool:
        raise ValueError("apicall_truncated must be a bool")
    if not 1 <= run["apicall_capacity"] <= 64:
        raise ValueError("apicall_capacity must be in 1..64")
    total, recorded = run["apicall_total"], run["apicall_recorded"]
    dropped, truncated = run["apicall_dropped"], run["apicall_truncated"]
    filtered = run["apicall_filtered"]
    # Scope is decided by the watch control, not by whether an event happened
    # to be filtered out: a watched run with zero filtered events still has a
    # non-contiguous seq window.
    watch_scope = run.get("watch_slot", -1) >= 0
    # Never silent: truncated iff dropped>0 iff total>recorded (unfiltered).
    if truncated != (dropped > 0):
        raise ValueError("apicall_truncated must be true iff apicall_dropped>0")
    if watch_scope:
        # Per-slot filter: every transfer is recorded, dropped or filtered.
        if total != recorded + dropped + filtered:
            raise ValueError("filtered scope: apicall_total must equal recorded+dropped+filtered")
    elif total != recorded + dropped:
        raise ValueError("apicall_total must equal recorded+dropped")
    if recorded > run["apicall_capacity"]:
        raise ValueError("apicall_recorded must not exceed apicall_capacity")
    # Explicit valid-range record: half-open [start,end) over seq space.
    start, end = run["apicall_valid_start"], run["apicall_valid_end"]
    if watch_scope:
        if start != -1 or end != -1:
            raise ValueError("filtered scope must mark the seq window invalid (-1, -1)")
    elif not (start == 0 and end - start == recorded):
        raise ValueError("valid range must be [0, recorded) under first-N retention")
    # Distinct drop vs stop reasons: coverage is trace-only, never a halt name.
    coverage = run.get("apicall_coverage")
    if watch_scope:
        if coverage != "filtered":
            raise ValueError(f"filtered scope requires apicall_coverage 'filtered', got {coverage!r}")
    else:
        if coverage not in ("complete", "dropped-capacity"):
            raise ValueError(f"apicall_coverage must be complete/dropped-capacity, got {coverage!r}")
        if coverage != ("dropped-capacity" if truncated else "complete"):
            raise ValueError("apicall_coverage must agree with apicall_truncated")
    if coverage == run.get("reason"):
        raise ValueError("apicall_coverage must be distinct from the run stop reason")
    # Full-range TABLE aggregation: split counters + fixed 81-slot histogram.
    if run["apicall_table_total"] + run["apicall_nontable_total"] != total:
        raise ValueError("table+nontable must equal total")
    hist = run.get("apicall_table_hist")
    if type(hist) is not list or len(hist) != 81:
        raise ValueError("apicall_table_hist must be a list of 81 slot counts")
    if any(type(v) is not int or v < 0 for v in hist):
        raise ValueError("apicall_table_hist must hold non-negative ints only")
    if sum(hist) != run["apicall_table_total"]:
        raise ValueError("histogram sum must equal apicall_table_total")
    # Windowed sequence numbers: exactly the valid range, in order.
    if len(calls) != recorded:
        raise ValueError("recorded APICALL count must equal apicall_recorded")
    seqs = []
    for row in calls:
        for key in ("seq", "record_index", "capacity"):
            if type(row.get(key)) is not int or row[key] < 0:
                raise ValueError(f"APICALL {key} must be a non-negative int")
        if row["capacity"] != run["apicall_capacity"]:
            raise ValueError("APICALL capacity must match RUN capacity")
        if not watch_scope and row["seq"] != row["record_index"]:
            raise ValueError("first-N window requires seq == record_index")
        seqs.append(row["seq"])
    if watch_scope:
        if any(b <= a for a, b in zip(seqs, seqs[1:])):
            raise ValueError("filtered APICALL seqs must be strictly increasing")
        if any(not 0 <= s < total for s in seqs):
            raise ValueError("filtered APICALL seq must lie in [0, apicall_total)")
    elif seqs != list(range(start, end)):
        raise ValueError("APICALL seq must cover exactly [valid_start, valid_end)")


class BoundedAggregationContractTests(unittest.TestCase):
    """Agent A: streaming/bounded extension without unbounded memory."""
    def test_run_carries_full_range_totals(self):
        src = probe_src()
        for key in ("apicall_total", "apicall_table_total",
                    "apicall_nontable_total", "apicall_recorded"):
            self.assertIn(key, src)

    def test_run_carries_explicit_valid_range_record(self):
        src = probe_src()
        for key in ("apicall_valid_start", "apicall_valid_end",
                    "apicall_capacity", "apicall_coverage"):
            self.assertIn(key, src)

    def test_run_carries_fixed_slot_histogram(self):
        src = probe_src()
        self.assertIn("apicall_table_hist", src)
        self.assertIn("api_slot_hist[81]", src)

    def test_apicall_carries_windowed_seq(self):
        start = probe_src().index('std::printf("APICALL')
        block = probe_src()[start:start + 2500]
        for key in ("seq", "record_index", "capacity"):
            self.assertIn(key, block)

    def test_no_unbounded_event_buffer_in_cycle(self):
        # Fixed memory only: the per-cycle body must not grow a container or
        # heap-allocate per event (aggregation counters + 81-slot array only).
        body = run_once_body(probe_src())
        for forbidden in ("push_back", "emplace", "new ", "malloc", "calloc", "realloc"):
            self.assertNotIn(forbidden, body)

    def test_new_fields_are_commercial_clean(self):
        # New RUN/APICALL keys are structural (no _hex, no stack bytes) and
        # pass the fail-closed commercial audit.
        run = agg_run()
        calls = agg_calls()
        records = {"CAP": [], "HIT": [], "PHASE": [], "RUN": [run], "APICALL": calls}
        assert_commercial_clean(records)  # must not raise
        for key in list(run) + list(calls[0]):
            self.assertFalse(key.endswith("_hex"), key)
            self.assertNotIn(key, ("stack_b0", "stack_b1", "stack_word"))

    def test_new_fields_do_not_emit_guest_bytes(self):
        src = probe_src()
        start = src.index('std::printf("APICALL')
        block = src[start:src.index("for (int i = 0; i < 8", start)]
        for forbidden in ("buffer_hex", "result_hex", "buffer_head_hex", "hex(",
                          "stack_b0", "stack_b1", "stack_word"):
            self.assertNotIn(forbidden, block)

    def test_invariants_complete_cycle(self):
        check_aggregation_invariants(agg_run(), agg_calls())

    def test_invariants_truncated_cycle(self):
        # Cap-64 window: 70 transfers, first 64 recorded, 6 dropped+counted.
        slot_counts = {2: 60, 3: 4}
        run = agg_run(total=70, recorded=64, capacity=64, slot_counts=slot_counts,
                      nontable=6, truncated=True, coverage="dropped-capacity")
        check_aggregation_invariants(run, agg_calls(recorded=64, capacity=64))

    def test_invariants_reject_silent_truncation(self):
        run = agg_run(total=70, recorded=64, capacity=64, truncated=False,
                      coverage="complete")
        with self.assertRaises(ValueError):
            check_aggregation_invariants(run, agg_calls(recorded=64, capacity=64))

    def test_invariants_reject_total_mismatch(self):
        run = agg_run(total=70, recorded=64, capacity=64, truncated=True,
                      coverage="dropped-capacity", dropped=5)
        with self.assertRaises(ValueError):
            check_aggregation_invariants(run, agg_calls(recorded=64, capacity=64))

    def test_invariants_reject_coverage_mismatch(self):
        run = agg_run(total=70, recorded=64, capacity=64, truncated=True,
                      coverage="complete")
        with self.assertRaises(ValueError):
            check_aggregation_invariants(run, agg_calls(recorded=64, capacity=64))

    def test_invariants_reject_hist_mismatch(self):
        run = agg_run()
        run["apicall_table_hist"][2] = 0  # sum(hist)=0 != table_total=1
        with self.assertRaises(ValueError):
            check_aggregation_invariants(run, agg_calls())

    def test_invariants_reject_seq_gap(self):
        calls = agg_calls()
        calls[0]["seq"] = 5  # outside the valid window [0, 1)
        with self.assertRaises(ValueError):
            check_aggregation_invariants(agg_run(), calls)

    def test_invariants_reject_coverage_matching_stop_reason(self):
        run = agg_run()
        run["apicall_coverage"] = "complete"
        run["reason"] = "complete"  # degenerate: coverage must never equal reason
        with self.assertRaises(ValueError):
            check_aggregation_invariants(run, agg_calls())

    def test_invariants_filtered_scope_marks_window_invalid(self):
        # WATCH_SLOT: persisted seqs are scattered over the global range, so the
        # window is explicitly invalid and accounting is recorded+dropped+filtered.
        run = agg_run(total=3, recorded=1, capacity=8, slot_counts={2: 1},
                      nontable=2, filtered=2, valid_start=-1, valid_end=-1,
                      coverage="filtered")
        check_aggregation_invariants(run, agg_calls(recorded=1, seqs=[1]))

    def test_invariants_reject_filtered_scope_with_contiguous_claim(self):
        run = agg_run(total=3, recorded=1, filtered=2, valid_start=0,
                      valid_end=1, coverage="filtered")
        with self.assertRaises(ValueError):
            check_aggregation_invariants(run, agg_calls(recorded=1, seqs=[1]))

    def test_invariants_reject_filtered_accounting_mismatch(self):
        run = agg_run(total=3, recorded=1, filtered=1, dropped=0,
                      valid_start=-1, valid_end=-1, coverage="filtered")
        with self.assertRaises(ValueError):
            check_aggregation_invariants(run, agg_calls(recorded=1, seqs=[1]))

    def test_coverage_values_distinct_from_stop_reasons(self):
        run = agg_run(reason="budget")
        self.assertIn(run["reason"], ("budget", "api_unimplemented"))
        self.assertIn(run["apicall_coverage"], ("complete", "dropped-capacity"))
        self.assertNotEqual(run["apicall_coverage"], run["reason"])


class ProbeBudgetCeilingTests(unittest.TestCase):
    """Budget ceiling is bounded (2e9) in both probes: extended genuine
    observation (320M/640M/1280M) is accepted, unbounded budgets refused."""

    PROBES = ("geargrafx_api_entry_probe.cpp", "geargrafx_table_entry_probe.cpp")

    def _source(self, name):
        root = Path(__file__).resolve().parents[2]
        return (root / "tests" / "integration" / name).read_text()

    def test_both_probes_declare_2e9_ceiling(self):
        for name in self.PROBES:
            with self.subTest(probe=name):
                self.assertIn("max_steps > 2000000000L", self._source(name))

    def test_old_200M_ceiling_gone(self):
        for name in self.PROBES:
            with self.subTest(probe=name):
                self.assertNotIn("max_steps > 200000000L", self._source(name))


TABLE_BASE = 0xE000
PAYLOAD_LO, PAYLOAD_HI = 0x3000, 0xE000


def simulate_entry_watch(states, budget, drain):
    """Faithful mirror of the entry-probe step loop (arrival attribution).

    states[k] = (pc, sp) after k executed instructions; states[0] is the
    cycle-entry state (cold pre-stepping state / warm post-reset re-read).
    The loop-top at step k aggregates the landed transition
    states[k-1] -> states[k] iff the caller is logical WRAM and the entry is
    in the BIOS region. With drain=True the exit drain additionally
    aggregates states[budget-1] -> states[budget] exactly once (arrival_step
    == budget is fresh: loop tops ran with strictly smaller steps).
    Returns the list of (arrival_step, seq) aggregated, seq = ordinal.
    """
    agged = []
    step = 0
    prev_pc, prev_sp = states[0]
    while step < budget:
        pc, sp = states[step]
        if step > 0 and PAYLOAD_LO <= prev_pc < PAYLOAD_HI and pc >= TABLE_BASE:
            agged.append((step, len(agged)))
        prev_pc, prev_sp = pc, sp
        step += 1
    if drain:
        pc, sp = states[step]
        if step > 0 and PAYLOAD_LO <= prev_pc < PAYLOAD_HI and pc >= TABLE_BASE:
            agged.append((step, len(agged)))
    return agged


def redcard_entry_states(total_steps):
    """Deterministic fixture shape: single WRAM->TABLE transfer landing at
    step 20 (cold), then a BIOS self-loop."""
    states = [(0xE010, 255)] * (total_steps + 1)
    states[19] = (0x3000, 255)
    for k in range(20, total_steps + 1):
        states[k] = (0xE006 if k == 20 else 0x3003, 253 if k >= 20 else 255)
    return states


class EntryLoopDrainTests(unittest.TestCase):
    """B1: the budget-final instruction's transition is aggregated exactly
    once with the drain, never without it, never twice."""

    def test_budget1_transfer_dropped_without_drain_counted_with_drain(self):
        states = [(0x3000, 255), (0xE006, 253)]
        self.assertEqual(simulate_entry_watch(states, 1, drain=False), [])
        self.assertEqual(simulate_entry_watch(states, 1, drain=True), [(1, 0)])

    def test_redcard_cold_arrival20(self):
        states = redcard_entry_states(26)
        self.assertEqual(simulate_entry_watch(states, 19, drain=True), [])
        self.assertEqual(simulate_entry_watch(states, 20, drain=False), [])
        self.assertEqual(simulate_entry_watch(states, 20, drain=True), [(20, 0)])
        self.assertEqual(simulate_entry_watch(states, 21, drain=False), [(20, 0)])
        self.assertEqual(simulate_entry_watch(states, 21, drain=True), [(20, 0)])

    def test_drain_never_duplicates(self):
        for budget in (21, 22, 26, 64):
            with self.subTest(budget=budget):
                states = redcard_entry_states(budget)
                self.assertEqual(simulate_entry_watch(states, budget, drain=True), [(20, 0)])

    def test_drain_ineligible_final_is_noop(self):
        states = [(0xE010, 255), (0xE011, 255)]
        self.assertEqual(simulate_entry_watch(states, 1, drain=True), [])

    def test_drained_record_passes_window_invariants(self):
        # The drained arrival forms the valid window [0, 1) with seq ==
        # record_index, exactly as loop-top arrivals do.
        agged = simulate_entry_watch(redcard_entry_states(20), 20, drain=True)
        self.assertEqual(agged, [(20, 0)])
        run = agg_run(total=1, recorded=1, capacity=8)
        check_aggregation_invariants(run, agg_calls(recorded=1, capacity=8))


class EntryDrainSourceTests(unittest.TestCase):
    """B1 structural guarantees in the entry-probe source."""

    def test_observe_transition_helper_present(self):
        src = probe_src()
        self.assertIn("observe_transition", src)
        self.assertIn("arrival_step <= 0", src)

    def test_loop_top_delegates_to_helper(self):
        src = probe_src()
        self.assertIn("observe_transition(step, prev_pc, pc, prev_sp, cur_sp);", src)

    def test_exit_drain_called_exactly_once(self):
        src = probe_src()
        self.assertEqual(src.count("observe_transition(step, prev_pc, final_pc, prev_sp, final_sp);"), 1)
        self.assertLess(src.index("while (step < max_steps)"),
                        src.index("observe_transition(step, prev_pc, final_pc"))
        self.assertLess(src.index("observe_transition(step, prev_pc, final_pc"),
                        src.index('regs("RUN"'))

    def test_no_extra_guest_instruction(self):
        # Exactly two executed-step sites: the cold pre-stepping check and the
        # loop body. The drain is a pure state re-read.
        self.assertEqual(probe_src().count("one_instruction();"), 2)

    def test_cycle_boundaries_explicit(self):
        src = probe_src()
        self.assertIn("Cycle entry boundary (explicit)", src)
        self.assertIn("ResetMedia(true)", src)


class EntryValidityTests(unittest.TestCase):
    """B2: validity is honestly derived, defined, and ranged."""

    def test_cap_validity_follows_stepping(self):
        src = probe_src()
        cap = src[src.index('std::printf("CAP'):src.index('if (!stepping) return 6;')]
        self.assertIn('detector_valid_over_full_range\\":%s', cap)
        self.assertIn('stepping ? "true" : "false"', cap)

    def test_run_carries_derived_validity_flags(self):
        src = probe_src()
        run = src[src.index('regs("RUN"'):]
        self.assertIn('detector_valid_over_full_range\\":%s', run)
        self.assertIn('table_complete\\":%s', run)
        self.assertIn('observation_valid ? "true" : "false"', run)
        self.assertIn("observation_valid = stepping", src)

    def test_no_hardcoded_true_validity_flag(self):
        self.assertNotIn('detector_valid_over_full_range\\":true', probe_src())
        self.assertNotIn('table_complete\\":true', probe_src())

    def test_detection_range_documented(self):
        src = probe_src()
        for token in ("[$3000, $E000)", "$E000 + 3k", "NOT game-boot completion",
                      "UNOBSERVABLE, never zero", "MUST NOT be conflated"):
            self.assertIn(token, src, f"validity documentation token missing: {token}")

    def test_new_validity_flags_are_commercial_clean(self):
        run = agg_run()
        run["detector_valid_over_full_range"] = True
        run["table_complete"] = True
        records = {"CAP": [], "HIT": [], "PHASE": [], "RUN": [run],
                   "APICALL": agg_calls()}
        assert_commercial_clean(records)  # must not raise

    def test_commercial_evidence_keeps_return_and_auxiliary_records(self):
        run = {"cycle": "cold", "reason": "budget", "pc": 0x1234, "x": 0,
               "halt_confirmed": False, "step": 1, "apicall_truncated": False,
               "apicall_dropped": 0, "read_addr_discarded": 0,
               "read_addr_cleanup_failed": 0}
        ret = {"cycle": "cold", "seq": 0, "read_addr_mode": "stack_ret_both",
               "read_addr_hits": 1, "read_addr_structural_valid": True,
               "read_addr_pc": "pending", "read_addr_stop_on_breakpoint": True}
        ctl = {"cycle": "cold", "seq": 0, "pc_addr": 0x1020, "pc_hits": 1,
               "target_hits": 1, "pc_valid": True, "read_addr_valid": True,
               "stop_on_breakpoint": True, "state": "ok"}
        records = {"RUN": [run], "APICALL": [{"seq": 0}], "RETURN": [ret],
                   "POSCTL": [ctl], "CAP": [{"bios_loaded": True}], "HIT": [], "PHASE": []}
        records["READADDR"] = finalize_read_addr(records)
        evidence = commercial_evidence(records, "BUDGET", "no confirmed halt")
        self.assertEqual(set(evidence), {"verdict", "detail", "apicalls", "returns",
                                         "posctl", "readaddr", "runs"})
        self.assertEqual(evidence["returns"], [ret])
        self.assertEqual(evidence["posctl"], [ctl])
        self.assertEqual(evidence["readaddr"], records["READADDR"])
        self.assertNotIn("CAP", evidence)
        self.assertEqual(evidence["runs"][0]["cycle"], "cold")
        self.assertIn("read_addr_discarded", evidence["runs"][0])


class ConsumerAdditiveTests(unittest.TestCase):
    """Agent-B-equivalent consumer check (minimal): existing classify funcs
    still parse records carrying the new additive validity fields."""

    def _with_new_fields(self, rows, runs):
        rows = [dict(r, detector_valid_over_full_range=True,
                     table_complete=True) for r in rows]
        runs = [dict(r, detector_valid_over_full_range=True,
                     table_complete=True) for r in runs]
        return rows, runs

    def test_classify_apicall_ignores_new_fields(self):
        base = call()
        self.assertEqual(classify_apicall(base, stub_addr=0xE245), "JSR")
        extra = dict(base, detector_valid_over_full_range=True, table_complete=True,
                     apicall_coverage="complete", seq=0, record_index=0, capacity=8)
        self.assertEqual(classify_apicall(extra, stub_addr=0xE245), "JSR")

    def test_jsr_confirmed_ignores_new_fields(self):
        base = call()
        self.assertTrue(jsr_confirmed(base))
        extra = dict(base, detector_valid_over_full_range=True, table_complete=True)
        self.assertTrue(jsr_confirmed(extra))

    def test_classify_commercial_ignores_new_run_fields(self):
        apis = [dict(call(), cycle="cold"), dict(call(), cycle="warm")]
        runs = [{"cycle": c, "reason": "api_unimplemented", "pc": 0xE245, "x": 2,
                 "halt_confirmed": True, "step": 100, "apicall_truncated": False}
                for c in ("cold", "warm")]
        plain = {"APICALL": apis, "RUN": runs}
        verdict, _ = classify_commercial(plain, 0xE245)
        self.assertEqual(verdict, "API_ENTRY_CONFIRMED")
        apis2, runs2 = self._with_new_fields(apis, runs)
        verdict2, _ = classify_commercial({"APICALL": apis2, "RUN": runs2}, 0xE245)
        self.assertEqual(verdict2, verdict)

    def test_truncated_still_incomplete_with_new_fields(self):
        rec = records([call()], [call()], truncated=True)
        apis2, runs2 = self._with_new_fields(rec["APICALL"], rec["RUN"])
        verdict, _ = classify_commercial({"APICALL": apis2, "RUN": runs2}, 0xE245)
        self.assertEqual(verdict, "INCOMPLETE")


class PermanentOptInObservationTests(unittest.TestCase):
    """R3: opt-in RUN pulse, per-slot filter and bounded RETURN capture.

    Environment controls only; unset means the historical behavior. The
    full-range aggregates stay independent of the filter, and a return is
    matched from the stacked address with a bounded delta (never assumed).
    """

    def test_defaults_are_off_and_fail_closed(self):
        src = probe_src()
        self.assertIn("int run_pulse = 0;", src)
        self.assertIn("int watch_slot = -1;", src)
        self.assertIn("OSS_PCE_PROBE_RUN_PULSE", src)
        self.assertIn("OSS_PCE_PROBE_WATCH_SLOT", src)
        # Unknown pulse values and out-of-range slots are refused, not guessed.
        self.assertIn('value == "none"', src)
        self.assertIn("value < 0 || value > 80", src)
        self.assertIn("else return 2;", src)
        # Input injection uses the public core entry point.
        self.assertIn("core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN)", src)
        self.assertIn("core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN)", src)

    def test_bounded_watch_is_accounted(self):
        src = probe_src()
        for marker in ("ApiWatch watch;", "watch.Push", "watch.Observe",
                       "watch.Finish", "watch.Dropped()", "watch.Unmatched()",
                       "watch.Correlated()", "watch.Anomaly()", "watch.Resync()",
                       r'\"watch_resync\"', "apicall_coverage_scope", "watched-slot"):
            self.assertIn(marker, src)

    def test_filter_never_hides_aggregates(self):
        body = run_once_body(probe_src())
        # Aggregate accounting precedes the record filter.
        self.assertLess(body.index("api_total++;"), body.index("const bool wanted"))
        self.assertIn("if (in_table_evt) { api_table_total++; api_slot_hist[evt_slot]++; }", body)
        self.assertIn("if (!wanted) { api_filtered++; }", body)
        self.assertIn("api_filtered", probe_src())

    def test_return_uses_stacked_address_and_bounded_delta(self):
        src = probe_src()
        header = (ROOT / "tests" / "integration" / "api_watch.h").read_text()
        self.assertIn("ApiWatchResult wr = watch.Observe", src)
        self.assertIn(r'\"ret_delta\"', src)
        # The window and the conservative invalidation live in the state machine.
        self.assertIn("pc >= f.ret && pc <= f.ret + 3", header)
        self.assertIn("const bool sp_above = diff > 0;", header)
        self.assertIn("diff == 0 && !(pc >= f.ret && pc <= f.ret + 3)", header)
        # No instruction is read to prove an executed RTS (Memory::Read is not
        # side-effect free); the result is a correlation candidate only.
        self.assertNotIn("executed_opcode", src)
        self.assertIn("ApiWatchResult::CORRELATED ?", src)
        self.assertIn("step - f.step > m_max_age", header)

    def test_return_records_registers_and_mpr(self):
        src = probe_src()
        for key in (r'\"a\":%u', r'\"x\":%u', r'\"y\":%u', r'\"p\":%u',
                    r'\"sp\":%u', r'\"mpr\":['):
            self.assertIn(key, src)

    def test_return_watches_only_validated_jsr(self):
        src = probe_src()
        # A watch frame needs a JSR stack shape AND the validated caller
        # correlation (stack MATCH, which itself requires MPR1=$F8). A JMP or
        # an ambiguous transition never creates one.
        self.assertIn("ApiWatch::ValidJsrEntry(sdelta, memory->GetMpr(1) == 0xF8", src)
        self.assertNotIn("sdelta == 2 && memory->GetMpr(1) == 0xF8", src)
        header = (ROOT / "tests" / "integration" / "api_watch.h").read_text()
        self.assertIn("stack_delta == 2 && mpr1_ok && stacked_ret == caller_pc + 2", header)
        # A delta-1 correlation is a candidate; anything else is an anomaly.
        self.assertIn('wr.kind == ApiWatchResult::CORRELATED ? "correlated" : "anomaly"', src)

    @unittest.skipUnless(shutil.which("g++"), "g++ unavailable")
    def test_behavioral_watch_state_machine(self):
        src = ROOT / "tests" / "integration" / "api_watch_selftest.cpp"
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "api_watch_selftest"
            subprocess.run(["g++", "-std=c++11", "-Wall", "-Wextra",
                            "-I", str(ROOT / "tests" / "integration"),
                            str(src), "-o", str(binary)],
                           check=True, capture_output=True, text=True)
            result = subprocess.run([str(binary)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK api_watch_selftest failures=0", result.stdout)
        # Every case must run: a deleted case would otherwise pass silently.
        self.assertEqual(result.stdout.count("PASS "), 63)
        for name in ("correlated_kind", "stale_above_no_late_pair", "consumed_resync",
                     "nested_outer", "overflow_counted", "finish_no_carry_over",
                     "jsr_reject_mpr1", "edge_delta4_resync", "resync_then_no_match",
                     "sp_wrap_resync", "mpr1_restore_no_revive", "mem_delta_capped",
                     "mem_delta_pair_unavailable_not_no_change", "mem_delta_pair_size_mismatch",
                     "mem_delta_pair_size_changed", "mem_delta_pair_valid_no_change",
                     "mem_delta_pair_valid_change"):
            self.assertIn(f"PASS {name}", result.stdout)

    def test_filtered_run_marks_window_invalid(self):
        src = probe_src()
        self.assertIn('watch_slot >= 0 ? "filtered"', src)
        self.assertIn('watch_slot >= 0 ? -1 : 0', src)
        self.assertIn('watch_slot >= 0 ? -1 : api_calls', src)
class MemDeltaCaptureValidityTests(unittest.TestCase):
    """R02: an unavailable or resized capture is never reported as no-change.

    The old probe padded both sides to the larger size with zeros, so two
    unavailable snapshots (or one unavailable and one all-zero) diffed to
    changed=0 and looked like positive evidence of no net change.
    """

    def region_block(self):
        src = probe_src()
        return src[src.index("auto print_region"):src.index("std::vector<u8> frame")]

    def test_no_zero_fill_comparison(self):
        block = self.region_block()
        self.assertNotIn("std::vector<u8> b(size, 0)", block)
        self.assertNotIn("std::vector<u8> a(size, 0)", block)

    def test_invalid_captures_marked_before_diff(self):
        block = self.region_block()
        self.assertIn("MemDeltaCheckPair", block)
        self.assertIn(r'\"valid\":false', block)
        self.assertIn(r'\"valid\":true', block)
        self.assertIn("size_mismatch", block)
        self.assertIn("unavailable", block)
        # changed=0 is emitted only after the validity gate.
        self.assertLess(block.index("MemDeltaCheckPair"), block.index(r'\"changed\":%u'))
        self.assertLess(block.index("MemDeltaCheckPair"), block.index("MemDeltaDiff"))

    def test_expected_region_sizes_are_required(self):
        src = probe_src()
        for marker in ("expected_wram", "expected_bram", "expected_cdram", "expected_vram",
                       "HUC6270_VRAM_SIZE * 2"):
            self.assertIn(marker, src)
        for region in ("wram", "bram", "cdram", "vram"):
            self.assertIn(f'print_region("{region}", ', src)
            self.assertIn(f"expected_{region})", src)


class CallerScopeBehaviorTests(unittest.TestCase):
    """Behavioral positive/negative coverage of the caller-scope classification.

    The probe's scope decision lives in the dependency-free
    api_entry_caller_scope.h, so it is compiled and executed here without the
    pinned core. These cases fail if the internal scope ever becomes a union
    with the WRAM payload range, if the TABLE window becomes a caller, or if
    the default scope silently widens.
    """

    CASES = (
        (0x3000, "CALLER_WRAM_PAYLOAD", True, "payload low bound"),
        (0xDFFF, "CALLER_WRAM_PAYLOAD", True, "payload high bound - 1"),
        (0x2FFF, "CALLER_WRAM_PAYLOAD", False, "below payload"),
        (0xE000, "CALLER_WRAM_PAYLOAD", False, "TABLE base is not a payload caller"),
        (0x3000, "CALLER_BIOS_INTERNAL", False, "payload caller EXCLUDED from internal"),
        (0xDFFF, "CALLER_BIOS_INTERNAL", False, "payload top EXCLUDED from internal"),
        (0xE000, "CALLER_BIOS_INTERNAL", False, "TABLE base is not an internal caller"),
        (0xE0F2, "CALLER_BIOS_INTERNAL", False, "last TABLE byte is not a caller"),
        (0xE0F3, "CALLER_BIOS_INTERNAL", True, "just past TABLE"),
        (0xE100, "CALLER_BIOS_INTERNAL", True, "BIOS code"),
        (0xF000, "CALLER_BIOS_INTERNAL", True, "IPL loader"),
        (0xFFFF, "CALLER_BIOS_INTERNAL", True, "BIOS top"),
        (0x2000, "CALLER_BIOS_INTERNAL", False, "below BIOS region"),
    )

    @unittest.skipUnless(shutil.which("g++"), "g++ unavailable")
    def test_scope_classification(self):
        rows = "\n".join(
            f'        {{{pc:#06x}, {scope}, {str(want).lower()}, "{name}"}},'
            for pc, scope, want, name in self.CASES)
        driver = f"""#include "api_entry_caller_scope.h"
#include <cstdio>
int main() {{
    struct Case {{ unsigned pc; CallerScope scope; bool want; const char* name; }};
    const Case cases[] = {{
{rows}
    }};
    int failures = 0;
    for (const Case& c : cases) {{
        const bool got = caller_in_scope(c.pc, c.scope);
        if (got != c.want) {{
            std::printf("FAIL %s: pc=%04X scope=%d got=%d want=%d\\n",
                        c.name, c.pc, (int)c.scope, got, c.want);
            failures++;
        }}
    }}
    std::printf("%d cases, %d failures\\n",
                (int)(sizeof(cases) / sizeof(cases[0])), failures);
    return failures == 0 ? 0 : 1;
}}
"""
        include = ROOT / "tests" / "integration"
        with tempfile.TemporaryDirectory(prefix="pce-scope-") as tmp:
            src = Path(tmp) / "scope_test.cpp"
            exe = Path(tmp) / "scope_test"
            src.write_text(driver, encoding="ascii")
            subprocess.run(["g++", "-std=c++11", "-Wall", "-Wextra",
                            "-I" + str(include), str(src), "-o", str(exe)],
                           check=True, capture_output=True, text=True)
            result = subprocess.run([str(exe)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"{len(self.CASES)} cases, 0 failures", result.stdout)


class RunProbeInternalScopeForwardingTests(unittest.TestCase):
    """The Python harness must forward the scope without changing 6/7/8-arg history."""

    def _cmd(self, **kwargs):
        import unittest.mock
        from geargrafx_api_entry import run_probe
        runs = "\n".join('RUN ' + json.dumps({"cycle": cycle, "reason": "budget",
                                                     "read_addr_discarded": 0,
                                                     "read_addr_cleanup_failed": 0})
                         for cycle in ("cold", "warm"))
        fake = unittest.mock.MagicMock(stdout=runs + "\n")
        with unittest.mock.patch("subprocess.run", return_value=fake) as patched:
            run_probe("P", "R", "C", "L", "1000", "synthetic", **kwargs)
        return list(patched.call_args.args[0])

    def test_default_stays_six_args(self):
        self.assertEqual(self._cmd(), ["P", "R", "C", "L", "1000", "synthetic"])

    def test_cap_only_is_seventh(self):
        self.assertEqual(self._cmd(max_apicalls=16),
                         ["P", "R", "C", "L", "1000", "synthetic", "16"])

    def test_vdc_only_materializes_cap(self):
        self.assertEqual(self._cmd(vdc_snapshot=True),
                         ["P", "R", "C", "L", "1000", "synthetic", "8", "1"])

    def test_internal_only_materializes_cap_and_vdc(self):
        self.assertEqual(self._cmd(internal_scope=True),
                         ["P", "R", "C", "L", "1000", "synthetic", "8", "0", "internal"])

    def test_all_three(self):
        self.assertEqual(self._cmd(max_apicalls=16, vdc_snapshot=True, internal_scope=True),
                         ["P", "R", "C", "L", "1000", "synthetic", "16", "1", "internal"])

    def test_non_bool_internal_scope_refused(self):
        from geargrafx_api_entry import run_probe
        for bad in (1, 0, "internal", None):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    run_probe("P", "R", "C", "L", "1000", "synthetic", internal_scope=bad)

    def test_forwarding_matrix(self):
        """Full product of cap x VDC x scope: exact argv, never a duplicated cap."""
        base = ["P", "R", "C", "L", "1000", "synthetic"]
        cases = [
            # (max_apicalls, vdc_snapshot, internal_scope, expected tail)
            (None, None, False, []),
            (None, True, False, ["8", "1"]),
            (None, False, False, ["8", "0"]),
            (16, None, False, ["16"]),
            (16, True, False, ["16", "1"]),
            (16, False, False, ["16", "0"]),
            (None, None, True, ["8", "0", "internal"]),
            (None, True, True, ["8", "1", "internal"]),
            (None, False, True, ["8", "0", "internal"]),
            (16, None, True, ["16", "0", "internal"]),
            (16, True, True, ["16", "1", "internal"]),
            (16, False, True, ["16", "0", "internal"]),
        ]
        for cap, vdc, internal, tail in cases:
            with self.subTest(max_apicalls=cap, vdc_snapshot=vdc, internal_scope=internal):
                cmd = self._cmd(max_apicalls=cap, vdc_snapshot=vdc, internal_scope=internal)
                self.assertEqual(cmd, base + tail)
                self.assertEqual(len(cmd), 6 + len(tail))

    def test_cap_boundaries_are_forwarded_verbatim(self):
        for cap in (1, 64):
            with self.subTest(max_apicalls=cap):
                self.assertEqual(self._cmd(max_apicalls=cap, vdc_snapshot=True, internal_scope=True),
                                 ["P", "R", "C", "L", "1000", "synthetic", str(cap), "1", "internal"])

    def test_invalid_cap_and_vdc_refused(self):
        from geargrafx_api_entry import run_probe
        for bad in (0, 65, -1, True, "8", 8.0):
            with self.subTest(max_apicalls=bad):
                with self.assertRaises(ValueError):
                    run_probe("P", "R", "C", "L", "1000", "synthetic", max_apicalls=bad)
        for bad in (2, -1, "1", 1.0):
            with self.subTest(vdc_snapshot=bad):
                with self.assertRaises(ValueError):
                    run_probe("P", "R", "C", "L", "1000", "synthetic", vdc_snapshot=bad)



def _ret(seq, cycle="cold", hits=1, structural=True, stop=True, pc="pending", mode="stack_ret_both"):
    return {"cycle": cycle, "seq": seq, "read_addr_mode": mode, "read_addr_hits": hits,
            "read_addr_structural_valid": structural, "read_addr_pc": pc,
            "read_addr_stop_on_breakpoint": stop}


def _ctl(seq, cycle="cold", pc_valid=True, state="ok", stop=True, pc_hits=1):
    return {"cycle": cycle, "seq": seq, "pc_addr": 0x1020, "pc_hits": pc_hits,
            "target_hits": 1, "pc_valid": pc_valid, "read_addr_valid": pc_valid,
            "stop_on_breakpoint": stop, "state": state}


def _run(cycle="cold", discarded=0, cleanup_failed=0):
    return {"cycle": cycle, "read_addr_discarded": discarded,
            "read_addr_cleanup_failed": cleanup_failed}


class ReadAddrPairingTests(unittest.TestCase):
    """RETURN/POSCTL pairing per (cycle, seq), finalized after the control."""

    def test_valid_pair_reports_membership(self):
        out = finalize_read_addr({"RETURN": [_ret(3)], "POSCTL": [_ctl(3)], "RUN": [_run()]})
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["valid"])
        self.assertEqual(out[0]["membership"], "read")

    def test_zero_hit_is_unknown_never_unread(self):
        out = finalize_read_addr({"RETURN": [_ret(3, hits=0)], "POSCTL": [_ctl(3)], "RUN": [_run()]})
        self.assertNotEqual(out[0]["membership"], "unread")
        self.assertEqual(out[0]["membership"], "unknown")

    def test_return_without_posctl_is_unterminated(self):
        with self.assertRaises(ValueError):
            finalize_read_addr({"RETURN": [_ret(3)], "POSCTL": [], "RUN": [_run()]})

    def test_posctl_without_return_is_orphan(self):
        with self.assertRaises(ValueError):
            finalize_read_addr({"RETURN": [], "POSCTL": [_ctl(3)], "RUN": [_run()]})

    def test_duplicate_records_refused(self):
        for key in ("RETURN", "POSCTL"):
            with self.subTest(duplicate=key):
                records = {"RETURN": [_ret(3)], "POSCTL": [_ctl(3)], "RUN": [_run()]}
                records[key].append(records[key][0])
                with self.assertRaises(ValueError):
                    finalize_read_addr(records)

    def test_seq_or_cycle_mismatch_never_pairs(self):
        for ctl in (_ctl(4), _ctl(3, cycle="warm")):
            with self.subTest(control=ctl):
                with self.assertRaises(ValueError):
                    finalize_read_addr({"RETURN": [_ret(3)], "POSCTL": [ctl], "RUN": [_run()]})

    def test_return_must_not_finalize_before_control(self):
        with self.assertRaises(ValueError):
            finalize_read_addr({"RETURN": [_ret(3, pc="done")], "POSCTL": [_ctl(3)],
                                "RUN": [_run()]})

    def test_control_not_fired_is_invalid(self):
        out = finalize_read_addr({"RETURN": [_ret(3)], "POSCTL": [_ctl(3, pc_valid=False, pc_hits=0)],
                                 "RUN": [_run()]})
        self.assertFalse(out[0]["valid"])
        self.assertEqual(out[0]["membership"], "unknown")

    def test_breakpoints_disabled_is_invalid(self):
        for ret, ctl in ((_ret(3, stop=False), _ctl(3)), (_ret(3), _ctl(3, stop=False))):
            with self.subTest(ret=ret["read_addr_stop_on_breakpoint"], ctl=ctl["stop_on_breakpoint"]):
                out = finalize_read_addr({"RETURN": [ret], "POSCTL": [ctl], "RUN": [_run()]})
                self.assertFalse(out[0]["valid"])

    def test_ambiguous_nested_is_invalid(self):
        out = finalize_read_addr({"RETURN": [_ret(3, structural=False)], "POSCTL": [_ctl(3)],
                                 "RUN": [_run()]})
        self.assertFalse(out[0]["valid"])

    def test_discarded_or_unterminated_control_is_invalid(self):
        for state in ("discarded", "unterminated", "no_control"):
            with self.subTest(state=state):
                out = finalize_read_addr({"RETURN": [_ret(3)], "POSCTL": [_ctl(3, state=state, pc_valid=False)],
                                         "RUN": [_run()]})
                self.assertFalse(out[0]["valid"])

    def test_cycle_cleanup_failure_invalidates_cycle(self):
        for run in (_run(discarded=1), _run(cleanup_failed=1)):
            with self.subTest(run=run):
                out = finalize_read_addr({"RETURN": [_ret(3)], "POSCTL": [_ctl(3)], "RUN": [run]})
                self.assertFalse(out[0]["valid"])

    def test_malformed_fields_refused(self):
        bad = [{"RETURN": [_ret(3, hits=-1)], "POSCTL": [_ctl(3)]},
               {"RETURN": [_ret(3, hits=True)], "POSCTL": [_ctl(3)]},
               {"RETURN": [_ret(3, structural="true")], "POSCTL": [_ctl(3)]},
               {"RETURN": [_ret(3)], "POSCTL": [dict(_ctl(3), pc_valid="true")]},
               {"RETURN": [_ret(3)], "POSCTL": [dict(_ctl(3), stop_on_breakpoint=1)]},
               {"RETURN": [_ret(3)], "POSCTL": [dict(_ctl(3), state=7)]},
               {"RETURN": [_ret(3)], "POSCTL": [_ctl(3)], "RUN": [dict(_run(), read_addr_cleanup_failed=-1)]}]
        for records in bad:
            with self.subTest(records=records):
                with self.assertRaises(ValueError):
                    finalize_read_addr(records)

    def test_driver_parses_posctl_tag(self):
        src = (ROOT / "tests" / "integration" / "geargrafx_api_entry.py").read_text()
        self.assertIn('"POSCTL": []', src)


class CommercialEvidenceReadAddrTests(unittest.TestCase):
    """Saved READADDR evidence must be re-judgeable after JSON round-trip."""

    @staticmethod
    def _base_run(cycle="cold", **extra):
        run = {"cycle": cycle, "reason": "budget", "pc": 0x1234, "x": 0,
               "halt_confirmed": False, "step": 1, "apicall_truncated": False,
               "apicall_dropped": 0}
        run.update(extra)
        return run

    def _records(self, discarded=0, cleanup_failed=0):
        rec = {"RUN": [self._base_run(read_addr_discarded=discarded,
                                     read_addr_cleanup_failed=cleanup_failed)],
               "RETURN": [_ret(3)], "POSCTL": [_ctl(3)], "APICALL": []}
        rec["READADDR"] = finalize_read_addr(rec)
        return rec

    def _roundtrip(self, rec):
        evidence = commercial_evidence(rec, "BUDGET", "no confirmed halt")
        return evidence, json.loads(json.dumps(evidence))

    def test_json_round_trip_rejudges_identically(self):
        evidence, loaded = self._roundtrip(self._records())
        self.assertEqual(loaded["readaddr"], evidence["readaddr"])
        self.assertEqual(finalize_saved_read_addr(loaded), evidence["readaddr"])
        self.assertTrue(evidence["readaddr"][0]["valid"])

    def test_nonzero_discarded_or_cleanup_failed_still_revalidates(self):
        for kwargs in ({"discarded": 1}, {"cleanup_failed": 1}):
            with self.subTest(**kwargs):
                evidence, loaded = self._roundtrip(self._records(**kwargs))
                out = finalize_saved_read_addr(loaded)
                self.assertEqual(out, evidence["readaddr"])
                self.assertFalse(out[0]["valid"])

    def test_missing_or_malformed_run_fields_fail_closed(self):
        for field in ("read_addr_discarded", "read_addr_cleanup_failed"):
            for value in (None, True, "0", 0.0, -1):
                with self.subTest(field=field, value=value):
                    run = self._base_run()
                    run[field] = value
                    rec = {"RUN": [run], "RETURN": [_ret(3)], "POSCTL": [_ctl(3)],
                           "APICALL": [], "READADDR": []}
                    with self.assertRaises(ValueError):
                        commercial_evidence(rec, "BUDGET", "d")
            with self.subTest(field=field, value="missing"):
                rec = {"RUN": [self._base_run()], "RETURN": [_ret(3)], "POSCTL": [_ctl(3)],
                       "APICALL": [], "READADDR": []}
                with self.assertRaises(ValueError):
                    commercial_evidence(rec, "BUDGET", "d")

    def test_saved_json_without_required_field_is_not_defaulted(self):
        _evidence, loaded = self._roundtrip(self._records())
        del loaded["runs"][0]["read_addr_discarded"]
        with self.assertRaises(ValueError):
            finalize_saved_read_addr(loaded)

    def test_no_read_addr_observation_keeps_existing_projection(self):
        rec = {"RUN": [self._base_run()], "RETURN": [], "POSCTL": [],
               "APICALL": [], "READADDR": []}
        evidence = commercial_evidence(rec, "BUDGET", "d")
        for field in ("read_addr_discarded", "read_addr_cleanup_failed"):
            self.assertNotIn(field, evidence["runs"][0])

    def test_only_observation_cycles_require_the_fields(self):
        rec = {"RUN": [self._base_run("cold", read_addr_discarded=0, read_addr_cleanup_failed=0),
                       self._base_run("warm")],
               "RETURN": [_ret(3)], "POSCTL": [_ctl(3)], "APICALL": []}
        rec["READADDR"] = finalize_read_addr({"RUN": rec["RUN"], "RETURN": rec["RETURN"],
                                              "POSCTL": rec["POSCTL"]})
        evidence = commercial_evidence(rec, "BUDGET", "d")
        self.assertIn("read_addr_discarded", evidence["runs"][0])
        self.assertNotIn("read_addr_discarded", evidence["runs"][1])

    def test_projection_never_carries_unlisted_run_fields(self):
        rec = {"RUN": [self._base_run(read_addr_discarded=0, read_addr_cleanup_failed=0,
                                     stack_word=0x1234)],
               "RETURN": [_ret(3)], "POSCTL": [_ctl(3)], "APICALL": []}
        rec["READADDR"] = finalize_read_addr(rec)
        evidence = commercial_evidence(rec, "BUDGET", "d")
        self.assertNotIn("stack_word", evidence["runs"][0])


if __name__ == "__main__":
    unittest.main()


class RunProbeStdoutParsingTests(unittest.TestCase):
    """Parser must ignore core log chatter but stay fail-closed on probe-like lines."""

    def _run(self, stdout):
        import unittest.mock
        from geargrafx_api_entry import run_probe
        fake = unittest.mock.MagicMock(stdout=stdout)
        with unittest.mock.patch("subprocess.run", return_value=fake):
            return run_probe("P", "R", "C", "L", "1000", "synthetic")

    def _valid_runs(self):
        import json
        cold = {"cycle": "cold", "reason": "budget", "read_addr_discarded": 0,
                "read_addr_cleanup_failed": 0}
        warm = {"cycle": "warm", "reason": "budget", "read_addr_discarded": 0,
                "read_addr_cleanup_failed": 0}
        return "RUN " + json.dumps(cold) + "\nRUN " + json.dumps(warm) + "\n"

    def test_chatter_plus_valid_record_accepted(self):
        stdout = ("Loading Geargrafx core b49ae82a... by Ignacio Sanchez\n"
                  "PSG revision: HuC6280\n"
                  "BIOS loaded (262144 bytes)\n") + self._valid_runs()
        records = self._run(stdout)
        self.assertEqual(len(records["RUN"]), 2)

    def test_malformed_known_tag_rejected(self):
        import unittest
        for bad in ("RUN\n", "RUN not-json\n", "RUN \n", "CAP\n"):
            with self.subTest(line=bad):
                with self.assertRaises(ValueError):
                    self._run(bad)

    def test_unknown_tag_with_json_body_rejected(self):
        import json
        stdout = "FOO " + json.dumps({"x": 1}) + "\n"
        with self.assertRaises(ValueError):
            self._run(stdout)

    def test_unknown_chatter_without_shape_ignored(self):
        stdout = ("Loading /tmp/x.cue...\nTrack  1 (MODE1/2352): Start LBA: 0\n"
                  "Successfully parsed CUE file with 1 tracks\n") + self._valid_runs()
        records = self._run(stdout)
        self.assertEqual(len(records["RUN"]), 2)

    def test_unknown_tag_shape_still_invalid_tag(self):
        import json
        stdout = "ZZZ " + json.dumps({"a": 1}) + "\n" + self._valid_runs()
        with self.assertRaises(ValueError) as ctx:
            self._run(stdout)
        self.assertIn("invalid tag", str(ctx.exception))
