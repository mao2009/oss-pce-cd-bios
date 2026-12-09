"""Host checks for the load-and-execute experiment (Issues #14 and #5): build, sector layout, labels. No emulator."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from tools.environment import requires_cc65

from tools.build_cdload_exec import (EXEC_ADDRESS, HDR_BYTES, SECTOR_BYTES, USER_OFFSET, build_cdload_exec,
                                     build_exec_disc, encode_sector, parse_labels, write_exec_disc_manifest)
from tools.build_rom import build
from tools.make_cd_image import BIN_NAME, RAW_BYTES, sector_payload


@requires_cc65
class CdLoadExecBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.original = build(cls.root / "original")
        cls.debug_path = build_cdload_exec(cls.original, cls.root / "debug", "debug")
        cls.release_path = build_cdload_exec(cls.original, cls.root / "release", "release")
        cls.payload = cls.debug_path.read_bytes()
        cls.code = (cls.root / "debug/payload.bin").read_bytes()
        cls.symbols = parse_labels(cls.root / "debug/cdload.lbl")
        cls.payload_symbols = parse_labels(cls.root / "debug/payload.lbl")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_debug_and_release_identical_and_api_table_untouched(self):
        self.assertEqual(self.payload, self.release_path.read_bytes())
        self.assertEqual(len(self.payload), 262144)
        self.assertEqual(self.payload[:0x1000], self.original.read_bytes()[:0x1000])

    def test_payload_starts_at_exec_address_and_fits_the_sector(self):
        self.assertEqual(self.payload_symbols["payload_entry"], EXEC_ADDRESS)
        self.assertTrue(EXEC_ADDRESS <= self.payload_symbols["payload_done"] < EXEC_ADDRESS + len(self.code))
        self.assertTrue(1 <= len(self.code) <= 255)
        self.assertLessEqual(HDR_BYTES + len(self.code), SECTOR_BYTES)

    def test_stage0_return_label_and_halt_labels_are_in_rom(self):
        self.assertEqual(self.symbols["cd_entry"], 0xF000)
        for name in ("cd_payload_return", "cd_halt_ok", "cd_halt_fail", "cd_buffer_ready", "cd_data_done"):
            self.assertGreaterEqual(self.symbols[name], 0xE000)

    def test_sector_header_and_tail_layout(self):
        sector = encode_sector(5, self.code)
        self.assertEqual(sector[:4], b"PCEX")
        self.assertEqual(sector[4], 0)
        self.assertEqual(sector[5], len(self.code))
        self.assertEqual(sector[6], sum(self.code) & 0xFF)
        self.assertEqual(sector[HDR_BYTES:HDR_BYTES + len(self.code)], self.code)
        self.assertEqual(sector[HDR_BYTES + len(self.code):], sector_payload(5)[HDR_BYTES + len(self.code):])

    def test_disc_carries_the_sector_at_requested_lba(self):
        cue = build_exec_disc(self.root / "disc", 5, self.code)
        raw = (self.root / "disc" / BIN_NAME).read_bytes()
        at = 5 * RAW_BYTES + USER_OFFSET
        self.assertEqual(raw[at:at + SECTOR_BYTES], encode_sector(5, self.code))
        self.assertEqual(raw[at - 16:at - 16 + 12], b"\x00" + b"\xff" * 10 + b"\x00")  # sync pattern intact
        self.assertTrue(cue.exists())
        manifest_path = self.root / "disc" / "exec-disc-manifest.json"
        manifest = json.loads(manifest_path.read_text())
        self.assertEqual(manifest["sector_sha256"], hashlib.sha256(raw[at:at + SECTOR_BYTES]).hexdigest())
        self.assertEqual(manifest["payload_sha256"], hashlib.sha256(self.code).hexdigest())
        # A caller that mutates the BIN after build refreshes the auxiliary manifest from the disc bytes.
        mutated = bytearray(raw)
        mutated[at] ^= 0x01
        (self.root / "disc" / BIN_NAME).write_bytes(mutated)
        write_exec_disc_manifest(self.root / "disc", 5)
        refreshed = json.loads(manifest_path.read_text())
        self.assertNotEqual(refreshed["sector_sha256"], manifest["sector_sha256"])
        self.assertEqual(refreshed["sector_sha256"],
                         hashlib.sha256(mutated[at:at + SECTOR_BYTES]).hexdigest())

    def test_disc_sector_count_is_configurable(self):
        cue = build_exec_disc(self.root / "single", 0, self.code, sectors=1)
        raw = (self.root / "single" / BIN_NAME).read_bytes()
        self.assertEqual(len(raw), RAW_BYTES)  # one sector: LBA 0 is both first and last
        self.assertEqual(raw[USER_OFFSET:USER_OFFSET + SECTOR_BYTES], encode_sector(0, self.code))
        self.assertTrue(cue.exists())

    def test_tampered_sector_byte_changes_only_its_bytes(self):
        clean = encode_sector(5, self.code)
        damaged = bytearray(clean)
        damaged[HDR_BYTES] ^= 1
        self.assertEqual(sum(a != b for a, b in zip(clean, damaged)), 1)
        self.assertNotEqual(hashlib.sha256(clean).hexdigest(), hashlib.sha256(bytes(damaged)).hexdigest())


class CdLoadExecContractTests(unittest.TestCase):
    """cc65-independent checks: only encode_sector(), so these always run (no @requires_cc65 here)."""

    def test_payload_size_limits_are_enforced(self):
        for code in (b"", bytes(256)):
            with self.assertRaises(ValueError):
                encode_sector(5, code)


# ---- judge negatives on synthetic records (no emulator): halt confirmation and SCSI phase sequence ----
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))
import geargrafx_cdload_exec as judge  # noqa: E402
from tools.build_cdload_exec import EXPECTED_MPR  # noqa: E402
from tools.cdread_verify import PHASE_BUS_FREE, PHASE_COMMAND, PHASE_DATA_IN, PHASE_MESSAGE_IN, PHASE_STATUS  # noqa: E402

PAYLOAD = bytes(range(1, 41))
SYMBOLS = {"cd_buffer_ready": 0xE010, "cd_data_done": 0xE020, "cd_halt_ok": 0xE100,
           "cd_payload_return": 0xE080, "payload_done": EXEC_ADDRESS + 0x20,
           "payload_entry": EXEC_ADDRESS}
SCSI_SEQUENCE = [PHASE_COMMAND, PHASE_DATA_IN, PHASE_STATUS, PHASE_MESSAGE_IN, PHASE_BUS_FREE]


def halt_fields(arrival=1000, steps=64):
    return {"halt_confirmed": True, "halt_confirmation_steps": steps, "halt_confirmation_required": 64,
            "halted_after_step": arrival, "step": arrival + steps}


def observation(lba=5, count=1):
    """Synthetic but internally consistent cold+warm success observation for judge_success()."""
    sector = encode_sector(lba, PAYLOAD)
    # Guest-faithful: only BUF ($2800-$2FFF) and EXEC $3000-$30FF are $5A-seeded; $3100-$3FFF unseeded.
    buffer = bytearray(6144)
    buffer[:SECTOR_BYTES] = b"\x5a" * SECTOR_BYTES
    buffer[judge.EXEC_OFF:judge.EXEC_WINDOW_END_OFF] = b"\x5a" * 256
    buffer[:SECTOR_BYTES] = sector
    buffer[judge.EXEC_OFF:judge.EXEC_OFF + len(PAYLOAD)] = PAYLOAD
    buffer[judge.MARK_OFF:judge.MARK_OFF + 7] = bytes([0xA5, 0x5A, 0, 0, 0xF8, 0xFF, 0x3C])
    result = bytes([0, 16]) + SECTOR_BYTES.to_bytes(2, "little") + bytes([0, 0, 0])
    heads = {"cd_buffer_ready": "5a" * 32, "cd_data_done": sector[:32].hex()}
    pcs = {name: SYMBOLS[name] for name in judge.ORDER}
    records = {"CAP": [{"instruction_step": True, "cdrom_hardware": True, "cdrom_media": True}],
               "RUN": [], "HIT": [], "PHASE": []}
    for cycle in ("cold", "warm"):
        records["RUN"].append({"cycle": cycle, "reason": "cd_halt_ok", "pc": SYMBOLS["cd_halt_ok"],
                               **halt_fields(), "mpr": list(EXPECTED_MPR), "sp": 0xFF,
                               "result_hex": result.hex(), "buffer_hex": buffer.hex()})
        for step, name in enumerate(judge.ORDER, start=1):
            row = {"cycle": cycle, "name": name, "step": step * 10, "pc": pcs.get(name, 0xE000)}
            if name in heads:
                row["buffer_head_hex"] = heads[name]
            records["HIT"].append(row)
        for phase in SCSI_SEQUENCE:
            row = {"cycle": cycle, "scsi_phase": phase}
            if phase == PHASE_DATA_IN:
                row.update(load_sector=lba, load_count=count)
            records["PHASE"].append(row)
    return records


def failure_observation():
    result = bytes([20, 11]) + SECTOR_BYTES.to_bytes(2, "little") + bytes([0, 0, 0])
    # The guest seeds $3000-$30FF with $5A before READ(6); a pre-copy rejection leaves it untouched.
    buffer = bytearray(6144)
    buffer[:SECTOR_BYTES] = b"\x5a" * SECTOR_BYTES
    buffer[judge.EXEC_OFF:judge.EXEC_WINDOW_END_OFF] = b"\x5a" * 256
    buffer[:SECTOR_BYTES] = encode_sector(5, PAYLOAD)
    return {"CAP": [], "HIT": [], "PHASE": [],
            "RUN": [{"cycle": c, "reason": "cd_halt_fail", **halt_fields(), "result_hex": result.hex(),
                     "buffer_hex": buffer.hex()}
                    for c in ("cold", "warm")]}


def partial_failure(transferred=512, lba=5):
    """Synthetic partial read: `transferred` bytes reached BUF, the rest is still the $5A sentinel."""
    result = bytes([4, 5]) + transferred.to_bytes(2, "little") + bytes([0, 0, 0])
    buffer = bytearray(6144)
    buffer[:SECTOR_BYTES] = b"\x5a" * SECTOR_BYTES
    buffer[judge.EXEC_OFF:judge.EXEC_WINDOW_END_OFF] = b"\x5a" * 256
    buffer[:transferred] = encode_sector(lba, PAYLOAD)[:transferred]
    return {"CAP": [], "HIT": [], "PHASE": [],
            "RUN": [{"cycle": c, "reason": "cd_halt_fail", **halt_fields(), "result_hex": result.hex(),
                     "buffer_hex": buffer.hex()}
                    for c in ("cold", "warm")]}


# ---- sequential READ judges on synthetic records (no emulator) ----
SEQ_LBA = 5
SEQ_FIRST_CODE = PAYLOAD
SEQ_SECOND_CODE = PAYLOAD[:-1] + bytes([PAYLOAD[-1] ^ 0x01])
SEQ_SYMBOLS = {"cd_buffer_ready": 0xE010, "cd_data_done": 0xE020, "cd_second_read": 0xE030,
               "payload_entry": EXEC_ADDRESS, "payload_done": EXEC_ADDRESS + 0x20,
               "cd_payload_return": 0xE080}


def two_read_observation(lba=SEQ_LBA):
    """Synthetic cold+warm second-READ-success observation for judge_two_reads()."""
    first_head = judge.first_sector_with_repeat(lba, SEQ_FIRST_CODE)[:32].hex()
    second = encode_sector(lba + 1, SEQ_SECOND_CODE)
    buffer = bytearray(6144)
    buffer[:SECTOR_BYTES] = second
    buffer[judge.EXEC_OFF:judge.EXEC_OFF + len(SEQ_SECOND_CODE)] = SEQ_SECOND_CODE
    buffer[judge.MARK_OFF:judge.MARK_OFF + 7] = bytes([0xA5, 0x5A, 0, 0, 0xF8, 0xFF, judge.VARIANT_TRAILER])
    result = bytes([30, 15]) + SECTOR_BYTES.to_bytes(2, "little") + bytes([0, 0, 0])
    records = {"RUN": [], "HIT": [], "PHASE": []}
    for cycle in ("cold", "warm"):
        records["RUN"].append({"cycle": cycle, "reason": "cd_halt_fail", **halt_fields(),
                               "sp": 0xFF, "mpr": list(EXPECTED_MPR),
                               "result_hex": result.hex(), "buffer_hex": buffer.hex()})
        for step, name in ((0, "cd_buffer_ready"), (10, "cd_data_done"), (20, "cd_second_read"),
                           (30, "payload_entry"), (40, "payload_done"), (50, "cd_payload_return")):
            row = {"cycle": cycle, "name": name, "step": step, "pc": SEQ_SYMBOLS[name]}
            if name in ("cd_data_done", "cd_second_read"):
                row["buffer_head_hex"] = first_head
            records["HIT"].append(row)
        for sector in (lba, lba + 1):
            for phase in SCSI_SEQUENCE:
                row = {"cycle": cycle, "scsi_phase": phase}
                if phase == PHASE_DATA_IN:
                    row.update(load_sector=sector, load_count=1)
                records["PHASE"].append(row)
    return records


def second_read_failure_observation(lba=SEQ_LBA):
    """Synthetic cold+warm second-READ-failure observation for judge_two_reads_second_fail()."""
    first = judge.first_sector_with_repeat(lba, SEQ_FIRST_CODE)
    buffer = bytearray(6144)
    buffer[:SECTOR_BYTES] = first
    buffer[judge.EXEC_OFF:judge.EXEC_WINDOW_END_OFF] = bytes([judge.SENTINEL]) * judge.EXEC_WINDOW_BYTES
    result = bytes([5, 5, 0, 0, 0, 0, 0])
    records = {"RUN": [], "HIT": [], "PHASE": []}
    for cycle in ("cold", "warm"):
        records["RUN"].append({"cycle": cycle, "reason": "cd_halt_fail", **halt_fields(),
                               "sp": 0xFF, "mpr": list(EXPECTED_MPR),
                               "result_hex": result.hex(), "buffer_hex": buffer.hex()})
        for step, name in ((10, "cd_data_done"), (20, "cd_second_read")):
            records["HIT"].append({"cycle": cycle, "name": name, "step": step,
                                   "pc": SEQ_SYMBOLS[name], "buffer_head_hex": first[:32].hex()})
        records["PHASE"].append({"cycle": cycle, "scsi_phase": PHASE_DATA_IN,
                                 "load_sector": lba, "load_count": 1})
    return records


class CdLoadExecJudgeTests(unittest.TestCase):
    def assertRejected(self, records, lba=5, count=1):
        with self.assertRaises(ValueError):
            judge.judge_success(records, PAYLOAD, SYMBOLS, lba, count)

    def test_synthetic_success_is_accepted(self):
        judge.judge_success(observation(), PAYLOAD, SYMBOLS, 5, 1)

    def test_halt_missing_fields_rejected(self):
        for key in ("halt_confirmed", "halt_confirmation_steps", "halt_confirmation_required",
                    "halted_after_step", "step"):
            with self.subTest(missing=key):
                records = observation()
                del records["RUN"][1][key]
                self.assertRejected(records)

    def test_halt_63_instructions_rejected(self):
        records = observation()
        for run in records["RUN"]:
            run.update(halt_fields(steps=63), halt_confirmation_required=63)
        self.assertRejected(records)

    def test_halt_required_not_64_rejected(self):
        for required in (63, 32, 0):
            with self.subTest(required=required):
                records = observation()
                records["RUN"][0]["halt_confirmation_required"] = required
                self.assertRejected(records)

    def test_halt_step_accounting_and_invalid_values_rejected(self):
        cases = {"step_not_arrival_plus_steps": lambda r: r.update(step=r["step"] + 1),
                 "arrival_negative": lambda r: r.update(halted_after_step=-1),
                 "arrival_none": lambda r: r.update(halted_after_step=None),
                 "arrival_string": lambda r: r.update(halted_after_step="1000"),
                 "confirmed_string": lambda r: r.update(halt_confirmed="True"),
                 "confirmed_false": lambda r: r.update(halt_confirmed=False)}
        for name, edit in cases.items():
            with self.subTest(case=name):
                records = observation()
                edit(records["RUN"][0])
                self.assertRejected(records)

    def test_missing_scsi_phase_rejected(self):
        for phase in SCSI_SEQUENCE:
            with self.subTest(missing=phase):
                records = observation()
                for cycle in ("cold", "warm"):
                    rows = [r for r in records["PHASE"] if r["cycle"] == cycle]
                    records["PHASE"].remove(next(r for r in rows if r["scsi_phase"] == phase))
                self.assertRejected(records)

    def test_reordered_scsi_phases_rejected(self):
        for i in range(len(SCSI_SEQUENCE) - 1):
            with self.subTest(swap_at=i):
                records = observation()
                rows = [r for r in records["PHASE"] if r["cycle"] == "cold"]
                rows[i], rows[i + 1] = rows[i + 1], rows[i]
                records["PHASE"] = [r for r in records["PHASE"] if r["cycle"] != "cold"] + rows
                self.assertRejected(records)

    def test_wrong_lba_rejected(self):
        records = observation(lba=6)  # emulator saw READ of LBA 6
        self.assertRejected(records, lba=5)  # expected LBA 5
        records = observation(lba=5)
        for row in records["PHASE"]:
            if row["scsi_phase"] == PHASE_DATA_IN:
                row["load_sector"] = 6
        self.assertRejected(records, lba=5)

    def test_wrong_count_rejected(self):
        records = observation(count=2)  # emulator saw READ of 2 sectors
        self.assertRejected(records, count=1)
        self.assertRejected(observation(count=1), count=2)

    def test_judge_failure_requires_full_halt_confirmation(self):
        judge.judge_failure(failure_observation(), 20, 11, SECTOR_BYTES)
        cases = {"steps_63": lambda r: r.update(halt_confirmation_steps=63, halt_confirmation_required=63,
                                                  step=1063),
                 "required_missing": lambda r: r.pop("halt_confirmation_required"),
                 "confirmed_false": lambda r: r.update(halt_confirmed=False)}
        for name, edit in cases.items():
            with self.subTest(case=name):
                records = failure_observation()
                edit(records["RUN"][0])
                with self.assertRaises(ValueError):
                    judge.judge_failure(records, 20, 11, SECTOR_BYTES)

    def test_judge_failure_checks_staging_buffer_consistency(self):
        sector = encode_sector(5, PAYLOAD)
        judge.judge_failure(partial_failure(), 4, 5, 512, sector=sector)
        tail = partial_failure()
        data = bytearray(bytes.fromhex(tail["RUN"][0]["buffer_hex"]))
        data[512] ^= 0x01  # first byte past the transferred prefix must stay sentinel
        tail["RUN"][0]["buffer_hex"] = data.hex()
        with self.assertRaises(ValueError):
            judge.judge_failure(tail, 4, 5, 512, sector=sector)
        prefix = partial_failure()
        data = bytearray(bytes.fromhex(prefix["RUN"][1]["buffer_hex"]))
        data[100] ^= 0x01  # inside the transferred prefix: must equal the requested sector
        prefix["RUN"][1]["buffer_hex"] = data.hex()
        with self.assertRaises(ValueError):
            judge.judge_failure(prefix, 4, 5, 512, sector=sector)


class CdLoadExecSequentialJudgeTests(unittest.TestCase):
    """The two sequential-READ judges on synthetic records: one accepted, each guarantee mutated."""

    def assertTwoReadsRejected(self, records):
        with self.assertRaises(ValueError):
            judge.judge_two_reads(records, SEQ_FIRST_CODE, SEQ_SECOND_CODE, SEQ_LBA, SEQ_SYMBOLS)

    def assertSecondReadFailureRejected(self, records):
        with self.assertRaises(ValueError):
            judge.judge_two_reads_second_fail(records, SEQ_FIRST_CODE, SEQ_LBA, SEQ_SYMBOLS)

    def test_two_reads_observation_is_accepted(self):
        judge.judge_two_reads(two_read_observation(), SEQ_FIRST_CODE, SEQ_SECOND_CODE, SEQ_LBA, SEQ_SYMBOLS)
        repeated = two_read_observation()
        for run in repeated["RUN"]:
            buffer = bytearray(bytes.fromhex(run["buffer_hex"]))
            buffer[7] = 1  # the second sector asks for another READ; only two may happen
            run["buffer_hex"] = buffer.hex()
        judge.judge_two_reads(repeated, SEQ_FIRST_CODE, SEQ_SECOND_CODE, SEQ_LBA, SEQ_SYMBOLS, second_repeat=True)
        with self.assertRaises(ValueError):  # the repeat byte is part of the expected second sector
            judge.judge_two_reads(repeated, SEQ_FIRST_CODE, SEQ_SECOND_CODE, SEQ_LBA, SEQ_SYMBOLS)

    def test_two_reads_requires_cold_and_warm(self):
        for missing in ("cold", "warm"):
            with self.subTest(missing=missing):
                records = two_read_observation()
                records["RUN"] = [run for run in records["RUN"] if run["cycle"] != missing]
                self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_wrong_between_read_head(self):
        second = encode_sector(SEQ_LBA + 1, SEQ_SECOND_CODE)
        cases = {"head": lambda hit: hit.update(buffer_head_hex=second[:32].hex()),
                 "pc": lambda hit: hit.update(pc=hit["pc"] + 1)}
        for name, edit in cases.items():
            with self.subTest(case=name):
                records = two_read_observation()
                for hit in records["HIT"]:
                    if hit["name"] == "cd_second_read":
                        edit(hit)
                self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_out_of_order_hits(self):
        records = two_read_observation()
        for hit in records["HIT"]:
            if hit["name"] == "cd_second_read":
                hit["step"] = 5
        self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_wrong_scsi_trace(self):
        def wrong_second_lba(records):
            [row for row in records["PHASE"] if row["scsi_phase"] == PHASE_DATA_IN][-1]["load_sector"] = SEQ_LBA

        def reordered_second_sequence(records):
            rows = [row for row in records["PHASE"] if row["cycle"] == "cold"]
            start = len(rows) - len(SCSI_SEQUENCE)
            rows[start + 1], rows[start + 2] = rows[start + 2], rows[start + 1]
            records["PHASE"] = [row for row in records["PHASE"] if row["cycle"] != "cold"] + rows

        for name, edit in {"wrong_second_lba": wrong_second_lba,
                           "reordered_second_sequence": reordered_second_sequence}.items():
            with self.subTest(case=name):
                records = two_read_observation()
                edit(records)
                self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_stale_first_sector_prefix(self):
        records = two_read_observation()
        for run in records["RUN"]:
            buffer = bytearray(bytes.fromhex(run["buffer_hex"]))
            buffer[0] ^= 0x01
            run["buffer_hex"] = buffer.hex()
        self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_first_payload_in_exec(self):
        records = two_read_observation()
        for run in records["RUN"]:
            buffer = bytearray(bytes.fromhex(run["buffer_hex"]))
            buffer[judge.EXEC_OFF:judge.EXEC_OFF + len(SEQ_FIRST_CODE)] = SEQ_FIRST_CODE
            run["buffer_hex"] = buffer.hex()
        self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_missing_execution_hit(self):
        for missing in ("payload_entry", "payload_done", "cd_payload_return"):
            with self.subTest(missing=missing):
                records = two_read_observation()
                records["HIT"] = [hit for hit in records["HIT"] if hit["name"] != missing]
                self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_out_of_order_execution(self):
        records = two_read_observation()
        hits = records["HIT"]
        entry = next(i for i, hit in enumerate(hits) if hit["name"] == "payload_entry")
        done = next(i for i, hit in enumerate(hits) if hit["name"] == "payload_done")
        hits[entry], hits[done] = hits[done], hits[entry]
        self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_wrong_marker_tuple(self):
        for index, value in ((4, 0xF7), (6, 0x3C)):
            with self.subTest(index=index):
                records = two_read_observation()
                for run in records["RUN"]:
                    buffer = bytearray(bytes.fromhex(run["buffer_hex"]))
                    buffer[judge.MARK_OFF + index] = value
                    run["buffer_hex"] = buffer.hex()
                self.assertTwoReadsRejected(records)

    def test_two_reads_rejects_truncated_ram_dump(self):
        records = two_read_observation()
        for run in records["RUN"]:
            run["buffer_hex"] = run["buffer_hex"][:2 * (judge.MARK_OFF + 6)]
        self.assertTwoReadsRejected(records)

    def test_second_read_failure_observation_is_accepted(self):
        judge.judge_two_reads_second_fail(second_read_failure_observation(), SEQ_FIRST_CODE, SEQ_LBA, SEQ_SYMBOLS)

    def test_second_read_failure_requires_cold_warm_and_halt_state(self):
        def wrong_mpr(records):
            records["RUN"][1]["mpr"][1] = 0xF7

        cases = {"missing_warm": lambda r: r["RUN"].pop(),
                 "wrong_sp": lambda r: r["RUN"][0].update(sp=0xFE),
                 "wrong_mpr": wrong_mpr}
        for name, edit in cases.items():
            with self.subTest(case=name):
                records = second_read_failure_observation()
                edit(records)
                self.assertSecondReadFailureRejected(records)

    def test_second_read_failure_rejects_buffer_change(self):
        records = second_read_failure_observation()
        for run in records["RUN"]:
            buffer = bytearray(bytes.fromhex(run["buffer_hex"]))
            buffer[0] ^= 0x01
            run["buffer_hex"] = buffer.hex()
        self.assertSecondReadFailureRejected(records)

    def test_second_read_failure_rejects_exec_copy(self):
        records = second_read_failure_observation()
        for run in records["RUN"]:
            buffer = bytearray(bytes.fromhex(run["buffer_hex"]))
            buffer[judge.EXEC_OFF] = 0x00
            run["buffer_hex"] = buffer.hex()
        self.assertSecondReadFailureRejected(records)

    def test_second_read_failure_rejects_extra_data_in(self):
        records = second_read_failure_observation()
        for cycle in ("cold", "warm"):
            records["PHASE"].append({"cycle": cycle, "scsi_phase": PHASE_DATA_IN,
                                     "load_sector": SEQ_LBA + 1, "load_count": 1})
        self.assertSecondReadFailureRejected(records)


if __name__ == "__main__":
    unittest.main()
