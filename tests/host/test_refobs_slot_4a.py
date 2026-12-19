"""Host-model tests for the $4A reference-observation adapter (Lane A).

These tests use synthetic observations only. They check description,
input validation, one-variable planning and sanitized classification; they are
not ABI evidence and never execute a reference BIOS.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs.contract import (  # noqa: E402
    Adapter,
    EntryState,
    Observation,
    Refused,
)
from refobs.slots.slot_4a import (  # noqa: E402
    ENTRY,
    INPUT_NAMES,
    PERMIT_REQUIREMENTS,
    SLOT,
    Slot4AAdapter,
)


def make_state(**overrides):
    fields = {
        "slot": SLOT,
        "entry": ENTRY,
        "a": 0x11,
        "x": 0x22,
        "y": 0x33,
        "p": 0x20,
        "sp": 0x1F0,
        "mpr": (0xFF, 0xF8, 0x80, 0x81, 0x82, 0x83, 0x84, 0x00),
    }
    fields.update(overrides)
    return EntryState(**fields)


def make_observation(**overrides):
    fields = {
        "entry": make_state(),
        "exit": make_state(a=0x44, x=0x55, y=0x66, p=0x21),
        "instructions": 12,
        "mmio_writes": (),
        "ram_delta": {0x2000: 2, 0x2001: 1},
        "bram_delta": {},
        "returned": True,
        "return_proven": False,
        "abort": None,
    }
    fields.update(overrides)
    return Observation(**fields)


class IdentityAndDomainTest(unittest.TestCase):
    def setUp(self):
        self.adapter = Slot4AAdapter()

    def test_matches_frozen_adapter_shape(self):
        self.assertEqual(self.adapter.slot, 74)
        self.assertEqual(self.adapter.entry, 0xE0DE)
        self.assertEqual(self.adapter.api_id, "slot-4a")
        self.assertIsInstance(self.adapter, Adapter)

    def test_input_domain_is_full_byte_hypothesis(self):
        domain = self.adapter.input_domain()
        self.assertEqual(set(domain), set(INPUT_NAMES))
        for name in INPUT_NAMES:
            self.assertIsInstance(domain[name], tuple)
            self.assertEqual(len(domain[name]), 2)
            self.assertEqual(tuple(domain[name]), (0x00, 0xFF))
            self.assertEqual(domain[name].evidence, "HYPOTHESIS")

    def test_permit_requirements_are_documented(self):
        self.assertEqual(PERMIT_REQUIREMENTS["slot"], 74)
        self.assertEqual(PERMIT_REQUIREMENTS["entry"], 0xE0DE)
        self.assertTrue(PERMIT_REQUIREMENTS["save_data_protected"])
        for field in (
            "rom_sha256",
            "bram_image_sha256",
            "limits",
        ):
            self.assertIn(field, PERMIT_REQUIREMENTS)
        self.assertEqual(
            PERMIT_REQUIREMENTS["limits"],
            ("max_calls", "max_instructions", "max_seconds"),
        )


class ValidateInputsTest(unittest.TestCase):
    def setUp(self):
        self.adapter = Slot4AAdapter()

    def test_accepts_known_ints_and_canonicalizes_without_mutation(self):
        supplied = {"P": 0x20, "A": 0x01, "X": 0x02, "Y": 0x03}
        snapshot = dict(supplied)
        normalized = self.adapter.validate_inputs(supplied)
        self.assertEqual(normalized, {"A": 0x01, "X": 0x02, "Y": 0x03, "P": 0x20})
        self.assertEqual(list(normalized), list(INPUT_NAMES))
        self.assertEqual(supplied, snapshot)

    def test_accepts_partial_mapping(self):
        self.assertEqual(self.adapter.validate_inputs({"Y": 0xFF}), {"Y": 0xFF})

    def test_refuses_unknown_name(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.validate_inputs({"A": 1, "Q": 2})
        self.assertEqual(caught.exception.code, "INPUT_UNKNOWN_NAME")

    def test_refuses_bool_even_though_bool_is_int(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.validate_inputs({"A": True})
        self.assertEqual(caught.exception.code, "INPUT_NOT_INT")

    def test_refuses_non_int(self):
        for value in ("1", 1.0, None):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    self.adapter.validate_inputs({"X": value})
                self.assertEqual(caught.exception.code, "INPUT_NOT_INT")

    def test_refuses_out_of_range(self):
        for value in (-1, 0x100):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    self.adapter.validate_inputs({"P": value})
                self.assertEqual(caught.exception.code, "INPUT_OUT_OF_RANGE")

    def test_refuses_non_mapping(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.validate_inputs([("A", 1)])
        self.assertEqual(caught.exception.code, "INPUT_NOT_MAPPING")


class PlanVariationsTest(unittest.TestCase):
    def setUp(self):
        self.adapter = Slot4AAdapter()
        self.baseline = {"A": 0x12, "X": 0x34, "Y": 0x56, "P": 0x78}

    def test_changes_exactly_one_input_per_probe(self):
        snapshot = dict(self.baseline)
        probes = self.adapter.plan_variations(self.baseline)
        self.assertTrue(probes)
        covered = set()
        for probe in probes:
            self.assertEqual(set(probe), set(INPUT_NAMES))
            changed = [name for name in INPUT_NAMES if probe[name] != self.baseline[name]]
            self.assertEqual(len(changed), 1)
            covered.add(changed[0])
            self.assertIn(probe[changed[0]], (0x00, 0xFF))
        self.assertEqual(covered, set(INPUT_NAMES))
        self.assertEqual(self.baseline, snapshot)

    def test_probes_are_independent_copies(self):
        probes = self.adapter.plan_variations(self.baseline)
        probes[0]["A"] = 0x99
        self.assertEqual(self.baseline["A"], 0x12)
        self.assertNotEqual(probes[1], probes[0])

    def test_refuses_incomplete_baseline(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.plan_variations({"A": 1, "X": 2, "Y": 3})
        self.assertEqual(caught.exception.code, "INPUT_INCOMPLETE")

    def test_refuses_invalid_baseline_through_validation(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.plan_variations({"A": 1, "X": 2, "Y": 3, "P": 0x100})
        self.assertEqual(caught.exception.code, "INPUT_OUT_OF_RANGE")

    def test_refuses_unknown_baseline_name(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.plan_variations(
                {"A": 1, "X": 2, "Y": 3, "P": 4, "Q": 5}
            )
        self.assertEqual(caught.exception.code, "INPUT_UNKNOWN_NAME")


class ClassifyTest(unittest.TestCase):
    def setUp(self):
        self.adapter = Slot4AAdapter()

    def test_normal_classification(self):
        result = self.adapter.classify(make_observation())
        self.assertIs(result["return_correlated"], True)
        self.assertIs(result["return_proven"], False)
        self.assertEqual(result["a_out"], 0x44)
        self.assertEqual(result["x_out"], 0x55)
        self.assertEqual(result["y_out"], 0x66)
        self.assertEqual(result["p_out"], 0x21)
        self.assertIs(result["mpr_preserved"], True)
        self.assertEqual(result["ram_delta_bytes"], 2)
        self.assertIs(result["bram_changed"], False)
        self.assertIs(result["abort"], False)

    def test_exit_missing_yields_no_exit_evidence(self):
        result = self.adapter.classify(make_observation(exit=None))
        for field in ("a_out", "x_out", "y_out", "p_out", "mpr_preserved"):
            self.assertIsNone(result[field])
        self.assertIs(result["return_correlated"], False)
        self.assertEqual(result["ram_delta_bytes"], 2)

    def test_mpr_not_preserved(self):
        exit_state = make_state(mpr=(0x00,) * 8)
        result = self.adapter.classify(make_observation(exit=exit_state))
        self.assertIs(result["mpr_preserved"], False)

    def test_correlation_is_not_proof(self):
        correlated_only = self.adapter.classify(
            make_observation(returned=True, return_proven=False)
        )
        self.assertIs(correlated_only["return_correlated"], True)
        self.assertIs(correlated_only["return_proven"], False)

        neither = self.adapter.classify(
            make_observation(returned=False, return_proven=False)
        )
        self.assertIs(neither["return_correlated"], False)
        self.assertIs(neither["return_proven"], False)

    def test_proof_requires_the_returned_correlation(self):
        result = self.adapter.classify(
            make_observation(returned=False, return_proven=True)
        )
        self.assertIs(result["return_correlated"], False)
        self.assertIs(result["return_proven"], False)

    def test_bram_changed_is_boolean(self):
        result = self.adapter.classify(
            make_observation(bram_delta={0x1000: 1})
        )
        self.assertIs(result["bram_changed"], True)

    def test_abort_token_is_not_echoed(self):
        result = self.adapter.classify(
            make_observation(abort="BUDGET_EXCEEDED")
        )
        self.assertIs(result["abort"], True)
        self.assertNotIn("BUDGET_EXCEEDED", result.values())

    def test_ram_delta_bytes_counts_entries_only(self):
        result = self.adapter.classify(
            make_observation(ram_delta={0x2000: 1, 0x2001: 2, 0x2002: 3})
        )
        self.assertEqual(result["ram_delta_bytes"], 3)
        self.assertNotIn(0x2000, result.values())

    def test_refuses_invalid_ram_delta(self):
        for delta in ({0x2000: -1}, {0x2000: True}, {0x2000: "2"}):
            with self.subTest(delta=delta):
                with self.assertRaises(Refused) as caught:
                    self.adapter.classify(make_observation(ram_delta=delta))
                self.assertEqual(caught.exception.code, "OBSERVATION_INVALID")

    def test_refuses_non_observation(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.classify(object())
        self.assertEqual(caught.exception.code, "OBSERVATION_INVALID")

    def test_does_not_mutate_observation(self):
        ram_delta = {0x2000: 2}
        observation = make_observation(ram_delta=ram_delta)
        self.adapter.classify(observation)
        self.assertEqual(ram_delta, {0x2000: 2})
        self.assertEqual(observation.ram_delta, {0x2000: 2})


class ClassifyIdentityTest(unittest.TestCase):
    """CR-05: an observation must belong to THIS slot and entry point."""

    def setUp(self):
        self.adapter = Slot4AAdapter()

    def test_refuses_foreign_entry_slot(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.classify(make_observation(entry=make_state(slot=0x02)))
        self.assertEqual(caught.exception.code, "OBSERVATION_IDENTITY_MISMATCH")

    def test_refuses_foreign_entry_address(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.classify(make_observation(entry=make_state(entry=0xE100)))
        self.assertEqual(caught.exception.code, "OBSERVATION_IDENTITY_MISMATCH")

    def test_refuses_foreign_exit_slot(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.classify(make_observation(exit=make_state(slot=0x1D)))
        self.assertEqual(caught.exception.code, "OBSERVATION_IDENTITY_MISMATCH")

    def test_refuses_foreign_exit_address(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.classify(make_observation(exit=make_state(entry=0xE100)))
        self.assertEqual(caught.exception.code, "OBSERVATION_IDENTITY_MISMATCH")

    def test_refusal_does_not_echo_identity_values(self):
        with self.assertRaises(Refused) as caught:
            self.adapter.classify(make_observation(entry=make_state(slot=0x02)))
        message = str(caught.exception)
        self.assertEqual(message, "OBSERVATION_IDENTITY_MISMATCH")
        self.assertNotIn("2", message)
        self.assertNotIn("E0DE", message.upper())

    def test_accepts_matching_identity(self):
        result = self.adapter.classify(make_observation())
        self.assertIs(result["return_correlated"], True)


class ClassifyReturnProofTest(unittest.TestCase):
    """CR-05: correlation and executed-RTS proof stay distinct and fail closed."""

    def setUp(self):
        self.adapter = Slot4AAdapter()

    def test_no_exit_state_cannot_prove_return(self):
        result = self.adapter.classify(
            make_observation(exit=None, returned=True, return_proven=True)
        )
        self.assertIs(result["return_correlated"], False)
        self.assertIs(result["return_proven"], False)

    def test_no_exit_state_cannot_correlate_return(self):
        result = self.adapter.classify(
            make_observation(exit=None, returned=True, abort=None)
        )
        self.assertIs(result["return_correlated"], False)

    def test_abort_clears_correlation_and_proof(self):
        result = self.adapter.classify(
            make_observation(
                abort="BUDGET_EXCEEDED", returned=True, return_proven=True
            )
        )
        self.assertIs(result["return_correlated"], False)
        self.assertIs(result["return_proven"], False)
        self.assertIs(result["abort"], True)

    def test_correlation_without_proof_stays_correlation(self):
        result = self.adapter.classify(
            make_observation(returned=True, return_proven=False)
        )
        self.assertIs(result["return_correlated"], True)
        self.assertIs(result["return_proven"], False)

    def test_proof_requires_returned_proven_exit_and_no_abort(self):
        result = self.adapter.classify(
            make_observation(returned=True, return_proven=True)
        )
        self.assertIs(result["return_correlated"], True)
        self.assertIs(result["return_proven"], True)


class ClassifyIrqMaskTest(unittest.TestCase):
    """CR-05: P-register IRQ mask bit 0x04 must be maintained entry to exit."""

    def setUp(self):
        self.adapter = Slot4AAdapter()

    def test_maintained_mask_is_reported_and_safe(self):
        result = self.adapter.classify(
            make_observation(entry=make_state(p=0x24), exit=make_state(p=0x24))
        )
        self.assertIs(result["irq_mask_maintained"], True)
        self.assertIs(result["execution_safe"], True)

    def test_cleared_mask_is_reported_and_unsafe(self):
        result = self.adapter.classify(
            make_observation(entry=make_state(p=0x24), exit=make_state(p=0x20))
        )
        self.assertIs(result["irq_mask_maintained"], False)
        self.assertIs(result["execution_safe"], False)

    def test_newly_set_mask_is_also_a_break(self):
        result = self.adapter.classify(
            make_observation(entry=make_state(p=0x20), exit=make_state(p=0x24))
        )
        self.assertIs(result["irq_mask_maintained"], False)
        self.assertIs(result["execution_safe"], False)

    def test_no_exit_state_yields_no_mask_claim_and_is_unsafe(self):
        result = self.adapter.classify(make_observation(exit=None))
        self.assertIsNone(result["irq_mask_maintained"])
        self.assertIs(result["execution_safe"], False)

    def test_abort_is_unsafe_even_with_maintained_mask(self):
        result = self.adapter.classify(
            make_observation(entry=make_state(p=0x24), exit=make_state(p=0x24), abort="BUDGET")
        )
        self.assertIs(result["irq_mask_maintained"], True)
        self.assertIs(result["execution_safe"], False)

    def test_equal_unmasked_mask_is_unsafe(self):
        result = self.adapter.classify(
            make_observation(entry=make_state(p=0x20), exit=make_state(p=0x21))
        )
        self.assertIs(result["irq_mask_maintained"], True)
        self.assertIs(result["irq_masked"], False)
        self.assertIs(result["execution_safe"], False)

    def test_equal_masked_mask_is_safe(self):
        result = self.adapter.classify(
            make_observation(entry=make_state(p=0x24), exit=make_state(p=0x25))
        )
        self.assertIs(result["irq_mask_maintained"], True)
        self.assertIs(result["irq_masked"], True)
        self.assertIs(result["execution_safe"], True)

    def test_no_correlated_return_is_unsafe(self):
        result = self.adapter.classify(
            make_observation(
                entry=make_state(p=0x24),
                exit=make_state(p=0x24),
                returned=False,
            )
        )
        self.assertIs(result["return_correlated"], False)
        self.assertIs(result["execution_safe"], False)


class ClassifyMalformedObservationTest(unittest.TestCase):
    """CR05-03: malformed Observation fields fail closed with a fixed code."""

    def setUp(self):
        self.adapter = Slot4AAdapter()

    def assertRefused(self, **overrides):
        with self.assertRaises(Refused) as caught:
            self.adapter.classify(make_observation(**overrides))
        self.assertEqual(caught.exception.code, "OBSERVATION_INVALID")

    def test_refuses_non_entry_state_entry(self):
        for entry in (None, {"slot": SLOT}, object()):
            with self.subTest(entry=entry):
                self.assertRefused(entry=entry)

    def test_refuses_non_entry_state_exit(self):
        for exit_state in ("exit", 1, object()):
            with self.subTest(exit_state=exit_state):
                self.assertRefused(exit=exit_state)

    def test_refuses_non_mapping_deltas(self):
        for field in ("ram_delta", "bram_delta"):
            for value in (None, [], (), "delta", 3):
                with self.subTest(field=field, value=value):
                    self.assertRefused(**{field: value})

    def test_refuses_non_sequence_mmio_writes(self):
        for value in (None, 3, "mmio", {0x1000: 1}):
            with self.subTest(value=value):
                self.assertRefused(mmio_writes=value)

    def test_refuses_malformed_mmio_pairs(self):
        for pair in (
            (0x1000,),
            (0x1000, 1, 2),
            ("1000", 1),
            (0x1000, "1"),
            (True, 1),
            0x1000,
        ):
            with self.subTest(pair=pair):
                self.assertRefused(mmio_writes=(pair,))


if __name__ == "__main__":
    unittest.main()
