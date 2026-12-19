"""Host-model tests for the $4A reference-observation adapter (Lane A).

These tests use synthetic observations only. They check description,
input validation, one-variable planning and sanitized classification; they are
not ABI evidence and never execute a reference BIOS.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.refobs.contract import (  # noqa: E402
    Adapter,
    EntryState,
    Observation,
    Refused,
)
from tools.refobs.slots.slot_4a import (  # noqa: E402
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
        self.assertEqual(result["ram_written_bytes"], 3)
        self.assertIs(result["bram_changed"], False)
        self.assertIs(result["abort"], False)

    def test_exit_missing_yields_no_exit_evidence(self):
        result = self.adapter.classify(make_observation(exit=None))
        for field in ("a_out", "x_out", "y_out", "p_out", "mpr_preserved"):
            self.assertIsNone(result[field])
        self.assertIs(result["return_correlated"], True)
        self.assertEqual(result["ram_written_bytes"], 3)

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

    def test_proven_flag_is_reported_not_inferred(self):
        result = self.adapter.classify(
            make_observation(returned=False, return_proven=True)
        )
        self.assertIs(result["return_correlated"], False)
        self.assertIs(result["return_proven"], True)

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

    def test_ram_written_bytes_counts_deltas_only(self):
        result = self.adapter.classify(
            make_observation(ram_delta={0x2000: 1, 0x2001: 2, 0x2002: 3})
        )
        self.assertEqual(result["ram_written_bytes"], 6)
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


if __name__ == "__main__":
    unittest.main()
