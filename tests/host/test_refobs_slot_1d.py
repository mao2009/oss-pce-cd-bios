"""Host-only tests for the ``$1D`` (BM_FILES) reference-observation adapter.

Lane C, Issue #39. Uses only stdlib, the frozen interface
``tools/refobs/contract.py`` and this lane's adapter module. Nothing here
executes the reference BIOS or touches real BRAM.
"""
import hashlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import contract  # noqa: E402
from refobs.slots import slot_1d  # noqa: E402

ENTRY_STATE = contract.EntryState(
    slot=29,
    entry=0xE057,
    a=0x00,
    x=0x00,
    y=0x00,
    p=0x00,
    sp=0x1FFE,
    mpr=(0x00,) * 8,
)


def make_observation(**overrides):
    """Build a sanitized structural Observation; no execution involved."""
    defaults = dict(
        entry=ENTRY_STATE,
        exit=None,
        instructions=12,
        mmio_writes=(),
        ram_delta={},
        bram_delta={},
        returned=False,
        return_proven=False,
        abort=None,
    )
    defaults.update(overrides)
    return contract.Observation(**defaults)


class Slot1DIdentityTests(unittest.TestCase):
    def setUp(self):
        self.adapter = slot_1d.Slot1DAdapter()

    def test_identity_fields(self):
        self.assertEqual(self.adapter.slot, 29)
        self.assertEqual(self.adapter.entry, 0xE057)
        self.assertEqual(self.adapter.api_id, "slot-1d")

    def test_implements_frozen_adapter_protocol(self):
        self.assertIsInstance(self.adapter, contract.Adapter)

    def test_depends_only_on_contract(self):
        source = Path(slot_1d.__file__).read_text(encoding="utf-8")
        self.assertIn("from ..contract import", source)
        self.assertNotIn("refobs.runtime", source)
        self.assertNotIn("slot_4a", source)
        self.assertNotIn("slot_02", source)


class Slot1DInputDomainTests(unittest.TestCase):
    def setUp(self):
        self.adapter = slot_1d.Slot1DAdapter()

    def test_domain_names_and_ranges_are_hypothesis(self):
        domain = self.adapter.input_domain()
        self.assertEqual(tuple(domain), slot_1d.INPUT_ORDER)
        self.assertEqual(
            set(domain),
            {"A", "X", "Y", "P", "buffer_lo", "buffer_mid", "buffer_hi"},
        )
        self.assertEqual(slot_1d.INPUT_STATUS, "HYPOTHESIS")
        self.assertEqual(set(slot_1d.INPUT_NOTES), set(domain))
        for name, (low, high) in domain.items():
            self.assertIs(type(low), int, name)
            self.assertIs(type(high), int, name)
            self.assertGreaterEqual(low, 0, name)
            self.assertLessEqual(high, 0xFF, name)
            self.assertLessEqual(low, high, name)

    def test_domain_is_a_fresh_mapping(self):
        domain = self.adapter.input_domain()
        domain["A"] = (0x01, 0x01)
        self.assertEqual(self.adapter.input_domain()["A"], (0x00, 0xFF))


class Slot1DValidationTests(unittest.TestCase):
    def setUp(self):
        self.adapter = slot_1d.Slot1DAdapter()

    def test_accepts_ints_and_normalises_order(self):
        got = self.adapter.validate_inputs({"buffer_lo": 0x80, "A": 0x12})
        self.assertEqual(got, {"A": 0x12, "buffer_lo": 0x80})
        self.assertEqual(list(got), ["A", "buffer_lo"])

    def test_accepts_full_byte_range(self):
        for value in (0x00, 0x01, 0x7F, 0x80, 0xFF):
            self.assertEqual(self.adapter.validate_inputs({"P": value}), {"P": value})

    def test_rejects_bool(self):
        for name in slot_1d.INPUT_ORDER:
            with self.assertRaises(contract.Refused) as ctx:
                self.adapter.validate_inputs({name: True})
            self.assertEqual(ctx.exception.code, "INPUT_NOT_INT")

    def test_rejects_non_int(self):
        for value in (1.0, "1", b"\x01", None, (1,)):
            with self.assertRaises(contract.Refused) as ctx:
                self.adapter.validate_inputs({"A": value})
            self.assertEqual(ctx.exception.code, "INPUT_NOT_INT")

    def test_rejects_unknown_name(self):
        with self.assertRaises(contract.Refused) as ctx:
            self.adapter.validate_inputs({"Z": 0x00})
        self.assertEqual(ctx.exception.code, "INPUT_UNKNOWN_NAME")

    def test_rejects_out_of_byte_range(self):
        for value in (-1, 0x100, 0x1234):
            with self.assertRaises(contract.Refused) as ctx:
                self.adapter.validate_inputs({"Y": value})
            self.assertEqual(ctx.exception.code, "INPUT_OUT_OF_BYTE_RANGE")

    def test_rejects_non_mapping(self):
        with self.assertRaises(contract.Refused) as ctx:
            self.adapter.validate_inputs([("A", 0x00)])
        self.assertEqual(ctx.exception.code, "INPUT_NOT_MAPPING")

    def test_refusal_codes_are_sanitized_tokens(self):
        with self.assertRaises(contract.Refused) as ctx:
            self.adapter.validate_inputs({"A": 0x100})
        self.assertRegex(ctx.exception.code, r"^[A-Z][A-Z0-9_]*$")


