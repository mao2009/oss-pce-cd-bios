"""Host tests for the Lane D reference-observation safety runtime.

Synthetic only: fake executors, fake policies and temporary files. No test reads
``./rom``, runs an emulator or executes a reference BIOS. A test double is never
ABI evidence.
"""
import itertools
import json
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import budget, isolation, mmio, permit, preflight, runner, sanitize
from refobs.contract import EntryState, Limits, Observation, Permit, Refused

SLOT = 2
ENTRY = 0xE006
ROM = "a" * 64
BRAM = "b" * 64
ENVIRONMENT = "host-test-environment"


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def make_ledger(clock=None, rom=ROM, bram=BRAM, environment=ENVIRONMENT):
    return permit.PermitLedger(
        now=clock or FakeClock(),
        expected_rom_sha256=rom,
        expected_bram_image_sha256=bram,
        expected_environment_id=environment,
    )


_UNSET = object()
_APPROVAL_SEQUENCE = itertools.count(1)


def approval_obj(clock=None, **overrides):
    clock = clock or FakeClock()
    values = dict(
        approval_id="approval-%d" % next(_APPROVAL_SEQUENCE),
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        limits=Limits(),
        not_after=clock.now + 30.0,
        save_data_protected=True,
        environment_id=ENVIRONMENT,
        scope=permit.APPROVAL_SCOPE,
    )
    values.update(overrides)
    return permit.ObservationApproval(**values)


def issue(ledger, clock=None, approval=None, **overrides):
    clock = clock or FakeClock()
    approval = approval or approval_obj(clock)
    approval_keys = {"approval_id", "not_after", "save_data_protected", "scope"}
    approval_overrides = {
        key: overrides.pop(key) for key in list(overrides) if key in approval_keys
    }
    if approval_overrides:
        approval = replace(approval, **approval_overrides)
    values = dict(
        slot=approval.slot,
        entry=approval.entry,
        run_id=approval.run_id,
        rom_sha256=approval.rom_sha256,
        bram_image_sha256=approval.bram_image_sha256,
        limits=approval.limits,
    )
    values.update(overrides)
    return ledger.issue(approval=approval, **values)


def entry_state(**overrides):
    values = dict(
        slot=SLOT,
        entry=ENTRY,
        a=0,
        x=0,
        y=0,
        p=0x04,
        sp=0x2100,
        mpr=(0x00, 0xF8, 0, 0, 0, 0, 0, 0),
    )
    values.update(overrides)
    return EntryState(**values)


def observation(**overrides):
    values = dict(
        entry=entry_state(),
        exit=entry_state(sp=0x2102),
        instructions=10,
        mmio_writes=(),
        ram_delta={},
        bram_delta={},
        returned=True,
        return_proven=False,
        abort=None,
    )
    values.update(overrides)
    return Observation(**values)


