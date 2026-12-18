"""Issue #1274: normal DEV boot after the logo reaches the existing CD loader.

Real pinned Geargrafx, synthetic media only. NOT a System Card BIOS, NOT a
BIOS ABI, NOT release eligible.

Guest path, all HuC6280 code in the ROM, no host injection:
  reset -> logo_display_call -> boot_cd_continue -> cd_media_state (READ(6) LBA 0)
        -> $01 only -> cd_entry (READ(6) LBA 5 -> $2800 -> copy -> $3000 -> jmp)
        -> payload marker -> cd_halt_ok.
Any other media state parks at dev_media_halt before the payload READ(6).

The probe runs both a cold resets and a warm reset; both must follow the same path.
Every negative run must be rejected by the same success judge.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))
from build_cdload_exec import (ERROR_NAMES, EXEC_ADDRESS, SECTOR_BYTES, build_exec_disc,  # noqa: E402
                               encode_sector)
from build_cdread import with_request  # noqa: E402
from build_dev_boot_internal import parse_needed_labels  # noqa: E402
from cdread_verify import (PHASE_BUS_FREE, PHASE_COMMAND, PHASE_DATA_IN, PHASE_MESSAGE_IN,  # noqa: E402
                           PHASE_STATUS, check_halt_confirmation, result_block)
from environment import DEPENDENCIES, executable  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402
from geargrafx_cdread import execute  # noqa: E402
from make_cd_image import BIN_NAME, CUE_NAME, RAW_BYTES, audio_frame, raw_sector  # noqa: E402

STEP_BUDGET = 12_000_000
DEFAULT_LBA = 5
DISC_SECTORS = 16
BUFFER_BASE = 0x2800        # the probe dumps $2800-$3FFF (6144 bytes)
MARK_OFF = 0x3F00 - BUFFER_BASE
MS_RES = 0x3F40             # cd_media_state result block (src/boot_cd_continue.s)
MS_OFF = MS_RES - BUFFER_BASE
MS_STATE_OK, MS_UNRECOGNISED, MS_NO_DATA, MS_STAGE_DONE = 0x01, 0x02, 0x03, 6
TOC_RES = 0x3F60           # cd_toc_select result block (src/cd_toc_select.s)
TOC_OFF = TOC_RES - BUFFER_BASE
TOC_OK, TOC_NO_DATA_TRACK = 0x00, 0x9A
TOC_ORDER = ("logo_display_call", "boot_cd_continue", "cd_media_state", "ms_done", "cd_toc_select",
             "cd_entry_selected", "cd_buffer_ready", "cd_data_done", "payload_entry", "payload_done",
             "cd_payload_return", "cd_halt_ok")
ORDER = ("logo_display_call", "boot_cd_continue", "cd_media_state", "ms_done", "cd_entry",
         "cd_buffer_ready", "cd_data_done", "payload_entry", "payload_done",
         "cd_payload_return", "cd_halt_ok")
MARKER = (0xA5, 0x5A, 0xF8, 0xFF, 0x3C)  # payload writes MARK[0], [1], [4], [5], [6]
REQUIRED_ROM = ("logo_display_call", "boot_cd_continue", "cd_media_state", "ms_done", "cd_entry",
                "cd_buffer_ready", "cd_data_done", "cd_halt_ok", "cd_halt_fail",
                "cd_unexpected_interrupt", "cd_cdb", "cd_payload_return", "dev_media_halt",
                "cd_toc_select", "cd_entry_selected", "cd_set_read_lba", "TOC_RES")


def check_reads(records, cycle, lba):
    """The emulator's own SCSI trace: exactly two READ(6) transfers, LBA 0 then LBA `lba`."""
    rows = [row for row in records["PHASE"] if row["cycle"] == cycle]
    reads = [(row["load_sector"], row["load_count"]) for row in rows if row["scsi_phase"] == PHASE_DATA_IN]
    if reads != [(0, 1), (lba, 1)]:
        raise ValueError(f"{cycle}: READ(6) requests {reads}, expected {[(0, 1), (lba, 1)]}")
    bus = [row["scsi_phase"] for row in rows if row["scsi_phase"] != PHASE_BUS_FREE]
    want = [PHASE_COMMAND, PHASE_DATA_IN, PHASE_STATUS, PHASE_MESSAGE_IN] * 2
    if bus != want:
        raise ValueError(f"{cycle}: SCSI phases {bus} differ from two complete READ(6) transfers")