class Slot1DVariantPlannerTests(unittest.TestCase):
    def setUp(self):
        self.adapter = slot_1d.Slot1DAdapter()
        self.baseline = {
            "A": 0x10,
            "X": 0x20,
            "Y": 0x30,
            "P": 0x40,
            "buffer_lo": 0x80,
            "buffer_mid": 0x2A,
            "buffer_hi": 0x00,
        }

    def test_each_variant_changes_exactly_one_variable(self):
        variants = self.adapter.plan_variations(self.baseline)
        self.assertTrue(variants)
        for variant in variants:
            self.assertEqual(set(variant), set(self.baseline))
            changed = [name for name in self.baseline if variant[name] != self.baseline[name]]
            self.assertEqual(len(changed), 1, variant)

    def test_multi_candidate_variables_are_planned(self):
        variants = self.adapter.plan_variations(self.baseline)
        planned = {name for variant in variants for name in self.baseline if variant[name] != self.baseline[name]}
        expected = {
            name
            for name, (low, high) in slot_1d.INPUT_DOMAIN.items()
            if low != high
        }
        self.assertEqual(planned, expected)
        self.assertNotIn("buffer_hi", planned)

    def test_planner_is_deterministic(self):
        self.assertEqual(
            self.adapter.plan_variations(self.baseline),
            self.adapter.plan_variations(self.baseline),
        )

    def test_domain_boundaries_are_used(self):
        variants = self.adapter.plan_variations(self.baseline)
        a_values = {variant["A"] for variant in variants if variant["A"] != self.baseline["A"]}
        self.assertEqual(a_values, {0x00, 0xFF})
        mid_values = {
            variant["buffer_mid"]
            for variant in variants
            if variant["buffer_mid"] != self.baseline["buffer_mid"]
        }
        self.assertEqual(mid_values, {0x20, 0x3F})

    def test_incomplete_baseline_refused(self):
        partial = dict(self.baseline)
        del partial["buffer_hi"]
        with self.assertRaises(contract.Refused) as ctx:
            self.adapter.plan_variations(partial)
        self.assertEqual(ctx.exception.code, "BASELINE_INCOMPLETE")

    def test_invalid_baseline_refused(self):
        bad = dict(self.baseline)
        bad["A"] = 0x100
        with self.assertRaises(contract.Refused) as ctx:
            self.adapter.plan_variations(bad)
        self.assertEqual(ctx.exception.code, "INPUT_OUT_OF_BYTE_RANGE")

    def test_out_of_domain_baseline_refused(self):
        # Byte-range-valid but outside the modelled INPUT_DOMAIN: planning
        # from an unmodelled buffer pointer must refuse (Round61 CR60-06).
        for name, value in (("buffer_mid", 0x1F), ("buffer_mid", 0x40), ("buffer_hi", 0x01)):
            bad = dict(self.baseline)
            bad[name] = value
            with self.subTest(name=name, value=value):
                with self.assertRaises(contract.Refused) as ctx:
                    self.adapter.plan_variations(bad)
                self.assertEqual(ctx.exception.code, "BASELINE_OUTSIDE_DOMAIN")

    def test_domain_boundary_baseline_accepted(self):
        for value in (0x20, 0x3F):
            ok = dict(self.baseline)
            ok["buffer_mid"] = value
            with self.subTest(value=value):
                self.assertTrue(self.adapter.plan_variations(ok))


