import unittest
from tools.blackbox_mailbox import (
    STATUS, NO_CALL_SENTINEL, PRE_CANARY, POST_CANARY,
    make_synthetic_record, validate, checksum16, MailboxError,
)


class BlackboxMailboxTests(unittest.TestCase):
    def test_valid_roundtrip(self):
        rec = make_synthetic_record(case_id=7, seq=3, status=STATUS["OK"], run_id=0x12345678)
        out = validate(rec, expected_run_id=0x12345678, expected_case_id=7, expected_seq=3)
        self.assertEqual(out["status"], STATUS["OK"])
        self.assertEqual(out["case_id"], 7)

    def test_bad_magic_rejected(self):
        b = bytearray(make_synthetic_record())
        b[0:4] = b"NOPE"
        b[58:60] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate(bytes(b))

    def test_bad_checksum_rejected(self):
        b = bytearray(make_synthetic_record())
        b[20] ^= 1
        with self.assertRaises(MailboxError):
            validate(bytes(b))

    def test_canary_mismatch_rejected(self):
        b = bytearray(make_synthetic_record())
        b[32] ^= 1
        b[58:60] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate(bytes(b))

    def test_stale_run_id_rejected(self):
        rec = make_synthetic_record(run_id=1)
        with self.assertRaises(MailboxError):
            validate(rec, expected_run_id=2)

    def test_no_call_sentinel_required(self):
        rec = make_synthetic_record(call_slot=0x1234)
        with self.assertRaises(MailboxError):
            validate(rec, require_no_call=True)
        ok = make_synthetic_record(call_slot=NO_CALL_SENTINEL, call_entry_pc=NO_CALL_SENTINEL)
        validate(ok, require_no_call=True)

    def test_forged_status_ok_needs_external_corroboration(self):
        # Validator checks structure; a syntactically valid STATUS=OK record can still be forged.
        rec = make_synthetic_record(status=STATUS["OK"])
        out = validate(rec)
        self.assertEqual(out["status"], STATUS["OK"])  # structural pass only, not a test PASS verdict

    def test_invalid_status_rejected(self):
        b = bytearray(make_synthetic_record())
        b[9] = 99
        b[58:60] = checksum16(bytes(b)).to_bytes(2, "little")
        with self.assertRaises(MailboxError):
            validate(bytes(b))


if __name__ == "__main__":
    unittest.main()