def judge_success(records, code, symbols, lba):
    """Raise ValueError unless cold AND warm ran logo -> media check -> loader -> payload -> success."""
    sector = encode_sector(lba, code)
    caps = records["CAP"]
    if len(caps) != 1 or not (caps[0].get("instruction_step") and caps[0].get("cdrom_hardware")
                             and caps[0].get("cdrom_media")):
        raise ValueError("instruction stepping or CD media capability missing")
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "cd_halt_ok" or run["pc"] != symbols["cd_halt_ok"]:
            raise ValueError(f"{cycle}: stopped with {run['reason']}, not at cd_halt_ok")
        check_halt_confirmation(run)
        if run["sp"] != 0xFF:
            raise ValueError(f"{cycle}: stack pointer {run['sp']:#x} at halt, expected 0xff")
        block = result_block(run)
        if (block["code"], block["stage"], block["bytes"], block["scsi_status"], block["scsi_message"]) \
                != (0, 16, SECTOR_BYTES, 0, 0):
            raise ValueError(f"{cycle}: cd_load_exec result block is not a clean success: {block}")
        buffer = bytes.fromhex(run["buffer_hex"])
        if len(buffer) != 6144:
            raise ValueError(f"{cycle}: RAM dump has {len(buffer)} bytes")
        ms = buffer[MS_OFF:MS_OFF + 7]
        if (ms[0], ms[1], ms[2] | ms[3] << 8, ms[4], ms[5]) != (MS_STATE_OK, MS_STAGE_DONE, SECTOR_BYTES, 0, 0):
            raise ValueError(f"{cycle}: media check result at {MS_RES:#x} is not MEDIA_SIGNATURE_OK: {ms.hex()}")
        for index, (got, want) in enumerate(zip(buffer[:SECTOR_BYTES], sector)):
            if got != want:
                raise ValueError(f"{cycle}: transferred sector differs at byte {index}")
        if buffer[EXEC_ADDRESS - BUFFER_BASE:EXEC_ADDRESS - BUFFER_BASE + len(code)] != code:
            raise ValueError(f"{cycle}: code in RAM at {EXEC_ADDRESS:#x} differs from the payload")
        mark = buffer[MARK_OFF:MARK_OFF + 7]
        if (mark[0], mark[1], mark[4], mark[5], mark[6]) != MARKER:
            raise ValueError(f"{cycle}: payload marker wrong: {mark.hex()}")
        hits = [h for h in records["HIT"] if h["cycle"] == cycle and h["name"] in ORDER]
        names = [h["name"] for h in hits]
        if names != list(ORDER):
            raise ValueError(f"{cycle}: label order {names} differs from {list(ORDER)}")
        steps = [h["step"] for h in hits]
        if steps != sorted(steps) or len(set(steps)) != len(steps):
            raise ValueError(f"{cycle}: label arrival steps not increasing")
        by_name = {h["name"]: h for h in hits}
        if bytes.fromhex(by_name["cd_buffer_ready"]["buffer_head_hex"]) != bytes([0x5A]) * 32:
            raise ValueError(f"{cycle}: destination was not the sentinel before the transfer")
        expected_pc = {"logo_display_call": symbols["logo_display_call"],
                       "boot_cd_continue": symbols["boot_cd_continue"],
                       "cd_media_state": symbols["cd_media_state"], "ms_done": symbols["ms_done"],
                       "cd_entry": symbols["cd_entry"],
                       "payload_entry": EXEC_ADDRESS, "payload_done": symbols["payload_done"],
                       "cd_payload_return": symbols["cd_payload_return"],
                       "cd_halt_ok": symbols["cd_halt_ok"]}
        for name, pc in expected_pc.items():
            if by_name[name]["pc"] != pc:
                raise ValueError(f"{cycle}: {name} reached at PC {by_name[name]['pc']:#x}, expected {pc:#x}")
        check_reads(records, cycle, lba)


def judge_failure(records, code, stage, transferred, after_payload=False):
    """Every run halted in cd_halt_fail with the given cd_load_exec error."""
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "cd_halt_fail":
            raise ValueError(f"{cycle}: expected cd_halt_fail, got {run['reason']}")
        check_halt_confirmation(run)
        block = result_block(run)
        got = (block["code"], block["stage"], block["bytes"])
        if got != (code, stage, transferred):
            raise ValueError(f"{cycle}: guest error {got} ({ERROR_NAMES.get(got[0], '?')}), "
                             f"expected {(code, stage, transferred)}")
        names = {h["name"] for h in records["HIT"] if h["cycle"] == cycle}
        if after_payload:
            if not {"payload_entry", "cd_payload_return"} <= names or "cd_halt_ok" in names:
                raise ValueError(f"{cycle}: expected payload run and return before the marker failure: {sorted(names)}")
        elif {"payload_entry", "payload_done", "cd_payload_return", "cd_halt_ok"} & names:
            raise ValueError(f"{cycle}: payload or return label reached after a failed check")