class Slot1DBramProfileTests(unittest.TestCase):
    def test_profile_names_and_order(self):
        profiles = slot_1d.bram_profiles()
        self.assertEqual(
            [profile.name for profile in profiles],
            [
                "empty",
                "formatted-empty-candidate",
                "one-entry-candidate",
                "n-entry-candidate",
            ],
        )

    def test_expected_entries_are_synthetic_buckets(self):
        entries = {profile.name: profile.expected_entries for profile in slot_1d.bram_profiles()}
        self.assertEqual(
            entries,
            {
                "empty": 0,
                "formatted-empty-candidate": 0,
                "one-entry-candidate": 1,
                "n-entry-candidate": 3,
            },
        )

    def test_digests_are_deterministic_and_distinct(self):
        first = [profile.digest() for profile in slot_1d.bram_profiles()]
        second = [profile.digest() for profile in slot_1d.bram_profiles()]
        self.assertEqual(first, second)
        self.assertEqual(len(set(first)), len(first))
        for digest in first:
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_digest_helper_matches_sha256(self):
        self.assertEqual(
            slot_1d.bram_digest(b""),
            hashlib.sha256(b"").hexdigest(),
        )
        for profile in slot_1d.bram_profiles():
            self.assertEqual(profile.digest(), hashlib.sha256(profile.image).hexdigest())

    def test_profiles_are_deterministic_across_calls(self):
        self.assertEqual(slot_1d.bram_profiles(), slot_1d.bram_profiles())

    def test_images_are_opaque_and_disclaimed(self):
        self.assertIn("NOT the real System Card BRAM format", slot_1d.BRAM_PROFILE_DISCLAIMER)
        images = [profile.image for profile in slot_1d.bram_profiles()]
        for image in images:
            self.assertIs(type(image), bytes)
            self.assertEqual(len(image), slot_1d.BRAM_IMAGE_BYTES)
            self.assertNotEqual(image, bytes(slot_1d.BRAM_IMAGE_BYTES))
        self.assertEqual(len(set(images)), len(images))

    def test_digest_rejects_non_bytes(self):
        for value in (bytearray(b"\x00"), "00", None, 0):
            with self.assertRaises(contract.Refused) as ctx:
                slot_1d.bram_digest(value)
            self.assertEqual(ctx.exception.code, "IMAGE_NOT_BYTES")

    def test_scenario_rejects_invalid_fields(self):
        with self.assertRaises(ValueError):
            slot_1d.BramScenario("x", b"\x00", True)
        with self.assertRaises(ValueError):
            slot_1d.BramScenario("x", bytearray(b"\x00"), 0)
        with self.assertRaises(ValueError):
            slot_1d.BramScenario("", b"\x00", 0)


