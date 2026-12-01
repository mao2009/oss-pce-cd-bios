#!/usr/bin/env python3
"""Wave3 W9: host-only Tier1 guards for block-transfer + stack/MPR save/restore.

Host-only, synthetic inputs. No emulator, no ROM, no BIOS byte, no build, no
./rom/ content is read. The tests judge the host models only:

* ``tools/peek_table.py`` -- TII/TIN/TDD/TIA/TAI fetch order, fail-closed
  peek, per-byte address sequences, self-overwrite detection.
* block matrices -- ``tests/integration/geargrafx_block_transfer_matrix.py``
  (``addr_lists``), ``tools/c3_rules_transfer.py`` (``sequences``),
  ``tools/block_xfer_audit.py`` (``destination_set``/``audit``) and
  ``tools/block_device_predeny.py`` (``destination_set``/``preflight``).
* ``tools/mpr1_stack_contract.py`` -- MPR1=$F8 allow side, TAM vs direct
  paths, IRQ window, CPU stack page, plus a small host-side MPR
  save/restore-balance shadow model built on the contract verdicts (the
  model here only counts pushes/pops; allow/deny comes from the contract).

Verdicts here are HOST_MODEL judgments. They never claim real-core or
hardware behaviour.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))

import tools.peek_table as peek  # noqa: E402
import tools.block_xfer_audit as audit_mod  # noqa: E402
import tools.block_device_predeny as predeny  # noqa: E402
import tools.c3_rules_transfer as c3t  # noqa: E402
import tools.mpr1_stack_contract as mprc  # noqa: E402
from geargrafx_block_transfer_matrix import addr_lists  # noqa: E402

MPR_WRAM = [0x00, 0xF8, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
OP_INDEX = {"TII": 0, "TIN": 1, "TIA": 2, "TDD": 3, "TAI": 4}
OPCODE_OF = {v: k for k, v in peek.BLOCK_OPCODES.items()}


def make_backing(cells=None, unmapped=()):
    wram = bytearray(0x2000)
    rom = bytearray([0xEA] * 0x2000)
    for addr, value in (cells or {}).items():
        bank = MPR_WRAM[(addr >> 13) & 7]
        if bank == 0xF8:
            wram[addr & 0x1FFF] = value
        elif bank == 0x00:
            rom[addr & 0x1FFF] = value
    backing = {0xF8: bytes(wram), 0x00: bytes(rom)}
    for bank in unmapped:
        backing.pop(bank, None)
    return backing


def block_cells(pc, op, src=0x3E80, dst=0x3E90, length=4):
    return {pc: op, pc + 1: src & 0xFF, pc + 2: (src >> 8) & 0xFF,
            pc + 3: dst & 0xFF, pc + 4: (dst >> 8) & 0xFF,
            pc + 5: length & 0xFF, pc + 6: (length >> 8) & 0xFF}


class MprShadow:
    """Tiny host-side MPR save/restore balance model.

    Allow/deny for each write comes from ``mpr1_stack_contract``; this class
    only tracks push/pop balance. ``save`` pushes the current bank and applies
    the new one; ``restore`` pops and re-applies the saved bank. Balanced
    means the stack is empty at the end and every applied value passed the
    contract.
    """

    def __init__(self, initial=0xF8):
        self.current = initial
        self.stack = []
        self.ok = True

    def save(self, new_bank, index):
        verdict, _ = mprc.check_mpr1_write(mprc.PATH_TAM, new_bank, index)
        self.stack.append(self.current)
        if verdict != mprc.PASS:
            # Still record the attempted value so restore-shape tests are
            # deterministic; the failure flag is what the tests judge.
            self.ok = False
        self.current = new_bank
        return verdict

    def restore(self, index):
        if not self.stack:
            self.ok = False
            return "UNDERFLOW"
        saved = self.stack.pop()
        verdict, _ = mprc.check_mpr1_write(mprc.PATH_TAM, saved, index)
        if verdict != mprc.PASS:
            self.ok = False
        self.current = saved
        return verdict

    def balanced(self):
        return len(self.stack) == 0 and self.ok


class BlockOpcodeTableTests(unittest.TestCase):
    def test_all_five_opcodes_mapped(self):
        self.assertEqual(set(peek.BLOCK_OPCODES.values()),
                         {"TII", "TIN", "TDD", "TIA", "TAI"})
        self.assertEqual(peek.BLOCK_OPCODES[0x73], "TII")
        self.assertEqual(peek.BLOCK_OPCODES[0xC3], "TDD")
        self.assertEqual(peek.BLOCK_OPCODES[0xD3], "TIN")
        self.assertEqual(peek.BLOCK_OPCODES[0xE3], "TIA")
        self.assertEqual(peek.BLOCK_OPCODES[0xF3], "TAI")

    def test_tam_opcode_distinct_from_block(self):
        self.assertEqual(peek.TAM_OPCODE, 0x53)
        self.assertNotIn(peek.TAM_OPCODE, peek.BLOCK_OPCODES)

    def test_unknown_op_rejected_everywhere(self):
        with self.assertRaises(ValueError):
            peek.transfer_sequences("TXY", 0x2000, 0x2100, 4)
        with self.assertRaises(ValueError):
            audit_mod.destination_set("TXY", 0x2100, 4)
        with self.assertRaises(ValueError):
            predeny.destination_set("TXY", 0x2100, 4)
        refused = predeny.preflight("TXY", 0x2000, 0x2100, 4, MPR_WRAM,
                                      (0x0000, 0x10000), {0x00, 0xF8})
        self.assertEqual(refused["verdict"], "REFUSED_PREEXEC")
        self.assertEqual(refused["reason"], "unknown_op")

    def test_opcode_names_match_matrix_ops(self):
        self.assertEqual(set(OP_INDEX), set(peek.BLOCK_OPCODES.values()))
        self.assertEqual(set(OP_INDEX), set(predeny.OPS))
        self.assertEqual(set(OP_INDEX), set(audit_mod.OPS))


class LengthEdgeTests(unittest.TestCase):
    def test_len0_expands_65536_all_ops(self):
        for name in OP_INDEX:
            with self.subTest(op=name):
                srcs, dsts = peek.transfer_sequences(name, 0x2000, 0x2100, 0)
                self.assertEqual(len(srcs), 0x10000)
                self.assertEqual(len(dsts), 0x10000)

    def test_len0_must_be_refused_before_any_step(self):
        # len 0 is never executed on-core; the host model computes it but the
        # caller must refuse. Both static gates stay BLOCKED and count worst case.
        # A full 64 KiB sweep always crosses forbidden MMIO on the source or
        # destination side, so the preflight refuses len 0 before any step.
        for op in ("TII", "TIN", "TDD", "TIA", "TAI"):
            with self.subTest(op=op):
                got = predeny.preflight(op, 0x2000, 0x2100, 0, MPR_WRAM,
                                        (0x0000, 0x10000), {0x00, 0xF8})
                self.assertEqual(got["verdict"], "REFUSED_PREEXEC")
                self.assertEqual(got["gate"], predeny.BLOCKED)
                self.assertEqual(got["execution"], predeny.BLOCKED)
        judged = audit_mod.audit("TII", 0x2000, 0x2100, 0,
                                 audit_mod.policy_from_mpr(MPR_WRAM, {0x00, 0xF8},
                                                           (0x2000, 0x4000)))
        self.assertEqual(judged["gate"], audit_mod.BLOCKED)
        self.assertEqual(judged["stores_in_one_instruction"], 0x10000)

    def test_len1_single_byte_all_ops(self):
        for name in OP_INDEX:
            with self.subTest(op=name):
                srcs, dsts = peek.transfer_sequences(name, 0x3E80, 0x3E90, 1)
                self.assertEqual(srcs, [0x3E80])
                self.assertEqual(dsts, [0x3E90])

    def test_len1_matches_matrix(self):
        for name, index in OP_INDEX.items():
            with self.subTest(op=name):
                srcs, dsts = peek.transfer_sequences(name, 0x3E80, 0x3E90, 1)
                es, ed = addr_lists(index, 0x3E80, 0x3E90, 1)
                self.assertEqual(srcs, es)
                self.assertEqual(dsts, ed)

    def test_len_max_ffff_counts_65535(self):
        srcs, dsts = peek.transfer_sequences("TII", 0x2000, 0x2100, 0xFFFF)
        self.assertEqual(len(srcs), 0xFFFF)
        self.assertEqual(dsts[-1], (0x2100 + 0xFFFE) & 0xFFFF)

    def test_len_max_wrap_exact_tdd(self):
        srcs, dsts = peek.transfer_sequences("TDD", 0x0100, 0x0200, 0xFFFF)
        self.assertEqual(len(srcs), 0xFFFF)
        self.assertEqual(dsts[-1], (0x0200 - 0xFFFE) & 0xFFFF)

    def test_len0_tin_single_destination_but_max_stores(self):
        judged = audit_mod.audit("TIN", 0x2000, 0x2100, 0,
                                 lambda _a: True)
        self.assertEqual(judged["distinct_destinations"], 1)
        self.assertEqual(judged["stores_in_one_instruction"], 0x10000)
        dset = predeny.destination_set("TIN", 0x2100, 0)
        self.assertEqual(dset, {0x2100})

    def test_bad_length_rejected(self):
        with self.assertRaises(ValueError):
            peek.transfer_sequences("TII", 0x2000, 0x2100, 0x10001)
        bad = predeny.preflight("TII", 0x2000, 0x2100, 0x10001, MPR_WRAM,
                                (0x2000, 0x4000), {0x00, 0xF8})
        self.assertEqual(bad["verdict"], "REFUSED_PREEXEC")


class SequenceShapeTests(unittest.TestCase):
    def test_tii_increments_both(self):
        srcs, dsts = peek.transfer_sequences("TII", 0x3E80, 0x3E90, 4)
        self.assertEqual(srcs, [0x3E80, 0x3E81, 0x3E82, 0x3E83])
        self.assertEqual(dsts, [0x3E90, 0x3E91, 0x3E92, 0x3E93])

    def test_tdd_decrements_both(self):
        srcs, dsts = peek.transfer_sequences("TDD", 0x3E80, 0x3E90, 4)
        self.assertEqual(srcs, [0x3E80, 0x3E7F, 0x3E7E, 0x3E7D])
        self.assertEqual(dsts, [0x3E90, 0x3E8F, 0x3E8E, 0x3E8D])

    def test_tin_destination_fixed_source_increments(self):
        srcs, dsts = peek.transfer_sequences("TIN", 0x3E80, 0x3E90, 4)
        self.assertEqual(srcs, [0x3E80, 0x3E81, 0x3E82, 0x3E83])
        self.assertEqual(dsts, [0x3E90] * 4)

    def test_tia_destination_alternates(self):
        srcs, dsts = peek.transfer_sequences("TIA", 0x3E80, 0x4080, 4)
        self.assertEqual(srcs, [0x3E80, 0x3E81, 0x3E82, 0x3E83])
        self.assertEqual(dsts, [0x4080, 0x4081, 0x4080, 0x4081])

    def test_tai_source_alternates_destination_increments(self):
        srcs, dsts = peek.transfer_sequences("TAI", 0x3E80, 0x3E90, 4)
        self.assertEqual(srcs, [0x3E80, 0x3E81, 0x3E80, 0x3E81])
        self.assertEqual(dsts, [0x3E90, 0x3E91, 0x3E92, 0x3E93])

    def test_peek_matches_c3_and_matrix_all_ops(self):
        for name, index in OP_INDEX.items():
            with self.subTest(op=name):
                srcs, dsts = peek.transfer_sequences(name, 0x3E80, 0x3E90, 4)
                es, ed = addr_lists(index, 0x3E80, 0x3E90, 4)
                self.assertEqual(srcs, es)
                self.assertEqual(dsts, ed)
                cs, cd = c3t.sequences(name.lower(), 0x3E80, 0x3E90, 4)
                self.assertEqual(srcs, cs)
                self.assertEqual(dsts, cd)


class OverlapTests(unittest.TestCase):
    def test_direct_self_overwrite_detected(self):
        _s, dsts = peek.transfer_sequences("TII", 0x3E80, 0x3E00, 4)
        self.assertTrue(peek.overlaps_instruction(0x3E00, dsts))

    def test_no_overlap_clean(self):
        _s, dsts = peek.transfer_sequences("TII", 0x3E80, 0x3E90, 4)
        self.assertFalse(peek.overlaps_instruction(0x3E00, dsts))

    def test_wrap_overlap_at_top_of_memory(self):
        pc = 0xFFFD
        _s, dsts = peek.transfer_sequences("TII", 0x2000, 0xFFFF, 4)
        # dsts = FFFF, 0000, 0001, 0002; instruction owns FFFD..0003 w/ wrap.
        self.assertTrue(peek.overlaps_instruction(pc, dsts))

    def test_tdd_backward_overlap(self):
        _s, dsts = peek.transfer_sequences("TDD", 0x3E80, 0x3E03, 4)
        # dsts = 3E03, 3E02, 3E01, 3E00 hits the instruction at 3E00.
        self.assertTrue(peek.overlaps_instruction(0x3E00, dsts))

    def test_overlap_len1_single_byte(self):
        _s, dsts = peek.transfer_sequences("TIN", 0x3E80, 0x3E02, 1)
        self.assertTrue(peek.overlaps_instruction(0x3E00, dsts))
        _s2, dsts2 = peek.transfer_sequences("TIN", 0x3E80, 0x3E90, 1)
        self.assertFalse(peek.overlaps_instruction(0x3E00, dsts2))


class HwPageDenyTests(unittest.TestCase):
    def test_hw_bank_never_peekable(self):
        self.assertFalse(peek.is_peekable(0xFF))
        self.assertFalse(peek.is_peekable(0xFF, has_mapping=True))

    def test_fetch_t_hw_opcode_fail_closed(self):
        mpr = [0x00, 0xF8, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00]
        backing = make_backing({})
        got = peek.fetch_t(0x4000, mpr, backing)
        self.assertFalse(got["ok"])
        self.assertEqual(got["reason"], "fail_closed")

    def test_fetch_d_hw_operand_fail_closed(self):
        mpr = [0x00, 0xF8, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00]
        backing = make_backing({0x3FFF: 0x53})
        got = peek.fetch_d(0x3FFF, mpr, backing)
        self.assertFalse(got["ok"])
        self.assertEqual(got["reason"], "fail_closed")

    def test_peek_byte_hw_mapped_page_denied(self):
        mpr = [0xFF] * 8
        backing = make_backing(block_cells(0x3E00, 0x73))
        ok, _ = peek.peek_byte(0x0000, mpr, backing)
        self.assertFalse(ok)

    def test_audit_hw_policy_refuses(self):
        mpr = [0x00, 0xF8, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00]
        judged = audit_mod.audit("TII", 0x2000, 0x4000, 4,
                                 audit_mod.policy_from_mpr(mpr, {0xF8, 0x00},
                                                           (0x0000, 0x10000)))
        self.assertEqual(judged["verdict"], "REFUSED_STATIC")
        self.assertEqual(judged["gate"], audit_mod.BLOCKED)

    def test_predeny_ff_mpr_refused(self):
        mpr = [0xFF] * 8
        got = predeny.preflight("TII", 0x2000, 0x2100, 4, mpr,
                                (0x0000, 0x10000), {0xF8})
        self.assertEqual(got["verdict"], "REFUSED_PREEXEC")
        self.assertEqual(got["reason"], "ff_mpr")

    def test_predeny_forbidden_mmio_refused(self):
        got = predeny.preflight("TII", 0x2000, 0x1802, 4, MPR_WRAM,
                                (0x0000, 0x10000), {0x00, 0xF8, 0xFF})
        self.assertEqual(got["verdict"], "REFUSED_PREEXEC")
        self.assertEqual(got["reason"], "dst_forbidden_mmio")


class MprSaveRestoreBalanceTests(unittest.TestCase):
    def test_only_f8_allowed_as_stack_bank(self):
        for value in range(256):
            with self.subTest(value=value):
                verdict, _ = mprc.check_stack_bank(value)
                self.assertEqual(verdict,
                                 mprc.PASS if value == 0xF8 else mprc.FAIL)

    def test_init_must_be_f8_at_index0(self):
        self.assertEqual(mprc.check_initial_state(None, 0xF8, 0)[0], mprc.PASS)
        self.assertEqual(mprc.check_initial_state(0xFF, 0xF8, 0)[0], mprc.PASS)
        self.assertEqual(mprc.check_initial_state(None, None, 0)[0], mprc.BLOCKED)
        self.assertEqual(mprc.check_initial_state(None, 0xF8, 1)[0], mprc.FAIL)
        self.assertEqual(mprc.check_initial_state(None, 0xFF, 0)[0], mprc.FAIL)

    def test_tam_write_non_f8_denied(self):
        verdict, _ = mprc.check_mpr1_write(mprc.PATH_TAM, 0xFF, 5)
        self.assertEqual(verdict, mprc.FAIL)
        verdict, _ = mprc.check_mpr1_write(mprc.PATH_TAM, 0xF8, 5)
        self.assertEqual(verdict, mprc.PASS)

    def test_direct_setmpr_midrun_denied(self):
        self.assertEqual(
            mprc.check_mpr1_write(mprc.PATH_DIRECT_SETMPR, 0xF8, 0)[0], mprc.PASS)
        self.assertEqual(
            mprc.check_mpr1_write(mprc.PATH_DIRECT_SETMPR, 0xF8, 3)[0], mprc.FAIL)

    def test_save_restore_balanced_pass(self):
        sh = MprShadow(0xF8)
        # $F8 -> $F8 round-trip is the only TAM shape that passes; balance holds.
        self.assertEqual(sh.save(0xF8, 1), mprc.PASS)
        self.assertEqual(sh.restore(2), mprc.PASS)
        self.assertTrue(sh.balanced())
        self.assertEqual(sh.current, 0xF8)

    def test_save_restore_unbalanced_fail(self):
        sh = MprShadow(0xF8)
        sh.save(0xF8, 1)
        self.assertFalse(sh.balanced())

    def test_save_restore_wrong_value_fail(self):
        sh = MprShadow(0xF8)
        self.assertEqual(sh.save(0xFF, 1), mprc.FAIL)
        self.assertFalse(sh.balanced())

    def test_save_restore_nested_balanced(self):
        sh = MprShadow(0xF8)
        sh.save(0xF8, 1)
        sh.save(0xF8, 2)
        sh.restore(3)
        sh.restore(4)
        self.assertTrue(sh.balanced())

    def test_restore_underflow_not_balanced(self):
        sh = MprShadow(0xF8)
        self.assertEqual(sh.restore(1), "UNDERFLOW")
        self.assertFalse(sh.balanced())


class IrqWindowTests(unittest.TestCase):
    def test_irq_overlap_unmeasured(self):
        verdict, _ = mprc.judge_irq_window(True, True, False)
        self.assertEqual(verdict, mprc.UNMEASURED)
        verdict, _ = mprc.judge_irq_window(True, False, True)
        self.assertEqual(verdict, mprc.UNMEASURED)

    def test_irq_unknown_blocked_never_pass(self):
        for asserted, pending in ((None, False), (False, None), (None, None)):
            with self.subTest(asserted=asserted, pending=pending):
                verdict, _ = mprc.judge_irq_window(True, asserted, pending)
                self.assertEqual(verdict, mprc.BLOCKED)
                verdict, _ = mprc.judge_irq_window(False, asserted, pending)
                self.assertEqual(verdict, mprc.BLOCKED)

    def test_no_mpr_change_no_irq_pass(self):
        verdict, _ = mprc.judge_irq_window(False, False, False)
        self.assertEqual(verdict, mprc.PASS)

    def test_stack_address_cpu_page_only(self):
        self.assertEqual(mprc.check_stack_address(0x21F8)[0], mprc.PASS)
        self.assertEqual(mprc.check_stack_address(0x01F8)[0], mprc.FAIL)
        self.assertEqual(mprc.check_stack_address(None)[0], mprc.BLOCKED)


if __name__ == "__main__":
    unittest.main()
