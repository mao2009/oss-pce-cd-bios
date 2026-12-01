"""Wave3 W16 (Tier1): host-only VDC-address guards for $38/$39/$3A/$3B (Refs #66-#69).

Host-only. No ROM, no emulator, no BIOS build, no reference JSR
execution, no commercial media, and no ``./rom/`` content is read at
any point. All inputs are the committed JSON ledgers under ``spec/``,
the committed override source ``src/overrides/slot_3A.s``, and
in-memory forged copies (never written back). A PASS here is not
evidence of System Card BIOS compatibility and never promotes any
slot toward reference-ABI VERIFIED.

Scope (4 candidate slots):

* ``$38`` (56) EX_SETRCR -- stub (no override). Candidate RCR domain.
* ``$39`` (57) EX_SETRED -- stub (no override). Candidate MAR domain.
* ``$3A`` (58) EX_SETWRT -- DEV (src/overrides/slot_3A.s). VRAM word
  address ``$0000..$7FFF`` from ``A`` (low) / ``X`` (high); ``X >= $80``
  is rejected with ``C=1`` and nothing modified.
* ``$3B`` (59) EX_SETDMA -- stub (no override). Candidate DMA domain;
  a single ``A/X`` word check is at most a necessary condition because
  a DMA call sequences several VDC registers (out of scope here).

What this file pins:

* DEV vs stub status matches spec/dev_implementations.json and the
  src/overrides/slot_*.s filesystem (1 DEV + 3 stubs in scope).
* No VERIFIED promotion on either axis: committed ledgers carry no
  VERIFIED token, dev.validate()/contracts.validate_contracts()
  pass, reference_jsr_gate.require_allowed() refuses every scoped
  slot, and forged VERIFIED rows are refused by the checkers.
* Candidate 16-bit VDC word-address domain: ``$0000``/``$0001``/``$7FFF``
  valid, ``$8000``/``$FFFF`` overflow rejected (``X >= $80``), strict-int
  bytes only (bool/float/str refused, out-of-range raises).
* VDC snapshot model: an invalid address leaves the whole snapshot
  unchanged (equal copy); a valid address latches the word (and the
  single-register AR hypothesis where one exists).
* ``$3A`` gate completion is recorded as PARTIAL, not PASS: the DEV
  project contract exists but the reference ABI stays UNVERIFIED,
  ``NOT_READY`` without owner approval, and real-core evidence empty.
  The GATE_RECORD pin below is that record.
* No hardware claim: real-core evidence stays empty for all four
  slots and the reference verification axis stays NOT_RUN.
"""

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "tools"))

import build_rom  # noqa: E402
import contracts  # noqa: E402
import dev_implementations as dev  # noqa: E402
import reference_jsr_gate as jsr_gate  # noqa: E402

SLOTS_PATH = ROOT / "spec" / "api_slots.json"
CONTRACTS_PATH = ROOT / "spec" / "api_contracts.json"
DEV_LEDGER_PATH = ROOT / "spec" / "dev_implementations.json"
JSR_GATE_PATH = ROOT / "spec" / "reference_jsr_gate.json"
SETWRT_SOURCE = ROOT / "src" / "overrides" / "slot_3A.s"

# Scoped candidate slots: $38/$39/$3A/$3B.
SCOPED_IDS = (56, 57, 58, 59)
SCOPED_NAMES = {
    56: "EX_SETRCR",
    57: "EX_SETRED",
    58: "EX_SETWRT",
    59: "EX_SETDMA",
}
EXPECTED_DEV_IDS = frozenset({58})
EXPECTED_STUB_IDS = frozenset({56, 57, 59})
EXPECTED_SOURCES = {58: "src/overrides/slot_3A.s"}
EXPECTED_ABI = {
    56: "UNKNOWN",
    57: "UNKNOWN",
    58: "PROJECT_SPEC_ONLY",
    59: "UNKNOWN",
}

# Gate record for this wave: $3A is PARTIAL (DEV project contract
# exists, reference ABI unverified), the three stubs are STUB.
# PARTIAL is a record, never a PASS.
GATE_RECORD = {
    "$38": "STUB",
    "$39": "STUB",
    "$3A": "PARTIAL",
    "$3B": "STUB",
}