class Slot1DClassificationTests(unittest.TestCase):
    def setUp(self):
        self.adapter = slot_1d.Slot1DAdapter()

    def test_clean_observation_makes_no_claim(self):
        result = self.adapter.classify(make_observation())
        self.assertEqual(result["api_id"], "slot-1d")
        self.assertEqual(result["evidence"], "STRUCTURAL_ONLY")
        self.assertEqual(result["abi_status"], "UNKNOWN")
        self.assertEqual(result["side_effects"], "UNKNOWN")
        self.assertFalse(result["return_correlated"])
        self.assertFalse(result["return_proven"])
        self.assertIsNone(result["entries_observed"])
        self.assertIsNone(result["termination_observed"])
        self.assertEqual(result["ram_written_bytes"], 0)
        self.assertFalse(result["bram_changed"])
        self.assertFalse(result["bram_write_suspected"])
        self.assertFalse(result["aborted"])

    def test_any_bram_delta_is_a_suspected_write(self):
        for delta in ({0: 1}, {0x7FF: 0x00}, {0: 0, 1: 0}):
            result = self.adapter.classify(make_observation(bram_delta=delta))
            self.assertTrue(result["bram_changed"], delta)
            self.assertTrue(result["bram_write_suspected"], delta)

    def test_correlation_is_not_proof(self):
        result = self.adapter.classify(
            make_observation(returned=True, return_proven=False)
        )
        self.assertTrue(result["return_correlated"])
        self.assertFalse(result["return_proven"])
        self.assertIsNone(result["termination_observed"])

    def test_proof_requires_correlation(self):
        result = self.adapter.classify(
            make_observation(returned=False, return_proven=True)
        )
        self.assertTrue(result["return_correlated"] is False)
        self.assertFalse(result["return_proven"])
        self.assertIsNone(result["termination_observed"])

    def test_proven_return_with_recorded_exit_sets_termination(self):
        result = self.adapter.classify(
            make_observation(exit=ENTRY_STATE, returned=True, return_proven=True)
        )
        self.assertTrue(result["return_proven"])
        self.assertIs(result["termination_observed"], True)

    def test_proven_return_without_recorded_exit_is_not_termination(self):
        result = self.adapter.classify(
            make_observation(exit=None, returned=True, return_proven=True)
        )
        self.assertIsNot(result["termination_observed"], True)
        self.assertIsNone(result["termination_observed"])

    def test_proof_requires_recorded_exit(self):
        # CR-10 regression: a proven return instruction alone is not proof of
        # return without an exit state. returned=True + return_proven=True +
        # exit=None + abort=None must not keep return_proven True.
        result = self.adapter.classify(
            make_observation(
                exit=None, returned=True, return_proven=True, abort=None
            )
        )
        self.assertFalse(result["return_proven"])
        self.assertIsNone(result["termination_observed"])

    def test_recorded_exit_without_proof_is_not_termination(self):
        result = self.adapter.classify(
            make_observation(exit=ENTRY_STATE, returned=True, return_proven=False)
        )
        self.assertTrue(result["exit_recorded"])
        self.assertIsNot(result["termination_observed"], True)

    def test_ram_written_bytes_counts_changed_bytes(self):
        result = self.adapter.classify(
            make_observation(ram_delta={0x2000: 0x01, 0x2001: 0x02})
        )
        self.assertEqual(result["ram_written_bytes"], 2)

    def test_no_exit_case(self):
        observation = make_observation(exit=None, returned=False, abort="LIMIT")
        result = self.adapter.classify(observation)
        self.assertTrue(result["aborted"])
        self.assertIsNone(result["termination_observed"])
        self.assertIsNone(result["entries_observed"])
        self.assertFalse(result["return_proven"])

    def test_abort_token_is_not_echoed(self):
        token = "RAW-ABORT-TOKEN-9f3c"
        result = self.adapter.classify(
            make_observation(returned=True, return_proven=True, abort=token)
        )
        self.assertTrue(result["aborted"])
        self.assertNotIn(token, repr(result))
        for value in result.values():
            self.assertNotEqual(value, token)

    def test_foreign_entry_identity_refused(self):
        foreign = contract.EntryState(
            slot=ENTRY_STATE.slot,
            entry=0xE058,
            a=ENTRY_STATE.a,
            x=ENTRY_STATE.x,
            y=ENTRY_STATE.y,
            p=ENTRY_STATE.p,
            sp=ENTRY_STATE.sp,
            mpr=ENTRY_STATE.mpr,
        )
        with self.assertRaises(contract.Refused) as ctx:
            self.adapter.classify(make_observation(entry=foreign))
        self.assertEqual(ctx.exception.code, "OBSERVATION_IDENTITY_MISMATCH")

    def test_foreign_slot_identity_refused(self):
        foreign = contract.EntryState(
            slot=28,
            entry=ENTRY_STATE.entry,
            a=ENTRY_STATE.a,
            x=ENTRY_STATE.x,
            y=ENTRY_STATE.y,
            p=ENTRY_STATE.p,
            sp=ENTRY_STATE.sp,
            mpr=ENTRY_STATE.mpr,
        )
        with self.assertRaises(contract.Refused) as ctx:
            self.adapter.classify(make_observation(entry=foreign))
        self.assertEqual(ctx.exception.code, "OBSERVATION_IDENTITY_MISMATCH")

    def test_foreign_exit_identity_refused(self):
        foreign_exit = contract.EntryState(
            slot=ENTRY_STATE.slot,
            entry=0xE058,
            a=ENTRY_STATE.a,
            x=ENTRY_STATE.x,
            y=ENTRY_STATE.y,
            p=ENTRY_STATE.p,
            sp=ENTRY_STATE.sp,
            mpr=ENTRY_STATE.mpr,
        )
        with self.assertRaises(contract.Refused) as ctx:
            self.adapter.classify(make_observation(exit=foreign_exit))
        self.assertEqual(ctx.exception.code, "OBSERVATION_IDENTITY_MISMATCH")

    def test_mpr_change_is_surfaced(self):
        entry = ENTRY_STATE
        changed = contract.EntryState(
            slot=entry.slot, entry=entry.entry, a=entry.a, x=entry.x, y=entry.y,
            p=entry.p, sp=entry.sp, mpr=(0x01,) + tuple(entry.mpr[1:]),
        )
        result = self.adapter.classify(make_observation(exit=changed))
        self.assertTrue(result["exit_recorded"])
        self.assertTrue(result["mpr_changed"])
        result = self.adapter.classify(make_observation(exit=None))
        self.assertFalse(result["exit_recorded"])
        self.assertFalse(result["mpr_changed"])

    def test_abort_clears_return_claims(self):
        for exit_state in (None, ENTRY_STATE):
            result = self.adapter.classify(
                make_observation(
                    exit=exit_state,
                    returned=True,
                    return_proven=True,
                    abort="LIMIT",
                )
            )
            self.assertFalse(result["return_correlated"], exit_state)
            self.assertFalse(result["return_proven"], exit_state)
            self.assertIsNone(result["termination_observed"], exit_state)

    def test_entries_observed_is_never_claimed(self):
        for observation in (
            make_observation(),
            make_observation(returned=True, return_proven=True),
            make_observation(bram_delta={0: 1}, abort="LIMIT"),
        ):
            self.assertIsNone(self.adapter.classify(observation)["entries_observed"])

    def test_no_error_code_field(self):
        result = self.adapter.classify(make_observation())
        self.assertNotIn("error", result)
        self.assertNotIn("error_code", result)

    def test_error_code_field_validation(self):
        # Optional field only: None and non-empty str accepted; empty or
        # non-str refused at construction (Round61 CR60-06). No error
        # semantics are claimed and classify does not surface the field.
        self.assertIsNone(make_observation().error_code)
        self.assertEqual(make_observation(error_code="E1").error_code, "E1")
        for bad in ("", 123):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    make_observation(error_code=bad)
        self.assertNotIn("error_code", self.adapter.classify(make_observation(error_code="E1")))

    def test_ram_delta_entries_alias_matches_written_bytes(self):
        result = self.adapter.classify(
            make_observation(ram_delta={0x2000: 0x01, 0x2001: 0x02}))
        self.assertEqual(result["ram_delta_entries"], 2)
        self.assertEqual(result["ram_delta_entries"], result["ram_written_bytes"])
        empty = self.adapter.classify(make_observation())
        self.assertEqual(empty["ram_delta_entries"], 0)


