"""Real Geargrafx: load code from a synthetic CD sector, copy it to RAM, execute it (Issues #14 and #5, experiment).

Stage 0 is guest HuC6280 code that reads the sector with READ(6) through $1800-$1804 (no HLE, no host
injection). The payload is run from RAM at $3000 and its marker, PC transitions, MPR and SP are
observed by the Issue #5 probe frontend (tests/integration/geargrafx_cdread_probe.cpp, unchanged).
NOT a BIOS, NOT CD_READ ($03), NOT a System Card ABI, NOT a compatibility claim.
Every negative run must be rejected by the judge in this file.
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
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_cdload_exec import (DEFAULT_LBA, DISC_SECTORS, ERROR_NAMES, EXEC_ADDRESS, EXPECTED_MPR, HDR_BYTES,
                               SECTOR_BYTES, USER_OFFSET, build_exec_disc, encode_sector, parse_labels,
                               write_exec_disc_manifest)
from build_cdread import with_request
from cdread_verify import (PHASE_BUS_FREE, PHASE_COMMAND, PHASE_DATA_IN, PHASE_MESSAGE_IN, PHASE_STATUS,
                           check_halt_confirmation, check_scsi_sequence, result_block)
from environment import DEPENDENCIES
from geargrafx_api import compile_probe
from geargrafx_cdread import execute
from make_cd_image import BIN_NAME, CUE_NAME, RAW_BYTES, build_image

STEP_BUDGET = 12_000_000  # same worst-case budget as the Issue #5 harness
BUFFER_BASE = 0x2800      # probe dumps $2800-$3FFF (6144 bytes)
MARK_OFF = 0x3F00 - BUFFER_BASE
EXEC_OFF = EXEC_ADDRESS - BUFFER_BASE
SENTINEL = 0x5A           # guest seeds BUF and EXEC $3000-$30FF with $5A before READ(6) (#668 boundary)
EXEC_WINDOW_OFF = EXEC_OFF
EXEC_WINDOW_BYTES = 0x100   # $3000-$30FF sentinel window (255 code bytes + $30FF guard)
EXEC_WINDOW_END_OFF = EXEC_OFF + EXEC_WINDOW_BYTES  # $3100 in the RAM dump
MAX_PCEX_LENGTH = 255     # PCEX length is one byte (1..255); see build_cdload_exec.encode_sector
ORDER = ("cd_buffer_ready", "cd_data_done", "payload_entry", "payload_done", "cd_payload_return", "cd_halt_ok")
# The sequential-READ path reaches cd_second_read between the first transfer and the second
# payload's execution; the payload still runs from EXEC and returns through cd_payload_return.
TWO_READ_ORDER = ("cd_buffer_ready", "cd_data_done", "cd_second_read",
                  "payload_entry", "payload_done", "cd_payload_return")
HEADER_FAILURES = {20, 21, 22, 23}  # rejected at stage 11, after the full sector was transferred


VARIANT_TRAILER = 0x7E   # same ROM, different disc payload: only the payload's final marker immediate changes


def payload_variant(code, trailer):
    """Return the payload with only its final marker immediate changed (same length, same entry)."""
    sites = [i for i in range(len(code) - 1) if code[i:i + 2] == b"\xa9\x3c"]
    if len(sites) != 1:
        raise ValueError("payload must contain exactly one lda #$3C marker store")
    variant = bytearray(code)
    variant[sites[0] + 1] = trailer
    return bytes(variant)


def judge_marker_mismatch(records, code, symbols, lba, observed_trailer):
    """Unchanged ROM + a disc payload that writes a different marker.

    The payload must run (its bytes are in RAM and it returns), and the ROM's own return check must
    fail closed with PAYLOAD_MARKER_MISMATCH (30) at stage 15, cold AND warm.
    """
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "cd_halt_fail":
            raise ValueError(f"{cycle}: stopped with {run['reason']}, not at cd_halt_fail")
        check_halt_confirmation(run)
        block = result_block(run)
        if (block["code"], block["stage"], block["bytes"], block["scsi_status"], block["scsi_message"]) \
                != (30, 15, SECTOR_BYTES, 0, 0):
            raise ValueError(f"{cycle}: result block is not PAYLOAD_MARKER_MISMATCH at stage 15: {block}")
        buffer = bytes.fromhex(run["buffer_hex"])
        if len(buffer) != 6144:
            raise ValueError(f"{cycle}: RAM dump has {len(buffer)} bytes")
        if buffer[:SECTOR_BYTES] != encode_sector(lba, code):
            raise ValueError(f"{cycle}: transferred sector is not the disc payload sector")
        if buffer[EXEC_OFF:EXEC_OFF + len(code)] != code:
            raise ValueError(f"{cycle}: RAM at {EXEC_ADDRESS:#x} is not the disc payload that ran")
        mark = buffer[MARK_OFF:MARK_OFF + 7]
        if (mark[0], mark[1], mark[4], mark[5], mark[6]) != (0xA5, 0x5A, 0xF8, 0xFF, observed_trailer):
            raise ValueError(f"{cycle}: observed marker {mark.hex()} is not the disc payload's")
        names = [h["name"] for h in records["HIT"] if h["cycle"] == cycle and h["name"] in ORDER]
        if names != ["cd_buffer_ready", "cd_data_done", "payload_entry", "payload_done", "cd_payload_return"]:
            raise ValueError(f"{cycle}: label order {names} is not the mismatch path")
    _check_hit_pcs(records, symbols, ORDER[:-1])
    check_scsi_sequence(records, lba, 1)


def first_sector_with_repeat(lba, code):
    """The first READ's sector: the normal PCEX sector with only the reserved byte set to 1."""
    sector = bytearray(encode_sector(lba, code))
    sector[7] = 1           # diagnostic input, not a PCEX header field (see cd_load_exec_probe.s)
    return bytes(sector)


