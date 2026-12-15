"""#1233 R9: mutation tests for the $44 caller-SP guard shape verifier.

`_verify_sp_guard(0x44, ...)` pins the linked guard shape, not the source
comments. Each case starts from an ACCEPTED baseline (the nine-instruction
guard prefix, the normal path RTS and the four-instruction reject stub) and
mutates exactly one thing. Cases tagged "pre-existing" were already rejected
by the #1233 verifier; cases tagged "R9" were accepted before the R9
strengthening (RED) and are rejected now (GREEN):

- lower CPX -> CPY                    R9  (lower compare must be CPX)
- lower immediate                     pre-existing
- upper immediate                     pre-existing
- guard position (NOP after SEI)       R9  (exact expected position)
- BCC/BCS positions swapped            R9  (exact branch positions)
- second branch target                pre-existing
- reject stub return RTS -> BRK       pre-existing
- extra RTS on the normal path        R9  (paths cannot be confused)
- SEC on the normal path              R9  (paths cannot be confused)

Pure unit test: no cc65 or linked ROM is needed.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_multibank_experimental import _sp_guard_max_x, _verify_sp_guard  # noqa: E402

ENTRY_MIN = 0x07
# $44 has no caller operand-push block, so its ceiling stays the $FF default
# and the upper compare is the wrap threshold $FC.
BASE = [
    ("php", ""), ("sei", ""), ("phx", ""), ("tsx", ""),
    ("cpx", "#$05"), ("bcc", "@reject"), ("cpx", f"#${_sp_guard_max_x(0x44):02X}"),
    ("bcs", "@reject"),
    ("plx", ""), ("rts", ""),
    ("plx", ""), ("plp", ""), ("sec", ""), ("rts", ""),
]


def _rows(entries):
    rows, address = [], 0xE000
    for mnemonic, operand in entries:
        rows.append((address, 1, b"\x00", mnemonic, operand))
        address += 1
    return rows


def _edges(rows):
    """BCC/BCS edges to the last PLX (the reject stub), as the scan builds them."""
    by_mnemonic = {}
    for address, _size, _raw, mnemonic, _operand in rows:
        by_mnemonic.setdefault(mnemonic, []).append(address)
    stub = by_mnemonic["plx"][-1]
    return [(by_mnemonic["bcc"][0], stub), (by_mnemonic["bcs"][0], stub)]


class TestSlot44SpGuardVerifier(unittest.TestCase):
    def _verify(self, entries, edges=None):
        rows = _rows(entries)
        return _verify_sp_guard(
            0x44, rows, _edges(rows) if edges is None else edges, [], None, ENTRY_MIN)

    def _assert_rejected(self, entries, error):
        with self.assertRaisesRegex(ValueError, error):
            self._verify(entries)

    def test_accepts_linked_shape(self):
        self._verify(BASE)

    def test_rejects_lower_compare_non_cpx(self):
        # R9: the probe reads X = S, so the lower compare must be CPX.
        entries = [list(row) for row in BASE]
        entries[4][0] = "cpy"
        self._assert_rejected(entries, "exact entry sequence")

    def test_rejects_lower_immediate(self):
        entries = [list(row) for row in BASE]
        entries[4][1] = "#$06"
        self._assert_rejected(entries, "low compare")

    def test_rejects_upper_immediate(self):
        entries = [list(row) for row in BASE]
        entries[6][1] = "#$FD"
        self._assert_rejected(entries, "upper compare")

    def test_rejects_operand_push_ceiling(self):
        # R1 regression: $44's range is unchanged. The $41/$4F ceiling $F8
        # must not be borrowed here (it would reject caller_SP $FC-$FF, which
        # $44 accepts as before).
        entries = [list(row) for row in BASE]
        entries[6][1] = "#$F8"
        self._assert_rejected(entries, "upper compare")

    def test_rejects_moved_guard_position(self):
        # R9: an instruction inserted between SEI and PHX moves the whole
        # probe; the neighbourhood checks alone used to accept this.
        entries = [list(row) for row in BASE]
        entries.insert(2, ["nop", ""])
        self._assert_rejected([tuple(row) for row in entries],
                              "exact entry sequence")

    def test_rejects_swapped_branch_positions(self):
        # R9: BCS must be the second branch; swapping the compare/branch
        # blocks keeps both mnemonics but changes the instruction sequence.
        entries = [list(row) for row in BASE]
        entries[6], entries[7] = entries[7], entries[6]
        self._assert_rejected([tuple(row) for row in entries], "exact entry sequence")

    def test_rejects_second_branch_target(self):
        rows = _rows(BASE)
        bcc, bcs = _edges(rows)
        with self.assertRaisesRegex(ValueError, "must be one stub"):
            self._verify(BASE, [(bcc[0], bcc[1]), (bcs[0], rows[9][0])])

    def test_rejects_reject_stub_return(self):
        entries = [list(row) for row in BASE]
        entries[13][0] = "brk"
        self._assert_rejected([tuple(row) for row in entries],
                              "exactly plx/plp/sec/rts")

    def test_rejects_extra_rts_on_normal_path(self):
        # R9: a second RTS before the stub used to pass the shape checks; it
        # lets the normal path return through the stub address.
        entries = [list(row) for row in BASE]
        entries.insert(10, ["rts", ""])
        self._assert_rejected([tuple(row) for row in entries],
                              "normal and reject paths are confused")

    def test_rejects_sec_on_normal_path(self):
        # R9: SEC is the reject signal; on the normal path it would report a
        # spurious reject. The stub shape alone does not see it.
        entries = [list(row) for row in BASE]
        entries.insert(9, ["sec", ""])
        self._assert_rejected([tuple(row) for row in entries],
                              "SEC is the reject signal")


if __name__ == "__main__":
    unittest.main()