class Slot1DPermitRequirementTests(unittest.TestCase):
    def setUp(self):
        self.requirements = slot_1d.PERMIT_REQUIREMENTS

    def test_identity_fields(self):
        self.assertEqual(self.requirements["slot"], 29)
        self.assertEqual(self.requirements["entry"], 0xE057)

    def test_hash_and_save_data_requirements(self):
        self.assertIn("rom_sha256", self.requirements)
        self.assertIn("bram_image_sha256", self.requirements)
        self.assertIs(self.requirements["save_data_protected"], True)

    def test_limits_use_frozen_contract_type(self):
        self.assertIsInstance(self.requirements["limits"], contract.Limits)

    def test_isolation_note_requires_mmio_preblock_and_bram_isolation(self):
        note = self.requirements["isolation_required"].lower()
        self.assertIn("mmio", note)
        self.assertIn("pre-block", note)
        self.assertIn("bram isolation", note)


class SyntheticEnumerationOracleTests(unittest.TestCase):
    """PROJECT-INVENTED in-memory oracle: never real BRAM/MMIO, never $1D ABI."""

    def setUp(self):
        self.entries = [
            slot_1d.SyntheticFileEntry("a", 1),
            slot_1d.SyntheticFileEntry("b", 2),
            slot_1d.SyntheticFileEntry("c", 3),
        ]

    def test_oracle_is_labelled_project_invented_and_abi_unknown(self):
        self.assertEqual(slot_1d.ENUMERATION_ORACLE_EVIDENCE, "PROJECT-INVENTED")
        self.assertEqual(slot_1d.ENUMERATION_ABI_STATUS, "UNKNOWN")

    def test_empty_bram_ends_immediately(self):
        result = slot_1d.enumerate_files(slot_1d.SyntheticBram())
        self.assertEqual(result.entries, ())
        self.assertEqual(result.termination, slot_1d.END_OF_LIST)

    def test_enumeration_order_is_insertion_order(self):
        bram = slot_1d.SyntheticBram(self.entries)
        result = slot_1d.enumerate_files(bram)
        self.assertEqual(result.entries, tuple(self.entries))
        self.assertEqual([e.name for e in result.entries], ["a", "b", "c"])

    def test_end_of_list_is_reported_only_after_every_entry(self):
        bram = slot_1d.SyntheticBram(self.entries)
        self.assertEqual(
            slot_1d.enumerate_files(bram, max_entries=3).termination,
            slot_1d.END_OF_LIST,
        )

    def test_capacity_limit_truncates_and_is_reported(self):
        bram = slot_1d.SyntheticBram(self.entries)
        result = slot_1d.enumerate_files(bram, max_entries=2)
        self.assertEqual(result.entries, tuple(self.entries[:2]))
        self.assertEqual(result.termination, slot_1d.CAPACITY_LIMIT)

    def test_zero_capacity_limit_reports_capacity(self):
        result = slot_1d.enumerate_files(slot_1d.SyntheticBram(self.entries), max_entries=0)
        self.assertEqual(result.entries, ())
        self.assertEqual(result.termination, slot_1d.CAPACITY_LIMIT)

    def test_storage_capacity_is_enforced_on_append(self):
        bram = slot_1d.SyntheticBram(capacity=1)
        bram.append(self.entries[0])
        with self.assertRaises(slot_1d.SyntheticBramFull):
            bram.append(self.entries[1])
        self.assertEqual(len(bram), 1)

    def test_enumeration_is_read_only(self):
        bram = slot_1d.SyntheticBram(self.entries)
        before = bram.snapshot()
        slot_1d.enumerate_files(bram)
        slot_1d.enumerate_files(bram, max_entries=1)
        self.assertEqual(bram.snapshot(), before)

    def test_fault_injection_raises_without_a_partial_result(self):
        bram = slot_1d.SyntheticBram(self.entries)
        before = bram.snapshot()
        with self.assertRaises(slot_1d.SyntheticEnumerationFault) as ctx:
            slot_1d.enumerate_files(bram, fault_after=1)
        self.assertEqual(ctx.exception.index, 1)
        self.assertEqual(bram.snapshot(), before)

    def test_fault_after_zero_fails_before_any_entry(self):
        with self.assertRaises(slot_1d.SyntheticEnumerationFault):
            slot_1d.enumerate_files(slot_1d.SyntheticBram(self.entries), fault_after=0)

    def test_fault_beyond_end_is_not_triggered(self):
        bram = slot_1d.SyntheticBram(self.entries)
        self.assertEqual(
            slot_1d.enumerate_files(bram, fault_after=len(self.entries)).entries,
            tuple(self.entries),
        )

    def test_invalid_arguments_are_rejected(self):
        bram = slot_1d.SyntheticBram(self.entries)
        for kwargs in ({"max_entries": -1}, {"max_entries": True},
                       {"fault_after": -1}, {"fault_after": "1"}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    slot_1d.enumerate_files(bram, **kwargs)
        with self.assertRaises(ValueError):
            slot_1d.enumerate_files([self.entries[0]])

    def test_synthetic_entry_rejects_invalid_fields(self):
        with self.assertRaises(ValueError):
            slot_1d.SyntheticFileEntry("", 0)
        with self.assertRaises(ValueError):
            slot_1d.SyntheticFileEntry("a", -1)
        with self.assertRaises(ValueError):
            slot_1d.SyntheticFileEntry("a", True)

    def test_oracle_does_not_import_hardware_models(self):
        source = Path(slot_1d.__file__).read_text(encoding="utf-8")
        for forbidden in ("import mmap", "ioctl", "/dev/", "mmio_write"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
