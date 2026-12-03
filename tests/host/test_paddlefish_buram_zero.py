"""Wave3 W14 (Tier1): host-only BURAM $1A READ / $1B WRITE zero-test.

Host-only. No ROM, no emulator, no BIOS build, no reference JSR execution,
no commercial media, and no ``./rom/`` content is read at any point. All
inputs are the committed JSON ledgers under ``spec/``, the committed
override filesystem under ``src/overrides/``, and in-memory forged copies
(never written back). A PASS here is not evidence of System Card BIOS
compatibility and never promotes any slot toward reference-ABI VERIFIED.

Scope (2 candidate slots):

* ``$1A`` (26) BM_READ  -- stub (no override), entry ``$E04E``.
* ``$1B`` (27) BM_WRITE -- stub (no override), entry ``$E051``. DANGEROUS
  (``tools/reference_bios_scenarios.py``) so the host model refuses every
  destructive write unless the caller passes the explicit keyword
  ``allow_destructive=True`` (exact ``True`` only).

A legitimate DEV addition for these slots is allowed: state ``NOT_READY``
(stub or implemented-pending-approval) or ``DEV_CALLABLE`` with a matching
``src/overrides/slot_XX.s`` implementation, existing evidence files, and
owner approval, all enforced through ``tools/dev_implementations.py``
consistency (ledger presence matches override presence). The reference-BIOS
axis stays pinned (``UNKNOWN`` or ``PROJECT_SPEC_ONLY``, never ``VERIFIED``).

What this file pins:

* Ledger zero-or-consistent-DEV state: names/entries/mapping (HYPOTHESIS),
  UNKNOWN-or-PROJECT_SPEC_ONLY contracts, NOT_READY stubs or consistent DEV
  rows with matching ledger/override presence plus existing evidence and
  owner approval when DEV_CALLABLE, NOT_RUN verification, zero VERIFIED
  rows, validators pass, forged VERIFIED refused.
* HOST_MODEL synthetic zero-test model (PROJECT-INVENTED, never a System Card claim):
  ``MockBram = {entries, formatted, capacity, end}`` with 12-byte names,
  ``MOCK_ENTRY_OVERHEAD = 18`` mock-internal arithmetic, and strict
  fail-closed gates. READ is read-only. WRITE is refused without explicit
  destructive permission, refused when unformatted (BLOCKED), and refused
  on bad names or over-capacity. The model touches only the dicts it is
  handed, so it cannot reach a real save, device, MMIO window, or file.
"""

import copy
import json
import sys
import unittest
import unittest.mock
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

# Scoped candidate slots: $1A BM_READ, $1B BM_WRITE.
SCOPED_IDS = (26, 27)
SCOPED_NAMES = {26: "BM_READ", 27: "BM_WRITE"}
EXPECTED_ENTRIES = {26: "0xE04E", 27: "0xE051"}

# Scoped slots accept the committed zero state OR a legitimate consistent DEV
# addition: NOT_READY stub, NOT_READY with implementation pending approval, or
# DEV_CALLABLE with implementation + existing evidence files + owner approval.
# The reference-BIOS axis stays pinned: UNKNOWN or PROJECT_SPEC_ONLY only,
# never VERIFIED. Ledger/override consistency runs through dev.validate.
ALLOWED_SCOPED_STATES = ("NOT_READY", "DEV_CALLABLE")
ALLOWED_SCOPED_ABI = ("UNKNOWN", "PROJECT_SPEC_ONLY")


