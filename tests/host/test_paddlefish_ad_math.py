"""Wave3 W6 (writer, isolated): ADPCM slot guards ($10-$17 UNKNOWN pins) + MATH div-zero safety.

Host-only Tier1. No ROM, no emulator, no build, no merge, no reference JSR,
no commercial-media access. This file pins the following and nothing else:

- Slots $10-$17 (decimal 16-23: AD_RESET/AD_TRANS/AD_READ/AD_WRITE/AD_PLAY/
  AD_CPLAY/AD_STOP/AD_STAT) stay UNKNOWN: mapping HYPOTHESIS at best, every
  contract field UNKNOWN, DEV ledger NOT_READY, never release eligible.
- Existing host judges (tools/adreset_fixture.py, tools/ad_trans_fixture.py)
  keep their fail-closed verdicts: BLOCKED for malformed input, REJECTED for
  out-of-scope/unauthorized requests, FAIL for mutated observations. The best
  synthetic verdict (MODEL_OK / model PASS) is never a callee PASS.
- MATH divide-by-zero is must-be-refused by a pure-python oracle defined in
  THIS file (independent of tools/ models). The tools/ div models encode a
  project-internal contract (MA_DIV16U: q=$FFFF on div-zero; MA_DIV16S: q=0,
  r=dividend, C=1), not the reference System Card ABI.
- MATH multiply boundaries (0/1/255/256/65535) cross-checked against plain
  Python integer arithmetic.

Not a System Card BIOS compatibility claim. UNKNOWN means unmeasured.
"""

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import sys

sys.path.insert(0, str(ROOT / "tools"))
import ad_trans_fixture as adtrans  # noqa: E402
import adreset_fixture as adreset  # noqa: E402
import ma_div16s_model as div16s  # noqa: E402
import ma_div16u_model as div16u  # noqa: E402
import ma_mul8s_model as mul8s  # noqa: E402
import ma_mul16s_model as mul16s  # noqa: E402
import ma_mul16u_abi_model as mul16u  # noqa: E402


# ---------------------------------------------------------------------------
# Pure-python oracles (independent of tools/ models; plain int arithmetic).
# ---------------------------------------------------------------------------

def must_refuse_div_zero(divisor):
    """Tier1 gate: any divide step with divisor == 0 must be refused.

    Exact-int only: bool is a subclass of int, so True/False are not valid
    divisors and must also be refused rather than coerced.
    """
    if type(divisor) is not int:
        return True
    return divisor == 0


def py_mul16u(a, b):
    """Unsigned 16x16 -> 32-bit product (plain Python ints)."""
    return ((a & 0xFFFF) * (b & 0xFFFF)) & 0xFFFFFFFF


def py_mul16s(a, b):
    """Signed 16x16 -> 32-bit two's-complement product (plain Python ints)."""
    sa = (a & 0xFFFF) - 0x10000 if a & 0x8000 else a & 0xFFFF
    sb = (b & 0xFFFF) - 0x10000 if b & 0x8000 else b & 0xFFFF
    return (sa * sb) & 0xFFFFFFFF


AD_SLOTS = (
    (0x10, "AD_RESET"),
    (0x11, "AD_TRANS"),
    (0x12, "AD_READ"),
    (0x13, "AD_WRITE"),
    (0x14, "AD_PLAY"),
    (0x15, "AD_CPLAY"),
    (0x16, "AD_STOP"),
    (0x17, "AD_STAT"),
)

MUL_BOUNDARY = (0, 1, 255, 256, 65535)


def load_contracts():
    doc = json.loads((ROOT / "spec" / "api_contracts.json").read_text(encoding="utf-8"))
    return {entry["slot"]: entry for entry in doc["apis"]}


