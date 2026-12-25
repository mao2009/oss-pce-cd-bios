"""Matched-selection A/B/C/D real-core comparison (Issue #789).

Same synthetic CUE/BIN, track, INDEX01 LBA, payload bytes, selection record,
cold/warm conditions, and execution budget for all four variants:

  A: normal PUBLIC loader (all stubs non-returning).
  B: $02 fake RTS (PR #757 pattern).
  C: $02+$33 fake RTS (PR #759 pattern).
  D: $02 CD_BASE proto + $03 CD_READ link + $33 EX_DSPOFF real processing
     (triple-link #788, EXPERIMENTAL contract only, NOT genuine ABI).

Unified synthetic disc (SEL=0x109=265, track 1) carries BOTH encodings of the
same unified payload (225B, $3000, 1..255B for D):
  frame 265 (INDEX01): encode_sector(265, code) for D XSEL boot;
  frames 267/266: body_for(code)/info_sector for A/B/C IPL boot.
Both boot flows hand off the same code bytes to $3000. Selection
(track/LBA/identity) is derived once from the exact mounted CUE and embedded
in D; A/B/C embed the same SEL at build time. Mismatch on any side is
BLOCKED, never a silent pass.

Unified payload order is $02->$33->$03 (SEQ23 order) with full D $03
experimental inputs (base/block/window/MPR1=$F8/work-RAM stack/IRQs masked):
  A halts at $02 (X=2, 1 API); B returns $02 (fake) then halts at $33 (X=51,
  2 APIs); C returns $02+$33 (fake) then halts at $03 (X=3, 3 APIs);
  D returns all three real (state/LINK_RES/$2800 transfer/shadow) then halts
  clean. Fake vs real is distinguished by callee-exclusive side effects
  (proto state $2400, LINK_RES+$2800 transfer, dspoff shadow), never by
  manifest declaration or entry arrival alone.

Pinned cc65 71746c8 + pinned Geargrafx b49ae82a. Synthetic only. Runs in
`make test-real-core` / `make integration-test`, never in the host stage.
Commercial media: opt-in only via tools/commercial_media (worktree fallback,
recursive, symlink/traversal BLOCKED, sanitized count-only); no CUE ->
NOT_RUN; no commercial boot path -> BLOCKED (never opened/read/executed).

NOT a compatible System Card BIOS. NOT an ABI claim. Genuine ABI stays
UNKNOWN/BLOCKED. release_eligible=False, DEV_CALLABLE 0, reference JSR 0/81,
ABI VERIFIED 0/81.
"""
import copy
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tools.environment import cc65_required, cc65_skip_reason, requires_cc65  # noqa: E402

MODE = "debug"
SEL = 0x109
TRACK = 1
STEP_BUDGET = 12_000_000
BUFFER_BASE = 0x2800
RES_OFF = 0x3100 - BUFFER_BASE

# Unified payload: $02->$33->$03 with D $03 experimental inputs.
# Base = INDEX01 (265 = $0109: LO=$09, MID=$01, HI=$00) for DATA;
# block = 3 -> LBA 268 (sector_payload data, not IPL info/body);
# window = INDEX01. MPR1=$F8/stack/SEI inherited from bootloader (plus
# explicit TXS/SEI here, no TAM/CLI). 225B, EXEC $3000, 1..255B for D.
UNIFIED_PAYLOAD_ASM = r"""
.setcpu "huc6280"
.segment "PAYLOAD"
.export payload_entry, payload_done, payload_halt
RESBASE = $3100
MARK = $3F00
RETVEC = $3F10
SEQ02 = $E006
ENTRY03 = $E009
ENTRY33 = $E099
payload_entry:
    cld
    lda #$00
    ldx #$07
@zst: sta $2400,x
    dex
    bpl @zst
    lda #$FF
    sta $2404
    lda #$01
    sta $20F8
    lda #$00
    sta $20F9
    sta $20FA
    sta $20FF
    lda #$80
    sta $20FB
    lda #$09
    sta $20FC
    lda #$01
    sta $20FD
    lda #$00
    sta $20FE
    ldx #$FF
    txs
    sei
    jsr SEQ02
    sta $3101
    php
    pla
    sta $3102
    lda #$02
    sta $3103
    ldx #$07
@cpst: lda $2400,x
    sta $3104,x
    dex
    bpl @cpst
    lda #$42
    sta $2502
    lda #$A5
    sta $2503
    jsr ENTRY33
    sta $3110
    php
    pla
    sta $3111
    lda #$33
    sta $3112
    lda $2502
    sta $3113
    lda $2503
    sta $3114
    lda #$03
    sta $20F2
    lda #$00
    sta $20F3
    sta $20F4
    lda #$09
    sta $20F5
    lda #$01
    sta $20F6
    lda #$00
    sta $20F7
    jsr ENTRY03
    sta $3120
    php
    pla
    sta $3121
    tsx
    txa
    sta $3122
    lda #$03
    sta $3123
    ldx #$09
@cplr: lda $2320,x
    sta $3124,x
    dex
    bpl @cplr
    ldx #$07
@hd: lda $2800,x
    sta $312E,x
    dex
    bpl @hd
    lda #$AA
    sta $3100
    lda #$A5
    sta MARK
    lda #$5A
    sta MARK+1
    tma #$02
    sta MARK+4
    tsx
    txa
    sta MARK+5
    lda #$3C
    sta MARK+6
payload_done:
    ; D returns to the experimental boot through RETVEC. A/B/C (public IPL)
    ; never install a return vector, so jmp (RETVEC) would indirect through
    ; $0000 (the I/O page) and trap; halt at a labelled self-loop instead so
    ; the end of the payload is an observable, meaningful halt.
    lda RETVEC
    ora RETVEC+1
    beq payload_halt
    jmp (RETVEC)
payload_halt:
    bra payload_halt
"""


