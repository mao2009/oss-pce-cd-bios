import unittest
from tools.blackbox_mailbox import (
    STATUS, NO_CALL_SENTINEL, PRE_CANARY, POST_CANARY, SIZE, LAYOUT, MAGIC, VERSION,
    make_synthetic_record, validate, validate_structure, validate_manifest_bound,
    checksum16, layout_disjointness_errors, MailboxError, parse,
)


def _fixed_record():
    # Independently constructed fixed byte fixture (not via make_synthetic_record).
    b = bytearray(SIZE)
    b[0:4] = b"MBX1"
    b[4] = 1  # version
    b[5] = 0  # flags
    b[6] = 7  # case_id
    b[7] = 3  # seq
    b[8] = STATUS["OK"]
    b[9] = 0  # error
    b[0x0A:0x0C] = (0xFFFF).to_bytes(2, "little")  # call_slot sentinel
    b[0x0C:0x0E] = (0xFFFF).to_bytes(2, "little")  # call_entry_pc sentinel
    b[0x0E:0x10] = (0xFFFF).to_bytes(2, "little")  # expected_ret_pc sentinel
    b[0x10:0x18] = bytes([1, 2, 3, 4, 5, 6, 7, 8])  # input regs
    b[0x18:0x20] = bytes([11, 12, 13, 14, 15, 16, 17, 18])  # obs regs
    b[0x20:0x24] = PRE_CANARY.to_bytes(4, "little")
    b[0x24:0x34] = bytes(range(16))  # result
    b[0x34:0x38] = POST_CANARY.to_bytes(4, "little")
    b[0x38:0x3A] = (9).to_bytes(2, "little")  # step_counter
    b[0x3C:0x40] = (0x12345678).to_bytes(4, "little")  # run_id
    for i in range(64):
        b[0x40 + i] = i
    b[0x3A:0x3C] = checksum16(bytes(b)).to_bytes(2, "little")
    return bytes(b)


