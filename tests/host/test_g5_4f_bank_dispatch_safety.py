"""G5 bank-dispatched API safety: fail-closed reject entries (#1241, Option B).

The G5 loader image is bank0-only by design: every non-bank0 bank is $FF
(build_ipl_loader_g5.py pads the image after bank0). The normal DEV API table
routes the multibank-mapped slots ($3F/$41/$42/$44/$45/$4F) to bank0 trampolines
that switch MPR6 to a body bank and `jsr` into $C000-$DFFF. In G5 that window
is $FF, so the pre-Option-B call executed core-specific $FF bytes instead of a
body or a defined reject.

Owner ruling: Option B. The G5 profile classifies those slots fail-closed
(g5_fail_closed_slots()): their table entries are the generated fallback stub
`LDX #slot; JMP api_unimplemented`, whose target is the non-returning reject
loop. $46 MA_COS is a bank0 wrapper that tail-jumps to $45, so it rejects
indirectly with X=$45. The normal DEV image keeps the multibank dispatch.

This file owns the G5 fail-closed evidence for the whole class (the $4F case
is the one that exposed it). $43 was bank0-resident independent evidence until
the Round 46 capacity-companion migration moved its body to bank6; it now
belongs to the same dispatched class as $42 and is fail-closed in G5 images.

The normal-DEV dispatcher's MPR6 save/restore and per-API stack bounds are
proven in tests/host/test_wave4_laneB_dispatcher.py; the $41/$4F caller-SP
guard ($41 floor $0C, $4F contract floor $10, ceiling $FB) in
tests/host/test_mul16s_guard_judge.py and the real-core mul16s run. This file
adds only what is G5-specific: the reject path touches neither MPR6 nor the
stack, and normal DEV still dispatches into present banks.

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
BANK_DISPATCHED = {0x3F: 1, 0x41: 6, 0x42: 4, 0x43: 6, 0x44: 5, 0x45: 3, 0x4F: 6}
TAM6 = bytes((0x53, 0x40))  # HuC6280 TAM #$40 (MPR6)
TMA6 = bytes((0x43, 0x40))  # HuC6280 TMA #$40 (MPR6)


def _entry_target(data, slot):
    at = 3 * slot
    if data[at] != 0x4C:
        raise AssertionError(f"slot ${slot:02X} table entry is not JMP: {data[at]:#04x}")
    return data[at + 1] | (data[at + 2] << 8)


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


def _reject_stub(data, slot, unimpl):
    """Exact fail-closed entry: JMP -> `LDX #slot; JMP api_unimplemented`.

    The stub is exactly two instructions (5 bytes), so the reject path performs
    no MPR6 access and no stack push. `api_unimplemented` must be the
    non-returning `BRA self` loop: the call never returns to the caller.
    Returns the entry target.
    """
    target = _entry_target(data, slot)
    off = target - 0xE000
    stub = bytes(data[off:off + 5])
    expected = bytes((0xA2, slot, 0x4C, unimpl & 0xFF, unimpl >> 8))
    if stub != expected:
        raise AssertionError(
            f"slot ${slot:02X} entry {target:#06X} is not the exact fail-closed stub "
            f"(X=${slot:02X}): {stub.hex()} != {expected.hex()}")
    halt = bytes(data[unimpl - 0xE000:unimpl - 0xE000 + 2])
    if halt != b"\x80\xfe":
        raise AssertionError(f"api_unimplemented is not the non-returning loop: {halt.hex()}")
    return target


def _wrapper_tail_jump(data, slot, limit=0x20):
    """(wrapper_target, jmp_target, wrapper_bytes) for a bank0 wrapper entry."""
    target = _entry_target(data, slot)
    off = target - 0xE000
    for i in range(limit):
        if data[off + i] == 0x4C:  # JMP abs terminates the wrapper
            return target, data[off + i + 1] | (data[off + i + 2] << 8), bytes(data[off:off + i + 3])
    raise AssertionError(f"slot ${slot:02X} wrapper has no terminal JMP within {limit} bytes")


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


@requires_cc65
class G5BankDispatchSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom
        from build_ipl_loader_g5_2base import build_ipl_loader_g5_rom as build_2base
        from build_rom import build
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-g5-4f-safety-")
        out = Path(cls._tmp.name)
        normal = build(out / "normal", root=ROOT)
        cls.normal = normal.read_bytes()
        rom, cls.g5_symbols = build_ipl_loader_g5_rom(
            normal, out / "g5", 0x109, "debug", "host", ["-D", "IPL_PUBLIC"], track=2)
        cls.g5 = rom.read_bytes()
        cls.unimpl = cls.g5_symbols["api_unimplemented"]
        # The 2-base loader is the third G5 builder and must make the same
        # G5-wide guarantee (same bank0-only image shape).
        rom2, cls.g5_2base_symbols = build_2base(
            normal, out / "g5-2base", 0x109, "debug", "host", ["-D", "IPL_PUBLIC"], track=2)
        cls.g5_2base = rom2.read_bytes()
        cls.unimpl_2base = cls.g5_2base_symbols["api_unimplemented"]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_g5_image_is_bank0_only(self):
        # Direct measurement, not an assumption: banks 1-7 are all $FF.
        for bank in range(1, 8):
            chunk = self.g5[bank * 0x2000:(bank + 1) * 0x2000]
            self.assertEqual(chunk, b"\xff" * 0x2000, f"G5 bank {bank} is not $FF")

    def test_each_bank_dispatched_api_rejects_with_its_own_slot(self):
        """Option B: every direct entry is the exact stub, X=slot, non-returning."""
        for slot, bank in BANK_DISPATCHED.items():
            with self.subTest(slot=f"${slot:02X}"):
                target = _reject_stub(self.g5, slot, self.unimpl)
                self.assertEqual(_classify(self.g5, slot, self.unimpl), ("fail_closed", target))
                # The redirect replaced a trampoline into an absent bank: the
                # body bank is still $FF, so this is a reject, not a working API.
                self.assertEqual(self.g5[bank * 0x2000:(bank + 1) * 0x2000],
                                 b"\xff" * 0x2000)

    def test_46_wrapper_rejects_indirectly_through_45(self):
        # $46 MA_COS carries no body: it tail-jumps to the $45 stub, so it
        # rejects with X=$45 (the wrapper's own slot number never reaches the stub).
        target, jmp_target, wrapper = _wrapper_tail_jump(self.g5, 0x46)
        self.assertEqual(jmp_target, _entry_target(self.g5, 0x45))
        self.assertEqual(wrapper[-3], 0x4C)
        _reject_stub(self.g5, 0x45, self.unimpl)
        # The wrapper is bank0 code: it never touches MPR6, and its PHP is
        # matched by a PLP before the tail JMP (the caller's P and the JSR
        # return address are preserved; the tail JMP keeps the stack frame).
        self.assertNotIn(TAM6, wrapper)
        self.assertNotIn(TMA6, wrapper)
        self.assertEqual(wrapper.count(0x08), wrapper.count(0x28))  # PHP / PLP balanced

    def test_reject_path_is_mpr6_and_stack_neutral(self):
        """The stub is two instructions: no TAM/TMA, no push, no RTS.

        MPR6 therefore keeps the caller's value (nothing to restore) and the
        only stack bytes consumed are the caller JSR return address. This is
        the G5 half of the MPR6/stack contract; the normal-DEV dispatcher's
        save/restore and stack bounds are owned by
        tests/host/test_wave4_laneB_dispatcher.py.
        """
        for slot in BANK_DISPATCHED:
            with self.subTest(slot=f"${slot:02X}"):
                target = _reject_stub(self.g5, slot, self.unimpl)
                off = target - 0xE000
                self.assertEqual(self.g5[off], 0xA2)      # LDX #imm
                self.assertEqual(self.g5[off + 2], 0x4C)  # JMP abs
                self.assertNotIn(TAM6, self.g5[off:off + 5])
                self.assertNotIn(TMA6, self.g5[off:off + 5])
        halt = self.g5[self.unimpl - 0xE000:self.unimpl - 0xE000 + 2]
        self.assertEqual(halt, b"\x80\xfe")  # BRA self: never an RTS

    def test_2base_builder_fail_closes_the_same_class(self):
        """The 2-base G5 builder applies the same derived Option B set."""
        for slot, bank in BANK_DISPATCHED.items():
            with self.subTest(slot=f"${slot:02X}"):
                target = _reject_stub(self.g5_2base, slot, self.unimpl_2base)
                self.assertEqual(_classify(self.g5_2base, slot, self.unimpl_2base),
                                 ("fail_closed", target))
                self.assertEqual(self.g5_2base[bank * 0x2000:(bank + 1) * 0x2000],
                                 b"\xff" * 0x2000)
        target, jmp_target, wrapper = _wrapper_tail_jump(self.g5_2base, 0x46)
        self.assertEqual(jmp_target, _entry_target(self.g5_2base, 0x45))
        self.assertNotIn(TAM6, wrapper)
        self.assertNotIn(TMA6, wrapper)

    def test_normal_dev_still_dispatches_to_present_body_banks(self):
        # The fail-close is G5-profile only: in normal DEV every bank-dispatched
        # slot keeps its trampoline and its body bank is populated.
        for slot, bank in BANK_DISPATCHED.items():
            with self.subTest(slot=f"${slot:02X}"):
                dispatch = _dispatcher(self.normal, slot)
                self.assertIsNotNone(dispatch, f"${slot:02X} lost its normal DEV dispatcher")
                got_bank, _body = dispatch
                self.assertEqual(got_bank, bank)
                self.assertNotEqual(self.normal[bank * 0x2000:(bank + 1) * 0x2000],
                                    b"\xff" * 0x2000)
        # $46 keeps its bank0 wrapper and follows the $45 dispatcher in normal DEV.
        _target, jmp_target, _wrapper = _wrapper_tail_jump(self.normal, 0x46)
        self.assertEqual(jmp_target, _entry_target(self.normal, 0x45))
        self.assertIsNotNone(_dispatcher(self.normal, 0x45))

    def test_43_is_dispatched_in_normal_dev_and_fail_closed_in_g5(self):
        # Round 46 capacity-companion migration: $43 MA_DIV16U moved to bank6,
        # so it is no longer bank0-resident independent evidence. G5 images
        # (bank0 only) must fail closed exactly like the other dispatched slots,
        # while the normal DEV image dispatches into the present bank6 body.
        self.assertIn(0x43, BANK_DISPATCHED)
        target = _reject_stub(self.g5, 0x43, self.unimpl)
        self.assertEqual(_classify(self.g5, 0x43, self.unimpl), ("fail_closed", target))
        self.assertEqual(_classify(self.normal, 0x43, self.unimpl), ("backed", 6))

    def test_classification_is_g5_only_and_disjoint(self):
        from build_rom import (G5_EXCLUDABLE_API_SLOTS, G5_REQUIRED_API_SLOTS,
                               g5_fail_closed_slots)
        derived = g5_fail_closed_slots(ROOT)
        # Derived from spec/multibank_map_dev.json: exactly the mapped slots
        # here, and never a bank0-resident API or a G5-required one.
        self.assertEqual(derived, frozenset(BANK_DISPATCHED))
        self.assertFalse(derived & G5_REQUIRED_API_SLOTS)
        # Main #1259 also lists $3F/$42/$44/$45 in G5_EXCLUDABLE_API_SLOTS as a
        # belt-and-suspenders (they are bank-dispatched, so the map-derived
        # fail-closed already covers them). $41/$4F are map-derived only.
        # $01 CD_RESET and $10 AD_RESET are excludable without being
        # bank-dispatched (the G5 loader does not call them; excluding keeps
        # the G5 images unchanged). $4A is likewise excludable-only since
        # Round 70 (DEV OVERRIDES body; G5 keeps stub / experimental BOOT).
        # Pin the overlap exactly so no unexpected slot drifts into either set.
        self.assertEqual(derived & G5_EXCLUDABLE_API_SLOTS,
                         frozenset({0x3F, 0x42, 0x44, 0x45}))
        self.assertEqual(G5_EXCLUDABLE_API_SLOTS - derived,
                         frozenset({0x01, 0x10, 0x33, 0x47, 0x4A}))

    def test_other_stub_entries_reject_with_the_correct_slot(self):
        """Normal regression: the real reject path is an exact stub, not "no dispatcher".

        $04 and $47 are un-overridden in G5, so their entries are the generated
        fallback stub: LDX #slot; JMP api_unimplemented; BRA self. The dynamic
        trap is covered by the $04 real-core scenario in
        tests/integration/test_dev_g5_profile.py; this pins its static shape.
        """
        for slot in (0x04, 0x47):
            with self.subTest(slot=f"${slot:02X}"):
                target = _reject_stub(self.g5, slot, self.unimpl)
                self.assertEqual(_classify(self.g5, slot, self.unimpl), ("fail_closed", target))

    def test_classifier_rejects_mutated_stubs(self):
        """The witness is not vacuous: each stub field is checked individually."""
        slot = 0x4F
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

    def test_every_dispatched_entry_is_an_exact_reject_stub_or_backed(self):
        """Safety invariant (was an expected failure before Option B)."""
        for slot in BANK_DISPATCHED:
            with self.subTest(slot=f"${slot:02X}"):
                kind, detail = _classify(self.g5, slot, self.unimpl)
                self.assertIn(kind, ("fail_closed", "backed"),
                              f"${slot:02X} entry is {kind} ({detail!r}), "
                              "not an exact reject stub or a backed dispatch")


if __name__ == "__main__":
    unittest.main()
