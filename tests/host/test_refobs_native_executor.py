"""Host-only tests for the native-core record-stream adapter (Issue #173).

Synthetic record streams only: no core, no emulator, no BIOS and no reference
callee is executed here. The child-failure cases run a tiny local script as the
probe stand-in, never the pinned core.
"""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import native_executor as ne  # noqa: E402
from refobs.contract import EntryState  # noqa: E402

MPR = [0x00, 0xF8, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]


def entry_state(**overrides):
    values = dict(slot=ne.SLOT_1E, entry=0xE000 + 3 * ne.SLOT_1E,
                  a=0, x=0, y=0, p=0x04, sp=0xFF, mpr=tuple(MPR))
    values.update(overrides)
    return EntryState(**values)


def cap(*, instruction_step=True, write_trace=True, return_proof=True,
        max_instructions=64, max_record_bytes=ne.MAX_RECORD_BYTES):
    return ("CAP {\"schema\":\"%s\",\"instruction_step\":%s,\"write_trace\":%s,"
            "\"return_proof\":%s,\"max_instructions\":%d,\"max_record_bytes\":%d}"
            % (ne.NATIVE_SCHEMA, str(instruction_step).lower(),
               str(write_trace).lower(), str(return_proof).lower(),
               max_instructions, max_record_bytes))


def start(**overrides):
    values = dict(pc=ne.GUEST_BASE, sp=0xFF, a=0, x=0, y=0, p=0x04, mpr=MPR)
    values.update(overrides)
    return ("START {\"pc\":%d,\"sp\":%d,\"a\":%d,\"x\":%d,\"y\":%d,\"p\":%d,\"mpr\":%s}"
            % (values["pc"], values["sp"], values["a"], values["x"],
               values["y"], values["p"], values["mpr"]))


def rec(seq, *, pc=0x3E00, sp=0xFF, sp_in=None, a=0, x=0, y=0, p=0x04, mpr=None,
        cycles=4, opcode=0xA9, rts=False, rts_target=None, mpr_changed=False,
        writes=()):
    return ("REC {\"seq\":%d,\"pc\":%d,\"sp\":%d,\"sp_in\":%d,\"a\":%d,\"x\":%d,\"y\":%d,\"p\":%d,"
            "\"mpr\":%s,\"cycles\":%d,\"opcode\":%d,\"rts\":%s,"
            "\"rts_target\":%s,\"mpr_changed\":%s,\"writes\":[%s]}"
            % (seq, pc, sp, sp if sp_in is None else sp_in, a, x, y, p, mpr or MPR, cycles, opcode,
               str(rts).lower(),
               "null" if rts_target is None else str(rts_target),
               str(mpr_changed).lower(), ",".join(writes)))


def write(addr, width=1, value=0x5A, kind="memory"):
    return ("{\"addr\":%s,\"width\":%s,\"value\":%s,\"kind\":\"%s\"}"
            % ("null" if addr is None else addr,
               "null" if width is None else width,
               "null" if value is None else value, kind))


def end(*, status="ok", reason="", instructions=2, cycles=8,
        return_proven=True, return_pc=0x3E08, writes=0,
        allow_start=ne.ALLOW_START, allow_end=ne.ALLOW_END,
        mpr_changed=False, hardware_page_reachable=False):
    return ("END {\"status\":\"%s\",\"reason\":\"%s\",\"instructions\":%d,"
            "\"cycles\":%d,\"return_proven\":%s,\"return_pc\":%s,\"writes\":%d,"
            "\"allow_start\":%d,\"allow_end\":%d,\"mpr_changed\":%s,"
            "\"hardware_page_reachable\":%s}"
            % (status, reason, instructions, cycles,
               str(return_proven).lower(),
               "null" if return_pc is None else return_pc, writes,
               allow_start, allow_end, str(mpr_changed).lower(),
               str(hardware_page_reachable).lower()))


