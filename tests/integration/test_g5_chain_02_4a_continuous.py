"""Continuous $02 -> $4A chain on ONE synthetic real-core run (Round 63).

Proves, in a single uninterrupted emulator execution (not aggregated
per-slot runs): JSR $E006 (CD_BASE 2-base, G5 image) returns, then
JSR $E0DE ($4A experimental preservation body) returns, then JSR $E057
($1D BM_FILES_DEV_V1, linked since Round 64) returns, then the payload
halts cleanly. Sentinel writes after each return are the same-run
witnesses. Control: identical payload on the cd_4a="stub" image traps
at $4A (x=$4A, second sentinel absent), giving the causal before/after pair.

Labels (honest): G5 experimental hybrid image. $02 here is the G5 2-base
body, $4A is EXPERIMENTAL preservation-only (genuine ABI UNKNOWN/BLOCKED);
the G5 stub control still traps $4A. Normal-DEV $4A is covered separately
by tests/integration/test_stage6_slot4a_dev.py (linked DEV override).
NOT DEV_CALLABLE. release_eligible=false.
Synthetic media only.
"""

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests" / "integration")]

SEL = 0x109
TRACK_SEL = 2
BUDGET = 20_000_000

PAYLOAD_ASM = r"""
.setcpu "huc6280"
.segment "CODE"
payload_entry:
    cld
    ldx #$FF
    txs
    ldx #$07
bz: lda #$00
    sta $2400,x
    dex
    bpl bz
    lda #$FF
    sta $2404
    lda #TRACKNUM
    sta $20F8
    lda #$00
    sta $20F9
    sta $20FA
    sta $20FD
    sta $20FE
    sta $20FF
    lda #$80
    sta $20FB
    lda #$01
    sta $20FC
    jsr $E006
    lda #$A1
    sta res_base+0
    jsr $E0DE
    lda #$A2
    sta res_base+1
    jsr $E057
    lda #$A3
    sta res_base+2
payload_halt:
    bra payload_halt
res_base:
    .res 16
"""