def load_slots():
    doc = json.loads((ROOT / "spec" / "api_slots.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in doc["slots"]}


def load_dev():
    doc = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in doc["slots"]}


class AdSlotIdentityTests(unittest.TestCase):
    def test_slot_ids_10_to_17_map_to_ad_names(self):
        slots = load_slots()
        for slot_id, name in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                self.assertIn(slot_id, slots)
                self.assertEqual(slots[slot_id]["candidate_name"], name)

    def test_slot_entries_are_hypothesis_not_verified(self):
        contracts = load_contracts()
        for slot_id, name in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                entry = contracts[slot_id]
                self.assertEqual(entry["candidate_name"], name)
                self.assertEqual(entry["mapping_status"], "HYPOTHESIS")

    def test_ad_contract_fields_all_unknown(self):
        contracts = load_contracts()
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                contract = contracts[slot_id]["contract"]
                for field, record in contract.items():
                    with self.subTest(field=field):
                        self.assertEqual(record.get("status"), "UNKNOWN")

    def test_ad_dev_ledger_not_ready_unknown(self):
        dev = load_dev()
        for slot_id, name in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                row = dev[slot_id]
                self.assertEqual(row["candidate_name"], name)
                self.assertEqual(row["state"], "NOT_READY")
                self.assertEqual(row["abi_contract"]["status"], "UNKNOWN")

    def test_no_release_eligibility_for_ad_slots(self):
        dev = load_dev()
        self.assertFalse(dev[0x10].get("release_eligible", True) if "release_eligible" in dev[0x10] else False)
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                approval = dev[slot_id].get("approval", {})
                self.assertIsNone(approval.get("approved_by"))
                self.assertIsNone(approval.get("review_ref"))


class AdUnknownBlockedPreservedTests(unittest.TestCase):
    def test_ad_reset_trans_contracts_stay_unknown(self):
        contracts = load_contracts()
        for slot_id in (0x10, 0x11):
            with self.subTest(slot=hex(slot_id)):
                for field in ("arguments", "returns", "clobbered", "flags", "errors"):
                    self.assertEqual(contracts[slot_id]["contract"][field]["status"], "UNKNOWN")

    def test_ad_read_write_play_cplay_stop_stat_stay_unknown(self):
        contracts = load_contracts()
        for slot_id in (0x12, 0x13, 0x14, 0x15, 0x16, 0x17):
            with self.subTest(slot=hex(slot_id)):
                for field in ("arguments", "returns", "clobbered", "flags", "errors",
                              "synchronization", "mpr", "ram", "irq", "stack", "preserved"):
                    self.assertEqual(contracts[slot_id]["contract"][field]["status"], "UNKNOWN")

    def test_unknown_tokens_spelled_canonically(self):
        contracts = load_contracts()
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                for field, record in contracts[slot_id]["contract"].items():
                    with self.subTest(field=field):
                        self.assertEqual(record.get("status"), "UNKNOWN")
                        if "value" in record:
                            self.assertEqual(record["value"], "UNKNOWN")

    def test_ad_slots_have_no_verified_abi(self):
        contracts = load_contracts()
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                self.assertNotEqual(contracts[slot_id]["mapping_status"], "VERIFIED")
                self.assertNotIn("VERIFIED", json.dumps(contracts[slot_id]))


class AdResetJudgePreservedTests(unittest.TestCase):
    def test_model_ok_for_wellformed_resets(self):
        for name in ("idle_reset", "transfer_boundary", "playing_boundary"):
            with self.subTest(name=name):
                case = adreset.CASES[name]
                self.assertEqual(adreset.judge(case, adreset.model(case)), adreset.MODEL_OK)

    def test_malformed_case_is_blocked(self):
        good = {"entry": 0xE030, "state_after": "IDLE", "busy_after": 0, "polls": 1, "aborted": False}
        self.assertEqual(adreset.judge("not-a-dict", good), adreset.BLOCKED)
        self.assertEqual(adreset.judge({"entry": "E030", "op": "reset", "state": "IDLE"}, good),
                         adreset.BLOCKED)
        self.assertEqual(adreset.judge({"entry": 0xE030, "op": "reset", "state": "HALF"}, good),
                         adreset.BLOCKED)
        self.assertEqual(adreset.judge({"entry": 0xE030, "op": "reset", "state": "IDLE",
                                        "execution_allowed": 1}, good), adreset.BLOCKED)

    def test_out_of_scope_entry_is_rejected(self):
        case = adreset.CASES["out_of_scope_entry"]
        obs = {"entry": 0xE00C, "state_after": "IDLE", "busy_after": 0, "polls": 1, "aborted": False}
        self.assertEqual(adreset.judge(case, obs), adreset.REJECTED)

    def test_forbidden_execution_flags_rejected(self):
        for flag in adreset.FORBIDDEN_FLAGS:
            with self.subTest(flag=flag):
                case = adreset.case("IDLE", **{flag: True})
                obs = {"entry": 0xE030, "state_after": "IDLE", "busy_after": 0,
                       "polls": 1, "aborted": False}
                self.assertEqual(adreset.judge(case, obs), adreset.REJECTED)

    def test_mutated_observations_fail(self):
        case = adreset.CASES["transfer_boundary"]
        good = {"entry": 0xE030, "state_after": "IDLE", "busy_after": 0, "polls": 1, "aborted": True}
        mutations = {
            "stuck_busy": {"busy_after": 1},
            "survives_reset": {"state_after": "PLAYING"},
            "over_budget": {"polls": adreset.POLL_BUDGET + 1},
            "zero_polls": {"polls": 0},
            "abort_flag_wrong": {"aborted": False},
            "wrong_entry": {"entry": 0xE00C},
        }
        for name, patch in mutations.items():
            with self.subTest(mutation=name):
                self.assertEqual(adreset.judge(case, {**good, **patch}), adreset.FAIL)

    def test_missing_observation_blocked(self):
        case = adreset.CASES["idle_reset"]
        self.assertEqual(adreset.judge(case, {}), adreset.BLOCKED)
        self.assertEqual(adreset.judge(case, {"state_after": "IDLE"}), adreset.BLOCKED)
        self.assertEqual(adreset.judge(case, {"entry": "0xE030", "state_after": "IDLE",
                                              "busy_after": 0, "polls": 1, "aborted": False}),
                         adreset.BLOCKED)


class AdTransJudgePreservedTests(unittest.TestCase):
    def _req(self, **over):
        req = {"media": True, "busy": False, "count": 1, "lba": 0, "dest": 0}
        req.update(over)
        return req

    def test_validate_ok_for_single_sector(self):
        self.assertIsNone(adtrans.validate(self._req(), 16))

    def test_no_media_rejected(self):
        self.assertEqual(adtrans.validate(self._req(media=False), 16), "REJECT_NO_MEDIA")

    def test_busy_rejected(self):
        self.assertEqual(adtrans.validate(self._req(busy=True), 16), "REJECT_BUSY")

    def test_count_not_one_rejected(self):
        for count in (0, 2, 256):
            with self.subTest(count=count):
                self.assertEqual(adtrans.validate(self._req(count=count), 16), "REJECT_COUNT")

    def test_lba_dest_range_rejected(self):
        self.assertEqual(adtrans.validate(self._req(lba=16), 16), "REJECT_LBA")
        self.assertEqual(adtrans.validate(self._req(lba=-1), 16), "REJECT_LBA")
        self.assertEqual(adtrans.validate(self._req(dest=adtrans.ADPCM_RAM), 16), "REJECT_DEST")
        self.assertEqual(adtrans.validate(self._req(dest=adtrans.ADPCM_RAM - 1), 16), "REJECT_DEST")

    def test_reject_types_and_ram_untouched(self):
        for bad in ({"media": 1}, {"busy": 0}, {"count": True}, {"lba": 0.0}, {"dest": "0"}):
            with self.subTest(bad=bad):
                self.assertEqual(adtrans.validate(self._req(**bad), 16), "REJECT_TYPE")
        before = bytearray(256)
        after = bytearray(before)
        outcome = adtrans.model_transfer(self._req(media=False), 16, after)
        self.assertNotEqual(outcome, "OK")
        self.assertEqual(bytes(after), bytes(before))
        self.assertEqual(adtrans.judge(self._req(media=False), 16, outcome, bytes(before), bytes(after)),
                         "PASS")


class DivZeroMustBeRefusedTests(unittest.TestCase):
    def test_oracle_refuses_every_zero_divisor(self):
        for dividend in (0, 1, 255, 256, 65535, 0x8000, 0xFFFF):
            with self.subTest(dividend=dividend):
                self.assertTrue(must_refuse_div_zero(0))
                self.assertFalse(must_refuse_div_zero(dividend if dividend != 0 else 1))

    def test_oracle_rejects_non_int_divisors(self):
        for bad in (True, False, "0", 0.0, None):
            with self.subTest(bad=repr(bad)):
                self.assertTrue(must_refuse_div_zero(bad))

    def test_oracle_permits_nonzero_divisors(self):
        for divisor in (1, 2, 255, 256, 32768, 65535):
            with self.subTest(divisor=divisor):
                self.assertFalse(must_refuse_div_zero(divisor))

    def test_div16u_model_divzero_is_project_contract_not_abi(self):
        self.assertEqual(div16u.expected(0x1234, 0)[:4], (0xFFFF, 0x1234, 1, 0))
        self.assertEqual(div16u.expected(0, 0)[:3], (0xFFFF, 0, 1))

    def test_div16s_model_divzero_is_project_contract_not_abi(self):
        for dividend in (0, 1, 0x7FFF, 0x8000, 0xFFFF):
            with self.subTest(dividend=hex(dividend)):
                q, r, c, v, _, _ = div16s.expected(dividend, 0)
                self.assertEqual((q, c, v), (0, 1, 0))
                self.assertEqual(r, dividend)

    def test_div16u_judge_flags_missing_carry_on_divzero(self):
        bad = (0x1234, 0x1234, 0, 0, 1, 0)
        self.assertTrue(div16u.check_case(0x1234, 0, bad))

    def test_div16s_judge_flags_missing_carry_on_divzero(self):
        bad = (5, 5, 0, 0, 0, 0)
        self.assertTrue(div16s.check_case(5, 0, bad))

    def test_divzero_never_yields_silent_quotient(self):
        for dividend in (0, 1, 255, 256, 65535):
            with self.subTest(dividend=dividend):
                self.assertTrue(must_refuse_div_zero(0))
                qu, ru = div16u.expected(dividend, 0)[:2]
                self.assertEqual((qu, ru), (0xFFFF, dividend))
                qs, rs, cs, _vs, _n, _z = div16s.expected(dividend, 0)
                self.assertEqual(cs, 1)
                self.assertEqual(rs, dividend)
                self.assertEqual(qs, 0)

    def test_zero_dividend_nonzero_divisor_is_zero_quotient(self):
        self.assertEqual(div16u.expected(0, 1)[:2], (0, 0))
        self.assertEqual(div16s.expected(0, 5)[:2], (0, 0))


class MulBoundaryTests(unittest.TestCase):
    def test_mul16u_zero_boundary(self):
        for operand in MUL_BOUNDARY:
            with self.subTest(operand=operand):
                self.assertEqual(mul16u.model_product_word(0, operand), 0)
                self.assertEqual(mul16u.model_product_word(operand, 0), 0)
                self.assertEqual(py_mul16u(0, operand), 0)

    def test_mul16u_one_identity(self):
        for operand in MUL_BOUNDARY:
            with self.subTest(operand=operand):
                self.assertEqual(mul16u.model_product_word(1, operand), operand)
                self.assertEqual(mul16u.model_product_word(operand, 1), operand)

    def test_mul16u_255_256_carry_boundary(self):
        self.assertEqual(mul16u.model_product_word(255, 255), 65025)
        self.assertEqual(mul16u.model_product_word(255, 256), 65280)
        self.assertEqual(mul16u.model_product_word(256, 256), 65536)
        self.assertEqual(py_mul16u(255, 256), 65280)
        self.assertEqual(py_mul16u(256, 256), 65536)

    def test_mul16u_65535_max_pair(self):
        self.assertEqual(mul16u.model_product_word(65535, 65535), 0xFFFE0001)
        self.assertEqual(py_mul16u(65535, 65535), 0xFFFE0001)
        self.assertEqual(mul16u.model_product_word(65535, 65535), py_mul16u(65535, 65535))

    def test_mul16s_signed_boundaries(self):
        self.assertEqual(mul16s.expected(0x8000, 0x8000), 0x40000000)
        self.assertEqual(mul16s.expected(0xFFFF, 0xFFFF), 1)
        self.assertEqual(mul16s.expected(0xFFFF, 1), 0xFFFFFFFF)
        self.assertEqual(mul16s.expected(0, 0x8000), 0)
        for a, b in ((0x8000, 0x8000), (0xFFFF, 0xFFFF), (0x8000, 0x0001), (0x7FFF, 0x7FFF)):
            with self.subTest(pair=(hex(a), hex(b))):
                self.assertEqual(mul16s.expected(a, b), py_mul16s(a, b))

    def test_mul8s_zero_one_boundaries(self):
        for operand in (0, 1, 255, 256 - 1, 128):
            with self.subTest(operand=operand):
                self.assertEqual(mul8s.expected(0, operand & 0xFF), 0)
                self.assertEqual(mul8s.expected(operand & 0xFF, 0), 0)
        self.assertEqual(mul8s.expected(1, 1), 1)
        self.assertEqual(mul8s.expected(0xFF, 0xFF), 1)

    def test_mul_models_agree_with_python_int(self):
        for a in MUL_BOUNDARY:
            for b in MUL_BOUNDARY:
                with self.subTest(pair=(a, b)):
                    self.assertEqual(mul16u.model_product_word(a, b), py_mul16u(a, b))
                    self.assertEqual(mul16s.expected(a, b), py_mul16s(a, b))

    def test_mul16u_bytes_match_word_little_endian(self):
        for a, b in ((0, 0), (1, 65535), (255, 256), (65535, 65535), (0x1234, 0x0100)):
            with self.subTest(pair=(hex(a), hex(b))):
                word = mul16u.model_product_word(a, b)
                expect = tuple((word >> (8 * i)) & 0xFF for i in range(4))
                self.assertEqual(mul16u.model_product_bytes(a, b), expect)


if __name__ == "__main__":
    unittest.main()