def _check_hit_pcs(records, symbols, names):
    """Every listed checkpoint must have been reached at its own symbol address, in both cycles.

    The HIT record carries the real PC at arrival; checking it against the linked symbol proves the
    checkpoint is the label it claims to be, not only a record with the expected name and order.
    """
    for run in records["RUN"]:
        cycle = run["cycle"]
        hits = {h["name"]: h for h in records["HIT"] if h["cycle"] == cycle}
        for name in names:
            if name not in hits:
                raise ValueError(f"{cycle}: {name} was not reached")
            if hits[name]["pc"] != symbols[name]:
                raise ValueError(f"{cycle}: {name} reached at PC {hits[name]['pc']:#x}, expected {symbols[name]:#x}")


def _check_two_read_hits(records, first_sector, symbols):
    """At both checkpoints the staging buffer head is still the first READ's sector.

    The probe's HIT records expose only the first 32 bytes of the staging buffer
    (geargrafx_cdread_probe.cpp), so this is a 32-byte head check, not a whole-sector
    check; the full 2048-byte replacement is checked after the second READ. The HIT PC
    must also be the checkpoint's own symbol address.
    """
    for run in records["RUN"]:
        cycle = run["cycle"]
        hits = {h["name"]: h for h in records["HIT"] if h["cycle"] == cycle}
        for name in ("cd_data_done", "cd_second_read"):
            if name not in hits:
                raise ValueError(f"{cycle}: {name} was not reached")
            if bytes.fromhex(hits[name]["buffer_head_hex"]) != first_sector[:32]:
                raise ValueError(f"{cycle}: staging buffer head at {name} is not the first READ's sector")
        if hits["cd_data_done"]["step"] >= hits["cd_second_read"]["step"]:
            raise ValueError(f"{cycle}: cd_second_read did not follow cd_data_done")
    _check_hit_pcs(records, symbols, ("cd_data_done", "cd_second_read"))


def _check_read_requests(records, expected):
    """The emulator's own DATA_IN trace must show exactly these (lba, count) READ(6) requests, in order."""
    for run in records["RUN"]:
        cycle = run["cycle"]
        rows = [row for row in records["PHASE"]
                if row["cycle"] == cycle and row["scsi_phase"] == PHASE_DATA_IN]
        got = [(row["load_sector"], row["load_count"]) for row in rows]
        if got != expected:
            raise ValueError(f"{cycle}: READ(6) trace is {got}, expected {expected}")


def _check_two_read_scsi_sequence(records, first_lba, second_lba):
    """The emulator's phase trace shows two complete READ command sequences, in request order.

    cdread_verify.check_scsi_sequence pins one READ; here the second READ must go through the same
    COMMAND -> DATA_IN -> STATUS -> MESSAGE_IN -> BUS_FREE sequence with its own LBA. A bus-reset
    pulse may add leading BUS_FREE events, so only the final two sequences are pinned.
    """
    want = [PHASE_COMMAND, PHASE_DATA_IN, PHASE_STATUS, PHASE_MESSAGE_IN, PHASE_BUS_FREE]
    expected = [(first_lba, 1), (second_lba, 1)]
    for cycle in ("cold", "warm"):
        rows = [row for row in records["PHASE"] if row["cycle"] == cycle]
        phases = [row["scsi_phase"] for row in rows]
        if phases[-2 * len(want):] != want + want:
            raise ValueError(f"{cycle}: SCSI phase sequence {phases} does not end with two READ sequences {want + want}")
        got = [(row["load_sector"], row["load_count"]) for row in rows if row["scsi_phase"] == PHASE_DATA_IN]
        if got != expected:
            raise ValueError(f"{cycle}: emulator saw READ requests {got}, expected {expected}")


