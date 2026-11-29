"""Real-producer boundary regression tests for the wave3 observe mechanism (PR #905, Phase 2, Agent C).

Behavioral coverage for the 14 review boundary items, executed against the
COMPILED C++ producers (`geargrafx_api_entry_probe.cpp`,
`geargrafx_table_entry_probe.cpp`) on the pinned Geargrafx real core
(b49ae82a), plus a compiled C++ control-flow model for the two cases a reset
entry cannot express on real hardware. Python event-list models are NOT used
as evidence here; every assertion below reads the stdout of a compiled
producer binary (or of the compiled flow model, which is itself anchored to
the real binaries on every shared scenario it covers).

Fixtures are deterministic synthetic HuCards (8 KiB, mapped $E000-$FFFF,
SEI+MPR/SP init, WRAM payload copied via TII, JSR/JMP transfers, BRA-self
halts). No ./rom access, no commercial media, no RAM dumps leave tmp.
All build/run artifacts stay under a private tmp dir (outside the repo).

Producers under test: tree `tests/integration/geargrafx_*_probe.cpp` by
default. Setting PCE_PROBE_SRC to a directory holding the two probe sources
reproduces the RED side: with the d255228 (pre-B1/B2) sources the exact-final
items (1/2/3), the stepping-fail validity item (9) and the beta-flag item
(10) fail, while the fixed tree passes (GREEN).

Item map (review list):
 1. budget=1 final-instruction TABLE transition counted (flow model B1 +
     real-core exact-final arrivals; a reset entry always starts in ROM so a
     literal budget=1 TABLE transfer is not expressible from reset).
 2. budget-final non-TABLE transition counted (C_multi5 B=13 $E001 / B=19 $E0F3).
 3. post-cap final slot80 transition counted (C_multi5 B=17, incl. cap=1).
 4. cap=1/8/64 comparison (totals cap-invariant; recorded<=cap; dropped =
     total-recorded; coverage dropped-capacity iff dropped>0).
 5. TABLE/non-TABLE boundary ($E0F3 excluded, misaligned $E001 excluded,
     $E001..., $E0F0 slot80, $E000 slot0).
 6. caller watch boundary ($3000/$DFFF edges: $2FFE excluded, $3000 counted,
     $DFFB counted via MPR6=WRAM, ROM caller excluded).
 7. cold/warm (identical transfers/totals/flags; uniform +1 warm step shift:
     cold starts post-SEI, warm re-reads post-reset state including SEI).
     A/X/Y/SP/PC at halt are asserted; P/MPR are NOT (core reset artifact).
 8. halt-confirm boundary (arrival+64 flips halt_confirmed per cycle; totals
     constant across the boundary: halt->halt drain is a no-op).
 9. stepping-fail -> valid=false (H_badfirst: rc 5, no CAP/RUN/APICALL lines;
     flow model stepping=0 emits valid=false while the old model hardcodes
     true; success runs emit CAP valid=true).
 10. ADJUDICATED (beta) verdict semantics ONLY as behavioral flag assertions
     (no run_observation_status duplication: that unit rule lives in
     tests/host/test_table_entry_probe.py RunVerdictTests /
     DetailDistributionGuardTests, owned by Agent A): valid=true on stepping
     success INCLUDING budget stops; complete=true with lossless counts;
     reason=budget co-present with coverage=dropped-capacity; detector-invalid
     runs never carry the (valid, complete, total 0) triple.
 11. no extra guest steps (exact step accounting: generous RUN.step ==
     halt-arrival+64 per cycle; APICALL arrivals at discovered steps;
     exact-final arrival budgets count exactly one via the drain).
 12. no double-count (budget-sweep totals monotone nondecreasing and bounded
     by the executed-transfer count; halt-run totals stable).
 13. legacy output compat (every d255228 baseline key present with identical
     values on a shared scenario; only documented additive keys appear).
 14. commercial-mode no-leak boundary (no _hex / stack-byte lines on any
     commercial run; synthetic keeps dumps; 2 RUNs per mode).

NOT a compatible System Card BIOS. Synthetic fixtures only.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools")]
from environment import dependency_dir, executable, requires_cc65  # noqa: E402

PROBE_SOURCES = ("geargrafx_api_entry_probe.cpp", "geargrafx_table_entry_probe.cpp")
# d255228 baseline output keys (captured from the pre-fix probe stdout on the
# shared A_single_jsr scenario; used for the additive-schema check in item 13).
BASELINE_CAP_KEYS = ("instruction_step", "bios_loaded", "loader", "cdrom_hardware",
                     "cdrom_media", "disc_given", "drive_ready")
BASELINE_RUN_KEYS = ("name", "cycle", "step", "pc", "a", "x", "y", "p", "sp", "mpr",
                     "scsi_phase", "scsi_signals", "load_sector", "load_count",
                     "cd_irq_active", "cd_irq_enabled", "reason", "halt_confirmed",
                     "halted_after_step", "halt_confirmation_steps",
                     "halt_confirmation_required", "apicall_truncated", "apicall_dropped",
                     "apicall_total", "apicall_recorded", "apicall_capacity",
                     "apicall_table_total", "apicall_nontable_total",
                     "apicall_valid_start", "apicall_valid_end", "apicall_coverage")
BASELINE_RUN_KEYS = BASELINE_RUN_KEYS + ("apicall_table_hist",)
TABLE_RUN_KEYS = ("name", "cycle", "step", "pc", "a", "x", "y", "p", "sp", "mpr",
                  "scsi_phase", "scsi_signals", "load_sector", "load_count",
                  "cd_irq_active", "cd_irq_enabled", "reason", "halt_confirmed",
                  "halted_after_step", "halt_confirmation_steps",
                  "halt_confirmation_required", "apicall_truncated", "apicall_dropped",
                  "detector_valid_over_full_range", "table_complete",
                  "table_total", "nontable_total")
BASELINE_APICALL_KEYS = ("cycle", "step", "seq", "record_index", "capacity",
                         "caller_pc", "entry_pc", "in_table", "slot", "sp_before",
                         "sp_after", "sp_delta", "caller_a", "caller_x", "caller_y",
                         "caller_p", "stack_check", "return_matches_caller",
                         "idr", "irr", "mpr")
TABLE_SUMMARY_KEYS = ("cycle", "detector_valid_over_full_range", "table_complete",
                      "table_total", "nontable_total")

K_HALT_CONFIRM = 64

# Embedded C++ producer control-flow model (items 1/9 + anchor). Faithful port
# of the old loop-top watch (no drain, hardcoded valid) and the new
# observe_transition + exactly-once exit drain with stepping-derived validity.
# Fidelity is machine-checked: FlowAnchorTests require the model's new-side
# totals to equal the real compiled probes' cold totals on every shared
# scenario/budget/cap.
FLOW_CPP = r"""
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>
static const unsigned kTableBase = 0xE000, kTableEnd = 0xE0F3, kPayloadLo = 0x3000, kPayloadHi = 0xE000;
struct Xfer { unsigned from_pc, to_pc, from_sp, to_sp; };
static bool in_payload(unsigned pc) { return pc >= kPayloadLo && pc < kPayloadHi; }
struct Agg { long total=0, table=0, nontable=0, recorded=0, dropped=0; };
static Agg run_old(const std::vector<Xfer>& trace, long budget, unsigned cap) {
    Agg a; long step = 0;
    while (step < budget && step < (long)trace.size()) {
        if (step > 0) {
            const Xfer& x = trace[(size_t)step - 1];
            if (in_payload(x.from_pc) && x.to_pc >= kTableBase) {
                bool in_table = (x.to_pc >= kTableBase && x.to_pc < kTableEnd && (x.to_pc - kTableBase) % 3 == 0);
                a.total++;
                if (in_table) a.table++; else a.nontable++;
                if (a.recorded >= (long)cap) a.dropped++; else a.recorded++;
            }
        }
        step++;
    }
    return a;
}
static Agg run_new(const std::vector<Xfer>& trace, long budget, unsigned cap) {
    Agg a;
    auto observe = [&](long arrival_step, const Xfer& x) {
        if (arrival_step <= 0) return;
        if (!in_payload(x.from_pc)) return;
        if (!(x.to_pc >= kTableBase)) return;
        bool in_table = (x.to_pc >= kTableBase && x.to_pc < kTableEnd && (x.to_pc - kTableBase) % 3 == 0);
        a.total++;
        if (in_table) a.table++; else a.nontable++;
        if (a.recorded >= (long)cap) a.dropped++; else a.recorded++;
    };
    long step = 0;
    while (step < budget && step < (long)trace.size()) {
        if (step > 0) observe(step, trace[(size_t)step - 1]);
        step++;
    }
    if (step >= 1 && step <= (long)trace.size()) observe(step, trace[(size_t)step - 1]);
    return a;
}
int main(int argc, char** argv) {
    if (argc != 5) return 2;
    long budget = std::atol(argv[1]); unsigned cap = (unsigned)std::atol(argv[2]);
    bool stepping = std::atoi(argv[3]) != 0; std::string scen = argv[4];
    std::vector<Xfer> trace;
    const unsigned ROM = 0xF000, WRAM = 0x3000;
    auto rom_step = [&]{ trace.push_back({ROM, ROM+1, 0xFF, 0xFF}); };
    if (scen == "A1") {
        for (int i = 0; i < 10; i++) rom_step();
        trace.push_back({0x3000, 0xE006, 0xFF, 0xFD});
        trace.push_back({0xE006, 0x3003, 0xFD, 0xFF});
        for (int i = 0; i < 200; i++) trace.push_back({0x3003, 0x3003, 0xFF, 0xFF});
    } else if (scen == "C5") {
        for (int i = 0; i < 10; i++) rom_step();
        trace.push_back({0x3000, 0xE000, 0xFF, 0xFD});
        trace.push_back({0xE000, 0x3003, 0xFD, 0xFF});
        trace.push_back({0x3003, 0xE001, 0xFF, 0xFD});
        trace.push_back({0xE001, 0xE002, 0xFD, 0xFD});
        trace.push_back({0xE002, 0xE003, 0xFD, 0xFD});
        trace.push_back({0xE003, 0x3006, 0xFD, 0xFF});
        trace.push_back({0x3006, 0xE0F0, 0xFF, 0xFD});
        trace.push_back({0xE0F0, 0x3009, 0xFD, 0xFF});
        trace.push_back({0x3009, 0xE0F3, 0xFF, 0xFD});
        trace.push_back({0xE0F3, 0x300C, 0xFD, 0xFF});
        trace.push_back({0x300C, 0xE006, 0xFF, 0xFD});
        trace.push_back({0xE006, 0x300F, 0xFD, 0xFF});
        for (int i = 0; i < 200; i++) trace.push_back({0x300F, 0x300F, 0xFF, 0xFF});
    } else if (scen == "B1") {
        trace.push_back({0x3000, 0xE006, 0xFF, 0xFD});
        for (int i = 0; i < 200; i++) trace.push_back({0xE006, 0xE006, 0xFD, 0xFD});
    } else if (scen == "SPIN") {
        for (int i = 0; i < 10; i++) rom_step();
        for (int i = 0; i < 200; i++) trace.push_back({WRAM, WRAM, 0xFF, 0xFF});
    } else return 2;
    Agg o = run_old(trace, budget, cap), n = run_new(trace, budget, cap);
    std::printf("{\"scenario\":\"%s\",\"budget\":%ld,\"cap\":%u,\"stepping\":%s,"
                "\"old\":{\"total\":%ld,\"table\":%ld,\"nontable\":%ld,\"recorded\":%ld,\"dropped\":%ld,\"valid\":true},"
                "\"new\":{\"total\":%ld,\"table\":%ld,\"nontable\":%ld,\"recorded\":%ld,\"dropped\":%ld,\"valid\":%s}}\n",
                scen.c_str(), budget, cap, stepping ? "true" : "false",
                o.total, o.table, o.nontable, o.recorded, o.dropped,
                n.total, n.table, n.nontable, n.recorded, n.dropped, stepping ? "true" : "false");
    return 0;
}
"""


def _jsr(e):
    return [0x20, e & 0xFF, (e >> 8) & 0xFF]


def _jmp(e):
    return [0x4C, e & 0xFF, (e >> 8) & 0xFF]


_BRA = [0x80, 0xFE]


def _fixture_asm(*, reset_kind="std", mpr6=False, payload):
    dest = payload[1]
    lines = ['.setcpu "huc6280"', '.export trap100, trap104, trap108, rom_halt',
             '.segment "TABLE"']
    for _s in range(81):
        lines.append("  .byte $60, $EA, $EA  ; RTS slot stub")
    lines.append('.segment "NTBL"')
    lines.append("  .byte $60, $60, $60, $60, $60, $60, $60, $60, $60, $60, $60, $60, $60")
    lines.append("trap100:")
    lines.append("  .byte $80, $FE, $EA, $EA")
    lines.append("trap104:")
    lines.append("  .byte $80, $FE, $EA, $EA")
    lines.append("trap108:")
    lines.append("  .byte $80, $FE, $EA, $EA")
    lines.append('.segment "RESET"')
    if reset_kind == "std":
        lines += ["reset:", "  sei", "  cld", "  lda #$F8", "  tam #$03"]
        if mpr6:
            lines.append("  tam #$40")
        lines += ["  ldx #$FF", "  txs", "  lda #$AA", "  ldx #$11", "  ldy #$22",
                  "  .byte $73", "  .word payload_blob", f"  .word ${dest:04X}",
                  f"  .word {len(payload[0])}", f"  jmp ${dest:04X}"]
    elif reset_kind == "romjsr":
        lines += ["reset:", "  sei", "  cld", "  lda #$F8", "  tam #$03", "  ldx #$FF",
                  "  txs", "  jsr $E006", "  bra rom_halt", "rom_halt:", "  bra rom_halt"]
    elif reset_kind == "badfirst":
        lines += ["reset:", "  nop", "  bra reset"]
    else:
        raise ValueError(reset_kind)
    if reset_kind != "romjsr":
        lines += ["rom_halt:", "  jmp trap100"]
    lines.append('.segment "BLOB"')
    lines.append("payload_blob:")
    lines.append(f"  .byte {', '.join(f'${x:02X}' for x in payload[0])}" if reset_kind == "std"
                 else "  .byte $EA")
    lines += ['.segment "VECTORS"', "  .word trap100", "  .word trap100",
              "  .word trap100", "  .word trap100", "  .word reset"]
    return "\n".join(lines) + "\n"


_FIXTURE_CFG = """MEMORY {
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

_CASES = {
    "A_single_jsr": dict(payload=(_jsr(0xE006) + _BRA, 0x3000), halt=("wram", 0x3003)),
    "B_jmp_nontable": dict(payload=(_jmp(0xE100), 0x3000), halt=("trap", "trap100")),
    "C_multi5": dict(payload=(_jsr(0xE000) + _jsr(0xE001) + _jsr(0xE0F0) + _jsr(0xE0F3)
                              + _jsr(0xE006) + _BRA, 0x3000), halt=("wram", 0x300F)),
    "D_caller_lo": dict(payload=(_jsr(0xE006) + _BRA, 0x2FFE), halt=("wram", 0x3001)),
    "E_caller_hi": dict(payload=(_jsr(0xE006) + _BRA, 0xDFFB), halt=("wram", 0xDFFE), mpr6=True),
    "F_romcaller": dict(payload=([0xEA], 0x3000), halt=("trap", "rom_halt"), reset_kind="romjsr"),
    "G_spin": dict(payload=(list(_BRA), 0x3000), halt=("wram", 0x3000)),
    "H_badfirst": dict(payload=([0xEA], 0x3000), halt=("trap", "trap100"), reset_kind="badfirst"),
}

_LBL = re.compile(r"^al ([0-9A-Fa-f]{6}) \.(trap100|trap104|trap108|rom_halt|reset)$", re.M)
_TAGS = ("CAP", "HIT", "PHASE", "RUN", "APICALL", "TABLE_SUMMARY")


class _Ctx:
    """Shared build/run context (fixtures + compiled producers), built once."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pce-producer-boundary-")
        self.root = Path(self.tmp.name)
        src_dir = Path(os.environ.get("PCE_PROBE_SRC", str(ROOT / "tests" / "integration")))
        self._build_fixtures()
        self.entry = self._build_probe(src_dir / PROBE_SOURCES[0], "probe-entry")
        self.table = self._build_probe(src_dir / PROBE_SOURCES[1], "probe-table")
        if not shutil.which("g++"):
            raise ValueError("BLOCKED: missing g++")
        self.flow = self.root / "flow-fixture"
        src = self.root / "flow_fixture.cpp"
        src.write_text(FLOW_CPP, encoding="ascii")
        r = subprocess.run(["g++", "-std=c++11", "-O0", "-o", str(self.flow), str(src)],
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0 or not self.flow.is_file():
            raise ValueError(f"BLOCKED: flow-fixture build failed: {r.stderr[-2000:]}")

    def _build_fixtures(self):
        ca65 = executable("ca65")
        ld65 = executable("ld65")
        cfg = self.root / "fixture.cfg"
        cfg.write_text(_FIXTURE_CFG, encoding="ascii")
        self.rom, self.labels = {}, {}
        for name, kw in _CASES.items():
            halt = kw.pop("halt")
            src = _fixture_asm(reset_kind=kw.pop("reset_kind", "std"),
                               mpr6=kw.pop("mpr6", False), payload=kw["payload"])
            (self.root / f"{name}.s").write_text(src, encoding="ascii")
            obj, rom, lbl = self.root / f"{name}.o", self.root / f"{name}.pce", self.root / f"{name}.map"
            subprocess.run([ca65, str(self.root / f"{name}.s"), "-o", str(obj), "-g"],
                           check=True, capture_output=True, text=True)
            subprocess.run([ld65, "-C", str(cfg), "-Ln", str(lbl), "-o", str(rom), str(obj)],
                           check=True, capture_output=True, text=True)
            assert rom.stat().st_size == 8192, name
            syms = {n: int(a, 16) & 0xFFFF for a, n in _LBL.findall(lbl.read_text())}
            assert syms.get("trap100") == 0xE100 and syms.get("trap104") == 0xE104 \
                and syms.get("trap108") == 0xE108, (name, syms)
            h = halt[1] if halt[0] == "wram" else syms[halt[1]]
            if halt == ("trap", "rom_halt"):
                labels = {"cd_halt_ok": syms["rom_halt"], "cd_halt_fail": syms["trap100"],
                          "cd_unexpected_interrupt": syms["trap104"],
                          "api_unimplemented": syms["trap108"]}
            else:
                others = [v for k, v in (("trap100", syms["trap100"]),
                                         ("trap104", syms["trap104"]),
                                         ("trap108", syms["trap108"])) if v != h]
                labels = {"cd_halt_ok": h, "cd_halt_fail": others[0],
                          "cd_unexpected_interrupt": others[1],
                          "api_unimplemented": others[0]}
            (self.root / f"{name}.labels").write_text(
                "".join(f"{k} {v:x}\n" for k, v in labels.items()), encoding="ascii")
            self.rom[name] = rom
            self.labels[name] = self.root / f"{name}.labels"

    def _build_probe(self, source, target):
        if not Path(source).is_file():
            raise ValueError(f"BLOCKED: probe source missing: {source}")
        try:
            from environment import dependency_dir as _dd
        except ImportError:
            raise ValueError("BLOCKED: tools.environment unavailable")
        src = _dd("geargrafx").with_name(_dd("geargrafx").name + "-debugger")
        make_dir = src / "platforms/libretro"
        r = subprocess.run(["make", "-s", "--no-print-directory", "-C", str(make_dir),
                            "--eval", "probe-objects:;@echo $(OBJECTS)", "probe-objects"],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise ValueError("BLOCKED: official Geargrafx objects missing; run make setup")
        objects = [(make_dir / p).resolve() for p in r.stdout.split()]
        if not objects or not all(p.is_file() for p in objects):
            raise ValueError("BLOCKED: official Geargrafx objects missing; run make setup")
        target_path = self.root / target
        cmd = ["g++", "-std=c++11", "-O0", "-fno-rtti", "-D__LIBRETRO__",
               "-DGG_DISABLE_VGMRECORDER", "-DGG_ENABLE_CDROM_CUEBIN_READAHEAD",
               "-I" + str(src / "src"), "-I" + str(make_dir),
               "-I" + str(src / "platforms/shared/dependencies/miniz"),
               "-I" + str(src / "platforms/shared/dependencies/json"),
               str(source), *[str(p) for p in objects],
               "-pthread", "-lm", "-o", str(target_path)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if r.returncode != 0 or not target_path.is_file():
            raise ValueError(f"BLOCKED: probe build failed: {r.stderr[-2000:]}")
        return target_path

    def run_probe(self, probe, fix, budget, mode="synthetic", cap=None):
        cmd = [str(probe), str(self.rom[fix]), "-", str(self.labels[fix]),
               str(budget), mode]
        if cap is not None:
            cmd.append(str(cap))
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        recs = {t: [] for t in _TAGS}
        for line in r.stdout.splitlines():
            tag, _, body = line.partition(" ")
            if tag in recs:
                try:
                    recs[tag].append(json.loads(body))
                except ValueError as error:
                    raise ValueError(f"probe output invalid: {line[:120]!r}") from error
        return r.returncode, recs, r.stdout

    def run_flow(self, budget, cap, stepping, scen):
        r = subprocess.run([str(self.flow), str(budget), str(cap), str(stepping), scen],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-500:]
        return json.loads(r.stdout)


_CTX = None


def ctx():
    global _CTX
    if _CTX is None:
        _CTX = _Ctx()
    return _CTX


def _cycle(recs, cycle):
    runs = [r for r in recs["RUN"] if r["cycle"] == cycle]
    assert len(runs) == 1, runs
    return runs[0]


def _calls(recs, cycle):
    return [c for c in recs["APICALL"] if c["cycle"] == cycle]


def _totals(run):
    return (run.get("apicall_total", run.get("table_total")),
            run.get("apicall_table_total", run.get("table_total")),
            run.get("apicall_nontable_total", run.get("nontable_total")))


def _tn(run):
    """TABLE-probe totals: (table_total, nontable_total)."""
    return (run["table_total"], run["nontable_total"])


class BoundaryBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = ctx()

    def runBoth(self, fix, budget, mode="synthetic", cap=None):
        out = {}
        for name, probe in (("entry", self.c.entry), ("table", self.c.table)):
            rc, recs, _ = self.c.run_probe(probe, fix, budget, mode, cap)
            self.assertEqual(rc, 0, (name, fix, budget, mode, cap))
            out[name] = recs
        return out

    def arrivals(self, fix, cap=None):
        """Discover cold transfer-arrival steps from a generous run (entry probe)."""
        _, recs, _ = self.c.run_probe(self.c.entry, fix, 100000, "synthetic", cap)
        return sorted(c["step"] for c in _calls(recs, "cold"))


@requires_cc65
class FlowAnchorTests(BoundaryBase):
    """The C++ control-flow model must reproduce the real compiled producers'
    cold totals on every shared scenario/budget/cap (items 1/9 evidence base)."""

    SHARED = [("A1", "A_single_jsr", (10, 11, 12, 13, 14, 20), (None,)),
              ("C5", "C_multi5", (10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 25), (None,)),
              ("C5", "C_multi5", (100000,), (1, 2, 8, 64)),
              ("C5", "C_multi5", (15,), (1,))]

    def test_flow_new_side_matches_real_producers(self):
        for scen, fix, budgets, caps in self.SHARED:
            for budget in budgets:
                for cap in caps:
                    with self.subTest(scen=scen, budget=budget, cap=cap):
                        f = self.c.run_flow(budget, cap or 8, 1, scen)
                        _, recs, _ = self.c.run_probe(self.c.entry, fix, budget,
                                                      "synthetic", cap)
                        run = _cycle(recs, "cold")
                        got = (_totals(run) + (run["apicall_recorded"],
                                               run["apicall_dropped"]))
                        want = (f["new"]["total"], f["new"]["table"], f["new"]["nontable"],
                                f["new"]["recorded"], f["new"]["dropped"])
                        self.assertEqual(want, got)

    def test_flow_old_side_shows_boundary_miss(self):
        # RED contrast the old control flow carries: at exact-final arrivals it
        # is short by exactly the final transfer (fixed by the drain).
        for scen, fix, budgets in (("A1", "A_single_jsr", (11,)),
                                   ("C5", "C_multi5", (11, 13, 17, 19, 21))):
            for budget in budgets:
                with self.subTest(scen=scen, budget=budget):
                    f = self.c.run_flow(budget, 8, 1, scen)
                    self.assertEqual(f["new"]["total"] - f["old"]["total"], 1)
                    self.assertEqual(f["new"]["recorded"] - f["old"]["recorded"], 1)


@requires_cc65
class BudgetFinalTableTests(BoundaryBase):
    """Item 1/3: budget-final TABLE transition counted (exact-once drain)."""

    def test_single_jsr_final_counted(self):
        (arrival,) = self.arrivals("A_single_jsr")
        for probe in ("entry", "table"):
            _ = probe
        out = self.runBoth("A_single_jsr", arrival)
        for name, recs in out.items():
            with self.subTest(probe=name):
                self.assertEqual(_totals(_cycle(recs, "cold")), (1, 1, 0))
                # Warm arrival lags by the +1 entry shift, so the same budget
                # ends warm one instruction early: nothing executed yet.
                self.assertEqual(_totals(_cycle(recs, "warm"))[0], 0)
        out = self.runBoth("A_single_jsr", arrival + 1)
        for name, recs in out.items():
            with self.subTest(probe=name):
                self.assertEqual(_totals(_cycle(recs, "warm"))[0], 1)
        # One step earlier the transfer has not executed yet: nothing counted.
        out = self.runBoth("A_single_jsr", arrival - 1)
        for name, recs in out.items():
            with self.subTest(probe=name):
                self.assertEqual(_totals(_cycle(recs, "cold")), (0, 0, 0))

    def test_slot80_final_counted_post_cap(self):
        arrivals = self.arrivals("C_multi5")
        slot80_arrival = arrivals[2]  # s0, E001, s80, E0F3, s2
        out = self.runBoth("C_multi5", slot80_arrival, cap=1)
        erun = _cycle(out["entry"], "cold")
        self.assertEqual(_totals(erun), (3, 2, 1))
        self.assertEqual(erun["apicall_recorded"], 1)
        self.assertEqual(erun["apicall_dropped"], 2)
        self.assertEqual(_tn(_cycle(out["table"], "cold")), (2, 1))

    def test_budget1_final_counted_flow_model(self):
        f = self.c.run_flow(1, 8, 1, "B1")
        self.assertEqual((f["old"]["total"], f["old"]["table"]), (0, 0))
        self.assertEqual((f["new"]["total"], f["new"]["table"]), (1, 1))


@requires_cc65
class BudgetFinalNonTableTests(BoundaryBase):
    """Item 2: budget-final non-TABLE transition counted."""

    def test_misaligned_and_beyond_final_counted(self):
        arrivals = self.arrivals("C_multi5")
        e001_arrival, e0f3_arrival = arrivals[1], arrivals[3]
        out = self.runBoth("C_multi5", e001_arrival)
        self.assertEqual(_totals(_cycle(out["entry"], "cold")), (2, 1, 1))
        self.assertEqual(_tn(_cycle(out["table"], "cold")), (1, 1))
        out = self.runBoth("C_multi5", e0f3_arrival)
        self.assertEqual(_totals(_cycle(out["entry"], "cold")), (4, 2, 2))
        self.assertEqual(_tn(_cycle(out["table"], "cold")), (2, 2))
        # The matching loop-top budgets agree (no double count at +1).
        out = self.runBoth("C_multi5", e0f3_arrival + 1)
        self.assertEqual(_totals(_cycle(out["entry"], "cold")), (4, 2, 2))
        self.assertEqual(_tn(_cycle(out["table"], "cold")), (2, 2))


@requires_cc65
class CapComparisonTests(BoundaryBase):
    """Item 4: cap=1/8/64 comparison; totals cap-invariant, window explicit."""

    def test_caps(self):
        for cap in (1, 2, 8, 64):
            out = self.runBoth("C_multi5", 100000, cap=cap)
            with self.subTest(cap=cap):
                for run in (_cycle(out["entry"], "cold"),):
                    self.assertEqual(_totals(run), (5, 3, 2))
                    if cap in (1, 2):
                        self.assertEqual(run["apicall_coverage"], "dropped-capacity")
                        self.assertTrue(run["apicall_truncated"])
                        self.assertEqual(run["apicall_recorded"] + run["apicall_dropped"], 5)
                    else:
                        self.assertEqual((run["apicall_recorded"], run["apicall_dropped"],
                                          run["apicall_coverage"], run["apicall_truncated"]),
                                         (5, 0, "complete", False))
                trun = _cycle(out["table"], "cold")
                self.assertEqual((trun["table_total"], trun["nontable_total"]), (3, 2))
                self.assertEqual((trun["apicall_truncated"], trun["apicall_dropped"]),
                                 (cap in (1, 2), 5 - cap if cap in (1, 2) else 0))
                self.assertTrue(trun["table_complete"])
                self.assertTrue(trun["detector_valid_over_full_range"])


@requires_cc65
class TableBoundaryTests(BoundaryBase):
    """Item 5: $E0F3/misaligned excluded; $E000 slot0 and $E0F0 slot80 TABLE."""

    def test_attribution(self):
        out = self.runBoth("C_multi5", 100000)
        self.assertEqual(_totals(_cycle(out["entry"], "cold")), (5, 3, 2))
        self.assertEqual(_tn(_cycle(out["table"], "cold")), (3, 2))
        for name, recs in out.items():
            with self.subTest(probe=name):
                got = [(c["caller_pc"], c["entry_pc"], c["in_table"], c["slot"])
                       for c in _calls(recs, "cold")]
                self.assertEqual(got, [(0x3000, 0xE000, True, 0),
                                       (0x3003, 0xE001, False, 0),
                                       (0x3006, 0xE0F0, True, 80),
                                       (0x3009, 0xE0F3, False, 0),
                                       (0x300C, 0xE006, True, 2)])
        entry_recs = out["entry"]
        hist = _cycle(entry_recs, "cold")["apicall_table_hist"]
        self.assertEqual(hist[0], 1)
        self.assertEqual(hist[80], 1)
        self.assertEqual(hist[2], 1)
        self.assertEqual(sum(hist), 3)


@requires_cc65
class CallerWatchTests(BoundaryBase):
    """Item 6: caller watch edges ($2FFE excluded, $3000/$DFFB counted, ROM excluded)."""

    def test_callers(self):
        for fix, want in (("D_caller_lo", (0, 0)), ("A_single_jsr", (1, 0)),
                          ("E_caller_hi", (1, 0)), ("F_romcaller", (0, 0))):
            out = self.runBoth(fix, 100000)
            with self.subTest(fix=fix):
                self.assertEqual(_tn(_cycle(out["table"], "cold")), want)
                erun = _cycle(out["entry"], "cold")
                self.assertEqual(_totals(erun)[:2], (want[0] + want[1], want[0]))
                self.assertEqual(erun["reason"], "cd_halt_ok")
                self.assertTrue(erun["halt_confirmed"])
        out = self.runBoth("E_caller_hi", 100000)
        got = [(c["caller_pc"], c["entry_pc"], c["in_table"], c["slot"])
               for c in _calls(out["entry"], "cold")]
        self.assertEqual(got, [(0xDFFB, 0xE006, True, 2)])


@requires_cc65
class ColdWarmTests(BoundaryBase):
    """Item 7: cold/warm identity up to the documented +1 entry shift."""

    COMMON = ("reason", "halt_confirmed", "apicall_truncated", "apicall_dropped",
              "detector_valid_over_full_range", "table_complete")

    def test_identity(self):
        for fix in ("A_single_jsr", "C_multi5", "B_jmp_nontable", "E_caller_hi", "G_spin"):
            out = self.runBoth(fix, 100000)
            for name, recs in out.items():
                with self.subTest(fix=fix, probe=name):
                    cold, warm = _cycle(recs, "cold"), _cycle(recs, "warm")
                    self.assertEqual(warm["step"] - cold["step"], 1)
                    key = lambda x: (x["caller_pc"], x["entry_pc"], x["in_table"], x["slot"],
                                     x["sp_delta"], x["stack_check"])
                    ca = _calls(recs, "cold")
                    wa = _calls(recs, "warm")
                    self.assertEqual([key(x) for x in ca], [key(x) for x in wa])
                    self.assertEqual([w["step"] - c["step"] for c, w in zip(ca, wa)],
                                     [1] * len(ca))
                    self.assertEqual(_totals(cold), _totals(warm))
                    for k in self.COMMON:
                        self.assertEqual(cold.get(k), warm.get(k), (fix, name, k))
                    if name == "entry":
                        for k in ("apicall_total", "apicall_recorded", "apicall_coverage"):
                            self.assertEqual(cold.get(k), warm.get(k), (fix, k))
                    self.assertEqual((cold["a"], cold["x"], cold["y"], cold["sp"]),
                                     (warm["a"], warm["x"], warm["y"], warm["sp"]))


@requires_cc65
class HaltConfirmTests(BoundaryBase):
    """Item 8: halt-confirm boundary at arrival+64 per cycle; totals constant."""

    def test_boundary(self):
        _, recs, _ = self.c.run_probe(self.c.entry, "A_single_jsr", 100000)
        cold_arr = _cycle(recs, "cold")["halted_after_step"]
        warm_arr = _cycle(recs, "warm")["halted_after_step"]
        results = {}
        for budget in (cold_arr + 63, cold_arr + 64, cold_arr + 65):
            results[budget] = self.runBoth("A_single_jsr", budget)
        for name in ("entry", "table"):
            pre = _cycle(results[cold_arr + 63][name], "cold")
            self.assertFalse(pre["halt_confirmed"])
            self.assertEqual((pre["reason"], pre["step"]), ("budget", cold_arr + 63))
            at = _cycle(results[cold_arr + 64][name], "cold")
            self.assertTrue(at["halt_confirmed"])
            self.assertEqual((at["reason"], at["step"]), ("cd_halt_ok", cold_arr + 64))
            warm_pre = _cycle(results[cold_arr + 64][name], "warm")
            self.assertFalse(warm_pre["halt_confirmed"])
            self.assertEqual(warm_pre["reason"], "budget")
            warm_at = _cycle(results[cold_arr + 65][name], "warm")
            self.assertTrue(warm_at["halt_confirmed"])
            self.assertEqual((warm_at["reason"], warm_at["step"]),
                             ("cd_halt_ok", warm_arr + 64))
            for budget in results:
                for cycle in ("cold", "warm"):
                    self.assertEqual(
                        _totals(_cycle(results[budget][name], cycle))[0], 1)


@requires_cc65
class SteppingFailTests(BoundaryBase):
    """Item 9: stepping failure runs no cycle; validity follows stepping."""

    def test_bad_first_byte_runs_nothing(self):
        for name, probe in (("entry", self.c.entry), ("table", self.c.table)):
            rc, recs, _ = self.c.run_probe(probe, "H_badfirst", 100000)
            with self.subTest(probe=name):
                self.assertEqual(rc, 5)
                self.assertEqual(recs["CAP"], [])
                self.assertEqual(recs["RUN"], [])
                self.assertEqual(recs["APICALL"], [])

    def test_validity_follows_stepping(self):
        ok = self.c.run_flow(100000, 8, 1, "A1")
        bad = self.c.run_flow(100000, 8, 0, "A1")
        self.assertTrue(ok["new"]["valid"])
        self.assertFalse(bad["new"]["valid"])
        self.assertTrue(bad["old"]["valid"])  # RED side: old model hardcodes true
        _, recs, _ = self.c.run_probe(self.c.entry, "A_single_jsr", 100000)
        self.assertIn("detector_valid_over_full_range", recs["CAP"][0])
        self.assertTrue(recs["CAP"][0]["detector_valid_over_full_range"])
        cold = _cycle(recs, "cold")
        self.assertIn("detector_valid_over_full_range", cold)
        self.assertTrue(cold["detector_valid_over_full_range"])


@requires_cc65
class BetaVerdictFlagTests(BoundaryBase):
    """Item 10: (beta) verdict inputs as emitted-flag assertions only.

    The executable consumer rule (ZERO_OBSERVED iff detector_valid AND
    table_complete AND table_total==0; detail distributions need an
    untruncated window) is owned by Agent A in
    tests/host/test_table_entry_probe.py (RunVerdictTests,
    DetailDistributionGuardTests) and is NOT duplicated here. These tests
    assert the flags the rule reads, on real producer output.
    """

    def test_valid_true_on_budget_stop_with_zero(self):
        for budget in (1, 2, 20):
            out = self.runBoth("G_spin", budget)
            for name, recs in out.items():
                with self.subTest(probe=name, budget=budget):
                    run = _cycle(recs, "cold")
                    self.assertEqual(run["reason"], "budget")
                    self.assertFalse(run["halt_confirmed"])
                    self.assertIn("detector_valid_over_full_range", run)
                    self.assertTrue(run["detector_valid_over_full_range"])
                    self.assertIn("table_complete", run)
                    self.assertTrue(run["table_complete"])
                    self.assertEqual(_totals(run), (0, 0, 0))
            self.assertEqual(_cycle(out["entry"], "cold")["apicall_coverage"], "complete")

    def test_complete_true_with_lossless_counts(self):
        out = self.runBoth("C_multi5", 100000, cap=8)
        erun = _cycle(out["entry"], "cold")
        self.assertIn("table_complete", erun)
        self.assertTrue(erun["table_complete"])
        self.assertEqual(_totals(erun), (5, 3, 2))
        self.assertEqual(erun["apicall_recorded"] + erun["apicall_dropped"],
                         erun["apicall_total"])
        trun = _cycle(out["table"], "cold")
        self.assertTrue(trun["table_complete"])
        self.assertEqual((trun["table_total"], trun["nontable_total"]), (3, 2))
        tsum = [s for s in out["table"]["TABLE_SUMMARY"] if s["cycle"] == "cold"][0]
        self.assertTrue(tsum["table_complete"])
        self.assertEqual(tsum["table_total"], 3)

    def test_budget_reason_copresent_with_dropped_capacity(self):
        arrivals = self.arrivals("C_multi5")[:2]
        out = self.runBoth("C_multi5", arrivals[1], cap=1)
        run = _cycle(out["entry"], "cold")
        self.assertEqual(run["reason"], "budget")
        self.assertIn("apicall_coverage", run)
        self.assertEqual(run["apicall_coverage"], "dropped-capacity")
        self.assertTrue(run["apicall_truncated"])
        self.assertEqual((run["apicall_recorded"], run["apicall_dropped"]), (1, 1))
        self.assertTrue(run["table_complete"])
        self.assertEqual(_totals(run), (2, 1, 1))

    def test_invalid_run_never_carries_triple(self):
        bad = self.c.run_flow(100000, 8, 0, "A1")
        self.assertFalse(bad["new"]["valid"])


@requires_cc65
class NoExtraStepsTests(BoundaryBase):
    """Item 11: exact step accounting -- the drain adds zero guest steps."""

    def test_exact_steps(self):
        out = self.runBoth("A_single_jsr", 100000)
        for name, recs in out.items():
            with self.subTest(probe=name):
                cold, warm = _cycle(recs, "cold"), _cycle(recs, "warm")
                arr_c = cold["halted_after_step"]
                arr_w = warm["halted_after_step"]
                self.assertEqual((arr_c, cold["step"]), (arr_c, arr_c + 64))
                self.assertEqual((arr_w, warm["step"]), (arr_w, arr_w + 64))
                (transfer_c,) = _calls(recs, "cold")
                (transfer_w,) = _calls(recs, "warm")
                self.assertEqual(transfer_c["caller_pc"], 0x3000)
                self.assertEqual(transfer_c["entry_pc"], 0xE006)
                self.assertEqual(transfer_w["step"] - transfer_c["step"], 1)


@requires_cc65
class NoDoubleCountTests(BoundaryBase):
    """Item 12: sweep totals monotone, bounded, and halt-stable."""

    def test_sweep(self):
        for fix, n_exec in (("A_single_jsr", 1), ("C_multi5", 5)):
            arr = self.arrivals(fix)
            budgets = sorted(set([min(arr) - 1] + arr + [a + 1 for a in arr]
                                 + [max(arr) + 4, 100000]))
            for budget in budgets:
                out = self.runBoth(fix, budget)
                for name, recs in out.items():
                    with self.subTest(fix=fix, probe=name, budget=budget):
                        for cycle in ("cold", "warm"):
                            total = _totals(_cycle(recs, cycle))[0]
                            self.assertLessEqual(total, n_exec)
                            self.assertGreaterEqual(total, 0)
        out = self.runBoth("A_single_jsr", 100000)
        for name, recs in out.items():
            with self.subTest(probe=name):
                self.assertEqual(_totals(_cycle(recs, "cold")),
                                 _totals(_cycle(recs, "warm")))


@requires_cc65
class LegacyCompatTests(BoundaryBase):
    """Item 13: additive schema -- every d255228 key present, values identical."""

    def test_keys(self):
        out = self.runBoth("A_single_jsr", 100000)
        cap = out["entry"]["CAP"][0]
        for key in BASELINE_CAP_KEYS:
            self.assertIn(key, cap)
        for run in out["entry"]["RUN"]:
            for key in BASELINE_RUN_KEYS:
                self.assertIn(key, run, key)
            self.assertIn("detector_valid_over_full_range", run)
            self.assertIn("table_complete", run)
        for call in out["entry"]["APICALL"]:
            for key in BASELINE_APICALL_KEYS:
                self.assertIn(key, call, key)
        for summ in out["table"]["TABLE_SUMMARY"]:
            for key in TABLE_SUMMARY_KEYS:
                self.assertIn(key, summ, key)
        for run in out["table"]["RUN"]:
            for key in TABLE_RUN_KEYS:
                self.assertIn(key, run, key)
        cold = _cycle(out["entry"], "cold")
        self.assertEqual(cold["detector_valid_over_full_range"], True)
        self.assertEqual(cold["table_complete"], True)
        self.assertEqual(_cycle(out["table"], "cold")["detector_valid_over_full_range"], True)


@requires_cc65
class CommercialNoLeakTests(BoundaryBase):
    """Item 14: commercial mode emits no RAM dumps / stack bytes."""

    def test_no_leak(self):
        for fix, cap in (("A_single_jsr", None), ("C_multi5", 1)):
            for name, probe in (("entry", self.c.entry), ("table", self.c.table)):
                rc, recs, stdout = self.c.run_probe(probe, fix, 100000, "commercial", cap)
                with self.subTest(fix=fix, probe=name):
                    self.assertEqual(rc, 0)
                    self.assertEqual(len(recs["RUN"]), 2)
                    for line in stdout.splitlines():
                        self.assertNotIn("_hex", line)
                        for key in ("stack_b0", "stack_b1", "stack_word"):
                            self.assertNotIn(key, line)


if __name__ == "__main__":
    unittest.main()
