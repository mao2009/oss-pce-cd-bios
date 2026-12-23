"""Host-only tests for the native-core record-stream adapter (Issue #173).

Synthetic record streams only: no core, no emulator, no BIOS and no reference
callee is executed here. The child-failure cases run a tiny local script as the
probe stand-in, never the pinned core.
"""
import os
import signal
import stat
import sys
import threading
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import native_executor as ne  # noqa: E402
from refobs.contract import EntryState, Limits, Refused  # noqa: E402

MPR = [0x00, 0xF8, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]


_UNSET = object()


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def entry_state(**overrides):
    values = dict(slot=ne.SLOT_1E, entry=0xE000 + 3 * ne.SLOT_1E,
                  a=0, x=0, y=0, p=0x04, sp=0xFF, mpr=tuple(MPR))
    values.update(overrides)
    return EntryState(**values)


def cap(*, instruction_step=True, write_trace=True, return_proof=True,
        write_attribution=False,
        max_instructions=64, max_record_bytes=ne.MAX_RECORD_BYTES):
    return ("CAP {\"schema\":\"%s\",\"instruction_step\":%s,\"write_trace\":%s,"
            "\"return_proof\":%s%s,\"max_instructions\":%d,\"max_record_bytes\":%d}"
            % (ne.NATIVE_SCHEMA, str(instruction_step).lower(),
               str(write_trace).lower(), str(return_proof).lower(),
               ",\"write_attribution\":true" if write_attribution else "",
               max_instructions, max_record_bytes))


def start(**overrides):
    values = dict(pc=ne.GUEST_BASE, sp=0xFF, a=0, x=0, y=0, p=0x04, mpr=MPR)
    values.update(overrides)
    return ("START {\"pc\":%d,\"sp\":%d,\"a\":%d,\"x\":%d,\"y\":%d,\"p\":%d,\"mpr\":%s}"
            % (values["pc"], values["sp"], values["a"], values["x"],
               values["y"], values["p"], values["mpr"]))


def rec(seq, *, pc=0x3E00, sp=0xFF, sp_in=None, a=0, x=0, y=0, p=0x04, mpr=None,
        cycles=4, opcode=0xA9, rts=False, rts_target=None, mpr_changed=False,
        writes=(), mpr_in=None, sentinel=_UNSET):
    return ("REC {\"seq\":%d,\"pc\":%d,\"sp\":%d,\"sp_in\":%d,\"a\":%d,\"x\":%d,\"y\":%d,\"p\":%d,"
            "\"mpr\":%s%s,\"cycles\":%d,\"opcode\":%d,\"rts\":%s,"
            "\"rts_target\":%s,\"mpr_changed\":%s,\"writes\":[%s]%s}"
            % (seq, pc, sp, sp if sp_in is None else sp_in, a, x, y, p, mpr or MPR,
               "" if mpr_in is None else ',"mpr_in":%s' % mpr_in,
               cycles, opcode,
               str(rts).lower(),
               "null" if rts_target is None else str(rts_target),
               str(mpr_changed).lower(), ",".join(writes),
               "" if sentinel is _UNSET else ',"vdc_sentinel":%s' % sentinel))


def write(addr, width=1, value=0x5A, kind="memory", bank=None, region=None,
          origin=None):
    extra = ""
    if bank is not None or region is not None:
        extra += ",\"bank\":%s,\"region\":%s" % (
            "null" if bank is None else bank,
            "null" if region is None else '"%s"' % region)
    if origin is not None:
        extra += ",\"origin\":\"%s\"" % origin
    return ("{\"addr\":%s,\"width\":%s,\"value\":%s,\"kind\":\"%s\"%s}"
            % ("null" if addr is None else addr,
               "null" if width is None else width,
               "null" if value is None else value, kind, extra))