def judge_two_reads(records, first_code, second_code, lba, symbols, second_repeat=False):
    """Two sequential READ(6) commands: the second sector fully replaces the first in BUF.

    The second sector carries a payload variant, so its execution is visible as the
    project-own PAYLOAD_MARKER_MISMATCH (30) at stage 15 rather than a second identical success.
    The second payload must actually run after the second READ: the HIT order includes
    cd_second_read before payload_entry/payload_done/cd_payload_return, and the marker tuple
    (A5 5A, MPR1, SP, trailer) is the variant payload's, not only its final trailer byte.
    """
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    first = first_sector_with_repeat(lba, first_code)
    second = bytearray(encode_sector(lba + 1, second_code))
    if second_repeat:
        second[7] = 1          # the second sector asks for a repeat too; the reads counter must stop at two
    second = bytes(second)
    _check_two_read_hits(records, first, symbols)
    _check_two_read_scsi_sequence(records, lba, lba + 1)
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "cd_halt_fail" or run["sp"] != 0xFF or run["mpr"] != EXPECTED_MPR:
            raise ValueError(f"{cycle}: unexpected halt state {run['reason']}, sp={run['sp']:#x}, mpr={run['mpr']}")
        check_halt_confirmation(run)
        block = result_block(run)
        if (block["code"], block["stage"], block["bytes"], block["scsi_status"], block["scsi_message"]) \
                != (30, 15, SECTOR_BYTES, 0, 0):
            raise ValueError(f"{cycle}: result block is not the second payload's mismatch: {block}")
        buffer = bytes.fromhex(run["buffer_hex"])
        if len(buffer) != 6144:
            raise ValueError(f"{cycle}: RAM dump has {len(buffer)} bytes")
        if buffer[:SECTOR_BYTES] != second:
            raise ValueError(f"{cycle}: staging buffer is not exactly the second sector (stale prefix?) at byte "
                             f"{next(i for i, (a, b) in enumerate(zip(buffer[:SECTOR_BYTES], second)) if a != b)}")
        if buffer[EXEC_OFF:EXEC_OFF + len(second_code)] != second_code:
            raise ValueError(f"{cycle}: EXEC holds the first payload, not the second sector's")
        hits = [h for h in records["HIT"] if h["cycle"] == cycle and h["name"] in TWO_READ_ORDER]
        names = [h["name"] for h in hits]
        if names != list(TWO_READ_ORDER):
            raise ValueError(f"{cycle}: label order {names} is not the second READ followed by the payload path")
        steps = [h["step"] for h in hits]
        if steps != sorted(steps) or len(set(steps)) != len(steps):
            raise ValueError(f"{cycle}: label arrival steps not increasing: {steps}")
        mark = buffer[MARK_OFF:MARK_OFF + 7]
        if (mark[0], mark[1], mark[4], mark[5], mark[6]) != (0xA5, 0x5A, 0xF8, 0xFF, VARIANT_TRAILER):
            raise ValueError(f"{cycle}: observed marker {mark.hex()} is not the second payload's")
    _check_hit_pcs(records, symbols, TWO_READ_ORDER)


def judge_two_reads_second_fail(records, first_code, lba, symbols):
    """A failed second READ: project-own result block (code 5, stage 5, 0 bytes) and no buffer change.

    The result-block contract is this guest's own (docs not a System Card ABI). The second
    request is one sector past the disc end, the same failure the single-READ case observes.
    """
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    first = first_sector_with_repeat(lba, first_code)
    _check_two_read_hits(records, first, symbols)
    _check_read_requests(records, [(lba, 1)])
    for run in records["RUN"]:
        cycle = run["cycle"]
        if run["reason"] != "cd_halt_fail":
            raise ValueError(f"{cycle}: expected cd_halt_fail, got {run['reason']}")
        if run["sp"] != 0xFF or run["mpr"] != EXPECTED_MPR:
            raise ValueError(f"{cycle}: halt state sp={run['sp']:#x}, mpr={run['mpr']} differs from the DEV contract "
                             f"(0xff, {EXPECTED_MPR})")
        check_halt_confirmation(run)
        block = result_block(run)
        if (block["code"], block["stage"], block["bytes"]) != (5, 5, 0):
            raise ValueError(f"{cycle}: failed second READ reported {(block['code'], block['stage'], block['bytes'])}, "
                             f"expected (5, 5, 0)")
        buffer = bytes.fromhex(run["buffer_hex"])
        if buffer[:SECTOR_BYTES] != first:
            raise ValueError(f"{cycle}: failed second READ changed the staging buffer")
        for index, byte in enumerate(_exec_slice(buffer, cycle)):
            if byte != SENTINEL:
                raise ValueError(f"{cycle}: EXEC changed at ${EXEC_ADDRESS + index:04x} after a failed second READ")


def _exec_slice(buffer, cycle):
    if len(buffer) != 6144:
        raise ValueError(f"{cycle}: RAM dump has {len(buffer)} bytes")
    return buffer[EXEC_WINDOW_OFF:EXEC_WINDOW_OFF + EXEC_WINDOW_BYTES]


def check_exec_untouched(records):
    """Fail if any copy happened: the guest seeds $3000-$30FF with $5A before READ(6).

    Every pre-copy rejection (stage 11 header checks, stage 5 read failures) must leave
    the copy destination untouched.  A single non-sentinel byte proves a partial copy
    or overshoot, not only a full copy — this is the #668 partial-copy observation.
    The window is one page (255 code bytes + the $30FF guard) and excludes MARK/MS_RES.
    Distinguishing this from execution blocking (no payload hints in judge_failure) keeps
    copy-before-rejection and execute-after-rejection as separate claims.
    """
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        window = _exec_slice(bytes.fromhex(run["buffer_hex"]), cycle)
        for index, byte in enumerate(window):
            if byte != SENTINEL:
                raise ValueError(f"{cycle}: EXEC sentinel overwritten at "
                                 f"${EXEC_ADDRESS + index:04x} (0x{byte:02x}): a copy happened before the rejection")