def judge_unrecognised(records, symbols, expected=MS_UNRECOGNISED):
    """Media check did not accept the disc: stop at dev_media_halt, no payload READ(6), no success."""
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "dev_media_halt" or run["pc"] != symbols["dev_media_halt"]:
            raise ValueError(f"{cycle}: stopped with {run['reason']} at PC {run['pc']:#x}, "
                             f"expected dev_media_halt at {symbols['dev_media_halt']:#x}")
        check_halt_confirmation(run)
        ms = bytes.fromhex(run["buffer_hex"])[MS_OFF:MS_OFF + 7]
        if ms[0] != expected:
            raise ValueError(f"{cycle}: media check state {ms[0]:#x}, expected {expected:#x}")
        names = {h["name"] for h in records["HIT"] if h["cycle"] == cycle}
        if {"cd_buffer_ready", "payload_entry", "cd_halt_ok"} & names:
            raise ValueError(f"{cycle}: payload-path label reached after an unrecognised disc: {sorted(names)}")
        rows = [row for row in records["PHASE"] if row["cycle"] == cycle and row["scsi_phase"] == PHASE_DATA_IN]
        if [(row["load_sector"], row["load_count"]) for row in rows] != [(0, 1)]:
            raise ValueError(f"{cycle}: READ(6) beyond the media check: {rows}")


def judge_no_media(records, symbols):
    """No disc: pinned Geargrafx answers GOOD without DATA_IN -> NO_DATA, then park."""
    caps = records["CAP"]
    if len(caps) != 1 or (caps[0].get("cdrom_hardware"), caps[0].get("cdrom_media"),
                          caps[0].get("disc_given")) != (True, False, False):
        raise ValueError(f"no-media capability record is not CD hardware without media: {caps}")
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "dev_media_halt" or run["pc"] != symbols["dev_media_halt"]:
            raise ValueError(f"{cycle}: stopped with {run['reason']} at PC {run['pc']:#x}, "
                             f"expected dev_media_halt at {symbols['dev_media_halt']:#x}")
        check_halt_confirmation(run)
        ms = bytes.fromhex(run["buffer_hex"])[MS_OFF:MS_OFF + 7]
        if (ms[0], ms[1], ms[2] | ms[3] << 8, ms[4], ms[5]) != (MS_NO_DATA, MS_STAGE_DONE, 0, 0, 0):
            raise ValueError(f"{cycle}: no-media result at {MS_RES:#x} is not NO_DATA: {ms.hex()}")
        names = [h["name"] for h in records["HIT"] if h["cycle"] == cycle
                 and h["name"] in ("logo_display_call", "boot_cd_continue", "cd_media_state", "ms_done",
                                   "dev_media_halt", "cd_entry", "cd_buffer_ready", "cd_data_done",
                                   "payload_entry", "payload_done", "cd_payload_return", "cd_halt_ok")]
        if names != ["logo_display_call", "boot_cd_continue", "cd_media_state", "ms_done", "dev_media_halt"]:
            raise ValueError(f"{cycle}: no-media label order is wrong: {names}")
        rows = [row for row in records["PHASE"] if row["cycle"] == cycle and row["scsi_phase"] == PHASE_DATA_IN]
        if rows:
            raise ValueError(f"{cycle}: no-media run entered DATA_IN: {rows}")


