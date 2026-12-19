"""Issue #1279: normal DEV boot connects the TOC-selected data track to the PUBLIC IPL loader.

Real pinned Geargrafx, synthetic media only. NOT a System Card BIOS, NOT a
BIOS ABI, NOT release eligible.

Guest path, all HuC6280 code in the ROM, no host injection:
  reset -> logo_display_call -> boot_cd_continue -> cd_media_state (READ(6) LBA 0)
        -> $02 (no synthetic LBA 0 magic) -> cd_toc_select (READ TOC, first DATA track)
        -> isel = INDEX 01 -> PUBLIC IPL loader
        -> READ(6) INDEX 01 + 1 (information sector) -> validate_info
        -> READ(6) INDEX 01 + IPLBLK (body) -> copy to IPLSTA, MPR2..6, jmp IPLJMP
        -> synthetic IPL payload.

Every negative case must be refused by the IPL loader (ipl_halt_fail) before
control transfer, with its own result-block code.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))

import geargrafx_1274_boot_transition as t  # noqa: E402
from geargrafx_ipl_loader import info_sector  # noqa: E402

INDEX01 = 16
DISC_FRAMES = 300
IPLBLK = 2
N = 1
STA = 0x3000
ENTRY = 0x3000
MPRS = [0, 1, 2, 3, 4]
MAP_ADD = 0x80

# lda #$C7; sta $2FFE; then record MPR2..6 (TMA) at $2FF0..$2FF4; bra *
PAYLOAD = bytes([
    0xA9, 0xC7, 0x8D, 0xFE, 0x2F,
    0x43, 0x04, 0x8D, 0xF0, 0x2F,
    0x43, 0x08, 0x8D, 0xF1, 0x2F,
    0x43, 0x10, 0x8D, 0xF2, 0x2F,
    0x43, 0x20, 0x8D, 0xF3, 0x2F,
    0x43, 0x40, 0x8D, 0xF4, 0x2F,
    0x80, 0xFE,
])
PAYLOAD_HALT = STA + len(PAYLOAD) - 2
MARKER = 0xC7

NEEDED = ("logo_display_call", "boot_cd_continue", "cd_media_state", "ms_done",
          "cd_toc_select", "dev_media_halt", "TOC_RES", "ipl_runtime_entry",
          "validate_info", "launch", "ipl_halt_fail",
          # the probe requires its default halt labels in every label file
          "cd_halt_ok", "cd_halt_fail", "cd_unexpected_interrupt")


def build_ipl_disc(directory, index01, *, n=N, iplblk=IPLBLK, sta=STA, entry=ENTRY, mprs=MPRS,
                   payload=PAYLOAD, info_edit=None, write_info=True,
                   truncate_after_index01=False):
    """Data track at INDEX 01; information sector at INDEX 01 + 1; body at INDEX 01 + iplblk."""
    directory = Path(directory)
    cue = t.build_toc_disc(directory, index01, PAYLOAD, audio_frames=16, payload=False)
    info = bytes(info_sector(iplblk, n, sta, entry, list(mprs), 0, 0))
    if info_edit is not None:
        edited = bytearray(info)
        info_edit(edited)
        info = bytes(edited)
    body = bytes(payload).ljust(n * 2048, b"\x00")
    raw = bytearray((directory / "toc-media.bin").read_bytes())
    if write_info:
        at = (index01 + 1) * t.RAW_BYTES + 16
        if at + 2048 <= len(raw):
            raw[at:at + 2048] = info
    # One 2048-byte user area per RAW frame: never write across sector headers/ECC.
    body = (bytes(payload) + bytes((n or 0) * 2048))[:(n or 0) * 2048]
    for i in range(n or 0):
        at = (index01 + iplblk + i) * t.RAW_BYTES + 16
        if at + 2048 > len(raw):
            break            # deliberately beyond the synthetic disc: READ(6) must fail
        raw[at:at + 2048] = body[i * 2048:(i + 1) * 2048]
    if truncate_after_index01:
        # INDEX 01 is the last frame: the information sector (INDEX 01+1) is
        # physically outside the disc. RAW frame boundary preserved.
        del raw[(index01 + 1) * t.RAW_BYTES:]
    (directory / "toc-media.bin").write_bytes(raw)
    return cue


def ipl_block(run):
    buffer = bytes.fromhex(run["buffer_hex"])
    at = 0x2F00 - t.BUFFER_BASE
    return {"code": buffer[at], "stage": buffer[at + 1], "copied": buffer[at + 2],
            "nsec": buffer[at + 3], "dst": buffer[at + 4] | buffer[at + 5] << 8,
            "entry": buffer[at + 12] | buffer[at + 13] << 8}


def judge_positive(records, symbols):
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "ipl_payload_halt" or run["pc"] != symbols["ipl_payload_halt"]:
            raise ValueError(f"{cycle}: stopped with {run['reason']} at {run['pc']:#x}, "
                             f"not the IPL payload halt {symbols['ipl_payload_halt']:#x}")
        t.check_halt_confirmation(run)
        block = ipl_block(run)
        if (block["code"], block["stage"], block["copied"], block["nsec"],
                block["dst"], block["entry"]) != (0, 8, N, N, STA, ENTRY):
            raise ValueError(f"{cycle}: IPL result block is not a clean launch: {block}")
        buffer = bytes.fromhex(run["buffer_hex"])
        if buffer[0x2FFE - t.BUFFER_BASE] != MARKER:
            raise ValueError(f"{cycle}: payload marker missing")
        got = list(buffer[0x2FF0 - t.BUFFER_BASE:0x2FF5 - t.BUFFER_BASE])
        want = [(raw + MAP_ADD) & 0xFF for raw in MPRS]
        if got != want:
            raise ValueError(f"{cycle}: MPR2..6 {got} != {want}")
        if buffer[STA - t.BUFFER_BASE:STA - t.BUFFER_BASE + len(PAYLOAD)] != PAYLOAD:
            raise ValueError(f"{cycle}: payload in RAM differs from the disc bytes")
        rows = [r for r in records["PHASE"] if r["cycle"] == cycle
                and r["scsi_phase"] == t.PHASE_DATA_IN and r["load_count"] > 0]
        reads = [(r["load_sector"], r["load_count"]) for r in rows]
        want_reads = [(0, 1), (INDEX01 + 1, 1), (INDEX01 + IPLBLK, 1), (INDEX01 + IPLBLK, 1)]
        if reads != want_reads:
            raise ValueError(f"{cycle}: READ(6) requests {reads}, expected {want_reads}")


def reads(records, cycle):
    return [(r["load_sector"], r["load_count"]) for r in records["PHASE"]
            if r["cycle"] == cycle and r["scsi_phase"] == t.PHASE_DATA_IN and r["load_count"] > 0]


def ipl_cdb(run):
    """The six-byte READ(6) CDB recorded by the loader at RB+16..21."""
    buffer = bytes.fromhex(run["buffer_hex"])
    at = 0x2F00 - t.BUFFER_BASE + 16
    return buffer[at:at + 6]


def judge_refused(records, symbols, code, *, expected_reads=None, copied=None, stage=None):
    """The IPL loader refused: halt at ipl_halt_fail, no launch, no payload."""
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "ipl_halt_fail" or run["pc"] != symbols["ipl_halt_fail"]:
            raise ValueError(f"{cycle}: stopped with {run['reason']} at {run['pc']:#x}, "
                             f"not ipl_halt_fail ({code=})")
        t.check_halt_confirmation(run)
        block = ipl_block(run)
        # R_DST/R_ENTRY are not initialised before a validate failure; the
        # no-launch proof is the stage (8 is the only launch stage) plus the
        # absence of the payload halt above.
        if block["code"] != code or block["stage"] == 8:
            raise ValueError(f"{cycle}: IPL result {block}, expected code {code} and no launch")
        if copied is not None and block["copied"] != copied:
            raise ValueError(f"{cycle}: copied {block['copied']} != {copied}")
        if stage is not None and block["stage"] != stage:
            raise ValueError(f"{cycle}: stage {block['stage']} != {stage}")
        if expected_reads is not None and reads(records, cycle) != expected_reads:
            raise ValueError(f"{cycle}: READ(6) requests {reads(records, cycle)} != {expected_reads}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("debug", "release"), default="debug")
    args = parser.parse_args()
    dev = ROOT / "build" / args.mode / "bios-dev"
    rom_path = dev / "dev-only-not-compatible-syscard3.pce"
    if not rom_path.is_file():
        raise SystemExit("BLOCKED: run make dev-rom first")
    rom_bytes = rom_path.read_bytes()
    symbols = t.parse_needed_labels(dev / "dev.lbl", NEEDED)
    missing = [name for name in NEEDED if name not in symbols]
    if missing:
        raise ValueError(f"normal DEV boot is missing IPL labels: {missing}")
    out = ROOT / "build" / args.mode / "1279-ipl-connect"
    out.mkdir(parents=True, exist_ok=True)
    symbols["ipl_payload_halt"] = PAYLOAD_HALT
    labels = out / "trace-labels.txt"
    labels.write_text("".join(f"{name} {value:04x}\n" for name, value in symbols.items()),
                      encoding="ascii")
    probe = t.compile_probe(out, "geargrafx_cdread_probe.cpp", "geargrafx-1279-ipl-connect-probe")
    results = {}
    with tempfile.TemporaryDirectory(prefix="pce-1279-ipl-") as tmp:
        folder = Path(tmp)

        def run(name, options=(), labels_file=None, rom=None, **kwargs):
            disc = build_ipl_disc(folder / name, INDEX01, **kwargs)
            variant = folder / f"{name}.pce"
            variant.write_bytes(rom_bytes if rom is None else rom)
            return t.execute(probe, variant, disc, labels_file or labels, t.STEP_BUDGET,
                             options=options)

        records = run("positive")
        judge_positive(records, symbols)
        results["ipl_info_body_transfer"] = {
            "status": "PASS", "index01": INDEX01, "iplblk": IPLBLK, "n": N,
            "payload_sha256": hashlib.sha256(PAYLOAD).hexdigest()}

        judge_refused(run("bad-signature", info_edit=lambda s: s.__setitem__(32, s[32] ^ 0x01)), symbols, 20)
        results["bad_signature_refused"] = {"status": "PASS_EXPECTED_FAILURE", "code": 20}

        judge_refused(run("bad-count", n=0), symbols, 22)
        results["iplbln_zero_refused"] = {"status": "PASS_EXPECTED_FAILURE", "code": 22}

        judge_refused(run("bad-sta", sta=0x2000), symbols, 23)
        results["iplsta_out_of_range_refused"] = {"status": "PASS_EXPECTED_FAILURE", "code": 23}

        judge_refused(run("bad-entry", entry=0x4000), symbols, 24)
        results["ipljmp_out_of_range_refused"] = {"status": "PASS_EXPECTED_FAILURE", "code": 24}

        judge_refused(run("bad-mpr", mprs=[0, 1, 2, 3, 8]), symbols, 25)
        results["public_mpr_index_out_of_range_refused"] = {"status": "PASS_EXPECTED_FAILURE", "code": 25}

        body_lba = INDEX01 + IPLBLK
        judge_refused(run("body-beyond-disc", iplblk=DISC_FRAMES), symbols, 5, copied=0,
                      expected_reads=[(0, 1), (INDEX01 + 1, 1)])  # body request is refused before DATA_IN
        results["body_beyond_disc_refused_before_copy"] = {"status": "PASS_EXPECTED_FAILURE", "code": 5}

        # Information sector absent: exactly the media probe and the INFO READ(6).
        info_lba = INDEX01 + 1
        judge_refused(run("info-missing", write_info=False), symbols, 20,
                      expected_reads=[(0, 1), (info_lba, 1)], copied=0)
        results["info_signature_invalid_no_body_read"] = {"status": "PASS_EXPECTED_FAILURE", "code": 20}

        # INDEX 01 exists but INDEX 01+1 is physically outside the disc: the
        # READ(6) for the information sector is issued and the drive answers
        # STATUS before any DATA_IN. The loader's existing contract maps that
        # to code 5 (premature status), stage 2, no copy. The CDB recorded at
        # RB+16 proves the requested LBA even though no DATA_IN happened.
        records = run("info-past-media-end", truncate_after_index01=True)
        judge_refused(records, symbols, 5, expected_reads=[(0, 1)], copied=0, stage=2)
        want_cdb = bytes([0x08, (info_lba >> 16) & 0x1F, (info_lba >> 8) & 0xFF,
                          info_lba & 0xFF, 0x01, 0x00])
        for run_rec in records["RUN"]:
            if ipl_cdb(run_rec) != want_cdb:
                raise ValueError(f"{run_rec['cycle']}: INFO CDB {ipl_cdb(run_rec).hex()} != {want_cdb.hex()}")
        results["info_past_media_end_refused"] = {"status": "PASS_EXPECTED_FAILURE", "code": 5,
                                                  "stage": 2, "copied": 0,
                                                  "cdb_lba": "INDEX 01 + 1"}

        # INFO READ(6) aborted mid-transfer: no BODY read follows.
        judge_refused(run("info-read-abort", options=("eject-after-data=3048",)), symbols, 4,
                      expected_reads=[(0, 1), (info_lba, 1)], copied=0)
        results["info_read_aborted_refused"] = {"status": "PASS_EXPECTED_FAILURE", "code": 4}

        # BODY READ(6) aborted after one full copied sector (n=2): partial RAM is
        # allowed, but no launch and no payload execution.
        judge_refused(run("body-read-abort", n=2, options=("eject-after-data=8292",)), symbols, 4,
                      expected_reads=[(0, 1), (info_lba, 1), (body_lba + 1, 1),
                                      (body_lba, 1), (body_lba + 1, 1)], copied=1)
        results["body_read_aborted_no_launch"] = {"status": "PASS_EXPECTED_FAILURE",
                                                  "code": 4, "copied": 1}

        # R1 (#844 CR shadow): the last body sector stages $A5 at $2503.
        # With the Owner-approved invalidation the CR-family gate must reject
        # the stale shadow instead of writing it to VDC CR.
        from test_844_c4_marker_invalidation import build_c2_payload, c2rpt
        pay_code, pay_halt = build_c2_payload(out, 0x3000, 0xA5, real_lo=0x00, real_hi=0x0B,
                                             call_entry=0xE099)
        from geargrafx_ipl_loader import body_for
        body = bytearray(body_for(pay_code, 2))
        body[0x0302:0x0305] = bytes((0xC0, 0xC1, 0xC2))
        body[2048 + 0x0302:2048 + 0x0305] = bytes((0xFF, 0xA5, 0xC6))
        cr_labels = out / "cr-labels.txt"
        cr_labels.write_text(f"cd_halt_ok {pay_halt:04x}\n"
                             f"cd_halt_fail {symbols['ipl_halt_fail']:04x}\n"
                             f"cd_unexpected_interrupt {symbols['ipl_halt_fail']:04x}\n",
                             encoding="ascii")
        records = run("cr-shadow", n=2, payload=bytes(body), labels_file=cr_labels)
        for run_rec in records["RUN"]:
            if run_rec["reason"] != "cd_halt_ok" or run_rec["pc"] != pay_halt:
                raise ValueError(f"{run_rec['cycle']}: CR payload did not reach its halt")
            rpt = c2rpt(bytes.fromhex(run_rec["buffer_hex"]))
            if rpt["done"] != 0xC2:
                raise ValueError(f"{run_rec['cycle']}: CR payload incomplete: {rpt}")
            if rpt["residue"] != (0xFF, 0x00, 0xC6):
                raise ValueError(f"{run_rec['cycle']}: marker not invalidated: {rpt['residue']}")
            if rpt["post_p"] & 1 != 1 or rpt["post_marker"] != 0 or rpt["post_shadow"] != 0xFF:
                raise ValueError(f"{run_rec['cycle']}: CR-family accepted a stale shadow: {rpt}")
            if rpt["post_cr_lo"] != rpt["pre_cr_lo"] or rpt["post_cr_hi"] != rpt["pre_cr_hi"]:
                raise ValueError(f"{run_rec['cycle']}: VDC CR changed on a rejected call: {rpt}")
        results["cr_shadow_marker_invalidated"] = {"status": "PASS",
                                                  "marker_after_loader": 0x00,
                                                  "cr_family_gate": "REJECT"}

    evidence = {
        "scope": "Issue #1279 normal DEV boot -> TOC INDEX 01 -> PUBLIC IPL loader; synthetic media",
        "mode": args.mode, "rom_sha256": hashlib.sha256(rom_bytes).hexdigest(),
        "geargrafx_revision": t.DEPENDENCIES["geargrafx"]["revision"],
        "tests": results,
        "not_tested": ["real hardware", "a second emulator", "commercial media", "reference BIOS"],
        "status": "PASS", "abi": "UNVERIFIED", "release_eligible": False, "dev_callable": False,
    }
    (out / "evidence.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    print(f"PASS Issue #1279 IPL connection via real Geargrafx: {len(results)} cases "
          f"(cold+warm); NOT compatible, NOT BIOS ABI, release_eligible=false")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(f"1279 IPL-connect integration FAIL/BLOCKED: {error}") from error