def build_unified_payload(out_dir, name="unified"):
    from environment import executable
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = out_dir / f"{name}.s"
    src.write_text(UNIFIED_PAYLOAD_ASM, encoding="ascii")
    obj = out_dir / f"{name}.o"
    bin_path = out_dir / f"{name}.bin"
    lbl = out_dir / f"{name}.lbl"
    cfg = out_dir / f"{name}.cfg"
    cfg.write_text("MEMORY { RAM: start = $3000, size = $0800, file = %O; }\n"
                   "SEGMENTS { PAYLOAD: load = RAM, type = ro, start = $3000; }\n",
                   encoding="ascii")
    subprocess.run([executable("ca65"), str(src), "-o", str(obj), "-g"], check=True)
    subprocess.run([executable("ld65"), "-C", str(cfg), "-o", str(bin_path),
                    "-Ln", str(lbl), str(obj)], check=True)
    code = bin_path.read_bytes()
    if not 1 <= len(code) <= 255:
        raise ValueError(f"unified payload {len(code)} bytes outside 1..255")
    text = lbl.read_text(encoding="utf-8")
    found = {}
    for address, label in re.findall(r"^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z_0-9]*)$", text, re.M):
        if label in ("payload_entry", "payload_done", "payload_halt"):
            found.setdefault(label, int(address, 16))
    if set(found) != {"payload_entry", "payload_done", "payload_halt"}:
        raise ValueError("unified payload labels missing")
    from build_cdload_exec import EXEC_ADDRESS
    if found["payload_entry"] != EXEC_ADDRESS:
        raise ValueError(f"unified payload_entry != ${EXEC_ADDRESS:04X}")
    return code, found


def build_unified_disc(work_dir, code):
    """Same CUE for A/B/C IPL boot and D XSEL boot (pure build, no core)."""
    import geargrafx_ipl_loader as L
    from make_cd_image import BIN_NAME
    from build_cdload_exec import encode_sector, USER_OFFSET, SECTOR_BYTES
    from make_cd_image import RAW_BYTES
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    body = L.body_for(code, 1)
    info = L.info_sector(2, 1, 0x3000, 0x3000, [0, 1, 2, 3, 4], 0, sum(body) & 0xFFFF)
    frames = L.case_disc({"n": 1, "iplblk": 2}, body, info)
    cue = L.make_disc(work_dir, frames)
    sector = encode_sector(SEL, code)
    bin_path = work_dir / BIN_NAME
    raw = bytearray(bin_path.read_bytes())
    at = SEL * RAW_BYTES + USER_OFFSET
    raw[at:at + SECTOR_BYTES] = sector
    bin_path.write_bytes(raw)
    return cue


def unified_record(buffer):
    if len(buffer) != 6144:
        raise ValueError(f"RAM dump {len(buffer)} bytes, expected 6144")
    res = buffer[RES_OFF:RES_OFF + 60]
    return {
        "magic": res[0],
        "a1": res[1], "p1": res[2], "order1": res[3],
        "state": list(res[4:12]),
        "a33": res[0x10], "p33": res[0x11], "order33": res[0x12],
        "shadow": list(res[0x13:0x15]),
        "a3": res[0x20], "p3": res[0x21], "sp3": res[0x22], "order3": res[0x23],
        "link_res": list(res[0x24:0x2E]),
        "head": bytes(res[0x2E:0x36]),
    }


