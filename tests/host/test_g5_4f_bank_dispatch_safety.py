"""G5 bank-dispatched API safety: the $4F entry reaches an absent bank (#1241).

The G5 loader image is bank0-only by design: every non-bank0 bank is $FF
(build_ipl_loader_g5.py pads the image after bank0). The normal DEV API table
still routes the multibank-mapped slots ($3F/$41/$44/$45/$4F) to their bank0
trampolines, and each trampoline switches MPR6 to a body bank and `jsr`s into
the $C000-$DFFF window. In G5 that window is $FF, so a call to $4F executes
core-specific $FF bytes instead of either running a body or rejecting.

This file owns the $4F-specific evidence. The $43 test in
tests/integration/test_dev_g5_profile.py stays as independent evidence:
$43 is bank0-resident and proves nothing about $4F, so it cannot stand in
for this test. Nothing here changes the G5 build; the current dispatch is
recorded, and the safety invariant is an expected failure until the Owner
chooses between keeping bank0 bodies, fail-closing the entries, or adding
the banks.

NOT a compatible System Card BIOS, NOT an ABI claim. Synthetic only.
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402

# Bank-dispatched in the normal DEV map (spec/multibank_map_dev.json).
MAPPED = {0x3F: 1, 0x41: 6, 0x44: 5, 0x45: 3, 0x4F: 6}
BANK0_RESIDENT = (0x43,)
TAM6 = bytes((0x53, 0x40))  # HuC6280 TAM #$40 (MPR6)


def _entry_target(data, slot):
    at = 3 * slot
    if data[at] != 0x4C:
        raise AssertionError(f"slot ${slot:02X} table entry is not JMP: {data[at]:#04x}")
    return data[at + 1] | (data[at + 2] << 8)


def _classify(data, slot, unimpl):
    """Exact classification of one API table entry.

    Returns (kind, detail):
      ("fail_closed", stub_addr)  the entry is `LDX #slot; JMP api_unimplemented`
                                  and `api_unimplemented` is a non-returning loop
      ("backed", bank)            the entry is a trampoline whose body bank exists
      ("absent_bank", bank)       the entry is a trampoline into a $FF bank
      ("wrong_stub", stub_addr)   stub-shaped, but wrong slot, JMP target, or no loop
      ("other", target)           anything else (e.g. a bank0 wrapper)
    """
    target = _entry_target(data, slot)
    if target < 0xE000:
        return "other", target
    off = target - 0xE000
    if data[off] == 0xA2 and data[off + 2] == 0x4C:
        stub_target = data[off + 3] | (data[off + 4] << 8)
        halt = data[unimpl - 0xE000:unimpl - 0xE000 + 2]
        if data[off + 1] != slot or stub_target != unimpl or halt != b"\x80\xfe":
            return "wrong_stub", target
        return "fail_closed", target
    dispatch = _dispatcher(data, slot)
    if dispatch is None:
        return "other", target
    bank, _body = dispatch
    if data[bank * 0x2000:(bank + 1) * 0x2000] == b"\xff" * 0x2000:
        return "absent_bank", bank
    return "backed", bank


def _dispatcher(data, slot):
    """(bank, body_entry) when the slot entry is a bank0 trampoline, else None."""
    target = _entry_target(data, slot)
    if target < 0xE000:
        return None
    window = data[target - 0xE000:target - 0xE000 + 0x60]
    # Every far_call dispatcher starts `php; sei`; a bank0 wrapper (e.g. $46)
    # starts differently and must not be classified by a later dispatcher
    # that happens to fall inside the scan window.
    if window[:2] != bytes((0x08, 0x78)):
        return None
    for i in range(len(window) - 3):
        if window[i] == 0xA9 and window[i + 2:i + 4] == TAM6:
            bank = window[i + 1]
            jsr = window.find(0x20, i + 4)
            if jsr < 0:
                raise AssertionError(f"slot ${slot:02X} dispatcher has no JSR after TAM6")
            return bank, window[jsr + 1] | (window[jsr + 2] << 8)
    return None


@requires_cc65
class G5BankDispatchSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom
        from build_rom import build
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-g5-4f-safety-")
        out = Path(cls._tmp.name)
        normal = build(out / "normal", root=ROOT)
        cls.normal = normal.read_bytes()
        rom, cls.g5_symbols = build_ipl_loader_g5_rom(
            normal, out / "g5", 0x109, "debug", "host", ["-D", "IPL_PUBLIC"], track=2)
        cls.g5 = rom.read_bytes()
        cls.unimpl = cls.g5_symbols["api_unimplemented"]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_g5_image_is_bank0_only(self):
        # Direct measurement, not an assumption: banks 1-7 are all $FF.
        for bank in range(1, 8):
            chunk = self.g5[bank * 0x2000:(bank + 1) * 0x2000]
            self.assertEqual(chunk, b"\xff" * 0x2000, f"G5 bank {bank} is not $FF")

    def test_g5_4f_entry_dispatches_into_absent_bank6(self):
        self.assertEqual(_dispatcher(self.g5, 0x4F), (6, 0xC04F))
        # The dispatcher's JSR target is inside the absent bank6 window.
        self.assertEqual(self.g5[0xC000:0xE000], b"\xff" * 0x2000)

    def test_g5_bank_dispatched_api_audit(self):
        for slot, bank in MAPPED.items():
            with self.subTest(slot=f"${slot:02X}"):
                self.assertEqual(_dispatcher(self.g5, slot), (bank, 0xC04F if slot == 0x4F else 0xC000))
                # Classified as dispatching into an absent bank, not as runnable.
                self.assertEqual(self.g5[bank * 0x2000:(bank + 1) * 0x2000], b"\xff" * 0x2000)
        for slot in BANK0_RESIDENT:
            with self.subTest(slot=f"${slot:02X}"):
                self.assertIsNone(_dispatcher(self.g5, slot))
                self.assertGreaterEqual(_entry_target(self.g5, slot), 0xE000)

    def test_normal_dev_4f_targets_a_present_bank6_body(self):
        # The defect is G5-specific: in normal DEV bank6 carries the body.
        self.assertEqual(_dispatcher(self.normal, 0x4F), (6, 0xC04F))
        self.assertNotEqual(self.normal[0xC000:0xE000], b"\xff" * 0x2000)

    def test_46_wrapper_is_transitively_exposed_through_45(self):
        # $46 MA_COS carries no body: it tail-jumps to the $45 dispatcher, so it
        # inherits $45's absent-bank dispatch even though its own entry is bank0.
        self.assertIsNone(_dispatcher(self.g5, 0x46))
        target = _entry_target(self.g5, 0x46)
        wrapper = self.g5[target - 0xE000:target - 0xE000 + 0x10]
        disp45 = _entry_target(self.g5, 0x45)
        self.assertIn(bytes((0x4C, disp45 & 0xFF, disp45 >> 8)), wrapper)

    def test_43_is_independent_evidence_not_a_4f_substitute(self):
        # $43 is not bank-dispatched in either image: it cannot witness $4F.
        self.assertNotIn(0x43, MAPPED)
        self.assertIsNone(_dispatcher(self.g5, 0x43))
        self.assertIsNone(_dispatcher(self.normal, 0x43))

    def test_4f_is_neither_g5_required_nor_excludable(self):
        from build_rom import G5_EXCLUDABLE_API_SLOTS, G5_REQUIRED_API_SLOTS
        self.assertNotIn(0x4F, G5_REQUIRED_API_SLOTS)
        self.assertNotIn(0x4F, G5_EXCLUDABLE_API_SLOTS)

    def test_stub_entries_reject_with_the_correct_slot(self):
        """Normal regression: the real reject path is an exact stub, not "no dispatcher".

        $04 and $47 are un-overridden in G5, so their entries are the generated
        fallback stub: LDX #slot; JMP api_unimplemented; BRA self. The dynamic
        trap is covered by the $04 real-core scenario in
        tests/integration/test_dev_g5_profile.py; this pins its static shape.
        """
        for slot in (0x04, 0x47):
            with self.subTest(slot=f"${slot:02X}"):
                self.assertEqual(_classify(self.g5, slot, self.unimpl),
                                 ("fail_closed", _entry_target(self.g5, slot)))

    def test_classifier_rejects_mutated_stubs(self):
        """The witness is not vacuous: each stub field is checked individually."""
        slot = 0x47
        off = _entry_target(self.g5, slot) - 0xE000
        for field, value in ((1, 0x99),               # wrong slot number
                             (3, (self.g5[off + 3] + 1) & 0xFF)):  # wrong JMP target
            with self.subTest(field=field):
                data = bytearray(self.g5)
                data[off + field] = value
                self.assertEqual(_classify(bytes(data), slot, self.unimpl)[0], "wrong_stub")
        data = bytearray(self.g5)
        data[self.unimpl - 0xE000] = 0x60  # RTS: reject loop no longer non-returning
        self.assertEqual(_classify(bytes(data), slot, self.unimpl)[0], "wrong_stub")

    @unittest.expectedFailure
    def test_g5_bank_dispatched_apis_fail_closed_or_are_backed(self):
        """Safety invariant: every mapped entry is an exact reject stub or a backed dispatch.

        RED today for every mapped slot (each dispatches into an absent bank). It
        becomes an unexpected success when the Owner-chosen fix lands, which
        forces this witness to be updated.
        """
        for slot in MAPPED:
            with self.subTest(slot=f"${slot:02X}"):
                kind, detail = _classify(self.g5, slot, self.unimpl)
                self.assertIn(kind, ("fail_closed", "backed"),
                              f"${slot:02X} entry is {kind} ({detail!r}), "
                              "not an exact reject stub or a backed dispatch")


if __name__ == "__main__":
    unittest.main()
