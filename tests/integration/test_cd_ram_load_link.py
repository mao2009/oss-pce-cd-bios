"""Real-core tests for the EXPERIMENTAL CD_EXEC RAM-load linkage V1 (Issue #241).

Pinned Geargrafx + pinned cc65, synthetic disc only. Exercises
src/cd_ram_load_link.s (linked next to src/cd_read_link.s) from a custom payload:
one valid load into $3800 with byte-for-byte RAM compare, then invalid-destination,
invalid-length, no-media and CD_READ invalid-state calls. The negative calls request
different LBAs, so a wrongly issued transfer would change the $2800 staging buffer
and be rejected. The payload returns through the probe mailbox, proving no PC
transfer happened (Issue #243 is out of scope).

Genuine CD_EXEC ABI stays UNKNOWN/BLOCKED; release_eligible=False.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

MODE = "debug"
STEP_BUDGET = 12_000_000
BUFFER_BASE = 0x2800
RES_OFF = 0x3100 - BUFFER_BASE
DEST = 0x3800            # allowed destination used by the positive call
DEST_OFF = DEST - BUFFER_BASE
DEST_BYTES = 0x700       # $3800-$3EFF: excludes the $3F00 marker / $3F10 mailbox

PAYLOAD = r"""
.setcpu "huc6280"
.segment "PAYLOAD"
.export payload_entry, payload_done
.ifndef RAMLOADADDR
.error "RAMLOADADDR required"
.endif
.ifndef IDXHI
.error "IDXHI required"
.endif
.ifndef IDXMID
.error "IDXMID required"
.endif
.ifndef IDXLO
.error "IDXLO required"
.endif
RESBASE = $3100
MARK = $3F00
RETVEC = $3F10

.macro RECORD slot
    sta RESBASE+slot
    lda $2330
    sta RESBASE+slot+1
    lda $2331
    sta RESBASE+slot+2
    lda $2320
    sta RESBASE+slot+3
.endmacro

payload_entry:
    cld
    lda RETVEC
    sta RESBASE+20
    lda RETVEC+1
    sta RESBASE+21
    ; proto base = window = IDX, block 0, DATA state, media present.
    lda #IDXHI
    sta $2400
    sta $20F7
    lda #IDXMID
    sta $2401
    sta $20F6
    lda #IDXLO
    sta $2402
    sta $20F5
    lda #$01
    sta $2403
    lda #$00
    sta $2404
    sta $2405
    sta $2406
    sta $2407
    sta $20F2
    sta $20F3
    sta $20F4
    lda #$01
    sta $20FC
    lda #$00
    sta $20F8
    lda #$38
    sta $20F9
    lda #$00
    sta $20FA
    lda #$08
    sta $20FB
    ; 1: valid call, dest $3800.
    jsr RAMLOADADDR
    RECORD 1
    ; 2: invalid destination $2FFF, LBA+1 so a wrong read changes $2800.
    lda #$FF
    sta $20F8
    lda #$2F
    sta $20F9
    lda #$01
    sta $20F2
    jsr RAMLOADADDR
    RECORD 6
    ; 3: invalid length $07FF, LBA+2.
    lda #$00
    sta $20F8
    lda #$30
    sta $20F9
    lda #$FF
    sta $20FA
    lda #$07
    sta $20FB
    lda #$02
    sta $20F2
    jsr RAMLOADADDR
    RECORD 8
    ; 4: no media, LBA+3.
    lda #$00
    sta $20FC
    lda #$00
    sta $20FA
    lda #$08
    sta $20FB
    lda #$03
    sta $20F2
    jsr RAMLOADADDR
    RECORD 10
    ; 5: CD_READ invalid state (last != DATA), block 0.
    lda #$01
    sta $20FC
    lda #$30
    sta $2404
    lda #$00
    sta $20F2
    jsr RAMLOADADDR
    RECORD 12
    lda #$00
    sta $2404
    ; Restore the mailbox the positive copy overwrote, then the markers.
    lda RESBASE+20
    sta RETVEC
    lda RESBASE+21
    sta RETVEC+1
    lda #$AA
    sta RESBASE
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
    jmp (RETVEC)
