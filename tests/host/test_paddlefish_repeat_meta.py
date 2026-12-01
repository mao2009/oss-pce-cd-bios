"""Paddlefish W11: host-only Tier1 repeat-call / metamorphic pins.

Host-only. No emulator, no BIOS, no ROM, no build, no Geargrafx core,
no reference JSR, no commercial media, and no private ``./rom/`` input
is read, executed, or required. All records below are synthetic dicts
constructed in-process. Real-core / commercial behaviour is NOT_RUN
here; the only claim is determinism hygiene of the synthetic observer:

* repeat-call: the same synthetic input judged twice yields the same
  (verdict, detail) -- no hidden global state, no RNG inside the judge.
* interleave-reset: a normal/abnormal interleave returns to a known
  state -- an abnormal record never poisons the next normal verdict,
  and an explicit session reset restores the exact KNOWN_STATE.
* cold/warm equality: cold and warm synthetic records carrying the
  same payload observe the same verdict; only the cycle label differs.

Fixed seed: FIXED_SEED = 20261130. The generated corpus is derived
solely from ``random.Random(FIXED_SEED)`` and is asserted byte-identical
on regeneration. No wall-clock, no os.urandom, no unseeded random.
"""

import copy
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import mpr1_stack_contract as C  # noqa: E402


# Fixed seed recorded for the generated corpus. Do not change without
# updating test_fixed_seed_is_recorded.
FIXED_SEED = 20261130
CORPUS_SIZE = 64

KNOWN_STATE = {"pending": 0, "last_verdict": None}


def _judge_stack(mpr1):
    """Pure synthetic stack-bank verdict under test."""
    return C.check_stack_bank(mpr1)


def _judge_init(measured_reset, recorded_value, index):
    """Pure synthetic init-state verdict under test."""
    return C.check_initial_state(measured_reset, recorded_value, index)


def _observer_payload(record):
    """Payload projection: everything the observer may read except cycle."""
    return {
        "mpr1": record["mpr1"],
        "measured_reset": record["measured_reset"],
        "init_value": record["init_value"],
        "init_index": record["init_index"],
    }


def _observe(record):
    """Cold/warm observer: verdict depends on payload only, never on cycle.

    Returns (stack_verdict, init_verdict). The cycle label is checked
    separately by the pair gate; it must not leak into the verdict.
    """
    payload = _observer_payload(record)
    stack_verdict, _ = _judge_stack(payload["mpr1"])
    init_verdict, _ = _judge_init(
        payload["measured_reset"], payload["init_value"], payload["init_index"]
    )
    return (stack_verdict, init_verdict)


def _judge_pair_cold_warm(cold, warm):
    """Cold/warm pair gate: separate records, correct labels, both PASS."""
    if cold is warm:
        return C.BLOCKED, "single record reused for both cycles"
    if cold.get("cycle") != "cold" or warm.get("cycle") != "warm":
        return C.BLOCKED, "cycle labels missing or swapped"
    if _observer_payload(cold) != _observer_payload(warm):
        return C.BLOCKED, "payloads differ: not a cold/warm equality pair"
    cold_obs = _observe(cold)
    warm_obs = _observe(warm)
    if cold_obs != warm_obs:
        return C.FAIL, "cold/warm observer mismatch on equal payload"
    if cold_obs != (C.PASS, C.PASS):
        return C.FAIL, "equal payload does not pass: %r" % (cold_obs,)
    return C.PASS, "cold and warm observe equal PASS on equal payload"


