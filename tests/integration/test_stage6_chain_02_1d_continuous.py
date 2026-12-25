"""Continuous $02 -> $1D chain in ONE normal-DEV run (Round 64, Lane F).

Single synthetic payload on the normal DEV boot path (Stage-5 IPL handoff,
same infrastructure as geargrafx_stage6_api_entry.py):
  JSR $E006 (CD_BASE DEV) -> sentinel A1
  -> stage BM_FILES_DEV_V1 fixture into BRAM window (MPR4=$F7 writes)
  -> JSR $E057 (BM_FILES DEV_V1) with buffer $3400 -> sentinel A2 on C=0,
     entry count (zp $1D) stored
  -> JSR $E05A (EX_GETVER control) -> sentinel A3 -> payload halt.
Asserts sentinels, count==2, and the exact caller-buffer bytes, cold and
warm. $4A is not in this payload: in the normal DEV ROM $4A still traps
(Owner O-01), so the genuine $02->$4A->$1D order remains blocked there;
the G5 experimental chain covers $02->$4A continuity separately.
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
from bm_files_dev_fixture import build_dev_bram_image

ENTRIES = [(b"SAVE01", 0x1234), (b"OPTION", 16)]
FIXTURE_PREFIX_LEN = 8 + 14 * len(ENTRIES) + 1  # magic + entries + terminator byte


def build_payload() -> bytes:
    img = build_dev_bram_image(ENTRIES)
    fixture = img[:FIXTURE_PREFIX_LEN]
    code = bytearray()
    def emit(*bs):
        code.extend(bs)
    # clear sentinels $2F80-$2F83
    emit(0xA9, 0x00)
    for a in (0x2F80, 0x2F81, 0x2F82, 0x2F83):
        emit(0x8D, a & 0xFF, a >> 8)
    # JSR $E006 (CD_BASE)
    emit(0x20, 0x06, 0xE0)
    emit(0xA9, 0xA1, 0x8D, 0x80, 0x2F)
    # stage fixture: save P + MPR4, map $F7, write bytes, restore
    emit(0x08)                # php
    emit(0x43, 0x10)  # tma #$10          # tma #$10
    emit(0x48)                # pha (save MPR4)
    emit(0xA9, 0xF7, 0x53, 0x10)  # lda #$F7; tam #$10   # lda #$F7; tam #$10
    for i, b in enumerate(fixture):
        emit(0xA9, b, 0x8D, (0x8000 + i) & 0xFF, (0x8000 + i) >> 8)  # BRAM window via MPR4=$F7 (CR64-01)
    emit(0x68, 0x53, 0x10)  # pla; tam #$10    # pla; tam #$10 (restore MPR4)
    emit(0x28)                # plp
    # JSR $E057 (BM_FILES DEV) with buffer $3400 via $20FA/$20FB
    emit(0xA9, 0x00, 0x8D, 0xFA, 0x20)
    emit(0xA9, 0x34, 0x8D, 0xFB, 0x20)
    emit(0x20, 0x57, 0xE0)
    # bcs fail (C=1) -> halt-self at fail marker; fail block appended after main halt
    emit(0xB0, 0x00)          # bcs +0 (patched below)
    bcs_pos = len(code) - 1
    emit(0xA9, 0xA2, 0x8D, 0x81, 0x2F)       # sentinel A2
    emit(0xA5, 0x1D, 0x8D, 0x82, 0x2F)       # lda $1D; sta $2F82 (count)
    emit(0x20, 0x5A, 0xE0)                   # jsr $E05A (EX_GETVER)
    emit(0xA9, 0xA3, 0x8D, 0x83, 0x2F)       # sentinel A3
    halt_pos = len(code)
    emit(0x80, 0xFE)                         # bra self (payload halt)
    fail_pos = len(code)
    emit(0x80, 0xFE)                         # fail halt (distinct address)
    code[bcs_pos] = (fail_pos - (bcs_pos + 1)) & 0xFF
    return bytes(code)


def _sentinels(run) -> bytes:
    buf = bytes.fromhex(run["buffer_hex"])
    at = 0x2F80 - t.BUFFER_BASE
    return buf[at:at + 4]


def _buffer(run) -> bytes:
    buf = bytes.fromhex(run["buffer_hex"])
    at = 0x3400 - t.BUFFER_BASE
    return buf[at:at + 28]


@unittest.skipUnless(True, "rom built on demand")
class Stage6Chain02To1dContinuous(unittest.TestCase):
    def test_continuous_02_1d_then_control(self):
        code = build_payload()
        halt = 0x3000 + len(code) - 4  # first bra self (main halt)
        dev = ROOT / "build" / "debug" / "bios-dev"
        if not (dev / "dev-only-not-compatible-syscard3.pce").is_file() or not (dev / "dev.lbl").is_file():
            import build_rom as _br
            _br.build(dev, mode="debug", root=ROOT)
        rom_bytes = (dev / "dev-only-not-compatible-syscard3.pce").read_bytes()
        symbols = t.parse_needed_labels(dev / "dev.lbl", T.NEEDED + ("api_unimplemented",))
        out = ROOT / "build" / "debug" / "stage6-chain-02-1d"
        out.mkdir(parents=True, exist_ok=True)
        probe = t.compile_probe(out, "geargrafx_cdread_probe.cpp", "geargrafx-stage6-chain-probe")
        with tempfile.TemporaryDirectory(prefix="pce-stage6-chain-") as tmp:
            folder = Path(tmp)
            labels = out / "labels.txt"
            labels.write_text("".join(f"{k} {v:04x}\n" for k, v in symbols.items())
                              + f"ipl_payload_halt {halt:04x}\n", encoding="ascii")
            disc = T.build_ipl_disc(folder / "chain", T.INDEX01, payload=code)
            variant = folder / "chain.pce"
            variant.write_bytes(rom_bytes)
            records = t.execute(probe, variant, disc, labels, t.STEP_BUDGET)
        self.assertEqual([r["cycle"] for r in records["RUN"]], ["cold", "warm"])
        expected_buf = build_dev_bram_image(ENTRIES)[8:8 + 28]
        for run in records["RUN"]:
            t.check_halt_confirmation(run)
            self.assertEqual(run["reason"], "ipl_payload_halt", run)
            self.assertEqual(run["pc"], halt, run)
            block = T.ipl_block(run)
            self.assertEqual((block["code"], block["stage"]), (0, 8))
            self.assertEqual(_sentinels(run), bytes((0xA1, 0xA2, 0x02, 0xA3)),
                             f"$02->$1D($1D count=2)->$1E chain broken: {_sentinels(run).hex()}")
            self.assertEqual(_buffer(run), expected_buf,
                             "BM_FILES_DEV_V1 buffer contents mismatch")


if __name__ == "__main__":
    unittest.main()