# Candidate 16-bit VDC word-address domain (project hypothesis, NOT a
# reference ABI claim): X is the high byte, so X >= $80 overflows the
# 32K-word VRAM ($0000..$7FFF).
VRAM_WORD_MAX = 0x7FFF

# Single-register AR hypothesis per slot (public HuC6270 register
# indices R00 MAWR / R01 MAR / R06 RCR). $3B sequences several DMA
# registers, so it carries no single-AR claim (None).
EXPECTED_AR = {56: 6, 57: 1, 58: 0, 59: None}


def candidate_entry(slot_id):
    """Candidate jump-table address $E000 + 3 * slot (mapping hypothesis)."""
    return "0x%04X" % (0xE000 + 3 * slot_id)


def _require_strict_byte(value, label):
    """Strict-int byte check: bool/float/str are refused, never coerced."""
    if type(value) is not int:
        raise ValueError("%s must be a strict int byte: %r" % (label, value))
    if not 0 <= value <= 0xFF:
        raise ValueError("%s out of byte range: %r" % (label, value))
    return value


def vdc_word(a, x):
    """Candidate VDC word address (X:A). Raises on non-byte input."""
    _require_strict_byte(a, "A")
    _require_strict_byte(x, "X")
    return ((x << 8) | a) & 0xFFFF


def vdc_word_allowed(a, x):
    """Candidate domain guard: True iff X:A is inside $0000..$7FFF."""
    _require_strict_byte(a, "A")
    _require_strict_byte(x, "X")
    return x < 0x80


def setmeta_guard(slot, a, x):
    """Scoped guard: (ok, word_or_None) for one candidate slot.

    The same word-domain hypothesis applies to every scoped slot as a
    necessary condition; for $3B it is explicitly not sufficient (a DMA
    call sequences several registers, out of scope here). Raises
    ValueError for an out-of-scope slot or non-byte input.
    """
    if slot not in SCOPED_IDS:
        raise ValueError("slot out of W16 scope: %r" % (slot,))
    _require_strict_byte(a, "A")
    _require_strict_byte(x, "X")
    if x >= 0x80:
        return False, None
    return True, (x << 8) | a


def fresh_snapshot(latch=0x0000, ar=0):
    """Fresh in-memory VDC latch snapshot (host model only, not hardware)."""
    return {"latch": latch & 0xFFFF, "ar": ar}


def apply_word(snapshot, slot, a, x):
    """Apply one candidate A/X word to a snapshot copy.

    Returns (ok, new_snapshot). An invalid address returns ok=False
    with new_snapshot equal to the input (nothing modified); the input
    dict itself is never mutated. Raises ValueError for an
    out-of-scope slot or non-byte input.
    """
    if slot not in SCOPED_IDS:
        raise ValueError("slot out of W16 scope: %r" % (slot,))
    _require_strict_byte(a, "A")
    _require_strict_byte(x, "X")
    out = dict(snapshot)
    if x >= 0x80:
        return False, out
    out["latch"] = ((x << 8) | a) & 0xFFFF
    expected_ar = EXPECTED_AR[slot]
    if expected_ar is not None:
        out["ar"] = expected_ar
    return True, out


def setmeta_gate(slot):
    """Recorded gate for one scoped slot: PARTIAL ($3A) or STUB."""
    if slot not in SCOPED_IDS:
        raise ValueError("slot out of W16 scope: %r" % (slot,))
    return "PARTIAL" if slot == 0x3A else "STUB"


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dev_entry(slot_id):
    ledger = dev.load_ledger(DEV_LEDGER_PATH)
    return next(e for e in ledger["slots"] if e.get("id") == slot_id)


