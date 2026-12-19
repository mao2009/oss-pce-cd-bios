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
                   payload=PAYLOAD, info_edit=None):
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
    for frame, data in ((index01 + 1, info), (index01 + iplblk, body)):
        at = frame * t.RAW_BYTES + 16
        if at + 2048 > len(raw):
            continue         # deliberately beyond the synthetic disc: the guest READ(6) must fail
        raw[at:at + 2048] = data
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


def judge_refused(records, symbols, code):
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "ipl_halt_fail" or run["pc"] != symbols["ipl_halt_fail"]:
            raise ValueError(f"{cycle}: stopped with {run['reason']} at {run['pc']:#x}, "
                             f"not ipl_halt_fail ({code=})")
        t.check_halt_confirmation(run)
        block = ipl_block(run)
        if block["code"] != code or block["copied"] != 0:
            raise ValueError(f"{cycle}: IPL result {block}, expected code {code} with no copy")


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

        def run(name, **kwargs):
            disc = build_ipl_disc(folder / name, INDEX01, **kwargs)
            variant = folder / f"{name}.pce"
            variant.write_bytes(rom_bytes)
            return t.execute(probe, variant, disc, labels, t.STEP_BUDGET)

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

        judge_refused(run("body-beyond-disc", iplblk=DISC_FRAMES), symbols, 5)
        results["body_beyond_disc_refused_before_copy"] = {"status": "PASS_EXPECTED_FAILURE", "code": 5}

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
