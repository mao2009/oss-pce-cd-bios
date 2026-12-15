"""Host checks of the caller-SP guard helpers in tests/integration/geargrafx_dev_mul16s.py (#1241 R1/R2).

These exercise the stack-layout definition and the judge with synthetic probe output only; they do not run the
routine or the pinned Geargrafx core. The real-core integration run remains the evidence for the guard itself.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests/integration"))
import geargrafx_dev_mul16s as g  # noqa: E402


def fake_body_run(work_ram, mpr, loaded_mpr, routine_steps=0):
    return {
        "obs": {"final": {"work_ram_hex": work_ram.hex(), "mpr": mpr},
                "loaded": {"mpr": loaded_mpr}},
        "summary": {"routine_steps": routine_steps},
    }


def fake_disp_run(mpr_changes=0):
    return {"summary": {"mpr_changes": mpr_changes}}


def diag_frame(slot, pre_jsr_sp, p_after, body_steps=0, mpr_changes=0, product=0):
    """Synthetic probe output for one guarded call: only the fields judge_guard reads."""
    pre_push_sp, operands = g.guard_layout(pre_jsr_sp)
    ram = bytearray(0x2000)
    for addr in range(pre_push_sp + 1, 0x100):
        ram[0x100 + addr] = g.SENTINEL
    diag = bytearray(12)
    diag[0], diag[1], diag[2] = g.GUARD_A, g.GUARD_X, g.GUARD_Y
    diag[3] = pre_jsr_sp                       # S after the call returned
    diag[4] = p_after
    diag[5:9] = product.to_bytes(4, "little")[::-1]  # popped bytes, top first
    diag[9] = pre_push_sp                     # S after the four pops
    diag[10] = 0x5A                           # reached-post magic
    diag[11] = pre_jsr_sp                     # measured pre-JSR S
    ram[g.GUARD_DIAG - 0x2000:g.GUARD_DIAG - 0x2000 + 12] = diag
    if not body_steps:  # reject: operands must still be on the stack
        for addr, want in zip(operands, reversed(g.GUARD_OPERANDS)):
            ram[0x100 + addr] = want
    mpr = [0] * 8
    mpr[6], mpr[7] = 0, 0
    loaded = list(mpr)
    return fake_body_run(bytes(ram), mpr, loaded, body_steps), fake_disp_run(mpr_changes)


class GuardLayoutTests(unittest.TestCase):
    def test_boundary_values_are_pre_jsr_8bit(self):
        for slot, kinds in g.GUARD_BOUNDARY.items():
            for kind, sps in kinds.items():
                for sp in sps:
                    pre_push_sp, operands = g.guard_layout(sp)
                    self.assertLessEqual(pre_push_sp, 0xFF, (slot, kind, sp))
                    self.assertEqual(operands, [(sp + 1 + k) & 0xFF for k in range(4)])

    def test_ceiling_is_fb_and_above_wraps(self):
        # $FB (pre-push $FF) is the last accepted caller SP; $FC-$FF are still
        # constructible layouts, they just wrap the pushes through $00.
        self.assertEqual(g.guard_layout(0xFB), (0xFF, [0xFC, 0xFD, 0xFE, 0xFF]))
        self.assertEqual(g.guard_layout(0xFF), (0x03, [0x00, 0x01, 0x02, 0x03]))

    def test_arithmetic_caller_sps_still_use_pre_push_ff(self):
        # CALLER_SPS is the arithmetic guest's S before the pushes; $FF is legitimate there and is
        # a different basis from the guard's pre-JSR caller SP.
        self.assertIn(0xFF, g.CALLER_SPS)

    def test_p_is_captured_before_tsx(self):
        entry = 0xE000 + 3 * 0x4F
        source = g.guard_guest_source(0x40, entry)
        self.assertLess(source.index("stx DIAG+11"), source.index(f"jsr ${entry:04X}"))
        after_call = source.split(f"jsr ${entry:04X}")[1]
        self.assertLess(after_call.index("php"), after_call.index("tsx"))


class GuardJudgeTests(unittest.TestCase):
    def test_correct_reject_passes(self):
        body_run, disp_run = diag_frame(0x4F, 0x0E, g.GUARD_P_BEFORE | 0x10 | 0x01)
        self.assertEqual(g.judge_guard(0x4F, 0x0E, body_run, disp_run), [])

    def test_correct_accept_passes(self):
        product = g.model.expected(0x8000, 0x0001)
        body_run, disp_run = diag_frame(0x4F, 0x10, g.GUARD_P_BEFORE | 0x10, body_steps=40, mpr_changes=1,
                                        product=product)
        self.assertEqual(g.judge_guard(0x4F, 0x10, body_run, disp_run, product), [])

    def test_reject_without_c1_signal_is_rejected(self):  # negative control: SEC -> CLC
        body_run, disp_run = diag_frame(0x4F, 0x0E, g.GUARD_P_BEFORE | 0x10)  # caller C=0 kept, no SEC
        problems = g.judge_guard(0x4F, 0x0E, body_run, disp_run)
        self.assertTrue(any(p.startswith("reject C=1 signal missing") for p in problems), problems)

    def test_ff_caller_sp_is_a_reject_not_relabelled(self):
        # R1: $FF is the pre-push value. As a pre-JSR caller SP it wraps, so it must not be
        # silently reinterpreted as $FF before the pushes (the old txs special case). It is
        # judged as the wrapped reject: a reject trace passes, an accept trace fails.
        body_run, disp_run = diag_frame(0x4F, 0xFF, g.GUARD_P_BEFORE | 0x10 | 0x01)
        self.assertEqual(g.judge_guard(0x4F, 0xFF, body_run, disp_run), [])
        body_run, disp_run = diag_frame(0x4F, 0xFF, g.GUARD_P_BEFORE | 0x10, body_steps=40, mpr_changes=1)
        problems = g.judge_guard(0x4F, 0xFF, body_run, disp_run)
        self.assertTrue(any(p.startswith("body executed on a reject case") for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