@requires_cc65
class MatchedSelectionRealCoreTests(unittest.TestCase):
    """A/B/C/D on the same synthetic medium, cold/warm, same budget."""

    @classmethod
    def setUpClass(cls):
        if not sys.platform.startswith("linux"):
            raise unittest.SkipTest("real-core needs Linux-pinned Geargrafx")
        reason = cc65_skip_reason()
        if reason is not None:
            if cc65_required():
                raise AssertionError(f"REQUIRED tool missing: {reason}")
            raise unittest.SkipTest(f"SKIP cc65-dependent: {reason}")
        from build_rom import build
        from build_cdload_exec import encode_sector
        from build_dev_ipl_loader_bios import build_ipl_loader_bios, parse_labels as parse_ipl
        from build_slot02_return_loader import build_slot02_return_bios
        from build_experimental_bios_boot import build_experimental_bios_boot
        from experimental_track_selection import selection_from_cue, snapshot_media
        from geargrafx_api import compile_probe
        from geargrafx_cdread import execute
        from make_cd_image import sector_payload
        cls.work = Path(tempfile.mkdtemp(prefix="pce-matched-selection-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, ignore_errors=True)
        normal_path = build(cls.work / "normal", root=ROOT)
        cls.normal = normal_path.read_bytes()
        code, pay_syms = build_unified_payload(cls.work / "pay-unified")
        disc_dir = cls.work / "unified-disc"
        cue = build_unified_disc(disc_dir, code)
        cue = snapshot_media(cue, cls.work / "unified-mounted")
        selected = selection_from_cue(cue, cue)
        if selected["lba"] != SEL or selected["track"] != TRACK:
            raise ValueError(f"unified selection mismatch: {selected}")
        # D ROM (experimental XSEL boot, same cue/code).
        out_d = cls.work / "exp-unified"
        # The D boot builder's custom-payload contract accepts exactly
        # PAYLOAD_LABELS; payload_halt is an A/B/C-only halt target.
        d_payload_symbols = {name: pay_syms[name]
                             for name in ("payload_entry", "payload_done")}
        exp_path = build_experimental_bios_boot(normal_path, out_d, "debug",
                                                 cue, code, d_payload_symbols)
        exp = exp_path.read_bytes()
        if normal_path.read_bytes() != cls.normal:
            raise ValueError("BLOCKED: unified build mutated the normal DEV ROM input")
        import json
        manifest = json.loads((out_d / "manifest.json").read_text(encoding="utf-8"))
        embedded = manifest.get("selection_contract", {})
        if embedded.get("lba") != selected["lba"]:
            raise ValueError("BLOCKED: D embedded selection LBA != executed medium LBA")
        if embedded.get("media_identity") != selected["media_identity"]:
            raise ValueError("BLOCKED: D embedded media identity != executed medium identity")
        # A/B/C ROMs (IPL boot, same SEL, same disc).
        defines = ["-D", "IPL_PUBLIC"]
        out_abc = cls.work / "abc-unified"
        rom_a, lab_a_full = build_ipl_loader_bios(normal_path, out_abc, SEL, "debug",
                                                   "g5a-unified", defines, private_input=False)
        _, exp_b, _ = build_slot02_return_bios(normal_path, out_abc, SEL, "debug",
                                                "g5b-unified", defines, private_input=False,
                                                slots=(0x02,), issue=756)
        _, exp_c, _ = build_slot02_return_bios(normal_path, out_abc, SEL, "debug",
                                                "g5c-unified", defines, private_input=False,
                                                slots=(0x02, 0x33), issue=758)
        # Mechanically verify matched inputs (same CUE/BIN/track/LBA/payload/selection).
        # MEDIUM #790: A/B/C LBA comes from the actually generated ROM bytes
        # bound to their builder manifests (hash-verified), never from the SEL
        # constant passed to the builders. Track is NOT embedded in IPL ROMs
        # (ipl_loader_rom.s takes only IPL_SEL); A/B/C track below is the
        # executed track for the static consistency check and is recorded as
        # INFERRED post-run from successful IPL boot (stub arrival with the
        # expected X), never OBSERVED pre-run from ROM bytes. Only LBA is
        # ROM-OBSERVED here; D track/LBA/identity are ROM-OBSERVED via its
        # embedded selection_contract.
        import g5_progress_model as M
        import json as _json
        def _read_abc_sel(variant, rom_path, manifest_path):
            man = _json.loads(Path(manifest_path).read_text(encoding="utf-8"))
            return M.read_ipl_sel_from_built_rom(Path(rom_path).read_bytes(), man, variant)
        sel_a = _read_abc_sel("A", rom_a, out_abc / "manifest-g5a-unified.json")
        sel_b = _read_abc_sel("B", exp_b, out_abc / "manifest-g5b-unified-experiment.json")
        sel_c = _read_abc_sel("C", exp_c, out_abc / "manifest-g5c-unified-experiment.json")
        abc_sels = [{"variant": "A", "lba": sel_a, "track": selected["track"]},
                    {"variant": "B", "lba": sel_b, "track": selected["track"]},
                    {"variant": "C", "lba": sel_c, "track": selected["track"]}]
        M.verify_matched_selection(d_manifest=manifest, abc_sels=abc_sels,
                                   unified_code=code,
                                   executed={"lba": selected["lba"], "track": selected["track"],
                                             "identity": selected["media_identity"]})
        # Keep the ROM-bound SELs for the post-run table (proves the same
        # bytes that ran are the ones checked pre-run).
        cls.abc_sels = abc_sels
        # On-disc payload in BOTH encodings equals the same code bytes.
        from cue_analysis import analyze, user_sector
        from make_cd_image import RAW_BYTES
        from build_cdload_exec import USER_OFFSET
        import geargrafx_ipl_loader as L
        if user_sector(cue, analyze(cue), SEL) != encode_sector(SEL, code):
            raise ValueError("BLOCKED: unified INDEX01 sector != encode_sector(SEL, code)")
        raw = (cue.parent / "oss-pce-cd-test.bin").read_bytes()
        if raw[(SEL + 2) * RAW_BYTES + USER_OFFSET:(SEL + 2) * RAW_BYTES + USER_OFFSET + 2048] != L.body_for(code, 1)[:2048]:
            raise ValueError("BLOCKED: unified IPL body != body_for(code)")
        # Probe (single cdread probe for all four, same budget).
        probe_dir = cls.work / "probe-unified"
        probe_dir.mkdir(parents=True, exist_ok=True)
        probe = compile_probe(probe_dir, "geargrafx_cdread_probe.cpp",
                              "geargrafx-matched-unified")
        # Labels: D uses trace-labels (clean halt via RETVEC); A/B/C use ROM
        # stub labels + payload_halt (reached after $03 returns on A/B/C,
        # where no RETVEC exists) as cd_halt_ok.
        d_labels = out_d / "trace-labels.txt"
        pay_halt = pay_syms["payload_halt"]
        cls.pay_halt = pay_halt
        cls.cases = {}
        roms = {"A": rom_a, "B": exp_b, "C": exp_c, "D": exp_path}
        # Resolve full halt labels from the link label files (the builder
        # return tuple carries only REQUIRED symbols; api_unimplemented lives
        # in the .lbl link map and is re-parsed here, reusing parse_labels).
        lab_a = parse_ipl(out_abc / "ipl-loader-bios-g5a-unified.lbl",
                          ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        lab_b = parse_ipl(out_abc / "ipl-loader-bios-g5b-unified-base.lbl",
                          ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        lab_c = parse_ipl(out_abc / "ipl-loader-bios-g5c-unified-base.lbl",
                          ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"))
        label_map = {"A": lab_a, "B": lab_b, "C": lab_c}
        for variant in ("A", "B", "C"):
            rom = roms[variant]
            lab = label_map[variant]
            lp = cls.work / f"labels-{variant.lower()}.execute"
            lp.write_text(f"cd_halt_ok {pay_halt:04x}\n"
                          f"cd_halt_fail {lab['cd_halt_fail']:04x}\n"
                          f"cd_unexpected_interrupt {lab['cd_unexpected_interrupt']:04x}\n"
                          f"api_unimplemented {lab['api_unimplemented']:04x}\n",
                          encoding="ascii")
            records = execute(probe, rom, cue, lp, STEP_BUDGET)
            cls.cases[variant] = (records, lab)
        records_d = execute(probe, exp_path, cue, d_labels, STEP_BUDGET)
        cls.cases["D"] = (records_d, manifest)
        cls.probe = probe
        cls.cue = cue
        cls.selected = selected
        cls.code = code
        cls.manifest_d = manifest
        cls.exp_d = exp
        cls.evidence = {
            "scope": ("matched-selection A/B/C/D on one synthetic medium "
                      "(SEL=0x109 track=1, unified $02->$33->$03 payload); NOT an ABI claim"),
            "commercial": cls._commercial_status(),
        }

    @classmethod
    def _commercial_status(cls, opt_in: bool = False):
        # LOW-1 opt-in boundary: without an explicit opt-in this
        # synthetic-only test never touches ./rom (no resolve_rom_dir,
        # no detect_cue_files, no existence check or listing). Callers pass
        # opt_in=True explicitly to use the existing safe detector
        # (tools/commercial_media reuse); this file never opts in, so evidence
        # is always NOT_RUN without private-dir access. No new env vars.
        # The reason states non-request (never claims a CUE absence we did
        # not measure).
        if opt_in is not True:
            return {"status": "NOT_RUN",
                    "reason": "Commercial media not requested; synthetic-only test"}
        try:
            import commercial_media as CM
        except ImportError as e:
            return {"status": "BLOCKED", "reason": f"BLOCKED: commercial detector unavailable ({e})"}
        try:
            rom_dir = CM.resolve_rom_dir(ROOT)
        except ValueError as e:
            return {"status": "BLOCKED", "reason": str(e)[:200]}
        try:
            cues = CM.detect_cue_files(rom_dir)
        except ValueError as e:
            msg = str(e)
            if msg.startswith("NOT_RUN"):
                return {"status": "NOT_RUN",
                        "reason": "./rom carries no CUE; synthetic media only"}
            return {"status": "BLOCKED", "reason": msg[:200]}
        if not cues:
            return {"status": "NOT_RUN",
                    "reason": "./rom carries no CUE; synthetic media only"}
        return {"status": "BLOCKED",
                "reason": ("commercial medium present but the matched-selection image has no "
                           "commercial boot path; synthetic-only runs"),
                "cue_count": len(cues)}

    def test_selection_is_matched(self):
        import g5_progress_model as M
        # ROM-bound SELs stored pre-run (same bytes that ran), not constants.
        abc_sels = self.abc_sels
        M.verify_matched_selection(d_manifest=self.manifest_d, abc_sels=abc_sels,
                                   unified_code=self.code,
                                   executed={"lba": self.selected["lba"],
                                             "track": self.selected["track"],
                                             "identity": self.selected["media_identity"]})
        # Payload on disc in both encodings equals the same code.
        from cue_analysis import analyze, user_sector
        from build_cdload_exec import encode_sector, USER_OFFSET
        from make_cd_image import RAW_BYTES
        import geargrafx_ipl_loader as L
        self.assertEqual(user_sector(self.cue, analyze(self.cue), SEL),
                         encode_sector(SEL, self.code))
        raw = (self.cue.parent / "oss-pce-cd-test.bin").read_bytes()
        self.assertEqual(raw[(SEL + 2) * RAW_BYTES + USER_OFFSET:(SEL + 2) * RAW_BYTES + USER_OFFSET + 2048],
                         L.body_for(self.code, 1)[:2048])

    def test_ipl_phase_matches_rom_sel(self):
        """MEDIUM-1: measured IPL PHASE proves the ROM-bound SEL at runtime.

        Manifest SEL alone (even hash-bound) cannot prove which SEL the ROM
        actually used -- a manifest-only SEL edit keeps rom_sha256 valid.
        The public IPL loader contract reads INFO at SEL+1 then BODY at
        SEL+IPLBLK (IPLBLK=2 on the unified disc); A/B/C halt at stubs only
        after a successful IPL boot, so their DATA_IN PHASE must contain
        both LBAs. Expected LBAs derive from the ROM-bound SEL (helper,
        never test constants); measured PHASE is the runtime proof.
        Missing PHASE or either LBA -> BLOCKED (never a silent pass, never
        reconstructed from PHASE alone). Service READs (D link at SEL+3)
        are excluded: only A/B/C IPL variants are checked here.
        """
        import g5_progress_model as M
        sel_by_variant = {entry["variant"]: entry["lba"] for entry in self.abc_sels}
        for variant in ("A", "B", "C"):
            records, _ = self.cases[variant]
            with self.subTest(variant=variant):
                for run in records["RUN"]:
                    with self.subTest(cycle=run["cycle"]):
                        phases = [(r["load_sector"], r["load_count"]) for r in records["PHASE"]
                                  if r["cycle"] == run["cycle"] and r.get("scsi_phase") == 4]
                        M.verify_ipl_phase_matches_sel(phases, sel_by_variant[variant], 2)

    def test_sp_mpr_preserved(self):
        """LOW: D SP/MPR preservation from RUN + payload records (cold/warm).

        Expected values derive from pre-execution state, never groundless
        constants: SP $FF is the payload's own TXS setup (`ldx #$FF; txs`,
        same discipline as #788 chain); MPR1 $F8 is the bootloader pre-state
        (`lda #$F8; tam #$02`, work RAM $2000-$3FFF, preserved by the $03/$33
        contracts which perform no TAM). Return positions must be
        $02->$33->$03. MPR0/other MPRs have no payload/RUN record field and
        stay UNKNOWN (never claimed from post-hoc equality alone).
        """
        records, _ = self.cases["D"]
        for run in records["RUN"]:
            with self.subTest(cycle=run["cycle"]):
                buf = bytes.fromhex(run["buffer_hex"])
                rec = unified_record(buf)
                # $03 return SP vs pre-state TXS $FF.
                self.assertEqual(rec["sp3"], 0xFF)
                # Final halt SP vs pre-state TXS $FF (payload MARK + RUN).
                self.assertEqual(run["sp"], 0xFF)
                self.assertEqual(buf[0x3F05 - 0x2800], 0xFF)
                # MPR1 vs pre-state bootloader $F8 (payload MARK record).
                self.assertEqual(buf[0x3F04 - 0x2800], 0xF8)
                # RUN["mpr"] is the probe's MPR0..MPR7 array at halt
                # (geargrafx_cdread_probe.cpp regs: GetMpr(0..7)); index 1
                # is MPR1. Payload MARK and RUN are independent post-state
                # evidences; both must equal the documented pre-state.
                run_mpr = run.get("mpr")
                self.assertIsInstance(run_mpr, list)
                self.assertEqual(len(run_mpr), 8)
                for v in run_mpr:
                    self.assertIsInstance(v, int)
                self.assertEqual(run_mpr[1], 0xF8)
                self.assertEqual(run_mpr[1], buf[0x3F04 - 0x2800])
                # Return positions observed in order.
                self.assertEqual((rec["order1"], rec["order33"], rec["order3"]),
                                 (0x02, 0x33, 0x03))
                # MPR0/others: no pre/post record pair -> UNKNOWN, never
                # claimed (RUN array exists but preservation needs an
                # execution-before comparison, not post-hoc equality alone).
                self.assertNotIn("mpr0", rec)

    def test_variants_reach_expected_apis(self):
        # A: since PR #1340 linked the real DEV $02 override, the base
        # loader no longer halts at the $02 stub: $02 returns (error path),
        # $33 is a linked override that returns, and $03 is an implemented
        # DEV slot returning error 9 for this payload's out-of-contract
        # arguments, so A completes like B/C. B: $02 fake returns. C:
        # $02+$33 fake, same $03 result. D: 3 real + clean halt via RETVEC.
        expected = {"A": ("cd_halt_ok", None), "B": ("cd_halt_ok", None),
                    "C": ("cd_halt_ok", None), "D": ("cd_halt_ok", None)}
        for variant, (reason, x) in expected.items():
            records, _ = self.cases[variant]
            with self.subTest(variant=variant):
                self.assertEqual([r["cycle"] for r in records["RUN"]], ["cold", "warm"])
                for run in records["RUN"]:
                    self.assertEqual(run["reason"], reason)
                    self.assertTrue(run["halt_confirmed"])
                    if x is not None:
                        self.assertEqual(run["x"], x)

    def test_bc_03_fails_closed_without_bus_access(self):
        """B/C now execute the implemented $03 and must return cleanly.

        The unified payload calls $03 with the mode-0 argument block left from
        the $02 call (_dh=0, _ax=1, _bx=$8000). The DEV contract rejects that
        destination (outside $2200-$3FFF) with error 9 BEFORE any CD bus
        access. The payload stores $03's A at $3120, then writes its end
        marker ($AA at $3100, $A5/$5A at $3F00) and halts at payload_halt.
        SP $FF at the halt is the payload's own TXS value: it proves every
        call, including $03, balanced the stack. MPR1 $F8 proves $03 did not
        remap work RAM. No DATA_IN phase at the $03 LBA (SEL) proves the
        fail-closed path performed no read.
        """
        for variant in ("B", "C"):
            records, _ = self.cases[variant]
            with self.subTest(variant=variant):
                for run in records["RUN"]:
                    self.assertEqual(run["reason"], "cd_halt_ok")
                    self.assertTrue(run["halt_confirmed"])
                    self.assertEqual(run["pc"], self.pay_halt)
                    self.assertEqual(run["sp"], 0xFF)
                    self.assertEqual(run["mpr"][1], 0xF8)
                    buf = bytes.fromhex(run["buffer_hex"])
                    self.assertEqual(buf[0x3100 - 0x2800], 0xAA)      # end marker
                    self.assertEqual(buf[0x3120 - 0x2800], 9)         # $03 result
                    self.assertEqual(buf[0x3F00 - 0x2800:0x3F02 - 0x2800], b"\xA5\x5A")
                    phases = [r["load_sector"] for r in records["PHASE"]
                              if r["cycle"] == run["cycle"] and r.get("scsi_phase") == 4]
                    self.assertNotIn(SEL, phases)

    def test_d_transfers_2048b(self):
        from make_cd_image import sector_payload
        from build_cdload_exec import encode_sector
        records, _ = self.cases["D"]
        expected = sector_payload(SEL + 3)
        boot = encode_sector(SEL, self.code)
        self.assertNotEqual(boot, expected)
        for run in records["RUN"]:
            with self.subTest(cycle=run["cycle"]):
                buf = bytes.fromhex(run["buffer_hex"])
                rec = unified_record(buf)
                self.assertEqual(rec["magic"], 0xAA)
                self.assertEqual(rec["order1"], 0x02)
                self.assertEqual(rec["order33"], 0x33)
                self.assertEqual(rec["shadow"], [0x42 & 0x3F, 0xA5])
                self.assertEqual(rec["order3"], 0x03)
                self.assertEqual(rec["state"], [0, 1, 9, 1, 0, 0, 0, 0])
                self.assertEqual(rec["link_res"], [0, 8, 0, 8, 0, 0, 0, 0, 1, 12])
                self.assertEqual(rec["head"], expected[:8])
                self.assertNotEqual(rec["head"], boot[:8])
                self.assertEqual(buf[:2048], expected)
        for cycle in ("cold", "warm"):
            phases = sorted((r["load_sector"], r["load_count"]) for r in records["PHASE"]
                            if r["cycle"] == cycle and r["scsi_phase"] == 4)
            self.assertEqual(phases, [(SEL, 1), (SEL + 3, 1)])

    def test_mutant_rts_proves_transfer(self):
        from geargrafx_cdread import execute
        from build_cdload_exec import encode_sector
        from make_cd_image import sector_payload
        _, manifest = self.cases["D"]
        link_off = manifest["labels"]["cd_read_link_entry"] - 0xE000
        mutant = bytearray(self.exp_d)
        self.assertEqual(bytes(mutant[link_off:link_off + 2]), bytes((0x08, 0x48)))
        mutant[link_off] = 0x60
        mutant_path = self.work / "mutant-unified-link-rts.pce"
        mutant_path.write_bytes(bytes(mutant))
        records = execute(self.probe, mutant_path, self.cue,
                          self.work / "exp-unified" / "trace-labels.txt", STEP_BUDGET)
        for run in records["RUN"]:
            with self.subTest(cycle=run["cycle"]):
                self.assertEqual(run["reason"], "cd_halt_ok")
                buf = bytes.fromhex(run["buffer_hex"])
                self.assertEqual(buf[:2048], encode_sector(SEL, self.code))
        for cycle in ("cold", "warm"):
            phases = [(r["load_sector"], r["load_count"]) for r in records["PHASE"]
                      if r["cycle"] == cycle and r["scsi_phase"] == 4]
            self.assertEqual(phases, [(SEL, 1)])
        expected = sector_payload(SEL + 3)
        boot = encode_sector(SEL, self.code)
        with self.assertRaises(AssertionError):
            for run in records["RUN"]:
                buf = bytes.fromhex(run["buffer_hex"])
                rec = unified_record(buf)
                self.assertEqual(buf[:2048], expected)
                self.assertEqual(rec["head"], expected[:8])

    def test_mutant_rts_proves_dspoff(self):
        """EX_DSPOFF RTS-mutant control: a bare RTS is not real processing.

        Neutralizing the $33 body to an immediate RTS simulates 'dspoff never
        processes': the run still halts clean and proceeds past $33 to $03
        and the halt (so the RED below is the missing shadow update, never a
        crash/timeout artifact). Real processing masks seeded $2502 $42 to
        $02 and keeps $2503 $A5; the mutant leaves $2502 at $42. The shadow
        assertion must RED on the mutant while the real ROM is GREEN
        cold/warm (asserted in test_d_transfers_2048b).
        """
        from geargrafx_cdread import execute
        _, manifest = self.cases["D"]
        body = manifest["labels"]["experimental_slot_33"]
        off = body - 0xE000
        mutant = bytearray(self.exp_d)
        self.assertEqual(bytes(mutant[off:off + 2]), bytes((0x08, 0x48)))
        mutant[off] = 0x60
        mutant_path = self.work / "mutant-unified-dspoff-rts.pce"
        mutant_path.write_bytes(bytes(mutant))
        records = execute(self.probe, mutant_path, self.cue,
                          self.work / "exp-unified" / "trace-labels.txt", STEP_BUDGET)
        # 1+2. Clean halt and return past $33 to $03 and the halt (no
        # exception/timeout artifact): the run proves the RED below comes
        # from the missing shadow update, not from a crash.
        for run in records["RUN"]:
            with self.subTest(cycle=run["cycle"]):
                self.assertEqual(run["reason"], "cd_halt_ok")
                self.assertTrue(run["halt_confirmed"])
                self.assertEqual(run["sp"], 0xFF)
                buf = bytes.fromhex(run["buffer_hex"])
                rec = unified_record(buf)
                self.assertEqual(rec["order33"], 0x33)
                self.assertEqual(rec["order3"], 0x03)
                # 3. $2502 stays unprocessed $42 (vs $02 when real).
                self.assertEqual(rec["shadow"], [0x42, 0xA5])
        # 5. The real-processing shadow assertion REDs on the mutant.
        with self.assertRaises(AssertionError):
            for run in records["RUN"]:
                rec = unified_record(bytes.fromhex(run["buffer_hex"]))
                # 4. Real processing would be $02 here, not $42.
                self.assertEqual(rec["shadow"], [0x42 & 0x3F, 0xA5])

    def test_next_stopper(self):
        # Comparison table inputs: last return position, stop cause, next API.
        stops = {}
        for variant in ("A", "B", "C", "D"):
            records, _ = self.cases[variant]
            with self.subTest(variant=variant):
                self.assertEqual([r["cycle"] for r in records["RUN"]], ["cold", "warm"])
                recs = [unified_record(bytes.fromhex(r["buffer_hex"])) if variant == "D"
                        else None for r in records["RUN"]]
                expected_stop = ("cd_halt_ok" if variant in ("A", "B", "C") else "api_unimplemented")
                for run in records["RUN"]:
                    if variant == "D":
                        self.assertEqual(run["pc"], self.manifest_d["trace_symbols"]["cd_halt_ok"])
                    else:
                        self.assertEqual(run["reason"], expected_stop)
                stops[variant] = [r["reason"] for r in records["RUN"]]
        self.assertEqual(stops["A"], ["cd_halt_ok", "cd_halt_ok"])
        self.assertEqual(stops["B"], ["cd_halt_ok", "cd_halt_ok"])
        self.assertEqual(stops["C"], ["cd_halt_ok", "cd_halt_ok"])
        self.assertEqual(stops["D"], ["cd_halt_ok", "cd_halt_ok"])
        # Cold/warm identical for all (same inputs, same budget).
        for variant in ("A", "B", "C", "D"):
            records, _ = self.cases[variant]
            bufs = [r["buffer_hex"] for r in records["RUN"]]
            # cold==warm per variant (buffers may differ between variants).
            self.assertEqual(bufs[0], bufs[1])

    def test_commercial_is_not_run(self):
        status = self.evidence["commercial"]["status"]
        self.assertIn(status, ("NOT_RUN", "BLOCKED"))
        blob = __import__("json").dumps(self.evidence["commercial"])
        self.assertNotIn(".cue", blob)
        self.assertNotIn(".CUE", blob)
        self.assertNotRegex(blob, r"[0-9a-f]{64}")
        self.assertNotRegex(blob, r"[A-Za-z]:\\|/home/|/Users/")
        if status == "NOT_RUN":
            self.assertEqual(self.evidence["commercial"]["reason"],
                             "Commercial media not requested; synthetic-only test")


if __name__ == "__main__":
    unittest.main()
