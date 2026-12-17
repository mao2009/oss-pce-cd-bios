"""#1233 R10: $41/$4F caller-SP guard shape and MPR-restore mutations.

Companion of test_1233_slot44_sp_guard_verifier.py for the two bank6 slots.
The guard verifier is parameterized by slot: the expected lower compare is
DERIVED from the trusted per-slot dispatcher entry bound (`entry_min`, which
mirrors STACK_BOUNDS) as `entry_min + 2 - 4` -- caller JSR 2 bytes, entry PHP
and guard PHX 2 bytes -- and the wrap compare is `$100 - 4`. Each case starts
from an ACCEPTED baseline and mutates exactly one thing:

- lower immediate          (per-slot floor, not $44's $05)
- upper (wrap) immediate
- lower compare opcode     (CPX, the probe reads X = S)
- branch target            (both branches must share the stub)
- reject stub SP restore   (PLX/PLP must restore the guard's own pushes)
- missing MPR6 restore     (restore TAM must follow LDA $2100,x)

Pure unit test: no cc65 or linked ROM is needed.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_multibank_experimental import (  # noqa: E402
    _DISPATCHER_ENTRY_MIN,
    _SP_GUARD_CALLER_SP_MAX,
    _sp_guard_max_x,
    _verify_dispatcher_restore_epilogue,
    _verify_sp_guard,
)

TRAMP = ROOT / "src" / "trampoline"
# The two bank6 slots under test ($41 contract floor $0C, $4F contract floor $10
# although its measured linked-byte floor is $0E).
SLOTS = (0x41, 0x4F)


def _low(slot):
    """Derived lower immediate: X = caller_SP - 4 and caller_SP = entry_min + 2."""
    return f"#${_DISPATCHER_ENTRY_MIN[slot] + 2 - 4:02X}"


def _base(slot):
    return [("php", ""), ("sei", ""), ("phx", ""), ("tsx", ""),
            ("cpx", _low(slot)), ("bcc", "@reject"),
            ("cpx", f"#${_sp_guard_max_x(slot):02X}"), ("bcs", "@reject"),
            ("plx", ""), ("rts", ""),
            ("plx", ""), ("plp", ""), ("sec", ""), ("rts", "")]


def _rows(entries):
    rows, address = [], 0xE000
    for mnemonic, operand in entries:
        rows.append((address, 1, b"\x00", mnemonic, operand))
        address += 2 if mnemonic in ("cpx", "bcc", "bcs") else 1
    return rows


def _edges(rows):
    by_mnemonic = {}
    for address, _size, _raw, mnemonic, _operand in rows:
        by_mnemonic.setdefault(mnemonic, []).append(address)
    stub = by_mnemonic["plx"][-1]
    return [(by_mnemonic["bcc"][0], stub), (by_mnemonic["bcs"][0], stub)]


class TestBank6SpGuardVerifier(unittest.TestCase):
    def _verify(self, slot, entries, edges=None):
        rows = _rows(entries)
        return _verify_sp_guard(
            slot, rows, _edges(rows) if edges is None else edges, [], None,
            _DISPATCHER_ENTRY_MIN[slot])

    def _assert_rejected(self, slot, entries, error):
        with self.assertRaisesRegex(ValueError, error):
            self._verify(slot, entries)

    def test_accepts_linked_shape(self):
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                self._verify(slot, _base(slot))

    def test_floor_is_per_slot(self):
        # The guard is parameterized: $41 and $4F must not share $44's $05.
        self.assertEqual(_low(0x41), "#$08")
        self.assertEqual(_low(0x4F), "#$0C")
        self.assertNotEqual(_low(0x41), _low(0x4F))

    def test_rejects_other_slots_floor(self):
        # $41's shape under $4F is refused: the floor is not interchangeable.
        self._assert_rejected(0x4F, _base(0x41), "low compare")

    def test_rejects_lower_immediate(self):
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                entries = [list(row) for row in _base(slot)]
                entries[4][1] = f"#${_DISPATCHER_ENTRY_MIN[slot] + 2 - 4 + 1:02X}"
                self._assert_rejected(slot, entries, "low compare")

    def test_rejects_upper_immediate(self):
        # One above the ceiling compare: this would accept caller_SP = ceiling+1.
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                entries = [list(row) for row in _base(slot)]
                entries[6][1] = f"#${_sp_guard_max_x(slot) + 1:02X}"
                self._assert_rejected(slot, entries, "upper compare")

    def test_rejects_wrap_only_upper_immediate(self):
        # R1 mutation: the pre-R1 $FC compare (still correct for $44) accepts
        # caller_SP $FC-$FF, whose 4-byte operand pushes wrap past the stack
        # page. It must be RED for $41/$4F.
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                entries = [list(row) for row in _base(slot)]
                entries[6][1] = "#$FC"
                self._assert_rejected(slot, entries, "upper compare")

    def test_rejects_over_strict_upper_immediate(self):
        # One below: caller_SP = the ceiling would be rejected (over-reject).
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                entries = [list(row) for row in _base(slot)]
                entries[6][1] = f"#${_sp_guard_max_x(slot) - 1:02X}"
                self._assert_rejected(slot, entries, "upper compare")

    def test_upper_is_per_slot(self):
        # $41/$4F carry the operand-push ceiling; $44 keeps the $FF default.
        self.assertEqual(_sp_guard_max_x(0x41), 0xF8)
        self.assertEqual(_sp_guard_max_x(0x4F), 0xF8)
        self.assertEqual(_sp_guard_max_x(0x44), 0xFC)
        self.assertEqual(_SP_GUARD_CALLER_SP_MAX[0x41], 0xFB)
        self.assertEqual(_SP_GUARD_CALLER_SP_MAX[0x4F], 0xFB)
        self.assertEqual(_SP_GUARD_CALLER_SP_MAX[0x44], 0xFF)

    def test_rejects_lower_compare_non_cpx(self):
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                entries = [list(row) for row in _base(slot)]
                entries[4][0] = "cpy"
                self._assert_rejected(slot, entries, "exact entry sequence")

    def test_rejects_branch_target(self):
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                rows = _rows(_base(slot))
                bcc, bcs = _edges(rows)
                with self.assertRaisesRegex(ValueError, "must be one stub"):
                    self._verify(slot, _base(slot),
                                 [(bcc[0], bcc[1]), (bcs[0], rows[9][0])])

    def test_rejects_reject_stub_sp_restore(self):
        # The stub must pop the guard's PHX and entry PHP: dropping either
        # returns through a corrupted stack. Branch targets stay the baseline
        # stub so the stub-shape check is the one under test.
        for slot in SLOTS:
            edges = _edges(_rows(_base(slot)))
            for index in (10, 11):
                with self.subTest(slot=hex(slot), index=index):
                    entries = [list(row) for row in _base(slot)]
                    entries[index][0] = "nop"
                    with self.assertRaisesRegex(ValueError, "exactly plx/plp/sec/rts"):
                        self._verify(slot, entries, edges)

    def test_rejects_missing_mpr6_restore_load(self):
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                restore = 0xE010
                bad = [(0xE000, 2, b"\x00\x00", "lda", "#$06"),
                       (0xE002, 2, b"\x00\x00", "tam", "#$40"),
                       (restore, 2, b"\x00\x00", "tam", "#$40")]
                with self.assertRaisesRegex(ValueError, "MPR6 restore load"):
                    _verify_dispatcher_restore_epilogue(slot, bad, restore)
                good = [(0xE000, 2, b"\x00\x00", "lda", "#$06"),
                        (0xE002, 2, b"\x00\x00", "tam", "#$40"),
                        (0xE00E, 2, b"\x00\x00", "lda", "$2100,x"),
                        (restore, 2, b"\x00\x00", "tam", "#$40")]
                _verify_dispatcher_restore_epilogue(slot, good, restore)


class TestGuardSources(unittest.TestCase):
    def _instance(self, slot):
        return (TRAMP / f"multibank_dispatcher_{slot:02X}.s").read_text(encoding="utf-8")

    def test_instance_floor_is_entry_bound_plus_jsr(self):
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                text = self._instance(slot)
                self.assertRegex(text, r"FAR_SP_GUARD\s*=\s*1")
                m = re.search(r"^FAR_SP_MIN\s*=\s*\$([0-9A-Fa-f]+)", text, re.MULTILINE)
                self.assertIsNotNone(m)
                self.assertEqual(int(m.group(1), 16),
                                 _DISPATCHER_ENTRY_MIN[slot] + 2)

    def test_guard_compares_are_derived_not_hardcoded(self):
        code = "\n".join(line.split(";")[0] for line in
                         (TRAMP / "far_call.inc").read_text(encoding="utf-8").splitlines())
        self.assertIn("cpx #FAR_SP_MIN_X", code)
        self.assertIn("cpx #FAR_SP_MAX_X", code)
        self.assertNotRegex(code, r"cpx\s+#\$[0-9A-Fa-f]{2}")
        self.assertIn("FAR_SP_MIN_X       = FAR_SP_MIN - FAR_SP_PROBE_BYTES", code)
        self.assertIn("FAR_SP_MAX_X       = FAR_SP_MAX - FAR_SP_PROBE_BYTES + 1", code)
        self.assertIn("FAR_SP_MAX = $FF", code)  # default for slots without an operand block

    def test_instance_ceiling_is_operand_push_bound(self):
        # $41/$4F push four operand bytes before the JSR: the ceiling is $FB
        # (pre-push S = $FF). Owner ruling: $FC-$FF rejected.
        for slot in SLOTS:
            with self.subTest(slot=hex(slot)):
                text = self._instance(slot)
                m = re.search(r"^FAR_SP_MAX\s*=\s*\$([0-9A-Fa-f]+)", text, re.MULTILINE)
                self.assertIsNotNone(m)
                self.assertEqual(int(m.group(1), 16),
                                 _SP_GUARD_CALLER_SP_MAX[slot])


if __name__ == "__main__":
    unittest.main()
