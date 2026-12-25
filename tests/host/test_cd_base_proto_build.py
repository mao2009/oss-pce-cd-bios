"""Host tests for the experimental slot-$02 patch helper.

Proves the 5-byte fallback->JMP replacement is fail-closed and never touches
the normal ROM (normal build does not link the proto; only the experimental
builder patches its own copy).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from build_experimental_bios_boot import _patch_slot02_to_proto


def _bank(slot02=0xE10A, unimpl=0xE245, proto=0xF000):
    bank = bytearray(b"\xFF" * 8192)
    off = slot02 - 0xE000
    bank[off:off + 5] = bytes((0xA2, 0x02, 0x4C, unimpl & 0xFF, (unimpl >> 8) & 0xFF))
    return bytes(bank)


# src/overrides/slot_02.s prologue: php; phx; tma #$40; tax (PR #1340).
_OVERRIDE_PROLOGUE = bytes((0x08, 0xDA, 0x43, 0x40, 0xAA))


def _override_bank(slot02=0xE224, table_target=None):
    bank = bytearray(b"\xFF" * 8192)
    off = slot02 - 0xE000
    bank[off:off + 5] = _OVERRIDE_PROLOGUE
    target = slot02 if table_target is None else table_target
    bank[6:9] = bytes((0x4C, target & 0xFF, (target >> 8) & 0xFF))
    return bytes(bank)


class PatchTests(unittest.TestCase):
    def test_patch_replaces_exactly_five_bytes(self):
        bank = _bank()
        patched = _patch_slot02_to_proto(bank, 0xE10A, 0xE245, 0xF000)
        off = 0xE10A - 0xE000
        self.assertEqual(patched[off:off + 5], bytes((0x4C, 0x00, 0xF0, 0xEA, 0xEA)))
        diffs = [i for i in range(len(bank)) if bank[i] != patched[i]]
        self.assertEqual(diffs, list(range(off, off + 5)))

    def test_patch_refuses_wrong_prebytes(self):
        bank = bytearray(_bank())
        bank[0x10A] = 0x00
        with self.assertRaises(ValueError):
            _patch_slot02_to_proto(bytes(bank), 0xE10A, 0xE245, 0xF000)

    def test_patch_accepts_linked_override_prologue_with_table_identity(self):
        # Real $02 DEV override (PR #1340) linked at $E224 in G5 bank0: the
        # table entry must jump to api_slot_02 and the addr must sit in the
        # OVERRIDES range below the $E800 probe overlay (mirrors the $33
        # precedent in tools/build_slot02_return_loader.py patch_preview).
        bank = _override_bank()
        patched = _patch_slot02_to_proto(bank, 0xE224, 0xE222, 0xF000)
        off = 0xE224 - 0xE000
        self.assertEqual(patched[off:off + 5], bytes((0x4C, 0x00, 0xF0, 0xEA, 0xEA)))
        diffs = [i for i in range(len(bank)) if bank[i] != patched[i]]
        self.assertEqual(diffs, list(range(off, off + 5)))

    def test_patch_refuses_override_prologue_without_table_identity(self):
        bank = _override_bank(table_target=0xE300)
        with self.assertRaises(ValueError):
            _patch_slot02_to_proto(bank, 0xE224, 0xE222, 0xF000)

    def test_patch_refuses_override_prologue_when_table_not_jmp(self):
        bank = bytearray(_override_bank())
        bank[6] = 0xFF
        with self.assertRaises(ValueError):
            _patch_slot02_to_proto(bytes(bank), 0xE224, 0xE222, 0xF000)

    def test_patch_refuses_override_prologue_outside_overrides_range(self):
        # Prologue bytes at a BOOT-range address are not the linked override:
        # table identity alone must not rescue an out-of-range address.
        bank = _override_bank(slot02=0xF000)
        with self.assertRaises(ValueError):
            _patch_slot02_to_proto(bank, 0xF000, 0xE222, 0xF100)

    def test_patch_refuses_bad_addresses(self):
        bank = _bank()
        with self.assertRaises(ValueError):
            _patch_slot02_to_proto(bank, 0xD000, 0xE245, 0xF000)
        with self.assertRaises(ValueError):
            _patch_slot02_to_proto(bank, 0xE10A, 0xE245, 0xE050)
        with self.assertRaises(ValueError):
            _patch_slot02_to_proto(bank, 0xE10A, 0x1000, 0xF000)


if __name__ == "__main__":
    unittest.main()