def vdc_sentinel(register, before, after):
    return '{"register":%d,"before":%d,"after":%d}' % (register, before, after)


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
        self.assertEqual(observation.return_kind, ne.RETURN_PROOF_RTS)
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

    def test_pre_blocked_vdc_write_maps_to_abort_and_mmio(self):
        # The probe refuses ST0/ST1/ST2 before execution: one zero-cycle vdc
        # record is the pre-block FACT and the sentinel is the separate
        # state-unchanged CONFIRMATION.
        text = "\n".join([cap(), start(),
                          rec(1, cycles=0, opcode=0x03,
                              writes=[write(0x0000, value=None, kind="vdc", origin="vdc")],
                              sentinel=vdc_sentinel(0, 0x05, 0x05)),
                          end(status="rejected", reason=ne.REASON_VDC_WRITE_BLOCKED,
                              instructions=1, cycles=0, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        run = ne.parse_record_stream(text)
        self.assertEqual(run.records[0].vdc_sentinel, ne.VdcSentinel(0, 0x05, 0x05))
        self.assertTrue(run.records[0].vdc_sentinel.unchanged)
        observation = run.to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_VDC_WRITE)
        self.assertEqual(observation.mmio_writes, ((0x0000, 1),))

    def test_pre_blocked_vdc_reason_without_sentinel_is_not_proof(self):
        # An unreadable sentinel is absent, not a -1 that equals another -1:
        # the reason must not claim the state is unchanged without it.
        text = "\n".join([cap(), start(),
                          rec(1, cycles=0, opcode=0x03,
                              writes=[write(0x0000, value=None, kind="vdc", origin="vdc")],
                              sentinel="null"),
                          end(status="rejected", reason=ne.REASON_VDC_WRITE_BLOCKED,
                              instructions=1, cycles=0, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "without a sentinel"):
            ne.parse_record_stream(text)

    def test_pre_blocked_vdc_with_changed_sentinel_is_refused(self):
        text = "\n".join([cap(), start(),
                          rec(1, cycles=0, opcode=0x13,
                              writes=[write(0x0002, value=None, kind="vdc", origin="vdc")],
                              sentinel=vdc_sentinel(0x10, 0x1234, 0x127F)),
                          end(status="rejected", reason=ne.REASON_VDC_WRITE_BLOCKED,
                              instructions=1, cycles=0, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "unchanged VDC state"):
            ne.parse_record_stream(text)

    def test_unmeasured_vdc_is_a_pre_block_without_confirmation(self):
        # The opcode still was not executed, so the VDC abort stands, but the
        # sentinel is explicitly unmeasured: no unchanged-state claim.
        text = "\n".join([cap(), start(),
                          rec(1, cycles=0, opcode=0x23,
                              writes=[write(0x0003, value=None, kind="vdc", origin="vdc")],
                              sentinel="null"),
                          end(status="rejected", reason=ne.REASON_VDC_WRITE_UNMEASURED,
                              instructions=1, cycles=0, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        run = ne.parse_record_stream(text)
        self.assertIsNone(run.records[0].vdc_sentinel)
        observation = run.to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_VDC_WRITE)

    def test_unmeasured_vdc_reason_with_a_sentinel_is_refused(self):
        text = "\n".join([cap(), start(),
                          rec(1, cycles=0, opcode=0x03,
                              writes=[write(0x0000, value=None, kind="vdc", origin="vdc")],
                              sentinel=vdc_sentinel(0, 0x05, 0x05)),
                          end(status="rejected", reason=ne.REASON_VDC_WRITE_UNMEASURED,
                              instructions=1, cycles=0, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "unmeasured VDC sentinel"):
            ne.parse_record_stream(text)

    def test_vdc_side_effect_claim_needs_a_changed_sentinel(self):
        text = "\n".join([cap(), start(),
                          rec(1, cycles=0, opcode=0x03,
                              writes=[write(0x0000, value=None, kind="vdc", origin="vdc")],
                              sentinel=vdc_sentinel(0, 0x05, 0x05)),
                          end(status="rejected", reason=ne.REASON_VDC_SIDE_EFFECT,
                              instructions=1, cycles=0, return_proven=False,
                              return_pc=None, writes=1)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "side effect"):
            ne.parse_record_stream(text)

    def test_pre_blocked_vdc_reason_without_the_record_is_refused(self):
        text = "\n".join([cap(), start(), rec(1, cycles=0),
                          end(status="rejected", reason=ne.REASON_VDC_WRITE_BLOCKED,
                              instructions=1, cycles=0, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "pre-blocked VDC"):
            ne.parse_record_stream(text)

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


class NativeAttributionTests(unittest.TestCase):
    """Physical-bank, target-class and write-origin attribution (Issue #1306)."""

    def single(self, writes, *, mpr=MPR, mpr_in=None, mpr_changed=False,
               opcode=0xA9, allow=(ne.ALLOW_START, ne.ALLOW_END), **end_kwargs):
        record = rec(1, mpr=mpr, mpr_in=mpr if mpr_in is None else mpr_in,
                     writes=writes, mpr_changed=mpr_changed, opcode=opcode)
        values = dict(instructions=1, cycles=4, writes=len(writes),
                      return_proven=False, return_pc=None,
                      allow_start=allow[0], allow_end=allow[1])
        values.update(end_kwargs)
        return "\n".join([cap(write_attribution=True), start(), record,
                          end(**values)]) + "\n"

    def returned(self, writes):
        rts = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, rts=True, rts_target=0x3E08,
                  opcode=0x60, mpr_in=MPR, writes=writes)
        after = rec(2, pc=0x3E08, sp=0xFF, sp_in=0xFF, cycles=4, mpr_in=MPR)
        return "\n".join([cap(write_attribution=True), start(), rts, after,
                          end(instructions=2, cycles=8, writes=len(writes),
                              return_proven=True, return_pc=0x3E08)]) + "\n"

    def test_attribution_capability_requires_mpr_in(self):
        text = "\n".join([cap(write_attribution=True), start(), rec(1),
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "mpr_in"):
            ne.parse_record_stream(text)

    def test_attribution_capability_requires_an_origin(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "origin"):
            ne.parse_record_stream(self.single(
                [write(0x3E50, bank=0xF8, region="wram")]))

    def test_memory_write_requires_bank_and_region(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "bank"):
            ne.parse_record_stream(self.single([write(0x3E50, origin="cpu")]))

    def test_bank_and_region_are_given_together(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "together"):
            ne.parse_record_stream(self.single(
                [write(0x3E50, bank=0xF8, origin="cpu")]))

    def test_malformed_mpr_in_is_refused(self):
        text = "\n".join([cap(write_attribution=True), start(),
                          rec(1, mpr_in=[0, 0xF8]),
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "MPR"):
            ne.parse_record_stream(text)

    def test_unknown_origin_vocabulary_is_refused(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "origin"):
            ne.parse_record_stream(self.single(
                [write(0x3E50, bank=0xF8, region="wram", origin="dma")]))

    def test_stack_write_is_classified_stack(self):
        run = ne.parse_record_stream(self.returned(
            [write(0x21FE, value=0x07, bank=0xF8, region="wram", origin="cpu")]))
        (item,) = run.attributions()
        self.assertEqual((item.bank, item.region, item.target, item.origin),
                         (0xF8, "wram", "stack", "cpu"))
        self.assertIsNone(run.to_observation(entry_state()).abort)

    def test_zero_page_and_work_ram_are_distinguished(self):
        run = ne.parse_record_stream(self.single([
            write(0x2010, value=0x01, bank=0xF8, region="wram", origin="cpu"),
            write(0x3E50, value=0x02, bank=0xF8, region="wram", origin="cpu")],
            mpr=[0xF8, 0xF8, 0, 0, 0, 0, 0, 0]))
        self.assertEqual([item.target for item in run.attributions()],
                         ["zero_page", "ram"])

    def test_huc6280_zero_page_is_the_page_one_window(self):
        # The CPU's zero page is $2000-$20FF (page 1 when MPR1 maps work RAM),
        # not the $0000-$00FF window at the bottom of the logical space.
        run = ne.parse_record_stream(self.single([
            write(0x2000, value=0x01, bank=0xF8, region="wram", origin="cpu"),
            write(0x2010, value=0x02, bank=0xF8, region="wram", origin="cpu"),
            write(0x20FF, value=0x03, bank=0xF8, region="wram", origin="cpu")],
            mpr=[0xF8, 0xF8, 0, 0, 0, 0, 0, 0]))
        self.assertEqual([item.target for item in run.attributions()],
                         ["zero_page", "zero_page", "zero_page"])

    def test_mpr0_window_is_work_ram_not_zero_page(self):
        # $0000-$1FFF is whatever MPR0 maps, never the HuC6280 zero page.
        run = ne.parse_record_stream(self.single([
            write(0x0000, value=0x01, bank=0xF8, region="wram", origin="cpu"),
            write(0x00FF, value=0x02, bank=0xF8, region="wram", origin="cpu"),
            write(0x1FFF, value=0x03, bank=0xF8, region="wram", origin="cpu")],
            mpr=[0xF8, 0xF8, 0, 0, 0, 0, 0, 0],
            allow=(0x0000, ne.ALLOW_END)))
        self.assertEqual([item.target for item in run.attributions()],
                         ["ram", "ram", "ram"])

    def test_page_one_classification_boundaries(self):
        cases = ((0x2000, "zero_page"), (0x20FF, "zero_page"),
                 (0x2100, "stack"), (0x21FF, "stack"),
                 (0x2200, "ram"), (0x3FFF, "ram"))
        run = ne.parse_record_stream(self.single(
            [write(addr, value=0x01, bank=0xF8, region="wram", origin="cpu")
             for addr, _target in cases]))
        self.assertEqual([item.target for item in run.attributions()],
                         [target for _addr, target in cases])

    def test_zero_page_bank_disagreeing_with_mpr_is_a_record_error(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "bank disagrees"):
            ne.parse_record_stream(self.single(
                [write(0x2000, bank=0xF7, region="backup_ram", origin="cpu")],
                mpr=[0xF8, 0xF8, 0, 0, 0, 0, 0, 0])).to_observation(entry_state())

    def test_zero_page_write_on_a_changed_page_is_refused(self):
        text = "\n".join([
            cap(), start(),
            rec(1, mpr=[0xF8, 0x00, 0, 0, 0, 0, 0, 0],
                mpr_in=[0xF8, 0xF8, 0, 0, 0, 0, 0, 0],
                writes=[write(0x2000, value=0x11)]),
            end(instructions=1, cycles=4, writes=1, return_proven=False,
                return_pc=None)]) + "\n"
        run = ne.parse_record_stream(text)
        self.assertEqual(run.attributions()[0].target, "ambiguous")
        self.assertEqual(run.to_observation(entry_state()).abort,
                         ne.ABORT_MPR_CHANGED)

    def test_interrupt_origin_is_accepted_on_the_stack(self):
        run = ne.parse_record_stream(self.returned(
            [write(0x21FE, value=0x07, bank=0xF8, region="wram",
                   origin="interrupt")]))
        (item,) = run.attributions()
        self.assertEqual((item.target, item.origin), ("stack", "interrupt"))
        self.assertIsNone(run.to_observation(entry_state()).abort)

    def test_unknown_origin_is_refused(self):
        observation = ne.parse_record_stream(self.single(
            [write(0x3E50, bank=0xF8, region="wram", origin="unknown")]
        )).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_WRITE_UNATTRIBUTED)

    def test_block_origin_memory_write_is_refused(self):
        observation = ne.parse_record_stream(self.single(
            [write(0x3E50, bank=0xF8, region="wram", origin="block")],
            opcode=0x73)).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_BLOCK_TRANSFER)

    def test_vdc_origin_is_refused_as_vdc(self):
        observation = ne.parse_record_stream(self.single(
            [write(0x0000, value=None, kind="vdc", origin="vdc")]
        )).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_VDC_WRITE)

    def test_hardware_region_is_refused_as_hardware_page(self):
        text = self.single(
            [write(0x3E50, bank=0xFF, region="hardware", origin="cpu")],
            mpr=[0x00, 0xFF, 0, 0, 0, 0, 0, 0], mpr_changed=True,
            hardware_page_reachable=True)
        run = ne.parse_record_stream(text)
        self.assertEqual(run.attributions()[0].target, "hardware_page")
        self.assertEqual(run.to_observation(entry_state()).abort,
                         ne.ABORT_HARDWARE_PAGE)

    def test_unmapped_region_is_refused(self):
        # mpr_changed is off only to isolate the write classifier from the
        # earlier MPR_CHANGED rule (which this mapping change would also hit).
        text = self.single(
            [write(0x3E50, bank=0x88, region="unused", origin="cpu")],
            mpr=[0x00, 0x88, 0, 0, 0, 0, 0, 0])
        run = ne.parse_record_stream(text)
        self.assertEqual(run.attributions()[0].target, "unmapped")
        self.assertEqual(run.to_observation(entry_state()).abort,
                         ne.ABORT_WRITE_UNATTRIBUTED)

    def test_backup_ram_region_is_refused(self):
        text = self.single(
            [write(0x3E50, bank=0xF7, region="backup_ram", origin="cpu")],
            mpr=[0x00, 0xF7, 0, 0, 0, 0, 0, 0], mpr_changed=True)
        self.assertEqual(ne.parse_record_stream(text).to_observation(
            entry_state()).abort, ne.ABORT_BRAM_UNGUARDED)

    def test_bank_disagreeing_with_mpr_is_a_record_error(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "bank disagrees"):
            ne.parse_record_stream(self.single(
                [write(0x3E50, bank=0xF7, region="backup_ram", origin="cpu")]
            )).to_observation(entry_state())

    def test_changed_page_is_refused_even_without_the_mpr_changed_flag(self):
        text = "\n".join([
            cap(), start(),
            rec(1, mpr=[0x00, 0x00, 0, 0, 0, 0, 0, 0],
                mpr_in=[0x00, 0xF8, 0, 0, 0, 0, 0, 0],
                writes=[write(0x3E50, value=0x11)]),
            end(instructions=1, cycles=4, writes=1, return_proven=False,
                return_pc=None)]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_MPR_CHANGED)

    def test_mpr_in_with_the_hardware_page_is_a_hardware_refusal(self):
        text = "\n".join([
            cap(), start(),
            rec(1, mpr=[0x00, 0xF8, 0, 0, 0, 0, 0, 0],
                mpr_in=[0x00, 0xFF, 0, 0, 0, 0, 0, 0]),
            end(instructions=1, cycles=4, return_proven=False, return_pc=None)]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_HARDWARE_PAGE)

    def test_legacy_stream_keeps_the_previous_resolution(self):
        # Without attribution fields the adapter still resolves the bank from
        # the post-instruction MPR, exactly as before this change.
        run = ne.parse_record_stream(returned_stream())
        self.assertEqual([item.target for item in run.attributions()], ["ram", "ram"])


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

    # -- documented exit-code contract (native_executor_probe.cpp) --------

    def executor_for(self, script):
        return ne.NativeProbeExecutor(script, self.bios, self.cue, budget=8,
                                      timeout_s=10)

    def exiting_script(self, stream, code):
        return self.script(
            "import sys\n"
            "for line in %r.splitlines():\n"
            "    print(line, file=sys.stderr)\n"
            "sys.exit(%d)\n" % (stream, code))

    def sigalrm_script(self, stream):
        return self.script(
            "import signal, sys\n"
            "for line in %r.splitlines():\n"
            "    print(line, file=sys.stderr)\n"
            "signal.signal(signal.SIGALRM, signal.SIG_DFL)\n"
            "signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})\n"
            "signal.raise_signal(signal.SIGALRM)\n" % stream)

    def terminal_stream(self, status, reason):
        return plain_stream(8, 8).replace(
            '"status":"ok"', '"status":"%s"' % status).replace(
            '"reason":""', '"reason":"%s"' % reason)

    def test_exit_zero_with_ok_end_is_a_normal_run(self):
        run = self.executor_for(self.exiting_script(plain_stream(8, 8), 0)).run()
        self.assertEqual(run.executed, 8)
        self.assertEqual(run.end.status, "ok")

    def test_exit_six_with_budget_end_is_refused_as_budget(self):
        stream = self.terminal_stream("budget_exhausted", "instruction_budget")
        with self.assertRaisesRegex(ne.NativeRecordError, "budget"):
            self.executor_for(self.exiting_script(stream, 6)).run()

    def test_exit_seven_with_output_end_is_refused_as_output_cap(self):
        stream = self.terminal_stream("output_cap", "write_cap")
        with self.assertRaisesRegex(ne.NativeRecordError, "output cap"):
            self.executor_for(self.exiting_script(stream, 7)).run()

    def test_exit_six_with_ok_end_is_a_contradiction(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "contradicts"):
            self.executor_for(self.exiting_script(plain_stream(8, 8), 6)).run()

    def test_exit_seven_with_ok_end_is_a_contradiction(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "contradicts"):
            self.executor_for(self.exiting_script(plain_stream(8, 8), 7)).run()

    def test_exit_six_with_output_end_is_a_contradiction(self):
        stream = self.terminal_stream("output_cap", "write_cap")
        with self.assertRaisesRegex(ne.NativeRecordError, "contradicts"):
            self.executor_for(self.exiting_script(stream, 6)).run()

    def test_sigalrm_with_ok_end_is_a_timeout(self):
        probe = self.sigalrm_script(plain_stream(8, 8))
        with self.assertRaises(ne.NativeProbeTimeout) as caught:
            self.executor_for(probe).run()
        self.assertEqual(caught.exception.reason, "child_sigalrm")

    def test_abnormal_exit_with_return_proven_stream_is_a_probe_error(self):
        stream = returned_stream().replace('"max_instructions":64',
                                           '"max_instructions":8')
        with self.assertRaises(ne.NativeProbeError):
            self.executor_for(self.exiting_script(stream, 3)).run()

    def test_terminal_exit_with_missing_end_is_refused(self):
        truncated = "\n".join(plain_stream(8, 8).splitlines()[:-1]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "truncated"):
            self.executor_for(self.exiting_script(truncated, 6)).run()

    def test_terminal_exit_with_contradictory_end_is_refused(self):
        stream = plain_stream(8, 8).replace('"instructions":8', '"instructions":7')
        with self.assertRaisesRegex(ne.NativeRecordError, "instruction count"):
            self.executor_for(self.exiting_script(stream, 6)).run()

    def test_terminal_exit_with_empty_stream_is_a_probe_error(self):
        with self.assertRaises(ne.NativeProbeError):
            self.executor_for(self.exiting_script("", 6)).run()


if __name__ == "__main__":
    unittest.main()


def plain_stream(count, cap_max):
    """``count`` ordinary records under a CAP advertising ``cap_max``."""
    records = [rec(seq, cycles=4) for seq in range(1, count + 1)]
    return "\n".join([cap(max_instructions=cap_max), start(), *records,
                      end(instructions=count, cycles=4 * count,
                          return_proven=False, return_pc=None)]) + "\n"


class NativeBudgetBoundaryTests(unittest.TestCase):
    """The one-instruction charge refuses the next instruction at the limit."""

    def charge_run(self, count, limit):
        from refobs.budget import Budget
        from refobs.contract import Limits, Refused
        run = ne.parse_record_stream(plain_stream(count, count))
        budget = Budget(Limits(max_instructions=limit))
        budget.start()
        try:
            executed = run.charge(budget.charge)
        except Refused as exc:
            return exc.code, budget.instructions
        return executed, budget.instructions

    def test_exactly_limit_minus_one(self):
        self.assertEqual(self.charge_run(3, 4), (3, 3))

    def test_exactly_limit(self):
        self.assertEqual(self.charge_run(4, 4), (4, 4))

    def test_limit_plus_one_is_refused_before_the_extra_instruction(self):
        self.assertEqual(self.charge_run(5, 4), ("BUDGET_INSTRUCTIONS", 4))

    def test_parser_refuses_a_stream_wider_than_the_requested_budget(self):
        for count, refused in ((3, False), (4, False), (5, True)):
            with self.subTest(count=count):
                text = plain_stream(count, 4)
                if refused:
                    with self.assertRaisesRegex(ne.NativeRecordError, "seq|budget"):
                        ne.parse_record_stream(text, requested_max_instructions=4)
                else:
                    run = ne.parse_record_stream(text, requested_max_instructions=4)
                    self.assertEqual(run.executed, count)

    def test_observation_count_comes_from_the_record_boundary(self):
        run = ne.parse_record_stream(plain_stream(3, 4))
        self.assertEqual(run.executed, 3)
        self.assertEqual(run.to_observation(entry_state(sp=0xFF)).instructions, 3)

    def test_bram_mapped_record_is_refused(self):
        bram_mpr = [0xF7, 0xF8, 0, 0, 0, 0, 0, 0]
        text = "\n".join([
            cap(), start(mpr=bram_mpr),
            rec(1, mpr=bram_mpr, writes=[write(0x0000, value=0x5A)]),
            end(status="rejected", reason="write_outside_allowlist", instructions=1,
                cycles=4, return_proven=False, return_pc=None, writes=1),
        ]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(
            entry_state(mpr=tuple(bram_mpr)))
        self.assertEqual(observation.abort, ne.ABORT_BRAM_UNGUARDED)
        self.assertFalse(observation.returned)

    def test_write_span_must_fit_inside_the_allowlist(self):
        text = "\n".join([
            cap(), start(),
            rec(1, cycles=4, writes=[write(0x3FFF, width=2, value=0x5A)]),
            end(status="rejected", reason="write_outside_allowlist", instructions=1,
                cycles=4, return_proven=False, return_pc=None, writes=1),
        ]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_WRITE_OUTSIDE)

    def test_records_after_the_post_rts_instruction_are_a_partial_run(self):
        rts = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, rts=True, rts_target=0x3E08,
                  opcode=0x60)
        after = rec(2, pc=0x3E08, sp=0xFF, sp_in=0xFF, cycles=4)
        extra = rec(3, pc=0x3E08, sp=0xFF, sp_in=0xFF, cycles=4)
        text = "\n".join([cap(), start(), rts, after, extra,
                          end(instructions=3, cycles=12, return_proven=True,
                              return_pc=0x3E08)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "records continue"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_rts_must_restore_the_entry_stack(self):
        rts = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, rts=True, rts_target=0x3E08,
                  opcode=0x60)
        after = rec(2, pc=0x3E08, sp=0xFF, sp_in=0xFF, cycles=4)
        text = "\n".join([cap(), start(sp=0xFE), rts, after,
                          end(instructions=2, cycles=8, return_proven=True,
                              return_pc=0x3E08)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "restore the entry stack"):
            ne.parse_record_stream(text).to_observation(entry_state(sp=0xFE))

    def test_rti_is_reported_as_unknown_not_proven(self):
        rti = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, opcode=0x40)
        text = "\n".join([cap(), start(), rti,
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        run = ne.parse_record_stream(text)
        self.assertEqual(run.return_proof_kind, ne.RETURN_PROOF_UNKNOWN)
        observation = run.to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_RETURN_NOT_PROVEN)
        self.assertFalse(observation.returned)
        self.assertIsNone(observation.return_kind)


class NativeEnvelopeTests(unittest.TestCase):
    """The native record stream behind the formal permit/envelope path."""

    SLOT = ne.SLOT_1E
    ENTRY = 0xE000 + 3 * ne.SLOT_1E
    ROM = "a" * 64
    ENVIRONMENT = "native-host-test"

    def setUp(self):
        from refobs import authority, envelope, isolation, permit, runner

        self.authority = authority
        self.envelope = envelope
        self.isolation = isolation
        self.permit = permit
        self.runner = runner
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.original = self.tmp / "save.bram"
        self.working = self.tmp / "run.bram"
        self.original.write_bytes(b"0123456789")
        self.working.write_bytes(b"0123456789")
        self.digest = isolation.sha256_file(self.working)
        self.clock = FakeClock()
        self.entry = entry_state(sp=0x21FF)
        self.limits = Limits(max_instructions=8)
        self.bios = self.tmp / "synthetic-bios.pce"
        self.bios.write_bytes(bytes(256))
        self.rom = isolation.sha256_file(self.bios)
        self.cue = self.tmp / "synthetic.cue"
        self.cue.write_text('FILE "synthetic.bin" BINARY\n')

    def limits_type(self, **overrides):
        values = dict(max_calls=1, max_instructions=8, max_seconds=30.0)
        values.update(overrides)
        return Limits(**values)

    def script(self, body):
        path = self.tmp / "probe.py"
        path.write_text("#!/usr/bin/env python3\n" + body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def stream_script(self, stream):
        return self.script(
            "import sys\n"
            "for line in %r.splitlines():\n"
            "    print(line, file=sys.stderr)\n" % stream
        )

    def returning_script(self):
        return self.stream_script(returned_stream().replace(
            '"max_instructions":64', '"max_instructions":8'))

    def monitored_script(self, sentinel):
        stream = returned_stream().replace('"max_instructions":64',
                                           '"max_instructions":8')
        return self.script(
            "import sys\n"
            "open(%r, 'w').write('launched')\n" % str(sentinel)
            + "for line in %r.splitlines():\n"
              "    print(line, file=sys.stderr)\n" % stream
        )

    def native(self, probe=None, *, budget=8):
        probe = probe or ne.NativeProbeExecutor(
            self.returning_script(), self.bios, self.cue, budget=budget,
            timeout_s=30)
        return ne.NativeObservationExecutor(probe)

    def fresh_envelope(self, native, *, limits=None, policy=None,
                       process_isolation=None, isolation_guard=None, ledger=None,
                       rom=None):
        from refobs import authority, envelope, isolation, permit, runner

        limits = limits or self.limits
        clock = self.clock
        rom = rom or self.rom
        ledger = ledger or permit.PermitLedger(
            now=clock,
            expected_rom_sha256=rom,
            expected_bram_image_sha256=self.digest,
            expected_environment_id=self.ENVIRONMENT,
        )
        approval = permit.ObservationApproval(
            approval_id="native-approval-%s" % id(ledger),
            slot=self.SLOT,
            entry=self.ENTRY,
            run_id="run-1",
            rom_sha256=rom,
            bram_image_sha256=self.digest,
            limits=limits,
            not_after=clock.now + 30.0,
            save_data_protected=True,
            environment_id=self.ENVIRONMENT,
        )
        policy = policy or runner.SafetyPolicy(ledger, approval, clock=clock)
        binding = authority.ExecutionBinding(
            slot=self.SLOT,
            entry=self.ENTRY,
            run_id="run-1",
            rom_sha256=rom,
            bram_image_sha256=self.digest,
            environment_id=self.ENVIRONMENT,
        )
        guard = isolation_guard or isolation.BramIsolation(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        consumed = []

        def consume(value, **binding_values):
            consumed.append(value)
            ledger.consume(value, **binding_values)

        values = dict(
            policy=policy,
            authority=_TestDoubleAuthority(),
            isolation=guard,
            permit_binding=authority.PermitBindingCheck(now=clock),
            consume=consume,
            clock=clock,
        )
        if process_isolation is not None:
            values["process_isolation"] = process_isolation
        environment = envelope.ExecutionEnvelope(**values)
        return environment, binding, ledger

    def run_native(self, native, **overrides):
        environment, binding, ledger = self.fresh_envelope(native, **overrides)
        return environment.run(
            binding=binding,
            limits=overrides.get("limits") or self.limits,
            state=self.entry,
            executor=native,
        )

    def test_native_marker_is_the_explicit_sentinel(self):
        from refobs import executors
        self.assertEqual(executors.classify_executor(self.native()), executors.NATIVE)

    def test_envelope_runs_a_valid_native_observation(self):
        outcome = self.run_native(self.native())
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.report["returned"])
        self.assertTrue(outcome.report["return_proven"])
        self.assertEqual(outcome.report["instructions"], 2)

    def test_envelope_refuses_an_unmarked_native_probe(self):
        probe = ne.NativeProbeExecutor(
            self.returning_script(), self.bios, self.cue, budget=8, timeout_s=30)
        outcome = self.run_native(probe)
        self.assertEqual(outcome.abort, "EXECUTOR_UNMARKED")

    def test_envelope_refuses_the_generic_process_boundary(self):
        from refobs import process_isolation as pi
        outcome = self.run_native(self.native(), process_isolation=pi.ProcessIsolation())
        self.assertEqual(outcome.abort, "NATIVE_PROCESS_ISOLATION_UNSUPPORTED")

    def test_budget_must_match_the_permit(self):
        native = self.native(budget=9)
        outcome = self.run_native(native)
        self.assertEqual(outcome.abort, "NATIVE_BUDGET_MISMATCH")

    def test_entry_mapping_is_checked_before_the_native_run(self):
        self.entry = entry_state(sp=0x21FF, mpr=(0xF7, 0xF8, 0, 0, 0, 0, 0, 0))
        outcome = self.run_native(self.native())
        self.assertEqual(outcome.abort, ne.ABORT_BRAM_UNGUARDED)

    def test_unreachable_stack_pointer_is_refused(self):
        self.entry = entry_state(sp=0x3000)
        outcome = self.run_native(self.native())
        self.assertEqual(outcome.abort, "SP_OUT_OF_WINDOW")

    def test_supported_entry_is_exact(self):
        self.entry = entry_state(sp=0x2100)
        outcome = self.run_native(self.native())
        self.assertEqual(outcome.abort, ne.ABORT_ENTRY_UNSUPPORTED)

    def test_rom_digest_must_match_the_permit(self):
        # Both images are registered synthetic fixtures, but the permit names
        # the 256-byte one while the probe is handed the 256 KiB one.
        other = self.tmp / "other-bios.pce"
        other.write_bytes(bytes(256 * 1024))
        probe = ne.NativeProbeExecutor(
            self.returning_script(), other, self.cue, budget=8, timeout_s=30)
        outcome = self.run_native(ne.NativeObservationExecutor(probe))
        self.assertEqual(outcome.abort, ne.ABORT_ROM_MISMATCH)
        self.assertFalse(outcome.report["returned"])

    def test_permit_digest_matching_a_non_synthetic_input_is_refused(self):
        # The permit, binding and approval all name this file's digest, yet it
        # is not a registered synthetic image: digest equality never confers
        # synthetic provenance.
        other = self.tmp / "non-synthetic.pce"
        other.write_bytes(b"\x01" * 256)
        digest = self.isolation.sha256_file(other)
        probe = ne.NativeProbeExecutor(
            self.returning_script(), other, self.cue, budget=8, timeout_s=30)
        outcome = self.run_native(ne.NativeObservationExecutor(probe), rom=digest)
        self.assertEqual(outcome.abort, ne.ABORT_INPUT_NOT_SYNTHETIC)
        self.assertFalse(outcome.report["returned"])

    def test_missing_permit_is_refused(self):
        native = self.native()
        with self.assertRaises(Refused) as caught:
            native(None, lambda count=1: None, self.entry, self.limits)
        self.assertEqual(caught.exception.code, "PERMIT_MALFORMED")

    def test_missing_executor_identity_is_refused(self):
        native = self.native()
        native._refobs_executor_id = None
        outcome = self.run_native(native)
        self.assertEqual(outcome.abort, "EXECUTOR_IDENTITY_MISSING")

    def test_malformed_executor_identity_is_refused(self):
        native = self.native()
        native._refobs_executor_id = "not a token!"
        outcome = self.run_native(native)
        self.assertEqual(outcome.abort, "EXECUTOR_IDENTITY_MISSING")

    def test_mismatched_executor_identity_is_refused(self):
        native = self.native()
        native._refobs_executor_id = "native-probe:other"
        outcome = self.run_native(native)
        self.assertEqual(outcome.abort, "EXECUTOR_IDENTITY_MISMATCH")

    def test_spoofed_native_kind_is_unmarked(self):
        class Spoof:
            _refobs_executor_kind = "NATIVE"
            _refobs_executor_id = ne.NATIVE_EXECUTOR_ID

            def __call__(self, *args, **kwargs):
                raise AssertionError("must not run")

        outcome = self.run_native(Spoof())
        self.assertEqual(outcome.abort, "EXECUTOR_UNMARKED")

    def test_native_sentinel_on_a_foreign_type_is_unmarked(self):
        from refobs import executors

        class Spoof:
            _refobs_executor_kind = executors.NATIVE_EXECUTOR
            _refobs_executor_id = ne.NATIVE_EXECUTOR_ID

            def __call__(self, *args, **kwargs):
                raise AssertionError("must not run")

        outcome = self.run_native(Spoof())
        self.assertEqual(outcome.abort, "EXECUTOR_UNMARKED")

    def test_process_isolation_refuses_the_native_marker(self):
        from refobs import process_isolation as pi
        outcome = pi.ProcessIsolation().run(
            executor=self.native(), state=self.entry, limits=self.limits)
        self.assertEqual(outcome.abort, "NATIVE_PROCESS_ISOLATION_UNSUPPORTED")

    def test_identity_is_a_stable_asserted_token(self):
        from refobs.executors import executor_identity
        self.assertEqual(executor_identity(self.native()), ne.NATIVE_EXECUTOR_ID)
        self.assertEqual(ne.NATIVE_EXECUTOR_ID, "native-probe:geargrafx")

    def test_uncharged_native_count_is_a_mismatch(self):
        outcome = self.run_native_with_uncharged(self.native())
        self.assertEqual(outcome.abort, "INSTRUCTION_CHARGE_MISMATCH")

    def run_native_with_uncharged(self, native):
        from refobs import permit, runner

        ledger = permit.PermitLedger(
            now=self.clock,
            expected_rom_sha256=self.rom,
            expected_bram_image_sha256=self.digest,
            expected_environment_id=self.ENVIRONMENT,
        )

        class UnchargedPolicy(runner.SafetyPolicy):
            def charge(self, instructions=1):
                return None

        approval = permit.ObservationApproval(
            approval_id="uncharged-approval",
            slot=self.SLOT,
            entry=self.ENTRY,
            run_id="run-1",
            rom_sha256=self.rom,
            bram_image_sha256=self.digest,
            limits=self.limits,
            not_after=self.clock.now + 30.0,
            save_data_protected=True,
            environment_id=self.ENVIRONMENT,
        )
        policy = UnchargedPolicy(ledger, approval, clock=self.clock)
        environment, binding, _ = self.fresh_envelope(
            native, policy=policy, ledger=ledger)
        return environment.run(
            binding=binding, limits=self.limits, state=self.entry, executor=native)

    def test_hard_deadline_stops_a_slow_native_probe(self):
        probe = ne.NativeProbeExecutor(
            self.script("import time\ntime.sleep(30)\n"), self.bios, self.cue,
            budget=8, timeout_s=30)
        native = ne.NativeObservationExecutor(probe)
        limits = self.limits_type(max_seconds=0.2)
        outcome = self.run_native(native, limits=limits)
        self.assertEqual(outcome.abort, "EXECUTOR_TIMEOUT")

    def run_reference_native(self, *, isolation_guard=_UNSET, native=None,
                             limits=None, clock=None):
        from refobs import isolation, permit, runner

        clock = clock or self.clock
        limits = limits or self.limits
        ledger = permit.PermitLedger(
            now=clock,
            expected_rom_sha256=self.rom,
            expected_bram_image_sha256=self.digest,
            expected_environment_id=self.ENVIRONMENT,
        )
        approval = permit.ObservationApproval(
            approval_id="runner-native-approval-%s" % id(ledger),
            slot=self.SLOT,
            entry=self.ENTRY,
            run_id="run-1",
            rom_sha256=self.rom,
            bram_image_sha256=self.digest,
            limits=limits,
            not_after=clock() + 30.0,
            save_data_protected=True,
            environment_id=self.ENVIRONMENT,
        )
        policy = runner.SafetyPolicy(ledger, approval, clock=clock)
        consumed = []

        def consume(value, **bindings):
            consumed.append(value)
            ledger.consume(value, **bindings)

        if isolation_guard is _UNSET:
            isolation_guard = isolation.BramIsolation(
                self.original,
                self.working,
                expected_original_sha256=self.digest,
                expected_image_sha256=self.digest,
            )
        outcome = runner.ReferenceRunner(
            policy,
            native or self.native(),
            consume=consume,
            isolation=isolation_guard,
            clock=clock,
        ).run(
            slot=self.SLOT,
            entry=self.ENTRY,
            run_id="run-1",
            rom_sha256=self.rom,
            bram_image_sha256=self.digest,
            limits=limits,
            state=self.entry,
        )
        return outcome, consumed

    def test_reference_runner_runs_the_native_record_stream(self):
        outcome, consumed = self.run_reference_native()
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        self.assertTrue(outcome.return_proven)
        self.assertEqual(outcome.report["instructions"], 2)
        self.assertEqual(len(consumed), 1)

    def test_reference_runner_requires_isolation_for_native(self):
        outcome, consumed = self.run_reference_native(isolation_guard=None)
        self.assertEqual(outcome.abort, "BRAM_ISOLATION_MISSING")
        self.assertEqual(len(consumed), 1)

    def test_runner_refuses_unregistered_bios(self):
        other = self.tmp / "runner-non-synthetic.pce"
        other.write_bytes(b"\x02" * 256)
        probe = ne.NativeProbeExecutor(
            self.returning_script(), other, self.cue, budget=8, timeout_s=30)
        outcome, _consumed = self.run_reference_native(
            native=ne.NativeObservationExecutor(probe))
        self.assertEqual(outcome.abort, ne.ABORT_INPUT_NOT_SYNTHETIC)

    def test_genuine_executor_request_is_refused(self):
        from refobs import runner

        calls = []

        def call(state, limits):
            calls.append(True)

        executor = runner.GenuineExecutor(
            call, charge_hook=object(), mmio_guard=object())
        outcome = self.run_native(executor)
        self.assertEqual(outcome.abort, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])

    def test_envelope_refusal_does_not_launch_the_probe(self):
        sentinel = self.tmp / "launched"
        probe = ne.NativeProbeExecutor(
            self.monitored_script(sentinel), self.bios, self.cue, budget=8,
            timeout_s=30)
        # The permit names a registered digest, but the file is swapped to an
        # unregistered image before the run.
        native = ne.NativeObservationExecutor(probe)
        self.bios.write_bytes(b"\x04" * 256)
        outcome = self.run_native(native)
        self.assertEqual(outcome.abort, ne.ABORT_INPUT_NOT_SYNTHETIC)
        self.assertFalse(sentinel.exists())

    def slow_script(self, pid_file, sentinel, seconds=1.5):
        # The stand-in mirrors the probe's own kernel deadline (armed from
        # REFORS_DEADLINE_NS), so a loaded parent that returns late cannot make
        # this test measure scheduling instead of enforcement.
        stream = returned_stream().replace('"max_instructions":64',
                                           '"max_instructions":8')
        return self.script(
            "import os, signal, sys, time\n"
            "open(%r, 'w').write(str(os.getpid()))\n"
            "deadline = os.environ.get('REFORS_DEADLINE_NS')\n"
            "if deadline:\n"
            "    signal.signal(signal.SIGALRM, signal.SIG_DFL)\n"
            "    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})\n"
            "    signal.setitimer(signal.ITIMER_REAL,\n"
            "        max(int(deadline) / 1e9 - time.monotonic(), 1e-6))\n"
            "time.sleep(%r)\n"
            "open(%r, 'w').write('done')\n"
            "for line in %r.splitlines():\n"
            "    print(line, file=sys.stderr)\n"
            % (str(pid_file), seconds, str(sentinel), stream)
        )

    def read_pid(self, pid_file):
        end = time.monotonic() + 2.0
        while time.monotonic() < end:
            try:
                text = pid_file.read_text()
            except FileNotFoundError:
                text = ""
            if text:
                try:
                    return int(text)
                except ValueError:
                    pass
            time.sleep(0.01)
        return None

    def test_runner_enforces_the_permit_deadline(self):
        pid_file = self.tmp / "probe.pid"
        sentinel = self.tmp / "probe.done"
        probe = ne.NativeProbeExecutor(
            self.slow_script(pid_file, sentinel), self.bios, self.cue,
            budget=8, timeout_s=5)
        limits = Limits(max_instructions=8, max_seconds=0.2)
        outcome, _consumed = self.run_reference_native(
            native=ne.NativeObservationExecutor(probe),
            limits=limits,
            clock=time.monotonic,
        )
        # The abort code discriminates enforcement (EXECUTOR_TIMEOUT) from the
        # old post-hoc BUDGET_TIME. Wall-clock is not asserted: the parent may be
        # descheduled after the child was already stopped at the deadline.
        self.assertEqual(outcome.abort, "EXECUTOR_TIMEOUT")
        self.assertFalse(sentinel.exists())
        pid = self.read_pid(pid_file)
        if pid is None:
            return  # the probe was stopped before it could publish its pid
        # The child may be killed but not yet scheduled to die under load.
        # Wait boundedly for the kernel to finish it, and prove it was stopped
        # (the sentinel is never written) rather than allowing it to complete.
        end = time.monotonic() + 2.0
        while True:
            try:
                waited, _status = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                break
            if waited == pid:
                break
            if time.monotonic() >= end:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except OSError:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
                try:
                    os.waitpid(pid, 0)
                except OSError:
                    pass
                self.fail("child still running after the deadline")
            time.sleep(0.01)
        self.assertFalse(sentinel.exists(), "child completed instead of being stopped")

    def test_runner_abnormal_exit_is_reaped(self):
        pid_file = self.tmp / "abnormal.pid"
        script = self.script(
            "import os\n"
            "open(%r, 'w').write(str(os.getpid()))\n"
            "raise SystemExit(3)\n" % str(pid_file)
        )
        probe = ne.NativeProbeExecutor(script, self.bios, self.cue, budget=8,
                                       timeout_s=5)
        outcome, _consumed = self.run_reference_native(
            native=ne.NativeObservationExecutor(probe), clock=time.monotonic)
        self.assertEqual(outcome.abort, "EXECUTOR_EXCEPTION")
        pid = int(pid_file.read_text())
        with self.assertRaises(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)

    def test_runner_deadline_still_finalizes_bram(self):
        pid_file = self.tmp / "bram.pid"
        sentinel = self.tmp / "bram.done"
        probe = ne.NativeProbeExecutor(
            self.slow_script(pid_file, sentinel), self.bios, self.cue,
            budget=8, timeout_s=5)
        guard = self.isolation.BramIsolation(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        with mock.patch.object(guard, "verify_after",
                               wraps=guard.verify_after) as verify:
            outcome, _consumed = self.run_reference_native(
                native=ne.NativeObservationExecutor(probe),
                limits=Limits(max_instructions=8, max_seconds=0.2),
                clock=time.monotonic,
                isolation_guard=guard,
            )
        verify.assert_called_once()
        self.assertEqual(outcome.abort, "EXECUTOR_TIMEOUT")
        self.assertEqual(self.original.read_bytes(), b"0123456789")
        self.assertEqual(self.working.read_bytes(), b"0123456789")

    def test_two_runs_do_not_bleed_bram_state(self):
        native = self.native()
        guard = self.isolation.BramIsolation(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        first = self.run_native(native, isolation_guard=guard)
        second = self.run_native(native)
        self.assertIsNone(first.abort)
        self.assertIsNone(second.abort)
        self.assertEqual(first.report["instructions"], second.report["instructions"])
        self.assertEqual(self.original.read_bytes(), b"0123456789")
        self.assertEqual(self.working.read_bytes(), b"0123456789")


class _TestDoubleAuthority:
    """TEST DOUBLE ONLY -- not an approval source and never ABI evidence."""

    def verify(self, binding):
        if not isinstance(binding, object):
            raise AssertionError


class NativeInputIdentityTests(unittest.TestCase):
    """The BIOS actually executed must be a registered synthetic fixture."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.bios = self.tmp / "synthetic-bios.pce"
        self.bios.write_bytes(bytes(256))
        self.cue = self.tmp / "synthetic.cue"
        self.cue.write_text('FILE "synthetic.bin" BINARY\n')
        self.sentinel = self.tmp / "launched"

    def script(self, *, monitor=False):
        stream = returned_stream().replace('"max_instructions":64',
                                           '"max_instructions":8')
        body = "import sys\n"
        if monitor:
            body += "open(%r, 'w').write('launched')\n" % str(self.sentinel)
        body += ("for line in %r.splitlines():\n"
                 "    print(line, file=sys.stderr)\n" % stream)
        path = self.tmp / "probe.py"
        path.write_text("#!/usr/bin/env python3\n" + body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def executor(self, *, monitor=False):
        return ne.NativeProbeExecutor(self.script(monitor=monitor), self.bios,
                                      self.cue, budget=8, timeout_s=10)

    def test_registered_synthetic_bios_runs(self):
        run = self.executor().run()
        self.assertEqual(run.executed, 2)

    def test_unregistered_bios_is_refused_and_probe_not_launched(self):
        self.bios.write_bytes(b"\x01" * 256)
        with self.assertRaises(Refused) as caught:
            self.executor(monitor=True).run()
        self.assertEqual(caught.exception.code, ne.ABORT_INPUT_NOT_SYNTHETIC)
        self.assertFalse(self.sentinel.exists())

    def test_modified_allowed_fixture_is_refused(self):
        data = bytearray(256)
        data[-1] = 0x01
        self.bios.write_bytes(bytes(data))
        with self.assertRaises(Refused) as caught:
            self.executor().run()
        self.assertEqual(caught.exception.code, ne.ABORT_INPUT_NOT_SYNTHETIC)

    def test_bios_swap_before_run_is_refused(self):
        executor = self.executor()
        self.bios.write_bytes(b"\x02" * 256)
        with self.assertRaises(Refused) as caught:
            executor.run()
        self.assertEqual(caught.exception.code, ne.ABORT_INPUT_NOT_SYNTHETIC)

    def test_verification_and_copy_use_one_read(self):
        executor = self.executor()
        real_pread = os.pread
        calls = []

        def rewriting_pread(fd, size, offset):
            data = real_pread(fd, size, offset)
            calls.append(len(data))
            if len(calls) == 1:
                # An in-place rewrite after the (would-be) hash read must not
                # reach the memfd copy.
                self.bios.write_bytes(b"\x05" * 256)
            return data

        with mock.patch.object(ne.os, "pread", rewriting_pread):
            fd = executor._open_verified_bios(None)
        try:
            self.assertEqual(calls, [256])
            self.assertEqual(real_pread(fd, 256, 0), bytes(256))
        finally:
            os.close(fd)

    def test_invalid_timeout_and_deadline_are_refused(self):
        with self.assertRaises(ValueError):
            ne.NativeProbeExecutor(self.script(), self.bios, self.cue,
                                   budget=8, timeout_s=0)
        executor = self.executor()
        with self.assertRaises(ValueError):
            executor.run(deadline="soon")
        with self.assertRaises(ValueError):
            executor.run(deadline=float("nan"))

    def test_verified_fd_is_a_private_copy(self):
        executor = self.executor()
        fd = executor._open_verified_bios(None)
        try:
            # A path swap and an in-place rewrite both leave the verified bytes
            # that the child will read untouched.
            replacement = self.tmp / "replacement.pce"
            replacement.write_bytes(b"\x03" * 256)
            os.replace(replacement, self.bios)
            self.assertEqual(os.pread(fd, 256, 0), bytes(256))
            self.bios.write_bytes(b"\x04" * 256)
            self.assertEqual(os.pread(fd, 256, 0), bytes(256))
        finally:
            os.close(fd)


class NativeLaunchBoundaryTests(unittest.TestCase):
    """The spawn -> ownership -> stop -> reap boundary is exception-safe."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.bios = self.tmp / "synthetic-bios.pce"
        self.bios.write_bytes(bytes(256))
        self.cue = self.tmp / "synthetic.cue"
        self.cue.write_text('FILE "synthetic.bin" BINARY\n')
        self.pid_file = self.tmp / "child.pid"
        self.sentinel = self.tmp / "child.done"
        self.sentinel.touch()

    def child_script(self, *, sleep=5.0, stream=True):
        body = ("import os, sys, time\n"
                "open(%r, 'w').write(str(os.getpid()))\n"
                "time.sleep(%r)\n"
                "open(%r, 'w').write('done')\n"
                % (str(self.pid_file), sleep, str(self.sentinel)))
        if stream:
            text = returned_stream().replace('"max_instructions":64',
                                             '"max_instructions":8')
            body += ("for line in %r.splitlines():\n"
                     "    print(line, file=sys.stderr)\n" % text)
        path = self.tmp / "probe.py"
        path.write_text("#!/usr/bin/env python3\n" + body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def executor(self, *, script=None, timeout_s=5.0):
        return ne.NativeProbeExecutor(script or self.child_script(),
                                      self.bios, self.cue, budget=8,
                                      timeout_s=timeout_s)

    def wait_for_pid(self):
        end = time.monotonic() + 2.0
        while not self.pid_file.exists() and time.monotonic() < end:
            time.sleep(0.01)

    def pid(self):
        self.wait_for_pid()
        end = time.monotonic() + 2.0
        while time.monotonic() < end:
            text = self.pid_file.read_text()
            if text:
                return int(text)
            time.sleep(0.01)
        raise AssertionError("probe pid file stayed empty")

    def assert_reaped(self, pid):
        """Pass only if ``pid`` is no longer our child; otherwise clean and fail."""
        try:
            waited, _status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        self.fail("child %d was not stopped and reaped" % pid)

    def test_exception_right_after_popen_still_reaps(self):
        from refobs.hardstop import HardStopTimeout

        executor = self.executor()
        real_restore = ne._restore_sigalrm
        calls = []

        def restore(mask):
            real_restore(mask)
            calls.append(mask)
            if len(calls) == 1:
                self.wait_for_pid()
                raise HardStopTimeout("injected pending deadline")

        with mock.patch.object(ne, "_restore_sigalrm", side_effect=restore):
            with self.assertRaises(HardStopTimeout):
                executor.run()
        self.assert_reaped(self.pid())
        self.assertNotIn("done", self.sentinel.read_text())

    def test_exception_during_wait_computation_still_reaps(self):
        executor = self.executor()

        def wait_budget(deadline):
            self.wait_for_pid()
            raise RuntimeError("injected")

        with mock.patch.object(executor, "_wait_budget", side_effect=wait_budget):
            with self.assertRaises(RuntimeError):
                executor.run()
        self.assert_reaped(self.pid())

    def test_popen_failure_is_a_probe_error_without_a_child(self):
        with mock.patch.object(ne.subprocess, "Popen",
                               side_effect=OSError("injected")):
            with self.assertRaises(ne.NativeProbeError):
                self.executor().run()
        self.assertFalse(self.pid_file.exists())

    def test_wait_timeout_stops_and_reaps(self):
        executor = self.executor(script=self.child_script(sleep=5.0),
                                 timeout_s=0.05)
        with self.assertRaises(ne.NativeProbeTimeout):
            executor.run()
        self.assert_reaped(self.pid())

    def test_group_is_signalled_while_the_leader_is_still_unreaped(self):
        # Mutant discriminator for the ownership order: the group kill must
        # happen while the leader is still unreaped (returncode is None), so
        # its PID/PGID stay reserved. In this timeout case the leader is a live
        # child, not a zombie; the reservation argument is the same.
        executor = self.executor(script=self.child_script(sleep=5.0),
                                 timeout_s=0.05)
        real_popen = ne.subprocess.Popen
        real_killpg = os.killpg
        processes = []
        group_calls = []

        def capture(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            processes.append(process)
            return process

        def record_killpg(pgid, sig):
            if sig == signal.SIGKILL:
                group_calls.append((pgid, processes[-1].returncode))
            return real_killpg(pgid, sig)

        with mock.patch.object(ne.subprocess, "Popen", side_effect=capture), \
                mock.patch.object(ne.os, "killpg", side_effect=record_killpg):
            with self.assertRaises(ne.NativeProbeTimeout):
                executor.run()
        self.assertTrue(group_calls)
        # A reaped-then-signalled mutant would record an int here.
        self.assertEqual([returncode for _, returncode in group_calls], [None])
        self.assert_reaped(self.pid())

    def test_lost_ownership_before_signal_never_kills_the_group(self):
        # ECHILD from waitid(WNOWAIT) means the leader was reaped elsewhere:
        # the numeric PGID is no longer reserved, so no signal may be sent.
        executor = self.executor()
        process = mock.Mock(pid=0x7FFFFFF0, returncode=None)
        with mock.patch.object(ne.os, "waitid", side_effect=ChildProcessError), \
                mock.patch.object(ne.os, "killpg") as killpg:
            with self.assertRaises(ne.NativeProbeError) as caught:
                executor._stop_and_reap(process)
        self.assertIn("ownership lost", str(caught.exception))
        killpg.assert_not_called()

    def test_cleanup_failure_is_fail_closed(self):
        executor = self.executor(script=self.child_script(sleep=0.0))
        with mock.patch.object(executor, "_await_group_gone", return_value=False):
            with self.assertRaises(ne.NativeProbeError) as caught:
                executor.run()
        # Discriminates the cleanup refusal from the timeout subclass: a
        # NativeProbeTimeout must not satisfy this test.
        self.assertIs(type(caught.exception), ne.NativeProbeError)
        self.assertNotIsInstance(caught.exception, ne.NativeProbeTimeout)
        self.assertIn("probe cleanup failed", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, ne.NativeProbeError)
        self.assertIn("process group not reaped",
                      str(caught.exception.__cause__))
        self.assert_reaped(self.pid())

    def test_cleanup_error_is_not_swallowed(self):
        # Mutant: if _finalize_process swallowed its error, the specific
        # cleanup refusal asserted above would be absent.
        executor = self.executor(script=self.child_script(sleep=0.0))
        spawned = []
        real_popen = ne.subprocess.Popen

        def spawn(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            spawned.append(process)
            return process

        with mock.patch.object(ne.subprocess, "Popen", side_effect=spawn), \
                mock.patch.object(executor, "_await_group_gone", return_value=False), \
                mock.patch.object(executor, "_finalize_process", return_value=None):
            with self.assertRaises(ne.NativeProbeError) as caught:
                executor.run()
        self.assertNotIn("probe cleanup failed", str(caught.exception))
        self.reap_spawned(spawned)

    def test_expired_deadline_refuses_before_launch(self):
        executor = self.executor()
        with self.assertRaises(ne.NativeProbeTimeout):
            executor.run(deadline=time.monotonic() - 1.0)
        self.assertFalse(self.pid_file.exists())

    def test_pending_sigalrm_on_unmask_is_reaped_and_mask_restored(self):
        from refobs.hardstop import HardStopTimeout

        executor = self.executor(script=self.child_script(sleep=5.0),
                                 timeout_s=0.05)
        real_popen = ne.subprocess.Popen

        def handler(signum, frame):
            raise HardStopTimeout("pending deadline")

        old_handler = signal.signal(signal.SIGALRM, handler)
        try:
            def spawn(*args, **kwargs):
                process = real_popen(*args, **kwargs)
                # The signal is raised while SIGALRM is blocked, so it stays
                # pending until the boundary restores the mask.
                self.wait_for_pid()
                signal.raise_signal(signal.SIGALRM)
                return process

            with mock.patch.object(ne.subprocess, "Popen", side_effect=spawn):
                with self.assertRaises(HardStopTimeout):
                    executor.run(deadline=time.monotonic() + 10)
        finally:
            signal.signal(signal.SIGALRM, old_handler)
        self.assert_reaped(self.pid())
        self.assertNotIn(
            signal.SIGALRM, signal.pthread_sigmask(signal.SIG_BLOCK, set()))

    def force_cleanup(self, pid):
        """Reap a child the injected-failure cleanup deliberately left."""
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass

    def reap_spawned(self, processes):
        """Kill and reap through the Popen objects themselves.

        A bare ``waitpid`` reaps the OS child but leaves the Popen's
        ``returncode`` unset, so collecting it later emits a ResourceWarning
        that can pollute an unrelated test's captured stderr.
        """
        for process in processes:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except ne.subprocess.TimeoutExpired:
                pass

    def test_cleanup_failure_during_timeout_is_not_a_clean_timeout(self):
        executor = self.executor(script=self.child_script(sleep=5.0),
                                 timeout_s=0.05)
        cleanup_error = ne.NativeProbeError("injected unreaped child")
        spawned = []
        real_popen = ne.subprocess.Popen

        def spawn(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            spawned.append(process)
            return process

        with mock.patch.object(ne.subprocess, "Popen", side_effect=spawn), \
                mock.patch.object(executor, "_finalize_process",
                                  return_value=cleanup_error):
            with self.assertRaises(ne.NativeProbeError) as caught:
                executor.run()
        # A NativeProbeTimeout here would hide the leak.
        self.assertNotIsInstance(caught.exception, ne.NativeProbeTimeout)
        self.reap_spawned(spawned)

    def test_surviving_group_is_not_a_clean_timeout(self):
        executor = self.executor(script=self.child_script(sleep=5.0),
                                 timeout_s=0.05)
        spawned = []
        real_popen = ne.subprocess.Popen

        def spawn(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            spawned.append(process)
            return process

        with mock.patch.object(ne.subprocess, "Popen", side_effect=spawn), \
                mock.patch.object(executor, "_await_group_gone",
                                  return_value=False):
            with self.assertRaises(ne.NativeProbeError) as caught:
                executor.run()
        self.assertNotIsInstance(caught.exception, ne.NativeProbeTimeout)
        self.assertNotIn("done", self.sentinel.read_text())
        # The injected failure deliberately leaves the group unconfirmed, so
        # this test must reap it through the Popen object itself.
        self.reap_spawned(spawned)

    def test_no_preexec_fn_and_deadline_environment(self):
        executor = self.executor(script=self.child_script(sleep=0.0))
        captured = {}
        real_popen = ne.subprocess.Popen

        def capture(*args, **kwargs):
            captured.update(kwargs)
            return real_popen(*args, **kwargs)

        old_handler = signal.signal(signal.SIGALRM, signal.SIG_IGN)
        try:
            before_mask = signal.pthread_sigmask(signal.SIG_BLOCK, set())
            before_timer = signal.getitimer(signal.ITIMER_REAL)
            deadline = time.monotonic() + 30.0
            with mock.patch.object(ne.subprocess, "Popen", side_effect=capture):
                executor.run(deadline=deadline)
            self.assertNotIn("preexec_fn", captured)
            value = int(captured["env"][ne.DEADLINE_ENV])
            self.assertLess(abs(value / 1_000_000_000 - deadline), 0.1)
            # The run never touches the parent's disposition, mask or timer.
            self.assertIs(signal.getsignal(signal.SIGALRM), signal.SIG_IGN)
            self.assertEqual(signal.pthread_sigmask(signal.SIG_BLOCK, set()),
                             before_mask)
            self.assertEqual(signal.getitimer(signal.ITIMER_REAL), before_timer)
        finally:
            signal.signal(signal.SIGALRM, old_handler)

    def refused_without_spawn(self):
        """One run must refuse with a fixed error before any Popen."""
        executor = self.executor(script=self.child_script(sleep=0.0))
        with mock.patch.object(ne.subprocess, "Popen") as popen:
            with self.assertRaises(ne.NativeProbeError):
                executor.run()
        popen.assert_not_called()

    def test_reaping_sigchld_handler_refuses_before_launch(self):
        old = signal.signal(signal.SIGCHLD, lambda signum, frame: None)
        try:
            self.refused_without_spawn()
        finally:
            signal.signal(signal.SIGCHLD, old)

    def test_ignored_sigchld_refuses_before_launch(self):
        # SIG_IGN is the constructible equivalent of SA_NOCLDWAIT (both make
        # the kernel auto-reap): this Python exposes no signal.SA_* constants,
        # so the same fail-closed path is exercised through SIG_IGN.
        old = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
        try:
            self.refused_without_spawn()
        finally:
            signal.signal(signal.SIGCHLD, old)

    def test_non_daemon_thread_refuses_before_launch(self):
        stop = threading.Event()
        thread = threading.Thread(target=stop.wait, args=(5,))
        thread.start()
        try:
            self.refused_without_spawn()
        finally:
            stop.set()
            thread.join()

    def test_background_thread_does_not_block_the_native_run(self):
        stop = threading.Event()

        def background():
            stop.wait(5)

        # A daemon thread is the accepted background-I/O contract: it is
        # assumed never to wait for children.
        thread = threading.Thread(target=background, daemon=True)
        thread.start()
        try:
            run = self.executor(script=self.child_script(sleep=0.0)).run()
            self.assertEqual(run.executed, 2)
        finally:
            stop.set()
            thread.join()

    def test_bios_and_temp_descriptors_are_released(self):
        before = set(os.listdir("/proc/self/fd"))
        self.executor(script=self.child_script(sleep=0.0)).run()
        after = set(os.listdir("/proc/self/fd"))
        self.assertEqual(before, after)


    def assert_process_gone(self, pid):
        end = time.monotonic() + 2.0
        while time.monotonic() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.01)
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        self.fail("process %d survived cleanup" % pid)

    def test_descendants_are_killed_when_the_leader_exits_first(self):
        grandchild = self.tmp / "grandchild.pid"
        stream = returned_stream().replace('"max_instructions":64',
                                           '"max_instructions":8')
        script = self.tmp / "forking-probe.py"
        script.write_text(
            "#!/usr/bin/env python3\n"
            "import subprocess, sys\n"
            "child = subprocess.Popen([sys.executable, '-c',\n"
            "    'import time; time.sleep(30)'])\n"
            "open(%r, 'w').write(str(child.pid))\n"
            "for line in %r.splitlines():\n"
            "    print(line, file=sys.stderr)\n" % (str(grandchild), stream)
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        run = self.executor(script=script).run()
        self.assertEqual(run.executed, 2)
        self.assert_process_gone(int(grandchild.read_text()))

class NativeBramPreconditionTests(unittest.TestCase):
    """The runner NATIVE path applies the BRAM contract before any launch."""

    def setUp(self):
        from refobs import isolation
        self.isolation = isolation
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.original = self.tmp / "save.bram"
        self.working = self.tmp / "run.bram"
        self.original.write_bytes(b"0123456789")
        self.working.write_bytes(b"0123456789")
        self.digest = isolation.sha256_file(self.working)
        self.bios = self.tmp / "synthetic-bios.pce"
        self.bios.write_bytes(bytes(256))
        self.rom = isolation.sha256_file(self.bios)
        self.cue = self.tmp / "synthetic.cue"
        self.cue.write_text('FILE "synthetic.bin" BINARY\n')
        self.sentinel = self.tmp / "launched"
        self.entry = entry_state(sp=0x21FF)
        self.limits = Limits(max_instructions=8)

    def launches(self):
        return len(self.sentinel.read_text()) if self.sentinel.exists() else 0

    def native(self):
        script = self.tmp / "probe.py"
        stream = returned_stream().replace('"max_instructions":64',
                                           '"max_instructions":8')
        script.write_text(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "open(%r, 'a').write('x')\n"
            "for line in %r.splitlines():\n"
            "    print(line, file=sys.stderr)\n" % (str(self.sentinel), stream)
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        return ne.NativeObservationExecutor(ne.NativeProbeExecutor(
            script, self.bios, self.cue, budget=8, timeout_s=5))

    def permit_obj(self, **overrides):
        from refobs import permit
        values = dict(
            permit_id="native-bram-permit",
            slot=ne.SLOT_1E,
            entry=0xE000 + 3 * ne.SLOT_1E,
            run_id="run-1",
            not_after=1e9,
            limits=self.limits,
            rom_sha256=self.rom,
            bram_image_sha256=self.digest,
            save_data_protected=True,
            environment_id="native-bram-test",
        )
        values.update(overrides)
        return permit.Permit(**values)

    def guard(self, **overrides):
        values = dict(
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        values.update(overrides)
        return self.isolation.BramIsolation(self.original, self.working, **values)

    class _Budget:
        def __init__(self):
            self.instructions = 0

        def charge(self, instructions=1):
            self.instructions += instructions

    class _Policy:
        def __init__(self, permit_value):
            self.permit = permit_value
            self.charged = []
            self.budget = None

        def authorize(self, **kwargs):
            self.budget = NativeBramPreconditionTests._Budget()
            return self.permit

        def check_entry(self, state):
            return None

        def check_mmio_write(self, addr, width):
            return None

        def charge(self, instructions=1):
            self.charged.append(instructions)
            self.budget.charge(instructions)

        def finish(self, observation):
            return observation

    def run_runner(self, *, permit_value=None, guard=_UNSET):
        from refobs import runner
        permit_value = permit_value or self.permit_obj()
        guard = self.guard() if guard is _UNSET else guard
        return runner.ReferenceRunner(
            self._Policy(permit_value),
            self.native(),
            consume=lambda value: None,
            isolation=guard,
            clock=time.monotonic,
        ).run(
            slot=permit_value.slot,
            entry=permit_value.entry,
            run_id=permit_value.run_id,
            rom_sha256=permit_value.rom_sha256,
            bram_image_sha256=permit_value.bram_image_sha256,
            limits=permit_value.limits,
            state=self.entry,
        )

    def run_envelope(self, *, permit_value=None, guard=_UNSET):
        from refobs import authority, envelope
        permit_value = permit_value or self.permit_obj()
        guard = self.guard() if guard is _UNSET else guard
        policy = self._Policy(permit_value)
        binding = authority.ExecutionBinding(
            slot=permit_value.slot,
            entry=permit_value.entry,
            run_id=permit_value.run_id,
            rom_sha256=permit_value.rom_sha256,
            bram_image_sha256=permit_value.bram_image_sha256,
            environment_id=permit_value.environment_id,
        )
        return envelope.ExecutionEnvelope(
            policy=policy,
            authority=_TestDoubleAuthority(),
            isolation=guard,
            permit_binding=authority.PermitBindingCheck(now=lambda: 1000.0),
            consume=lambda value, **bindings: None,
            clock=time.monotonic,
        ).run(binding=binding, limits=permit_value.limits,
              state=self.entry, executor=self.native())

    def test_unprotected_save_data_is_refused_before_launch(self):
        outcome = self.run_runner(permit_value=self.permit_obj(save_data_protected=False))
        self.assertEqual(outcome.abort, "BRAM_SAVE_DATA_UNPROTECTED")
        self.assertEqual(self.launches(), 0)

    def test_missing_isolation_is_refused_before_launch(self):
        outcome = self.run_runner(guard=None)
        self.assertEqual(outcome.abort, "BRAM_ISOLATION_MISSING")
        self.assertEqual(self.launches(), 0)

    def test_isolation_begin_failure_is_refused_before_launch(self):
        guard = self.guard()
        with mock.patch.object(guard, "begin",
                               side_effect=Refused("BRAM_ORIGINAL_MISMATCH")):
            outcome = self.run_runner(guard=guard)
        self.assertEqual(outcome.abort, "BRAM_ORIGINAL_MISMATCH")
        self.assertEqual(self.launches(), 0)

    def test_normal_protected_native_run_succeeds(self):
        guard = self.guard()
        with mock.patch.object(guard, "verify_after",
                               wraps=guard.verify_after) as verify:
            outcome = self.run_runner(guard=guard)
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.return_proven)
        verify.assert_called_once()
        self.assertEqual(self.launches(), 1)

    def test_duck_typed_guard_is_refused_and_the_check_is_load_bearing(self):
        from refobs import runner

        class DuckGuard:
            expected_original_sha256 = self.digest
            expected_image_sha256 = self.digest

            def begin(self):
                pass

            def verify_after(self):
                return None

        outcome = self.run_runner(guard=DuckGuard())
        self.assertEqual(outcome.abort, "BRAM_ISOLATION_MISSING")
        self.assertEqual(self.launches(), 0)
        with mock.patch.object(runner.ReferenceRunner, "_check_isolation_guard",
                               lambda self: None):
            mutant = self.run_runner(guard=DuckGuard())
        self.assertEqual(self.launches(), 1)
        self.assertNotEqual(mutant.abort, "BRAM_ISOLATION_MISSING")

    def test_unpinned_guard_is_refused_and_the_check_is_load_bearing(self):
        from refobs import runner

        guard = self.guard(expected_original_sha256="not-a-digest")
        outcome = self.run_runner(guard=guard)
        self.assertEqual(outcome.abort, "BRAM_ISOLATION_UNPINNED")
        self.assertEqual(self.launches(), 0)
        with mock.patch.object(runner.ReferenceRunner, "_check_pinned_digests",
                               lambda self, permit: None):
            mutant = self.run_runner(guard=guard)
        self.assertNotEqual(mutant.abort, "BRAM_ISOLATION_UNPINNED")
        self.assertEqual(self.launches(), 0)

    def test_save_data_check_is_load_bearing(self):
        from refobs import runner

        permit_value = self.permit_obj(save_data_protected=False)
        outcome = self.run_runner(permit_value=permit_value)
        self.assertEqual(outcome.abort, "BRAM_SAVE_DATA_UNPROTECTED")
        self.assertEqual(self.launches(), 0)
        with mock.patch.object(runner.ReferenceRunner, "_check_save_data",
                               lambda self, permit: None):
            mutant = self.run_runner(permit_value=permit_value)
        # The run now starts and is refused later by the post-run re-check.
        self.assertEqual(self.launches(), 1)
        self.assertEqual(mutant.abort, "BRAM_SAVE_DATA_UNPROTECTED")

    def test_runner_and_envelope_refuse_the_same_conditions(self):
        bad_guard = self.guard(expected_image_sha256="c" * 64)
        runner_outcome = self.run_runner(guard=bad_guard)
        self.assertEqual(self.launches(), 0)
        envelope_outcome = self.run_envelope(guard=bad_guard)
        self.assertEqual(self.launches(), 0)
        # Both paths refuse before launch. The published codes are
        # stage-specific: the runner refuses at the BRAM precondition and the
        # envelope earlier at the permit/binding cross-check.
        self.assertEqual(runner_outcome.abort, "BRAM_ISOLATION_MISMATCH")
        self.assertIsNotNone(envelope_outcome.abort)

        missing_runner = self.run_runner(guard=None)
        missing_envelope = self.run_envelope(guard=None)
        self.assertIsNotNone(missing_runner.abort)
        self.assertIsNotNone(missing_envelope.abort)
        self.assertEqual(self.launches(), 0)


# -- interrupt-return and block-transfer additions (Issue #1306) -------------
# Helpers are new names: the existing stream builders above stay unchanged so
# their streams still exercise the older record format without the new keys.

def rec_extended(seq, *, extra=(), **kwargs):
    """A REC line with additional fields appended to the base record."""
    line = rec(seq, **kwargs)
    fields = ",".join(extra)
    return line[:-1] + ("," + fields if fields else "") + "}"


def rti_record(seq, *, target, popped_p=0x04, **kwargs):
    return rec_extended(
        seq,
        extra=('"rti":true', '"rti_target":%d' % target,
               '"p_popped":%d' % popped_p),
        opcode=0x40, **kwargs)


def irq_record(seq, *, pc, pc_to, vector=0xFFF8, sp_in=0xFF, sp=0xFC,
               p_in=0x00, p=0x04, p_pushed=0x00, **kwargs):
    irq = ('{"vector":%s,"pc":%d,"pc_to":%d,"sp_in":%d,"sp":%d,'
           '"p_in":%d,"p":%d,"p_pushed":%d}'
           % ("null" if vector is None else vector, pc, pc_to, sp_in, sp,
              p_in, p, p_pushed))
    return rec_extended(seq, extra=('"irq":' + irq,), sp_in=sp_in, sp=sp,
                        p=p, **kwargs)


class NativeRtiTests(unittest.TestCase):
    """RTI is proven only with the same corroboration as RTS."""

    def stream(self, rti, after, *, end_kwargs=None, start_sp=0xFF):
        values = dict(instructions=2, cycles=8, return_proven=True,
                      return_pc=0x3E50)
        values.update(end_kwargs or {})
        return "\n".join([
            cap(), start(sp=start_sp), rti, after, end(**values),
        ]) + "\n"

    def valid_stream(self):
        return self.stream(
            rti_record(1, target=0x3E50, sp_in=0xFC, sp=0xFF),
            rec(2, pc=0x3E50, sp_in=0xFF, cycles=4))

    def test_valid_rti_is_proven_and_exits(self):
        run = ne.parse_record_stream(self.valid_stream())
        self.assertEqual(run.return_proof_kind, ne.RETURN_PROOF_RTI)
        observation = run.to_observation(entry_state())
        self.assertIsNone(observation.abort)
        self.assertTrue(observation.returned)
        self.assertTrue(observation.return_proven)
        self.assertEqual(observation.return_kind, ne.RETURN_PROOF_RTI)
        self.assertEqual(observation.exit.sp, 0xFF)
        self.assertEqual(observation.exit.p, 0x04)

    def test_rti_must_pop_three_bytes(self):
        text = self.stream(
            rti_record(1, target=0x3E50, sp_in=0xFC, sp=0xFE),
            rec(2, pc=0x3E50, sp_in=0xFE, cycles=4))
        with self.assertRaisesRegex(ne.NativeRecordError, "pop 3 bytes"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_rti_target_must_be_followed(self):
        text = self.stream(
            rti_record(1, target=0x3E50, sp_in=0xFC, sp=0xFF),
            rec(2, pc=0x3E51, sp_in=0xFF, cycles=4))
        with self.assertRaisesRegex(ne.NativeRecordError, "next PC"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_rti_must_restore_the_entry_stack(self):
        text = self.stream(
            rti_record(1, target=0x3E50, sp_in=0xFC, sp=0xFF),
            rec(2, pc=0x3E50, sp_in=0xFF, cycles=4), start_sp=0xFE)
        with self.assertRaisesRegex(ne.NativeRecordError, "restore the entry stack"):
            ne.parse_record_stream(text).to_observation(entry_state(sp=0xFE))

    def test_rti_without_target_is_refused(self):
        line = rec_extended(1, extra=('"rti":true', '"p_popped":4'), opcode=0x40)
        text = "\n".join([cap(), start(), line,
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "needs a target"):
            ne.parse_record_stream(text)

    def test_rti_flag_must_match_the_opcode(self):
        line = rec_extended(1, extra=('"rti":true', '"rti_target":16192',
                                      '"p_popped":4'), opcode=0xA9)
        text = "\n".join([cap(), start(), line,
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "rti flag"):
            ne.parse_record_stream(text)

    def test_two_return_instructions_are_ambiguous(self):
        rts = rec(1, pc=0x3E10, sp=0xFF, sp_in=0xFD, rts=True,
                  rts_target=0x3E50, opcode=0x60)
        rti = rti_record(2, pc=0x3E20, target=0x3E50, sp_in=0xFC, sp=0xFF)
        after = rec(3, pc=0x3E50, sp_in=0xFF, cycles=4)
        text = "\n".join([cap(), start(), rts, rti, after,
                          end(instructions=3, cycles=12, return_proven=True,
                              return_pc=0x3E50)]) + "\n"
        run = ne.parse_record_stream(text)
        self.assertEqual(run.return_proof_kind, ne.RETURN_PROOF_UNKNOWN)
        with self.assertRaisesRegex(ne.NativeRecordError, "exactly one return"):
            run.to_observation(entry_state())


class NativeIrqEntryTests(unittest.TestCase):
    """An IRQ entry is captured and must be matched by a proven RTI."""

    def stream(self, irq, rti, after, *, end_kwargs=None):
        values = dict(instructions=3, cycles=12, return_proven=True,
                      return_pc=0x3E02)
        values.update(end_kwargs or {})
        return "\n".join([
            cap(), start(), irq, rti, after, end(**values),
        ]) + "\n"

    def matched_stream(self):
        return self.stream(
            irq_record(1, pc=0x3E02, pc_to=0x3E80, vector=0xFFF8,
                       sp_in=0xFF, sp=0xFC, p_in=0x00, p=0x04),
            rti_record(2, pc=0x3E80, target=0x3E02, sp_in=0xFC, sp=0xFF),
            rec(3, pc=0x3E02, sp_in=0xFF, cycles=4))

    def test_irq_entry_matched_by_rti_is_proven(self):
        run = ne.parse_record_stream(self.matched_stream())
        self.assertEqual(run.return_proof_kind, ne.RETURN_PROOF_RTI)
        observation = run.to_observation(entry_state())
        self.assertIsNone(observation.abort)
        self.assertTrue(observation.return_proven)
        self.assertTrue(observation.returned)
        self.assertEqual(observation.return_kind, ne.RETURN_PROOF_RTI)

    def test_irq_entry_without_return_is_refused(self):
        irq = irq_record(1, pc=0x3E02, pc_to=0x3E80, sp_in=0xFF, sp=0xFC)
        after = rec(2, pc=0x3E80, sp_in=0xFC, cycles=4)
        text = "\n".join([cap(), start(), irq, after,
                          end(instructions=2, cycles=8, return_proven=False,
                              return_pc=None)]) + "\n"
        run = ne.parse_record_stream(text)
        self.assertEqual(run.return_proof_kind, ne.RETURN_PROOF_UNKNOWN)
        observation = run.to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_RETURN_NOT_PROVEN)
        self.assertFalse(observation.return_proven)
        self.assertIsNone(observation.exit)

    def test_irq_entry_matched_by_rts_is_refused(self):
        irq = irq_record(1, pc=0x3E02, pc_to=0x3E80, sp_in=0xFF, sp=0xFC)
        rts = rec(2, pc=0x3E80, sp=0xFF, sp_in=0xFD, rts=True,
                  rts_target=0x3E02, opcode=0x60)
        after = rec(3, pc=0x3E02, sp_in=0xFF, cycles=4)
        text = "\n".join([cap(), start(), irq, rts, after,
                          end(instructions=3, cycles=12, return_proven=True,
                              return_pc=0x3E02)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "without an RTI"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_rti_must_return_to_the_interrupted_pc(self):
        text = self.stream(
            irq_record(1, pc=0x3E02, pc_to=0x3E80, sp_in=0xFF, sp=0xFC),
            rti_record(2, pc=0x3E80, target=0x3E03, sp_in=0xFC, sp=0xFF),
            rec(3, pc=0x3E03, sp_in=0xFF, cycles=4),
            end_kwargs=dict(return_pc=0x3E03))
        with self.assertRaisesRegex(ne.NativeRecordError, "interrupted PC"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_handler_must_be_entered_at_the_vector_target(self):
        text = self.stream(
            irq_record(1, pc=0x3E02, pc_to=0x3E80, sp_in=0xFF, sp=0xFC),
            rti_record(2, pc=0x3E81, target=0x3E02, sp_in=0xFC, sp=0xFF),
            rec(3, pc=0x3E02, sp_in=0xFF, cycles=4))
        with self.assertRaisesRegex(ne.NativeRecordError, "vector handler entry"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_multiple_irq_entries_are_refused(self):
        first = irq_record(1, pc=0x3E02, pc_to=0x3E80, sp_in=0xFF, sp=0xFC)
        second = irq_record(2, pc=0x3E02, pc_to=0x3E80, sp_in=0xFF, sp=0xFC,
                            p_in=0x04, p=0x04)
        rti = rti_record(3, pc=0x3E80, target=0x3E02, sp_in=0xFC, sp=0xFF)
        after = rec(4, pc=0x3E02, sp_in=0xFF, cycles=4)
        text = "\n".join([cap(), start(), first, second, rti, after,
                          end(instructions=4, cycles=16, return_proven=True,
                              return_pc=0x3E02)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "exactly one interrupt"):
            ne.parse_record_stream(text).to_observation(entry_state())

    def test_irq_frame_must_be_three_bytes(self):
        line = irq_record(1, pc=0x3E02, pc_to=0x3E80, sp_in=0xFF, sp=0xFD)
        text = "\n".join([cap(), start(), line,
                          end(instructions=1, cycles=4, return_proven=False,
                              return_pc=None)]) + "\n"
        with self.assertRaisesRegex(ne.NativeRecordError, "push three bytes"):
            ne.parse_record_stream(text)


class NativeBlockTransferTests(unittest.TestCase):
    """Every block opcode stays attributed as block and refused."""

    OPCODES = (0x73, 0xC3, 0xD3, 0xE3, 0xF3)  # TII/TDD/TIN/TIA/TAI

    def observation(self, opcode, addr, width):
        text = "\n".join([
            cap(), start(),
            rec(1, cycles=4, opcode=opcode,
                writes=[write(addr, width=width, value=None, kind="block")]),
            end(status="rejected", reason="write_outside_allowlist",
                instructions=1, cycles=4, return_proven=False,
                return_pc=None, writes=1),
        ]) + "\n"
        return ne.parse_record_stream(text).to_observation(entry_state())

    def test_every_block_opcode_is_attributed_and_refused(self):
        for opcode in self.OPCODES:
            for addr, width in ((0x3E50, 1), (0x3E50, 2), (0x3E50, 8),
                                (0x1802, 1), (0x5000, 1)):
                with self.subTest(opcode=opcode, addr=addr, width=width):
                    observation = self.observation(opcode, addr, width)
                    self.assertEqual(observation.abort,
                                     ne.ABORT_BLOCK_TRANSFER)
                    self.assertFalse(observation.returned)

    def test_block_with_unknown_operand_is_still_block(self):
        text = "\n".join([
            cap(), start(),
            rec(1, cycles=4, opcode=0x73,
                writes=[write(None, width=None, value=None, kind="block")]),
            end(status="rejected", reason="write_outside_allowlist",
                instructions=1, cycles=4, return_proven=False,
                return_pc=None, writes=1),
        ]) + "\n"
        observation = ne.parse_record_stream(text).to_observation(entry_state())
        self.assertEqual(observation.abort, ne.ABORT_BLOCK_TRANSFER)

    def test_block_to_a_forbidden_region_is_refused(self):
        # $1802 is always refused by the MMIO policy; the block refusal comes
        # first because the transfer is not attributable to one store.
        observation = self.observation(0x73, 0x1802, 1)
        self.assertEqual(observation.abort, ne.ABORT_BLOCK_TRANSFER)