"""


def build_payload(out_dir, ramload_addr, idx):
    from environment import executable
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = out_dir / "ramload-payload.s"
    src.write_text(PAYLOAD, encoding="ascii")
    cfg = out_dir / "ramload-payload.cfg"
    cfg.write_text("MEMORY { RAM: start = $3000, size = $0800, file = %O; }\n"
                   "SEGMENTS { PAYLOAD: load = RAM, type = ro, start = $3000; }\n",
                   encoding="ascii")
    defines = [f"-DRAMLOADADDR=${ramload_addr:04X}", f"-DIDXLO={idx & 0xFF}",
               f"-DIDXMID={(idx >> 8) & 0xFF}", f"-DIDXHI={(idx >> 16) & 0xFF}"]
    obj, bin_path, lbl = out_dir / "ramload-payload.o", out_dir / "ramload-payload.bin", out_dir / "ramload-payload.lbl"
    subprocess.run([executable("ca65"), str(src), *defines, "-o", str(obj), "-g"], check=True)
    subprocess.run([executable("ld65"), "-C", str(cfg), "-o", str(bin_path), "-Ln", str(lbl), str(obj)], check=True)
    code = bin_path.read_bytes()
    if not 1 <= len(code) <= 255:
        raise ValueError(f"payload {len(code)} bytes outside 1..255")
    import re
    found = {name: int(addr, 16) for addr, name in
             re.findall(r"^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z_0-9]*)$", lbl.read_text(), re.M)}
    if found.get("payload_entry") != 0x3000 or "payload_done" not in found:
        raise ValueError(f"payload labels wrong: {found}")
    return code, {"payload_entry": found["payload_entry"], "payload_done": found["payload_done"]}


class RamLoadRealCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not sys.platform.startswith("linux"):
            raise unittest.SkipTest("real-core needs Linux-pinned Geargrafx")
        try:
            from environment import executable
            executable("ca65")
        except Exception as error:
            raise unittest.SkipTest(f"cc65 unavailable: {error}")
        cls.tmp = tempfile.TemporaryDirectory(prefix="pce-cd-exec-ramload-")
        root = Path(cls.tmp.name)
        from geargrafx_api import compile_probe
        cls.probe = compile_probe(root / "probe", "geargrafx_cdread_probe.cpp", "geargrafx-cd-exec-ramload")
        from build_rom import verify_dev_rom
        cls.base = ROOT / "build" / MODE / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
        if not cls.base.exists():
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_rom.py"), "--mode", MODE], check=True)
        import cd_base_probe
        from build_cdload_exec import encode_sector
        from cd_read_link_image import build_link_image
        from experimental_track_selection import selection_from_cue, snapshot_media, verify_media_identity
        from geargrafx_cdread import execute
        from test_cd_read_link_v1 import patch_index01_sector

        case = root / "idx150"
        case.mkdir()
        cd_base_probe.build_fixture(case)
        cue = case / cd_base_probe.CUE_NAME
        idx = 150
        # Dummy payload first: the helper addresses are only known after a link.
        patch_index01_sector(cue, idx, bytes((0xEA,)))
        cue_m = snapshot_media(cue, root / "mounted0")
        out0 = case / "rom0"
        build_link_image(cls.base, out0, MODE, cue_m, bytes((0xEA,)),
                         {"payload_entry": 0x3000, "payload_done": 0x3001},
                         extra_sources=[ROOT / "src/cd_ram_load_link.s"],
                         extra_required=["cd_ram_load_entry"])
        symbols0 = json.loads((out0 / "manifest.json").read_text())["symbols"]
        ramload_addr = symbols0["cd_ram_load_entry"]
        # Real payload.
        cd_base_probe.build_fixture(case)
        cue = case / cd_base_probe.CUE_NAME
        code, pay_syms = build_payload(case / "pay", ramload_addr, idx)
        patch_index01_sector(cue, idx, code)
        cue = snapshot_media(cue, root / "mounted")
        selected = selection_from_cue(cue, cue)
        if selected["lba"] != idx:
            raise ValueError(f"selection mismatch: {selected}")
        out = case / "rom"
        build_link_image(cls.base, out, MODE, cue, code, pay_syms,
                         extra_sources=[ROOT / "src/cd_ram_load_link.s"],
                         extra_required=["cd_ram_load_entry"])
        manifest = json.loads((out / "manifest.json").read_text())
        if manifest["symbols"]["cd_ram_load_entry"] != ramload_addr:
            raise ValueError("RAM-load address moved between dummy and real build")
        verify_media_identity(selected["media_identity"], cue)
        verify_dev_rom(cls.base.read_bytes(), manifest=cls.base.parent / "manifest.json")
        cls.records = execute(cls.probe, out / "experimental-dev-only-not-compatible-syscard-sized.pce",
                              cue, out / "trace-labels.txt", STEP_BUDGET)
        cls.manifest, cls.selected, cls.code = manifest, selected, code

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def buffers(self):
        self.assertEqual([run["cycle"] for run in self.records["RUN"]], ["cold", "warm"])
        for run in self.records["RUN"]:
            self.assertEqual(run["reason"], "cd_halt_ok")
            self.assertEqual(run["pc"], self.manifest["trace_symbols"]["cd_halt_ok"])
            self.assertEqual(run["sp"], 0xFF)
            yield run["cycle"], bytes.fromhex(run["buffer_hex"])

    def test_positive_and_negative_calls(self):
        from build_cdload_exec import encode_sector
        from cdread_verify import check_halt_confirmation, result_block
        expected = encode_sector(self.selected["lba"], self.code)
        for cycle, buffer in self.buffers():
            run = next(r for r in self.records["RUN"] if r["cycle"] == cycle)
            check_halt_confirmation(run)
            block = result_block(run)
            self.assertEqual((block["code"], block["stage"]), (0, 16))
            # Byte-for-byte loaded contents at the requested destination.
            self.assertEqual(buffer[DEST_OFF:DEST_OFF + DEST_BYTES], expected[:DEST_BYTES], cycle)
            # The last successful staging buffer is still LBA 150: no negative call read.
            self.assertEqual(buffer[:2048], expected, cycle)
            res = buffer[RES_OFF:RES_OFF + 22]
            self.assertEqual(res[0], 0xAA, cycle)
            self.assertEqual((res[1], res[2], res[3], res[4]), (0, 0, 4, 0), cycle)   # valid: OK/stage4/link OK
            self.assertEqual((res[6], res[7]), (0x66, 0x66), cycle)                    # invalid destination
            self.assertEqual((res[8], res[9]), (0x67, 0x67), cycle)                    # invalid length
            self.assertEqual((res[10], res[11]), (0x65, 0x65), cycle)                  # no media
            self.assertEqual((res[12], res[13], res[14]), (0x60, 0x60, 0x60), cycle)   # link invalid state
            mark = buffer[0x3F00 - BUFFER_BASE:0x3F00 - BUFFER_BASE + 7]
            self.assertEqual((mark[0], mark[1], mark[4], mark[5], mark[6]), (0xA5, 0x5A, 0xF8, 0xFF, 0x3C), cycle)


if __name__ == "__main__":
    unittest.main()
