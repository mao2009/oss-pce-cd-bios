"""Issue #844 C2: loader->CR continuity harness (PUBLIC loader execution path).

Implements the harness gap recorded in docs/844-crshadow-connection-design.md §6:
single-ROM continuity on synthetic media, pinned core, cold/warm, no ./rom access.

Chain: synthetic disc body sector carries crafted triple at $2502-$2504 offsets
(BUF+$0302-$0304) -> PUBLIC IPL loader read_sector stages it (fill $5A then
READ(6) transfer, last-sector-wins) -> IPLJMP to payload -> payload records
residue, programs real VDC CR independently of residue, calls JSR $E081 ($2B)
through the real table entry, records post-call state -> halt.

Proves (synthetic real-core, observable scope):
- PUBLIC loader execution path overwrites shadow cells with sector bytes
  (staging residue observed at IPLJMP).
- Desync false-ok is reproducible through loader staging (marker $A5 + stale
  shadow from sector -> ok path publishes stale shadow image, C=0 observed).
- Sync-normal path is distinguishable (marker $A5 + shadow==real -> correct
  shadow publication, C=0 observed).
- Reject path is distinguishable (marker != $A5 -> C=1, shadow/marker unchanged
  observed; VDC write absence is SOURCE_CONFIRMED in ex_cr_family.s, not
  MMIO-observed here).
- Cold/warm identical on observed security-relevant state (residue, C, shadow,
  marker, regs, done). VDC CR MMIO readback is NOT used (Geargrafx VRAM-only
  read buffer); shadow publication is the observable proxy.

Safety: synthetic CUE only; pinned geargrafx/cc65; no ./rom access; no
commercial bytes/titles/paths/hashes/sector contents/audio/saves/firmware.
NOT a compatible System Card BIOS. NOT genuine ABI evidence. NOT a production
fix. release_eligible=false. G5_OBSERVED=false. $1C BLOCKED_ABI unchanged.
"""
import hashlib
import re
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
    BUDGET,
    PAY_ORIGINS,
    PRES,
    RB,
    SEL,
    body_for,
    case_disc,
    info_sector,
    judge,
    make_disc,
    require_cold_warm_cycles,
)

MODE = "debug"
TRACK_SEL = 1
SECTOR = 2048
# C2RPT lives in RB spare, outside standard result block and PRES.
C2RPT_ABS = 0x2F40
C2RPT = C2RPT_ABS - 0x2800  # offset in 6144-byte dump ($2800-$3FFF)

# $2B mask and tail contract (pinned by 844/861/2b tests).
MASK_2B = 0xFB
AR_OK = 5


def build_c2_payload(out: Path, origin: int, tag: int, *,
                     real_lo=0, real_hi=0, rcr_lo=0, entry_ar=5,
                     areg=0x11, xreg=0x22, yreg=0x33, pseed=0x24):
    """Assemble the C2 continuity payload (TEST-ONLY)."""
    ca65, ld65 = executable("ca65"), executable("ld65")
    name = (f"ipl_payload_844_c2_{origin:04x}_{tag:02x}"
            f"_r{real_lo:02x}{real_hi:02x}")
    obj = out / f"{name}.o"
    bin_path = out / f"{name}.bin"
    lbl = out / f"{name}.lbl"
    cfg = out / f"{name}.cfg"
    cfg.write_text(
        f"MEMORY {{\n    RAM: start = ${origin:04X}, size = $0F00, file = %O;\n}}\n"
        f"SEGMENTS {{\n    CODE: load = RAM, type = ro, start = ${origin:04X};\n}}\n",
        encoding="ascii")
    defs = [
        "-D", f"PAY_TAG=${tag:02X}",
        "-D", f"REAL_LO=${real_lo:02X}",
        "-D", f"REAL_HI=${real_hi:02X}",
        "-D", f"RCR_LO=${rcr_lo:02X}",
        "-D", f"ENTRY_AR=${entry_ar:02X}",
        "-D", f"AREG=${areg:02X}",
        "-D", f"XREG=${xreg:02X}",
        "-D", f"YREG=${yreg:02X}",
        "-D", f"PSEED=${pseed:02X}",
    ]
    subprocess.run([ca65, str(HERE / "ipl_payload_844_c2.s"), *defs,
                    "-o", str(obj), "-g"], check=True)
    subprocess.run([ld65, "-C", str(cfg), "-o", str(bin_path), "-Ln", str(lbl),
                    str(obj)], check=True)
    code = bin_path.read_bytes()
    symbols = parse_labels(lbl, ("payload_halt", "payload_entry"))
    if symbols.get("payload_entry") != origin or not 1 <= len(code) <= SECTOR:
        raise ValueError("C2 payload must start at its origin and be 1..2048 bytes")
    return code, symbols["payload_halt"]


