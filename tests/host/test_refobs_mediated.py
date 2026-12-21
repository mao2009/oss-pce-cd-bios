"""Host tests for the mediated memory/IO machine and the in-flight instruction meter.

Synthetic only: fake policies, an in-process instruction meter and plain Python
callables. No test reads ``./rom``, runs an emulator, executes a reference BIOS
or touches a real device. The machine never performs a device side effect, so a
recorded MMIO write is bookkeeping, never hardware evidence.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import budget, mediated, mmio  # noqa: E402
from refobs.contract import Limits, Refused  # noqa: E402

RAM_START, RAM_END = 0x2000, 0x4000


class RefusingPolicy:
    """Refuses every MMIO write and remembers what it was asked about."""

    def __init__(self, code="MMIO_FORBIDDEN"):
        self.code = code
        self.checked = []

    def check_mmio_write(self, addr, width):
        self.checked.append((addr, width))
        raise Refused(self.code)


class AllowingPolicy:
    """Allows MMIO writes but has no device to write to."""

    def __init__(self):
        self.checked = []

    def check_mmio_write(self, addr, width):
        self.checked.append((addr, width))


class MmioPolicy:
    """Delegates to the real pre-block, so the default allowlist is empty."""

    def __init__(self, allowlist=mmio.DEFAULT_ALLOWLIST):
        self.allowlist = allowlist

    def check_mmio_write(self, addr, width):
        mmio.check_mmio_write(addr, width, self.allowlist)


class CountingBudget:
    """Minimal budget: charges instructions and raises the runtime code."""

    def __init__(self, limit):
        self.limit = limit
        self.charged = 0

    def charge(self, instructions=1):
        if self.charged + instructions > self.limit:
            raise Refused("BUDGET_INSTRUCTIONS")
        self.charged += instructions


def loop_1000():
    total = 0
    for index in range(1000):
        total += index
    return total


class MediatedMachineTests(unittest.TestCase):
    def make(self, policy=None, **kwargs):
        return mediated.MediatedMachine(policy=policy or AllowingPolicy(), **kwargs)

    def test_ram_write_then_read_round_trips_and_is_recorded(self):
        machine = self.make()
        machine.write(0x2000, 0x34)
        machine.write(0x2000, 0x56)
        self.assertEqual(machine.read(0x2000), 0x56)
        self.assertEqual(machine.ram_writes, ((0x2000, 0x34, 1), (0x2000, 0x56, 1)))

    def test_width_two_is_little_endian_and_recorded(self):
        machine = self.make()
        machine.write(0x2002, 0x1234, 2)
        self.assertEqual(machine.read(0x2002, 2), 0x1234)
        self.assertEqual(machine.read(0x2002), 0x34)
        self.assertEqual(machine.read(0x2003), 0x12)
        self.assertEqual(machine.ram_writes, ((0x2002, 0x1234, 2),))

    def test_window_edges_are_inside_ram(self):
        machine = self.make()
        machine.write(RAM_START, 0xAA)
        machine.write(RAM_END - 1, 0xBB)
        self.assertEqual(machine.read(RAM_START), 0xAA)
        self.assertEqual(machine.read(RAM_END - 1), 0xBB)
        self.assertEqual(machine.mmio_writes, ())

    def test_work_ram_exposes_a_read_only_copy(self):
        machine = self.make()
        machine.write(0x2000, 0x7F)
        image = machine.work_ram
        self.assertIsInstance(image, bytes)
        self.assertEqual(len(image), RAM_END - RAM_START)
        self.assertEqual(image[0], 0x7F)
        self.assertEqual(image, machine.work_ram)

    def test_custom_ram_window_is_honoured(self):
        machine = self.make(ram_window=(0x3000, 0x3004))
        machine.write(0x3000, 0x99)
        self.assertEqual(machine.read(0x3000), 0x99)
        self.assertEqual(len(machine.work_ram), 4)
        policy = AllowingPolicy()
        other = self.make(policy=policy, ram_window=(0x3000, 0x3004))
        other.write(0x2000, 1)
        self.assertEqual(policy.checked, [(0x2000, 1)])
        self.assertEqual(other.ram_writes, ())

    def test_malformed_constructor_arguments_are_rejected(self):
        with self.assertRaises(ValueError):
            mediated.MediatedMachine(policy=object())
        with self.assertRaises(ValueError):
            mediated.MediatedMachine(policy=AllowingPolicy(), ram_window=(0x4000, 0x2000))
        with self.assertRaises(ValueError):
            mediated.MediatedMachine(policy=AllowingPolicy(), ram_window=(0x2000,))
        with self.assertRaises(ValueError):
            mediated.MediatedMachine(policy=AllowingPolicy(), ram_window=(0x1F000, 0x20000))

    def test_refused_mmio_is_checked_first_and_not_recorded(self):
        policy = RefusingPolicy()
        machine = self.make(policy=policy)
        with self.assertRaises(Refused) as caught:
            machine.write(0x1802, 0xFF)
        self.assertEqual(caught.exception.code, "MMIO_FORBIDDEN")
        self.assertEqual(policy.checked, [(0x1802, 1)])
        self.assertEqual(machine.mmio_writes, ())
        self.assertEqual(machine.ram_writes, ())

    def test_allowed_mmio_is_recorded_without_a_device_side_effect(self):
        policy = AllowingPolicy()
        machine = self.make(policy=policy)
        before = machine.work_ram
        machine.write(0x1F00, 0x55)
        machine.write(0x1F00, 0x66, 2)
        self.assertEqual(policy.checked, [(0x1F00, 1), (0x1F00, 2)])
        self.assertEqual(machine.mmio_writes, ((0x1F00, 1), (0x1F00, 2)))
        self.assertEqual(machine.ram_writes, ())
        self.assertEqual(machine.work_ram, before)
        with self.assertRaises(Refused) as caught:
            machine.read(0x1F00)
        self.assertEqual(caught.exception.code, "MEDIATED_READ_MMIO")

    def test_empty_allowlist_defaults_to_deny(self):
        machine = self.make(policy=MmioPolicy())
        with self.assertRaises(Refused) as caught:
            machine.write(0x1F00, 1)
        self.assertEqual(caught.exception.code, "MMIO_ALLOWLIST_EMPTY")
        self.assertEqual(machine.mmio_writes, ())

    def test_forbidden_address_refuses_even_when_allowlisted(self):
        machine = self.make(policy=MmioPolicy(frozenset({0x1802})))
        with self.assertRaises(Refused) as caught:
            machine.write(0x1802, 1)
        self.assertEqual(caught.exception.code, "MMIO_FORBIDDEN")
        self.assertEqual(machine.mmio_writes, ())

    def test_allowlisted_mmio_passes_the_real_preblock(self):
        machine = self.make(policy=MmioPolicy(frozenset({0x1F00})))
        machine.write(0x1F00, 1)
        self.assertEqual(machine.mmio_writes, ((0x1F00, 1),))
        with self.assertRaises(Refused):
            machine.write(0x1F01, 1)

    def test_span_straddling_the_window_is_mediated_as_mmio(self):
        policy = AllowingPolicy()
        machine = self.make(policy=policy)
        machine.write(RAM_END - 1, 0x1234, 2)
        self.assertEqual(policy.checked, [(RAM_END - 1, 2)])
        self.assertEqual(machine.mmio_writes, ((RAM_END - 1, 2),))
        self.assertEqual(machine.ram_writes, ())
        self.assertEqual(machine.work_ram[-1], 0)

    def test_reads_outside_ram_are_refused(self):
        machine = self.make()
        for addr in (0x0000, RAM_START - 1, RAM_END):
            with self.subTest(addr=hex(addr)):
                with self.assertRaises(Refused) as caught:
                    machine.read(addr)
                self.assertEqual(caught.exception.code, "MEDIATED_READ_MMIO")

    def test_malformed_addresses_refuse(self):
        machine = self.make()
        for addr in (-1, 0x10000, True, "2000"):
            with self.subTest(addr=addr):
                with self.assertRaises(Refused) as caught:
                    machine.write(addr, 1)
                self.assertEqual(caught.exception.code, "MEDIATED_ADDRESS_INVALID")
                with self.assertRaises(Refused) as caught:
                    machine.read(addr)
                self.assertEqual(caught.exception.code, "MEDIATED_ADDRESS_INVALID")

    def test_malformed_widths_refuse(self):
        machine = self.make()
        for width in (0, 3, -1, True, "1"):
            with self.subTest(width=width):
                with self.assertRaises(Refused) as caught:
                    machine.write(0x2000, 1, width)
                self.assertEqual(caught.exception.code, "MEDIATED_WIDTH_INVALID")
                with self.assertRaises(Refused) as caught:
                    machine.read(0x2000, width)
                self.assertEqual(caught.exception.code, "MEDIATED_WIDTH_INVALID")

    def test_malformed_values_refuse_without_recording(self):
        machine = self.make()
        for value, width in ((-1, 1), (0x100, 1), (0x10000, 2), (True, 1), ("1", 1)):
            with self.subTest(value=value, width=width):
                with self.assertRaises(Refused) as caught:
                    machine.write(0x2000, value, width)
                self.assertEqual(caught.exception.code, "MEDIATED_VALUE_INVALID")
        self.assertEqual(machine.ram_writes, ())

    def test_address_span_past_the_top_refuses(self):
        machine = self.make()
        with self.assertRaises(Refused) as caught:
            machine.write(0xFFFF, 1, 2)
        self.assertEqual(caught.exception.code, "MEDIATED_RANGE_INVALID")
        with self.assertRaises(Refused) as caught:
            machine.read(0xFFFF, 2)
        self.assertEqual(caught.exception.code, "MEDIATED_RANGE_INVALID")
        self.assertEqual(machine.mmio_writes, ())

    def test_records_are_tuples_and_cannot_be_mutated_through_the_properties(self):
        machine = self.make()
        machine.write(0x2000, 1)
        machine.write(0x1F00, 2)
        self.assertIsInstance(machine.ram_writes, tuple)
        self.assertIsInstance(machine.mmio_writes, tuple)
        self.assertEqual(machine.ram_writes, ((0x2000, 1, 1),))
        self.assertEqual(machine.mmio_writes, ((0x1F00, 1),))


class InstructionMeterTests(unittest.TestCase):
    def tearDown(self):
        sys.settrace(None)

    def test_simple_call_returns_the_value_and_counts_lines(self):
        budget_stub = CountingBudget(100)

        def add(left, right=0):
            total = left + right
            return total

        meter = mediated.InstructionMeter(budget_stub)
        self.assertEqual(meter.run(add, 2, right=3), 5)
        self.assertGreater(meter.charged, 0)
        self.assertEqual(meter.charged, budget_stub.charged)
        self.assertIsNone(sys.gettrace())

    def test_meter_stops_a_1000_iteration_loop_with_a_5_instruction_budget(self):
        meter = mediated.InstructionMeter(CountingBudget(5))
        with self.assertRaises(Refused) as caught:
            meter.run(loop_1000)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")
        self.assertLessEqual(meter.charged, 5)
        self.assertIsNone(sys.gettrace())

    def test_runtime_budget_refusal_is_the_in_flight_stop(self):
        runtime_budget = budget.Budget(Limits(max_instructions=5))
        runtime_budget.start()
        meter = mediated.InstructionMeter(runtime_budget)
        with self.assertRaises(Refused) as caught:
            meter.run(loop_1000)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")
        self.assertLessEqual(meter.charged, 5)
        self.assertLessEqual(runtime_budget.instructions, 5)
        self.assertIsNone(sys.gettrace())

    def test_generous_budget_runs_the_loop_to_completion(self):
        meter = mediated.InstructionMeter(CountingBudget(10_000))
        self.assertEqual(meter.run(loop_1000), sum(range(1000)))
        self.assertLessEqual(meter.charged, 10_000)

    def test_normal_return_restores_a_preexisting_trace_function(self):
        previous = lambda frame, event, arg: None
        sys.settrace(previous)
        meter = mediated.InstructionMeter(CountingBudget(100))
        self.assertEqual(meter.run(lambda: 7), 7)
        self.assertIs(sys.gettrace(), previous)

    def test_exception_inside_func_still_removes_the_trace(self):
        def boom():
            value = 1
            raise ValueError("boom")

        meter = mediated.InstructionMeter(CountingBudget(100))
        with self.assertRaises(ValueError):
            meter.run(boom)
        self.assertIsNone(sys.gettrace())

    def test_exception_restores_a_preexisting_trace_function(self):
        previous = lambda frame, event, arg: None
        sys.settrace(previous)

        def boom():
            raise ValueError("boom")

        meter = mediated.InstructionMeter(CountingBudget(100))
        with self.assertRaises(ValueError):
            meter.run(boom)
        self.assertIs(sys.gettrace(), previous)

    def test_swallowed_budget_refusal_is_still_raised_after_a_normal_return(self):
        previous = lambda frame, event, arg: None
        sys.settrace(previous)
        meter = mediated.InstructionMeter(CountingBudget(3))

        def swallow_and_return():
            try:
                for index in range(1000):
                    total = index
            except Refused:
                pass
            value = 41
            return value + 1

        with self.assertRaises(Refused) as caught:
            meter.run(swallow_and_return)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")
        self.assertIs(sys.gettrace(), previous)

    def test_swallowed_budget_refusal_takes_precedence_over_a_later_exception(self):
        previous = lambda frame, event, arg: None
        sys.settrace(previous)
        meter = mediated.InstructionMeter(CountingBudget(3))

        def swallow_then_raise():
            try:
                for index in range(1000):
                    total = index
            except Refused:
                pass
            raise RuntimeError("after the swallowed refusal")

        with self.assertRaises(Refused) as caught:
            meter.run(swallow_then_raise)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")
        self.assertIs(sys.gettrace(), previous)

    def test_swallowed_charge_hook_refusal_is_still_raised_after_a_normal_return(self):
        budget_stub = CountingBudget(5)
        meter = mediated.InstructionMeter(budget_stub)

        def swallow_hook_refusal():
            # No line tracer: only the explicit charge hook sees the budget.
            sys.settrace(None)
            while True:
                try:
                    meter.charge(1)
                except Refused:
                    break
            return 42

        with self.assertRaises(Refused) as caught:
            meter.run(swallow_hook_refusal)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")
        self.assertEqual(budget_stub.charged, 5)
        self.assertIsNone(sys.gettrace())

    def test_charge_keeps_the_first_refusal_code(self):
        budget_stub = CountingBudget(0)
        meter = mediated.InstructionMeter(budget_stub)
        with self.assertRaises(Refused):
            meter.charge(1)
        with self.assertRaises(Refused):
            meter.charge(1)
        with self.assertRaises(Refused) as caught:
            meter.run(lambda: None)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")

    def test_normal_call_still_returns_and_charges(self):
        budget_stub = CountingBudget(100)

        def add(left, right):
            return left + right

        meter = mediated.InstructionMeter(budget_stub)
        self.assertEqual(meter.run(add, 20, 22), 42)
        self.assertGreater(meter.charged, 0)
        self.assertEqual(meter.charged, budget_stub.charged)
        self.assertIsNone(sys.gettrace())

    def test_base_exception_is_re_raised_when_no_refusal_occurred(self):
        class HardStop(BaseException):
            pass

        def stop():
            raise HardStop("stop")

        meter = mediated.InstructionMeter(CountingBudget(100))
        with self.assertRaises(HardStop):
            meter.run(stop)
        self.assertIsNone(sys.gettrace())

    def test_budget_refusal_on_the_first_instruction_leaves_zero_charged(self):
        meter = mediated.InstructionMeter(CountingBudget(0))
        with self.assertRaises(Refused) as caught:
            meter.run(loop_1000)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")
        self.assertEqual(meter.charged, 0)
        self.assertIsNone(sys.gettrace())

    def test_malformed_budget_and_callable_are_rejected(self):
        with self.assertRaises(ValueError):
            mediated.InstructionMeter(object())
        meter = mediated.InstructionMeter(CountingBudget(1))
        with self.assertRaises(ValueError):
            meter.run(object())
        self.assertIsNone(sys.gettrace())

    def test_trace_is_restored_even_when_the_loss_note_raises(self):
        meter = mediated.InstructionMeter(CountingBudget(100))
        with mock.patch.object(meter, "_note_loss", side_effect=RuntimeError("note")):
            with self.assertRaises(RuntimeError):
                meter.run(lambda: None)
        self.assertIsNone(sys.gettrace())

    def test_nested_calls_are_charged(self):
        def inner():
            return 1

        def outer():
            return inner() + inner()

        meter = mediated.InstructionMeter(CountingBudget(100))
        self.assertEqual(meter.run(outer), 2)
        self.assertGreaterEqual(meter.charged, 3)

    def test_trace_cleared_mid_run_is_refused(self):
        def evade():
            sys.settrace(None)
            total = 0
            for index in range(10):
                total += index
            return total

        meter = mediated.InstructionMeter(CountingBudget(1000))
        with self.assertRaises(Refused) as caught:
            meter.run(evade)
        self.assertEqual(caught.exception.code, "INSTRUCTION_TRACE_LOST")
        self.assertTrue(meter.trace_lost)
        self.assertIsNone(sys.gettrace())

    def test_trace_cleared_and_restored_is_still_refused(self):
        def evade():
            previous = sys.gettrace()
            sys.settrace(None)
            sys.settrace(previous)
            return 1

        meter = mediated.InstructionMeter(CountingBudget(1000))
        with self.assertRaises(Refused) as caught:
            meter.run(evade)
        self.assertEqual(caught.exception.code, "INSTRUCTION_TRACE_LOST")
        self.assertTrue(meter.trace_lost)
        self.assertIsNone(sys.gettrace())

    def test_exactly_at_the_limit_runs_and_one_over_refuses(self):
        def fixed():
            total = 0
            for index in range(3):
                total += index
            return total

        probe = mediated.InstructionMeter(CountingBudget(1000))
        self.assertEqual(probe.run(fixed), 3)
        exact = probe.charged

        at_limit = mediated.InstructionMeter(CountingBudget(exact))
        self.assertEqual(at_limit.run(fixed), 3)
        self.assertEqual(at_limit.charged, exact)

        one_over = mediated.InstructionMeter(CountingBudget(exact - 1))
        with self.assertRaises(Refused) as caught:
            one_over.run(fixed)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")
        self.assertLessEqual(one_over.charged, exact - 1)

    def test_charged_counts_explicit_hook_and_traced_lines_once(self):
        budget_stub = CountingBudget(100)
        meter = mediated.InstructionMeter(budget_stub)

        def work(charge):
            charge(2)
            return 1

        self.assertEqual(meter.run(work, meter.charge), 1)
        self.assertEqual(meter.charged, budget_stub.charged)
        self.assertGreaterEqual(meter.charged, 2)


if __name__ == "__main__":
    unittest.main()
