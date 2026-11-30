"""Real-core tests for the frame-aware fused RUN+TABLE probe (Issue #919).

Pinned Geargrafx, synthetic HuCARD fixtures only (ca65/ld65-built, no media,
no ROM, no guest bytes escape). Builds the frameaware probe from the working
tree plus two minimal guests:
  tbl1: JSR $E006 from $3000 then spins (TABLE arrival non-null path).
  hlok: JSR $E006 then labeled halt (BRA-self at cd_halt_ok) — the equivalent
        early-halt/unissued contract with NEW check IDs (J2-10 historical RED
        is preserved as history, not reproduced here).
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
import sys

sys.path.insert(0, str(ROOT / "tools"))
from environment import dependency_dir, executable  # noqa: E402

PROBE_SRC = Path(__file__).with_name("geargrafx_frameaware_run_table_probe.cpp")

FIXTURE_CFG = """MEMORY {
  ROM: start = $E000, size = $2000, file = %O, fill = yes, fillval = $FF;
}
SEGMENTS {
  TABLE: load = ROM, type = ro, start = $E000;
  NTBL: load = ROM, type = ro, start = $E0F3;
  RESET: load = ROM, type = ro, start = $F000;
  BLOB: load = ROM, type = ro, start = $F100;
  VECTORS: load = ROM, type = ro, start = $FFF6;
}
"""

FIXTURE_ASM = """.setcpu "huc6280"
.export trap100, trap104, rom_halt
.segment "TABLE"
{slots}
.segment "NTBL"
  .byte $60, $60, $60, $60, $60, $60, $60, $60, $60, $60, $60, $60, $60
trap100:
  .byte $80, $FE, $EA, $EA
trap104:
  .byte $80, $FE, $EA, $EA
.segment "RESET"
reset:
  sei
  cld
  lda #$F8
  tam #$03
  ldx #$FF
  txs
  lda #$AA
  ldx #$11
  ldy #$22
  .byte $73
  .word payload_blob
  .word $3000
  .word {plen}
  jmp $3000
rom_halt:
  jmp trap100
.segment "BLOB"
payload_blob:
  .byte {pbytes}
.segment "VECTORS"
  .word trap100
  .word trap100
  .word trap100
  .word trap100
  .word reset