class ScopedLedgerPinTest(unittest.TestCase):
    """The 4 scoped rows pin 1 DEV ($3A) + 3 stubs with exact names/entries."""

    def test_scoped_names_match_api_slots_inventory(self):
        slots = {s["id"]: s["candidate_name"] for s in _load_json(SLOTS_PATH)["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(slots[slot_id], SCOPED_NAMES[slot_id])

    def test_candidate_entries_follow_e000_plus_3slot(self):
        apis = {a["slot"]: a for a in _load_json(CONTRACTS_PATH)["apis"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(apis[slot_id]["candidate_entry"], candidate_entry(slot_id))
                self.assertEqual(apis[slot_id]["candidate_name"], SCOPED_NAMES[slot_id])

    def test_dev_stub_split_pins_single_dev_3a(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                if slot_id in EXPECTED_DEV_IDS:
                    self.assertIsNotNone(entry.get("implementation"))
                    self.assertEqual(entry["implementation"]["source"], EXPECTED_SOURCES[slot_id])
                    self.assertTrue((ROOT / EXPECTED_SOURCES[slot_id]).is_file())
                else:
                    self.assertIn(slot_id, EXPECTED_STUB_IDS)
                    self.assertIsNone(entry.get("implementation"))

    def test_scoped_rows_are_not_ready_without_owner_approval(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                self.assertEqual(entry.get("state"), "NOT_READY")
                self.assertIsNone(entry.get("approval", {}).get("approved_by"))
                self.assertIsNone(entry.get("approval", {}).get("review_ref"))

    def test_abi_status_project_only_for_dev_unknown_for_stubs(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(by_id[slot_id]["abi_contract"]["status"], EXPECTED_ABI[slot_id])

    def test_override_filesystem_matches_split(self):
        override_slots = set(build_rom.overrides(ROOT))
        for slot_id in EXPECTED_DEV_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertIn(slot_id, override_slots)
        for slot_id in EXPECTED_STUB_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertNotIn(slot_id, override_slots)

    def test_scoped_reference_axis_stays_not_started(self):
        apis = {a["slot"]: a for a in _load_json(CONTRACTS_PATH)["apis"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(apis[slot_id]["implementation_status"], "NOT_STARTED")
                self.assertEqual(apis[slot_id]["mapping_status"], "HYPOTHESIS")


class NoVerifiedPromotionTest(unittest.TestCase):
    """Neither ledger axis carries VERIFIED; the JSR gate refuses every scoped slot."""

    def test_dev_ledger_raw_text_has_no_verified_row(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        for entry in ledger["slots"]:
            with self.subTest(slot=entry.get("id")):
                self.assertNotEqual(entry.get("abi_contract", {}).get("status"), "VERIFIED")

    def test_scoped_api_contracts_verification_stays_not_run(self):
        apis = {a["slot"]: a for a in _load_json(CONTRACTS_PATH)["apis"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(
                    apis[slot_id]["verification"],
                    {"status": "NOT_RUN", "executed_callee": False, "evidence": []},
                )

    def test_committed_ledgers_pass_validators(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        self.assertEqual(dev.validate(ledger, slots, set(build_rom.overrides(ROOT)), ROOT), [])
        data = _load_json(CONTRACTS_PATH)
        inventory = _load_json(SLOTS_PATH)
        inventory_text = (ROOT / "docs" / "api-inventory.md").read_text(encoding="utf-8")
        self.assertIsNone(contracts.validate_contracts(data, inventory, inventory_text))

    def test_forged_dev_verified_row_is_refused(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        target = next(e for e in forged["slots"] if e["id"] == 0x3A)
        target["abi_contract"] = {"status": "VERIFIED", "note": "forged promotion"}
        problems = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(any("VERIFIED" in p for p in problems), f"must refuse VERIFIED: {problems}")

    def test_reference_jsr_gate_refuses_every_scoped_slot(self):
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                with self.assertRaises(jsr_gate.GateRefused):
                    jsr_gate.require_allowed("slot-%02x" % slot_id)


class VdcWordDomainTest(unittest.TestCase):
    """Candidate word-address domain: 0 / 1 / max valid, overflow rejected."""

    def test_address_zero_is_valid(self):
        self.assertTrue(vdc_word_allowed(0x00, 0x00))
        self.assertEqual(vdc_word(0x00, 0x00), 0x0000)
        self.assertEqual(setmeta_guard(0x3A, 0x00, 0x00), (True, 0x0000))

    def test_address_one_is_valid(self):
        self.assertTrue(vdc_word_allowed(0x01, 0x00))
        self.assertEqual(vdc_word(0x01, 0x00), 0x0001)
        self.assertEqual(setmeta_guard(0x3A, 0x01, 0x00), (True, 0x0001))

    def test_address_max_7fff_is_valid(self):
        self.assertTrue(vdc_word_allowed(0xFF, 0x7F))
        self.assertEqual(vdc_word(0xFF, 0x7F), VRAM_WORD_MAX)
        self.assertEqual(setmeta_guard(0x3A, 0xFF, 0x7F), (True, 0x7FFF))

    def test_address_7ffe_boundary_valid(self):
        self.assertTrue(vdc_word_allowed(0xFE, 0x7F))
        self.assertEqual(vdc_word(0xFE, 0x7F), 0x7FFE)

    def test_overflow_8000_rejected(self):
        self.assertFalse(vdc_word_allowed(0x00, 0x80))
        self.assertEqual(vdc_word(0x00, 0x80), 0x8000)
        self.assertEqual(setmeta_guard(0x3A, 0x00, 0x80), (False, None))

    def test_overflow_ffff_rejected(self):
        self.assertFalse(vdc_word_allowed(0xFF, 0xFF))
        self.assertEqual(vdc_word(0xFF, 0xFF), 0xFFFF)
        self.assertEqual(setmeta_guard(0x3A, 0xFF, 0xFF), (False, None))

    def test_x_boundary_7f_ok_80_reject(self):
        self.assertTrue(vdc_word_allowed(0x34, 0x7F))
        self.assertFalse(vdc_word_allowed(0x34, 0x80))
        ok, word = setmeta_guard(0x38, 0x34, 0x7F)
        self.assertEqual((ok, word), (True, 0x7F34))
        self.assertEqual(setmeta_guard(0x38, 0x34, 0x80), (False, None))

    def test_all_scoped_slots_share_word_domain(self):
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(setmeta_guard(slot_id, 0x00, 0x00), (True, 0x0000))
                self.assertEqual(setmeta_guard(slot_id, 0x01, 0x00), (True, 0x0001))
                self.assertEqual(setmeta_guard(slot_id, 0xFF, 0x7F), (True, 0x7FFF))
                self.assertEqual(setmeta_guard(slot_id, 0x00, 0x80), (False, None))
                self.assertEqual(setmeta_guard(slot_id, 0xFF, 0xFF), (False, None))

    def test_non_byte_inputs_raise(self):
        for a, x in ((256, 0), (0, 256), (-1, 0), (0, -1), (0x100, 0x17F)):
            with self.subTest(a=a, x=x):
                with self.assertRaises(ValueError):
                    vdc_word(a, x)
                with self.assertRaises(ValueError):
                    vdc_word_allowed(a, x)
                with self.assertRaises(ValueError):
                    setmeta_guard(0x3A, a, x)

    def test_bool_float_str_inputs_are_refused_despite_coercion(self):
        # True == 1 and 1.0 == 1 in Python: strict-int rejects them so a
        # forged "address 1" cannot smuggle a non-address type past the guard.
        for a, x in ((True, 0), (0, False), (1.0, 0), (0, 1.0), ("1", 0), (0, "0"), (None, 0)):
            with self.subTest(a=repr(a), x=repr(x)):
                with self.assertRaises(ValueError):
                    vdc_word(a, x)
                with self.assertRaises(ValueError):
                    setmeta_guard(0x39, a, x)


class VdcSnapshotTest(unittest.TestCase):
    """Invalid addresses leave the whole VDC snapshot unchanged; valid ones latch."""

    def test_snapshot_unchanged_on_invalid_all_slots(self):
        seeds = (fresh_snapshot(), fresh_snapshot(latch=0x1234, ar=5), fresh_snapshot(latch=0x7FFF, ar=1))
        for slot_id in SCOPED_IDS:
            for a, x in ((0x00, 0x80), (0xAB, 0xFF), (0xFF, 0xC0)):
                for seed in seeds:
                    with self.subTest(slot=hex(slot_id), a=hex(a), x=hex(x), seed=seed):
                        before = dict(seed)
                        ok, after = apply_word(seed, slot_id, a, x)
                        self.assertFalse(ok)
                        self.assertEqual(after, before)

    def test_snapshot_input_dict_is_never_mutated(self):
        for slot_id in SCOPED_IDS:
            for a, x in ((0x34, 0x12), (0x00, 0x80)):
                with self.subTest(slot=hex(slot_id), a=hex(a), x=hex(x)):
                    seed = fresh_snapshot(latch=0x5555, ar=3)
                    before = dict(seed)
                    apply_word(seed, slot_id, a, x)
                    self.assertEqual(seed, before)

    def test_snapshot_updates_latch_and_ar_on_valid(self):
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                ok, after = apply_word(fresh_snapshot(), slot_id, 0x34, 0x12)
                self.assertTrue(ok)
                self.assertEqual(after["latch"], 0x1234)
                expected_ar = EXPECTED_AR[slot_id]
                if expected_ar is None:
                    # $3B carries no single-AR claim: latch records, AR untouched.
                    self.assertEqual(after["ar"], 0)
                else:
                    self.assertEqual(after["ar"], expected_ar)

    def test_snapshot_zero_and_max_latch_round_trip(self):
        ok_lo, after_lo = apply_word(fresh_snapshot(latch=0xFFFF, ar=7), 0x3A, 0x00, 0x00)
        self.assertTrue(ok_lo)
        self.assertEqual((after_lo["latch"], after_lo["ar"]), (0x0000, 0))
        ok_hi, after_hi = apply_word(fresh_snapshot(), 0x3A, 0xFF, 0x7F)
        self.assertTrue(ok_hi)
        self.assertEqual((after_hi["latch"], after_hi["ar"]), (0x7FFF, 0))

    def test_setdma_single_word_is_necessary_not_sufficient(self):
        # $3B needs a source/dest/length register sequence, so the shared
        # word guard is recorded as necessary-only: a valid word still
        # leaves the $3B gate at STUB and claims no single AR.
        self.assertEqual(setmeta_guard(0x3B, 0x34, 0x12), (True, 0x1234))
        self.assertIsNone(EXPECTED_AR[0x3B])
        self.assertEqual(setmeta_gate(0x3B), "STUB")


class SetwrtSourceContractTest(unittest.TestCase):
    """$3A DEV source pins the X>=$80 gate ahead of the MPR0 window."""

    def test_setwrt_source_guards_x80_before_window(self):
        text = SETWRT_SOURCE.read_text(encoding="utf-8")
        self.assertIn("cpx #$80", text)
        self.assertIn("bcs setwrt_reject", text)
        # The range branch must precede any VDC port access in file order.
        self.assertLess(text.index("cpx #$80"), text.index("stz a:$0000"))

    def test_setwrt_source_uses_absolute_vdc_forms(self):
        text = SETWRT_SOURCE.read_text(encoding="utf-8")
        for token in ("stz a:$0000", "sta a:$0002", "stx a:$0003"):
            with self.subTest(token=token):
                self.assertIn(token, text)

    def test_setwrt_reject_path_writes_no_vdc_ports(self):
        text = SETWRT_SOURCE.read_text(encoding="utf-8")
        tail = text.split("setwrt_reject:")[1]
        self.assertNotIn("sta", tail)
        self.assertNotIn("stz", tail)
        self.assertNotIn("stx", tail)
        self.assertIn("sec", tail)
        self.assertIn("rts", tail)

    def test_partial_gate_3a_recorded_not_pass(self):
        self.assertEqual(GATE_RECORD, {"$38": "STUB", "$39": "STUB", "$3A": "PARTIAL", "$3B": "STUB"})
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(setmeta_gate(slot_id), GATE_RECORD["$%02X" % slot_id])
        entry = _dev_entry(0x3A)
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertEqual(entry.get("real_core_evidence"), [])


class NoHardwareClaimTest(unittest.TestCase):
    """Passing here claims nothing about hardware or any emulator core."""

    def test_scoped_real_core_evidence_stays_empty(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(by_id[slot_id].get("real_core_evidence"), [])

    def test_module_disclaims_hardware_and_emulator(self):
        text = Path(__file__).read_text(encoding="utf-8")
        for token in ("No ROM, no emulator", "not evidence", "never promotes"):
            with self.subTest(token=token):
                self.assertIn(token, text)
        # The only VERIFIED status literal this file assigns is the forged
        # negative case (refused by the validator), never a promotion claim.
        self.assertIn('"status": "VERIFIED", "note": "forged promotion"', text)

    def test_no_stub_slot_gains_an_override_file(self):
        for slot_id in EXPECTED_STUB_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertFalse((ROOT / "src" / "overrides" / ("slot_%02X.s" % slot_id)).is_file())


if __name__ == "__main__":
    unittest.main()