class RepeatSession:
    """Minimal stateful wrapper: proves explicit reset returns to known state."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.pending = KNOWN_STATE["pending"]
        self.last_verdict = KNOWN_STATE["last_verdict"]

    def state(self):
        return {"pending": self.pending, "last_verdict": self.last_verdict}

    def judge_stack(self, mpr1):
        verdict, detail = _judge_stack(mpr1)
        self.last_verdict = verdict
        # Abnormal input parks exactly one pending unit; a normal PASS
        # input drains it. The judge itself stays pure: pending only
        # records history, never changes the next verdict.
        if verdict != C.PASS:
            self.pending = 1
        else:
            self.pending = 0
        return verdict, detail


def _synthetic_corpus(seed=FIXED_SEED, size=CORPUS_SIZE):
    """Deterministic synthetic corpus from a fixed seed only."""
    rng = random.Random(seed)
    mpr1_choices = [0xF8, 0xF8, 0xFF, 0x00, 0xF7, 0x7F, "F8", None, True, 0x1FF]
    init_choices = [0xF8, 0xF8, 0xFF, 0x00, None, "F8", True, 0x1FF]
    index_choices = [0, 0, 0, 1, 2, 7, None, "0", True]
    reset_choices = [None, 0x00, 0xFF, 0xF8, "garbage"]
    corpus = []
    for i in range(size):
        corpus.append(
            {
                "id": "syn-%03d" % i,
                "mpr1": rng.choice(mpr1_choices),
                "measured_reset": rng.choice(reset_choices),
                "init_value": rng.choice(init_choices),
                "init_index": rng.choice(index_choices),
                "cycle": rng.choice(["cold", "warm"]),
            }
        )
    return corpus


def _normal_record(cycle="cold"):
    return {
        "mpr1": 0xF8,
        "measured_reset": None,
        "init_value": 0xF8,
        "init_index": 0,
        "cycle": cycle,
    }


def _abnormal_record(cycle="cold"):
    return {
        "mpr1": 0xFF,
        "measured_reset": 0xFF,
        "init_value": 0x00,
        "init_index": 3,
        "cycle": cycle,
    }


class RepeatDeterminismTests(unittest.TestCase):
    def test_same_allow_mpr1_twice_same_verdict(self):
        first = _judge_stack(0xF8)
        second = _judge_stack(0xF8)
        self.assertEqual(first, second)
        self.assertEqual(first[0], C.PASS)

    def test_same_deny_mpr1_twice_same_verdict(self):
        first = _judge_stack(0xFF)
        second = _judge_stack(0xFF)
        self.assertEqual(first, second)
        self.assertEqual(first[0], C.FAIL)

    def test_same_init_pass_twice_same_verdict(self):
        first = _judge_init(None, 0xF8, 0)
        second = _judge_init(None, 0xF8, 0)
        self.assertEqual(first, second)
        self.assertEqual(first[0], C.PASS)

    def test_same_init_fail_twice_same_verdict(self):
        first = _judge_init(None, 0xFF, 0)
        second = _judge_init(None, 0xFF, 0)
        self.assertEqual(first, second)
        self.assertEqual(first[0], C.FAIL)

    def test_same_blocked_twice_same_verdict(self):
        first = _judge_stack("F8")
        second = _judge_stack("F8")
        self.assertEqual(first, second)
        self.assertEqual(first[0], C.BLOCKED)

    def test_same_blocked_init_twice_same_verdict(self):
        first = _judge_init(None, None, 0)
        second = _judge_init(None, None, 0)
        self.assertEqual(first, second)
        self.assertEqual(first[0], C.BLOCKED)

    def test_corpus_repeat_same_verdict_all(self):
        corpus = _synthetic_corpus()
        self.assertEqual(len(corpus), CORPUS_SIZE)
        for record in corpus:
            with self.subTest(id=record["id"]):
                first_s = _judge_stack(record["mpr1"])
                second_s = _judge_stack(record["mpr1"])
                self.assertEqual(first_s, second_s)
                first_i = _judge_init(
                    record["measured_reset"],
                    record["init_value"],
                    record["init_index"],
                )
                second_i = _judge_init(
                    record["measured_reset"],
                    record["init_value"],
                    record["init_index"],
                )
                self.assertEqual(first_i, second_i)

    def test_corpus_repeat_detail_identical(self):
        corpus = _synthetic_corpus()
        for record in corpus:
            with self.subTest(id=record["id"]):
                self.assertEqual(
                    _judge_stack(record["mpr1"])[1],
                    _judge_stack(record["mpr1"])[1],
                )
                self.assertEqual(
                    _judge_init(
                        record["measured_reset"],
                        record["init_value"],
                        record["init_index"],
                    )[1],
                    _judge_init(
                        record["measured_reset"],
                        record["init_value"],
                        record["init_index"],
                    )[1],
                )

    def test_repeat_after_deepcopy_equal(self):
        record = _normal_record()
        clone = copy.deepcopy(record)
        self.assertEqual(_observe(record), _observe(clone))

    def test_repeat_does_not_mutate_input(self):
        record = _normal_record()
        before = copy.deepcopy(record)
        _observe(record)
        _judge_stack(record["mpr1"])
        _judge_init(record["measured_reset"], record["init_value"], record["init_index"])
        self.assertEqual(record, before)

    def test_observe_repeat_stable_over_corpus(self):
        corpus = _synthetic_corpus()
        for record in corpus:
            with self.subTest(id=record["id"]):
                self.assertEqual(_observe(record), _observe(copy.deepcopy(record)))


class InterleaveResetTests(unittest.TestCase):
    def test_normal_abnormal_normal_returns_to_pass(self):
        session = RepeatSession()
        self.assertEqual(session.judge_stack(0xF8)[0], C.PASS)
        self.assertEqual(session.judge_stack(0xFF)[0], C.FAIL)
        session.reset()
        self.assertEqual(session.state(), KNOWN_STATE)
        self.assertEqual(session.judge_stack(0xF8)[0], C.PASS)

    def test_abnormal_normal_abnormal_sequence(self):
        session = RepeatSession()
        self.assertEqual(session.judge_stack(0xFF)[0], C.FAIL)
        self.assertEqual(session.judge_stack(0xF8)[0], C.PASS)
        self.assertEqual(session.judge_stack(0x00)[0], C.FAIL)

    def test_abnormal_does_not_poison_next_normal_stack(self):
        self.assertEqual(_judge_stack(0xFF)[0], C.FAIL)
        self.assertEqual(_judge_stack(0xF8)[0], C.PASS)

    def test_abnormal_does_not_poison_next_normal_init(self):
        self.assertEqual(_judge_init(None, 0x00, 0)[0], C.FAIL)
        self.assertEqual(_judge_init(None, 0xF8, 0)[0], C.PASS)

    def test_blocked_does_not_poison_next_pass(self):
        self.assertEqual(_judge_stack("F8")[0], C.BLOCKED)
        self.assertEqual(_judge_stack(0xF8)[0], C.PASS)
        self.assertEqual(_judge_init(None, None, 0)[0], C.BLOCKED)
        self.assertEqual(_judge_init(None, 0xF8, 0)[0], C.PASS)

    def test_session_reset_restores_known_state(self):
        session = RepeatSession()
        session.judge_stack(0xFF)
        self.assertNotEqual(session.state(), KNOWN_STATE)
        session.reset()
        self.assertEqual(session.state(), KNOWN_STATE)
        self.assertEqual(session.pending, 0)
        self.assertIsNone(session.last_verdict)

    def test_session_reset_is_idempotent(self):
        session = RepeatSession()
        session.reset()
        first = session.state()
        session.reset()
        self.assertEqual(session.state(), first)
        self.assertEqual(first, KNOWN_STATE)

    def test_session_initial_state_is_known(self):
        session = RepeatSession()
        self.assertEqual(session.state(), KNOWN_STATE)

    def test_interleaved_corpus_with_reset_each_time(self):
        corpus = _synthetic_corpus()
        session = RepeatSession()
        for record in corpus:
            with self.subTest(id=record["id"]):
                session.reset()
                self.assertEqual(session.state(), KNOWN_STATE)
                verdict, _ = session.judge_stack(record["mpr1"])
                self.assertEqual(verdict, _judge_stack(record["mpr1"])[0])
        session.reset()
        self.assertEqual(session.state(), KNOWN_STATE)

    def test_pure_judge_stateless_without_session(self):
        # Pure judge needs no reset: interleaved abnormal/normal still exact.
        sequence = [0xF8, 0xFF, "F8", 0xF8, None, 0xF8, 0x00, 0xF8]
        expected = [_judge_stack(v) for v in sequence]
        actual = [_judge_stack(v) for v in sequence]
        self.assertEqual(actual, expected)
        self.assertEqual(actual[0][0], C.PASS)
        self.assertEqual(actual[3][0], C.PASS)

    def test_normal_abnormal_interleave_init(self):
        normals = [_judge_init(None, 0xF8, 0) for _ in range(3)]
        self.assertTrue(all(v == C.PASS for v, _ in normals))
        abnormals = [_judge_init(None, 0x00, 3) for _ in range(3)]
        self.assertTrue(all(v == C.FAIL for v, _ in abnormals))
        self.assertEqual(_judge_init(None, 0xF8, 0)[0], C.PASS)


class ColdWarmEqualityTests(unittest.TestCase):
    def test_cold_warm_same_payload_same_stack_verdict(self):
        cold = _normal_record("cold")
        warm = _normal_record("warm")
        self.assertEqual(_judge_stack(cold["mpr1"]), _judge_stack(warm["mpr1"]))

    def test_cold_warm_same_payload_same_init_verdict(self):
        cold = _normal_record("cold")
        warm = _normal_record("warm")
        self.assertEqual(_observe(cold), _observe(warm))
        self.assertEqual(_observe(cold), (C.PASS, C.PASS))

    def test_cold_warm_equality_over_corpus_payloads(self):
        corpus = _synthetic_corpus()
        checked = 0
        for record in corpus:
            payload = _observer_payload(record)
            cold = dict(payload, cycle="cold")
            warm = dict(payload, cycle="warm")
            with self.subTest(id=record["id"]):
                self.assertEqual(_observe(cold), _observe(warm))
                checked += 1
        self.assertEqual(checked, CORPUS_SIZE)

    def test_cycle_label_does_not_change_payload_verdict(self):
        record = _abnormal_record("cold")
        twin = dict(_observer_payload(record), cycle="warm")
        self.assertEqual(_observe(record), _observe(twin))
        self.assertNotEqual(_observe(record), (C.PASS, C.PASS))

    def test_pair_gate_passes_on_equal_pass_payload(self):
        cold = _normal_record("cold")
        warm = _normal_record("warm")
        self.assertEqual(_judge_pair_cold_warm(cold, warm)[0], C.PASS)

    def test_pair_gate_blocks_shared_record_reuse(self):
        shared = _normal_record("cold")
        self.assertEqual(_judge_pair_cold_warm(shared, shared)[0], C.BLOCKED)

    def test_pair_gate_blocks_swapped_labels(self):
        cold = _normal_record("warm")
        warm = _normal_record("cold")
        self.assertEqual(_judge_pair_cold_warm(cold, warm)[0], C.BLOCKED)

    def test_pair_gate_blocks_differing_payloads(self):
        cold = _normal_record("cold")
        warm = _abnormal_record("warm")
        self.assertEqual(_judge_pair_cold_warm(cold, warm)[0], C.BLOCKED)

    def test_pair_gate_fails_when_equal_payload_not_pass(self):
        cold = _abnormal_record("cold")
        warm = _abnormal_record("warm")
        verdict, _ = _judge_pair_cold_warm(cold, warm)
        self.assertNotEqual(verdict, C.PASS)


class SeedCorpusTests(unittest.TestCase):
    def test_fixed_seed_is_recorded(self):
        self.assertEqual(FIXED_SEED, 20261130)
        self.assertEqual(CORPUS_SIZE, 64)

    def test_corpus_regeneration_identical(self):
        first = _synthetic_corpus()
        second = _synthetic_corpus()
        self.assertEqual(first, second)

    def test_corpus_regeneration_with_explicit_seed_identical(self):
        self.assertEqual(
            _synthetic_corpus(seed=FIXED_SEED),
            _synthetic_corpus(seed=FIXED_SEED),
        )

    def test_corpus_covers_allow_deny_and_blocked(self):
        corpus = _synthetic_corpus()
        verdicts = {_judge_stack(r["mpr1"])[0] for r in corpus}
        self.assertIn(C.PASS, verdicts)
        self.assertIn(C.FAIL, verdicts)
        self.assertIn(C.BLOCKED, verdicts)


if __name__ == "__main__":
    unittest.main()
