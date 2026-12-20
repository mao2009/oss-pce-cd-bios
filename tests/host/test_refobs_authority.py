"""Host-only tests for the approval-authority boundary and execution binding.

Issue #173 child #1289. Synthetic only: no test reads ``./rom``, executes a
reference callee or touches real BRAM. ``TestDoubleAuthority`` is a TEST DOUBLE
defined only in this file; it is not an approval source and is never ABI
evidence.
"""
import re
import sys
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import authority  # noqa: E402
from refobs.contract import Limits, Permit, Refused  # noqa: E402

SLOT = 2
ENTRY = 0xE006
ROM = "a" * 64
BRAM = "b" * 64
ORIGINAL = "c" * 64
ENVIRONMENT = "local-linux-x86_64"
CODE = re.compile(r"\A[A-Z][A-Z0-9_]*\Z")
_UNSET = object()


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def binding(**overrides):
    values = dict(
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return authority.ExecutionBinding(**values)


def permit_obj(**overrides):
    values = dict(
        permit_id="permit-test",
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        not_after=1e9,
        limits=Limits(),
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        save_data_protected=True,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return Permit(**values)


class IsolationDouble:
    """TEST DOUBLE: only the two pinned digests, never a file or a run."""

    def __init__(self, expected_image_sha256=BRAM, expected_original_sha256=ORIGINAL):
        self.expected_image_sha256 = expected_image_sha256
        self.expected_original_sha256 = expected_original_sha256


class TestDoubleAuthority:
    """TEST DOUBLE ONLY -- not an approval source and never ABI evidence.

    It stands in for a future trusted Owner-approval source so the remaining
    checks can be exercised. It is defined only in this test file.
    """

    def verify(self, binding_value):
        if not isinstance(binding_value, authority.ExecutionBinding):
            raise Refused("BINDING_MALFORMED")


class ExecutionBindingTests(unittest.TestCase):
    def assert_code(self, code, **overrides):
        with self.assertRaises(Refused) as caught:
            binding(**overrides)
        self.assertEqual(caught.exception.code, code)
        self.assertRegex(caught.exception.code, CODE)

    def test_valid_binding_records_every_field(self):
        value = binding()
        self.assertEqual(
            (
                value.slot,
                value.entry,
                value.run_id,
                value.rom_sha256,
                value.bram_image_sha256,
                value.environment_id,
            ),
            (SLOT, ENTRY, "run-1", ROM, BRAM, ENVIRONMENT),
        )

    def test_binding_is_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            binding().environment_id = "other-environment"

    def test_slot_must_be_a_non_negative_int(self):
        for value in (-1, True, "2", 2.0, None):
            with self.subTest(value=value):
                self.assert_code("BINDING_SLOT_INVALID", slot=value)

    def test_entry_must_be_a_16_bit_int(self):
        for value in (-1, 0x10000, True, "0", None):
            with self.subTest(value=value):
                self.assert_code("BINDING_ENTRY_INVALID", entry=value)

    def test_run_id_shape(self):
        for value in (None, "", "../escape", "run/1", "run 1", 5, "x" * 65):
            with self.subTest(value=value):
                self.assert_code("BINDING_RUN_ID_INVALID", run_id=value)

    def test_rom_sha256_is_canonical_lowercase_hex(self):
        for value in (None, "", "A" * 64, "g" * 64, "a" * 63, "a" * 65, 5):
            with self.subTest(value=value):
                self.assert_code("BINDING_ROM_SHA256_INVALID", rom_sha256=value)

    def test_bram_sha256_is_canonical_lowercase_hex(self):
        for value in (None, "", "B" * 64, "g" * 64, "b" * 63, "b" * 65, 5):
            with self.subTest(value=value):
                self.assert_code("BINDING_BRAM_SHA256_INVALID", bram_image_sha256=value)

    def test_environment_id_is_mandatory(self):
        for value in (None, ""):
            with self.subTest(value=value):
                self.assert_code("BINDING_ENVIRONMENT_ID_MISSING", environment_id=value)

    def test_environment_id_rejects_paths_and_non_tokens(self):
        for value in (
            "a/b",
            "a\\b",
            "../escape",
            ".",
            "..",
            "/tmp/environment",
            "environment\0",
            "environment with space",
            " environment",
            "environment\n",
            "x" * 129,
            5,
            b"environment",
        ):
            with self.subTest(value=value):
                self.assert_code("BINDING_ENVIRONMENT_ID_INVALID", environment_id=value)

    def test_environment_id_is_binding_identity_not_a_path(self):
        self.assertNotEqual(binding(), binding(environment_id="other-environment"))
        self.assertEqual(binding(), binding())
        self.assertNotIn("path", authority.ExecutionBinding.__dataclass_fields__)

    def test_invalid_fields_have_distinct_fixed_codes(self):
        codes = set()
        for overrides in (
            {"slot": -1},
            {"entry": -1},
            {"run_id": ""},
            {"rom_sha256": "A" * 64},
            {"bram_image_sha256": "A" * 64},
            {"environment_id": ""},
            {"environment_id": "a/b"},
        ):
            with self.assertRaises(Refused) as caught:
                binding(**overrides)
            codes.add(caught.exception.code)
        self.assertEqual(len(codes), 7)


class UnconfiguredAuthorityTests(unittest.TestCase):
    def test_default_authority_always_refuses_a_valid_binding(self):
        with self.assertRaises(Refused) as caught:
            authority.UnconfiguredAuthority().verify(binding())
        self.assertEqual(caught.exception.code, "TRUSTED_APPROVAL_UNAVAILABLE")
        self.assertRegex(caught.exception.code, CODE)

    def test_default_authority_refuses_malformed_input_too(self):
        instance = authority.UnconfiguredAuthority()
        for value in (None, object(), "binding"):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    instance.verify(value)
                self.assertEqual(caught.exception.code, "TRUSTED_APPROVAL_UNAVAILABLE")

    def test_no_constructor_argument_makes_it_trusted(self):
        variants = (
            ((True,), {}),
            ((), {"trusted": True}),
            ((), {"approved": True}),
            ((), {"authority": TestDoubleAuthority()}),
        )
        for args, kwargs in variants:
            with self.subTest(args=args, kwargs=tuple(kwargs)):
                with self.assertRaises(TypeError):
                    authority.UnconfiguredAuthority(*args, **kwargs)

    def test_no_static_flag_can_be_set(self):
        instance = authority.UnconfiguredAuthority()
        for name in ("trusted", "approved", "enabled", "configured"):
            with self.subTest(name=name):
                with self.assertRaises(AttributeError):
                    setattr(instance, name, True)
                self.assertFalse(hasattr(authority.UnconfiguredAuthority, name))

    def test_constructor_signature_has_no_parameters(self):
        import inspect

        self.assertEqual(
            tuple(inspect.signature(authority.UnconfiguredAuthority).parameters), ()
        )

    def test_both_authority_double_and_default_satisfy_the_protocol(self):
        self.assertIsInstance(
            authority.UnconfiguredAuthority(), authority.ApprovalAuthority
        )
        self.assertIsInstance(TestDoubleAuthority(), authority.ApprovalAuthority)

    def test_repeated_verification_never_succeeds(self):
        instance = authority.UnconfiguredAuthority()
        for _ in range(3):
            with self.assertRaises(Refused):
                instance.verify(binding())


class PermitBindingCheckTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.checker = authority.PermitBindingCheck(now=self.clock)
        self.permit = permit_obj()
        self.binding = binding()
        self.isolation = IsolationDouble()

    def assert_code(
        self, code, *, permit=_UNSET, binding_value=_UNSET, isolation=_UNSET
    ):
        arguments = dict(
            permit=self.permit if permit is _UNSET else permit,
            binding=self.binding if binding_value is _UNSET else binding_value,
            isolation=self.isolation if isolation is _UNSET else isolation,
        )
        with self.assertRaises(Refused) as caught:
            self.checker.check(**arguments)
        self.assertEqual(caught.exception.code, code)
        self.assertRegex(caught.exception.code, CODE)
        return caught.exception

    def test_valid_case_passes(self):
        self.assertIsNone(
            self.checker.check(self.permit, self.binding, self.isolation)
        )

    def test_now_must_be_callable(self):
        for value in (None, 0, "now"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    authority.PermitBindingCheck(now=value)
        with self.assertRaises(TypeError):
            authority.PermitBindingCheck()

    def test_non_permit_refuses(self):
        for value in (None, object(), {"permit_id": "x"}, "permit"):
            with self.subTest(value=value):
                self.assert_code("BINDING_PERMIT_MALFORMED", permit=value)

    def test_non_binding_refuses(self):
        for value in (None, object(), "binding"):
            with self.subTest(value=value):
                self.assert_code("BINDING_MALFORMED", binding_value=value)

    def test_permit_binding_mismatches_refuse_distinctly(self):
        cases = (
            (permit_obj(slot=SLOT + 1), "BINDING_SLOT_MISMATCH"),
            (permit_obj(entry=ENTRY + 1), "BINDING_ENTRY_MISMATCH"),
            (permit_obj(run_id="run-2"), "BINDING_RUN_MISMATCH"),
            (permit_obj(rom_sha256="d" * 64), "BINDING_ROM_SHA256_MISMATCH"),
            (permit_obj(bram_image_sha256="d" * 64), "BINDING_BRAM_SHA256_MISMATCH"),
        )
        codes = set()
        for bad_permit, code in cases:
            with self.subTest(code=code):
                self.assert_code(code, permit=bad_permit)
                codes.add(code)
        self.assertEqual(len(codes), len(cases))

    def test_isolation_image_must_match_permit_bram(self):
        self.assert_code(
            "BINDING_ISOLATION_IMAGE_MISMATCH",
            isolation=IsolationDouble(expected_image_sha256="d" * 64),
        )

    def test_isolation_original_must_be_pinned(self):
        for value in (None, "", "c" * 63, "C" * 64, 5, "g" * 64):
            with self.subTest(value=value):
                self.assert_code(
                    "BINDING_ISOLATION_ORIGINAL_UNPINNED",
                    isolation=IsolationDouble(expected_original_sha256=value),
                )

    def test_malformed_isolation_refuses(self):
        for value in (None, object(), "isolation"):
            with self.subTest(value=value):
                self.assert_code("BINDING_ISOLATION_MALFORMED", isolation=value)

    def test_save_data_must_be_protected(self):
        for value in (False, None, 1, "yes"):
            with self.subTest(value=value):
                self.assert_code(
                    "BINDING_SAVE_DATA_NOT_PROTECTED",
                    permit=permit_obj(save_data_protected=value),
                )

    def test_expired_permit_refuses_and_future_permit_passes(self):
        for not_after in (self.clock.now, self.clock.now - 1):
            with self.subTest(not_after=not_after):
                self.assert_code(
                    "BINDING_PERMIT_EXPIRED", permit=permit_obj(not_after=not_after)
                )
        self.checker.check(
            permit_obj(not_after=self.clock.now + 0.001),
            self.binding,
            self.isolation,
        )

    def test_not_after_must_be_a_finite_number(self):
        for value in ("soon", float("nan"), float("inf"), True, None):
            with self.subTest(value=value):
                self.assert_code(
                    "BINDING_PERMIT_NOT_AFTER_INVALID",
                    permit=permit_obj(not_after=value),
                )

    def test_limits_must_be_a_limits(self):
        for value in (None, object(), {"max_calls": 1}, 5):
            with self.subTest(value=value):
                self.assert_code(
                    "BINDING_LIMITS_INVALID", permit=permit_obj(limits=value)
                )

    def test_earlier_checks_win(self):
        self.assert_code(
            "BINDING_PERMIT_MALFORMED",
            permit=object(),
            binding_value=object(),
            isolation=None,
        )
        self.assert_code(
            "BINDING_SLOT_MISMATCH",
            permit=permit_obj(slot=SLOT + 1, not_after=0.0, limits=object()),
        )
        self.assert_code(
            "BINDING_ISOLATION_IMAGE_MISMATCH",
            permit=permit_obj(not_after=0.0),
            isolation=IsolationDouble(expected_image_sha256="d" * 64),
        )
        self.assert_code(
            "BINDING_SAVE_DATA_NOT_PROTECTED",
            permit=permit_obj(save_data_protected=False, not_after=0.0, limits=object()),
        )
        self.assert_code(
            "BINDING_PERMIT_EXPIRED",
            permit=permit_obj(not_after=0.0, limits=object()),
        )

    def test_environment_id_must_match_the_permit(self):
        # A permit is bound to one execution environment: diverting it refuses.
        other = binding(environment_id="other-environment")
        self.assertNotEqual(other, self.binding)
        self.checker.check(self.permit, self.binding, self.isolation)
        with self.assertRaises(Refused) as caught:
            self.checker.check(self.permit, other, self.isolation)
        self.assertEqual(caught.exception.code, "BINDING_ENVIRONMENT_MISMATCH")

    def test_environment_id_is_never_opened_as_a_path(self):
        with mock.patch(
            "builtins.open", side_effect=AssertionError("no file access")
        ), mock.patch("os.stat", side_effect=AssertionError("no path access")):
            self.checker.check(
                self.permit,
                binding(environment_id=ENVIRONMENT),
                self.isolation,
            )

    def test_authority_double_can_pass_while_default_authority_refuses(self):
        TestDoubleAuthority().verify(self.binding)
        with self.assertRaises(Refused) as caught:
            authority.UnconfiguredAuthority().verify(self.binding)
        self.assertEqual(caught.exception.code, "TRUSTED_APPROVAL_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
