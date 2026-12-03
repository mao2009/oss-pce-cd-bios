"""Issue #844 C4: marker invalidation experiment (EXPERIMENTAL PROFILE ONLY).

Compares current loader vs C4 marker-invalidation loader on identical synthetic
fixtures. C4 is a test-only/experimental candidate: no production adoption,
no Owner approval implied. release_eligible=false.

C4 candidate (as tested): after final READ(6)/copy/sum, before IPLJMP, write
$00 to $2503 only ($2502/$2504 preserved). No auto-seed. No RAM move. No
CR-family body ABI change. Guarded by IPL_C4_MARKER_INVALIDATE in
tests/integration/ipl_loader_rom.s and c4_marker_invalidate="experimental" in
build_ipl_loader_g5_2base.py.
"""
import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))

from build_ipl_loader_g5_2base import build_ipl_loader_g5_rom, parse_labels  # noqa: E402
from environment import executable, requires_cc65  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402
from geargrafx_cdread import execute  # noqa: E402
from geargrafx_ipl_loader import (  # noqa: E402
    BUDGET, PAY_ORIGINS, SEL, body_for, case_disc, info_sector, judge,
    make_disc, require_cold_warm_cycles,
)

MODE = "debug"
TRACK_SEL = 1
SECTOR = 2048
C2RPT = 0x2F40 - 0x2800


def build_c2_payload(out: Path, origin: int, tag: int, *,
                     real_lo=0, real_hi=0, rcr_lo=0, entry_ar=5,
                     areg=0x11, xreg=0x22, yreg=0x33, pseed=0x20,
                     reseed_lo=None, reseed_marker=0xA5, call_entry=0xE081):
    ca65, ld65 = executable("ca65"), executable("ld65")
    rs = f"_rs{reseed_lo:02x}" if reseed_lo is not None else ""
    name = (f"ipl_payload_844_c2_c4_{origin:04x}_{tag:02x}_r{real_lo:02x}{real_hi:02x}{rs}_c{call_entry:04x}")
    obj, bin_path, lbl, cfg = (out / f"{name}.o", out / f"{name}.bin",
                               out / f"{name}.lbl", out / f"{name}.cfg")
    cfg.write_text(
        f"MEMORY {{\n    RAM: start = ${origin:04X}, size = $0F00, file = %O;\n}}\n"
        f"SEGMENTS {{\n    CODE: load = RAM, type = ro, start = ${origin:04X};\n}}\n",
        encoding="ascii")
    defs = ["-D", f"PAY_TAG=${tag:02X}", "-D", f"REAL_LO=${real_lo:02X}",
            "-D", f"REAL_HI=${real_hi:02X}", "-D", f"RCR_LO=${rcr_lo:02X}",
            "-D", f"ENTRY_AR=${entry_ar:02X}", "-D", f"AREG=${areg:02X}",
            "-D", f"XREG=${xreg:02X}", "-D", f"YREG=${yreg:02X}",
            "-D", f"PSEED=${pseed:02X}", "-D", f"CALL_ENTRY=${call_entry:04X}"]
    if reseed_lo is not None:
        defs += ["-D", f"RESEED_LO=${reseed_lo:02X}", "-D", f"RESEED_MARKER=${reseed_marker:02X}"]
    subprocess.run([ca65, str(HERE / "ipl_payload_844_c2.s"), *defs,
                    "-o", str(obj), "-g"], check=True)
    subprocess.run([ld65, "-C", str(cfg), "-o", str(bin_path), "-Ln", str(lbl),
                    str(obj)], check=True)
    code = bin_path.read_bytes()
    symbols = parse_labels(lbl, ("payload_halt", "payload_entry"))
    if symbols.get("payload_entry") != origin or not 1 <= len(code) <= SECTOR:
        raise ValueError("C2 payload must start at its origin and be 1..2048 bytes")
    return code, symbols["payload_halt"]