def _assert_scoped_row_allows_zero_or_dev(testcase, entry, slot_id, override_slots):
    """Zero stub or consistent DEV row; ledger presence matches override presence."""
    testcase.assertEqual(entry.get("candidate_name"), SCOPED_NAMES[slot_id])
    testcase.assertIn(entry.get("state"), ALLOWED_SCOPED_STATES)
    testcase.assertIn(entry.get("abi_contract", {}).get("status"), ALLOWED_SCOPED_ABI)
    implemented = slot_id in override_slots
    testcase.assertEqual(entry.get("implementation") is not None, implemented,
                         "ledger implementation presence must match override presence")
    if entry.get("implementation") is not None:
        expected = "src/overrides/slot_%02X.s" % slot_id
        testcase.assertEqual(entry["implementation"].get("source"), expected)
        testcase.assertTrue((ROOT / expected).is_file())
        testcase.assertTrue(isinstance(entry["implementation"].get("license"), str)
                            and entry["implementation"]["license"].strip())
    if entry.get("state") == "DEV_CALLABLE":
        approval = entry.get("approval") or {}
        testcase.assertTrue(isinstance(approval.get("approved_by"), str)
                            and approval["approved_by"].strip())
        testcase.assertTrue(isinstance(approval.get("review_ref"), str)
                            and approval["review_ref"].strip())
        for kind in ("host_evidence", "real_core_evidence"):
            paths = entry.get(kind) or []
            testcase.assertTrue(paths, "DEV_CALLABLE needs %s" % kind)
            for path in paths:
                target = (ROOT / path).resolve()
                testcase.assertTrue(target.is_relative_to(ROOT.resolve()) and target.is_file(),
                                    "missing evidence file: %s" % path)
    elif entry.get("implementation") is None:
        # Bare zero stub: no approval, empty evidence.
        testcase.assertIsNone((entry.get("approval") or {}).get("approved_by"))
        testcase.assertIsNone((entry.get("approval") or {}).get("review_ref"))
        testcase.assertEqual(entry.get("host_evidence"), [])
        testcase.assertEqual(entry.get("real_core_evidence"), [])

# ---------------------------------------------------------------------------
# HOST_MODEL synthetic zero-test model (PROJECT-INVENTED, host-only, no BIOS
# claim). Real-core BURAM validation stays a follow-up; this model never
# reaches hardware, saves, or devices.
# ---------------------------------------------------------------------------

NAME_LEN = 12
MOCK_ENTRY_OVERHEAD = 18
MOCK_DEFAULT_CAPACITY = 2048

OK = "OK"
NOT_FOUND = "NOT_FOUND"
NOT_FORMATTED = "NOT_FORMATTED"
REFUSED = "REFUSED"
FULL = "FULL"
CORRUPTED = "CORRUPTED"
REFUSED_UNCONFIRMED = "REFUSED_UNCONFIRMED"


def mock_used(entries):
    """PROJECT-INVENTED usage arithmetic over an entry list."""
    return sum(MOCK_ENTRY_OVERHEAD + len(e["data"]) for e in entries)


def _type_is(value, allowed):
    """Exact-type membership (identity only, never metaclass __eq__)."""
    t = type(value)
    return any(t is a for a in allowed)


def _is_valid_name(name):
    """True iff exact bytes/bytearray of length 12 (subclasses refused)."""
    return _type_is(name, (bytes, bytearray)) and len(name) == NAME_LEN


def _is_valid_data_type(data):
    """True iff exact bytes/bytearray (length checked against capacity later)."""
    return _type_is(data, (bytes, bytearray))


def _is_snapshotable(image):
    """Structure gate: True iff the image can be deep-copied without aliasing."""
    if type(image) is not dict:
        return False
    for _k in image:
        if type(_k) is not str:
            return False
    for key in ("entries", "formatted", "capacity", "end"):
        if key not in image:
            return False
    if not _type_is(image["formatted"], (bool, int, str, bytes)):
        return False
    if not _type_is(image["capacity"], (bool, int, str, bytes)):
        return False
    if not _type_is(image["end"], (bool, int, str, bytes)):
        return False
    if type(image["entries"]) is not list:
        return False
    for entry in image["entries"]:
        if type(entry) is not dict:
            return False
        for _k in entry:
            if type(_k) is not str:
                return False
        if "name" not in entry or "data" not in entry:
            return False
        if not _type_is(entry["name"], (bytes, bytearray)):
            return False
        if not _type_is(entry["data"], (bytes, bytearray)):
            return False
    return True


def _snapshot(image):
    """Deep-copy a snapshotable image so the model never aliases caller state."""
    return {
        "entries": [{"name": bytes(e["name"]), "data": bytes(e["data"])} for e in image["entries"]],
        "formatted": image["formatted"],
        "capacity": image["capacity"],
        "end": image["end"],
    }


def _empty_image():
    """Fresh empty-image convention for un-snapshotable inputs."""
    return {"entries": [], "formatted": False, "capacity": 0, "end": 0}


