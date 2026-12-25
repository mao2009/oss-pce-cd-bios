"""Stage-6 real-core check of the normal-DEV $4A (KEY_BIOS/EX_MEMOPEN) body.

Synthetic media only. The normal DEV ROM links src/overrides/slot_4A.s in
OVERRIDES; $E0DE now returns the DEV contract (A=$68, X=$83, P=$00, Y
preserved, SP/MPR balanced) instead of trapping. This test calls the entry
THREE times with distinct entry A/X/Y/P (T=0, I=1; C=1, C=0, V|D|I), snapshots
the exact entry registers/flags immediately before each JSR, records
A/X/Y/P/SP/MPR1 after each call, and asserts the contract cold+warm.
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "tools"), str(HERE)]

import geargrafx_1279_ipl_connect as T
import geargrafx_1274_boot_transition as t

RES = 0x2F00


PRE_OFFSETS = (27, 31, 35)  # pre-call A/X/Y/P snapshots for calls 1/2/3
P_MASK = 0xCF               # PHP pushes B=1 and the core pushes T=0


def build_payload() -> bytes:
    code = bytearray()

    def emit(*bs):
        code.extend(bs)

    def word(addr):
        return addr & 0xFF, addr >> 8

    def emit_pre_call_snapshot(off):
        """Record exact entry A/X/Y/P immediately before JSR, then restore them.

        STA/STX/STY leave flags untouched; PHP pushes a copy of P at $2101,X
        after TSX (this pinned core hardwires STACK_ADDR=$2100); LDX/LDY/LDA
        absolute + PLP restore entry P exactly and pop the copy so SP at JSR
        matches the pre-snapshot SP.
        """
        emit(0x8D, *word(RES + off))         # STA preA
        emit(0x8E, *word(RES + off + 1))     # STX preX
        emit(0x8C, *word(RES + off + 2))     # STY preY
        emit(0x08, 0xBA, 0xBD, 0x01, 0x21)   # PHP; TSX; LDA $2101,X (stack P copy)
        emit(0x8D, *word(RES + off + 3))     # STA preP
        emit(0xAE, *word(RES + off + 1))     # LDX preX
        emit(0xAC, *word(RES + off + 2))     # LDY preY
        emit(0xAD, *word(RES + off))         # LDA preA
        emit(0x28)                           # PLP -> exact entry P

    # First call: entry A=$11 X=$22 Y=$33 P=$05 (I=1, C=1), MPR1=$F8, SP=$FF.
    # Setup (SEI, MPR, SP) precedes the final entry state (PHA/PLP of POPEN).
    emit(0x78)  # SEI
    emit(0xA9, 0xF8, 0x53, 0x02)  # LDA #$F8; TAM #$02 (MPR1=work RAM)
    emit(0xA2, 0xFF, 0x9A)  # LDX #$FF; TXS
    emit(0xA9, 0x05, 0x48)  # LDA #POPEN (I=1,C=1); PHA
    emit(0xA2, 0x22, 0xA0, 0x33, 0xA9, 0x11)  # LDX #$22; LDY #$33; LDA #AONE
    emit(0x28)  # PLP -> exact entry P (A stays #AONE)
    emit_pre_call_snapshot(PRE_OFFSETS[0])
    emit(0x20, 0xDE, 0xE0)  # JSR $E0DE
    # record first
    emit(0x8D, RES & 0xFF, RES >> 8)  # STA res+0
    emit(0x8E, (RES + 1) & 0xFF, (RES + 1) >> 8)  # STX
    emit(0x8C, (RES + 2) & 0xFF, (RES + 2) >> 8)  # STY
    emit(0x08, 0x68)  # PHP; PLA
    emit(0x8D, (RES + 3) & 0xFF, (RES + 3) >> 8)  # STA P
    emit(0xBA, 0x8A, 0x8D, (RES + 4) & 0xFF, (RES + 4) >> 8)  # TSX; TXA; STA SP
    # MPR1
    emit(0x43, 0x02)  # TMA #$02
    emit(0x8D, (RES + 5) & 0xFF, (RES + 5) >> 8)

    # Second call: entry A=$22 X=$44 Y=$55 P=$04 (I=1, C=0).
    emit(0x78)  # SEI
    emit(0xA9, 0xF8, 0x53, 0x02)
    emit(0xA2, 0xFF, 0x9A)
    emit(0xA9, 0x04, 0x48)  # LDA #POPEN (I=1,C=0); PHA
    emit(0xA2, 0x44, 0xA0, 0x55, 0xA9, 0x22)  # LDX; LDY; LDA #ATWO
    emit(0x28)  # PLP
    emit_pre_call_snapshot(PRE_OFFSETS[1])
    emit(0x20, 0xDE, 0xE0)
    emit(0x8D, (RES + 6) & 0xFF, (RES + 6) >> 8)
    emit(0x8E, (RES + 7) & 0xFF, (RES + 7) >> 8)
    emit(0x8C, (RES + 8) & 0xFF, (RES + 8) >> 8)
    emit(0x08, 0x68)
    emit(0x8D, (RES + 9) & 0xFF, (RES + 9) >> 8)
    emit(0xBA, 0x8A, 0x8D, (RES + 10) & 0xFF, (RES + 10) >> 8)
    emit(0x43, 0x02)
    emit(0x8D, (RES + 11) & 0xFF, (RES + 11) >> 8)

    # Third call: entry A=$77 X=$66 Y=$99 P=$4C (V|D|I, T=0 precondition kept),
    # with sentinel MPR0/2/4/5/6 values the body must not disturb.
    # Records pre-call MPR3 at +26 and all MPRs after the call at +18..+25.
    emit(0x78)  # SEI
    emit(0x43, 0x08)  # TMA #$08 (MPR3, payload window)
    emit(0x8D, (RES + 26) & 0xFF, (RES + 26) >> 8)
    emit(0xA9, 0xF8, 0x53, 0x02)  # MPR1 = $F8
    emit(0xA9, 0xEE, 0x53, 0x01)  # MPR0 = $EE sentinel
    emit(0xA9, 0x82, 0x53, 0x04)  # MPR2 = $82 sentinel
    emit(0xA9, 0x83, 0x53, 0x10)  # MPR4 = $83 sentinel
    emit(0xA9, 0x84, 0x53, 0x20)  # MPR5 = $84 sentinel
    emit(0xA9, 0x85, 0x53, 0x40)  # MPR6 = $85 sentinel
    emit(0xA2, 0xFF, 0x9A)  # LDX #$FF; TXS
    emit(0xA9, 0x4C, 0x48)  # LDA #POPEN (V|D|I); PHA
    emit(0xA2, 0x66, 0xA0, 0x99, 0xA9, 0x77)  # LDX; LDY; LDA #ATHREE
    emit(0x28)  # PLP
    emit_pre_call_snapshot(PRE_OFFSETS[2])
    emit(0x20, 0xDE, 0xE0)
    emit(0x8D, (RES + 12) & 0xFF, (RES + 12) >> 8)
    emit(0x8E, (RES + 13) & 0xFF, (RES + 13) >> 8)
    emit(0x8C, (RES + 14) & 0xFF, (RES + 14) >> 8)
    emit(0x08, 0x68)
    emit(0x8D, (RES + 15) & 0xFF, (RES + 15) >> 8)
    emit(0xBA, 0x8A, 0x8D, (RES + 16) & 0xFF, (RES + 16) >> 8)
    for i, mask in enumerate((0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80)):
        emit(0x43, mask)  # TMA MPRi
        emit(0x8D, (RES + 18 + i) & 0xFF, (RES + 18 + i) >> 8)

    # halt
    halt_pos = len(code)
    emit(0x80, 0xFE)
    return bytes(code), 0x3000 + halt_pos


class Stage6Slot4aDev(unittest.TestCase):
    def test_slot4a_dev_contract(self):
        code, halt = build_payload()
        dev = ROOT / "build" / "debug" / "bios-dev"
        # freshness build
        stale = not (dev / "dev-only-not-compatible-syscard3.pce").is_file() or not (dev / "dev.lbl").is_file()
        if not stale:
            import os
            rom_mtime = (dev / "dev-only-not-compatible-syscard3.pce").stat().st_mtime
            src_root = ROOT / "src"
            newest = 0.0
            for pat in ("*.s", "*.cfg", "*.inc"):
                for f in src_root.rglob(pat):
                    newest = max(newest, f.stat().st_mtime)
            stale = newest > rom_mtime
        if stale:
            import build_rom
            dev.mkdir(parents=True, exist_ok=True)
            build_rom.build(dev, mode="debug", root=ROOT)
        rom_bytes = (dev / "dev-only-not-compatible-syscard3.pce").read_bytes()
        symbols = t.parse_needed_labels(dev / "dev.lbl", T.NEEDED)
        out = ROOT / "build" / "debug" / "stage6-slot4a-dev"
        out.mkdir(parents=True, exist_ok=True)
        probe = t.compile_probe(out, "geargrafx_cdread_probe.cpp", "geargrafx-stage6-slot4a-probe")
        with tempfile.TemporaryDirectory(prefix="pce-stage6-slot4a-") as tmp:
            folder = Path(tmp)
            labels = out / "labels.txt"
            labels.write_text("".join(f"{k} {v:04x}\n" for k, v in symbols.items())
                              + f"ipl_payload_halt {halt:04x}\n", encoding="ascii")
            disc = T.build_ipl_disc(folder / "slot4a", T.INDEX01, payload=code)
            variant = folder / "slot4a.pce"
            variant.write_bytes(rom_bytes)
            records = t.execute(probe, variant, disc, labels, t.STEP_BUDGET)
        self.assertEqual([r["cycle"] for r in records["RUN"]], ["cold", "warm"])
        for run in records["RUN"]:
            t.check_halt_confirmation(run)
            self.assertEqual(run["reason"], "ipl_payload_halt", run)
            self.assertEqual(run["pc"], halt, run)
            buf = bytes.fromhex(run["buffer_hex"])
            at = RES - t.BUFFER_BASE
            chunk = buf[at:at + 39]
            # Exact entry state immediately before each JSR (proves the setup
            # order did not clobber intended A/X/Y/P).
            entries = ((0x11, 0x22, 0x33, 0x05),
                       (0x22, 0x44, 0x55, 0x04),
                       (0x77, 0x66, 0x99, 0x4C))
            for off, want in zip(PRE_OFFSETS, entries):
                pre_a, pre_x, pre_y, pre_p = chunk[off:off + 4]
                self.assertEqual((pre_a, pre_x, pre_y, pre_p & P_MASK), want, run)
            # first
            a, x, y, p, sp, mpr1 = chunk[0], chunk[1], chunk[2], chunk[3], chunk[4], chunk[5]
            self.assertEqual((a, x), (0x68, 0x83), run)
            self.assertEqual(p & ~0x10, 0x00, run)
            self.assertEqual(y, 0x33, run)
            self.assertEqual(mpr1, 0xF8, run)
            # second
            a2, x2, y2, p2, sp2, mpr12 = chunk[6], chunk[7], chunk[8], chunk[9], chunk[10], chunk[11]
            self.assertEqual((a2, x2), (0x68, 0x83), run)
            self.assertEqual(p2 & ~0x10, 0x00, run)
            self.assertEqual(y2, 0x55, run)
            self.assertEqual(mpr12, 0xF8, run)
            # third (entry V|D|I set: CLV/CLD must clear them in the exit P)
            a3, x3, y3, p3, sp3 = chunk[12], chunk[13], chunk[14], chunk[15], chunk[16]
            self.assertEqual((a3, x3), (0x68, 0x83), run)
            self.assertEqual(p3 & ~0x10, 0x00, run)
            self.assertEqual(y3, 0x99, run)
            mprs_after = chunk[18:26]
            self.assertEqual(mprs_after[0], 0xEE, run)  # MPR0 sentinel
            self.assertEqual(mprs_after[1], 0xF8, run)  # MPR1
            self.assertEqual(mprs_after[2], 0x82, run)  # MPR2 sentinel
            self.assertEqual(mprs_after[3], chunk[26], run)  # MPR3 unchanged
            self.assertEqual(mprs_after[4], 0x83, run)  # MPR4 sentinel
            self.assertEqual(mprs_after[5], 0x84, run)  # MPR5 sentinel
            self.assertEqual(mprs_after[6], 0x85, run)  # MPR6 sentinel
            self.assertEqual(mprs_after[7], 0x00, run)  # MPR7 (bank0) unchanged
            # SP balanced (all same pre value FF)
            self.assertEqual(sp, 0xFF, run)
            self.assertEqual(sp2, 0xFF, run)
            self.assertEqual(sp3, 0xFF, run)


if __name__ == "__main__":
    unittest.main()
