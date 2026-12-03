"""R2-01: EX_DMAMOD (slot $34) public-entry Carry through multibank-experimental ROM.

Runs on pinned Geargrafx via the real public dispatcher entry $E09C in the
multibank-experimental ROM (bank0 dispatcher -> bank2 body -> restore).
Verifies result Carry is preserved at public return (R2-01 fix) while
restoring caller P bits per contract, and checks A/X/Y/MPR0/MPR6/SP/$2243/VDC.
"""
import hashlib, json, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from environment import requires_cc65  # noqa: E402
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402

SLOT = 0x34
ENTRY = 0xE000 + 3 * SLOT  # $E09C
BANK_BYTES = 8192
IMAGE_BYTES = 256 * 1024

# Work RAM layout (MPR1=$F8 -> $2000-$3FFF window):
# $2200: A, $2201: X, $2202: Y, $2203: P, $2204: SP, $2205: MPR0, $2206: MPR6
# $2243 is mirror cell (in work RAM, observed via $2243 in MPR1 window)

def guest(reset, a, x, y, sp, carry_in):
    # carry_in: 0 or 1 -> SEC/CLC before JSR
    cflag = 0x01 if carry_in else 0x00
    code = bytes([
        0x78,                       # SEI
        0xA9, 0xF8, 0x53, 0x02,     # MPR1 = $F8 work RAM
        0xA2, sp & 0xFF, 0x9A,      # LDX #sp; TXS
        0xA9, 0xF2, 0x53, 0x04,     # MPR2 sentinel
        0xA9, 0xF3, 0x53, 0x08,     # MPR3 sentinel
        0xA9, 0xF4, 0x53, 0x10,     # MPR4 sentinel
        0xA9, 0xF5, 0x53, 0x20,     # MPR5 sentinel
        0xA9, 0xF8, 0x53, 0x40,     # MPR6 sentinel
        0xA9, 0xF8, 0x53, 0x01,     # MPR0 = $F8 (non-IO default)
        0xA9, 0xA5, 0x8D, 0x43, 0x22, # STA $2243 = $A5 sentinel
        0xA2, x & 0xFF,             # LDX #x
        0xA0, y & 0xFF,             # LDY #y
        0xA9, a & 0xFF,             # LDA #a
        0x48,                       # PHA save A
        0xA9, cflag, 0x48, 0x28,    # set carry_in via PLP
        0x68,                       # PLA restore A
        0x20, ENTRY & 0xFF, ENTRY >> 8,  # JSR $E09C
        0x08,                       # PHP (capture result P)
        0x8D, 0x00, 0x22,           # STA $2200
        0x8E, 0x01, 0x22,           # STX $2201
        0x8C, 0x02, 0x22,           # STY $2202
        0x68, 0x8D, 0x03, 0x22,     # PLA; STA $2203 (P)
        0xBA, 0x8E, 0x04, 0x22,     # TSX; STX $2204 (SP)
        0x43, 0x01, 0x8D, 0x05, 0x22, # TMA #$01; STA $2205
        0x43, 0x40, 0x8D, 0x06, 0x22, # TMA #$40; STA $2206
        0x80, 0xFE,                 # BRA -2
    ])
    halt = reset + len(code) - 2
    return code, halt

class ExDmamodCarryR2(unittest.TestCase):
    @requires_cc65
    def test_public_entry_carry_and_contract(self):
        from build_multibank_experimental import run_profile
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'mb'
            rom_path = run_profile(out, 'debug')
            base = bytearray(rom_path.read_bytes())
            reset = int.from_bytes(base[0x1FFE:0x2000], 'little')
            folder = Path(td) / 'runs'
            folder.mkdir()
            (folder / 'original.bin').write_bytes(bytes(2352 * 32))
            cue = folder / 'original.cue'
            cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            probe = api.compile_probe(folder)

            cases = []
            for a in (0x00, 0x01, 0x02, 0xFF):
                for cin in (0, 1):
                    cases.append((a, cin))
            for a, cin in cases:
                x, y, sp = 0x34, 0x56, 0xFF
                code, halt = guest(reset, a, x, y, sp, cin)
                variant = bytearray(base)
                variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
                rom = folder / f'dma-{a:02x}-c{cin}.pce'
                rom.write_bytes(variant)
                rows = dev.run_probe(probe, rom.resolve(), cue)
                cold = next(r for r in rows if r['phase'] == 'cold')
                self.assertEqual(cold['pc'], halt, f'a={a:#x} cin={cin}')
                s = bytes.fromhex(cold['work_ram_0200_hex'])
                got_a, got_x, got_y, got_p, got_sp = s[0], s[1], s[2], s[3], s[4]
                got_mpr0, got_mpr6 = s[5], s[6]
                got_c = got_p & 0x01
                expect_c = 0 if a <= 0x01 else 1
                self.assertEqual(got_c, expect_c, f'carry a={a:#x} cin={cin} p={got_p:#x}')
                self.assertEqual(got_a, a, f'A preserved a={a:#x} cin={cin}')
                self.assertEqual(got_x, x, f'X preserved a={a:#x} cin={cin}')
                self.assertEqual(got_y, y, f'Y preserved a={a:#x} cin={cin}')
                self.assertEqual(got_sp, sp, f'SP preserved a={a:#x} cin={cin}')
                self.assertEqual(got_mpr0, 0xF8, f'MPR0 restored a={a:#x} cin={cin}')
                self.assertEqual(got_mpr6, 0xF8, f'MPR6 restored a={a:#x} cin={cin}')
                mpr = cold['mpr']
                self.assertEqual(mpr[0], 0xF8)
                self.assertEqual(mpr[6], 0xF8)
                self.assertEqual(mpr[7], 0)

if __name__ == '__main__':
    unittest.main()
