"""Host checks for the $FF7A-$FFF5 DEV-window contract shared by the diagnostic builders."""
import unittest

from tools.build_rom import (
    FIRST_ENTRY, IMAGE_BYTES, OVERRIDES_HI_START, VECTORS_START, verify_diagnostic_tail,
)

HI = OVERRIDES_HI_START - FIRST_ENTRY
VECTORS = VECTORS_START - FIRST_ENTRY
BODY = bytes.fromhex("a9 42 8d 00 22 60")  # synthetic NEW-API body placed in OVERRIDES_HI
CODE = bytes.fromhex("ea ea ea")  # stand-in for a diagnostic's own code


def image(body=b""):
    data = bytearray(b"\xff" * IMAGE_BYTES)
    data[HI:HI + len(body)] = body
    return bytes(data)


def image_with_code(body=b""):
    data = bytearray(image(body))
    data[0x1000:0x1000 + len(CODE)] = CODE
    return bytes(data)


class NoOverridesHiBodyTests(unittest.TestCase):
    """(a) With no OVERRIDES_HI body the behaviour matches the old blanket-$FF check."""

    def setUp(self):
        self.base = image()
        self.data = image_with_code()

    def test_padding_after_code_passes_up_to_the_window(self):
        verify_diagnostic_tail(self.data, self.base, 0x1000 + len(CODE))
        verify_diagnostic_tail(self.data, self.base, HI)  # code may end exactly at $FF7A

    def test_non_ff_between_code_and_window_fails(self):
        for offset in (0x1000 + len(CODE), HI - 1):
            damaged = bytearray(self.data)
            damaged[offset] = 0x00
            with self.assertRaisesRegex(ValueError, r"non-\$FF"):
                verify_diagnostic_tail(bytes(damaged), self.base, 0x1000 + len(CODE))

    def test_window_byte_is_judged_by_equality_with_the_base(self):
        damaged = bytearray(self.data)
        damaged[HI] = 0x00  # base is $FF here, so this is a mismatch
        with self.assertRaisesRegex(ValueError, "differs from the DEV ROM"):
            verify_diagnostic_tail(bytes(damaged), self.base, 0x1000 + len(CODE))


class SyntheticOverridesHiBodyTests(unittest.TestCase):
    """(b) A genuine DEV API body in OVERRIDES_HI is accepted only when it equals the base."""

    def setUp(self):
        self.base = image(BODY)
        self.data = image_with_code(BODY)

    def test_window_equal_to_base_passes(self):
        verify_diagnostic_tail(self.data, self.base, 0x1000 + len(CODE))
        verify_diagnostic_tail(self.data, self.base, HI)

    def test_every_window_byte_must_match(self):
        for offset in range(HI, HI + len(BODY)):
            damaged = bytearray(self.data)
            damaged[offset] ^= 1
            with self.assertRaisesRegex(ValueError, "differs from the DEV ROM", msg=hex(offset)):
                verify_diagnostic_tail(bytes(damaged), self.base, 0x1000 + len(CODE))

    def test_missing_or_shifted_window_body_fails(self):
        missing = bytearray(self.data)
        missing[HI:HI + len(BODY)] = b"\xff" * len(BODY)
        with self.assertRaisesRegex(ValueError, "differs from the DEV ROM"):
            verify_diagnostic_tail(bytes(missing), self.base, 0x1000 + len(CODE))
        shifted = bytearray(self.data)
        shifted[HI:HI + len(BODY)] = BODY[::-1]
        with self.assertRaisesRegex(ValueError, "differs from the DEV ROM"):
            verify_diagnostic_tail(bytes(shifted), self.base, 0x1000 + len(CODE))

    def test_non_ff_outside_the_window_fails(self):
        damaged = bytearray(self.data)
        damaged[0x1000 + len(CODE)] = 0x00
        with self.assertRaisesRegex(ValueError, r"non-\$FF"):
            verify_diagnostic_tail(bytes(damaged), self.base, 0x1000 + len(CODE))

    def test_code_end_overlapping_the_window_is_rejected(self):
        for code_end in (HI + 1, HI + len(BODY), VECTORS):
            with self.assertRaisesRegex(ValueError, "overlapping the OVERRIDES_HI"):
                verify_diagnostic_tail(self.data, self.base, code_end)

    def test_code_end_at_or_below_f000_is_rejected(self):
        for code_end in (0, 0x1000, -1):
            with self.assertRaisesRegex(ValueError, "must be above \\$F000"):
                verify_diagnostic_tail(self.data, self.base, code_end)

    def test_wrong_image_size_is_rejected(self):
        for data, original in ((self.data[:-1], self.base), (self.data, self.base[:-1]), (b"", b"")):
            with self.assertRaisesRegex(ValueError, "must both have"):
                verify_diagnostic_tail(data, original, 0x1000 + len(CODE))


class CallerOwnedChecksTests(unittest.TestCase):
    """(c) The helper covers only the tail; vectors and other banks remain verify_* checks."""

    def test_helper_does_not_judge_vectors_or_other_banks(self):
        base = image(BODY)
        data = bytearray(image_with_code(BODY))
        data[VECTORS] ^= 0xFF
        data[0x2000] ^= 0xFF
        verify_diagnostic_tail(bytes(data), base, 0x1000 + len(CODE))


if __name__ == "__main__":
    unittest.main()