def check_copy_exact(records, code):
    """Fail unless the copy wrote exactly `len(code)` bytes and nothing beyond.

    Code itself is checked by the callers; this helper covers the tail that proves the
    destination boundary: bytes between EXEC+len and $3100 must still be the $5A
    sentinel.  An overshoot (e.g. a 256th byte at $30FF for a 255-byte copy) breaks
    this even when the code prefix matches.  Max PCEX length 255 ends at $30FE, so the
    guard byte at $30FF is the first byte past every possible copy.
    """
    if not 1 <= len(code) <= MAX_PCEX_LENGTH:
        raise ValueError(f"copy length {len(code)} is outside PCEX 1..255")
    if EXEC_OFF + len(code) > EXEC_WINDOW_END_OFF:
        raise ValueError(f"copy of {len(code)} bytes would leave the seeded EXEC page: $"
                         f"{EXEC_ADDRESS + len(code):04x} >= $3100")
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    for run in records["RUN"]:
        cycle = run["cycle"]
        buffer = bytes.fromhex(run["buffer_hex"])
        if len(buffer) != 6144:
            raise ValueError(f"{cycle}: RAM dump has {len(buffer)} bytes")
        tail = buffer[EXEC_OFF + len(code):EXEC_WINDOW_END_OFF]
        for index, byte in enumerate(tail):
            if byte != SENTINEL:
                address = EXEC_ADDRESS + len(code) + index
                raise ValueError(f"{cycle}: byte past the copied code at ${address:04x} "
                                 f"is 0x{byte:02x}, expected sentinel $5A: copy overshoot")


def judge_success(records, code, symbols, lba, count):
    """Raise ValueError unless cold AND warm runs loaded, verified, executed and returned exactly.

    `lba`/`count` are the requested sector; the emulator's own SCSI phase trace must match them (#5 check).
    """
    if count != 1:
        raise ValueError("this judge expects exactly one requested sector")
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
        if run["mpr"] != EXPECTED_MPR:
            raise ValueError(f"{cycle}: MPR at halt {run['mpr']} differs from {EXPECTED_MPR}")
        if run["sp"] != 0xFF:
            raise ValueError(f"{cycle}: stack pointer {run['sp']:#x} at halt, expected 0xff")
        block = result_block(run)
        if (block["code"], block["stage"], block["bytes"], block["scsi_status"], block["scsi_message"]) \
                != (0, 16, SECTOR_BYTES, 0, 0):
            raise ValueError(f"{cycle}: result block is not a clean load+execute success: {block}")
        buffer = bytes.fromhex(run["buffer_hex"])
        if len(buffer) != 6144:
            raise ValueError(f"{cycle}: RAM dump has {len(buffer)} bytes")
        for index, (got, want) in enumerate(zip(buffer[:SECTOR_BYTES], sector)):
            if got != want:
                raise ValueError(f"{cycle}: transferred sector differs at byte {index}")
        if buffer[EXEC_OFF:EXEC_OFF + len(code)] != code:
            raise ValueError(f"{cycle}: code in RAM at {EXEC_ADDRESS:#x} differs from the payload")
        mark = buffer[MARK_OFF:MARK_OFF + 7]
        if (mark[0], mark[1], mark[4], mark[5], mark[6]) != (0xA5, 0x5A, 0xF8, 0xFF, 0x3C):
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
    _check_hit_pcs(records, symbols, ORDER)
    check_copy_exact(records, code)
    check_scsi_sequence(records, lba, count)


def judge_failure(records, code, stage, transferred, sector=None):
    """Raise ValueError unless every run halted in cd_halt_fail with the given error and never ran the payload.

    In addition to the execution block (no payload hints), the copy must be blocked before
    it starts: the EXEC sentinel window must be untouched.  The two are checked
    independently so a guest that blocks execution but still copies, or copies nothing
    but jumps, is rejected for the right reason.  The staging buffer is also checked for
    consistency: everything past the `transferred` bytes must still be the $5A sentinel,
    and (when `sector` is given) the transferred prefix must equal that sector's prefix.
    """
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    check_exec_untouched(records)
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
        if any(h["name"] in ORDER[2:] for h in records["HIT"] if h["cycle"] == cycle):
            raise ValueError(f"{cycle}: payload or return label reached after a failed check")
        buffer = bytes.fromhex(run["buffer_hex"])
        if len(buffer) != 6144:
            raise ValueError(f"{cycle}: RAM dump has {len(buffer)} bytes")
        if any(byte != SENTINEL for byte in buffer[transferred:SECTOR_BYTES]):
            raise ValueError(f"{cycle}: staging buffer past the {transferred} transferred bytes was modified")
        if sector is not None and buffer[:transferred] != sector[:transferred]:
            raise ValueError(f"{cycle}: transferred staging prefix differs from the requested sector")


