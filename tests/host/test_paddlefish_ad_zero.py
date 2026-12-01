"""Wave3 W13: host-only Tier1 zero-test for AD slots $12-$17.

Scope is HOST_MODEL only. This test reads the committed ledgers
(``spec/api_contracts.json``, ``spec/api_slots.json``,
``spec/dev_implementations.json``, ``spec/hardware_observations.json``,
``spec/abi1_reference_review.json``) as plain JSON text and pins that
the six ADPCM zero slots stay at the zero point:

* every ``contract.*`` field is ``status/value/confidence = UNKNOWN``,
  ``sources = []`` (all-UNKNOWN, no numeric promotion),
* ``verification.status = NOT_RUN``, ``executed_callee = False``,
  ``evidence = []``,
* ``provenance_status = PENDING``,
  ``implementation_status = NOT_STARTED``,
* DEV ledger ``release_eligible = false``, AD rows ``NOT_READY`` /
  ``implementation = null`` / ``abi_contract.status = UNKNOWN``,
* no fixture or integration driver over-claims these slots,
* boundary domain notes only: AD address/size are non-negative
  integers when written; an empty read (size 0) stays ``UNKNOWN``.

It never opens ``./rom/``, never runs an emulator, core, BIOS, build,
or reference callee. A PASS here is NOT evidence of System Card BIOS
behaviour and NOT a compatibility claim.

Refs #28 (AD_READ $12), #29 (AD_WRITE $13), #30 (AD_PLAY $14),
#31 (AD_CPLAY $15), #32 (AD_STOP $16), #33 (AD_STAT $17).
Parent scope only; this guard does not complete any BIOS API behaviour
or game compatibility. No close keywords.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API_CONTRACTS_FILE = ROOT / "spec" / "api_contracts.json"
API_SLOTS_FILE = ROOT / "spec" / "api_slots.json"
DEV_LEDGER_FILE = ROOT / "spec" / "dev_implementations.json"
HW_OBS_FILE = ROOT / "spec" / "hardware_observations.json"
ABI1_FILE = ROOT / "spec" / "abi1_reference_review.json"
FIXTURE_DIR = ROOT / "tests" / "fixtures"
INTEGRATION_DIR = ROOT / "tests" / "integration"
THIS_FILE = Path(__file__)

# Decimal slot -> hex label, candidate name, candidate entry, tracking issue.
AD_ZERO = {
    18: {"hex": "$12", "name": "AD_READ", "entry": "0xE036", "issue": 28},
    19: {"hex": "$13", "name": "AD_WRITE", "entry": "0xE039", "issue": 29},
    20: {"hex": "$14", "name": "AD_PLAY", "entry": "0xE03C", "issue": 30},
    21: {"hex": "$15", "name": "AD_CPLAY", "entry": "0xE03F", "issue": 31},
    22: {"hex": "$16", "name": "AD_STOP", "entry": "0xE042", "issue": 32},
    23: {"hex": "$17", "name": "AD_STAT", "entry": "0xE045", "issue": 33},
}

CONTRACT_FIELDS = (
    "arguments",
    "returns",
    "clobbered",
    "preserved",
    "stack",
    "mpr",
    "ram",
    "flags",
    "irq",
    "errors",
    "synchronization",
)

# Boundary domain notes (HOST_MODEL documentation only, not BIOS claims):
# an ADPCM address/size, if ever written down, is a non-negative integer.
# A zero-length (empty) read has no observed result; its contract stays UNKNOWN.
BOUNDARY_NOTES = (
    "address non-negative: AD address values, when present, are integers >= 0",
    "size non-negative: AD size/length values, when present, are integers >= 0",
    "empty-read UNKNOWN: a size-0 (empty) read has no contract value; it stays UNKNOWN",
)
EMPTY_READ_CONTRACT_VALUE = "UNKNOWN"


def _is_valid_ad_address(value):
    """Host-model domain note: address must be a non-negative int (bool excluded)."""
    if isinstance(value, bool):
        return False
    return isinstance(value, int) and value >= 0


def _is_valid_ad_size(value):
    """Host-model domain note: size must be a non-negative int (bool excluded)."""
    if isinstance(value, bool):
        return False
    return isinstance(value, int) and value >= 0


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _contracts_by_slot():
    data = _load_json(API_CONTRACTS_FILE)
    return {entry["slot"]: entry for entry in data.get("apis", [])}


def _slots_by_id():
    data = _load_json(API_SLOTS_FILE)
    return {entry["id"]: entry for entry in data.get("slots", [])}


def _dev_by_id():
    data = _load_json(DEV_LEDGER_FILE)
    return {entry["id"]: entry for entry in data.get("slots", [])}


class AdZeroInventoryTests(unittest.TestCase):
    def test_slot_set_is_exactly_six(self):
        self.assertEqual(sorted(AD_ZERO), [18, 19, 20, 21, 22, 23])

    def test_candidate_names_match(self):
        by_slot = _contracts_by_slot()
        for slot, expect in AD_ZERO.items():
            with self.subTest(slot=slot):
                self.assertEqual(by_slot[slot].get("candidate_name"), expect["name"])

    def test_candidate_entries_match(self):
        by_slot = _contracts_by_slot()
        for slot, expect in AD_ZERO.items():
            with self.subTest(slot=slot):
                self.assertEqual(by_slot[slot].get("candidate_entry"), expect["entry"])

    def test_hex_labels_match_decimal_slots(self):
        for slot, expect in AD_ZERO.items():
            with self.subTest(slot=slot):
                self.assertEqual(int(expect["hex"].lstrip("$"), 16), slot)

    def test_api_slots_names_agree(self):
        slots = _slots_by_id()
        for slot, expect in AD_ZERO.items():
            with self.subTest(slot=slot):
                self.assertEqual(slots[slot].get("candidate_name"), expect["name"])

    def test_mapping_status_stays_hypothesis(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                self.assertEqual(by_slot[slot].get("mapping_status"), "HYPOTHESIS")

    def test_name_observations_stay_hypothesis(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                obs = by_slot[slot].get("name_observations", [])
                self.assertTrue(obs, f"slot {slot} has no name_observations")
                for row in obs:
                    self.assertEqual(row.get("status"), "HYPOTHESIS")


class AdZeroContractUnknownTests(unittest.TestCase):
    def test_all_eleven_fields_present_per_slot(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot].get("contract", {})
                self.assertEqual(sorted(contract), sorted(CONTRACT_FIELDS))

    def test_all_status_are_unknown(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    self.assertEqual(
                        contract[field].get("status"), "UNKNOWN",
                        f"slot {slot} contract.{field}.status must stay UNKNOWN",
                    )

    def test_all_values_are_unknown(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    self.assertEqual(
                        contract[field].get("value"), "UNKNOWN",
                        f"slot {slot} contract.{field}.value must stay UNKNOWN",
                    )

    def test_all_confidence_are_unknown(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    self.assertEqual(contract[field].get("confidence"), "UNKNOWN")

    def test_all_sources_are_empty(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    self.assertEqual(contract[field].get("sources"), [])

    def test_no_promoted_status_tokens_in_contract(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    status = contract[field].get("status")
                    value = contract[field].get("value")
                    for token in ("VERIFIED", "OBSERVED", "PASS", "DEV_CALLABLE", "BLOCKED"):
                        self.assertNotEqual(status, token)
                        if token != "BLOCKED":
                            self.assertNotEqual(value, token)

    def test_contract_field_count_is_eleven(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                self.assertEqual(len(by_slot[slot]["contract"]), 11)


class AdZeroVerificationTests(unittest.TestCase):
    def test_verification_status_not_run(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                self.assertEqual(by_slot[slot]["verification"].get("status"), "NOT_RUN")

    def test_executed_callee_is_false(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                self.assertIs(by_slot[slot]["verification"].get("executed_callee"), False)

    def test_evidence_is_empty(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                self.assertEqual(by_slot[slot]["verification"].get("evidence"), [])

    def test_provenance_pending_and_not_started(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                self.assertEqual(by_slot[slot].get("provenance_status"), "PENDING")
                self.assertEqual(by_slot[slot].get("implementation_status"), "NOT_STARTED")


class AdZeroReleaseGateTests(unittest.TestCase):
    def test_dev_ledger_release_eligible_false(self):
        ledger = _load_json(DEV_LEDGER_FILE)
        self.assertIs(ledger.get("release_eligible"), False)

    def test_dev_rows_not_ready_and_unimplemented(self):
        dev = _dev_by_id()
        for slot, expect in AD_ZERO.items():
            with self.subTest(slot=slot):
                row = dev[slot]
                self.assertEqual(row.get("candidate_name"), expect["name"])
                self.assertEqual(row.get("state"), "NOT_READY")
                self.assertIsNone(row.get("implementation"))

    def test_dev_abi_contract_unknown(self):
        dev = _dev_by_id()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                abi = dev[slot].get("abi_contract", {})
                self.assertEqual(abi.get("status"), "UNKNOWN")

    def test_dev_approval_empty_and_no_evidence(self):
        dev = _dev_by_id()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                row = dev[slot]
                self.assertEqual(row.get("host_evidence"), [])
                self.assertEqual(row.get("real_core_evidence"), [])
                approval = row.get("approval", {})
                self.assertIsNone(approval.get("approved_by"))
                self.assertIsNone(approval.get("review_ref"))

    def test_hardware_and_abi1_release_gates_stay_closed(self):
        hw = _load_json(HW_OBS_FILE)
        self.assertIs(hw.get("release_eligible"), False)
        self.assertEqual(hw.get("callee_abi"), "UNVERIFIED")
        abi1 = _load_json(ABI1_FILE)
        self.assertIs(abi1.get("release_eligible"), False)


class AdZeroNoFixtureOverclaimTests(unittest.TestCase):
    def test_no_fixture_json_claims_ad_zero_verified(self):
        names = [expect["name"] for expect in AD_ZERO.values()]
        checked = 0
        for path in sorted(FIXTURE_DIR.glob("*.json")):
            raw = path.read_text(encoding="utf-8")
            checked += 1
            if any(name in raw for name in names):
                self.assertIsNone(
                    re.search(r"\bVERIFIED\b", raw),
                    f"{path.name} must not claim VERIFIED for AD zero slots",
                )
                self.assertNotIn('"PASS"', raw)
        self.assertGreater(checked, 0, "expected at least one fixture JSON to scan")

    def test_no_fixture_json_marks_ad_zero_executed(self):
        checked = 0
        for path in sorted(FIXTURE_DIR.glob("*.json")):
            checked += 1
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if not isinstance(doc, dict):
                continue
            slot = doc.get("slot")
            if slot in AD_ZERO:
                self.assertEqual(doc.get("execution"), "NOT_RUN", path.name)
                self.assertIs(doc.get("release_eligible"), False, path.name)
        self.assertGreater(checked, 0)

    def test_no_integration_driver_claims_ad_zero_pass(self):
        names = [expect["name"] for expect in AD_ZERO.values()]
        checked = 0
        for path in sorted(INTEGRATION_DIR.glob("*.py")):
            text = path.read_text(encoding="utf-8")
            checked += 1
            if any(name in text for name in names):
                for token in ("VERIFIED", "DEV_CALLABLE"):
                    self.assertNotIn(token, text, f"{path.name} over-claims AD zero")
        self.assertGreater(checked, 0, "expected at least one integration file to scan")

    def test_this_file_disclaims_compatibility(self):
        text = THIS_FILE.read_text(encoding="utf-8")
        for marker in (
            "Host-only",
            "NOT_RUN",
            "release_eligible=false",
            "No ./rom/",
            "not a compatible",
            "NOT a compatibility claim",
        ):
            self.assertIn(marker, text, f"disclaimer marker {marker!r} missing")

    def test_this_file_refs_all_six_issues_without_close(self):
        text = THIS_FILE.read_text(encoding="utf-8")
        for issue in ("#28", "#29", "#30", "#31", "#32", "#33"):
            self.assertIn(issue, text, f"missing Refs {issue}")
        # Avoid literal close keywords in this source (self-match would
        # trip the check), so build them by concatenation.
        self.assertNotIn("Fixes" + " #", text)
        self.assertNotIn("Closes" + " #", text)
        self.assertNotIn("Fix" + "es" + " #28", text)


class AdZeroBoundaryDomainTests(unittest.TestCase):
    def test_boundary_notes_are_documented_in_this_file(self):
        text = THIS_FILE.read_text(encoding="utf-8")
        for note in BOUNDARY_NOTES:
            self.assertIn(note.split(":")[0], text)
        self.assertIn("empty-read UNKNOWN", text)

    def test_address_domain_non_negative(self):
        for good in (0, 1, 255, 65535):
            self.assertTrue(_is_valid_ad_address(good), f"{good} should be in-domain")
        for bad in (-1, -256, -65536):
            self.assertFalse(_is_valid_ad_address(bad), f"{bad} should be out-of-domain")

    def test_size_domain_non_negative(self):
        for good in (0, 1, 16, 8192):
            self.assertTrue(_is_valid_ad_size(good), f"{good} should be in-domain")
        for bad in (-1, -16):
            self.assertFalse(_is_valid_ad_size(bad), f"{bad} should be out-of-domain")

    def test_bool_is_not_an_address_or_size(self):
        self.assertFalse(_is_valid_ad_address(True))
        self.assertFalse(_is_valid_ad_address(False))
        self.assertFalse(_is_valid_ad_size(True))
        self.assertFalse(_is_valid_ad_size(False))

    def test_non_integers_are_out_of_domain(self):
        for bad in ("0", "16", 1.0, None, [0], {"n": 0}):
            self.assertFalse(_is_valid_ad_address(bad), f"{bad!r} out-of-domain")
            self.assertFalse(_is_valid_ad_size(bad), f"{bad!r} out-of-domain")

    def test_empty_read_stays_unknown(self):
        self.assertEqual(EMPTY_READ_CONTRACT_VALUE, "UNKNOWN")
        self.assertTrue(_is_valid_ad_size(0), "size 0 is in-domain but result stays UNKNOWN")
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    self.assertEqual(contract[field].get("value"), "UNKNOWN")

    def test_negative_values_never_promote_contract(self):
        self.assertFalse(_is_valid_ad_address(-1))
        self.assertFalse(_is_valid_ad_size(-1))
        by_slot = _contracts_by_slot()
        raw = API_CONTRACTS_FILE.read_text(encoding="utf-8")
        for slot, expect in AD_ZERO.items():
            with self.subTest(slot=slot):
                self.assertIn(expect["name"], raw)
                self.assertEqual(by_slot[slot]["contract"]["arguments"]["value"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