def c2rpt(buf: bytes):
    r = buf[C2RPT:C2RPT + 20]
    return {
        "residue": (r[0], r[1], r[2]),
        "real_lo_echo": r[3], "real_hi_echo": r[4], "rcr_lo_echo": r[5],
        "post_a": r[6], "post_p": r[7], "post_x": r[8], "post_y": r[9], "post_sp": r[10],
        "post_shadow": r[11], "post_marker": r[12],
        "post_cr_lo": r[13], "post_cr_hi": r[14],
        "pre_cr_lo": r[15], "pre_cr_hi": r[16],
        "entry_mpr0": r[17], "entry_mpr1": r[18], "done": r[19],
    }


@requires_cc65
class C4MarkerInvalidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-844-c4-")
        cls.out = Path(cls._tmp.name)
        dev_out = cls.out / "dev"
        dev_out.mkdir(parents=True, exist_ok=True)
        import build_rom
        old = sys.argv[:]
        try:
            sys.argv = ["build_rom.py", "--mode", MODE, "--output", str(dev_out)]
            rc = build_rom.main()
        finally:
            sys.argv = old
        if rc != 0:
            raise RuntimeError(f"build_rom failed: {rc}")
        cls.dev_rom = dev_out / "dev-only-not-compatible-syscard3.pce"
        cls.probe = compile_probe(cls.out, "geargrafx_cdread_probe.cpp", "geargrafx-844-c4-probe")
        # Baseline (current loader)
        cls.rom_off, cls.syms_off = build_ipl_loader_g5_rom(
            cls.dev_rom, cls.out, SEL, MODE, "844c4off", ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False, cd_2b="experimental",
            c4_marker_invalidate="off")
        cls.labels_off = parse_labels(cls.out / "ipl-loader-g5-844c4off.lbl",
                                      ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        # C4 experimental
        cls.rom_on, cls.syms_on = build_ipl_loader_g5_rom(
            cls.dev_rom, cls.out, SEL, MODE, "844c4on", ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False, cd_2b="experimental",
            c4_marker_invalidate="experimental")
        cls.labels_on = parse_labels(cls.out / "ipl-loader-g5-844c4on.lbl",
                                     ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        cls.sha_off = hashlib.sha256(cls.rom_off.read_bytes()).hexdigest()
        cls.sha_on = hashlib.sha256(cls.rom_on.read_bytes()).hexdigest()
        if cls.sha_off == cls.sha_on:
            raise AssertionError("C4 on/off ROMs must differ")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _run(self, which, name, triple_last, *, real_lo, real_hi=0, rcr_lo=0,
             n=2, iplblk=2, sta=0x3000, entry=0x3000, mprs=(0,1,2,3,4),
             reseed_lo=None, reseed_marker=0xA5, call_entry=0xE081):
        rom = self.rom_on if which == "on" else self.rom_off
        labels = self.labels_on if which == "on" else self.labels_off
        origin, tag = PAY_ORIGINS["A"]
        pay_code, pay_halt = build_c2_payload(
            self.out, origin, tag, real_lo=real_lo, real_hi=real_hi, rcr_lo=rcr_lo,
            reseed_lo=reseed_lo, reseed_marker=reseed_marker, call_entry=call_entry)
        body = body_for(pay_code, n)
        body_buf = bytearray(body)
        neutral = (0xC0, 0xC1, 0xC2)
        for i in range(n):
            off = i * SECTOR + 0x0302
            body_buf[off:off + 3] = bytes(neutral)
        last_off = (n - 1) * SECTOR + 0x0302
        body_buf[last_off:last_off + 3] = bytes(triple_last)
        body_written = bytes(body_buf)
        cksum = sum(body_written) & 0xFFFF
        info = bytearray(info_sector(iplblk, n, sta, entry, list(mprs), 0, cksum))
        with tempfile.TemporaryDirectory(prefix="pce-844-c4-case-") as tmp:
            tmp = Path(tmp)
            frames = {}
            for i in range(n):
                frames[SEL + iplblk + i] = body_written[i * SECTOR:(i + 1) * SECTOR]
            frames[SEL + 1] = bytes(info)
            cue = make_disc(tmp / name, case_disc({"n": n, "iplblk": iplblk}, body_written, bytes(info)))
            lab = tmp / f"{name}.labels"
            lab.write_text(
                f"cd_halt_ok {pay_halt:04x}\n"
                f"cd_halt_fail {labels['cd_halt_fail']:04x}\n"
                f"cd_unexpected_interrupt {labels['cd_unexpected_interrupt']:04x}\n",
                encoding="ascii")
            records = execute(self.probe, rom, f"card:{cue}", lab, BUDGET, None)
        case = dict(name=name, pay="A", n=n, iplblk=iplblk, sta=sta, entry=entry,
                    mprs=list(mprs), openmode=0, reason="cd_halt_ok",
                    code=0, copied=n, payload_ran=True, public=True, mpr_add=0x80)
        judge(records, case, body_written, tag)
        runs = require_cold_warm_cycles(records, name)
        rpt_by_cycle = {}
        for run in runs:
            buf = bytes.fromhex(run["buffer_hex"])
            rpt = c2rpt(buf)
            self.assertEqual(rpt["done"], 0xC2)
            rpt_by_cycle[run["cycle"]] = rpt
        self.assertEqual(rpt_by_cycle["cold"], rpt_by_cycle["warm"])
        return rpt_by_cycle["cold"]

    # Case 1: loader-staged $A5 + stale shadow
    def test_case1_desync_false_ok_rejected_by_c4(self):
        triple = (0xFF, 0xA5, 0xC6)
        off = self._run("off", "c1_off", triple, real_lo=0x00, real_hi=0x0B)
        on = self._run("on", "c1_on", triple, real_lo=0x00, real_hi=0x0B)
        # Baseline: false-ok
        self.assertEqual(off["residue"], triple)
        self.assertEqual(off["post_p"] & 1, 0)
        self.assertEqual(off["post_shadow"], 0xFB)
        # C4: marker invalidated before IPLJMP -> reject
        self.assertEqual(on["residue"], (0xFF, 0x00, 0xC6))
        self.assertEqual(on["post_p"] & 1, 1, "C4 must reject loader-staged $A5")
        self.assertEqual(on["post_shadow"], 0xFF, "shadow body preserved, not written")
        self.assertEqual(on["post_marker"], 0x00, "marker invalidated to $00")

    # Case 2: loader後の明示的な正常seed
    def test_case2_explicit_seed_after_loader_still_works(self):
        triple = (0x04, 0xA5, 0xC6)
        off = self._run("off", "c2_off", triple, real_lo=0x04, real_hi=0x0B)
        # Without explicit re-seed under C4: marker invalidated -> reject (impact).
        on_no_reseed = self._run("on", "c2_on_nr", triple, real_lo=0x04, real_hi=0x0B)
        # With explicit re-seed after loader: must succeed.
        on_reseed = self._run("on", "c2_on_rs", triple, real_lo=0x04, real_hi=0x0B,
                              reseed_lo=0x04, reseed_marker=0xA5)
        self.assertEqual(off["post_p"] & 1, 0)
        self.assertEqual(off["post_shadow"], 0x00)
        self.assertEqual(on_no_reseed["residue"], (0x04, 0x00, 0xC6))
        self.assertEqual(on_no_reseed["post_p"] & 1, 1)
        self.assertEqual(on_reseed["post_p"] & 1, 0, "explicit reseed must succeed under C4")
        self.assertEqual(on_reseed["post_shadow"], 0x00)
        self.assertEqual(on_reseed["post_marker"], 0xA5)

    # Case 3: marker不正
    def test_case3_invalid_marker_still_rejects(self):
        triple = (0x5A, 0x5A, 0x5A)
        off = self._run("off", "c3_off", triple, real_lo=0x00)
        on = self._run("on", "c3_on", triple, real_lo=0x00)
        self.assertEqual(off["post_p"] & 1, 1)
        self.assertEqual(on["post_p"] & 1, 1)
        self.assertEqual(on["post_shadow"], 0x5A)

    # Case 6/7: multiple sectors, last-sector-wins
    def test_case6_7_multisector_last_wins_under_c4(self):
        # n=5, last sector carries desync $A5; C4 should still reject.
        triple = (0xFF, 0xA5, 0xC6)
        on = self._run("on", "c67_on", triple, real_lo=0x00, n=5)
        self.assertEqual(on["post_p"] & 1, 1)
        self.assertEqual(on["post_marker"], 0x00)

    # Case 10: Route A impact ($33 EX_DSPOFF). $33 uses CR-family gate; C4
    # invalidates marker before IPLJMP, so unseeded $33 rejects. Explicit
    # reseed restores correct behavior.
    def test_case10_route_a_33_impact(self):
        triple = (0xFF, 0xA5, 0xC6)
        off = self._run("off", "c10_off", triple, real_lo=0xFF, real_hi=0x0B,
                        call_entry=0xE099)
        on_no_reseed = self._run("on", "c10_on_nr", triple, real_lo=0xFF, real_hi=0x0B,
                                 call_entry=0xE099)
        on_reseed = self._run("on", "c10_on_rs", triple, real_lo=0xFF, real_hi=0x0B,
                              call_entry=0xE099, reseed_lo=0xFF, reseed_marker=0xA5)
        # Baseline: $33 ok, shadow&$3F = 0x3F
        self.assertEqual(off["post_p"] & 1, 0)
        self.assertEqual(off["post_shadow"], 0x3F)
        # C4 without reseed: reject
        self.assertEqual(on_no_reseed["post_p"] & 1, 1)
        self.assertEqual(on_no_reseed["post_shadow"], 0xFF)
        # C4 with explicit reseed: ok
        self.assertEqual(on_reseed["post_p"] & 1, 0)
        self.assertEqual(on_reseed["post_shadow"], 0x3F)


    # Case 8/9: abnormal INFO / IPLJMP not reached. C4 invalidation is in
    # launch (before IPLJMP), so it must not run on fail-closed error paths.
    def test_case8_9_abnormal_info_no_c4_launch(self):
        for which in ("off", "on"):
            rom = self.rom_on if which == "on" else self.rom_off
            labels = self.labels_on if which == "on" else self.labels_off
            origin, tag = PAY_ORIGINS["A"]
            pay_code, pay_halt = build_c2_payload(self.out, origin, tag, real_lo=0)
            body = body_for(pay_code, 2)
            body_buf = bytearray(body)
            for i in range(2):
                off2 = i * SECTOR + 0x0302
                body_buf[off2:off2 + 3] = bytes((0xFF, 0xA5, 0xC6))
            body_written = bytes(body_buf)
            cksum = sum(body_written) & 0xFFFF
            info = bytearray(info_sector(2, 2, 0x3000, 0x3000, [0,1,2,3,4], 0, cksum))
            info[33] ^= 0x01  # corrupt signature byte
            with tempfile.TemporaryDirectory(prefix="pce-844-c4-neg-") as tmp:
                tmp = Path(tmp)
                frames = {}
                for i in range(2):
                    frames[SEL + 2 + i] = body_written[i*SECTOR:(i+1)*SECTOR]
                frames[SEL + 1] = bytes(info)
                cue = make_disc(tmp / f"neg_{which}", case_disc({"n":2,"iplblk":2}, body_written, bytes(info)))
                lab = tmp / f"neg_{which}.labels"
                lab.write_text(
                    f"cd_halt_ok {pay_halt:04x}\n"
                    f"cd_halt_fail {labels['cd_halt_fail']:04x}\n"
                    f"cd_unexpected_interrupt {labels['cd_unexpected_interrupt']:04x}\n",
                    encoding="ascii")
                records = execute(self.probe, rom, f"card:{cue}", lab, BUDGET, None)
            case = dict(name=f"neg_sig_{which}", pay="A", n=2, iplblk=2, sta=0x3000, entry=0x3000,
                        mprs=[0,1,2,3,4], openmode=0, reason="cd_halt_fail",
                        code=20, copied=0, payload_ran=False, public=True, mpr_add=0x80)
            judge(records, case, body_written, tag)


if __name__ == "__main__":
    unittest.main()