def _clean_errors(image):
    """Return a reason string when PROJECT-INVENTED CLEAN invariants fail."""
    if not isinstance(image, dict):
        return "image must be a dict"
    for key in ("entries", "formatted", "capacity", "end"):
        if key not in image:
            return f"missing key {key}"
    if type(image["formatted"]) is not bool:
        return "formatted must be exact bool"
    if type(image["capacity"]) is not int or image["capacity"] <= 0:
        return "capacity must be a positive int"
    if type(image["end"]) is not int or image["end"] < 0:
        return "end must be a non-negative int"
    if type(image["entries"]) is not list:
        return "entries must be a list"
    seen = set()
    for entry in image["entries"]:
        if type(entry) is not dict or set(entry) != {"name", "data"}:
            return "entry must be {name, data}"
        if type(entry["name"]) not in (bytes, bytearray) or len(entry["name"]) != NAME_LEN:
            # NOTE: snapshot path already stores bytes(); allow both here.
            return "entry name must be 12 bytes"
        # Reject subclassed names that slipped past a looser constructor.
        if type(entry["name"]) not in (bytes, bytearray):
            return "entry name must be exact bytes"
        key = bytes(entry["name"])
        if key in seen:
            return "duplicate entry name"
        seen.add(key)
        if type(entry["data"]) not in (bytes, bytearray):
            return "entry data must be bytes"
    expect = mock_used([{"data": bytes(e["data"])} for e in image["entries"]])
    if image["end"] != expect:
        return f"end {image['end']} != used {expect}"
    if image["end"] > image["capacity"]:
        return "image over capacity"
    return None


def make_image(entries=(), formatted=True, capacity=MOCK_DEFAULT_CAPACITY):
    """Build a synthetic clean image. Trusted-helper only (controlled values)."""
    if type(formatted) is not bool:
        raise ValueError("formatted must be exact bool")
    if type(capacity) is not int or capacity <= 0:
        raise ValueError("capacity must be a positive int")
    lst = []
    for name, data in entries:
        if not _is_valid_name(name):
            raise ValueError("mock entry name must be exact bytes/bytearray of length 12")
        if not _is_valid_data_type(data):
            raise ValueError("mock entry data must be bytes")
        lst.append({"name": bytes(name), "data": bytes(data)})
    names = [e["name"] for e in lst]
    if len(set(names)) != len(names):
        raise ValueError("duplicate mock entry name")
    end = mock_used(lst)
    if end > capacity:
        raise ValueError(f"mock image over capacity: used {end} > {capacity}")
    return {"entries": lst, "formatted": formatted, "capacity": capacity, "end": end}


def mock_read(image, name):
    """HOST_MODEL synthetic READ (PROJECT-INVENTED): (verdict, data-or-None, reason). Never mutates input."""
    if not _is_snapshotable(image):
        return CORRUPTED, None, "unsnapshotable image"
    snap = _snapshot(image)
    problem = _clean_errors(snap)
    if problem is not None:
        return CORRUPTED, snap, problem
    if snap["formatted"] is not True:
        return NOT_FORMATTED, None, "unformatted buram is BLOCKED"
    if not _is_valid_name(name):
        return REFUSED, None, "bad name"
    want = bytes(name)
    for entry in snap["entries"]:
        if bytes(entry["name"]) == want:
            return OK, bytes(entry["data"]), "hit"
    return NOT_FOUND, None, "no such entry"


def mock_write(image, name, data, *, allow_destructive=False):
    """HOST_MODEL synthetic WRITE (PROJECT-INVENTED): (verdict, image-or-snapshot, reason).

    Refusal order: destructive permission -> structure -> audit ->
    unformatted BLOCKED -> name -> data type -> capacity. On failure the
    returned image is a snapshot equal to the input (or the empty-image
    convention when the input is un-snapshotable); the caller's dict is
    never mutated. On success a brand-new image dict is returned.
    """
    if allow_destructive is not True:
        base = _snapshot(image) if _is_snapshotable(image) else _empty_image()
        return REFUSED_UNCONFIRMED, base, "destructive write requires allow_destructive=True"
    if not _is_snapshotable(image):
        return CORRUPTED, _empty_image(), "unsnapshotable image"
    snap = _snapshot(image)
    problem = _clean_errors(snap)
    if problem is not None:
        return CORRUPTED, snap, problem
    if snap["formatted"] is not True:
        return NOT_FORMATTED, snap, "unformatted buram is BLOCKED"
    if not _is_valid_name(name):
        return REFUSED, snap, "bad name"
    if not _is_valid_data_type(data):
        return REFUSED, snap, "bad data type"
    want = bytes(name)
    payload = bytes(data)
    others = [e for e in snap["entries"] if bytes(e["name"]) != want]
    others_used = mock_used(others)
    if others_used + MOCK_ENTRY_OVERHEAD + len(payload) > snap["capacity"]:
        return FULL, snap, "capacity exhausted"
    if any(bytes(e["name"]) == want for e in snap["entries"]):
        new_entries = [
            {"name": bytes(e["name"]), "data": payload if bytes(e["name"]) == want else bytes(e["data"])}
            for e in snap["entries"]
        ]
    else:
        new_entries = [{"name": bytes(e["name"]), "data": bytes(e["data"])} for e in snap["entries"]]
        new_entries.append({"name": want, "data": payload})
    new_image = {
        "entries": new_entries,
        "formatted": True,
        "capacity": snap["capacity"],
        "end": mock_used(new_entries),
    }
    return OK, new_image, "written"


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dev_entry(slot_id):
    ledger = dev.load_ledger(DEV_LEDGER_PATH)
    return next(e for e in ledger["slots"] if e.get("id") == slot_id)