"""

_LBL = re.compile(r"^al ([0-9A-Fa-f]{6}) \.(trap100|trap104)$", re.M)


def parse_lines(stdout):
    recs = {}
    for line in stdout.splitlines():
        tag, _, body = line.partition(" ")
        if tag in ("CAP", "TABLE_SUMMARY", "CD_SUMMARY", "RUN", "INPUT", "FRAME",
                   "CDSNAP", "CD_EVENT", "HIT", "PHASE", "HALT"):
            try:
                recs.setdefault(tag, []).append(json.loads(body))
            except ValueError as error:
                raise ValueError(f"probe output invalid: {line[:160]!r}") from error
    return recs


class Ctx:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="frameaware-fused-")
        self.root = Path(self.tmp.name)
        self.rom, self.labels = {}, {}
        cfg = self.root / "fix.cfg"
        cfg.write_text(FIXTURE_CFG, encoding="ascii")
        slots = "\n".join("  .byte $60, $EA, $EA  ; RTS slot stub" for _ in range(81))
        # Payloads execute from WRAM $3000 (TII-copied at reset).
        # tbl1: JSR $E006 (slot 2) then BRA-self at $3003.
        # hlok: JSR $E006, JMP $3006, BRA-self at haltpt=$3006 (labeled halt).
        guests = {
            "tbl1": ([0x20, 0x06, 0xE0, 0x80, 0xFE], 0x3003),
            "hlok": ([0x20, 0x06, 0xE0, 0x4C, 0x06, 0x30, 0x80, 0xFE], 0x3006),
        }
        for name, (pbytes, halt_addr) in guests.items():
            src = self.root / f"{name}.s"
            src.write_text(FIXTURE_ASM.format(
                slots=slots, plen=len(pbytes),
                pbytes=", ".join(f"${x:02X}" for x in pbytes)), encoding="ascii")
            obj, rom, mp = self.root / f"{name}.o", self.root / f"{name}.pce", self.root / f"{name}.map"
            subprocess.run([executable("ca65"), str(src), "-o", str(obj), "-g"],
                           check=True, capture_output=True, text=True)
            subprocess.run([executable("ld65"), "-C", str(cfg), "-Ln", str(mp),
                            "-o", str(rom), str(obj)],
                           check=True, capture_output=True, text=True)
            assert rom.stat().st_size == 8192, name
            syms = {n: int(a, 16) & 0xFFFF for a, n in _LBL.findall(mp.read_text())}
            # tbl1 spins at its BRA-self address: point cd_halt_ok at a
            # never-held address so the run reaches budget (no early halt).
            # hlok's BRA-self sits exactly on cd_halt_ok (labeled halt path).
            if name == "tbl1":
                halt_addr = 0xE0F3
            labels = {"cd_halt_ok": halt_addr, "cd_unexpected_interrupt": syms["trap104"],
                      "cd_halt_fail": syms["trap100"]}
            (self.root / f"{name}.labels").write_text(
                "".join(f"{k} {v:x}\n" for k, v in labels.items()), encoding="ascii")
            self.rom[name] = rom
            self.labels[name] = self.root / f"{name}.labels"
        self.probe = self._build_probe()

    def _build_probe(self):
        src = dependency_dir("geargrafx").with_name(dependency_dir("geargrafx").name + "-debugger")
        make_dir = src / "platforms/libretro"
        r = subprocess.run(["make", "-s", "--no-print-directory", "-C", str(make_dir),
                            "--eval", "probe-objects:;@echo $(OBJECTS)", "probe-objects"],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise ValueError("BLOCKED: official Geargrafx objects missing; run make setup")
        objects = [(make_dir / p).resolve() for p in r.stdout.split()]
        if not objects or not all(p.is_file() for p in objects):
            raise ValueError("BLOCKED: official Geargrafx objects missing; run make setup")
        target = self.root / "probe-frameaware"
        cmd = ["g++", "-std=c++11", "-O0", "-fno-rtti", "-D__LIBRETRO__",
               "-DGG_DISABLE_VGMRECORDER", "-DGG_ENABLE_CDROM_CUEBIN_READAHEAD",
               "-I" + str(src / "src"), "-I" + str(make_dir),
               "-I" + str(src / "platforms/shared/dependencies/miniz"),
               "-I" + str(src / "platforms/shared/dependencies/json"),
               str(PROBE_SRC), *[str(p) for p in objects],
               "-pthread", "-lm", "-o", str(target)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if r.returncode != 0 or not target.is_file():
            raise ValueError(f"BLOCKED: probe build failed: {r.stderr[-2000:]}")
        return target

    def run_probe(self, fix, budget, mode="synthetic", cap="8", schedule=None, domain=None):
        cmd = [str(self.probe), str(self.rom[fix]), "-", str(self.labels[fix]),
               str(budget), mode, str(cap)]
        if schedule is not None:
            cmd.append(schedule)
        if domain is not None:
            cmd.append(domain)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        return r.returncode, parse_lines(r.stdout), r.stdout


CTX = None


def ctx():
    global CTX
    if CTX is None:
        CTX = Ctx()
    return CTX


def by_cycle(recs, tag, cycle):
    return [r for r in recs.get(tag, []) if r.get("cycle") == cycle]


class FrameawareFusedProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ctx()

    def test_step_synthetic_noinput_silent(self):
        rc, recs, _ = ctx().run_probe("tbl1", 3000)
        self.assertEqual(rc, 0)
        for cycle in ("cold", "warm"):
            (tbl,) = by_cycle(recs, "TABLE_SUMMARY", cycle)
            self.assertTrue(tbl["detector_valid_over_full_range"])
            self.assertTrue(tbl["table_complete"])
            (cds,) = by_cycle(recs, "CD_SUMMARY", cycle)
            # New R1-1/R1-2 schema keys present even when silent.
            self.assertEqual(cds["event_phase_changes"], 0)
            self.assertEqual(cds["sample_phase_changes"], 0)
            self.assertEqual(cds["phase_changes"],
                             cds["event_phase_changes"] + cds["sample_phase_changes"])
            self.assertIsNone(cds["cd_start"])
            (run,) = by_cycle(recs, "RUN", cycle)
            self.assertEqual(run["reason"], "budget")
            self.assertFalse(run["halt_confirmed"])

    def test_frame_schedule_issued_and_pos_domain(self):
        rc, recs, _ = ctx().run_probe("tbl1", 60000, schedule="1p,2r", domain="frame")
        self.assertEqual(rc, 0)
        self.assertEqual(len(recs.get("INPUT", [])), 4)  # cold+warm press+release
        for cycle in ("cold", "warm"):
            (run,) = by_cycle(recs, "RUN", cycle)
            self.assertEqual(run["schedule_issued"], 2)
            self.assertEqual(run["schedule_unissued"], 0)
            self.assertTrue(run["schedule_complete"])
        for event in recs.get("CD_EVENT", []):
            if event["kind"] == "input":
                self.assertEqual(event["pos_domain"], "frame")
                self.assertEqual(event["time_base"], "sample")

    def test_table_arrival_nonnull(self):
        # P: eligible caller + aligned entry => non-null step-indexed arrival.
        rc, recs, _ = ctx().run_probe("tbl1", 3000)
        self.assertEqual(rc, 0)
        for cycle in ("cold", "warm"):
            (tbl,) = by_cycle(recs, "TABLE_SUMMARY", cycle)
            self.assertEqual(tbl["table_total"], 1)
            self.assertEqual(tbl["table_counts"][2], 1)
            (cds,) = by_cycle(recs, "CD_SUMMARY", cycle)
            self.assertIsNotNone(cds["table_arrival"])
            self.assertEqual(cds["table_arrival"]["pos_domain"], "step")
            # Cold/warm arrival-step identity (same fixture, same budget).
        colds = [r["table_arrival"]["pos"] for r in by_cycle(recs, "CD_SUMMARY", "cold")
                 if r["table_arrival"]]
        warms = [r["table_arrival"]["pos"] for r in by_cycle(recs, "CD_SUMMARY", "warm")
                 if r["table_arrival"]]
        # Known warm+1 entry-phase signature (canon §4): the same arrival
        # lands one step later on warm. Pin the signature, not identity.
        self.assertEqual(len(colds), 1)
        self.assertEqual(len(warms), 1)
        self.assertEqual(warms[0] - colds[0], 1)

    def test_labeled_halt_equivalent_contract(self):
        # New check IDs (not J2-10): labeled halt => confirmed halt + drain.
        rc, recs, _ = ctx().run_probe("hlok", 60000, schedule="40p,42r", domain="frame")
        self.assertEqual(rc, 0)
        for cycle in ("cold", "warm"):
            (run,) = by_cycle(recs, "RUN", cycle)
            self.assertTrue(run["halt_confirmed"], cycle)
            self.assertEqual(run["reason"], "cd_halt_ok", cycle)
            self.assertEqual(run["schedule_issued"], 0)
            self.assertEqual(run["schedule_unissued"], 2)
            self.assertFalse(run["schedule_complete"])
            (tbl,) = by_cycle(recs, "TABLE_SUMMARY", cycle)
            self.assertTrue(tbl["detector_valid_over_full_range"])
            self.assertTrue(tbl["table_complete"])
            self.assertEqual(tbl["table_total"], 1)
            (cds,) = by_cycle(recs, "CD_SUMMARY", cycle)
            self.assertIsNotNone(cds["table_arrival"])
        self.assertEqual(len(by_cycle(recs, "TABLE_SUMMARY", "cold")), 1)
        self.assertEqual(len(by_cycle(recs, "TABLE_SUMMARY", "warm")), 1)

    def test_commercial_redaction(self):
        rc, recs, raw = ctx().run_probe("tbl1", 60000, mode="commercial",
                                        schedule="1p,2r", domain="frame")
        self.assertEqual(rc, 0)
        # R4-1: the regs lambda feeds HIT/PHASE/RUN, so commercial
        # redaction must cover ALL line kinds, not just CDSNAP/CD_EVENT.
        # Parse every kind emitted in commercial-output mode with
        # synthetic fixtures (no ./rom/, no media).
        runs = []
        for line in raw.splitlines():
            if line.startswith("CD_EVENT"):
                obj = json.loads(line[len("CD_EVENT "):])
                self.assertNotIn("lba", obj)
                self.assertNotIn("load_sector", obj)
                self.assertNotIn("load_count", obj)
            if line.startswith("CDSNAP"):
                obj = json.loads(line[len("CDSNAP "):])
                self.assertNotIn("load_sector", obj)
                self.assertNotIn("load_count", obj)
            if line.startswith("HIT"):
                obj = json.loads(line[len("HIT "):])
                self.assertNotIn("load_sector", obj, f"HIT leak: {line[:200]}")
                self.assertNotIn("load_count", obj, f"HIT leak: {line[:200]}")
                self.assertNotIn("buffer_head_hex", obj)
                # Phase/signals/IRQs stay (structural, not medium-specific).
                for key in ("scsi_phase", "scsi_signals",
                            "cd_irq_active", "cd_irq_enabled"):
                    self.assertIn(key, obj)
            if line.startswith("PHASE"):
                obj = json.loads(line[len("PHASE "):])
                self.assertNotIn("load_sector", obj, f"PHASE leak: {line[:200]}")
                self.assertNotIn("load_count", obj, f"PHASE leak: {line[:200]}")
                for key in ("scsi_phase", "scsi_signals",
                            "cd_irq_active", "cd_irq_enabled"):
                    self.assertIn(key, obj)
            if line.startswith("RUN"):
                obj = json.loads(line[len("RUN "):])
                runs.append(obj)
                self.assertNotIn("load_sector", obj, f"RUN leak: {line[:200]}")
                self.assertNotIn("load_count", obj, f"RUN leak: {line[:200]}")
                self.assertNotIn("result_hex", obj)
                self.assertNotIn("buffer_hex", obj)
                for key in ("scsi_phase", "scsi_signals",
                            "cd_irq_active", "cd_irq_enabled"):
                    self.assertIn(key, obj)
        # Both cycles emit RUN (cold+warm) even in commercial mode.
        self.assertGreaterEqual(len(runs), 2, "expected cold+warm RUN lines")
        # Aggregates still count every event in commercial mode.
        for cycle in ("cold", "warm"):
            (cds,) = by_cycle(recs, "CD_SUMMARY", cycle)
            self.assertEqual(cds["input_events"], 2)
            self.assertIsNotNone(cds["table_arrival"])

    def test_synthetic_details_present(self):
        rc, recs, raw = ctx().run_probe("tbl1", 60000, mode="synthetic",
                                        schedule="1p,2r", domain="frame")
        self.assertEqual(rc, 0)
        snaps = [json.loads(l[len("CDSNAP "):]) for l in raw.splitlines()
                 if l.startswith("CDSNAP")]
        self.assertTrue(snaps)
        for snap in snaps:
            self.assertIn("load_sector", snap)
            self.assertIn("load_count", snap)

    def test_dev_cd_real_scsi_events(self):
        # O: DEV-only internal-boot syscard + runtime-generated synthetic
        # CUE/BIN (no commercial media, no genuine BIOS). Real TRACE_SCSI
        # events flow into the module: event/sample split, per-kind counts,
        # cd_start event attribution, and commercial redaction on live data.
        from build_dev_boot_internal import build_dev_boot_internal
        from build_rom import main as build_dev_rom
        from make_cd_image import CUE_NAME, build_image
        previous = sys.argv[:]
        try:
            sys.argv = ["build_rom.py", "--mode", "debug"]
            build_dev_rom()
        finally:
            sys.argv = previous
        base = ROOT / "build/debug/bios-dev/dev-only-not-compatible-syscard3.pce"
        outdir = Path(tempfile.mkdtemp(prefix="frameaware-devboot-"))
        rom = build_dev_boot_internal(base, outdir, "debug")
        media = Path(tempfile.mkdtemp(prefix="frameaware-cdmedia-"))
        build_image(media)
        labels = outdir / "trace-labels.txt"
        cue = media / CUE_NAME
        exp_counts = [1, 2, 0, 0, 0, 0, 0, 0]
        for mode in ("synthetic", "commercial"):
            cmd = [str(ctx().probe), str(rom), str(cue), str(labels),
                   "60000", mode, "8", "-", "step"]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stderr[-1000:])
            recs = parse_lines(r.stdout)
            for cycle in ("cold", "warm"):
                (cds,) = by_cycle(recs, "CD_SUMMARY", cycle)
                self.assertEqual(cds["scsi_total"], 3, (mode, cycle))
                self.assertEqual(list(cds["scsi_counts"]), exp_counts)
                self.assertEqual((cds["event_phase_changes"],
                                  cds["sample_phase_changes"]), (1, 2))
                self.assertEqual(cds["load_updates"], 1)
                self.assertEqual(cds["cd_activity"], "CD_OBSERVED")
                # R2-3 real-core drain integration: monotonic consumption,
                # no gap/discontinuity, exact MEASURED max, no LOWER_BOUND.
                self.assertEqual((cds["gap_spans"], cds["lost_entries"]), (0, 0))
                self.assertFalse(cds["discontinuous"])
                self.assertEqual(cds["max_interval_scsi"]["status"], "MEASURED")
                self.assertNotIn("scsi_interval_lower_bound", cds)
                start = cds["cd_start"]
                self.assertEqual((start["time_base"], start["pos_domain"]),
                                 ("event", "step"))
                self.assertIsInstance(start["event_cycle"], int)
                (tbl,) = by_cycle(recs, "TABLE_SUMMARY", cycle)
                self.assertTrue(tbl["detector_valid_over_full_range"])
                self.assertTrue(tbl["table_complete"])
            for line in r.stdout.splitlines():
                if line.startswith("CD_EVENT"):
                    obj = json.loads(line[len("CD_EVENT "):])
                    self.assertEqual(obj["pos_domain"], "step")
                    if mode == "commercial":
                        self.assertNotIn("lba", obj)
                if line.startswith("CDSNAP") and mode == "commercial":
                    obj = json.loads(line[len("CDSNAP "):])
                    self.assertNotIn("load_sector", obj)
                    self.assertNotIn("load_count", obj)
        # Frame domain on the same media: consumption positions are frames.
        cmd = [str(ctx().probe), str(rom), str(cue), str(labels),
               "60000", "synthetic", "8", "-", "frame"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-1000:])
        recs = parse_lines(r.stdout)
        (cds,) = by_cycle(recs, "CD_SUMMARY", "cold")
        self.assertGreater(cds["scsi_total"], 0)
        self.assertEqual(cds["cd_start"]["pos_domain"], "frame")
        self.assertEqual(cds["cd_start"]["time_base"], "event")

    def test_malformed_schedule_fail_closed(self):
        rc, _, _ = ctx().run_probe("tbl1", 3000, schedule="1x,2r", domain="frame")
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
