"""Host tests for the experimental slot-$02 table-redirect helper.

Re-pinned for the linked $02 CD_BASE override + G5 table redirect: $02 is a
linked DEV wrapper, so the experimental builder redirects the $E006 table entry
from api_slot_02 to cd_base_proto_entry (the retired 5-byte fallback->JMP patch
helper is gone). The redirect is fail-closed and never touches the normal ROM
(normal build does not link the proto; only the experimental builder patches
its own copy).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import build_experimental_bios_boot as U
from build_experimental_bios_boot import _redirect_slot02_to_proto

SLOT02 = 0xE10A
PROTO = 0xF000


def _bank(slot02=SLOT02, unimpl=0xE245, proto=PROTO):
    bank = bytearray(b"\xFF" * 8192)
    off = slot02 - 0xE000
    bank[off:off + 5] = bytes((0xA2, 0x02, 0x4C, unimpl & 0xFF, (unimpl >> 8) & 0xFF))
    bank[U._SLOT02_TABLE:U._SLOT02_TABLE + 3] = bytes((0x4C, slot02 & 0xFF, slot02 >> 8))
    bank[proto - 0xE000:proto - 0xE000 + 2] = bytes((0x08, 0x48))  # PHP, PHA: proto prologue
    return bytes(bank)


class RedirectTests(unittest.TestCase):
    def test_redirect_changes_exactly_the_table_target(self):
        bank = _bank()
        patched = _redirect_slot02_to_proto(bank, SLOT02, PROTO)
        self.assertEqual(patched[U._SLOT02_TABLE:U._SLOT02_TABLE + 3],
                         bytes((0x4C, 0x00, 0xF0)))
        # JMP opcode coincides; only the two target bytes change.
        self.assertEqual([i for i in range(len(bank)) if bank[i] != patched[i]],
                         [U._SLOT02_TABLE + 1, U._SLOT02_TABLE + 2])
        off = SLOT02 - 0xE000
        self.assertEqual(patched[off:off + 5], bytes(bank[off:off + 5]))

    def test_redirect_refuses_unexpected_table(self):
        bank = bytearray(_bank())
        bank[U._SLOT02_TABLE + 1] = 0x00
        with self.assertRaises(ValueError):
            _redirect_slot02_to_proto(bytes(bank), SLOT02, PROTO)

    def test_redirect_refuses_bad_addresses(self):
        bank = _bank()
        with self.assertRaises(ValueError):
            _redirect_slot02_to_proto(bank, 0xD000, PROTO)
        with self.assertRaises(ValueError):
            _redirect_slot02_to_proto(bank, SLOT02, 0xE050)
        with self.assertRaises(ValueError):
            _redirect_slot02_to_proto(bank, SLOT02, 0x1000)

    def test_redirect_refuses_proto_without_prologue(self):
        bank = bytearray(_bank())
        bank[PROTO - 0xE000] = 0xEA
        with self.assertRaises(ValueError):
            _redirect_slot02_to_proto(bytes(bank), SLOT02, PROTO)

    def test_table_constant_is_e006(self):
        self.assertEqual(U._SLOT02_TABLE, 3 * 0x02)
        self.assertEqual(0xE000 + U._SLOT02_TABLE, 0xE006)


if __name__ == "__main__":
    unittest.main()