class Suite:
    def __init__(self, probe, labels, symbols, code, folder, rom):
        self.probe, self.labels, self.symbols, self.code, self.folder, self.rom = probe, labels, symbols, code, folder, rom
        self.n = 0
        self.results = {}

    def run(self, rom_bytes, cue, inject=None, budget=STEP_BUDGET):
        self.n += 1
        path = self.folder / f"variant-{self.n}-not-bios.pce"
        path.write_bytes(rom_bytes)
        return execute(self.probe, path, cue, self.labels, budget, inject)

    def rom_for(self, lba):
        return self.rom if lba == DEFAULT_LBA else with_request(self.rom, self.symbols, lba, 1)

    def disc(self, name, lba, code=None, entry=0, tamper=(), sectors=DISC_SECTORS):
        directory = self.folder / name
        build_exec_disc(directory, lba, self.code if code is None else code, entry, sectors)
        for offset, delta in tamper:  # XOR the user-data byte at `offset` (a delta of len(code) zeroes a length byte)
            bin_path = directory / BIN_NAME
            raw = bytearray(bin_path.read_bytes())
            raw[lba * RAW_BYTES + USER_OFFSET + offset] ^= delta
            bin_path.write_bytes(raw)
        if tamper:
            write_exec_disc_manifest(directory, lba)
        return directory / CUE_NAME

    def disc_two_reads(self, name, lba, second_code, second_repeat=False):
        """First sector asks for one more READ (reserved byte 1); the next LBA is a second payload.

        second_repeat also sets the second sector's reserved byte, so its data would ask for a
        third READ: the `reads` counter must still stop after exactly two.
        """
        directory = self.folder / name
        build_exec_disc(directory, lba, self.code)
        bin_path = directory / BIN_NAME
        raw = bytearray(bin_path.read_bytes())
        raw[lba * RAW_BYTES + USER_OFFSET + 7] = 1
        at = (lba + 1) * RAW_BYTES + USER_OFFSET
        second = bytearray(encode_sector(lba + 1, second_code))
        if second_repeat:
            second[7] = 1
        raw[at:at + SECTOR_BYTES] = second
        bin_path.write_bytes(raw)
        write_exec_disc_manifest(directory, lba)
        return directory / CUE_NAME

    def positive(self, name, lba, sectors=DISC_SECTORS):
        sector = encode_sector(lba, self.code)
        records = self.run(self.rom_for(lba), self.disc(f"disc-lba{lba}-s{sectors}", lba, sectors=sectors))
        judge_success(records, self.code, self.symbols, lba, 1)
        self.results[name] = {"status": "PASS", "lba": lba, "payload_bytes": len(self.code),
                              "sector_sha256": hashlib.sha256(sector).hexdigest(),
                              "guest_steps": [run["step"] for run in records["RUN"]]}
        return records

    def reject(self, name, records, **info):
        """The success judge MUST reject this observation; its reason is recorded."""
        try:
            judge_success(records, self.code, self.symbols, DEFAULT_LBA, 1)
        except ValueError as error:
            self.results[name] = {"status": "PASS_EXPECTED_FAILURE", "rejected_because": str(error), **info}
        else:
            raise ValueError(f"{name}: success judge ACCEPTED a failing observation")

    def failure(self, name, rom, cue, code, stage, transferred, inject=None, sector=None, **info):
        """Exact expected guest failure (error, stage, bytes), then the success judge must reject it."""
        records = self.run(rom, cue, inject=inject)
        judge_failure(records, code, stage, transferred, sector=sector)
        self.reject(name, records, guest_error=ERROR_NAMES.get(code, code), **info)
        return records