def returned_stream():
    rts = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, rts=True, rts_target=0x3E08, opcode=0x60,
              writes=[write(0x21FE, value=0x07), write(0x21FF, value=0x3E)])
    after = rec(2, pc=0x3E08, sp=0xFF, sp_in=0xFF, cycles=4)
    return "\n".join([cap(), start(), rts, after,
                      end(instructions=2, cycles=8, writes=2,
                          return_proven=True, return_pc=0x3E08)]) + "\n"


class ParseTests(unittest.TestCase):
    def test_normal_bounded_run_maps_to_observation(self):
        run = ne.parse_record_stream(returned_stream())
        self.assertEqual(run.capabilities,
                         ne.Capabilities(instruction_step=True, write_trace=True,
                                         return_proof=True))
        observation = run.to_observation(entry_state())
        self.assertTrue(observation.returned)
        self.assertTrue(observation.return_proven)
        self.assertIsNone(observation.abort)
        self.assertEqual(observation.instructions, 2)
        self.assertEqual(observation.ram_delta, {0x21FE: 0x07, 0x21FF: 0x3E})
        self.assertEqual(observation.exit.sp, 0xFF)
        self.assertEqual(observation.mmio_writes, ())

    def test_over_budget_is_refused(self):
        text = "\n".join([cap(), start(), rec(1, cycles=4),
                          end(status="budget_exhausted", reason="instruction_budget",
                              instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "budget"):
            ne.parse_record_stream(text)

    def test_truncated_record_stream_is_refused(self):
        lines = returned_stream().splitlines()
        with self.assertRaisesRegex(ne.NativeRecordError, "truncated"):
            ne.parse_record_stream("\n".join(lines[:-1]) + "\n")

    def test_missing_return_proof_maps_to_abort(self):
        text = "\n".join([cap(), start(), rec(1, cycles=4),
                          end(status="ok", instructions=1, cycles=4,
                              return_proven=False, return_pc=None)]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertFalse(observation.returned)
        self.assertFalse(observation.return_proven)
        self.assertEqual(observation.abort, ne.ABORT_RETURN_NOT_PROVEN)
        self.assertIsNone(observation.exit)

    def test_write_outside_allowlist_maps_to_abort(self):
        text = "\n".join([cap(), start(),
                          rec(1, cycles=4, writes=[write(0x0000, value=0x33)]),
                          end(status="rejected", reason="write_outside_allowlist",
                              instructions=1, cycles=4, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_WRITE_OUTSIDE)
        self.assertFalse(observation.returned)

    def test_unattributed_write_is_never_a_clean_run(self):
        text = "\n".join([cap(), start(),
                          rec(1, cycles=4,
                               writes=[write(None, width=None, value=None,
                                             kind="unattributed")]),
                          end(status="rejected", reason="write_outside_allowlist",
                              instructions=1, cycles=4, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_WRITE_UNATTRIBUTED)

    def test_vdc_write_maps_to_abort_and_mmio(self):
        text = "\n".join([cap(), start(),
                          rec(1, cycles=4, opcode=0x03,
                               writes=[write(0x0000, value=None, kind="vdc")]),
                          end(status="rejected", reason="write_outside_allowlist",
                              instructions=1, cycles=4, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_VDC_WRITE)
        self.assertEqual(observation.mmio_writes, ((0x0000, 1),))

    def test_self_claimed_return_without_rts_is_refused(self):
        text = "\n".join([cap(), start(), rec(1, cycles=4),
                          end(instructions=1, cycles=4, return_proven=True,
                              return_pc=0x3E08)]) + "\n"
        run = ne.parse_record_stream(text)
        with self.assertRaisesRegex(ne.NativeRecordError, "UNCORROBORATED"):
            run.to_observation(entry_state())

    def test_rts_target_mismatch_is_refused(self):
        rts = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, rts=True, rts_target=0x3E08, opcode=0x60)
        after = rec(2, pc=0x3E09, sp=0xFF, sp_in=0xFF)
        text = "\n".join([cap(), start(), rts, after,
                          end(instructions=2, cycles=8, return_pc=0x3E08)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "UNCORROBORATED"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_capabilities_are_read_not_assumed(self):
        text = "\n".join([cap(return_proof=False), start(),
                          rec(1, cycles=4, rts=True, rts_target=0x3E08, opcode=0x60),
                          rec(2, pc=0x3E08, cycles=4),
                          end(instructions=2, cycles=8, return_pc=0x3E08)]) + "\n"
        run = ne.parse_record_stream(text)
        self.assertFalse(run.capabilities.return_proof)
        with self.assertRaisesRegex(ne.NativeRecordError, ne.ABORT_CAPABILITY):
            run.to_observation(entry_state())

    def test_duplicate_json_key_is_refused(self):
        line = 'REC {"seq":1,"seq":1}'
        text = "\n".join([cap(), start(), line, end(instructions=0, cycles=0,
                                                    return_proven=False,
                                                    return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "duplicate"):
            ne.parse_record_stream(text)

    def test_bool_is_not_an_int(self):
        line = ('REC {"seq":true,"pc":15872,"sp":255,"a":0,"x":0,"y":0,"p":4,'
                '"mpr":[0,248,0,0,0,0,0,0],"cycles":4,"opcode":169,"rts":false,'
                '"rts_target":null,"mpr_changed":false,"writes":[]}')
        text = "\n".join([cap(), start(), line,
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaises(ne.NativeRecordError):
            ne.parse_record_stream(text)

    def test_sequence_gap_is_refused(self):
        text = "\n".join([cap(), start(), rec(1, cycles=4), rec(3, cycles=4),
                          end(instructions=2, cycles=8, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "seq"):
            ne.parse_record_stream(text)

    def test_cycle_total_mismatch_is_refused(self):
        text = "\n".join([cap(), start(), rec(1, cycles=4),
                          end(instructions=1, cycles=5, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "cycle"):
            ne.parse_record_stream(text)

    def test_byte_cap_is_refused(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "byte cap"):
            ne.parse_record_stream(returned_stream(), max_record_bytes=16)

    def widened_allowlist_stream(self):
        rts = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, rts=True, rts_target=0x3E08,
                  opcode=0x60, writes=[write(0x0000, value=0x5A)])
        after = rec(2, pc=0x3E08, sp=0xFF, sp_in=0xFF, cycles=4)
        return "\n".join([cap(), start(), rts, after,
                          end(instructions=2, cycles=8, writes=1,
                              return_proven=True, return_pc=0x3E08,
                              allow_start=0x0000, allow_end=ne.ALLOW_END)]) + "\n"

    def test_requested_allowlist_refuses_a_widened_end_record(self):
        text = self.widened_allowlist_stream()
        # RED (old behaviour): the self-selected END allowlist accepts the $0000
        # write because nothing compares it with what the executor requested.
        self.assertIsNone(ne.parse_record_stream(text).to_observation(entry_state()).abort)
        # GREEN: the requested window is threaded through and the widened END is refused.
        with self.assertRaisesRegex(ne.NativeRecordError, "allowlist"):
            ne.parse_record_stream(text, requested_allow=(ne.ALLOW_START, ne.ALLOW_END))

    def test_requested_budget_refuses_an_inflated_cap(self):
        text = returned_stream().replace('"max_instructions":64', '"max_instructions":1000')
        # RED: without a requested budget the inflated CAP is accepted.
        ne.parse_record_stream(text)
        # GREEN: the requested budget is threaded through and the inflated CAP is refused.
        with self.assertRaisesRegex(ne.NativeRecordError, "budget"):
            ne.parse_record_stream(text, requested_max_instructions=64)

    def test_requested_byte_cap_refuses_an_inflated_cap(self):
        text = returned_stream().replace('"max_record_bytes":%d' % ne.MAX_RECORD_BYTES,
                                         '"max_record_bytes":999999')
        with self.assertRaisesRegex(ne.NativeRecordError, "byte cap"):
            ne.parse_record_stream(text, max_record_bytes=ne.MAX_RECORD_BYTES)

    def test_block_transfer_is_refused(self):
        text = "\n".join([cap(), start(),
                          rec(1, cycles=4, opcode=0x73,
                               writes=[write(0x3E50, value=None, kind="block")]),
                          end(status="rejected", reason="write_outside_allowlist",
                              instructions=1, cycles=4, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_BLOCK_TRANSFER)

    def test_rts_flag_must_match_the_opcode(self):
        text = "\n".join([cap(), start(),
                          rec(1, cycles=4, opcode=0xA9, rts=True, rts_target=0x3E08),
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "rts flag"):
            ne.parse_record_stream(text)

    def test_rejected_status_without_mapped_refusal_is_refused(self):
        text = (returned_stream()
                .replace('"status":"ok"', '"status":"rejected"')
                .replace('"reason":""', '"reason":"opaque"'))
        with self.assertRaisesRegex(ne.NativeRecordError, "without a mapped refusal"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_deep_json_nesting_is_a_record_error(self):
        deep = "[" * 20000 + "]" * 20000
        line = rec(1).replace('"writes":[]', '"writes":' + deep)
        text = "\n".join([cap(), start(), line,
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "nesting"):
            ne.parse_record_stream(text)


class ChildTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.bios = self.tmp / "synthetic-bios.pce"
        self.bios.write_bytes(bytes(256))
        self.cue = self.tmp / "synthetic.cue"
        self.cue.write_text("FILE \"synthetic.bin\" BINARY\n")

    def script(self, body):
        path = self.tmp / "probe.py"
        path.write_text("#!/usr/bin/env python3\n" + body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def test_child_failure_is_a_probe_error(self):
        probe = self.script("import sys\nsys.exit(3)\n")
        executor = ne.NativeProbeExecutor(probe, self.bios, self.cue, budget=8,
                                          timeout_s=10)
        with self.assertRaises(ne.NativeProbeError):
            executor.run()

    def test_missing_probe_is_a_probe_error(self):
        executor = ne.NativeProbeExecutor(self.tmp / "absent", self.bios, self.cue,
                                          budget=8, timeout_s=10)
        with self.assertRaises(ne.NativeProbeError):
            executor.run()

    def test_oversized_child_output_is_refused(self):
        probe = self.script("import sys\nsys.stderr.write('x' * 1000)\n")
        executor = ne.NativeProbeExecutor(probe, self.bios, self.cue, budget=8,
                                          max_record_bytes=256, timeout_s=10)
        with self.assertRaisesRegex(ne.NativeRecordError, "byte cap"):
            executor.run()

    def test_child_timeout_kills_the_probe(self):
        probe = self.script("import time\ntime.sleep(30)\n")
        executor = ne.NativeProbeExecutor(probe, self.bios, self.cue, budget=8,
                                          timeout_s=0.2)
        with self.assertRaisesRegex(ne.NativeProbeError, "timed out"):
            executor.run()

    def test_child_stream_is_parsed_and_mapped(self):
        body = ("import sys\n"
                "for line in (%r, %r, %r, %r, %r):\n"
                "    print(line, file=sys.stderr)\n"
                % (cap(max_instructions=8), start(), rec(1, cycles=4),
                   rec(2, pc=0x3E08, cycles=4),
                   end(instructions=2, cycles=8, return_proven=False,
                       return_pc=None)))
        probe = self.script(body)
        executor = ne.NativeProbeExecutor(probe, self.bios, self.cue, budget=8,
                                          timeout_s=10)
        observation = executor.observe(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_RETURN_NOT_PROVEN)


if __name__ == "__main__":
    unittest.main()
