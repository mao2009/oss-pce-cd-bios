"""CR64-01 negative-control: $1D must read BRAM ($F7 via MPR4=$8000 window),
not Work RAM ($2000 MPR1 window). Round 65.

One normal-DEV payload stages two different directories:
  - Work RAM $2000: valid magic + entry "WRONG_RAM" (the old buggy reads)
  - BRAM $8000 (MPR4=$F7): valid magic + entry "BRAM_OK"
then calls $E057 with buffer $3400. Correct behavior enumerates BRAM_OK
only; the pre-fix body read the WRAM directory (RED). Also asserts BRAM
bytes unchanged after the call (payload re-reads them) and MPR4 restored
(payload checks MPR4 via TMA after return).

BM_FILES_DEV_V1 is project-defined; genuine $1D ABI remains UNKNOWN.
Synthetic media/BRAM only; NOT compatible, release_eligible=false.
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests" / "integration")]

import geargrafx_1279_ipl_connect as T
import geargrafx_1274_boot_transition as t
from bm_files_dev_fixture import build_dev_bram_image, DEV_MAGIC

WRONG = build_dev_bram_image([(b"WRONG_RAM", 7)])[:8 + 14 + 1]
RIGHT = build_dev_bram_image([(b"BRAM_OK", 9)])[:8 + 14 + 1]
EXPECTED_BUF = build_dev_bram_image([(b"BRAM_OK", 9)])[8:8 + 14]


def _emit_writes(code: bytearray, base: int, data: bytes) -> None:
    for i, b in enumerate(data):
        code.extend((0xA9, b, 0x8D, (base + i) & 0xFF, (base + i) >> 8))


def build_payload(with_sed: bool) -> bytes:
    code = bytearray()
    def emit(*bs):
        code.extend(bs)
    emit(0xA9, 0x00)
    for a in (0x2F80, 0x2F81, 0x2F82, 0x2F83, 0x2F84):
        emit(0x8D, a & 0xFF, a >> 8)
    # WRONG directory into Work RAM $2000 (MPR1 window, already mapped)
    _emit_writes(code, 0x2000, WRONG)
    # RIGHT directory into BRAM $8000 via MPR4=$F7 (save/restore MPR4)
    emit(0x08)                # php
    emit(0x43, 0x10, 0x48)    # tma #$10; pha
    emit(0xA9, 0xF7, 0x53, 0x10)  # lda #$F7; tam #$10
    _emit_writes(code, 0x8000, RIGHT)
    emit(0x68, 0x53, 0x10)  # pla; tam #$10    # pla; tam #$10
    emit(0x28)                # plp
    if with_sed:
        emit(0xF8)            # sed (D=1 on entry to $1D)
    emit(0xA9, 0x00, 0x8D, 0xFA, 0x20)
    emit(0xA9, 0x34, 0x8D, 0xFB, 0x20)
    emit(0x20, 0x57, 0xE0)    # jsr $E057
    # after return: D must be restored to caller's (1 if with_sed else 0);
    # record P bit3 (D) into $2F84 low nibble via php/pla/and
    emit(0x08, 0x68)          # php; pla
    emit(0x29, 0x08)          # and #$08
    emit(0x8D, 0x84, 0x2F)
    emit(0xA9, 0xA1, 0x8D, 0x80, 0x2F)       # sentinel A1: $1D returned
    # verify BRAM first entry still "BRAM_OK": map MPR4=$F7, check $8008='B'
    emit(0x43, 0x10, 0x48)
    emit(0xA9, 0xF7, 0x53, 0x10)  # lda #$F7; tam #$10
    emit(0xAD, 0x08, 0x80)    # lda $8008
    emit(0xC9, 0x42)          # cmp #'B'
    bne_pos = len(code)
    emit(0xD0, 0x00)          # bne fail (patched)
    emit(0x68, 0x53, 0x10)  # pla; tam #$10    # pla; tam #$10 (restore MPR4)
    emit(0x20, 0x5A, 0xE0)    # jsr $E05A control
    emit(0xA9, 0xA2, 0x8D, 0x81, 0x2F)       # A2: downstream reached
    halt_pos = len(code)
    emit(0x80, 0xFE)          # bra self (payload halt)
    fail_pos = len(code)
    emit(0x68, 0x53, 0x10)  # pla; tam #$10    # restore MPR4 on fail path too
    emit(0x80, 0xFE)
    code[bne_pos + 1] = (fail_pos - (bne_pos + 2)) & 0xFF
    return bytes(code), halt_pos


def _run_case(test, with_sed: bool, expect_d_bit: int):
    code, halt_off = build_payload(with_sed)
    halt = 0x3000 + halt_off
    dev = ROOT / "build" / "debug" / "bios-dev"
    rom_bytes = (dev / "dev-only-not-compatible-syscard3.pce").read_bytes()
    symbols = t.parse_needed_labels(dev / "dev.lbl", T.NEEDED + ("api_unimplemented",))
    out = ROOT / "build" / "debug" / "stage6-bram-window"
    out.mkdir(parents=True, exist_ok=True)
    probe = t.compile_probe(out, "geargrafx_cdread_probe.cpp", "geargrafx-stage6-bram-probe")
    with tempfile.TemporaryDirectory(prefix="pce-bramwin-") as tmp:
        folder = Path(tmp)
        labels = out / ("labels-sed.txt" if with_sed else "labels.txt")
        labels.write_text("".join(f"{k} {v:04x}\n" for k, v in symbols.items())
                          + f"ipl_payload_halt {halt:04x}\n", encoding="ascii")
        disc = T.build_ipl_disc(folder / "case", T.INDEX01, payload=code)
        variant = folder / "case.pce"
        variant.write_bytes(rom_bytes)
        records = t.execute(probe, variant, disc, labels, t.STEP_BUDGET)
    test.assertEqual([r["cycle"] for r in records["RUN"]], ["cold", "warm"])
    for run in records["RUN"]:
        t.check_halt_confirmation(run)
        test.assertEqual(run["reason"], "ipl_payload_halt", run)
        test.assertEqual(run["pc"], halt, run)
        buf = bytes.fromhex(run["buffer_hex"])
        def at(addr, n=1):
            return buf[addr - t.BUFFER_BASE:addr - t.BUFFER_BASE + n]
        test.assertEqual(at(0x2F80), b"\xa1", "sentinel A1 missing")
        test.assertEqual(at(0x2F81), b"\xa2", "BRAM re-read/downstream failed")
        test.assertEqual(at(0x2F84)[0] & 0x08, expect_d_bit,
                         f"D flag not restored (got {at(0x2F84)[0]:#x})")
        test.assertEqual(at(0x3400, 14), EXPECTED_BUF,
                         f"buffer must contain BRAM_OK entry, got {at(0x3400,14)!r}")


@unittest.skipUnless((ROOT / "build" / "debug" / "bios-dev" / "dev-only-not-compatible-syscard3.pce").is_file(),
                     "run make dev-rom first")
class BmFilesBramWindow(unittest.TestCase):
    def test_reads_bram_not_work_ram_d0(self):
        _run_case(self, with_sed=False, expect_d_bit=0)

    def test_reads_bram_not_work_ram_d1(self):
        _run_case(self, with_sed=True, expect_d_bit=0x08)


if __name__ == "__main__":
    unittest.main()