def _good_name(seed=0x41):
    return bytes([(seed + i) & 0xFF for i in range(NAME_LEN)])


class ScopedLedgerPinTest(unittest.TestCase):
    """The 2 scoped rows pin BM_READ/BM_WRITE zero-or-consistent-DEV rows."""

    def test_scoped_names_match_api_slots_inventory(self):
        slots = {s["id"]: s["candidate_name"] for s in _load_json(SLOTS_PATH)["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(slots[slot_id], SCOPED_NAMES[slot_id])

    def test_candidate_entries_follow_buram_hypothesis(self):
        apis = {a["slot"]: a for a in _load_json(CONTRACTS_PATH)["apis"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(apis[slot_id]["candidate_entry"], EXPECTED_ENTRIES[slot_id])
                self.assertEqual(apis[slot_id]["candidate_name"], SCOPED_NAMES[slot_id])

    def test_scoped_entries_match_e000_plus_3slot_shape(self):
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(int(EXPECTED_ENTRIES[slot_id], 16), 0xE000 + 3 * slot_id)
                self.assertRegex(EXPECTED_ENTRIES[slot_id], r"^0xE0[0-9A-F]{2}$")

    def test_dev_rows_are_zero_or_consistent_dev(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        override_slots = set(build_rom.overrides(ROOT))
        self.assertEqual(dev.validate(ledger, slots, override_slots, ROOT), [])
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                _assert_scoped_row_allows_zero_or_dev(self, by_id[slot_id], slot_id, override_slots)

    def test_abi_status_is_unknown_or_project_spec_only(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertIn(by_id[slot_id]["abi_contract"]["status"], ALLOWED_SCOPED_ABI)

    def test_override_filesystem_matches_ledger(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        override_slots = set(build_rom.overrides(ROOT))
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                self.assertEqual(slot_id in override_slots, entry.get("implementation") is not None)
                if slot_id in override_slots:
                    expected = "src/overrides/slot_%02X.s" % slot_id
                    self.assertEqual(entry["implementation"].get("source"), expected)
                    self.assertTrue((ROOT / expected).is_file())


class NoVerifiedPromotionTest(unittest.TestCase):
    """Neither ledger axis carries VERIFIED; forgeries are refused."""

    def test_dev_ledger_raw_text_has_no_verified_row(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        for entry in ledger["slots"]:
            with self.subTest(slot=entry.get("id")):
                self.assertNotEqual(entry.get("abi_contract", {}).get("status"), "VERIFIED")

    def test_dev_summary_counts_zero_verified_and_no_release(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        override_slots = set(build_rom.overrides(ROOT))
        summary = dev.summary(ledger, override_slots)
        self.assertEqual(summary.get("abi_verified"), 0)
        self.assertIs(summary.get("release_eligible"), False)
        self.assertIs(ledger.get("release_eligible"), False)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertNotEqual(by_id[slot_id].get("abi_contract", {}).get("status"), "VERIFIED")
        # Approval counts are derived, never pinned to zero: a legitimate DEV
        # addition may raise them while abi_verified stays 0.
        self.assertEqual(summary.get("dev_callable_approved"),
                         sum(1 for e in ledger["slots"] if e.get("state") == "DEV_CALLABLE"))

    def test_scoped_api_contracts_verification_stays_not_run(self):
        apis = {a["slot"]: a for a in _load_json(CONTRACTS_PATH)["apis"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(
                    apis[slot_id]["verification"],
                    {"status": "NOT_RUN", "executed_callee": False, "evidence": []},
                )
                self.assertEqual(apis[slot_id]["mapping_status"], "HYPOTHESIS")

    def test_scoped_contract_fields_stay_unknown(self):
        apis = {a["slot"]: a for a in _load_json(CONTRACTS_PATH)["apis"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                contract = apis[slot_id]["contract"]
                for field in ("arguments", "returns", "clobbered", "preserved",
                              "stack", "mpr", "ram", "flags", "irq", "errors",
                              "synchronization"):
                    self.assertIn(contract[field]["status"], ("UNKNOWN", "HYPOTHESIS"))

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
        target = next(e for e in forged["slots"] if e["id"] == 26)
        target["abi_contract"] = {"status": "VERIFIED", "note": "forged promotion"}
        problems = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(any("VERIFIED" in p for p in problems), f"must refuse VERIFIED: {problems}")

    def test_forged_reference_verified_claim_is_refused(self):
        forged = {
            "status": "VERIFIED",
            "value": "forged promotion",
            "sources": ["huc:include/hucc/pcengine.inc"],
            "confidence": "SOURCE_SUPPORTED",
        }
        source_kinds = {"huc:include/hucc/pcengine.inc": "CALLER_SOURCE"}
        with self.assertRaisesRegex(ValueError, "VERIFIED is not represented"):
            contracts.adjudicate_claim(forged, source_kinds, field="returns", context="w14-buram-zero")
        gate_ledger, contracts_data = jsr_gate.load(JSR_GATE_PATH, CONTRACTS_PATH)
        forged_gate = copy.deepcopy(gate_ledger)
        forged_gate["slots"]["1"] = dict(forged_gate["slots"]["1"])
        forged_gate["slots"]["1"]["execution"] = "ALLOWED"
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            jsr_gate.validate_ledger(forged_gate, contracts_data)


class DestructiveWriteRefusalTest(unittest.TestCase):
    """$1B WRITE never mutates without explicit allow_destructive=True."""

    def test_write_without_flag_is_refused_and_image_unchanged(self):
        image = make_image()
        before = copy.deepcopy(image)
        verdict, result, _ = mock_write(image, _good_name(), b"hello")
        self.assertEqual(verdict, REFUSED_UNCONFIRMED)
        self.assertEqual(result, before)
        self.assertEqual(image, before)

    def test_write_overwrite_without_flag_is_refused(self):
        name = _good_name()
        image = make_image(entries=[(name, b"old")])
        before = copy.deepcopy(image)
        verdict, result, _ = mock_write(image, name, b"new")
        self.assertEqual(verdict, REFUSED_UNCONFIRMED)
        self.assertEqual(result, before)
        self.assertEqual(image, before)

    def test_non_true_flags_are_refused(self):
        image = make_image()
        for flag in (False, None, 0, 1, "yes", "True", [], {}, b"1"):
            with self.subTest(flag=repr(flag)):
                before = copy.deepcopy(image)
                verdict, result, _ = mock_write(image, _good_name(0x50), b"x", allow_destructive=flag)
                self.assertEqual(verdict, REFUSED_UNCONFIRMED)
                self.assertEqual(result, before)
                self.assertEqual(image, before)

    def test_write_with_flag_succeeds_and_returns_new_image(self):
        image = make_image()
        before = copy.deepcopy(image)
        verdict, result, _ = mock_write(image, _good_name(), b"hello", allow_destructive=True)
        self.assertEqual(verdict, OK)
        self.assertEqual(image, before)
        self.assertIsNot(result, image)
        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(result["end"], MOCK_ENTRY_OVERHEAD + 5)
        # Original image still empty; the write went to the copy only.
        self.assertEqual(image["entries"], [])
        self.assertEqual(image["end"], 0)

    def test_read_never_mutates_and_returns_copy(self):
        name = _good_name()
        payload = b"payload-bytes"
        image = make_image(entries=[(name, payload)])
        before = copy.deepcopy(image)
        verdict, data, _ = mock_read(image, name)
        self.assertEqual(verdict, OK)
        self.assertEqual(data, payload)
        self.assertEqual(image, before)
        # Mutating the returned bytes must not affect the stored entry.
        mutable = bytearray(data)
        mutable[0] ^= 0xFF
        verdict2, data2, _ = mock_read(image, name)
        self.assertEqual((verdict2, data2), (OK, payload))

    def test_failed_write_snapshot_does_not_alias_caller(self):
        image = make_image(entries=[(_good_name(), b"a")])
        verdict, result, _ = mock_write(image, b"short", b"x", allow_destructive=True)
        self.assertEqual(verdict, REFUSED)
        result["entries"].append({"name": b"X" * 12, "data": b"y"})
        self.assertEqual(len(image["entries"]), 1)


class NameBoundaryTest(unittest.TestCase):
    """12-byte exact names only; every other shape is REFUSED."""

    def test_valid_12byte_names_are_accepted(self):
        image = make_image()
        for name in (b"A" * 12, b"\x00" * 12, b"\xff" * 12,
                     _good_name(0x00), _good_name(0x90), bytearray(b"B" * 12)):
            with self.subTest(name=repr(bytes(name))):
                verdict, result, _ = mock_write(image, name, b"d", allow_destructive=True)
                self.assertEqual(verdict, OK)
                verdict_r, data, _ = mock_read(result, name)
                self.assertEqual((verdict_r, data), (OK, b"d"))

    def test_wrong_length_names_are_refused(self):
        image = make_image()
        for length in (0, 1, 11, 13, 16, 32):
            with self.subTest(length=length):
                name = b"N" * length
                self.assertFalse(_is_valid_name(name))
                self.assertEqual(mock_read(image, name)[0], REFUSED)
                self.assertEqual(mock_write(image, name, b"d", allow_destructive=True)[0], REFUSED)

    def test_non_bytes_name_types_are_refused(self):
        image = make_image(entries=[(_good_name(), b"v")])
        for bad in (None, "", "A" * 12, 0, 12, 12.0, True, False,
                    ["A" * 12], ("A" * 12,), {"n": "A" * 12}, memoryview(b"A" * 12)):
            with self.subTest(bad=repr(bad)):
                self.assertFalse(_is_valid_name(bad))
                self.assertEqual(mock_read(image, bad)[0], REFUSED)
                self.assertEqual(mock_write(image, bad, b"d", allow_destructive=True)[0], REFUSED)

    def test_str_with_12_chars_is_still_refused(self):
        image = make_image()
        self.assertEqual(len("A" * 12), 12)
        self.assertEqual(mock_read(image, "A" * 12)[0], REFUSED)
        self.assertEqual(mock_write(image, "A" * 12, b"d", allow_destructive=True)[0], REFUSED)

    def test_bytes_subclass_name_is_refused(self):
        class Sneaky(bytes):
            pass
        image = make_image()
        sneaky = Sneaky(b"S" * 12)
        self.assertIsInstance(sneaky, bytes)
        self.assertFalse(_is_valid_name(sneaky))
        self.assertEqual(mock_read(image, sneaky)[0], REFUSED)
        self.assertEqual(mock_write(image, sneaky, b"d", allow_destructive=True)[0], REFUSED)

    def test_duplicate_name_at_make_image_raises(self):
        name = _good_name()
        with self.assertRaises(ValueError):
            make_image(entries=[(name, b"a"), (name, b"b")])

    def test_make_image_rejects_bad_names(self):
        for bad in (b"short", b"toolongname123", "str-name-12!", None, 123):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(ValueError):
                    make_image(entries=[(bad, b"d")])


class CapacityBoundaryTest(unittest.TestCase):
    """Empty, exact-fill, overflow, and type boundaries for payload bytes."""

    def test_empty_data_write_and_read(self):
        image = make_image()
        verdict, result, _ = mock_write(image, _good_name(), b"", allow_destructive=True)
        self.assertEqual(verdict, OK)
        self.assertEqual(result["end"], MOCK_ENTRY_OVERHEAD)
        self.assertEqual(mock_read(result, _good_name()), (OK, b"", "hit"))

    def test_exact_fill_write_is_ok(self):
        image = make_image(capacity=64)
        payload = b"P" * (64 - MOCK_ENTRY_OVERHEAD)
        verdict, result, _ = mock_write(image, _good_name(), payload, allow_destructive=True)
        self.assertEqual(verdict, OK)
        self.assertEqual(result["end"], 64)

    def test_overflow_by_one_is_full(self):
        image = make_image(capacity=64)
        payload = b"P" * (64 - MOCK_ENTRY_OVERHEAD + 1)
        verdict, result, _ = mock_write(image, _good_name(), payload, allow_destructive=True)
        self.assertEqual(verdict, FULL)
        self.assertEqual(result["entries"], [])

    def test_second_file_over_capacity_is_full(self):
        image = make_image(capacity=64, entries=[(_good_name(0x41), b"A" * 10)])
        used = MOCK_ENTRY_OVERHEAD + 10
        room = 64 - used - MOCK_ENTRY_OVERHEAD
        verdict_ok, mid, _ = mock_write(image, _good_name(0x60), b"B" * room, allow_destructive=True)
        self.assertEqual(verdict_ok, OK)
        self.assertEqual(mid["end"], 64)
        verdict_full, _, _ = mock_write(mid, _good_name(0x70), b"C", allow_destructive=True)
        self.assertEqual(verdict_full, FULL)

    def test_overwrite_growing_past_capacity_is_full(self):
        image = make_image(capacity=64, entries=[(_good_name(), b"a")])
        big = b"Z" * (64 + 1)
        verdict, result, _ = mock_write(image, _good_name(), big, allow_destructive=True)
        self.assertEqual(verdict, FULL)
        # Original entry is intact after the refused overwrite.
        self.assertEqual(mock_read(result, _good_name()), (OK, b"a", "hit"))

    def test_non_bytes_data_is_refused_not_counted(self):
        image = make_image()
        for bad in (None, "data", 0, 123, 4.5, True, ["d"], {"d": 1}):
            with self.subTest(bad=repr(bad)):
                self.assertFalse(_is_valid_data_type(bad))
                verdict, result, _ = mock_write(image, _good_name(), bad, allow_destructive=True)
                self.assertEqual(verdict, REFUSED)
                self.assertEqual(result["entries"], [])

    def test_make_image_capacity_guards(self):
        with self.assertRaises(ValueError):
            make_image(capacity=0)
        with self.assertRaises(ValueError):
            make_image(capacity=-2048)
        with self.assertRaises(ValueError):
            make_image(capacity="2048")
        with self.assertRaises(ValueError):
            make_image(capacity=32, entries=[(_good_name(), b"way-too-long-payload-for-tiny-cap")])


class UnformattedBlockedTest(unittest.TestCase):
    """Unformatted images are BLOCKED for both READ and WRITE."""

    def test_read_on_unformatted_is_blocked(self):
        image = make_image(formatted=False)
        before = copy.deepcopy(image)
        verdict, data, _ = mock_read(image, _good_name())
        self.assertEqual(verdict, NOT_FORMATTED)
        self.assertIsNone(data)
        self.assertEqual(image, before)

    def test_write_on_unformatted_is_blocked_even_with_flag(self):
        image = make_image(formatted=False)
        before = copy.deepcopy(image)
        verdict, result, _ = mock_write(image, _good_name(), b"d", allow_destructive=True)
        self.assertEqual(verdict, NOT_FORMATTED)
        self.assertEqual(result, before)
        self.assertEqual(image, before)

    def test_truthy_non_bool_formatted_is_still_blocked(self):
        base = make_image()
        for truthy in (1, "true", b"1", [True], 2):
            with self.subTest(truthy=repr(truthy)):
                forged = copy.deepcopy(base)
                forged["formatted"] = truthy
                self.assertEqual(mock_read(forged, _good_name())[0], CORRUPTED)
                verdict, _, _ = mock_write(forged, _good_name(), b"d", allow_destructive=True)
                self.assertEqual(verdict, CORRUPTED)

    def test_empty_convention_image_is_not_formatted(self):
        image = _empty_image()
        self.assertEqual(mock_read(image, _good_name())[0], CORRUPTED)
        verdict, result, _ = mock_write(image, _good_name(), b"d", allow_destructive=True)
        self.assertEqual(verdict, CORRUPTED)
        self.assertEqual(result, _empty_image())


class ScopedDevAdditionConsistencyTest(unittest.TestCase):
    """$1A DEV-addition mutants: consistent addition accepted, the rest refused.

    Consistent means ledger presence matches override presence with an existing
    ``src/overrides/slot_1A.s`` source, a license, existing evidence files,
    and owner approval; abi stays PROJECT_SPEC_ONLY (never VERIFIED). The
    HOST_MODEL gates are never weakened by ledger state: destructive writes
    still need allow_destructive=True exactly.
    """

    def _slots(self):
        return build_rom.load_slots(SLOTS_PATH)

    def _real_overrides(self):
        return set(build_rom.overrides(ROOT))

    def _consistent_dev_mutant(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        target = next(e for e in ledger["slots"] if e["id"] == 26)
        target["state"] = "DEV_CALLABLE"
        target["abi_contract"] = {"status": "PROJECT_SPEC_ONLY",
                                  "note": "DEV-only project spec; reference contract not verified"}
        target["implementation"] = {"source": "src/overrides/slot_1A.s",
                                    "license": "MIT (repository LICENSE)"}
        target["host_evidence"] = ["tests/host/test_paddlefish_buram_zero.py"]
        target["real_core_evidence"] = ["tests/host/test_paddlefish_buram_zero.py"]
        target["approval"] = {"approved_by": "owner", "review_ref": "issue-324"}
        return ledger

    def _validate_with_dev_file(self, ledger, override_slots):
        real_is_file = Path.is_file

        def _fake_is_file(self):
            if self.name == "slot_1A.s" and "overrides" in str(self):
                return True
            return real_is_file(self)

        with unittest.mock.patch.object(Path, "is_file", _fake_is_file):
            return dev.validate(ledger, self._slots(), override_slots, ROOT)

    def test_consistent_dev_addition_is_accepted(self):
        ledger = self._consistent_dev_mutant()
        problems = self._validate_with_dev_file(ledger, self._real_overrides() | {26})
        self.assertEqual(problems, [])

    def test_confused_override_without_ledger_is_rejected(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        problems = self._validate_with_dev_file(ledger, self._real_overrides() | {26})
        self.assertTrue(any("lacks an implementation" in p for p in problems), problems)

    def test_confused_ledger_without_override_is_rejected(self):
        ledger = self._consistent_dev_mutant()
        problems = self._validate_with_dev_file(ledger, self._real_overrides())
        self.assertTrue(any("claims an implementation" in p for p in problems), problems)

    def test_unapproved_dev_callable_is_rejected(self):
        ledger = self._consistent_dev_mutant()
        target = next(e for e in ledger["slots"] if e["id"] == 26)
        target["approval"] = {"approved_by": None, "review_ref": None}
        problems = self._validate_with_dev_file(ledger, self._real_overrides() | {26})
        self.assertTrue(any("approved_by" in p for p in problems), problems)

    def test_dev_callable_without_evidence_is_rejected(self):
        ledger = self._consistent_dev_mutant()
        target = next(e for e in ledger["slots"] if e["id"] == 26)
        target["host_evidence"] = []
        target["real_core_evidence"] = []
        problems = self._validate_with_dev_file(ledger, self._real_overrides() | {26})
        self.assertTrue(any("needs host_evidence" in p or "needs real_core_evidence" in p
                            for p in problems), problems)

    def test_forged_verified_with_evidence_is_rejected(self):
        ledger = self._consistent_dev_mutant()
        target = next(e for e in ledger["slots"] if e["id"] == 26)
        target["abi_contract"] = {"status": "VERIFIED", "note": "forged promotion"}
        problems = self._validate_with_dev_file(ledger, self._real_overrides() | {26})
        self.assertTrue(any("VERIFIED" in p for p in problems), problems)

    def test_ledger_dev_state_never_weakens_host_model_gates(self):
        image = make_image(entries=[(_good_name(), b"kept")])
        before = copy.deepcopy(image)
        verdict, result, _ = mock_write(image, _good_name(), b"overwrite")
        self.assertEqual(verdict, REFUSED_UNCONFIRMED)
        self.assertEqual(result, before)
        self.assertEqual(image, before)


class ZeroTestHygieneTest(unittest.TestCase):
    """The zero-test itself stays host-only: no ROM/emulator/build/merge."""

    def test_model_source_has_no_rom_emulator_or_io_tokens(self):
        # Check the code body after the module docstring so the disclaimer
        # itself does not trip the scan. Token literals are assembled to
        # keep this self-scan from matching its own source lines.
        text = Path(__file__).read_text(encoding="utf-8")
        parts = text.split('"""')
        body = '"""'.join(parts[2:]) if len(parts) > 2 else text
        lowered = body.lower()
        for token in ("./" + "rom/", "gear" + "grafx",
                      "subpro" + "cess", "os." + "system"):
            with self.subTest(token=token):
                self.assertNotIn(token, lowered)
        # No forbidden executable imports in the test module itself.
        import_lines = [ln.strip() for ln in body.splitlines()
                        if ln.strip().startswith(("import ", "from "))]
        for line in import_lines:
            with self.subTest(line=line):
                self.assertNotIn("subpro" + "cess", line)
                self.assertNotIn("gear" + "grafx", line)
                self.assertNotRegex(line, r"^import o" + "s\b")

    def test_ledger_pins_cover_both_slots_without_promotion(self):
        override_slots = set(build_rom.overrides(ROOT))
        for slot_id in SCOPED_IDS:
            entry = _dev_entry(slot_id)
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(entry["candidate_name"], SCOPED_NAMES[slot_id])
                self.assertIn(entry.get("state"), ALLOWED_SCOPED_STATES)
                self.assertIn(entry.get("abi_contract", {}).get("status"), ALLOWED_SCOPED_ABI)
                self.assertEqual(entry.get("implementation") is not None, slot_id in override_slots)


if __name__ == "__main__":
    unittest.main()