class BlackboxMailboxLayoutTests(unittest.TestCase):
    def test_layout_disjoint_and_covers_full_record(self):
        self.assertEqual(layout_disjointness_errors(), [])

    def test_fixed_fixture_parses_all_fields(self):
        rec = parse(_fixed_record())
        self.assertEqual(rec["magic"], b"MBX1")
        self.assertEqual(rec["version"], 1)
        self.assertEqual(rec["flags"], 0)
        self.assertEqual(rec["case_id"], 7)
        self.assertEqual(rec["seq"], 3)
        self.assertEqual(rec["status"], STATUS["OK"])
        self.assertEqual(rec["error"], 0)
        self.assertEqual(rec["call_slot"], 0xFFFF)
        self.assertEqual(rec["call_entry_pc"], 0xFFFF)
        self.assertEqual(rec["expected_ret_pc"], 0xFFFF)
        self.assertEqual(rec["input_regs"], [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(rec["obs_regs"], [11, 12, 13, 14, 15, 16, 17, 18])
        self.assertEqual(rec["pre_canary"], PRE_CANARY)
        self.assertEqual(rec["result"], list(range(16)))
        self.assertEqual(rec["post_canary"], POST_CANARY)
        self.assertEqual(rec["step_counter"], 9)
        self.assertEqual(rec["run_id"], 0x12345678)
        self.assertEqual(rec["scratch"], list(range(64)))

    def test_register_roundtrip_independent(self):
        rec = make_synthetic_record(input_regs=[9, 8, 7, 6, 5, 4, 3, 2], obs_regs=[1, 3, 5, 7, 9, 11, 13, 15])
        out = parse(rec)
        self.assertEqual(out["input_regs"], [9, 8, 7, 6, 5, 4, 3, 2])
        self.assertEqual(out["obs_regs"], [1, 3, 5, 7, 9, 11, 13, 15])


class BlackboxMailboxValidationTests(unittest.TestCase):
    def test_valid_structural(self):
        validate_structure(_fixed_record())

    def test_valid_manifest_bound(self):
        rec = _fixed_record()
        out = validate_manifest_bound(rec, expected_run_id=0x12345678, expected_case_id=7, expected_seq=3, call_policy="no_call")
        self.assertEqual(out["status"], STATUS["OK"])

    def test_bad_magic_rejected(self):
        b = bytearray(_fixed_record()); b[0:4] = b"NOPE"
        b[0x3A:0x3C] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate_structure(bytes(b))

    def test_bad_checksum_rejected(self):
        b = bytearray(_fixed_record())
        # Corrupt result field (checksum-covered, canaries untouched); keep checksum stale.
        b[0x24] ^= 0x01
        with self.assertRaisesRegex(MailboxError, "checksum mismatch"):
            validate_structure(bytes(b))

    def test_canary_mismatch_rejected(self):
        b = bytearray(_fixed_record()); b[0x20] ^= 1
        b[0x3A:0x3C] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate_structure(bytes(b))

    def test_unknown_flags_rejected(self):
        b = bytearray(_fixed_record()); b[5] = 0x01
        b[0x3A:0x3C] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate_structure(bytes(b))

    def test_invalid_status_rejected(self):
        b = bytearray(_fixed_record()); b[8] = 99
        b[0x3A:0x3C] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate_structure(bytes(b))

    def test_stale_run_id_rejected(self):
        with self.assertRaises(MailboxError):
            validate_manifest_bound(_fixed_record(), expected_run_id=2, expected_case_id=7, expected_seq=3, call_policy="no_call")

    def test_wrong_case_id_rejected(self):
        with self.assertRaises(MailboxError):
            validate_manifest_bound(_fixed_record(), expected_run_id=0x12345678, expected_case_id=9, expected_seq=3, call_policy="no_call")

    def test_wrong_seq_rejected(self):
        with self.assertRaises(MailboxError):
            validate_manifest_bound(_fixed_record(), expected_run_id=0x12345678, expected_case_id=7, expected_seq=4, call_policy="no_call")

    def test_no_call_sentinel_required(self):
        b = bytearray(_fixed_record()); b[0x0A:0x0C] = (0x1234).to_bytes(2, "little")
        b[0x3A:0x3C] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate_manifest_bound(bytes(b), expected_run_id=0x12345678, expected_case_id=7, expected_seq=3, call_policy="no_call")

    def test_no_call_ret_sentinel_required(self):
        b = bytearray(_fixed_record()); b[0x0E:0x10] = (0x1234).to_bytes(2, "little")
        b[0x3A:0x3C] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate_manifest_bound(bytes(b), expected_run_id=0x12345678, expected_case_id=7, expected_seq=3, call_policy="no_call")

    def test_manifest_bound_requires_core_expectations(self):
        with self.assertRaises(MailboxError):
            validate(_fixed_record(), expected_run_id=0x12345678)

    def test_manifest_bound_requires_explicit_call_policy(self):
        # R-01: missing call_policy must not default to no_call.
        with self.assertRaises(TypeError):
            validate_manifest_bound(_fixed_record(), expected_run_id=0x12345678, expected_case_id=7, expected_seq=3)

    def test_structural_ok_does_not_mean_execution_proof(self):
        rec = _fixed_record()
        out = validate_structure(rec)
        self.assertEqual(out["status"], STATUS["OK"])  # structural only

    def test_unknown_flags_rejected(self):
        b = bytearray(_fixed_record()); b[5] = 0x01
        b[0x3A:0x3C] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate_structure(bytes(b))

    def test_r2_01_unsupported_call_policy_rejected(self):
        with self.assertRaises(MailboxError):
            validate_manifest_bound(_fixed_record(), expected_run_id=0x12345678, expected_case_id=7, expected_seq=3, call_policy="call")

    def test_r2_01_wrapper_rejects_omitted_policy(self):
        with self.assertRaises(MailboxError):
            validate(_fixed_record(), expected_run_id=0x12345678, expected_case_id=7, expected_seq=3)

    def test_r2_01_wrapper_rejects_false_no_call(self):
        with self.assertRaises(MailboxError):
            validate(_fixed_record(), expected_run_id=0x12345678, expected_case_id=7, expected_seq=3, require_no_call=False)

    def test_r2_01_bool_float_none_ids_rejected(self):
        for bad in [True, False, 1.0, None]:
            with self.subTest(bad=bad):
                with self.assertRaises(MailboxError):
                    validate_manifest_bound(_fixed_record(), expected_run_id=bad, expected_case_id=7, expected_seq=3, call_policy="no_call")

    def test_r2_02_forged_ok_not_execution_proof(self):
        # Well-formed forged record with matching manifest IDs/checksum/canaries may pass checks.
        rec = _fixed_record()  # structurally valid, STATUS=OK, matching IDs
        out = validate_manifest_bound(rec, expected_run_id=0x12345678, expected_case_id=7, expected_seq=3, call_policy="no_call")
        self.assertEqual(out["status"], STATUS["OK"])
        # Passing validation is not execution proof / PASS verdict / ABI verification.


if __name__ == "__main__":
    unittest.main()