def permit_obj(**overrides):
    values = dict(
        permit_id="permit-test",
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        not_after=1e9,
        limits=Limits(),
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        save_data_protected=True,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return Permit(**values)


class FakePolicy:
    def __init__(self, permit=None):
        self.permit = permit or permit_obj()
        self.charged = []
        self.finished = None
        self.finish_error = None

    def authorize(self, **kwargs):
        return self.permit

    def check_entry(self, state):
        return None

    def check_mmio_write(self, addr, width):
        return None

    def charge(self, instructions=1):
        self.charged.append(instructions)

    def finish(self, observation):
        if self.finish_error is not None:
            raise self.finish_error
        self.finished = observation
        return observation


class PermitLedgerTests(unittest.TestCase):
    def test_issue_returns_plain_permit_without_allowed_state(self):
        ledger = make_ledger()
        p = issue(ledger)
        self.assertIsInstance(p, Permit)
        self.assertFalse(hasattr(p, "execution"))
        self.assertNotIn("ALLOWED", repr(p))
        self.assertFalse(ledger.is_consumed(p))

    def test_issue_rejects_malformed_expired_over_ceiling_and_mismatched_values(self):
        clock = FakeClock()
        ledger = make_ledger(clock)
        cases = (
            ({"slot": -1}, "PERMIT_SLOT_INVALID"),
            ({"slot": permit.SLOT_COUNT}, "PERMIT_SLOT_INVALID"),
            ({"slot": True}, "PERMIT_SLOT_INVALID"),
            ({"entry": -1}, "PERMIT_ENTRY_INVALID"),
            ({"entry": 0x10000}, "PERMIT_ENTRY_INVALID"),
            ({"entry": True}, "PERMIT_ENTRY_INVALID"),
            ({"run_id": ""}, "PERMIT_RUN_ID_INVALID"),
            ({"run_id": "../escape"}, "PERMIT_RUN_ID_INVALID"),
            ({"rom_sha256": None}, "PERMIT_ROM_SHA256_MISSING"),
            ({"rom_sha256": "A" * 64}, "PERMIT_ROM_SHA256_INVALID"),
            ({"rom_sha256": "c" * 64}, "PERMIT_ROM_SHA256_MISMATCH"),
            ({"bram_image_sha256": None}, "PERMIT_BRAM_SHA256_MISSING"),
            ({"bram_image_sha256": "c" * 64}, "PERMIT_BRAM_SHA256_MISMATCH"),
            ({"limits": object()}, "PERMIT_LIMITS_INVALID"),
            ({"limits": Limits(max_calls=2)}, "PERMIT_LIMITS_OVER_CEILING"),
            ({"limits": Limits(max_instructions=2_000_000)}, "PERMIT_LIMITS_OVER_CEILING"),
            ({"limits": Limits(max_seconds=301.0)}, "PERMIT_LIMITS_OVER_CEILING"),
            ({"save_data_protected": False}, "PERMIT_SAVE_DATA_NOT_PROTECTED"),
            ({"save_data_protected": None}, "PERMIT_SAVE_DATA_NOT_PROTECTED"),
            ({"not_after": "soon"}, "PERMIT_NOT_AFTER_INVALID"),
            ({"not_after": float("nan")}, "PERMIT_NOT_AFTER_INVALID"),
            ({"not_after": True}, "PERMIT_NOT_AFTER_INVALID"),
            ({"not_after": clock.now}, "PERMIT_EXPIRED"),
            ({"not_after": clock.now + permit.MAX_PERMIT_SECONDS + 1}, "PERMIT_NOT_AFTER_TOO_FAR"),
        )
        for overrides, code in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(Refused) as caught:
                    issue(ledger, clock, **overrides)
                self.assertEqual(caught.exception.code, code)

    def test_unpinned_expected_hashes_refuse(self):
        ledger = make_ledger(rom=None, bram=None)
        with self.assertRaises(Refused) as caught:
            issue(ledger)
        self.assertEqual(caught.exception.code, "PERMIT_ROM_SHA256_UNPINNED")

    def test_issue_requires_an_explicit_approval(self):
        ledger = make_ledger()
        with self.assertRaises(Refused) as caught:
            ledger.issue(
                slot=SLOT,
                entry=ENTRY,
                run_id="run-1",
                rom_sha256=ROM,
                bram_image_sha256=BRAM,
                limits=Limits(),
            )
        self.assertEqual(caught.exception.code, "APPROVAL_REQUIRED")

    def test_approval_issues_at_most_one_permit(self):
        ledger = make_ledger()
        approval = approval_obj()
        first = issue(ledger, approval=approval)
        with self.assertRaises(Refused) as caught:
            issue(ledger, approval=approval)
        self.assertEqual(caught.exception.code, "APPROVAL_ALREADY_USED")
        self.assertFalse(ledger.is_consumed(first))

    def test_approval_scope_is_observation_only(self):
        with self.assertRaises(Refused) as caught:
            approval_obj(scope="PERMANENT")
        self.assertEqual(caught.exception.code, "APPROVAL_SCOPE_INVALID")

    def test_issue_refuses_any_approval_field_mismatch(self):
        ledger = make_ledger()
        approval = approval_obj()
        cases = (
            ({"slot": SLOT + 1}, "APPROVAL_SLOT_MISMATCH"),
            ({"entry": ENTRY + 1}, "APPROVAL_ENTRY_MISMATCH"),
            ({"run_id": "run-2"}, "APPROVAL_RUN_MISMATCH"),
            ({"rom_sha256": "c" * 64}, "APPROVAL_ROM_SHA256_MISMATCH"),
            ({"bram_image_sha256": "c" * 64}, "APPROVAL_BRAM_SHA256_MISMATCH"),
            ({"limits": Limits(max_instructions=2)}, "APPROVAL_LIMITS_MISMATCH"),
        )
        for overrides, code in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(Refused) as caught:
                    ledger.issue(
                        approval=replace(approval, **overrides),
                        slot=SLOT,
                        entry=ENTRY,
                        run_id="run-1",
                        rom_sha256=ROM,
                        bram_image_sha256=BRAM,
                        limits=Limits(),
                    )
                self.assertEqual(caught.exception.code, code)

    def test_permit_expiry_and_save_protection_come_from_the_approval(self):
        clock = FakeClock()
        ledger = make_ledger(clock)
        approval = approval_obj(clock, not_after=clock.now + 42.0)
        p = issue(ledger, clock, approval=approval)
        self.assertEqual(p.not_after, clock.now + 42.0)
        self.assertTrue(p.save_data_protected)

    def test_consume_refuses_binding_mismatches_without_consuming(self):
        ledger = make_ledger()
        p = issue(ledger)
        cases = (
            ({"slot": SLOT + 1}, "PERMIT_SLOT_MISMATCH"),
            ({"entry": ENTRY + 1}, "PERMIT_ENTRY_MISMATCH"),
            ({"run_id": "run-2"}, "PERMIT_RUN_MISMATCH"),
            ({"rom_sha256": "c" * 64}, "PERMIT_ROM_SHA256_MISMATCH"),
            ({"bram_image_sha256": "c" * 64}, "PERMIT_BRAM_SHA256_MISMATCH"),
            ({"limits": Limits(max_instructions=2)}, "PERMIT_LIMITS_MISMATCH"),
        )
        for bindings, code in cases:
            with self.subTest(bindings=bindings):
                with self.assertRaises(Refused) as caught:
                    ledger.consume(p, **bindings)
                self.assertEqual(caught.exception.code, code)
                self.assertFalse(ledger.is_consumed(p))
        ledger.consume(
            p,
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=BRAM,
            limits=Limits(),
        )
        self.assertTrue(ledger.is_consumed(p))

    def test_concurrent_consume_succeeds_exactly_once(self):
        ledger = make_ledger()
        p = issue(ledger)
        barrier = threading.Barrier(8)
        results = []
        results_lock = threading.Lock()

        def worker():
            barrier.wait()
            try:
                ledger.consume(
                    p,
                    slot=SLOT,
                    entry=ENTRY,
                    run_id="run-1",
                    rom_sha256=ROM,
                    bram_image_sha256=BRAM,
                    limits=Limits(),
                )
            except Refused as exc:
                outcome = exc.code
            else:
                outcome = "ok"
            with results_lock:
                results.append(outcome)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(results.count("PERMIT_ALREADY_CONSUMED"), 7)

    def test_concurrent_issue_allocates_distinct_permit_ids(self):
        ledger = make_ledger()
        clock = FakeClock()
        rendezvous = threading.Barrier(2)

        class RendezvousDict(dict):
            """Widens the allocation window so a missing lock is observable."""

            def __setitem__(self, key, value):
                try:
                    rendezvous.wait(timeout=0.5)
                except threading.BrokenBarrierError:
                    pass
                super().__setitem__(key, value)

        ledger._permits = RendezvousDict()
        results = []
        results_lock = threading.Lock()

        def worker(index):
            approval = approval_obj(clock, approval_id="approval-thread-%d" % index)
            try:
                p = issue(ledger, clock, approval=approval)
            except Refused as exc:
                outcome = exc.code
            else:
                outcome = p.permit_id
            with results_lock:
                results.append(outcome)

        threads = [threading.Thread(target=worker, args=(index,)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(sorted(results), ["permit-0000", "permit-0001"])

    def test_consume_is_one_shot(self):
        ledger = make_ledger()
        p = issue(ledger)
        self.assertEqual(ledger.consume(p), p)
        self.assertTrue(ledger.is_consumed(p))
        with self.assertRaises(Refused) as caught:
            ledger.consume(p)
        self.assertEqual(caught.exception.code, "PERMIT_ALREADY_CONSUMED")

    def test_consume_refuses_expired_mismatched_unknown_and_malformed(self):
        clock = FakeClock()
        ledger = make_ledger(clock)
        p = issue(ledger, clock, not_after=clock.now + 5)
        clock.advance(10)
        with self.assertRaises(Refused) as caught:
            ledger.consume(p)
        self.assertEqual(caught.exception.code, "PERMIT_EXPIRED")
        p = issue(ledger, clock)
        with self.assertRaises(Refused) as caught:
            ledger.consume(replace(p, slot=3))
        self.assertEqual(caught.exception.code, "PERMIT_MISMATCH")
        with self.assertRaises(Refused) as caught:
            ledger.consume(replace(p, permit_id="permit-unknown"))
        self.assertEqual(caught.exception.code, "PERMIT_UNKNOWN")
        with self.assertRaises(Refused) as caught:
            ledger.consume("not-a-permit")
        self.assertEqual(caught.exception.code, "PERMIT_MALFORMED")

    def test_mutant_reuse_check_is_detected(self):
        class ReusableLedger(permit.PermitLedger):
            def consume(self, p, **bindings):
                with self._lock:
                    stored = self._permits.get(p.permit_id)
                    if stored is None:
                        raise Refused("PERMIT_UNKNOWN")
                    if stored != p:
                        raise Refused("PERMIT_MISMATCH")
                    if self._now() >= p.not_after:
                        raise Refused("PERMIT_EXPIRED")
                    return stored

        ledger = ReusableLedger(
            now=FakeClock(), expected_rom_sha256=ROM, expected_bram_image_sha256=BRAM,
            expected_environment_id=ENVIRONMENT,
        )
        p = issue(ledger)
        ledger.consume(p)

        def assertion():
            with self.assertRaises(Refused):
                ledger.consume(p)

        with self.assertRaises(AssertionError):
            assertion()

    def test_mutant_expiry_check_is_detected(self):
        clock = FakeClock()
        ledger = make_ledger(clock)
        p = issue(ledger, clock, not_after=clock.now + 5)
        clock.advance(10)

        def assertion():
            with self.assertRaises(Refused):
                ledger.consume(p)

        with mock.patch.object(ledger, "_now", lambda: clock.now - 10):
            with self.assertRaises(AssertionError):
                assertion()

    def test_mutant_rom_mismatch_check_is_detected(self):
        ledger = make_ledger()
        approval = approval_obj(rom_sha256="c" * 64)

        def assertion():
            with self.assertRaises(Refused):
                issue(ledger, approval=approval, rom_sha256="c" * 64)

        with mock.patch.object(ledger, "_check_rom_sha256", lambda value: None):
            with self.assertRaises(AssertionError):
                assertion()


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.permit = permit_obj()

    def test_valid_entry_passes(self):
        preflight.check_entry(entry_state(), self.permit)

    def test_each_entry_hazard_refuses(self):
        cases = (
            ({"mpr": (0, 0, 0, 0, 0, 0, 0, 0)}, "MPR1_NOT_WORK_RAM"),
            ({"sp": 0x1FFF}, "SP_OUT_OF_WINDOW"),
            ({"sp": 0x4000}, "SP_OUT_OF_WINDOW"),
            ({"sp": preflight.STACK_FLOOR - 1}, "SP_BELOW_FLOOR"),
            ({"p": 0x00}, "IRQ_UNMASKED"),
            ({"slot": 3}, "ENTRY_SLOT_MISMATCH"),
            ({"entry": ENTRY + 1}, "ENTRY_POINT_MISMATCH"),
        )
        for overrides, code in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(Refused) as caught:
                    preflight.check_entry(entry_state(**overrides), self.permit)
                self.assertEqual(caught.exception.code, code)

    def test_malformed_inputs_refuse(self):
        with self.assertRaises(Refused) as caught:
            preflight.check_entry(None, self.permit)
        self.assertEqual(caught.exception.code, "ENTRY_STATE_MALFORMED")
        with self.assertRaises(Refused) as caught:
            preflight.check_entry(entry_state(), None)
        self.assertEqual(caught.exception.code, "PERMIT_MALFORMED")

    def test_each_mutant_disabling_one_check_is_detected(self):
        assertions = {
            preflight._check_identity: lambda: self.assertRaises(
                Refused, preflight.check_entry, entry_state(slot=3), self.permit
            ),
            preflight._check_mpr1: lambda: self.assertRaises(
                Refused, preflight.check_entry, entry_state(mpr=(0, 0, 0, 0, 0, 0, 0, 0)), self.permit
            ),
            preflight._check_sp: lambda: self.assertRaises(
                Refused, preflight.check_entry, entry_state(sp=0x1000), self.permit
            ),
            preflight._check_irq: lambda: self.assertRaises(
                Refused, preflight.check_entry, entry_state(p=0), self.permit
            ),
        }
        for check, assertion in assertions.items():
            with self.subTest(check=check.__name__):
                mutant = tuple((lambda *args: None) if c is check else c for c in preflight.CHECKS)
                with mock.patch.object(preflight, "CHECKS", mutant):
                    with self.assertRaises(AssertionError):
                        assertion()


class MmioPreblockTests(unittest.TestCase):
    def test_forbidden_set_always_refuses_even_if_allowlisted(self):
        for addr in sorted(mmio.FORBIDDEN_MMIO):
            with self.subTest(addr=hex(addr)):
                with self.assertRaises(Refused) as caught:
                    mmio.check_mmio_write(addr, 1, frozenset({addr}))
                self.assertEqual(caught.exception.code, "MMIO_FORBIDDEN")

    def test_width_two_covers_forbidden_neighbour(self):
        with self.assertRaises(Refused) as caught:
            mmio.check_mmio_write(0x1801, 2, frozenset({0x1801, 0x1802}))
        self.assertEqual(caught.exception.code, "MMIO_FORBIDDEN")

    def test_empty_allowlist_denies_by_default(self):
        with self.assertRaises(Refused) as caught:
            mmio.check_mmio_write(0x2000, 1)
        self.assertEqual(caught.exception.code, "MMIO_ALLOWLIST_EMPTY")

    def test_allowlisted_address_passes_and_others_refuse(self):
        mmio.check_mmio_write(0x2000, 1, frozenset({0x2000}))
        with self.assertRaises(Refused) as caught:
            mmio.check_mmio_write(0x2000, 1, frozenset({0x2001}))
        self.assertEqual(caught.exception.code, "MMIO_NOT_ALLOWED")
        with self.assertRaises(Refused) as caught:
            mmio.check_mmio_write(0x2000, 2, frozenset({0x2000}))
        self.assertEqual(caught.exception.code, "MMIO_NOT_ALLOWED")

    def test_malformed_writes_refuse(self):
        for addr, width, code in (
            (-1, 1, "MMIO_ADDRESS_INVALID"),
            (0x10000, 1, "MMIO_ADDRESS_INVALID"),
            (True, 1, "MMIO_ADDRESS_INVALID"),
            (0x2000, 0, "MMIO_WIDTH_INVALID"),
            (0x2000, 3, "MMIO_WIDTH_INVALID"),
            (0xFFFF, 2, "MMIO_RANGE_INVALID"),
        ):
            with self.subTest(addr=addr, width=width):
                with self.assertRaises(Refused) as caught:
                    mmio.check_mmio_write(addr, width, frozenset({0x2000}))
                self.assertEqual(caught.exception.code, code)

    def test_guard_records_only_writes_that_passed(self):
        guard = mmio.MmioGuard(frozenset({0x2000}))
        guard.before_write(0x2000, 1)
        with self.assertRaises(Refused):
            guard.before_write(0x1802, 1)
        self.assertEqual(guard.writes, ((0x2000, 1),))

    def test_mutant_forbidden_check_is_detected(self):
        def assertion():
            with self.assertRaises(Refused):
                mmio.check_mmio_write(0x1802, 1, frozenset({0x1802}))

        with mock.patch.object(mmio, "FORBIDDEN_MMIO", frozenset()):
            with self.assertRaises(AssertionError):
                assertion()

    def test_mutant_empty_allowlist_check_is_detected(self):
        def permissive(addr, width, allowlist=mmio.DEFAULT_ALLOWLIST):
            span = mmio._span(addr, width)
            if any(a in mmio.FORBIDDEN_MMIO for a in span):
                raise Refused("MMIO_FORBIDDEN")
            if any(a not in allowlist for a in span):
                raise Refused("MMIO_NOT_ALLOWED")

        def assertion():
            with self.assertRaises(Refused) as caught:
                mmio.check_mmio_write(0x2000, 1)
            self.assertEqual(caught.exception.code, "MMIO_ALLOWLIST_EMPTY")

        with mock.patch.object(mmio, "check_mmio_write", permissive):
            with self.assertRaises(AssertionError):
                assertion()


class BramIsolationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.original = Path(self._tmp.name) / "save.bram"
        self.working = Path(self._tmp.name) / "run.bram"
        self.original.write_bytes(b"0123456789")
        self.working.write_bytes(b"0123456789")
        self.digest = isolation.sha256_file(self.original)

    def make(self, **overrides):
        values = dict(
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        values.update(overrides)
        return isolation.BramIsolation(self.original, self.working, **values)

    def test_clean_run_reports_no_change(self):
        guard = self.make()
        guard.begin()
        report = guard.verify_after()
        self.assertFalse(report.aborted)
        self.assertTrue(report.image_unchanged)
        self.assertTrue(report.original_unchanged)
        self.assertEqual(report.changed_region_lengths, ())

    def test_original_save_path_is_never_the_disposable_copy(self):
        guard = isolation.BramIsolation(
            self.original,
            self.original,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        with self.assertRaises(Refused) as caught:
            guard.begin()
        self.assertEqual(caught.exception.code, "BRAM_NOT_DISPOSABLE_COPY")

    def test_wrong_hashes_refuse_before_execution(self):
        with self.assertRaises(Refused) as caught:
            self.make(expected_original_sha256="c" * 64).begin()
        self.assertEqual(caught.exception.code, "BRAM_ORIGINAL_MISMATCH")
        with self.assertRaises(Refused) as caught:
            self.make(expected_image_sha256="c" * 64).begin()
        self.assertEqual(caught.exception.code, "BRAM_IMAGE_MISMATCH")

    def test_changed_copy_fails_closed_with_region_lengths_only(self):
        guard = self.make()
        guard.begin()
        self.working.write_bytes(b"012345678X")
        report = guard.verify_after()
        self.assertTrue(report.aborted)
        self.assertFalse(report.image_unchanged)
        self.assertTrue(report.original_unchanged)
        self.assertEqual(report.changed_region_lengths, (1,))
        self.assertNotIn(str(self.working), repr(report))
        self.assertNotIn("012345678X", repr(report))

    def test_two_changed_regions_report_two_lengths(self):
        guard = self.make()
        guard.begin()
        self.working.write_bytes(b"X12345678Y")
        report = guard.verify_after()
        self.assertEqual(report.changed_region_lengths, (1, 1))

    def test_changed_original_is_rechecked_after_the_run(self):
        guard = self.make()
        guard.begin()
        self.original.write_bytes(b"XXXXXXXXXX")
        report = guard.verify_after()
        self.assertTrue(report.aborted)
        self.assertFalse(report.original_unchanged)
        self.assertTrue(report.image_unchanged)

    def test_mutant_disposable_copy_check_is_detected(self):
        class SamePathAllowed(isolation.BramIsolation):
            def _require_disposable_copy(self):
                return None

        guard = SamePathAllowed(
            self.original,
            self.original,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )

        def assertion():
            with self.assertRaises(Refused):
                guard.begin()

        with self.assertRaises(AssertionError):
            assertion()

    def test_mutant_image_hash_check_is_detected(self):
        class ImageHashBlind(isolation.BramIsolation):
            def _check_image(self):
                return self._expected_image

        guard = ImageHashBlind(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256="c" * 64,
        )

        def assertion():
            with self.assertRaises(Refused):
                guard.begin()

        with self.assertRaises(AssertionError):
            assertion()

    def test_mutant_bram_change_check_is_detected(self):
        class ChangeBlind(isolation.BramIsolation):
            def verify_after(self):
                return isolation.IsolationReport(True, True, (), False)

        guard = ChangeBlind(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        guard.begin()
        self.working.write_bytes(b"012345678X")

        def assertion():
            self.assertTrue(guard.verify_after().aborted)

        with self.assertRaises(AssertionError):
            assertion()


class BudgetTests(unittest.TestCase):
    def make(self, **limits):
        values = dict(max_calls=1, max_instructions=5, max_seconds=10.0)
        values.update(limits)
        return budget.Budget(Limits(**values), clock=FakeClock())

    def test_call_instruction_and_time_caps(self):
        b = self.make()
        b.start()
        b.charge_call()
        with self.assertRaises(Refused) as caught:
            b.charge_call()
        self.assertEqual(caught.exception.code, "BUDGET_CALLS")
        b.charge(5)
        with self.assertRaises(Refused) as caught:
            b.charge(1)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")
        b._clock.advance(11)
        with self.assertRaises(Refused) as caught:
            b.check_time()
        self.assertEqual(caught.exception.code, "BUDGET_TIME")

    def test_malformed_and_unstarted_charges_refuse(self):
        b = self.make()
        with self.assertRaises(Refused) as caught:
            b.charge(1)
        self.assertEqual(caught.exception.code, "BUDGET_NOT_STARTED")
        b.start()
        with self.assertRaises(Refused) as caught:
            b.charge(-1)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS_INVALID")
        with self.assertRaises(Refused) as caught:
            b.start()
        self.assertEqual(caught.exception.code, "BUDGET_ALREADY_STARTED")

    def test_mutant_time_check_is_detected(self):
        class TimeBlind(budget.Budget):
            def check_time(self):
                return None

        b = TimeBlind(Limits(max_seconds=1.0), clock=FakeClock())
        b.start()
        b._clock.advance(2)

        def assertion():
            with self.assertRaises(Refused):
                b.check_time()

        with self.assertRaises(AssertionError):
            assertion()

    def test_mutant_instruction_cap_is_detected(self):
        b = self.make()
        b.start()

        def assertion():
            with self.assertRaises(Refused):
                b.charge(6)

        with mock.patch.object(b, "_limits", Limits(max_instructions=1000)):
            with self.assertRaises(AssertionError):
                assertion()

    def test_mutant_call_cap_is_detected(self):
        b = self.make()
        b.start()
        b.charge_call()

        def assertion():
            with self.assertRaises(Refused):
                b.charge_call()

        with mock.patch.object(b, "_limits", Limits(max_calls=10)):
            with self.assertRaises(AssertionError):
                assertion()


class RunnerTests(unittest.TestCase):
    def run_once(self, executor, policy=None, consume=None, isolation_guard=None,
                 clock=None, wrap=True):
        policy = policy or FakePolicy()
        consumed = []
        if wrap and getattr(executor, "_refobs_executor_kind", None) is None:
            executor = runner.SyntheticExecutor(executor)

        def default_consume(p):
            consumed.append(p)

        outcome = runner.ReferenceRunner(
            policy,
            executor,
            consume=consume or default_consume,
            isolation=isolation_guard,
            clock=clock or FakeClock(),
        ).run(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=BRAM,
            limits=Limits(),
            state=entry_state(),
        )
        return outcome, consumed, policy

    def test_unmarked_executor_fails_closed(self):
        executed = []

        def executor(state, limits):
            executed.append(True)
            return observation()

        outcome, _, _ = self.run_once(executor, wrap=False)
        self.assertEqual(outcome.abort, "EXECUTOR_UNMARKED")
        self.assertEqual(executed, [])

    def test_spoofed_marker_is_unmarked(self):
        executed = []

        class Spoof:
            _refobs_executor_kind = "SYNTHETIC"

            def __call__(self, state, limits):
                executed.append(True)
                return observation()

        outcome, _, _ = self.run_once(Spoof(), wrap=False)
        self.assertEqual(outcome.abort, "EXECUTOR_UNMARKED")
        self.assertEqual(executed, [])

    def test_foreign_sentinel_is_unmarked(self):
        executed = []

        class Foreign:
            _refobs_executor_kind = object()

            def __call__(self, state, limits):
                executed.append(True)
                return observation()

        outcome, _, _ = self.run_once(Foreign(), wrap=False)
        self.assertEqual(outcome.abort, "EXECUTOR_UNMARKED")
        self.assertEqual(executed, [])

    def test_marker_that_raises_is_unmarked(self):
        executed = []

        class Raising:
            @property
            def _refobs_executor_kind(self):
                raise RuntimeError("untrusted marker")

            def __call__(self, state, limits):
                executed.append(True)
                return observation()

        outcome, _, _ = self.run_once(Raising(), wrap=False)
        self.assertEqual(outcome.abort, "EXECUTOR_UNMARKED")
        self.assertEqual(executed, [])

    def test_permit_binding_mismatch_refuses_before_execution(self):
        cases = (
            (permit_obj(slot=SLOT + 1), "PERMIT_SLOT_MISMATCH"),
            (permit_obj(entry=ENTRY + 1), "PERMIT_ENTRY_MISMATCH"),
            (permit_obj(run_id="run-2"), "PERMIT_RUN_MISMATCH"),
            (permit_obj(rom_sha256="c" * 64), "PERMIT_ROM_SHA256_MISMATCH"),
            (permit_obj(bram_image_sha256="c" * 64), "PERMIT_BRAM_SHA256_MISMATCH"),
            (permit_obj(limits=Limits(max_instructions=2)), "PERMIT_LIMITS_MISMATCH"),
            (permit_obj(not_after=999.0), "PERMIT_EXPIRED"),
        )
        for bad_permit, code in cases:
            with self.subTest(code=code):
                executed = []

                def executor(state, limits):
                    executed.append(True)
                    return observation()

                outcome, _, _ = self.run_once(executor, policy=FakePolicy(permit=bad_permit))
                self.assertEqual(outcome.abort, code)
                self.assertEqual(executed, [])

    def test_abort_clears_return_claims_in_outcome_and_report(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(
                returned=True, return_proven=True, abort="MMIO_FORBIDDEN"
            )
        )
        self.assertEqual(outcome.abort, "MMIO_FORBIDDEN")
        self.assertFalse(outcome.returned)
        self.assertFalse(outcome.return_proven)
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])
        self.assertEqual(outcome.report["abort"], "MMIO_FORBIDDEN")

    def test_mismatched_observation_identity_aborts(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(entry=entry_state(slot=SLOT + 1))
        )
        self.assertEqual(outcome.abort, "OBSERVATION_ENTRY_MISMATCH")
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(exit=entry_state(entry=ENTRY + 1))
        )
        self.assertEqual(outcome.abort, "OBSERVATION_EXIT_MISMATCH")

    def test_exit_irq_unmasked_aborts(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(exit=entry_state(p=0x00))
        )
        self.assertEqual(outcome.abort, "IRQ_UNMASKED_AFTER_RUN")
        self.assertFalse(outcome.returned)

    def test_normal_path_consumes_once_and_sanitizes(self):
        outcome, consumed, _ = self.run_once(lambda state, limits: observation())
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        self.assertFalse(outcome.return_proven)
        self.assertEqual(len(consumed), 1)
        self.assertEqual(set(outcome.report), set(sanitize.REPORT_KEYS))
        self.assertEqual(outcome.report["abort"], None)

    def test_returned_correlation_never_becomes_return_proven(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(returned=True, return_proven=False)
        )
        self.assertTrue(outcome.returned)
        self.assertFalse(outcome.return_proven)

    def test_executed_rts_proof_is_preserved(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(returned=True, return_proven=True)
        )
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.returned)
        self.assertTrue(outcome.return_proven)

    def test_return_kind_is_reported_and_cleared_on_abort(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(
                returned=True, return_proven=True, return_kind="RTI"
            )
        )
        self.assertIsNone(outcome.abort)
        self.assertEqual(outcome.report["return_kind"], "RTI")
        aborted, _, _ = self.run_once(
            lambda state, limits: observation(
                returned=True,
                return_proven=True,
                return_kind="RTI",
                abort="MMIO_FORBIDDEN",
            )
        )
        self.assertIsNotNone(aborted.abort)
        self.assertEqual(aborted.report["return_kind"], "UNKNOWN")

    def test_return_proven_without_correlation_aborts(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(returned=False, return_proven=True)
        )
        self.assertEqual(outcome.abort, "RETURN_PROVEN_WITHOUT_RETURN")
        self.assertFalse(outcome.returned)
        self.assertFalse(outcome.return_proven)

    def test_abort_report_never_keeps_return_claims(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(
                returned=True, return_proven=True, abort="LIMIT"
            )
        )
        self.assertEqual(outcome.abort, "ABORT")
        self.assertEqual(outcome.report["abort"], "ABORT")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_outcome_abort_agrees_with_sanitized_report(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(abort="NOT_AN_ALLOWLISTED_CODE")
        )
        self.assertEqual(outcome.abort, "ABORT")
        self.assertEqual(outcome.report["abort"], outcome.abort)

    def test_malformed_executor_result_aborts_cleanly(self):
        outcome, _, _ = self.run_once(lambda state, limits: {"not": "an observation"})
        self.assertEqual(outcome.abort, "OBSERVATION_MALFORMED")
        self.assertEqual(outcome.report["abort"], "OBSERVATION_MALFORMED")

    def test_malformed_instruction_claim_aborts_without_leaking(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(instructions="10")
        )
        self.assertEqual(outcome.abort, "OBSERVATION_MALFORMED")
        self.assertEqual(outcome.report["abort"], "OBSERVATION_MALFORMED")
        self.assertEqual(outcome.report["instructions"], 0)
        self.assertNotIn("10", outcome.report.values())
        self.assertNotIn("10", str(outcome.report))

    def test_non_sized_mmio_writes_aborts_without_raising(self):
        outcome, _, _ = self.run_once(
            lambda state, limits: observation(mmio_writes=5)
        )
        self.assertEqual(outcome.abort, "OBSERVATION_MALFORMED")
        self.assertEqual(outcome.report["mmio_writes"], 0)

    def test_refused_executor_aborts_with_fixed_code(self):
        def executor(state, limits):
            raise Refused("MMIO_FORBIDDEN")

        outcome, consumed, _ = self.run_once(executor)
        self.assertEqual(outcome.abort, "MMIO_FORBIDDEN")
        self.assertEqual(outcome.report["abort"], "MMIO_FORBIDDEN")
        self.assertEqual(len(consumed), 1)
        self.assertFalse(outcome.returned)
        self.assertFalse(outcome.return_proven)

    def test_exception_and_timeout_abort(self):
        def boom(state, limits):
            raise RuntimeError("boom")

        outcome, _, _ = self.run_once(boom)
        self.assertEqual(outcome.abort, "EXECUTOR_EXCEPTION")

        def timeout(state, limits):
            raise TimeoutError()

        outcome, _, _ = self.run_once(timeout)
        self.assertEqual(outcome.abort, "EXECUTOR_TIMEOUT")

    def test_wall_clock_overrun_aborts(self):
        clock = FakeClock()

        def slow(state, limits):
            clock.advance(31)
            return observation()

        outcome, _, _ = self.run_once(slow, clock=clock)
        self.assertEqual(outcome.abort, "BUDGET_TIME")

    def test_policy_charge_refusal_aborts(self):
        class ChargeRefusing(FakePolicy):
            def charge(self, instructions=1):
                raise Refused("BUDGET_INSTRUCTIONS")

        outcome, _, _ = self.run_once(lambda state, limits: observation(), policy=ChargeRefusing())
        self.assertEqual(outcome.abort, "BUDGET_INSTRUCTIONS")

    def test_consume_refusal_prevents_execution(self):
        executed = []

        def executor(state, limits):
            executed.append(True)
            return observation()

        def consume(p):
            raise Refused("PERMIT_ALREADY_CONSUMED")

        outcome, _, _ = self.run_once(executor, consume=consume)
        self.assertEqual(outcome.abort, "PERMIT_ALREADY_CONSUMED")
        self.assertEqual(executed, [])

    def test_finish_failure_aborts(self):
        policy = FakePolicy()
        policy.finish_error = RuntimeError("finish")
        outcome, _, _ = self.run_once(lambda state, limits: observation(), policy=policy)
        self.assertEqual(outcome.abort, "FINISH_EXCEPTION")

    def test_finish_cannot_desynchronize_outcome_and_report(self):
        class DemotingPolicy(FakePolicy):
            def finish(self, obs):
                demoted = replace(obs, returned=False)
                self.finished = demoted
                return demoted

        outcome, _, _ = self.run_once(
            lambda state, limits: observation(returned=True, return_proven=False),
            policy=DemotingPolicy(),
        )
        self.assertFalse(outcome.returned)
        self.assertEqual(outcome.returned, outcome.report["returned"])
        self.assertEqual(outcome.return_proven, outcome.report["return_proven"])

    def test_bram_change_aborts_the_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp) / "save.bram"
            working = Path(tmp) / "run.bram"
            original.write_bytes(b"0123456789")
            working.write_bytes(b"0123456789")
            digest = isolation.sha256_file(original)
            guard = isolation.BramIsolation(
                original,
                working,
                expected_original_sha256=digest,
                expected_image_sha256=digest,
            )

            def executor(state, limits):
                working.write_bytes(b"012345678X")
                return observation()

            outcome, _, _ = self.run_once(executor, isolation_guard=guard)
            self.assertEqual(outcome.abort, "BRAM_CHANGED")

    def test_bram_original_change_aborts_even_after_executor_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp) / "save.bram"
            working = Path(tmp) / "run.bram"
            original.write_bytes(b"0123456789")
            working.write_bytes(b"0123456789")
            digest = isolation.sha256_file(original)
            guard = isolation.BramIsolation(
                original,
                working,
                expected_original_sha256=digest,
                expected_image_sha256=digest,
            )

            def executor(state, limits):
                original.write_bytes(b"XXXXXXXXXX")
                raise Refused("MMIO_FORBIDDEN")

            outcome, _, _ = self.run_once(executor, isolation_guard=guard)
            self.assertEqual(outcome.abort, "MMIO_FORBIDDEN")
            self.assertFalse(guard.verify_after().original_unchanged)

    def test_malformed_isolation_report_is_a_fixed_abort(self):
        class Reportless:
            def begin(self):
                pass

            def verify_after(self):
                return None

        class NonBoolFlags:
            def begin(self):
                pass

            def verify_after(self):
                return type("Report", (), {
                    "original_unchanged": True, "image_unchanged": "yes"
                })()

        class RaisingFlag:
            def begin(self):
                pass

            def verify_after(self):
                class Broken:
                    image_unchanged = True

                    @property
                    def original_unchanged(self):
                        raise RuntimeError("untrusted report")

                return Broken()

        class RaisingCall:
            def begin(self):
                pass

            def verify_after(self):
                raise ValueError("untrusted call")

        for guard, code in (
            (Reportless(), "BRAM_CHECK_MALFORMED"),
            (NonBoolFlags(), "BRAM_CHECK_MALFORMED"),
            (RaisingFlag(), "BRAM_CHECK_EXCEPTION"),
            (RaisingCall(), "BRAM_CHECK_EXCEPTION"),
        ):
            with self.subTest(guard=type(guard).__name__):
                outcome, _, _ = self.run_once(
                    lambda state, limits: observation(), isolation_guard=guard
                )
                self.assertEqual(outcome.abort, code)
                self.assertFalse(outcome.returned)

    def test_malformed_isolation_report_keeps_an_existing_abort(self):
        class Reportless:
            def begin(self):
                pass

            def verify_after(self):
                return None

        def executor(state, limits):
            raise Refused("MMIO_FORBIDDEN")

        outcome, _, _ = self.run_once(executor, isolation_guard=Reportless())
        self.assertEqual(outcome.abort, "MMIO_FORBIDDEN")

    def test_mutant_return_proof_check_is_detected(self):
        class CorrelatedReturnRunner(runner.ReferenceRunner):
            @staticmethod
            def _classify_return(observation, abort):
                returned, proven, abort = runner.ReferenceRunner._classify_return(observation, abort)
                return returned, returned, abort

        def assertion():
            outcome = CorrelatedReturnRunner(
                FakePolicy(),
                runner.SyntheticExecutor(
                    lambda state, limits: observation(returned=True, return_proven=False)
                ),
                consume=lambda p: None,
                clock=FakeClock(),
            ).run(
                slot=SLOT,
                entry=ENTRY,
                run_id="run-1",
                rom_sha256=ROM,
                bram_image_sha256=BRAM,
                limits=Limits(),
                state=entry_state(),
            )
            self.assertFalse(outcome.return_proven)

        with self.assertRaises(AssertionError):
            assertion()


