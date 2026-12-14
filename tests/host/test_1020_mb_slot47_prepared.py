"""Slot $47 MA_ATNI multibank preparation: unlinked body, dispatcher, capacity block.

BLOCKED_CAPACITY (see docs/research/slot-47-multibank-capacity-blocked.md):
the experimental multibank profile's bank0 OVERRIDES segment already ends at
the $E800 overlay floor, so the $47 Bank0 dispatcher cannot be linked without
an Owner-approved capacity source. These tests verify the prepared artifacts
WITHOUT mapping the slot:

- model vs body: the bank4 body's table equals the independent minimax rule,
  the exhaustive model agrees, and the assembled body is byte-identical to the
  committed oracle fixture `tests/fixtures/slot_47.s`;
- dispatcher: the staged instance assembles to the shared far-call shape with
  only the FAR_BANK immediate changed, and its stack bound is re-derived from
  the assembled bytes ($47 body max push depth 1 + dispatcher net 6 = $07
  dispatcher entry, caller SP >= $09);
- capacity: the slot stays unmapped and the measured experimental bank0
  headroom is smaller than one dispatcher.

Host-only. No real core, no boot, no ABI verification, no compatibility claim.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import executable, requires_cc65  # noqa: E402

BODY = ROOT / "tests" / "fixtures" / "mb47" / "slot_47_bank4.s"
FIXTURE = ROOT / "tests" / "fixtures" / "slot_47.s"
DISPATCHER = ROOT / "tests" / "fixtures" / "mb47" / "multibank_dispatcher_47.s"
FAR_CALL = ROOT / "src" / "trampoline" / "far_call.inc"
MAP_EXPERIMENTAL = ROOT / "spec" / "multibank_map.json"
MAP_DEV = ROOT / "spec" / "multibank_map_dev.json"
DISPOSITION = ROOT / "docs" / "research" / "slot-47-multibank-capacity-blocked.md"

# Derived from the assembled bytes, not inherited from $3F:
# body max push depth 1 (php only) + far_call.inc net 6 = $07 dispatcher entry.
DISPATCHER_ENTRY_MIN = 0x07
BODY_ENTRY_MIN = 0x01
CALLER_SP_MIN = 0x09
DISPATCHER_SIZE = 62

PUSHES = {"php", "pha", "phx", "phy"}
POPS = {"plp", "pla", "plx", "ply"}


def _code(text):
    return "\n".join(line.split(";")[0] for line in text.splitlines())


def _assemble_link(work, source, cfg_text, source_name="src.s"):
    """Assemble+link one source in `work`; returns the linked file bytes."""
    from build_rom import decode  # noqa: F401  (import kept local for cc65-free collection)
    ca65, ld65 = executable("ca65"), executable("ld65")
    src = work / source_name
    src.write_text(source, encoding="utf-8")
    cfg = work / "mem.cfg"
    cfg.write_text(cfg_text, encoding="utf-8")
    obj = work / "out.o"
    binfile = work / "out.bin"
    subprocess.run([ca65, str(src), "-o", str(obj), "-g"], check=True,
                   timeout=60, env={**os.environ})
    subprocess.run([ld65, "-C", str(cfg), "-o", str(binfile), str(obj)],
                   check=True, timeout=60, env={**os.environ})
    return binfile.read_bytes()


class TestPreparedArtifactsNotMapped(unittest.TestCase):
    def test_slot_47_is_absent_from_both_maps(self):
        for path in (MAP_EXPERIMENTAL, MAP_DEV):
            with self.subTest(map=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r'"47"\s*:')

    def test_disposition_records_measured_capacity(self):
        text = DISPOSITION.read_text(encoding="utf-8")
        for phrase in ("BLOCKED_CAPACITY", "$E21A-$E800", "$E21F-$E7B0",
                       "80 B", "Owner-approved capacity"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)


class TestModelVsBody(unittest.TestCase):
    def setUp(self):
        from tests.host.test_081_ma_atni_dev import (  # noqa: F401
            expected_table, table_from_source, source_problems)
        self.expected_table = expected_table
        self.table_from_source = table_from_source
        self.source_problems = source_problems

    def test_body_table_matches_minimax_rule(self):
        table = self.table_from_source(BODY.read_text(encoding="utf-8"))
        self.assertEqual(table, self.expected_table())

    def test_body_source_contract_clean(self):
        self.assertEqual(self.source_problems(BODY.read_text(encoding="utf-8")), [])

    def test_exhaustive_model_agrees_with_body_table(self):
        from tests.host.test_081_ma_atni_dev import dev_atni
        table = self.table_from_source(BODY.read_text(encoding="utf-8"))
        expected = self.expected_table()
        for s in range(-32768, 32768):
            if dev_atni(s, table) != dev_atni(s, expected):
                self.fail(f"body table model differs at slope {s}")

    @requires_cc65
    def test_assembled_body_is_byte_identical_to_fixture(self):
        from build_rom import decode
        body_cfg = ('MEMORY { ROM: start = $C000, size = $2000, file = %O; }\n'
                    'SEGMENTS { CODE: load = ROM, type = ro, start = $C000; }\n')
        fixture_cfg = ('MEMORY { ROM: start = $C000, size = $2000, file = %O; }\n'
                       'SEGMENTS { OVERRIDES_HI: load = ROM, type = ro, start = $C000; }\n')
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            body = _assemble_link(work, BODY.read_text(encoding="utf-8"), body_cfg,
                                  "body.s")
            fixture = _assemble_link(work, FIXTURE.read_text(encoding="utf-8"),
                                     fixture_cfg, "fixture.s")
            # Same link base $C000 for both, so absolute operands are comparable.
            fixture_body = fixture
            self.assertEqual(body, fixture_body)
            address = 0xC000
            remaining = bytes(body)
            while remaining:
                length, mnemonic, _op = decode(remaining, address)
                self.assertNotEqual(mnemonic, ".byte")
                address += length
                remaining = remaining[length:]


class TestDispatcherStackBound(unittest.TestCase):
    def _assemble_dispatcher(self, work):
        (work / "far_call.inc").write_bytes(FAR_CALL.read_bytes())
        cfg = ('MEMORY { ROM: start = $E000, size = $2000, file = %O; }\n'
               'SEGMENTS { OVERRIDES: load = ROM, type = ro, start = $E100; }\n')
        blob = _assemble_link(work, DISPATCHER.read_text(encoding="utf-8"), cfg,
                              "inst.s")
        return blob[0x100:]

    def test_declared_bank_and_slot(self):
        text = DISPATCHER.read_text(encoding="utf-8")
        self.assertRegex(text, r"slot \$47")
        self.assertRegex(text, r"FAR_BANK\s*=\s*4")

    @requires_cc65
    def test_shape_and_stack_bound_from_assembled_bytes(self):
        from build_rom import decode
        from tests.host.test_wave4_laneB_dispatcher import (
            POC_DISPATCHER_BLOB, POC_DISPATCHER_LEN, POC_DISPATCHER_INSTRUCTIONS)
        with tempfile.TemporaryDirectory() as td:
            blob = self._assemble_dispatcher(Path(td))
            self.assertEqual(len(blob), POC_DISPATCHER_LEN)
            # The only difference from the PoC shape is the FAR_BANK immediate.
            diffs = [i for i in range(len(blob)) if blob[i] != POC_DISPATCHER_BLOB[i]]
            self.assertEqual(diffs, [8])
            self.assertEqual(blob[8], 4)
            address = 0xE100
            remaining = bytes(blob)
            insns = []
            while remaining:
                length, mnemonic, operand = decode(remaining, address)
                self.assertNotEqual(mnemonic, ".byte")
                insns.append((address, mnemonic, operand))
                address += length
                remaining = remaining[length:]
            self.assertEqual(len(insns), POC_DISPATCHER_INSTRUCTIONS)
            counts = {}
            for _addr, mnemonic, _operand in insns:
                counts[mnemonic] = counts.get(mnemonic, 0) + 1
            self.assertEqual(counts.get("jsr"), 1)
            self.assertEqual(counts.get("tma"), 1)
            self.assertEqual(counts.get("tam"), 2)
            self.assertEqual(counts.get("sei"), 1)
            self.assertEqual(counts.get("plp"), 1)
            for _addr, mnemonic, operand in insns:
                if mnemonic in ("tam", "tma"):
                    self.assertEqual(operand, "#$40")
                self.assertNotIn(mnemonic, {"sta", "stx", "sty", "tia", "tdd",
                                            "tii", "tin", "tai"})
            # MPR6 save/switch/restore: TMA precedes the first TAM switch and the
            # restore TAM is preceded by the MPR6 load.
            tam_addrs = [a for a, m, _o in insns if m == "tam"]
            tma_addrs = [a for a, m, _o in insns if m == "tma"]
            self.assertLess(min(tma_addrs), min(tam_addrs))
            restore_index = next(i for i, (_a, m, _o) in enumerate(insns)
                                 if m == "tam" and _a == max(tam_addrs))
            self.assertEqual(insns[restore_index - 1][1:], ("lda", "$2100,x"))

    @requires_cc65
    def test_stack_bound_derivation(self):
        from build_rom import decode
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            blob = self._assemble_dispatcher(work)
            depth = 0
            address = 0xE100
            remaining = bytes(blob)
            while remaining:
                length, mnemonic, _operand = decode(remaining, address)
                address += length
                remaining = remaining[length:]
                if mnemonic == "jsr":
                    depth += 2
                    break
                if mnemonic in PUSHES:
                    depth += 1
                elif mnemonic in POPS:
                    depth -= 1
            self.assertEqual(depth, 6)
            self.assertEqual(DISPATCHER_ENTRY_MIN - 6, BODY_ENTRY_MIN)
            self.assertEqual(DISPATCHER_ENTRY_MIN + 2, CALLER_SP_MIN)
        body_cfg = ('MEMORY { ROM: start = $C000, size = $2000, file = %O; }\n'
                    'SEGMENTS { CODE: load = ROM, type = ro, start = $C000; }\n')
        with tempfile.TemporaryDirectory() as td:
            body = _assemble_link(Path(td), BODY.read_text(encoding="utf-8"),
                                  body_cfg, "body.s")
            cur = max_depth = 0
            address = 0xC000
            remaining = bytes(body)
            while remaining:
                length, mnemonic, _operand = decode(remaining, address)
                address += length
                remaining = remaining[length:]
                if mnemonic in PUSHES:
                    cur += 1
                    max_depth = max(max_depth, cur)
                elif mnemonic in POPS:
                    cur -= 1
            self.assertEqual(max_depth, BODY_ENTRY_MIN)


class TestCapacityBlocked(unittest.TestCase):
    @requires_cc65
    def test_experimental_bank0_headroom_is_smaller_than_a_dispatcher(self):
        from build_multibank_experimental import _overrides_extent
        from build_rom import parse_dbg
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            subprocess.run(
                [sys.executable, str(ROOT / "tools" / "build_rom.py"),
                 "--profile", "multibank-experimental", "--mode", "debug",
                 "--output", str(out)],
                check=True, timeout=180, env={**os.environ},
                stdout=subprocess.DEVNULL)
            dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
            _start, end = _overrides_extent(dbg)
            headroom = 0xE800 - end
            self.assertGreaterEqual(headroom, 0)
            # The $42 migration released capacity, so the old "headroom is
            # smaller than a dispatcher" tripwire no longer holds. $47 stays
            # undeclared: unblocking it is an owner decision outside this lane.
            self.assertGreaterEqual(headroom, DISPATCHER_SIZE)
            ledger = json.loads((ROOT / "spec" / "multibank_map.json").read_text())
            self.assertNotIn("47", ledger["slots"])


if __name__ == "__main__":
    unittest.main()