class Chain02To4aContinuous(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        from unittest.mock import patch
        import build_rom
        from build_ipl_loader_g5_2base import build_ipl_loader_g5_rom, parse_labels
        from geargrafx_api import compile_probe
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-r63-chain-")
        cls.out = Path(cls._tmp.name)
        dev_out = Path(cls._tmp.name) / "dev"
        with patch("sys.argv", ["build_rom.py", "--mode", "debug",
                                "--output", str(dev_out)]):
            assert build_rom.main() == 0
        orig = dev_out / "dev-only-not-compatible-syscard3.pce"
        assert orig.is_file()
        cls.sel = SEL
        cls.rom, cls.syms = build_ipl_loader_g5_rom(
            orig, cls.out, cls.sel, "debug", "r63chain", ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False, cd_4a="experimental")
        cls.rom_stub, cls.syms_stub = build_ipl_loader_g5_rom(
            orig, cls.out, cls.sel, "debug", "r63chain-stub", ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False)
        trace = cls.out / "ipl-loader-g5-r63chain.lbl"
        cls.labels = parse_labels(
            trace, ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        trace_stub = cls.out / "ipl-loader-g5-r63chain-stub.lbl"
        cls.labels_stub = parse_labels(
            trace_stub, ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        cls.probe = compile_probe(cls.out, "geargrafx_api_return_probe.cpp", "r63chain-probe")
        import geargrafx_ipl_loader as L
        cls.L = L

    @classmethod
    def tearDownClass(cls):
        import tempfile
        tmp = cls._tmp.name
        assert "pce-r63-chain-" in tmp and tmp.startswith(tempfile.gettempdir())
        cls._tmp.cleanup()

    def _run(self, name, rom, labels):
        import geargrafx_api_entry as Eentry
        CFG = ("MEMORY {\n    RAM: start = $3000, size = $0F00, file = %O;\n}\n"
               "SEGMENTS {\n    CODE: load = RAM, type = ro, start = $3000;\n}\n")
        o = self.out / name
        o.mkdir(exist_ok=True)
        src = o / (name + ".s")
        src.write_text(PAYLOAD_ASM, encoding="ascii")
        obj, binp, cfgp, lblp = (o / (name + ".o"), o / (name + ".bin"),
                                 o / (name + ".cfg"), o / (name + ".lbl"))
        cfgp.write_text(CFG, encoding="ascii")
        import environment
        ca65, ld65 = environment.executable("ca65"), environment.executable("ld65")
        subprocess.run([ca65, str(src), "-DTRACKNUM=2", "-o", str(obj), "-g"], check=True)
        subprocess.run([ld65, "-C", str(cfgp), "-o", str(binp), "-Ln", str(lblp),
                        str(obj)], check=True)
        text = lblp.read_text(encoding="ascii")
        syms = {}
        for line in text.splitlines():
            m = re.match(r"^al ([0-9A-Fa-f]{6}) \.(.+)$", line)
            if m:
                syms[m.group(2)] = int(m.group(1), 16)
        res_base = syms["res_base"] - 0x2800
        code = binp.read_bytes()
        body = self.L.body_for(code, 2)
        info = self.L.info_sector(2, 2, 0x3000, 0x3000, [0, 1, 2, 3, 4], 0,
                                  sum(body) & 0xFFFF)
        cue = self.L.make_disc(o, self.L.case_disc({"n": 2, "iplblk": 2}, body, info))
        halt = syms["payload_halt"]
        lab = o / (name + ".labels")
        lab.write_text(
            f"cd_halt_ok {halt:04x}\ncd_halt_fail {labels['cd_halt_fail']:04x}\n"
            f"cd_unexpected_interrupt {labels['cd_unexpected_interrupt']:04x}\n"
            f"api_unimplemented {labels['api_unimplemented']:04x}\n", encoding="ascii")
        rec = Eentry.run_probe(self.probe, rom, cue, lab, BUDGET, "synthetic")
        return rec, res_base

    def _trap_buffers(self, rec, labels, expect_x):
        self.assertIn("RUN", rec)
        runs = rec["RUN"]
        self.assertEqual(len(runs), 2)
        self.assertEqual(sorted(r["cycle"] for r in runs), ["cold", "warm"])
        bufs = {}
        for r in runs:
            self.assertEqual(r.get("reason"), "api_unimplemented")
            self.assertIs(r.get("halt_confirmed"), True)
            self.assertEqual(r.get("pc"), labels["api_unimplemented"])
            self.assertEqual(r.get("x"), expect_x)
            self.assertIs(r.get("apicall_truncated"), False)
            self.assertIs(r.get("ret_truncated"), False)
            bufs[r["cycle"]] = bytes.fromhex(r["buffer_hex"])
        self.assertEqual(bufs["cold"][:2048], bufs["warm"][:2048])
        return bufs

    def test_continuous_02_then_4a_then_1d_trap(self):
        # Round 64: $1D is linked (BM_FILES_DEV_V1) in the underlying DEV
        # ROM, so the G5 exp image now returns from $1D too (bufferX/Y are
        # whatever the $02/$4A chain left; the body returns success or a
        # DEV error code but always returns). Payload then halts cleanly.
        rec, res_base = self._run("exp", self.rom, self.labels)
        bufs = {}
        self.assertEqual(sorted(r["cycle"] for r in rec["RUN"]), ["cold", "warm"])
        for r in rec["RUN"]:
            self.assertIs(r.get("halt_confirmed"), True)
            self.assertEqual(r.get("reason"), "cd_halt_ok")
            self.assertIs(r.get("apicall_truncated"), False)
            self.assertIs(r.get("ret_truncated"), False)
            bufs[r["cycle"]] = bytes.fromhex(r["buffer_hex"])
        self.assertEqual(bufs["cold"][:2048], bufs["warm"][:2048])
        for cycle in ("cold", "warm"):
            buf = bufs[cycle]
            self.assertEqual(buf[res_base + 0], 0xA1, f"$02 did not return ({cycle})")
            self.assertEqual(buf[res_base + 1], 0xA2, f"$4A did not return after $02 ({cycle})")
            self.assertEqual(buf[res_base + 2], 0xA3, f"$1D did not return ({cycle})")

    def test_stub_control_traps_at_4a(self):
        rec, res_base = self._run("stub", self.rom_stub, self.labels_stub)
        bufs = self._trap_buffers(rec, self.labels_stub, 0x4A)
        for cycle in ("cold", "warm"):
            buf = bufs[cycle]
            self.assertEqual(buf[res_base + 0], 0xA1, f"$02 did not return ({cycle})")
            self.assertEqual(buf[res_base + 1], 0x00, f"$4A stub unexpectedly returned ({cycle})")


if __name__ == "__main__":
    unittest.main()
