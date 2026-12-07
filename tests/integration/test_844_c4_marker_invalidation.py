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
                     areg=0x11, xreg=0x22, yreg=0x33, pseed=0x24,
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
        # Default-off must be byte-identical to explicit off (R1-1).
        cls.rom_default, _ = build_ipl_loader_g5_rom(
            cls.dev_rom, cls.out, SEL, MODE, "844c4def", ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False, cd_2b="experimental")
        if cls.rom_default.read_bytes() != cls.rom_off.read_bytes():
            raise AssertionError("default C4 build must be byte-identical to explicit off")
        import json
        man_off = json.loads((cls.out / "manifest-844c4off-g5.json").read_text())
        man_def = json.loads((cls.out / "manifest-844c4def-g5.json").read_text())
        if man_off.get("c4_marker_invalidate") != "off":
            raise AssertionError("explicit off manifest mismatch")
        if man_def.get("c4_marker_invalidate") != "off":
            raise AssertionError("default manifest must record c4_marker_invalidate=off")
        if "IPL_C4_MARKER_INVALIDATE" in str(man_off.get("loader_defines")):
            raise AssertionError("off loader_defines must not include IPL_C4_MARKER_INVALIDATE")
        if "IPL_C4_MARKER_INVALIDATE" in str(man_def.get("loader_defines")):
            raise AssertionError("default loader_defines must not include IPL_C4_MARKER_INVALIDATE")
        if man_off.get("crshadow_reseed") != "off":
            raise AssertionError("off manifest must record crshadow_reseed=off")
        if man_def.get("crshadow_reseed") != "off":
            raise AssertionError("default manifest must record crshadow_reseed=off")
        if "IPL_CRSHADOW_RESEED" in str(man_off.get("loader_defines")):
            raise AssertionError("off loader_defines must not include IPL_CRSHADOW_RESEED")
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
        man_on = json.loads((cls.out / "manifest-844c4on-g5.json").read_text())
        if man_on.get("c4_marker_invalidate") != "experimental":
            raise AssertionError("on manifest must record c4_marker_invalidate=experimental")
        if "IPL_C4_MARKER_INVALIDATE" not in str(man_on.get("loader_defines")):
            raise AssertionError("on loader_defines must include IPL_C4_MARKER_INVALIDATE")
        if man_on.get("defines") != ["-D", "IPL_PUBLIC"]:
            raise AssertionError("caller defines must remain canonical")
        # Reseed-only (R20-C05 config B)
        cls.rom_reseed, cls.syms_reseed = build_ipl_loader_g5_rom(
            cls.dev_rom, cls.out, SEL, MODE, "844c4rs", ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False, cd_2b="experimental",
            c4_marker_invalidate="off", crshadow_reseed="experimental")
        cls.labels_reseed = parse_labels(cls.out / "ipl-loader-g5-844c4rs.lbl",
                                         ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        cls.sha_reseed = hashlib.sha256(cls.rom_reseed.read_bytes()).hexdigest()
        if cls.sha_reseed == cls.sha_off:
            raise AssertionError("reseed-only ROM must differ from default")
        man_rs = json.loads((cls.out / "manifest-844c4rs-g5.json").read_text())
        if man_rs.get("crshadow_reseed") != "experimental":
            raise AssertionError("reseed manifest must record crshadow_reseed=experimental")
        if man_rs.get("c4_marker_invalidate") != "off":
            raise AssertionError("reseed-only manifest must record c4_marker_invalidate=off")
        if "IPL_CRSHADOW_RESEED" not in str(man_rs.get("loader_defines")):
            raise AssertionError("reseed loader_defines must include IPL_CRSHADOW_RESEED")
        if "IPL_C4_MARKER_INVALIDATE" in str(man_rs.get("loader_defines")):
            raise AssertionError("reseed-only loader_defines must not include IPL_C4_MARKER_INVALIDATE")
        # Both (R20-C05 config D): C4 + reseed requested; source structure makes
        # them mutually exclusive (reseed in C4 else branch) so C4 must win.
        cls.rom_both, cls.syms_both = build_ipl_loader_g5_rom(
            cls.dev_rom, cls.out, SEL, MODE, "844c4both", ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False, cd_2b="experimental",
            c4_marker_invalidate="experimental", crshadow_reseed="experimental")
        cls.labels_both = parse_labels(cls.out / "ipl-loader-g5-844c4both.lbl",
                                       ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        cls.sha_both = hashlib.sha256(cls.rom_both.read_bytes()).hexdigest()
        if cls.sha_both != cls.sha_on:
            raise AssertionError("both-defines ROM must be byte-identical to C4-only (C4 wins by structure)")
        man_both = json.loads((cls.out / "manifest-844c4both-g5.json").read_text())
        if man_both.get("c4_marker_invalidate") != "experimental":
            raise AssertionError("both manifest must record c4_marker_invalidate=experimental")
        if man_both.get("crshadow_reseed") != "experimental":
            raise AssertionError("both manifest must record crshadow_reseed=experimental")
        if "IPL_C4_MARKER_INVALIDATE" not in str(man_both.get("loader_defines")):
            raise AssertionError("both loader_defines must include IPL_C4_MARKER_INVALIDATE")
        if "IPL_CRSHADOW_RESEED" not in str(man_both.get("loader_defines")):
            raise AssertionError("both loader_defines must include IPL_CRSHADOW_RESEED")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _run(self, which, name, triple_last, *, real_lo, real_hi=0, rcr_lo=0,
             n=2, iplblk=2, sta=0x3000, entry=0x3000, mprs=(0,1,2,3,4),
             reseed_lo=None, reseed_marker=0xA5, call_entry=0xE081,
             triple_early=None):
        if which == "on":
            rom, labels = self.rom_on, self.labels_on
        elif which in ("off", "default"):
            rom, labels = self.rom_off, self.labels_off
        elif which == "reseed":
            rom, labels = self.rom_reseed, self.labels_reseed
        elif which == "both":
            rom, labels = self.rom_both, self.labels_both
        else:
            raise ValueError(f"unknown which={which!r}")
        origin, tag = PAY_ORIGINS["A"]
        pay_code, pay_halt = build_c2_payload(
            self.out, origin, tag, real_lo=real_lo, real_hi=real_hi, rcr_lo=rcr_lo,
            reseed_lo=reseed_lo, reseed_marker=reseed_marker, call_entry=call_entry)
        body = body_for(pay_code, n)
        body_buf = bytearray(body)
        neutral = (0xC0, 0xC1, 0xC2)
        early = neutral if triple_early is None else tuple(triple_early)
        for i in range(n):
            off = i * SECTOR + 0x0302
            body_buf[off:off + 3] = bytes(early)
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

    def test_r20_c05_reseed_four_configs_clobber_recovery(self):
        """R20-C05/R20-C06: 4-config real-core proof (default/reseed/C4/both).

        The loader staging buffer overlaps $2502-$2504 (BUF offset $0302), so the
        final sector read clobbers the CR shadow. This test uses the actual loader
        path (real sector reads) and observes payload residue at IPLJMP.
        """
        # Clobber triple carried by the last body sector at BUF+0x302.
        # $2504 is 0xC6 (distinct, non-zero) so we can prove reseed leaves it
        # untouched. $2502/$2503 are 0xFF/0xA5 (stale-marker false-ok shape).
        clobber = (0xFF, 0xA5, 0xC6)

        # A. default (explicit off == default, byte-identical per setUpClass):
        # loader clobber remains; no reseed.
        default = self._run("default", "r20_a_def", clobber, real_lo=0x00, real_hi=0x0B)
        self.assertEqual(default["residue"], clobber,
                         "default must preserve loader-clobbered shadow (no reseed)")
        self.assertEqual(default["post_p"] & 1, 0,
                         "default: stale $A5+clobbered shadow gives false-ok (known baseline)")
        self.assertEqual(default["post_shadow"], 0xFB)
        self.assertEqual(default["post_marker"], 0xA5)

        # B. reseed only: clobber then reseed before IPLJMP.
        # $2502 reset to 0 (VDC CR-low reset default), $2503 reseeded to $A5,
        # $2504 untouched (remains clobbered 0xC6).
        reseed = self._run("reseed", "r20_b_rs", clobber, real_lo=0x00, real_hi=0x0B)
        self.assertEqual(reseed["residue"], (0x00, 0xA5, 0xC6),
                         "reseed must restore $2502=0,$2503=$A5 and leave $2504 clobbered")
        # With real CR lo=0x00 and shadow reseeded to 0x00, $2B sees a synced
        # state (marker valid, shadow==real) and applies its normal operation.
        self.assertEqual(reseed["post_p"] & 1, 0, "reseed+real-CR-lo=0: $2B should accept")
        self.assertEqual(reseed["post_shadow"], 0x00, "shadow stays 0 after $2B clear-bit2 on 0")
        self.assertEqual(reseed["post_marker"], 0xA5)

        # C. C4 only: marker invalidated, $2502/$2504 preserved (clobbered).
        c4 = self._run("on", "r20_c_c4", clobber, real_lo=0x00, real_hi=0x0B)
        self.assertEqual(c4["residue"], (0xFF, 0x00, 0xC6),
                         "C4 must invalidate marker only; $2502/$2504 remain clobbered")
        self.assertEqual(c4["post_p"] & 1, 1, "C4 must reject loader-staged $A5")
        self.assertEqual(c4["post_shadow"], 0xFF)
        self.assertEqual(c4["post_marker"], 0x00)

        # D. both defines: C4 wins by source structure (reseed in C4 else).
        # Same as C4-only; reseed must NOT have re-set marker to $A5.
        both = self._run("both", "r20_d_both", clobber, real_lo=0x00, real_hi=0x0B)
        self.assertEqual(both["residue"], (0xFF, 0x00, 0xC6),
                         "both: C4 must win; marker must not be reseeded to $A5")
        self.assertEqual(both["post_p"] & 1, 1, "both: C4 must reject")
        self.assertEqual(both["post_shadow"], 0xFF)
        self.assertEqual(both["post_marker"], 0x00)
        # Explicitly prove not reseeded.
        self.assertNotEqual(both["residue"][1], 0xA5, "both: marker must not be $A5")
        self.assertNotEqual(both["post_marker"], 0xA5, "both: post marker must not be $A5")

        # R20-C06: $33 EX_DSPOFF success/reject under reseed.
        # Reseed sets shadow_lo=0 (VDC CR-low reset default) and marker=$A5.
        # Keep real CR at 0 (reset-consistent) for the in-sync case.
        # $33 shadow-mask write effect (0xFF->0x3F) is proven by case10 above;
        # no VDC CR readback observed (VDC data-port reads are not CR readback).
        clobber33 = (0xFF, 0x5A, 0xC6)
        dspoff_default = self._run("default", "r20_a33_def", clobber33,
                                   real_lo=0x00, real_hi=0x00, call_entry=0xE099)
        self.assertEqual(dspoff_default["residue"], clobber33,
                         "default: clobber remains (marker $5A)")
        self.assertEqual(dspoff_default["post_p"] & 1, 1, "$33 must reject when marker clobbered")
        self.assertEqual(dspoff_default["post_shadow"], 0xFF, "shadow unchanged on reject")

        dspoff_reseed = self._run("reseed", "r20_b33_rs", clobber33,
                                  real_lo=0x00, real_hi=0x00, call_entry=0xE099)
        self.assertEqual(dspoff_reseed["residue"], (0x00, 0xA5, 0xC6),
                         "reseed before $33: $2502=0,$2503=$A5,$2504 preserved")
        self.assertEqual(dspoff_reseed["post_p"] & 1, 0, "$33 must succeed after reseed")
        # Reseed+real-CR both 0 (in-sync reset-default): $33 masks 0x00 & 0x3F = 0x00.
        self.assertEqual(dspoff_reseed["post_shadow"], 0x00, "$33 in-sync zero CR keeps shadow 0")
        self.assertEqual(dspoff_reseed["post_marker"], 0xA5)

    # Case 6/7: multiple sectors, last-sector-wins
    def test_case6_7_multisector_last_wins_under_c4(self):
        # n=5: earlier sectors carry a different triple; last sector carries the
        # desync $A5 triple. C4 off/on residue compared; $2502/$2504 must come
        # from last sector; C4 on invalidates only $2503.
        early = (0x11, 0x22, 0x33)
        last = (0xFF, 0xA5, 0xC6)
        off = self._run("off", "c67_off", last, real_lo=0x00, n=5, triple_early=early)
        on = self._run("on", "c67_on", last, real_lo=0x00, n=5, triple_early=early)
        # Off: last-sector residue staged, false-ok.
        self.assertEqual(off["residue"], last)
        self.assertEqual(off["post_p"] & 1, 0)
        self.assertEqual(off["post_shadow"], 0xFB)
        self.assertEqual(off["post_marker"], 0xA5)
        # On: $2502/$2504 preserved from last sector, $2503 invalidated only.
        self.assertEqual(on["residue"], (last[0], 0x00, last[2]))
        self.assertEqual(on["post_p"] & 1, 1)
        self.assertEqual(on["post_shadow"], last[0], "shadow body preserved (not written)")
        self.assertEqual(on["post_marker"], 0x00, "marker invalidated only")
        # $2502/$2504 are last-sector values, not early-sector values.
        self.assertNotEqual(on["residue"][0], early[0])
        self.assertNotEqual(on["residue"][2], early[2])

    # Case 10: isolated $33 (EX_DSPOFF) impact experiment (NOT full Route A).
    # $33 uses CR-family gate; C4 invalidates marker before IPLJMP, so an
    # unseeded $33 call rejects. Explicit reseed restores behavior.
    # SYNTHETIC: shadow/marker state is experiment-controlled; this does not
    # establish genuine ABI correctness for Route A.
    def test_case10_isolated_33_impact(self):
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


    def _buf_shadow(self, records):
        """Return ($2502,$2503,$2504) from first cold RUN buffer dump.

        NOTE: $2502-$2504 are below the $2800 dump window. This helper is not
        usable for direct shadow observation. Use L5_LAST/RB snapshots instead.
        """
        runs = [r for r in records.get("RUN", []) if r.get("cycle") == "cold"]
        self.assertTrue(runs, "missing cold RUN")
        buf = bytes.fromhex(runs[0]["buffer_hex"])
        off = 0x2502 - 0x2800
        return tuple(buf[off:off + 3])

    # Case 8/9: abnormal INFO / abnormal BODY verify failure / IPLJMP not reached.
    # C4 invalidation is in launch (before IPLJMP), so it must not run on
    # fail-closed error paths. We observe buffer $2503 != $00 (staged sector
    # value remains) as available evidence; stop reason alone is not enough.
    def test_case8_9_abnormal_info_no_c4_launch(self):
        for which in ("off", "on"):
            rom = self.rom_on if which == "on" else self.rom_off
            labels = self.labels_on if which == "on" else self.labels_off
            origin, tag = PAY_ORIGINS["A"]
            pay_code, pay_halt = build_c2_payload(self.out, origin, tag, real_lo=0)
            body = body_for(pay_code, 2)
            body_buf = bytearray(body)
            # Distinct marker $A5 in staged body sectors; if C4 ran in launch
            # it would clear $2503 to $00, so observing $A5 is evidence it did not.
            for i in range(2):
                off2 = i * SECTOR + 0x0302
                body_buf[off2:off2 + 3] = bytes((0xFF, 0xA5, 0xC6))
            body_written = bytes(body_buf)
            cksum = sum(body_written) & 0xFFFF
            info = bytearray(info_sector(2, 2, 0x3000, 0x3000, [0,1,2,3,4], 0, cksum))
            info[33] ^= 0x01  # corrupt signature byte -> abnormal INFO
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
            # Observable evidence: C4 launch invalidation did not run. INFO was
            # read into BUF (containing $A5 at $2503 from INFO/body staging
            # context is not guaranteed for bad INFO signature before body read),
            # so we only assert fail-closed here; body-checksum case below gives
            # the stronger $2503-observation.
            self.assertEqual(records["RUN"][0]["reason"], "cd_halt_fail")

    def test_case8b_abnormal_body_verify_no_c4_launch(self):
        # Abnormal BODY / post-copy verify failure (DEV format): bad header sum
        # -> loader copies/verifies, fails with code 30 before launch.
        # Evidence classification (R2-01):
        # - SYNTHETIC_REPRODUCED: L5_LAST snapshot (RB+$30, in $2800 dump) records
        #   $2502-$2504 staged after last body read during copy_body.
        # - SYNTHETIC_REPRODUCED: code 30, copied=2, payload not run.
        # - SOURCE/CONTROL-FLOW INFERENCE: launch (where C4 invalidates $2503)
        #   is after verify; fail-closed before launch implies C4 launch store did
        #   not execute on this path. NOT a direct final-$2503 observation or
        #   write trace (direct $2502-$2504 RAM is below $2800 dump).
        if not hasattr(self.__class__, "dev_l5_off"):
            self.__class__.dev_l5_off, _ = build_ipl_loader_g5_rom(
                self.dev_rom, self.out, SEL, MODE, "844c4dlo", ["-D", "IPL_L5_SNAPSHOT"],
                track=TRACK_SEL, private_input=False, cd_2b="experimental",
                c4_marker_invalidate="off")
            self.__class__.dev_l5_labels_off = parse_labels(
                self.out / "ipl-loader-g5-844c4dlo.lbl",
                ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
            self.__class__.dev_l5_on, _ = build_ipl_loader_g5_rom(
                self.dev_rom, self.out, SEL, MODE, "844c4dlon",
                ["-D", "IPL_L5_SNAPSHOT"],
                track=TRACK_SEL, private_input=False, cd_2b="experimental",
                c4_marker_invalidate="experimental")
            self.__class__.dev_l5_labels_on = parse_labels(
                self.out / "ipl-loader-g5-844c4dlon.lbl",
                ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        for which in ("off", "on"):
            rom = self.dev_l5_on if which == "on" else self.dev_l5_off
            labels = self.dev_l5_labels_on if which == "on" else self.dev_l5_labels_off
            origin, tag = PAY_ORIGINS["A"]
            pay_code, pay_halt = build_c2_payload(self.out, origin, tag, real_lo=0)
            body = body_for(pay_code, 2)
            body_buf = bytearray(body)
            for i in range(2):
                off2 = i * SECTOR + 0x0302
                body_buf[off2:off2 + 3] = bytes((0xFF, 0xA5, 0xC6))
            body_written = bytes(body_buf)
            bad_cksum = (sum(body_written) + 1) & 0xFFFF  # wrong DEV header sum
            dev_mprs = [0x80, 0x81, 0x82, 0x83, 0x84]
            info = bytearray(info_sector(2, 2, 0x3000, 0x3000, dev_mprs, 0, bad_cksum))
            with tempfile.TemporaryDirectory(prefix="pce-844-c4-neg-body-") as tmp:
                tmp = Path(tmp)
                frames = {}
                for i in range(2):
                    frames[SEL + 2 + i] = body_written[i*SECTOR:(i+1)*SECTOR]
                frames[SEL + 1] = bytes(info)
                cue = make_disc(tmp / f"neg_body_{which}", case_disc({"n":2,"iplblk":2}, body_written, bytes(info)))
                lab = tmp / f"neg_body_{which}.labels"
                lab.write_text(
                    f"cd_halt_ok {pay_halt:04x}\n"
                    f"cd_halt_fail {labels['cd_halt_fail']:04x}\n"
                    f"cd_unexpected_interrupt {labels['cd_unexpected_interrupt']:04x}\n",
                    encoding="ascii")
                records = execute(self.probe, rom, f"card:{cue}", lab, BUDGET, None)
            case = dict(name=f"neg_body_{which}", pay="A", n=2, iplblk=2, sta=0x3000, entry=0x3000,
                        mprs=list(dev_mprs), openmode=0, reason="cd_halt_fail",
                        code=30, copied=2, payload_ran=False, public=False, mpr_add=0)
            judge(records, case, body_written, tag)
            runs = [r for r in records.get("RUN", []) if r.get("cycle") == "cold"]
            self.assertTrue(runs)
            buf = bytes.fromhex(runs[0]["buffer_hex"])
            # L5_LAST at RB+$30 = $2F30, dump offset $730 (copy-time staged snapshot).
            l5_last = tuple(buf[0x730:0x733])
            self.assertEqual(l5_last, (0xFF, 0xA5, 0xC6),
                             f"{which}: L5_LAST staged snapshot must be $A5; "
                             f"direct final $2503 not observed (below dump)")

if __name__ == "__main__":
    unittest.main()