class SafetyPolicyIntegrationTests(unittest.TestCase):
    def test_policy_preflight_and_one_shot_consume(self):
        clock = FakeClock()
        ledger = make_ledger(clock)
        policy = runner.SafetyPolicy(ledger, approval_obj(clock), clock=clock)
        consumed = []

        def consume(p):
            consumed.append(p)
            ledger.consume(p)

        outcome = runner.ReferenceRunner(
            policy,
            runner.SyntheticExecutor(lambda state, limits: observation()),
            consume=consume,
            clock=clock,
        ).run(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=BRAM,
            limits=Limits(),
            state=entry_state(),
        )
        self.assertIsNone(outcome.abort)
        self.assertEqual(len(consumed), 1)
        self.assertTrue(ledger.is_consumed(consumed[0]))

    def test_policy_without_approval_refuses_and_executes_nothing(self):
        clock = FakeClock()
        ledger = make_ledger(clock)
        policy = runner.SafetyPolicy(ledger, clock=clock)
        executed = []
        outcome = runner.ReferenceRunner(
            policy,
            runner.SyntheticExecutor(
                lambda state, limits: (executed.append(True), observation())[1]
            ),
            consume=lambda p: None,
            clock=clock,
        ).run(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=BRAM,
            limits=Limits(),
            state=entry_state(),
        )
        self.assertEqual(outcome.abort, "APPROVAL_REQUIRED")
        self.assertEqual(executed, [])

    def test_policy_preflight_refusal_keeps_gate_blocked(self):
        clock = FakeClock()
        ledger = make_ledger(clock)
        policy = runner.SafetyPolicy(ledger, approval_obj(clock), clock=clock)
        consumed = []
        outcome = runner.ReferenceRunner(
            policy,
            runner.SyntheticExecutor(lambda state, limits: observation()),
            consume=lambda p: (consumed.append(p), ledger.consume(p)),
            clock=clock,
        ).run(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=BRAM,
            limits=Limits(),
            state=entry_state(mpr=(0, 0, 0, 0, 0, 0, 0, 0)),
        )
        self.assertEqual(outcome.abort, "MPR1_NOT_WORK_RAM")
        self.assertEqual(len(consumed), 1)
        self.assertTrue(ledger.is_consumed(consumed[0]))


class GenuineExecutorSafetyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.original = Path(self._tmp.name) / "save.bram"
        self.working = Path(self._tmp.name) / "run.bram"
        self.original.write_bytes(b"0123456789")
        self.working.write_bytes(b"0123456789")
        self.digest = isolation.sha256_file(self.working)
        self.clock = FakeClock()
        self.ledger = make_ledger(self.clock, bram=self.digest)
        self.approval = approval_obj(self.clock, bram_image_sha256=self.digest)
        self.policy = runner.SafetyPolicy(self.ledger, self.approval, clock=self.clock)

    def isolation_guard(self, **overrides):
        values = dict(
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        values.update(overrides)
        return isolation.BramIsolation(self.original, self.working, **values)

    def genuine(self, call, *, hook=_UNSET, guard=_UNSET):
        return runner.GenuineExecutor(
            call,
            charge_hook=self.policy.charge_hook if hook is _UNSET else hook,
            mmio_guard=self.policy.mmio_guard if guard is _UNSET else guard,
        )

    def run_genuine(self, executor, *, isolation_guard=_UNSET):
        if isolation_guard is _UNSET:
            isolation_guard = self.isolation_guard()
        return runner.ReferenceRunner(
            self.policy,
            executor,
            consume=lambda p: self.ledger.consume(
                p,
                slot=SLOT,
                entry=ENTRY,
                run_id="run-1",
                rom_sha256=ROM,
                bram_image_sha256=self.digest,
                limits=Limits(),
            ),
            isolation=isolation_guard,
            clock=self.clock,
        ).run(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=self.digest,
            limits=Limits(),
            state=entry_state(),
        )

    def test_genuine_run_with_all_preconditions_is_refused_and_calls_zero(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            self.policy.charge_hook(10)
            self.policy.mmio_guard.before_write(0x2000, 1)
            return observation(instructions=10, mmio_writes=((0x2000, 1),))

        outcome = self.run_genuine(
            self.genuine(call), isolation_guard=self.isolation_guard()
        )
        self.assertEqual(outcome.abort, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(outcome.report["abort"], "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])
        self.assertEqual(self.policy.mmio_guard.writes, ())

    def test_in_flight_budget_hook_stops_overrun(self):
        self.policy.authorize(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=self.digest,
            limits=Limits(),
        )
        with self.assertRaises(Refused) as caught:
            self.policy.charge_hook(100_001)
        self.assertEqual(caught.exception.code, "BUDGET_INSTRUCTIONS")

    def test_genuine_without_charge_hook_gets_zero_calls(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        outcome = self.run_genuine(self.genuine(call, hook=object()))
        self.assertEqual(outcome.abort, "BUDGET_HOOK_MISSING")
        self.assertEqual(calls, [])

    def test_genuine_without_mmio_guard_gets_zero_calls(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        outcome = self.run_genuine(
            self.genuine(call, guard=mmio.MmioGuard(frozenset({0x2000})))
        )
        self.assertEqual(outcome.abort, "MMIO_GUARD_MISSING")
        self.assertEqual(calls, [])

    def test_genuine_without_isolation_gets_zero_calls(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        outcome = self.run_genuine(self.genuine(call), isolation_guard=None)
        self.assertEqual(outcome.abort, "BRAM_ISOLATION_MISSING")
        self.assertEqual(calls, [])

    def test_genuine_isolation_hash_mismatch_gets_zero_calls(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        guard = self.isolation_guard(expected_image_sha256="c" * 64)
        outcome = self.run_genuine(self.genuine(call), isolation_guard=guard)
        self.assertEqual(outcome.abort, "BRAM_ISOLATION_MISMATCH")
        self.assertEqual(calls, [])

    def test_genuine_isolation_unpinned_gets_zero_calls(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        guard = self.isolation_guard(expected_original_sha256=None)
        outcome = self.run_genuine(self.genuine(call), isolation_guard=guard)
        self.assertEqual(outcome.abort, "BRAM_ISOLATION_UNPINNED")
        self.assertEqual(calls, [])

    def test_no_executor_flag_enables_genuine_execution(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        executor = self.genuine(call)
        executor.enabled = True
        executor.approved = True
        executor.permit = permit_obj()
        outcome = self.run_genuine(executor)
        self.assertEqual(outcome.abort, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])

    def test_forbidden_mmio_through_guard_refuses_before_side_effect(self):
        guard = self.policy.mmio_guard
        side_effects = []
        with self.assertRaises(Refused) as caught:
            guard.before_write(0x1802, 1)
            side_effects.append(True)
        self.assertEqual(caught.exception.code, "MMIO_FORBIDDEN")
        self.assertEqual(side_effects, [])
        self.assertEqual(guard.writes, ())

    def test_mmio_guard_does_not_carry_writes_across_runs(self):
        clock = FakeClock()
        ledger = make_ledger(clock, bram=self.digest)
        policy = runner.SafetyPolicy(
            ledger,
            approval_obj(clock, bram_image_sha256=self.digest),
            allowlist=frozenset({0x2000}),
            clock=clock,
        )
        def authorize():
            return policy.authorize(
                slot=SLOT,
                entry=ENTRY,
                run_id="run-1",
                rom_sha256=ROM,
                bram_image_sha256=self.digest,
                limits=Limits(),
            )

        authorize()
        policy.mmio_guard.before_write(0x2000, 1)
        self.assertEqual(policy.mmio_guard.writes, ((0x2000, 1),))
        policy._approval = replace(policy._approval, approval_id="approval-second")
        authorize()
        self.assertEqual(policy.mmio_guard.writes, ())


class SanitizerTests(unittest.TestCase):
    def test_only_fixed_keys_and_counts(self):
        obs = observation(
            mmio_writes=((0x2000, 1), (0x2001, 1)),
            ram_delta={0x2000: 0xAA, 0x2001: 0xBB},
            bram_delta={0: 1},
        )
        report = sanitize.sanitize(obs)
        self.assertEqual(set(report), set(sanitize.REPORT_KEYS))
        self.assertEqual(report["mmio_writes"], 2)
        self.assertEqual(report["ram_delta_bytes"], 2)
        self.assertEqual(report["bram_delta_bytes"], 1)
        self.assertNotIn(0xAA, report.values())
        self.assertEqual(report["return_kind"], "UNKNOWN")

    def test_return_kind_is_fixed_and_never_survives_an_abort(self):
        rts = observation(returned=True, return_proven=True, return_kind="RTS")
        rti = observation(returned=True, return_proven=True, return_kind="RTI")
        self.assertEqual(sanitize.sanitize(rts)["return_kind"], "RTS")
        self.assertEqual(sanitize.sanitize(rti)["return_kind"], "RTI")
        # An unproven or aborted return never keeps a success kind.
        unproven = observation(returned=True, return_proven=False, return_kind="RTS")
        self.assertEqual(sanitize.sanitize(unproven)["return_kind"], "UNKNOWN")
        aborted = observation(
            returned=True, return_proven=True, return_kind="RTS", abort="MMIO_FORBIDDEN"
        )
        self.assertEqual(sanitize.sanitize(aborted)["return_kind"], "UNKNOWN")
        self.assertEqual(sanitize.sanitize(None)["return_kind"], "UNKNOWN")

    def test_missing_observation_and_bad_code_are_generic(self):
        report = sanitize.sanitize(None)
        self.assertEqual(set(report), set(sanitize.REPORT_KEYS))
        self.assertEqual(report["abort"], "OBSERVATION_MISSING")
        self.assertEqual(sanitize.sanitize_code("/home/user/secret"), "ABORT")
        self.assertEqual(sanitize.sanitize_code("TOTALLY_UNKNOWN_CODE"), "ABORT")
        self.assertEqual(sanitize.sanitize_code("MMIO_FORBIDDEN"), "MMIO_FORBIDDEN")
        self.assertEqual(sanitize.sanitize_code("PERMIT_NOT_ISSUED"), "PERMIT_NOT_ISSUED")
        self.assertEqual(
            sanitize.sanitize_code("GENUINE_EXECUTION_DISABLED"),
            "GENUINE_EXECUTION_DISABLED",
        )

    def test_malformed_observation_fields_are_coerced_not_raised(self):
        report = sanitize.sanitize(
            observation(
                instructions="10",
                mmio_writes=5,
                ram_delta=None,
                bram_delta=object(),
            )
        )
        self.assertEqual(set(report), set(sanitize.REPORT_KEYS))
        self.assertEqual(report["instructions"], 0)
        self.assertEqual(report["mmio_writes"], 0)
        self.assertEqual(report["ram_delta_bytes"], 0)
        self.assertEqual(report["bram_delta_bytes"], 0)
        self.assertNotIn("10", report.values())
        for value in (-1, True, None, 1.5):
            with self.subTest(value=value):
                self.assertEqual(
                    sanitize.sanitize(observation(instructions=value))["instructions"], 0
                )


class SpecLedgerTests(unittest.TestCase):
    def test_observation_permit_ledger_stays_blocked(self):
        ledger = json.loads((ROOT / "spec" / "reference_observation_permits.json").read_text())
        self.assertEqual(ledger["schema"], "oss-pce-cd-bios/reference-observation-permits/v1")
        self.assertEqual(ledger["execution"], "BLOCKED")
        self.assertFalse(ledger["release_eligible"])
        self.assertEqual(ledger["permits_issued"], 0)
        self.assertEqual(ledger["genuine_abi_verified"], "0/81")
        self.assertEqual(ledger["dev_callable"], 0)
        self.assertEqual(set(ledger["slots"]), {"2", "29", "74"})
        for slot, record in ledger["slots"].items():
            with self.subTest(slot=slot):
                self.assertEqual(record["execution"], "BLOCKED")
                self.assertFalse(record["release_eligible"])
                self.assertEqual(record["permit_state"], "NOT_ISSUED")
                self.assertEqual(record["jsr_count"], 0)
        self.assertNotIn('"ALLOWED"', json.dumps(ledger))

    def test_jsr_gate_rows_2_29_74_stay_blocked_and_slot_1_unchanged(self):
        gate = json.loads((ROOT / "spec" / "reference_jsr_gate.json").read_text())
        self.assertEqual(gate["slots"]["1"]["candidate_entry"], "0xE003")
        for slot in ("1", "2", "29", "74"):
            record = gate["slots"][slot]
            with self.subTest(slot=slot):
                self.assertEqual(record["execution"], "BLOCKED")
                self.assertFalse(record["release_eligible"])
                self.assertEqual(record["candidate_entry"], "0x%04X" % (0xE000 + 3 * int(slot)))
        self.assertNotIn('"ALLOWED"', json.dumps(gate))

    def test_committed_gate_ledger_still_validates(self):
        import reference_jsr_gate as gate

        ledger, contracts = gate.load()
        gate.validate_ledger(ledger, contracts)
        for slot in range(len(contracts["apis"])):
            record = gate.resolve(slot, ledger, contracts)
            self.assertEqual(record["execution"], "BLOCKED")
            self.assertFalse(record["release_eligible"])


if __name__ == "__main__":
    unittest.main()