def _msf(frames):
    return "%02d:%02d:%02d" % (frames // 4500, frames // 75 % 60, frames % 75)


def _bcd(value):
    return ((value // 10) << 4) | (value % 10)


def build_toc_disc(directory, index01, code, audio_frames=16, pregap=0, payload_at=None, payload=True):
    """Synthetic single-FILE disc: AUDIO track 1, then MODE1/2352 track 2.

    INDEX 00 = audio_frames, INDEX 01 = index01 (= audio_frames + pregap).
    The PCEX payload (when `payload`) is written at `payload_at` (default INDEX 01).
    All other data sectors are the generator's deterministic pattern.
    """
    directory.mkdir(parents=True, exist_ok=True)
    first_data = index01 - pregap
    if first_data < 1:
        raise ValueError("audio track must have at least one frame")
    if payload_at is None:
        payload_at = index01
    last = index01 + 4
    data = bytearray(b"".join(audio_frame(i) for i in range(first_data)))
    data += b"".join(raw_sector(lba) for lba in range(first_data, last))
    if payload:
        at = payload_at * RAW_BYTES + 16   # file is contiguous from LBA 0
        data[at:at + SECTOR_BYTES] = encode_sector(payload_at, code)
    bin_name, cue_name = "toc-media.bin", "toc-media.cue"
    (directory / bin_name).write_bytes(bytes(data))
    cue = (f'FILE "{bin_name}" BINARY\n'
           f'  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n'
           f'  TRACK 02 MODE1/2352\n')
    if pregap:
        cue += f'    INDEX 00 {_msf(first_data)}\n'
    cue += f'    INDEX 01 {_msf(index01)}\n'
    (directory / cue_name).write_text(cue, encoding="ascii")
    return directory / cue_name


def build_audio_only_disc(directory, frames=16):
    directory.mkdir(parents=True, exist_ok=True)
    bin_name, cue_name = "audio-only.bin", "audio-only.cue"
    (directory / bin_name).write_bytes(b"".join(audio_frame(i) for i in range(frames)))
    (directory / cue_name).write_text(
        f'FILE "{bin_name}" BINARY\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n', encoding="ascii")
    return directory / cue_name


def toc_block(run):
    return bytes.fromhex(run["buffer_hex"])[TOC_OFF:TOC_OFF + 16]


def check_toc_reads(records, cycle, lba):
    """READ(6) requests only: READ TOC also uses DATA_IN but reports load_count 0."""
    rows = [row for row in records["PHASE"] if row["cycle"] == cycle]
    reads = [(row["load_sector"], row["load_count"]) for row in rows
             if row["scsi_phase"] == PHASE_DATA_IN and row["load_count"] > 0]
    if reads != [(0, 1), (lba, 1)]:
        raise ValueError(f"{cycle}: READ(6) requests {reads}, expected [(0, 1), ({lba}, 1)]")


def judge_toc_success(records, code, symbols, index01, count=2, track=2):
    """Data track found by READ TOC, INDEX 01 read, PCEX payload executed (cold AND warm)."""
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "cd_halt_ok" or run["pc"] != symbols["cd_halt_ok"]:
            raise ValueError(f"{cycle}: stopped with {run['reason']}, not at cd_halt_ok")
        check_halt_confirmation(run)
        block = result_block(run)
        if (block["code"], block["stage"], block["bytes"], block["scsi_status"], block["scsi_message"]) \
                != (0, 16, SECTOR_BYTES, 0, 0):
            raise ValueError(f"{cycle}: loader result block is not a clean success: {block}")
        toc = toc_block(run)
        lba = toc[4] | toc[5] << 8 | toc[6] << 16
        if (toc[0], toc[1], toc[2], toc[3], lba) != (TOC_OK, 7, _bcd(count), _bcd(track), index01):
            raise ValueError(f"{cycle}: TOC result {toc.hex()} is not track {track}/{count} DATA at LBA {index01}")
        if not toc[7] & 0x04:
            raise ValueError(f"{cycle}: selected TOC track is not DATA: type ${toc[7]:02X}")
        buffer = bytes.fromhex(run["buffer_hex"])
        if buffer[:SECTOR_BYTES] != encode_sector(index01, code):
            raise ValueError(f"{cycle}: staged sector is not the INDEX 01 payload")
        if buffer[EXEC_ADDRESS - BUFFER_BASE:EXEC_ADDRESS - BUFFER_BASE + len(code)] != code:
            raise ValueError(f"{cycle}: executed code differs from the payload")
        mark = buffer[MARK_OFF:MARK_OFF + 7]
        if (mark[0], mark[1], mark[4], mark[5], mark[6]) != MARKER:
            raise ValueError(f"{cycle}: payload marker wrong: {mark.hex()}")
        names = [h["name"] for h in records["HIT"] if h["cycle"] == cycle and h["name"] in TOC_ORDER]
        if names != list(TOC_ORDER):
            raise ValueError(f"{cycle}: label order {names} differs from {list(TOC_ORDER)}")
        check_toc_reads(records, cycle, index01)


def judge_toc_reject(records, symbols, index01):
    """Data track selected, but INDEX 01 is not a PCEX payload: the loader refuses before EXEC."""
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "cd_halt_fail":
            raise ValueError(f"{cycle}: expected cd_halt_fail, got {run['reason']}")
        check_halt_confirmation(run)
        block = result_block(run)
        if (block["code"], block["stage"], block["bytes"]) != (20, 11, SECTOR_BYTES):
            raise ValueError(f"{cycle}: guest error {(block['code'], block['stage'], block['bytes'])}, "
                             f"expected bad payload magic (20) at stage 11 with a full sector")
        toc = toc_block(run)
        lba = toc[4] | toc[5] << 8 | toc[6] << 16
        if toc[0] != TOC_OK or lba != index01:
            raise ValueError(f"{cycle}: TOC did not select INDEX 01 {index01}: {toc.hex()}")
        names = {h["name"] for h in records["HIT"] if h["cycle"] == cycle}
        if {"payload_entry", "payload_done", "cd_halt_ok"} & names:
            raise ValueError(f"{cycle}: payload ran after a rejected header: {sorted(names)}")


def judge_toc_no_data(records, symbols):
    """A data track exists but no DATA track is reported: park before any loader READ(6)."""
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "dev_media_halt" or run["pc"] != symbols["dev_media_halt"]:
            raise ValueError(f"{cycle}: stopped with {run['reason']}, not at dev_media_halt")
        check_halt_confirmation(run)
        toc = toc_block(run)
        if toc[0] != TOC_NO_DATA_TRACK:
            raise ValueError(f"{cycle}: TOC state ${toc[0]:02X}, expected no DATA track ${TOC_NO_DATA_TRACK:02X}")
        names = {h["name"] for h in records["HIT"] if h["cycle"] == cycle}
        if {"cd_entry_selected", "cd_buffer_ready", "payload_entry", "cd_halt_ok"} & names:
            raise ValueError(f"{cycle}: loader reached without a DATA track: {sorted(names)}")
        rows = [row for row in records["PHASE"] if row["cycle"] == cycle
                and row["scsi_phase"] == PHASE_DATA_IN and row["load_count"] > 0]
        if [(row["load_sector"], row["load_count"]) for row in rows] != [(0, 1)]:
            raise ValueError(f"{cycle}: READ(6) beyond the LBA 0 media probe: {rows}")


def build_payload(output):
    """Assemble the existing payload at EXEC_ADDRESS; return (code, symbols)."""
    ca65, ld65 = executable("ca65"), executable("ld65")
    obj, binary, labels = output / "payload.o", output / "payload.bin", output / "payload.lbl"
    subprocess.run([ca65, str(ROOT / "src/cd_load_exec_payload.s"), "-o", str(obj), "-g"], check=True)
    subprocess.run([ld65, "-C", str(ROOT / "src/cd_load_exec_payload.cfg"), "-o", str(binary),
                    "-Ln", str(labels), str(obj)], check=True)
    code = binary.read_bytes()
    symbols = {name: value for name, value in parse_needed_labels(
        labels, ("payload_entry", "payload_done")).items()}
    if symbols.get("payload_entry") != EXEC_ADDRESS or not 1 <= len(code) <= 255:
        raise ValueError("payload must start at EXEC_ADDRESS and be 1..255 bytes")
    return code, symbols


class Suite:
    def __init__(self, probe, labels, symbols, code, folder, rom):
        self.probe, self.labels, self.symbols = probe, labels, symbols
        self.code, self.folder, self.rom = code, folder, rom
        self.n = 0
        self.results = {}

    def run(self, rom_bytes, cue, budget=STEP_BUDGET, options=()):
        self.n += 1
        path = self.folder / f"variant-{self.n}-not-compatible.pce"
        path.write_bytes(rom_bytes)
        return execute(self.probe, path, cue, self.labels, budget, options=options)

    def rom_for(self, lba, count=1):
        return self.rom if (lba, count) == (DEFAULT_LBA, 1) else with_request(self.rom, self.symbols, lba, count)

    def disc(self, name, lba, code=None, tamper=()):
        directory = self.folder / name
        build_exec_disc(directory, lba, self.code if code is None else code)
        for offset, delta in tamper:
            bin_path = directory / BIN_NAME
            raw = bytearray(bin_path.read_bytes())
            raw[lba * RAW_BYTES + 16 + offset] ^= delta
            bin_path.write_bytes(raw)
        return directory / CUE_NAME

    def positive(self, name, lba):
        records = self.run(self.rom_for(lba), self.disc(f"disc-lba{lba}", lba))
        judge_success(records, self.code, self.symbols, lba)
        self.results[name] = {"status": "PASS", "lba": lba, "payload_bytes": len(self.code),
                              "sector_sha256": hashlib.sha256(encode_sector(lba, self.code)).hexdigest(),
                              "reads": "LBA0 media check, then LBA %d" % lba}
        return records

    def expect_reject(self, name, records, lba, **info):
        try:
            judge_success(records, self.code, self.symbols, lba)
        except ValueError as error:
            reason = info.pop("rejected_because", None) or str(error)
            self.results[name] = {"status": "PASS_EXPECTED_FAILURE", "rejected_because": reason,
                                  "success_judge_message": str(error), **info}
        else:
            raise ValueError(f"{name}: success judge ACCEPTED a failing observation")

    def failure(self, name, rom, cue, code, stage, transferred, after_payload=False, options=(), **info):
        records = self.run(rom, cue, options=options)
        judge_failure(records, code, stage, transferred, after_payload)
        guest_error = f"{ERROR_NAMES.get(code, code)} ({code}) at stage {stage}, {transferred} bytes"
        self.expect_reject(name, records, DEFAULT_LBA, rejected_because=f"guest error {guest_error}",
                           guest_error=guest_error, **info)


def mutation_tests(suite, records):
    """Corrupt otherwise-good observations: the success judge must reject every one."""
    mutants = {}
    for index, cycle in enumerate(("cold", "warm")):
        def mutated(name, edit, i=index):
            twin = copy.deepcopy(records)
            edit(twin, i)
            mutants[f"{cycle}_{name}"] = twin

        def ram_code(twin, i):
            data = bytearray(bytes.fromhex(twin["RUN"][i]["buffer_hex"]))
            data[EXEC_ADDRESS - BUFFER_BASE + len(suite.code) // 2] ^= 0x80
            twin["RUN"][i]["buffer_hex"] = data.hex()

        def ms_state(twin, i):
            data = bytearray(bytes.fromhex(twin["RUN"][i]["buffer_hex"]))
            data[MS_OFF] = MS_UNRECOGNISED
            twin["RUN"][i]["buffer_hex"] = data.hex()

        def marker(twin, i):
            data = bytearray(bytes.fromhex(twin["RUN"][i]["buffer_hex"]))
            data[MARK_OFF + 4] = 0xF7
            twin["RUN"][i]["buffer_hex"] = data.hex()

        def drop_logo(twin, i):
            cycle = twin["RUN"][i]["cycle"]
            twin["HIT"] = [h for h in twin["HIT"] if not (h["cycle"] == cycle and h["name"] == "logo_display_call")]

        def drop_media_read(twin, i):
            cycle = twin["RUN"][i]["cycle"]
            seen, kept = 0, []
            for p in twin["PHASE"]:
                if p["cycle"] == cycle and p["scsi_phase"] == PHASE_DATA_IN:
                    seen += 1
                    if seen == 1:
                        continue
                kept.append(p)
            twin["PHASE"] = kept

        def wrong_entry_pc(twin, i):
            for h in twin["HIT"]:
                if h["cycle"] == twin["RUN"][i]["cycle"] and h["name"] == "payload_entry":
                    h["pc"] = EXEC_ADDRESS + 1

        def budget(twin, i):
            twin["RUN"][i]["reason"] = "budget"

        mutated("ram_code_byte", ram_code)
        mutated("media_state_not_ok", ms_state)
        mutated("payload_marker_mpr", marker)
        mutated("logo_missing", drop_logo)
        mutated("media_read_missing", drop_media_read)
        mutated("payload_entry_wrong_pc", wrong_entry_pc)
        mutated("budget_stop", budget)
    for name, twin in mutants.items():
        try:
            judge_success(twin, suite.code, suite.symbols, DEFAULT_LBA)
        except ValueError:
            continue
        raise ValueError(f"success judge accepted mutated observation: {name}")
    suite.results["judge_observation_mutations"] = {"status": "PASS_EXPECTED_FAILURE", "mutants": sorted(mutants)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("debug", "release"), default="debug")
    args = parser.parse_args()
    dev = ROOT / "build" / args.mode / "bios-dev"
    rom_path = dev / "dev-only-not-compatible-syscard3.pce"
    if not rom_path.is_file():
        raise SystemExit("BLOCKED: run make dev-rom first")
    rom_bytes = rom_path.read_bytes()
    symbols = parse_needed_labels(dev / "dev.lbl", REQUIRED_ROM)
    missing = [name for name in REQUIRED_ROM if name not in symbols]
    if missing:
        raise ValueError(f"normal DEV boot is missing transition labels: {missing}")
    out = ROOT / "build" / args.mode / "1274-boot-transition"
    out.mkdir(parents=True, exist_ok=True)
    code, payload_symbols = build_payload(out)
    symbols.update(payload_symbols)
    labels = out / "trace-labels.txt"
    labels.write_text("".join(f"{name} {value:04x}\n" for name, value in symbols.items()), encoding="ascii")
    probe = compile_probe(out, "geargrafx_cdread_probe.cpp", "geargrafx-1274-boot-transition-probe")
    with tempfile.TemporaryDirectory(prefix="pce-1274-boot-") as tmp:
        suite = Suite(probe, labels, symbols, code, Path(tmp), rom_bytes)

        # positive: logo -> media check -> existing loader -> payload (cold AND warm)
        primary = suite.positive("payload_from_lba5", 5)
        suite.positive("payload_from_last_sector_lba15", DISC_SECTORS - 1)

        # negative: the same success judge must reject each of these
        suite.failure("request_two_sectors", suite.rom_for(DEFAULT_LBA, 2), suite.disc("count2", DEFAULT_LBA),
                      9, 1, 0, count=2, note="sector count mismatch rejected by the guest")
        # LBA 0 carries no synthetic magic but the DATA track's INDEX 01 does carry a
        # PCEX payload: READ TOC finds the track and the existing loader runs it.
        bad_media = Path(tmp) / "pcex-at-data-track"
        build_exec_disc(bad_media, 0, code)
        records = suite.run(rom_bytes, bad_media / CUE_NAME)
        judge_toc_success(records, code, symbols, 0, count=1, track=1)
        suite.results["pcex_at_data_track_index01_lba0"] = {
            "status": "PASS", "stopped_at": "cd_halt_ok", "media_state": "MEDIA_UNRECOGNISED (0x02)",
            "note": "no LBA 0 magic; READ TOC selected DATA track INDEX 01 = LBA 0; PCEX executed"}
        # AUDIO track 1 then DATA track 2: INDEX 01 is 16 with no pregap.
        cue = build_toc_disc(Path(tmp) / "toc-audio16", 16, code, audio_frames=16)
        records = suite.run(rom_bytes, cue)
        judge_toc_success(records, code, symbols, 16)
        suite.results["toc_skips_audio_track_index01_16"] = {
            "status": "PASS", "stopped_at": "cd_halt_ok", "note": "AUDIO track 1 at LBA 0 skipped; DATA INDEX 01 = 16"}
        # INDEX 00 = 16, INDEX 01 = 241 (225-frame pregap stored in the BIN): INDEX 01 is used.
        cue = build_toc_disc(Path(tmp) / "toc-pregap", 241, code, audio_frames=16, pregap=225)
        records = suite.run(rom_bytes, cue)
        judge_toc_success(records, code, symbols, 241)
        suite.results["toc_uses_index01_not_index00"] = {
            "status": "PASS", "stopped_at": "cd_halt_ok", "note": "INDEX 00 = 16, INDEX 01 = 241; payload at 241 executed"}
        # INDEX 01 = 4500 (MSF 01:02:00, non-zero minutes) with a 4484-frame pregap.
        cue = build_toc_disc(Path(tmp) / "toc-msf-4500", 4500, code, audio_frames=16, pregap=4484)
        records = suite.run(rom_bytes, cue)
        judge_toc_success(records, code, symbols, 4500)
        suite.results["toc_msf_nonzero_minutes_index01_4500"] = {
            "status": "PASS", "stopped_at": "cd_halt_ok",
            "note": "drive reports MSF 01:02:00; INDEX 01 = 4500 read and executed"}
        # Same layout, but PCEX only in INDEX 00: INDEX 01 = 4500 must still be the read source.
        cue = build_toc_disc(Path(tmp) / "toc-msf-4500-pregap-payload", 4500, code, audio_frames=16,
                             pregap=4484, payload_at=16)
        records = suite.run(rom_bytes, cue)
        judge_toc_reject(records, symbols, 4500)
        suite.results["toc_msf_nonzero_minutes_payload_in_pregap_rejected"] = {
            "status": "PASS_EXPECTED_FAILURE", "stopped_at": "cd_halt_fail",
            "guest_error": "bad payload magic (20) at stage 11",
            "note": "MSF 01:02:00; PCEX at INDEX 00 (16) is not read as INDEX 01 (4500)"}
        # The payload sits in the pregap (INDEX 00) only: INDEX 01 must still be the read source.
        cue = build_toc_disc(Path(tmp) / "toc-payload-in-pregap", 241, code, audio_frames=16, pregap=225, payload_at=16)
        records = suite.run(rom_bytes, cue)
        judge_toc_reject(records, symbols, 241)
        suite.results["toc_payload_in_pregap_rejected"] = {
            "status": "PASS_EXPECTED_FAILURE", "stopped_at": "cd_halt_fail",
            "guest_error": "bad payload magic (20) at stage 11", "note": "PCEX at INDEX 00 is not read as INDEX 01"}
        # A data track without a valid header is not an IPL.
        cue = build_toc_disc(Path(tmp) / "toc-no-payload", 32, code, audio_frames=32, payload=False)
        records = suite.run(rom_bytes, cue)
        judge_toc_reject(records, symbols, 32)
        suite.results["data_track_without_payload_rejected"] = {
            "status": "PASS_EXPECTED_FAILURE", "stopped_at": "cd_halt_fail",
            "guest_error": "bad payload magic (20) at stage 11", "note": "data track alone is not accepted"}
        # AUDIO-only disc: no DATA track in the TOC.
        cue = build_audio_only_disc(Path(tmp) / "audio-only")
        records = suite.run(rom_bytes, cue)
        judge_toc_no_data(records, symbols)
        suite.results["audio_only_no_data_track"] = {
            "status": "PASS", "stopped_at": "dev_media_halt", "toc_state": "NO_DATA_TRACK (0x9A)",
            "note": "TOC has no DATA track; no loader READ(6)"}
        # Similar to the fixture but one magic byte off: the LBA 0 shortcut is
        # closed, so the TOC path runs and INDEX 01 has no PCEX header.
        near = suite.disc("near-media-magic", DEFAULT_LBA)
        raw = bytearray((near.parent / BIN_NAME).read_bytes())
        raw[0 * RAW_BYTES + 16] ^= 0x01      # first byte of the LBA 0 user data
        (near.parent / BIN_NAME).write_bytes(raw)
        records = suite.run(rom_bytes, near)
        judge_toc_reject(records, symbols, 0)
        suite.results["media_magic_one_byte_off"] = {
            "status": "PASS_EXPECTED_FAILURE", "stopped_at": "cd_halt_fail",
            "guest_error": "bad payload magic (20) at stage 11",
            "note": "LBA 0 magic differs by one byte; TOC selected LBA 0; no payload"}
        # The loader's own header checks, one per field, all before EXEC.
        suite.failure("bad_checksum", suite.rom_for(DEFAULT_LBA),
                      suite.disc("bad-checksum", DEFAULT_LBA, tamper=[(8, 0x01)]),
                      23, 11, SECTOR_BYTES, note="first code byte differs from the header checksum")
        suite.failure("bad_length", suite.rom_for(DEFAULT_LBA),
                      suite.disc("bad-length", DEFAULT_LBA, tamper=[(5, len(code))]),
                      22, 11, SECTOR_BYTES, note="header length zeroed")
        suite.failure("bad_entry", suite.rom_for(DEFAULT_LBA),
                      suite.disc("bad-entry", DEFAULT_LBA, tamper=[(4, 0x80)]),
                      21, 11, SECTOR_BYTES, note="entry offset pushed outside the code")
        # media READ aborted mid-data: cd_media_state reports a bus/timeout state and the boot parks
        records = suite.run(rom_bytes, suite.disc("eject-media", DEFAULT_LBA), options=("eject-in-data",))
        judge_unrecognised(records, symbols, expected=0x84)
        suite.results["media_read_aborted"] = {
            "status": "PASS", "stopped_at": "dev_media_halt", "media_state": "0x84 (data timeout)",
            "note": "eject-in-data aborts the LBA 0 media READ; no payload READ(6)"}
        # payload READ aborted after 52 bytes: the loader fails, never jumps to the payload
        suite.failure("payload_read_aborted", rom_bytes, suite.disc("partial", DEFAULT_LBA),
                      4, 5, 52, options=("eject-after-data=2100",),
                      note="52 bytes of the payload sector then ejection: DATA_TIMEOUT")
        records = suite.run(rom_bytes, None)
        judge_no_media(records, symbols)
        suite.results["no_media_stops_at_media_check"] = {
            "status": "BLOCKED", "assertion_result": "PASS", "stopped_at": "dev_media_halt",
            "media_state": "NO_DATA (0x03)",
            "note": "Geargrafx-only no-media observation; no DATA_IN and no payload READ(6)"}
        wrong = bytearray(code)
        at = bytes(wrong).index(b"\xa9\x3c")  # lda #$3C (payload marker value)
        wrong[at + 1] = 0x3D
        suite.failure("payload_marker_wrong", suite.rom_for(DEFAULT_LBA),
                      suite.disc("wrong-marker", DEFAULT_LBA, code=bytes(wrong)), 30, 15, SECTOR_BYTES,
                      after_payload=True, note="marker byte $3C -> $3D")
        records = suite.run(suite.rom_for(DEFAULT_LBA), suite.disc("tampered", DEFAULT_LBA, tamper=[(300, 0x01)]))
        suite.expect_reject("transfer_byte_tampered", records, DEFAULT_LBA, note="user byte 300 XOR 1")
        suite.failure("bad_magic", suite.rom, suite.disc("bad-magic", DEFAULT_LBA, tamper=[(0, 0x01)]),
                      20, 11, SECTOR_BYTES)

        mutation_tests(suite, primary)

    evidence = {
        "scope": "Issue #1274 normal DEV boot after logo; synthetic media; pinned Geargrafx",
        "mode": args.mode, "rom_sha256": hashlib.sha256(rom_bytes).hexdigest(),
        "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
        "payload_sha256": hashlib.sha256(code).hexdigest(), "exec_address": EXEC_ADDRESS,
        "ms_result_address": MS_RES, "tests": suite.results,
        "not_tested": ["real hardware", "a second emulator", "commercial media", "reference BIOS"],
        "status": "PASS", "abi": "UNVERIFIED", "release_eligible": False, "dev_callable": False,
    }
    (out / "evidence.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    passed = sum(1 for r in suite.results.values() if r.get("status") == "PASS")
    print(f"PASS Issue #1274 normal DEV boot transition via real Geargrafx: {passed} positive scenarios "
          f"(cold+warm, logo -> media -> loader -> payload); NOT compatible, NOT BIOS ABI, release_eligible=false")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"1274 boot-transition integration FAIL/BLOCKED: {error}") from error