def mutation_tests(suite, records):
    """Corrupt otherwise-good observations: the success judge must reject every one."""
    mutants = {}

    def mutated(name, edit):
        twin = copy.deepcopy(records)
        edit(twin)
        mutants[name] = twin

    for index, cycle in enumerate(("cold", "warm")):
        def ram_code(twin, i=index):
            data = bytearray(bytes.fromhex(twin["RUN"][i]["buffer_hex"]))
            data[EXEC_OFF + len(suite.code) // 2] ^= 0x80
            twin["RUN"][i]["buffer_hex"] = data.hex()

        def marker(twin, i=index):
            data = bytearray(bytes.fromhex(twin["RUN"][i]["buffer_hex"]))
            data[MARK_OFF + 4] = 0xF7  # payload observed MPR1 = $F7
            twin["RUN"][i]["buffer_hex"] = data.hex()

        def sector_byte(twin, i=index):
            data = bytearray(bytes.fromhex(twin["RUN"][i]["buffer_hex"]))
            data[HDR_BYTES + 3] ^= 1
            twin["RUN"][i]["buffer_hex"] = data.hex()

        def mpr(twin, i=index):
            twin["RUN"][i]["mpr"][1] = 0xF7

        def budget(twin, i=index):
            twin["RUN"][i]["reason"] = "budget"

        def result(twin, i=index):
            twin["RUN"][i]["result_hex"] = "09" + twin["RUN"][i]["result_hex"][2:]

        def unconfirmed(twin, i=index):
            twin["RUN"][i]["halt_confirmed"] = False

        def copy_overshoot(twin, i=index):
            data = bytearray(bytes.fromhex(twin["RUN"][i]["buffer_hex"]))
            data[EXEC_OFF + len(suite.code)] ^= 0x01  # one byte past the copied code
            twin["RUN"][i]["buffer_hex"] = data.hex()

        def tail_far(twin, i=index):
            data = bytearray(bytes.fromhex(twin["RUN"][i]["buffer_hex"]))
            data[EXEC_WINDOW_END_OFF - 1] ^= 0x80  # $30FF guard byte must stay sentinel
            twin["RUN"][i]["buffer_hex"] = data.hex()

        mutated(f"{cycle}_code_in_ram_byte", ram_code)
        mutated(f"{cycle}_copy_overshoot_one_byte", copy_overshoot)
        mutated(f"{cycle}_copy_overshoot_tail_far", tail_far)
        mutated(f"{cycle}_payload_marker_mpr", marker)
        mutated(f"{cycle}_transferred_sector_byte", sector_byte)
        mutated(f"{cycle}_mpr_at_halt", mpr)
        mutated(f"{cycle}_budget_stop", budget)
        mutated(f"{cycle}_result_block_not_success", result)
        mutated(f"{cycle}_halt_not_confirmed", unconfirmed)

        def entry_pc(twin, i=index):
            for h in twin["HIT"]:
                if h["cycle"] == cycle and h["name"] == "payload_entry":
                    h["pc"] = EXEC_ADDRESS + 1

        def buffer_ready_pc(twin, i=index):
            for h in twin["HIT"]:
                if h["cycle"] == cycle and h["name"] == "cd_buffer_ready":
                    h["pc"] = suite.symbols["cd_buffer_ready"] + 1

        def no_return(twin, i=index):
            twin["HIT"] = [h for h in twin["HIT"] if not (h["cycle"] == cycle and h["name"] == "cd_payload_return")]

        mutated(f"{cycle}_payload_entry_wrong_pc", entry_pc)
        mutated(f"{cycle}_cd_buffer_ready_wrong_pc", buffer_ready_pc)
        mutated(f"{cycle}_payload_never_returned", no_return)
    for name, twin in mutants.items():
        try:
            judge_success(twin, suite.code, suite.symbols, DEFAULT_LBA, 1)
        except ValueError:
            continue
        raise ValueError(f"success judge accepted mutated observation: {name}")
    suite.results["judge_observation_mutations"] = {"status": "PASS_EXPECTED_FAILURE", "mutants": sorted(mutants)}


def parser_cases(probe, rom, cue, labels):
    """Strict eject-after-data=N parsing: every malformed form exits 2 before loading media.

    A valid-looking ROM/CUE/labels set is passed so a parser that accepted the option would run
    and print CAP/RUN (and could inject); the rejection must instead be silent (no INJECT).
    """
    cases = {
        "empty": ("eject-after-data=",),
        "zero": ("eject-after-data=0",),
        "negative": ("eject-after-data=-5",),
        "non_digit": ("eject-after-data=abc",),
        "trailing_characters": ("eject-after-data=512x",),
        "overflow": ("eject-after-data=99999999999999999999999999",),
        "mutually_exclusive_with_eject_in_data": ("eject-in-data", "eject-after-data=512"),
    }
    results = {}
    for name, options in cases.items():
        result = subprocess.run([str(probe), str(rom), str(cue), str(labels), "1", *options],
                                capture_output=True, text=True, timeout=60)
        if result.returncode != 2:
            raise ValueError(f"parser case {name}: probe exited {result.returncode}, expected 2")
        if "INJECT" in result.stdout:
            raise ValueError(f"parser case {name}: probe injected despite an invalid option")
        if result.stdout.strip():
            raise ValueError(f"parser case {name}: probe ran instead of rejecting the option: {result.stdout[:80]!r}")
        results[name] = {"status": "PASS", "probe_exit": result.returncode, "injected": False}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("debug", "release"), default="debug")
    args = parser.parse_args()
    output = ROOT / "build" / args.mode / "cdload-exec"
    rom_bytes = (output / "cdload-exec-probe-not-bios.pce").read_bytes()
    manifest = json.loads((output / "manifest.json").read_text())
    symbols = manifest["symbols"]
    labels = output / "trace-labels.txt"
    code = (output / "payload.bin").read_bytes()
    if hashlib.sha256(code).hexdigest() != manifest["payload_sha256"]:
        raise ValueError("payload.bin differs from the manifest")
    if parse_labels(output / "payload.lbl").get("payload_entry") != EXEC_ADDRESS:
        raise ValueError("payload does not start at EXEC_ADDRESS")
    if hashlib.sha256(rom_bytes).hexdigest() != manifest["rom_sha256"]:
        raise ValueError("ROM differs from the manifest")
    probe = compile_probe(output, "geargrafx_cdread_probe.cpp", "geargrafx-cdload-exec-probe")
    with tempfile.TemporaryDirectory(prefix="pce-cdload-exec-") as tmp:
        suite = Suite(probe, labels, symbols, code, Path(tmp), rom_bytes)
        parser_results = parser_cases(probe, output / "cdload-exec-probe-not-bios.pce",
                                      suite.disc("parser", DEFAULT_LBA), labels)
        print(f"PASS strict eject-after-data parser: {len(parser_results)} invalid forms rejected with exit 2, no injection")

        # ---- positive: load, verify, copy to RAM, execute, return (cold AND warm) ----
        primary = suite.positive("payload_from_lba5", 5)
        suite.positive("payload_from_lba0", 0)
        suite.positive("payload_from_last_sector_lba15", DISC_SECTORS - 1)
        # Synthetic media boundary: a one-sector disc, so LBA 0 is both the first and the last sector.
        suite.positive("payload_from_single_sector_disc", 0, sectors=1)

        # ---- sequential READ: a second READ(6) of the next LBA, staging buffer observed between/after ----
        second_code = payload_variant(code, VARIANT_TRAILER)
        two = suite.run(suite.rom_for(DEFAULT_LBA),
                        suite.disc_two_reads("disc-two-reads", DEFAULT_LBA, second_code))
        judge_two_reads(two, code, second_code, DEFAULT_LBA, symbols)
        suite.results["two_sequential_reads_second_payload"] = {
            "status": "PASS", "first_lba": DEFAULT_LBA, "second_lba": DEFAULT_LBA + 1,
            "first_sector_sha256": hashlib.sha256(first_sector_with_repeat(DEFAULT_LBA, code)).hexdigest(),
            "second_sector_sha256": hashlib.sha256(encode_sector(DEFAULT_LBA + 1, second_code)).hexdigest(),
            "note": "BUF equals the second sector exactly after the second READ; second payload ran"}
        fail_lba = DISC_SECTORS - 1
        two_fail = suite.run(suite.rom_for(fail_lba),
                             suite.disc("disc-two-reads-past-end", fail_lba, tamper=[(7, 1)]))
        judge_two_reads_second_fail(two_fail, code, fail_lba, symbols)
        suite.results["two_sequential_reads_second_read_fails"] = {
            "status": "PASS", "first_lba": fail_lba, "second_lba": fail_lba + 1,
            "note": "second READ past the disc end: project-own result block (5, 5, 0); BUF unchanged; EXEC untouched"}

        # Repeat bound: the second sector also carries the diagnostic reserved byte, so a missing
        # bound would issue a third READ. Exactly two READ command sequences must be observed.
        repeat_bound = suite.run(suite.rom_for(DEFAULT_LBA),
                                 suite.disc_two_reads("disc-two-reads-repeat-bound", DEFAULT_LBA,
                                                      second_code, second_repeat=True))
        judge_two_reads(repeat_bound, code, second_code, DEFAULT_LBA, symbols, second_repeat=True)
        suite.results["two_sequential_reads_repeat_bound"] = {
            "status": "PASS", "first_lba": DEFAULT_LBA, "second_lba": DEFAULT_LBA + 1,
            "note": "both sectors request a repeat; exactly two READ sequences, no third READ"}

        # ---- same ROM, different disc payload: the observed result must follow the disc ----
        variant_code = payload_variant(code, VARIANT_TRAILER)
        variant_suite = Suite(probe, labels, symbols, variant_code, Path(tmp), rom_bytes)
        variant_records = variant_suite.run(rom_bytes, variant_suite.disc("disc-variant-lba5", DEFAULT_LBA))
        if variant_records["rom_sha256"] != manifest["rom_sha256"]:
            raise ValueError("variant run did not execute the manifest ROM")
        judge_marker_mismatch(variant_records, variant_code, symbols, DEFAULT_LBA, VARIANT_TRAILER)
        try:
            judge_success(variant_records, variant_code, symbols, DEFAULT_LBA, 1)
        except ValueError as error:
            if "cd_halt_fail" not in str(error):
                raise ValueError(f"success judge rejected the variant for an unexpected reason: {error}")
            variant_suite.results["payload_variant_same_rom_lba5"] = {
                "status": "PASS_EXPECTED_FAILURE", "rom_sha256": variant_records["rom_sha256"],
                "variant_payload_sha256": hashlib.sha256(variant_code).hexdigest(),
                "baseline_marker_trailer": 0x3C, "observed_marker_trailer": VARIANT_TRAILER,
                "success_judge_rejected_because": str(error)}
        else:
            raise ValueError("success judge accepted the variant payload result")
        suite.results.update(variant_suite.results)

        # ---- negative: the same judge must reject each of these ----
        plain = Path(tmp) / "plain"
        build_image(plain, DISC_SECTORS)  # no header in the requested sector
        suite.failure("no_header_on_disc", suite.rom_for(DEFAULT_LBA), plain / CUE_NAME, 20, 11, SECTOR_BYTES)
        suite.failure("bad_magic", suite.rom, suite.disc("bad-magic", DEFAULT_LBA, tamper=[(0, 0x01)]),
                      20, 11, SECTOR_BYTES)
        suite.failure("bad_checksum_code_byte", suite.rom,
                      suite.disc("bad-checksum", DEFAULT_LBA, tamper=[(HDR_BYTES + 3, 0x01)]), 23, 11, SECTOR_BYTES)
        suite.failure("bad_entry_offset_equals_length", suite.rom,
                      suite.disc("bad-entry", DEFAULT_LBA, entry=len(code)), 21, 11, SECTOR_BYTES,
                      entry_offset=len(code), code_length=len(code))
        suite.failure("bad_length_zero", suite.rom, suite.disc("bad-length", DEFAULT_LBA, tamper=[(5, len(code))]),
                      22, 11, SECTOR_BYTES, note="length byte XOR len(code) = 0")
        suite.failure("lba16_past_end_of_disc", suite.rom_for(16), suite.disc("lba16", DEFAULT_LBA),
                      5, 5, 0, lba=16, note="ROM requests LBA 16 on a 16-sector disc")
        suite.failure("lba_max_out_of_range", with_request(suite.rom, symbols, 0x1FFFFF, 1),
                      suite.disc("lba-max", DEFAULT_LBA), 5, 5, 0, lba=0x1FFFFF)
        suite.failure("drive_abort_at_data_in", suite.rom, suite.disc("abort", DEFAULT_LBA), 4, 5, 0,
                      inject="eject-in-data", note="incomplete read: 0 of 2048 bytes before the abort")
        # Contract-defined error response: this experiment requests exactly one sector (cd_buffer_ready).
        suite.failure("multi_sector_request_rejected", with_request(suite.rom, symbols, DEFAULT_LBA, 2),
                      suite.disc("multi-sector", DEFAULT_LBA), 9, 1, 0,
                      note="count=2 rejected at stage 1 before any selection or transfer")
        # Partial read: the drive aborts after a deterministic number of DATA_IN bytes reached the guest.
        partial = 512
        partial_records = suite.failure("partial_read_then_drive_abort", suite.rom, suite.disc("partial", DEFAULT_LBA),
                                        4, 5, partial, inject=f"eject-after-data={partial}",
                                        sector=encode_sector(DEFAULT_LBA, code))
        if [r["data_bytes"] for r in partial_records["INJECT"]] != [partial, partial]:
            raise ValueError("partial-read injection was not applied exactly once per cycle at the requested byte")
        tampered = copy.deepcopy(partial_records)
        data = bytearray(bytes.fromhex(tampered["RUN"][0]["buffer_hex"]))
        data[partial] ^= 0x01
        tampered["RUN"][0]["buffer_hex"] = data.hex()
        try:
            judge_failure(tampered, 4, 5, partial, sector=encode_sector(DEFAULT_LBA, code))
        except ValueError:
            suite.results["partial_read_buffer_tail_mutation"] = {
                "status": "PASS_EXPECTED_FAILURE", "mutant": "one non-sentinel byte at BUF+512"}
        else:
            raise ValueError("partial-read judge accepted a modified byte past the transferred prefix")
        budget = suite.run(suite.rom, suite.disc("budget", DEFAULT_LBA), budget=1000)
        if any(run["reason"] != "budget" for run in budget["RUN"]) or any(h["name"] in ORDER[2:] for h in budget["HIT"]):
            raise ValueError("step budget run did not stop as budget before the payload")
        suite.reject("step_budget_exhausted", budget, note="budget 1000 steps, the header was never reached")

        mutation_tests(suite, primary)

    # Scenario guard: every positive scenario must actually have run and passed. A derived
    # printed count alone would not notice a silently removed call; pinning the PASS set (not
    # the total) keeps new negative cases from requiring an edit here.
    required_pass = {"payload_from_lba5", "payload_from_lba0", "payload_from_last_sector_lba15",
                     "payload_from_single_sector_disc",
                     "two_sequential_reads_second_payload", "two_sequential_reads_second_read_fails",
                     "two_sequential_reads_repeat_bound"}
    missing = required_pass - {name for name, result in suite.results.items() if result["status"] == "PASS"}
    if missing:
        raise ValueError(f"positive scenarios did not run: {sorted(missing)}")

    evidence = {
        "scope": "load-and-execute experiment ONLY; CD_READ ($03) and every BIOS API NOT_IMPLEMENTED",
        "rom_sha256": manifest["rom_sha256"], "payload_sha256": manifest["payload_sha256"],
        "payload_bytes": len(code), "exec_address": EXEC_ADDRESS,
        "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
        "parser_cases": parser_results,
        "tests": suite.results, "primary_observations": {"RUN": primary["RUN"], "HIT": primary["HIT"]},
        "payload_variant": {"baseline_marker_trailer": 0x3C,
                             "observed_marker_trailer": bytes.fromhex(variant_records["RUN"][0]["buffer_hex"])[MARK_OFF + 6],
                             "rom_sha256": variant_records["rom_sha256"],
                             "variant_payload_sha256": hashlib.sha256(variant_code).hexdigest()},
        "not_tested": ["state preservation across sequential READ operations beyond the 32-byte BUF head"
                       " between READs (SP/MPR are asserted only at the successful second-READ halt)",
                       "an abort at a SCSI phase other than DATA_IN",
                       "copy-verify failure in RAM (no RAM fault injection)", "real hardware", "a second emulator"],
        "status": "PASS",
    }
    (output / "cdload-exec-evidence.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    passed = sum(1 for r in suite.results.values() if r["status"].startswith("PASS"))
    print(f"PASS real Geargrafx load+execute of CD sector code: {passed} scenarios "
          f"(cold+warm, RAM byte compare, PC order); NOT BIOS, CD_READ NOT_IMPLEMENTED")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"cdload-exec integration FAIL/BLOCKED: {error}") from error
