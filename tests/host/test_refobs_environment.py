"""Host-only tests for environment-identity evidence (Issues #1297/#1230/#1306).

Synthetic only: a fake evidence provider, hand-made evidence records and fixed
digests. No test reads ``./rom``, runs an emulator, executes a reference callee
or touches real save data. A synthetic measurement is never evidence about a
real machine.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import environment as env  # noqa: E402
from refobs.contract import Refused  # noqa: E402

ENVIRONMENT = "local-linux-x86_64"
OTHER_ENVIRONMENT = "other-linux-x86_64"
DIGEST = "a" * 64


def make_evidence(kind, *, environment=ENVIRONMENT, source="test-point",
                  digest=DIGEST):
    return env.EnvironmentEvidence(
        environment_id=environment,
        kind=kind,
        source=source,
        digest=digest,
    )


class FakeProvider:
    """Caller-supplied provider double: answers per hazard, may raise."""

    def __init__(self, answers=None, *, error=None):
        self.answers = dict(answers or {})
        self.error = error
        self.calls = []

    def evidence_for(self, *, environment_id, hazard):
        self.calls.append((environment_id, hazard))
        if self.error is not None:
            raise self.error
        return self.answers.get(hazard, ())


class EnvironmentEvidenceRecordTests(unittest.TestCase):
    def test_a_valid_record_keeps_every_field(self):
        record = make_evidence(env.HOST_IDENTITY_DECLARED)
        self.assertEqual(record.environment_id, ENVIRONMENT)
        self.assertEqual(record.kind, env.HOST_IDENTITY_DECLARED)
        self.assertEqual(record.source, "test-point")
        self.assertEqual(record.digest, DIGEST)

    def test_every_field_is_strictly_validated(self):
        base = dict(
            environment_id=ENVIRONMENT,
            kind=env.HARDWARE_MEASUREMENT,
            source="test-point",
            digest=DIGEST,
        )
        cases = (
            dict(environment_id=""),
            dict(environment_id="../etc/passwd"),
            dict(environment_id=7),
            dict(kind="ATTESTED"),
            dict(kind=None),
            dict(source=""),
            dict(source="bad source"),
            dict(source=5),
            dict(digest=""),
            dict(digest="A" * 64),
            dict(digest="a" * 63),
            dict(digest=b"a" * 64),
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(Refused) as caught:
                    env.EnvironmentEvidence(**{**base, **overrides})
                self.assertEqual(caught.exception.code, env.ENVIRONMENT_EVIDENCE_INVALID)

    def test_a_subclass_with_another_field_set_is_refused(self):
        class Extra(env.EnvironmentEvidence):
            pass

        with self.assertRaises(Refused) as caught:
            Extra(
                environment_id=ENVIRONMENT,
                kind=env.HARDWARE_MEASUREMENT,
                source="test-point",
                digest=DIGEST,
            )
        self.assertEqual(caught.exception.code, env.ENVIRONMENT_EVIDENCE_INVALID)

    def test_only_a_hardware_measurement_is_integrity_evidence(self):
        self.assertTrue(
            make_evidence(env.HARDWARE_MEASUREMENT).proves_environment_integrity
        )
        self.assertFalse(
            make_evidence(env.HOST_IDENTITY_DECLARED).proves_environment_integrity
        )
        self.assertFalse(
            make_evidence(env.SECRET_POSSESSION).proves_environment_integrity
        )

    def test_kind_ceilings_are_explicit(self):
        self.assertIsNone(env.integrity_ceiling(env.SECRET_POSSESSION))
        self.assertEqual(env.integrity_ceiling(env.HOST_IDENTITY_DECLARED), env.PARTIAL)
        self.assertEqual(env.integrity_ceiling(env.HARDWARE_MEASUREMENT), env.CONTROLLED)
        with self.assertRaises(Refused):
            env.integrity_ceiling("ATTESTED")

    def test_hazard_refusal_codes_are_fixed(self):
        self.assertIsNone(env.hazard_refusal(env.HAZARD_H4, env.CONTROLLED))
        self.assertEqual(
            env.hazard_refusal(env.HAZARD_H4, env.PARTIAL), "ENVIRONMENT_H4_PARTIAL"
        )
        self.assertEqual(
            env.hazard_refusal(env.HAZARD_H5, env.UNCONTROLLED),
            "ENVIRONMENT_H5_UNCONTROLLED",
        )
        with self.assertRaises(Refused):
            env.hazard_refusal("H1", env.CONTROLLED)


class AssessmentTests(unittest.TestCase):
    def assess(self, answers=None, *, error=None, environment=ENVIRONMENT,
               provider=None):
        if provider is None:
            provider = FakeProvider(answers, error=error)
        return env.assess(environment_id=environment, provider=provider)

    def test_no_evidence_is_uncontrolled_and_refused(self):
        assessment = self.assess()
        self.assertEqual(assessment.status(env.HAZARD_H4), env.UNCONTROLLED)
        self.assertEqual(assessment.status(env.HAZARD_H5), env.UNCONTROLLED)
        self.assertFalse(assessment.all_controlled)
        self.assertEqual(
            assessment.refusals(),
            ("ENVIRONMENT_H4_UNCONTROLLED", "ENVIRONMENT_H5_UNCONTROLLED"),
        )
        with self.assertRaises(Refused) as caught:
            assessment.require_controlled()
        self.assertEqual(caught.exception.code, "ENVIRONMENT_H4_UNCONTROLLED")

    def test_the_provider_is_asked_once_per_hazard(self):
        provider = FakeProvider()
        env.assess(environment_id=ENVIRONMENT, provider=provider)
        self.assertEqual(
            provider.calls,
            [(ENVIRONMENT, env.HAZARD_H4), (ENVIRONMENT, env.HAZARD_H5)],
        )

    def test_a_missing_provider_fails_closed(self):
        assessment = env.assess(environment_id=ENVIRONMENT, provider=None)
        for hazard in env.HAZARDS:
            self.assertEqual(assessment.status(hazard), env.UNCONTROLLED)
        self.assertEqual(
            assessment.refusals(),
            (env.ENVIRONMENT_PROVIDER_UNAVAILABLE,) * 2,
        )

    def test_a_provider_without_the_protocol_method_fails_closed(self):
        assessment = self.assess(provider=object())
        self.assertEqual(assessment.status(env.HAZARD_H4), env.UNCONTROLLED)
        self.assertEqual(
            assessment.refusals()[0], env.ENVIRONMENT_PROVIDER_UNAVAILABLE
        )

    def test_a_raising_provider_fails_closed(self):
        assessment = self.assess(error=RuntimeError("provider failure"))
        self.assertEqual(assessment.status(env.HAZARD_H4), env.UNCONTROLLED)
        self.assertEqual(assessment.status(env.HAZARD_H5), env.UNCONTROLLED)
        self.assertEqual(
            assessment.refusals(),
            (env.ENVIRONMENT_PROVIDER_UNAVAILABLE,) * 2,
        )

    def test_a_non_iterable_answer_fails_closed(self):
        for answer in (5, None, "evidence", b"evidence"):
            with self.subTest(answer=answer):
                assessment = self.assess({env.HAZARD_H4: answer})
                self.assertEqual(assessment.status(env.HAZARD_H4), env.UNCONTROLLED)
                self.assertEqual(
                    assessment.refusals()[0], env.ENVIRONMENT_PROVIDER_UNAVAILABLE
                )

    def test_one_malformed_item_invalidates_the_whole_batch(self):
        answers = {
            env.HAZARD_H4: (make_evidence(env.HARDWARE_MEASUREMENT), "junk"),
        }
        assessment = self.assess(answers)
        # A measurement was present, but a misbehaving provider is not
        # partially trusted.
        self.assertEqual(assessment.status(env.HAZARD_H4), env.UNCONTROLLED)
        self.assertEqual(
            assessment.refusals()[0], env.ENVIRONMENT_EVIDENCE_INVALID
        )

    def test_evidence_for_another_environment_never_promotes(self):
        answers = {
            env.HAZARD_H4: (
                make_evidence(env.HARDWARE_MEASUREMENT, environment=OTHER_ENVIRONMENT),
            ),
        }
        assessment = self.assess(answers)
        self.assertEqual(assessment.status(env.HAZARD_H4), env.UNCONTROLLED)
        self.assertEqual(
            assessment.refusals()[0], env.ENVIRONMENT_EVIDENCE_FOREIGN
        )

    def test_secret_possession_never_controls_a_hazard(self):
        answers = {hazard: (make_evidence(env.SECRET_POSSESSION),)
                   for hazard in env.HAZARDS}
        assessment = self.assess(answers)
        for hazard in env.HAZARDS:
            self.assertEqual(assessment.status(hazard), env.UNCONTROLLED)
        self.assertFalse(assessment.all_controlled)
        self.assertEqual(
            assessment.refusals(),
            ("ENVIRONMENT_H4_UNCONTROLLED", "ENVIRONMENT_H5_UNCONTROLLED"),
        )

    def test_a_declared_host_identity_is_at_most_partial(self):
        cases = (
            (env.HOST_IDENTITY_DECLARED,),
            (env.HOST_IDENTITY_DECLARED, env.SECRET_POSSESSION),
            (env.HOST_IDENTITY_DECLARED, env.HOST_IDENTITY_DECLARED),
        )
        for kinds in cases:
            with self.subTest(kinds=kinds):
                answers = {hazard: tuple(make_evidence(kind) for kind in kinds)
                           for hazard in env.HAZARDS}
                assessment = self.assess(answers)
                for hazard in env.HAZARDS:
                    self.assertEqual(assessment.status(hazard), env.PARTIAL)
                    self.assertNotEqual(assessment.status(hazard), env.CONTROLLED)
                with self.assertRaises(Refused) as caught:
                    assessment.require_controlled()
                self.assertEqual(caught.exception.code, "ENVIRONMENT_H4_PARTIAL")

    def test_a_hardware_measurement_can_reach_controlled(self):
        answers = {hazard: (make_evidence(env.HARDWARE_MEASUREMENT),)
                   for hazard in env.HAZARDS}
        assessment = self.assess(answers)
        for hazard in env.HAZARDS:
            self.assertEqual(assessment.status(hazard), env.CONTROLLED)
        self.assertTrue(assessment.all_controlled)
        self.assertEqual(assessment.refusals(), ())
        self.assertTrue(assessment.require_controlled())

    def test_a_measurement_for_one_hazard_does_not_control_the_other(self):
        assessment = self.assess({
            env.HAZARD_H4: (make_evidence(env.HARDWARE_MEASUREMENT),),
        })
        self.assertEqual(assessment.status(env.HAZARD_H4), env.CONTROLLED)
        self.assertEqual(assessment.status(env.HAZARD_H5), env.UNCONTROLLED)
        self.assertFalse(assessment.all_controlled)
        self.assertEqual(assessment.refusals(), ("ENVIRONMENT_H5_UNCONTROLLED",))

    def test_an_unbounded_evidence_stream_is_refused(self):
        too_many = tuple(
            make_evidence(env.HARDWARE_MEASUREMENT, digest="%064x" % index)
            for index in range(env.MAX_EVIDENCE_PER_HAZARD + 1)
        )
        assessment = self.assess({env.HAZARD_H4: too_many})
        self.assertEqual(assessment.status(env.HAZARD_H4), env.UNCONTROLLED)
        self.assertEqual(
            assessment.refusals()[0], env.ENVIRONMENT_EVIDENCE_INVALID
        )

    def test_an_invalid_environment_id_is_refused(self):
        for bad in ("", "../env", 7, None):
            with self.subTest(bad=bad):
                with self.assertRaises(Refused) as caught:
                    self.assess(environment=bad)
                self.assertEqual(caught.exception.code, env.ENVIRONMENT_ID_INVALID)

    def test_the_report_has_fixed_keys_and_no_raw_digest(self):
        answers = {env.HAZARD_H4: (make_evidence(env.HARDWARE_MEASUREMENT),)}
        report = self.assess(answers).report()
        self.assertEqual(
            set(report),
            {"environment_id", "hazards", "all_controlled", "genuine_launch_refusals"},
        )
        for hazard_report in report["hazards"]:
            self.assertEqual(
                set(hazard_report),
                {"hazard", "status", "evidence", "evidence_kinds", "refusal"},
            )
        self.assertNotIn(DIGEST, repr(report))


if __name__ == "__main__":
    unittest.main()