def with_triple(buf: bytearray, triple):
    """Overlay the crafted shadow-cell triple at BUF offset $0302-$0304."""
    buf[0x0302:0x0305] = bytes(triple)
    return buf


def c2rpt(buf: bytes):
    """Decode C2RPT from the 6144-byte dump."""
    r = buf[C2RPT:C2RPT + 20]
    return {
        "residue": (r[0], r[1], r[2]),
        "real_lo_echo": r[3],
        "real_hi_echo": r[4],
        "rcr_lo_echo": r[5],
        "post_a": r[6],
        "post_p": r[7],
        "post_x": r[8],
        "post_y": r[9],
        "post_sp": r[10],
        "post_shadow": r[11],
        "post_marker": r[12],
        "post_cr_lo": r[13],
        "post_cr_hi": r[14],
        "pre_cr_lo": r[15],
        "pre_cr_hi": r[16],
        "entry_mpr0": r[17],
        "entry_mpr1": r[18],
        "done": r[19],
    }


@requires_cc65
class C2LoaderContinuityTests(unittest.TestCase):
    """Real-core C2 continuity: loader staging -> residue -> $2B call."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-844-c2-")
        cls.out = Path(cls._tmp.name)
        # Build a minimal dev ROM as input to the G5 2base builder.
        dev_out = cls.out / "dev"
        dev_out.mkdir(parents=True, exist_ok=True)
        import build_rom
        argv = ["build_rom.py", "--mode", MODE, "--output", str(dev_out)]
        old = sys.argv[:]
        try:
            sys.argv = argv
            rc = build_rom.main()
        finally:
            sys.argv = old
        if rc != 0:
            raise RuntimeError(f"build_rom failed: {rc}")
        cls.dev_rom = dev_out / "dev-only-not-compatible-syscard3.pce"
        if not cls.dev_rom.is_file():
            raise FileNotFoundError(cls.dev_rom)

        # G5 2base PUBLIC ROM with $2B experimental wired (real ex_rcroff body).
        cls.rom, cls.symbols = build_ipl_loader_g5_rom(
            cls.dev_rom, cls.out, SEL, MODE, "844c2",
            ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False, cd_2b="experimental")
        lbl_path = cls.out / "ipl-loader-g5-844c2.lbl"
        cls.labels = parse_labels(lbl_path, (
            "api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        for needed in ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"):
            if needed not in cls.labels:
                raise ValueError(f"missing label {needed}")
        # Compile the generic cdread probe (same as 862).
        cls.probe = compile_probe(cls.out, "geargrafx_cdread_probe.cpp",
                                  "geargrafx-844-c2-probe")
        cls.loader_sha = hashlib.sha256(cls.rom.read_bytes()).hexdigest()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _run_case(self, name, triple_last, *, real_lo, real_hi=0, rcr_lo=0,
                  entry_ar=5, areg=0x11, xreg=0x22, yreg=0x33, pseed=0x24,
                  n=2, iplblk=2, sta=0x3000, entry=0x3000,
                  mprs=(0, 1, 2, 3, 4)):
        """Build disc, run cold/warm, return (case, records, body_written, rpt_by_cycle)."""
        origin, tag = PAY_ORIGINS["A"]
        pay_code, pay_halt = build_c2_payload(
            self.out, origin, tag,
            real_lo=real_lo, real_hi=real_hi, rcr_lo=rcr_lo, entry_ar=entry_ar,
            areg=areg, xreg=xreg, yreg=yreg, pseed=pseed)
        body = body_for(pay_code, n)
        body_buf = bytearray(body)
        # All sectors get a neutral triple; last sector gets the crafted one.
        neutral = (0xC0, 0xC1, 0xC2)
        for i in range(n):
            off = i * SECTOR + 0x0302
            body_buf[off:off + 3] = bytes(neutral)
        # Overlay last sector with the test triple (last-sector-wins).
        last_off = (n - 1) * SECTOR + 0x0302
        body_buf[last_off:last_off + 3] = bytes(triple_last)
        body_written = bytes(body_buf)
        cksum = sum(body_written) & 0xFFFF
        info = bytearray(info_sector(iplblk, n, sta, entry, list(mprs), 0, cksum))
        # Put a different triple in INFO to prove last body sector wins over INFO.
        with_triple(info, (0xD0, 0xD1, 0xD2))

        with tempfile.TemporaryDirectory(prefix="pce-844-c2-case-") as tmp:
            tmp = Path(tmp)
            frames = {}
            for i in range(n):
                frames[SEL + iplblk + i] = body_written[i * SECTOR:(i + 1) * SECTOR]
            frames[SEL + 1] = bytes(info)
            cue = make_disc(tmp / name, case_disc({"n": n, "iplblk": iplblk}, body_written, bytes(info)))
            labels = tmp / f"{name}.labels"
            labels.write_text(
                f"cd_halt_ok {pay_halt:04x}\n"
                f"cd_halt_fail {self.labels['cd_halt_fail']:04x}\n"
                f"cd_unexpected_interrupt {self.labels['cd_unexpected_interrupt']:04x}\n",
                encoding="ascii")
            records = execute(self.probe, self.rom, f"card:{cue}", labels, BUDGET, None)

        case = dict(name=name, pay="A", n=n, iplblk=iplblk, sta=sta, entry=entry,
                    mprs=list(mprs), openmode=0, reason="cd_halt_ok",
                    code=0, copied=n, payload_ran=True, public=True, mpr_add=0x80)
        # Standard loader contract (PUBLIC): load area, sums, payload PRES layout.
        judge(records, case, body_written, tag)

        runs = require_cold_warm_cycles(records, name)
        rpt_by_cycle = {}
        for run in runs:
            buf = bytes.fromhex(run["buffer_hex"])
            self.assertEqual(len(buf), 6144)
            self.assertTrue(run.get("halt_confirmed"))
            rpt = c2rpt(buf)
            self.assertEqual(rpt["done"], 0xC2, f"{name} {run['cycle']}: C2RPT done marker missing")
            self.assertEqual(rpt["entry_mpr0"], 0xFF, f"{name} {run['cycle']}: entry MPR0")
            self.assertEqual(rpt["entry_mpr1"], 0xF8, f"{name} {run['cycle']}: entry MPR1")
            rpt_by_cycle[run["cycle"]] = rpt
        self.assertEqual(rpt_by_cycle["cold"], rpt_by_cycle["warm"],
                         f"{name}: cold/warm C2RPT must be identical")
        if hashlib.sha256(self.rom.read_bytes()).hexdigest() != self.loader_sha:
            raise ValueError("G5 ROM changed during the test")
        return case, records, body_written, rpt_by_cycle["cold"]

    def test_c2_desync_false_ok_via_public_loader(self):
        """C4a: loader-staged marker $A5 + stale shadow != real -> false-ok.

        SYNTHETIC_REPRODUCED (observable scope): residue, C, shadow publication,
        marker, regs are observed. Payload CR/RCR values are parameter echoes
        (NOT VDC readback). VDC CR write is SOURCE_CONFIRMED in ex_cr_family.s
        (same value published to $2502 and VDC CR low); Geargrafx data-port read
        is VRAM-only read buffer, not CR readback.

        The last body sector carries (shadow=0xFF, marker=$A5, 0xC6) at
        $0302-$0304. PUBLIC loader stages it. Payload programs VDC CR low=0x00
        (parameter) before calling $2B. $2B gates on marker ($A5) and publishes
        shadow&$FB=$FB - a stale-derived image. Observed: C=0, shadow=$FB.
        """
        triple = (0xFF, 0xA5, 0xC6)
        _, _, _, rpt = self._run_case(
            "c2_false_ok_c4a", triple, real_lo=0x00, real_hi=0x0B, rcr_lo=0x55)
        # Residue at IPLJMP came from loader staging (last-sector-wins).
        self.assertEqual(rpt["residue"], triple)
        # Payload parameter echoes (NOT VDC readback).
        self.assertEqual(rpt["real_lo_echo"], 0x00)
        self.assertEqual(rpt["real_hi_echo"], 0x0B)
        # Observed false-ok: C=0, stale image published to shadow.
        # SOURCE_CONFIRMED: ex_cr_family.s publishes same value to $2502 and VDC
        # CR low (sta $2502; sta a:$0002). VDC CR MMIO readback not used.
        self.assertEqual(rpt["post_p"] & 0x01, 0x00, "C must be 0 on false-ok")
        self.assertEqual(rpt["post_shadow"], 0xFB, "stale shadow&$FB published to $2502")
        self.assertEqual(rpt["post_marker"], 0xA5, "marker preserved")
        # Observed published shadow differs from programmed CR parameter in
        # non-target bits (stale-derived publication, not CR readback).
        self.assertNotEqual(rpt["post_shadow"] & ~0x04, rpt["real_lo_echo"] & ~0x04,
                            "observed shadow has non-target bits not explained by programmed CR param")
        # Regs preserved (A,X,Y returned as caller set; P has C=0).
        self.assertEqual(rpt["post_a"], 0x11)
        self.assertEqual(rpt["post_x"], 0x22)
        self.assertEqual(rpt["post_y"], 0x33)

    def test_c2_sync_normal_via_public_loader(self):
        """C3: loader-staged marker $A5 + shadow==real -> sync-normal ok."""
        # shadow 0x04, real 0x04 -> after $2B: 0x04 & $FB = 0x00
        triple = (0x04, 0xA5, 0xC6)
        _, _, _, rpt = self._run_case(
            "c2_sync_c3", triple, real_lo=0x04, real_hi=0x0B, rcr_lo=0x55)
        self.assertEqual(rpt["residue"], triple)
        self.assertEqual(rpt["real_lo_echo"], 0x04)
        self.assertEqual(rpt["post_p"] & 0x01, 0x00, "C must be 0 on sync-ok")
        self.assertEqual(rpt["post_shadow"], 0x00)
        self.assertEqual(rpt["post_marker"], 0xA5)

    def test_c2_reject_marker_mismatch_via_public_loader(self):
        """C2: loader-staged marker $5A (not $A5) -> reject; shadow/marker unchanged (observed).

        SYNTHETIC_REPRODUCED. Shadow/marker unchanged are observed. VDC write
        absence on reject is SOURCE_CONFIRMED in ex_cr_family.s, not MMIO-observed
        (Geargrafx data-port read is VRAM-only read buffer).
        """
        triple = (0x5A, 0x5A, 0x5A)
        _, _, _, rpt = self._run_case(
            "c2_reject_c2", triple, real_lo=0x00, real_hi=0x0B, rcr_lo=0x55)
        self.assertEqual(rpt["residue"], triple)
        self.assertEqual(rpt["real_lo_echo"], 0x00)  # payload param echo, not VDC readback
        self.assertEqual(rpt["post_p"] & 0x01, 0x01, "C must be 1 on reject")
        # Observed: no shadow write, no marker write.
        self.assertEqual(rpt["post_shadow"], 0x5A, "reject must not write shadow")
        self.assertEqual(rpt["post_marker"], 0x5A, "reject must not write marker")

    def test_c2_distinguishes_sync_vs_false_ok(self):
        """Same marker $A5 + C=0, different shadow publication: sync vs false-ok.

        SYNTHETIC_REPRODUCED. Shadow publication is the observable proxy;
        VDC CR MMIO readback is not used (Geargrafx VRAM-only read buffer).
        """
        _, _, _, sync = self._run_case(
            "c2_dist_sync", (0x04, 0xA5, 0x00), real_lo=0x04)
        _, _, _, false_ok = self._run_case(
            "c2_dist_false", (0xFF, 0xA5, 0x00), real_lo=0x00)
        # Both take ok path (C=0) with marker $A5.
        self.assertEqual(sync["post_p"] & 0x01, 0)
        self.assertEqual(false_ok["post_p"] & 0x01, 0)
        self.assertEqual(sync["post_marker"], 0xA5)
        self.assertEqual(false_ok["post_marker"], 0xA5)
        # Observed shadow publication differs: sync correct, false-ok stale-derived.
        # SOURCE_CONFIRMED: $2B publishes same value to $2502 and VDC CR low.
        self.assertEqual(sync["post_shadow"], 0x00)
        self.assertEqual(false_ok["post_shadow"], 0xFB)
        self.assertNotEqual(sync["post_shadow"], false_ok["post_shadow"])


if __name__ == "__main__":
    unittest.main()
