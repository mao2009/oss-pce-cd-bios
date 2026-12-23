"""Host tests for the slot $02 CD_BASE observation adapter (Issue #11).

Synthetic only. These tests exercise a non-executing adapter: no System Card BIOS is run,
no JSR is attempted, no ROM or media is read, and no ABI field is promoted. A test double is
never ABI evidence; the adapter only describes and classifies structural observations.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs.contract import EntryState, Limits, Observation, Refused  # noqa: E402
from refobs.slots import slot_02 as S  # noqa: E402

MPR = tuple([0xFF] * 8)


def entry_state(**overrides):
    fields = dict(slot=2, entry=0xE006, a=0x00, x=0x01, y=0x02, p=0x20, sp=0x1FFE, mpr=MPR)
    fields.update(overrides)
    return EntryState(**fields)


def observation(exit_state=None, *, entry=None, returned=False, return_proven=False,
                ram_delta=None, bram_delta=None, abort=None, instructions=7):
    return Observation(
        entry=entry_state() if entry is None else entry,
        exit=exit_state,
        instructions=instructions,
        mmio_writes=(),
        ram_delta={} if ram_delta is None else ram_delta,
        bram_delta={} if bram_delta is None else bram_delta,
        returned=returned,
        return_proven=return_proven,
        abort=abort,
    )


class IdentityAndDomainTests(unittest.TestCase):
    def setUp(self):
        self.adapter = S.Slot02Adapter()

    def test_identity(self):
        self.assertEqual((self.adapter.slot, self.adapter.entry, self.adapter.api_id),
                         (2, 0xE006, "slot-02"))
        self.assertIsInstance(self.adapter.input_domain(), dict)

    def test_input_domain_names_and_byte_ranges(self):
        domain = self.adapter.input_domain()
        self.assertEqual(set(domain), {
            "al", "bl", "bh", "cl", "ch", "dl", "dh",
            "base_lo", "base_mid", "base_hi"})
        for name, (low, high) in domain.items():
            self.assertIs(type(low), int, name)
            self.assertIs(type(high), int, name)
            self.assertLessEqual(low, high, name)
            self.assertGreaterEqual(low, 0, name)
            self.assertLessEqual(high, 0xFF, name)
        # Caller register window and work-RAM base bytes are the recorded addresses.
        self.assertEqual(S.INPUT_ADDRESSES["al"], 0x20F8)
        self.assertEqual(S.INPUT_ADDRESSES["dh"], 0x20FF)
        self.assertEqual((S.INPUT_ADDRESSES["base_lo"], S.INPUT_ADDRESSES["base_mid"],
                          S.INPUT_ADDRESSES["base_hi"]), (0x20FC, 0x20FD, 0x20FE))

    def test_source_confirmed_only_for_pinned_hucc_caller_writes(self):
        writes = {name: ev["caller_write"] for name, ev in S.INPUT_EVIDENCE.items()}
        self.assertEqual({name for name, label in writes.items()
                          if label == S.SOURCE_CONFIRMED}, {"al", "bh", "cl"})
        for name, ev in S.INPUT_EVIDENCE.items():
            self.assertIn(ev["callee_read"], (S.UNKNOWN, S.HYPOTHESIS), name)
            self.assertNotEqual(ev["callee_read"], S.SOURCE_CONFIRMED, name)
        # A caller write fact never becomes a callee read fact.
        self.assertEqual(S.INPUT_EVIDENCE["bh"]["caller_write"], S.SOURCE_CONFIRMED)
        self.assertEqual(S.INPUT_EVIDENCE["bh"]["callee_read"], S.UNKNOWN)


class ValidateInputsTests(unittest.TestCase):
    def setUp(self):
        self.adapter = S.Slot02Adapter()

    def test_accepts_bytes_and_normalizes_order(self):
        out = self.adapter.validate_inputs({"dh": 0xFF, "al": 0x00, "base_hi": 0x80})
        self.assertEqual(list(out), ["al", "dh", "base_hi"])
        self.assertEqual(out, {"al": 0, "dh": 0xFF, "base_hi": 0x80})

    def test_empty_mapping_is_valid(self):
        self.assertEqual(self.adapter.validate_inputs({}), {})

    def test_rejects_bool(self):
        for bad in (True, False):
            with self.assertRaises(Refused) as ctx:
                self.adapter.validate_inputs({"al": bad})
            self.assertEqual(ctx.exception.code, S.NON_INT_INPUT)

    def test_rejects_non_int(self):
        for bad in (1.0, "1", None, (1,)):
            with self.assertRaises(Refused) as ctx:
                self.adapter.validate_inputs({"bl": bad})
            self.assertEqual(ctx.exception.code, S.NON_INT_INPUT)

    def test_rejects_unknown_name(self):
        for bad in ("ah", "base", "AL"):
            with self.assertRaises(Refused) as ctx:
                self.adapter.validate_inputs({bad: 0})
            self.assertEqual(ctx.exception.code, S.UNKNOWN_INPUT)

    def test_rejects_out_of_byte_range(self):
        for bad in (-1, 0x100):
            with self.assertRaises(Refused) as ctx:
                self.adapter.validate_inputs({"ch": bad})
            self.assertEqual(ctx.exception.code, S.OUT_OF_RANGE)

    def test_refusal_codes_are_sanitized_tokens(self):
        with self.assertRaises(Refused) as ctx:
            self.adapter.validate_inputs({"ch": 999})
        self.assertEqual(ctx.exception.code, "OUT_OF_RANGE")
        self.assertNotIn("999", str(ctx.exception))


class PlanVariationsTests(unittest.TestCase):
    def setUp(self):
        self.adapter = S.Slot02Adapter()
        self.baseline = {"al": 1, "bl": 2, "bh": 0x80, "cl": 2,
                         "ch": 0, "dl": 0, "dh": 0}

    def test_one_variable_at_a_time(self):
        variations = self.adapter.plan_variations(self.baseline)
        self.assertEqual(len(variations), len(self.baseline))
        self.assertEqual([v.variable for v in variations], list(self.baseline))
        for variation in variations:
            changed = [name for name in self.baseline
                       if variation.values[name] != self.baseline[name]]
            self.assertEqual(changed, [variation.variable])
            self.assertNotEqual(variation.values[variation.variable],
                                self.baseline[variation.variable])

    def test_alternative_is_deterministic(self):
        variations = {v.variable: v.values[v.variable]
                      for v in self.adapter.plan_variations({"al": 0, "bh": 0x80})}
        self.assertEqual(variations, {"al": 1, "bh": 0})

    def test_empty_baseline_has_no_probes(self):
        self.assertEqual(self.adapter.plan_variations({}), ())

    def test_refuses_ambiguous_aliased_probe(self):
        # cl and base_lo are the same physical byte ($20FC): changing one changes both
        # interpretations, so the probe cannot be labelled as a single-variable change.
        with self.assertRaises(Refused) as ctx:
            self.adapter.plan_variations({"cl": 2, "base_lo": 2})
        self.assertEqual(ctx.exception.code, S.AMBIGUOUS_PROBE)

    def test_invalid_baseline_is_refused(self):
        with self.assertRaises(Refused) as ctx:
            self.adapter.plan_variations({"al": True})
        self.assertEqual(ctx.exception.code, S.NON_INT_INPUT)


class CoordinateCandidateTests(unittest.TestCase):
    def setUp(self):
        self.adapter = S.Slot02Adapter()

    def test_candidate_table(self):
        out = self.adapter.coordinate_candidates(
            150, 150, index01=300, index00=150, caller_delta=-150)
        self.assertEqual(out, {
            S.ABS_LBA: 150,
            S.BASE_PLUS_BLOCK: 300,
            S.TRACK_START_PLUS_BLOCK: 450,
            S.INDEX00_START_PLUS_BLOCK: 300,
            S.MSF_FRAMES_FROM_00_00_00: 0,
            S.CALLER_FIXUP: 0,
        })

    def test_all_labels_present_and_no_winner(self):
        out = self.adapter.coordinate_candidates(150, 0)
        self.assertEqual(set(out), set(S.COORDINATE_LABELS))
        self.assertEqual(out[S.ABS_LBA], 150)
        self.assertEqual(out[S.BASE_PLUS_BLOCK], 150)
        self.assertEqual(out[S.MSF_FRAMES_FROM_00_00_00], 0)
        # Constants not supplied stay UNKNOWN rather than being guessed.
        self.assertIsNone(out[S.TRACK_START_PLUS_BLOCK])
        self.assertIsNone(out[S.INDEX00_START_PLUS_BLOCK])
        self.assertIsNone(out[S.CALLER_FIXUP])

    def test_candidates_reject_instead_of_wrapping(self):
        out = self.adapter.coordinate_candidates(0xFFFFFF, 1)
        self.assertIsNone(out[S.BASE_PLUS_BLOCK])
        self.assertIsNone(self.adapter.coordinate_candidates(149, 0)[S.MSF_FRAMES_FROM_00_00_00])

    def test_base_interpretations_at_the_index01_boundary(self):
        # (i) ABS_LBA, (ii) INDEX 01 origin, (iii) MSF origin are separate labels.
        same = self.adapter.coordinate_candidates(10, 150, index01=150)
        self.assertEqual(same[S.BASE_PLUS_BLOCK], same[S.TRACK_START_PLUS_BLOCK])
        after = self.adapter.coordinate_candidates(10, 150, index01=300)
        self.assertNotEqual(after[S.BASE_PLUS_BLOCK], after[S.TRACK_START_PLUS_BLOCK])
        before = self.adapter.coordinate_candidates(10, 300, index01=150)
        self.assertNotEqual(before[S.BASE_PLUS_BLOCK], before[S.TRACK_START_PLUS_BLOCK])
        self.assertEqual(self.adapter.coordinate_candidates(10, 0)[S.ABS_LBA],
                         self.adapter.coordinate_candidates(10, 0)[S.BASE_PLUS_BLOCK])

    def test_rejects_non_int_and_bool(self):
        for args in ((True, 0), (0, False), (1.0, 0), (0, "1")):
            with self.assertRaises(ValueError):
                self.adapter.coordinate_candidates(*args)
        for kwargs in ({"index01": True}, {"index00": -1}, {"caller_delta": 1.5}):
            with self.assertRaises(ValueError):
                self.adapter.coordinate_candidates(5, 0, **kwargs)


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.adapter = S.Slot02Adapter()

    def test_without_exit(self):
        out = self.adapter.classify(observation(abort="BUDGET_EXCEEDED"))
        self.assertTrue(out["entry_matched"])
        self.assertFalse(out["exit_observed"])
        self.assertIsNone(out["register_outputs"])
        self.assertIsNone(out["mpr_preserved"])
        self.assertEqual(out["ram_write_count"], 0)
        self.assertFalse(out["bram_changed"])
        self.assertTrue(out["aborted"])
        # The runtime abort token is never echoed: only its presence is reported.
        self.assertNotIn("BUDGET_EXCEEDED", repr(out))
        self.assertNotIn("abort", out)

    def test_foreign_slot_is_refused(self):
        with self.assertRaises(Refused) as ctx:
            self.adapter.classify(observation(entry=entry_state(slot=3)))
        self.assertEqual(ctx.exception.code, S.IDENTITY_MISMATCH)

    def test_foreign_entry_is_refused(self):
        with self.assertRaises(Refused) as ctx:
            self.adapter.classify(observation(entry=entry_state(entry=0xE007)))
        self.assertEqual(ctx.exception.code, S.IDENTITY_MISMATCH)

    def test_foreign_exit_state_is_refused(self):
        for exit_state in (entry_state(slot=1), entry_state(entry=0xE005)):
            with self.assertRaises(Refused) as ctx:
                self.adapter.classify(observation(exit_state))
            self.assertEqual(ctx.exception.code, S.IDENTITY_MISMATCH)

    def test_identity_refusal_is_sanitized(self):
        with self.assertRaises(Refused) as ctx:
            self.adapter.classify(observation(entry=entry_state(slot=3, entry=0xE007)))
        self.assertEqual(ctx.exception.code, "IDENTITY_MISMATCH")
        self.assertNotIn("3", str(ctx.exception))
        self.assertNotIn("E007", str(ctx.exception))

    def test_no_exit_means_no_return_proof(self):
        out = self.adapter.classify(observation(returned=True, return_proven=True))
        self.assertFalse(out["exit_observed"])
        self.assertFalse(out["return_proven"])
        self.assertFalse(out["return_claim_consistent"])

    def test_abort_clears_correlation_and_proof(self):
        out = self.adapter.classify(observation(
            entry_state(), returned=True, return_proven=True, abort="BUDGET_EXCEEDED"))
        self.assertTrue(out["aborted"])
        self.assertFalse(out["return_correlated"])
        self.assertFalse(out["return_proven"])
        self.assertFalse(out["return_claim_consistent"])
        self.assertNotIn("BUDGET_EXCEEDED", repr(out))

    def test_abort_without_claim_stays_consistent(self):
        out = self.adapter.classify(observation(abort="MMIO_BLOCKED"))
        self.assertTrue(out["aborted"])
        self.assertFalse(out["return_correlated"])
        self.assertFalse(out["return_proven"])
        self.assertTrue(out["return_claim_consistent"])

    def test_normal_exit_keeps_structural_fields(self):
        exit_state = entry_state(a=0x11, x=0x22, y=0x33, p=0x03)
        out = self.adapter.classify(observation(
            exit_state, returned=True, return_proven=True,
            ram_delta={0x2000: 1}, bram_delta={0x1000: 9}))
        self.assertTrue(out["entry_matched"])
        self.assertTrue(out["exit_observed"])
        self.assertTrue(out["return_correlated"])
        self.assertTrue(out["return_proven"])
        self.assertTrue(out["return_claim_consistent"])
        self.assertFalse(out["aborted"])
        self.assertEqual(out["register_outputs"], {"a": 0x11, "x": 0x22, "y": 0x33, "p": 0x03})
        self.assertTrue(out["mpr_preserved"])
        self.assertEqual(out["ram_write_count"], 1)
        self.assertTrue(out["bram_changed"])
        self.assertEqual(out["instructions"], 7)

    def test_with_exit_reports_registers_and_mpr(self):
        exit_state = entry_state(a=0x11, x=0x22, y=0x33, p=0x03)
        out = self.adapter.classify(observation(
            exit_state, ram_delta={0x2000: 1, 0x2001: 2}, bram_delta={0x1000: 9}))
        self.assertTrue(out["exit_observed"])
        self.assertEqual(out["register_outputs"], {"a": 0x11, "x": 0x22, "y": 0x33, "p": 0x03})
        self.assertTrue(out["mpr_preserved"])
        self.assertEqual(out["ram_write_count"], 2)
        self.assertTrue(out["bram_changed"])

    def test_mpr_change_is_reported(self):
        changed = (0x00,) + MPR[1:]
        out = self.adapter.classify(observation(entry_state(mpr=changed)))
        self.assertFalse(out["mpr_preserved"])

    def test_correlation_is_not_proof(self):
        out = self.adapter.classify(observation(returned=True, return_proven=False))
        self.assertTrue(out["return_correlated"])
        self.assertFalse(out["return_proven"])
        self.assertTrue(out["return_claim_consistent"])

    def test_proof_claim_without_correlation_is_not_promoted(self):
        out = self.adapter.classify(observation(returned=False, return_proven=True))
        self.assertFalse(out["return_correlated"])
        self.assertFalse(out["return_proven"])
        self.assertFalse(out["return_claim_consistent"])

    def test_no_success_or_error_code_is_defined(self):
        out = self.adapter.classify(observation(returned=True))
        self.assertEqual(set(out) & {"success", "error", "ok", "status", "result"}, set())

    def test_rejects_non_bool_flags(self):
        bad = observation()
        object.__setattr__(bad, "returned", 1)
        with self.assertRaises(Refused) as ctx:
            self.adapter.classify(bad)
        self.assertEqual(ctx.exception.code, S.BAD_OBSERVATION)

    def test_rejects_non_observation(self):
        with self.assertRaises(Refused) as ctx:
            self.adapter.classify(object())
        self.assertEqual(ctx.exception.code, S.BAD_OBSERVATION)


class PermitRequirementTests(unittest.TestCase):
    def test_permit_requirements(self):
        req = S.PERMIT_REQUIREMENTS
        self.assertEqual(req["slot"], 2)
        self.assertEqual(req["entry"], 0xE006)
        self.assertEqual(req["rom_sha256"], "REQUIRED")
        self.assertEqual(req["bram_image_sha256"], "REQUIRED")
        self.assertIs(req["save_data_protected"], True)
        self.assertIsInstance(req["limits"], Limits)
        self.assertEqual(req["mmio_preblock"], "REQUIRED_ISSUE_173")
        self.assertIn("#173", req["note"])


if __name__ == "__main__":
    unittest.main()
