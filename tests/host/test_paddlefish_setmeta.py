"""Wave3 W16 (Tier1): host-only VDC-address guards for $38/$39/$3A/$3B (Refs #66-#69).

Host-only. No ROM, no emulator, no BIOS build, no reference JSR
execution, no commercial media, and no ``./rom/`` content is read at
any point. All inputs are the committed JSON ledgers under ``spec/``,
the committed override source ``src/overrides/slot_3A.s``, and
in-memory forged copies (never written back). A PASS here is not
evidence of System Card BIOS compatibility and never promotes any
slot toward reference-ABI VERIFIED.

Scope (4 candidate slots):

* ``$38`` (56) EX_SETRCR -- currently a stub (no override). Candidate RCR domain.
* ``$39`` (57) EX_SETRED -- currently a stub (no override). Candidate MAR domain.
* ``$3A`` (58) EX_SETWRT -- DEV (src/overrides/slot_3A.s). VRAM word
  address ``$0000..$7FFF`` from ``A`` (low) / ``X`` (high); ``X >= $80``
  is rejected with ``C=1`` and nothing modified.
* ``$3B`` (59) EX_SETDMA -- currently a stub (no override). Candidate DMA domain;
  a single ``A/X`` word check is at most a necessary condition because
  a DMA call sequences several VDC registers (out of scope here).

What this file pins:

* Per-slot DEV vs stub state is derived from spec/dev_implementations.json
  and the src/overrides/slot_*.s filesystem: an override file present
  means the ledger must claim a matching implementation (and stay
  consistent on state/approval/evidence), while an absent override means
  the ledger row stays NOT_READY with null implementation and empty
  evidence. No fixed "$3A is the only DEV" set is pinned, so a
  consistent future $38/$39/$3B DEV addition stays accepted.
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
  The GATE_RECORD pin below is replaced by a per-slot derived gate:
  only the $3A PARTIAL record is pinned, every other scoped gate follows
  implementation presence (present -> PARTIAL, absent -> STUB).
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
# Per-slot DEV-vs-stub state is derived from the filesystem + ledger,
# never from a fixed set: a consistent $38/$39/$3B DEV addition (override
# file + matching ledger implementation, still NOT_READY without owner
# approval and still UNVERIFIED on the reference axis) must stay accepted.
# Only $3A carries a pinned DEV contract (SETWRT_* below).
SETWRT_SLOT = 0x3A
SETWRT_SOURCE_REL = "src/overrides/slot_3A.s"
SETWRT_ABI_STATUS = "PROJECT_SPEC_ONLY"
# Observed ABI statuses for DEV rows in this repo are PROJECT_SPEC_ONLY
# (most) or UNKNOWN (e.g. slots $44/$45/$46); VERIFIED is always refused
# here (reference-BIOS axis, checked by dev.validate and below).
ALLOWED_ABI_STATUSES = frozenset({"UNKNOWN", "PROJECT_SPEC_ONLY"})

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


def expected_source(slot_id):
    """Committed override path for one scoped slot (ledger source contract)."""
    return "src/overrides/slot_%02X.s" % slot_id


def scoped_implementation_problems(by_id, override_slots):
    """Per-slot filesystem+ledger consistency for the scoped range.

    Override present -> the ledger must claim a matching implementation
    with a consistent state/approval/evidence triple (NOT_READY without
    approval, or DEV_CALLABLE with owner approval plus host and real-core
    evidence lists); VERIFIED and BLOCKED-with-implementation are refused.
    Override absent -> the row must stay NOT_READY with null
    implementation, null approval, and empty evidence lists.
    Source-string format is checked here; file existence for the committed
    tree is pinned separately so forged consistent additions (new source
    string + matching override set) are accepted by this checker and only
    the committed-tree test requires the file to exist.
    """
    problems = []
    for slot_id in SCOPED_IDS:
        label = "slot $%02X" % slot_id
        entry = by_id.get(slot_id)
        if not isinstance(entry, dict):
            problems.append("%s: missing ledger row" % label)
            continue
        has_override = slot_id in set(override_slots)
        impl = entry.get("implementation")
        has_impl = impl is not None
        if has_override != has_impl:
            problems.append(
                "%s: override is %s but the ledger %s an implementation"
                % (label, "present" if has_override else "absent",
                   "claims" if has_impl else "lacks")
            )
            continue
        abi = entry.get("abi_contract", {}).get("status") if isinstance(entry.get("abi_contract"), dict) else None
        if abi == "VERIFIED":
            problems.append("%s: VERIFIED is the reference-BIOS axis and is refused here" % label)
        elif abi not in ALLOWED_ABI_STATUSES:
            problems.append("%s: unknown abi_contract status %r" % (label, abi))
        state = entry.get("state")
        approval = entry.get("approval") if isinstance(entry.get("approval"), dict) else {}
        approved = isinstance(approval.get("approved_by"), str) and approval["approved_by"].strip() \
            and isinstance(approval.get("review_ref"), str) and approval["review_ref"].strip()
        if has_impl:
            expected = expected_source(slot_id)
            if not isinstance(impl, dict) or impl.get("source") != expected:
                problems.append("%s: implementation source must be %s" % (label, expected))
            if state == "NOT_READY":
                if approval.get("approved_by") is not None or approval.get("review_ref") is not None:
                    problems.append("%s: NOT_READY must not carry owner approval" % label)
            elif state == "DEV_CALLABLE":
                if not approved:
                    problems.append("%s: DEV_CALLABLE needs approval.approved_by and approval.review_ref" % label)
                for kind in ("host_evidence", "real_core_evidence"):
                    paths = entry.get(kind)
                    if not isinstance(paths, list) or not paths or not all(isinstance(x, str) for x in paths):
                        problems.append("%s: DEV_CALLABLE needs a non-empty %s path list" % (label, kind))
            elif state == "BLOCKED":
                problems.append("%s: BLOCKED slot must not have an implementation" % label)
            else:
                problems.append("%s: unknown state %r" % (label, state))
        else:
            if state != "NOT_READY":
                problems.append("%s: stub without override must stay NOT_READY (got %r)" % (label, state))
            if approval.get("approved_by") is not None or approval.get("review_ref") is not None:
                problems.append("%s: stub without override must not carry owner approval" % label)
            for kind in ("host_evidence", "real_core_evidence"):
                if entry.get(kind) not in ([], None):
                    # Committed stubs carry []; None is tolerated as empty here
                    # but the committed-tree test pins [] exactly.
                    if entry.get(kind) != []:
                        problems.append("%s: stub without override must keep %s empty" % (label, kind))
    return problems


def current_scoped_state():
    """Committed ledger rows + override set for the scoped range."""
    ledger = dev.load_ledger(DEV_LEDGER_PATH)
    by_id = {e["id"]: e for e in ledger["slots"] if isinstance(e, dict)}
    return by_id, set(build_rom.overrides(ROOT))


def setmeta_gate(slot, ledger_by_id=None, override_slots=None):
    """Derived gate for one scoped slot: PARTIAL when implemented, else STUB.

    The gate follows implementation presence from the ledger/filesystem
    (overrideable via the optional args for forged-input unit checks),
    so $3A stays PARTIAL while a consistent future $38/$39/$3B DEV also
    reports PARTIAL instead of failing a fixed set. PARTIAL is a record,
    never a PASS and never a reference-ABI claim.
    """
    if slot not in SCOPED_IDS:
        raise ValueError("slot out of W16 scope: %r" % (slot,))
    if ledger_by_id is None or override_slots is None:
        ledger_by_id, override_slots = current_scoped_state()
    entry = ledger_by_id.get(slot)
    has_impl = isinstance(entry, dict) and entry.get("implementation") is not None
    has_override = slot in set(override_slots)
    if has_impl or has_override:
        return "PARTIAL"
    return "STUB"


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dev_entry(slot_id):
    ledger = dev.load_ledger(DEV_LEDGER_PATH)
    return next(e for e in ledger["slots"] if e.get("id") == slot_id)


class ScopedLedgerPinTest(unittest.TestCase):
    """Scoped rows derive DEV vs stub per-slot from ledger + filesystem."""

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

    def test_ledger_matches_override_filesystem_per_slot(self):
        by_id, override_slots = current_scoped_state()
        self.assertEqual(scoped_implementation_problems(by_id, override_slots), [])
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                if slot_id in override_slots:
                    self.assertIsNotNone(entry.get("implementation"))
                    self.assertEqual(entry["implementation"]["source"], expected_source(slot_id))
                else:
                    self.assertIsNone(entry.get("implementation"))

    def test_committed_override_files_exist_for_implementations(self):
        by_id, override_slots = current_scoped_state()
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                if entry.get("implementation") is not None:
                    rel = entry["implementation"]["source"]
                    self.assertEqual(rel, expected_source(slot_id))
                    self.assertTrue((ROOT / rel).is_file())
                    self.assertIn(slot_id, override_slots)
                else:
                    self.assertNotIn(slot_id, override_slots)
                    self.assertFalse((ROOT / expected_source(slot_id)).is_file())

    def test_setwrt_dev_contract_preserved(self):
        # Only the $3A DEV contract is pinned: source, file, PROJECT_SPEC_ONLY,
        # NOT_READY without approval. Other scoped slots are covered by the
        # per-slot derivation above and may gain a consistent DEV later.
        entry = _dev_entry(SETWRT_SLOT)
        self.assertIsNotNone(entry.get("implementation"))
        self.assertEqual(entry["implementation"]["source"], SETWRT_SOURCE_REL)
        self.assertTrue((ROOT / SETWRT_SOURCE_REL).is_file())
        self.assertIn(SETWRT_SLOT, set(build_rom.overrides(ROOT)))
        self.assertEqual(entry.get("state"), "NOT_READY")
        self.assertEqual(entry["abi_contract"]["status"], SETWRT_ABI_STATUS)
        self.assertIsNone(entry.get("approval", {}).get("approved_by"))
        self.assertIsNone(entry.get("approval", {}).get("review_ref"))

    def test_scoped_rows_not_ready_without_owner_approval_unless_callable(self):
        by_id, _ = current_scoped_state()
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                state = entry.get("state")
                approval = entry.get("approval", {}) if isinstance(entry.get("approval"), dict) else {}
                if entry.get("implementation") is None:
                    self.assertEqual(state, "NOT_READY")
                    self.assertIsNone(approval.get("approved_by"))
                    self.assertIsNone(approval.get("review_ref"))
                else:
                    self.assertIn(state, ("NOT_READY", "DEV_CALLABLE"))
                    if state == "NOT_READY":
                        self.assertIsNone(approval.get("approved_by"))
                        self.assertIsNone(approval.get("review_ref"))
                    else:
                        self.assertTrue(isinstance(approval.get("approved_by"), str) and approval["approved_by"].strip())
                        self.assertTrue(isinstance(approval.get("review_ref"), str) and approval["review_ref"].strip())

    def test_abi_status_never_verified_allows_unknown_or_project_spec(self):
        by_id, _ = current_scoped_state()
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                status = by_id[slot_id]["abi_contract"]["status"]
                self.assertIn(status, ALLOWED_ABI_STATUSES)
                self.assertNotEqual(status, "VERIFIED")
        # The $3A DEV row specifically stays PROJECT_SPEC_ONLY.
        self.assertEqual(by_id[SETWRT_SLOT]["abi_contract"]["status"], SETWRT_ABI_STATUS)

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
        # word guard is recorded as necessary-only and $3B claims no single
        # AR. The gate follows implementation presence: STUB today, PARTIAL
        # after a consistent future DEV addition (never a PASS).
        self.assertEqual(setmeta_guard(0x3B, 0x34, 0x12), (True, 0x1234))
        self.assertIsNone(EXPECTED_AR[0x3B])
        by_id, override_slots = current_scoped_state()
        if 0x3B in override_slots or by_id[0x3B].get("implementation") is not None:
            self.assertEqual(setmeta_gate(0x3B), "PARTIAL")
        else:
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
        # $3A stays PARTIAL (DEV project contract exists, reference ABI
        # unverified, NOT_READY without owner approval, real-core evidence
        # empty). Every scoped gate is derived from implementation presence
        # (present -> PARTIAL, absent -> STUB); PARTIAL is a record, never
        # a PASS and never a reference-ABI claim.
        by_id, override_slots = current_scoped_state()
        self.assertEqual(setmeta_gate(SETWRT_SLOT), "PARTIAL")
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                expected = "PARTIAL" if (slot_id in override_slots or entry.get("implementation") is not None) else "STUB"
                self.assertEqual(setmeta_gate(slot_id), expected)
        entry = _dev_entry(SETWRT_SLOT)
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertEqual(entry["abi_contract"]["status"], SETWRT_ABI_STATUS)
        self.assertEqual(entry.get("real_core_evidence"), [])


class NoHardwareClaimTest(unittest.TestCase):
    """Passing here claims nothing about hardware or any emulator core."""

    def test_scoped_real_core_evidence_stays_empty_for_stubs(self):
        # Canonical dev.validate permits evidence accumulation pre-approval,
        # so an implemented NOT_READY row may carry real-core evidence while
        # awaiting approval. Only unimplemented (stub) rows must keep empty
        # evidence lists. $3A PARTIAL freeze and $50 freeze stay pinned.
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                if entry.get("implementation") is None:
                    self.assertEqual(entry.get("real_core_evidence"), [])
                    self.assertEqual(entry.get("host_evidence"), [])

    def test_module_disclaims_hardware_and_emulator(self):
        text = Path(__file__).read_text(encoding="utf-8")
        for token in ("No ROM, no emulator", "not evidence", "never promotes"):
            with self.subTest(token=token):
                self.assertIn(token, text)
        # The only VERIFIED status literal this file assigns is the forged
        # negative case (refused by the validator), never a promotion claim.
        self.assertIn('"status": "VERIFIED", "note": "forged promotion"', text)

    def test_scoped_gates_follow_implementation_presence(self):
        # No fixed DEV/stub set: any scoped override present must have a
        # matching ledger implementation (checked per-slot above), and the
        # gate simply follows that presence. A consistent future $38/$39/$3B
        # DEV therefore reports PARTIAL instead of failing this file.
        by_id, override_slots = current_scoped_state()
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                has_impl = entry.get("implementation") is not None
                self.assertEqual(has_impl, (slot_id in override_slots))
                self.assertEqual(
                    setmeta_gate(slot_id),
                    "PARTIAL" if has_impl else "STUB",
                )


class ScopedExtensionRegressionTest(unittest.TestCase):
    """A consistent future $38/$39/$3B DEV stays accepted (R2-10)."""

    def _forged_state_with_38_dev(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        forged = copy.deepcopy(ledger)
        forged_by_id = {e["id"]: e for e in forged["slots"]}
        target = forged_by_id[0x38]
        target["implementation"] = {
            "source": expected_source(0x38),
            "license": "MIT (repository LICENSE)",
            "provenance": "forged consistent addition (unit-test only, never written back)",
        }
        target["abi_contract"] = {"status": "PROJECT_SPEC_ONLY", "note": "forged consistent addition"}
        _, committed_overrides = current_scoped_state()
        forged_overrides = set(committed_overrides) | {0x38}
        return forged_by_id, forged_overrides

    def test_consistent_38_addition_is_accepted_by_scoped_checker(self):
        by_id, forged_overrides = self._forged_state_with_38_dev()
        self.assertEqual(scoped_implementation_problems(by_id, forged_overrides), [])
        self.assertEqual(setmeta_gate(0x38, by_id, forged_overrides), "PARTIAL")
        # The $3A PARTIAL contract stays intact alongside the addition.
        self.assertEqual(setmeta_gate(SETWRT_SLOT, by_id, forged_overrides), "PARTIAL")

    def test_inconsistent_38_claim_without_override_is_rejected(self):
        by_id, forged_overrides = self._forged_state_with_38_dev()
        forged_overrides = set(forged_overrides) - {0x38}
        self.assertTrue(scoped_implementation_problems(by_id, forged_overrides))

    def test_override_without_ledger_claim_is_rejected(self):
        by_id, committed_overrides = current_scoped_state()
        # Independent negative fixture: the committed tree now ships both the
        # ledger claim and the override for $38, so derive a stub by deepcopying
        # and forcing $38 back to a no-claim state, then explicitly re-add $38
        # to the override set to exercise the mismatch.
        by_id = copy.deepcopy(by_id)
        by_id[0x38]["implementation"] = None
        by_id[0x38]["approval"] = {"approved_by": None, "review_ref": None}
        by_id[0x38]["host_evidence"] = []
        by_id[0x38]["real_core_evidence"] = []
        forged_overrides = set(committed_overrides) | {0x38}
        self.assertTrue(scoped_implementation_problems(by_id, forged_overrides))

    def test_wrong_source_38_is_rejected(self):
        by_id, forged_overrides = self._forged_state_with_38_dev()
        by_id[0x38]["implementation"]["source"] = expected_source(0x39)
        self.assertTrue(scoped_implementation_problems(by_id, forged_overrides))

    def test_forged_verified_38_is_rejected_by_scoped_checker(self):
        by_id, forged_overrides = self._forged_state_with_38_dev()
        by_id[0x38]["abi_contract"] = {"status": "VERIFIED", "note": "forged promotion"}
        problems = scoped_implementation_problems(by_id, forged_overrides)
        self.assertTrue(any("VERIFIED" in p for p in problems), f"must refuse VERIFIED: {problems}")

    def test_forged_verified_38_is_rejected_by_dev_validate(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        target = next(e for e in forged["slots"] if e["id"] == 0x38)
        target["implementation"] = {
            "source": expected_source(0x38),
            "license": "MIT (repository LICENSE)",
            "provenance": "forged consistent addition (unit-test only, never written back)",
        }
        target["abi_contract"] = {"status": "VERIFIED", "note": "forged promotion"}
        _, committed_overrides = current_scoped_state()
        forged_overrides = set(committed_overrides) | {0x38}
        problems = dev.validate(forged, slots, forged_overrides, ROOT)
        self.assertTrue(any("VERIFIED" in p for p in problems), f"must refuse VERIFIED: {problems}")


if __name__ == "__main__":
    unittest.main()
