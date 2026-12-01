"""Wave3 W13: Host-only guard for AD slots $12-$17 (Refs #28 #29 #30 #31 #32 #33).

Scope is HOST_MODEL only. This test reads the committed ledgers
(``spec/api_contracts.json``, ``spec/api_slots.json``,
``spec/dev_implementations.json``, ``spec/hardware_observations.json``,
``spec/abi1_reference_review.json``) as plain JSON text.

It separates permanent safety invariants from current-state observations:

* PERMANENT INVARIANTS (fail closed, never relaxed): no ``VERIFIED`` or
  ``OBSERVED`` contract status for these slots, ``verification.status =
  NOT_RUN`` with ``executed_callee = False`` and ``evidence = []`` (no
  unauthorized reference-JSR execution), every ledger keeps
  ``release_eligible=false``, and no unapproved ``DEV_CALLABLE`` row.
* CURRENT STATE (may evolve through the normal ledger path): contract text
  may move ``UNKNOWN`` -> ``HYPOTHESIS`` (or ``BLOCKED``) exactly when the
  existing validator accepts it (``tools/contracts.py::validate_contracts``
  with ``adjudicate_claim``: ``HYPOTHESIS`` needs a non-``UNKNOWN`` value,
  ``SOURCE_SUPPORTED`` confidence and non-empty known sources; ``BLOCKED``
  keeps value ``UNKNOWN``; ``VERIFIED`` is not a represented status and
  ``OBSERVED`` stays refused fail-closed). Limited DEV rows may appear when
  ledger state, ``src/overrides/`` presence and owner approval agree.

Fields that remain ``UNKNOWN`` stay ``UNKNOWN``-consistent (value
``UNKNOWN``, confidence ``UNKNOWN``, sources ``[]``).

It never opens ``./rom/``. No ./rom/ content is read, no emulator, core,
BIOS, build, or reference callee is executed. A PASS here is NOT evidence
of System Card BIOS behaviour and NOT a compatibility claim. Host-only
notes below are documentation, not a compatible BIOS claim.

Parent scope only; this guard does not complete any BIOS API behaviour
or game compatibility. No close keywords.
"""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))

from contracts import adjudicate_claim  # noqa: E402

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

# Statuses the committed validator accepts for unexecuted-callee contract
# fields (tools/contracts.py CLAIM_STATUSES minus OBSERVED, which stays
# refused fail-closed while no executing principal is authenticated, and
# minus VERIFIED, which the schema cannot represent at all).
ALLOWED_CONTRACT_STATUSES = frozenset({"UNKNOWN", "HYPOTHESIS", "BLOCKED"})
FORBIDDEN_STATUS_TOKENS = ("VERIFIED", "OBSERVED", "DEV_CALLABLE", "PASS")
FORBIDDEN_VALUE_TOKENS = ("VERIFIED", "OBSERVED", "DEV_CALLABLE", "PASS")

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


def _ledger_source_kinds():
    data = _load_json(API_CONTRACTS_FILE)
    return {key: source["kind"] for key, source in data.get("sources", {}).items()}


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


class AdZeroContractInvariantTests(unittest.TestCase):
    """Permanent safety shape + validator-consistency for AD contract fields.

    These tests do NOT pin every field to UNKNOWN: a sourced HYPOTHESIS (or
    reasoned BLOCKED) update that the committed validator accepts must pass
    here. They pin what must never happen: promotion outside the validator
    vocabulary, UNKNOWN rows carrying values/sources, HYPOTHESIS rows
    without committed sources, and any executed-callee claim.
    """

    def test_all_eleven_fields_present_per_slot(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot].get("contract", {})
                self.assertEqual(sorted(contract), sorted(CONTRACT_FIELDS))

    def test_status_vocabulary_allows_validator_transitions(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    self.assertIn(
                        contract[field].get("status"), ALLOWED_CONTRACT_STATUSES,
                        f"slot {slot} contract.{field}.status must stay in "
                        f"{sorted(ALLOWED_CONTRACT_STATUSES)}",
                    )

    def test_unknown_fields_stay_unknown_consistent(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    claim = contract[field]
                    if claim.get("status") != "UNKNOWN":
                        continue
                    self.assertEqual(claim.get("value"), "UNKNOWN")
                    self.assertEqual(claim.get("confidence"), "UNKNOWN")
                    self.assertEqual(claim.get("sources"), [])

    def test_hypothesis_fields_are_sourced_and_unexecuted(self):
        by_slot = _contracts_by_slot()
        source_kinds = _ledger_source_kinds()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    claim = contract[field]
                    if claim.get("status") != "HYPOTHESIS":
                        continue
                    # Validator rule: HYPOTHESIS carries a real sourced text claim.
                    self.assertNotEqual(claim.get("value"), "UNKNOWN")
                    self.assertEqual(claim.get("confidence"), "SOURCE_SUPPORTED")
                    sources = claim.get("sources")
                    self.assertTrue(sources, f"slot {slot} {field}: HYPOTHESIS needs sources")
                    self.assertEqual(len(sources), len(set(sources)))
                    for source in sources:
                        self.assertIn(source, source_kinds)
                    # No HYPOTHESIS row may ride on an executed callee: verification
                    # stays NOT_RUN for every slot.
                    self.assertFalse(by_slot[slot]["verification"].get("executed_callee"))

    def test_blocked_fields_keep_value_unknown(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    claim = contract[field]
                    if claim.get("status") != "BLOCKED":
                        continue
                    self.assertEqual(claim.get("value"), "UNKNOWN")
                    self.assertEqual(claim.get("confidence"), "UNKNOWN")

    def test_no_forbidden_promotion_tokens_in_contract(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    claim = contract[field]
                    self.assertNotIn(claim.get("status"), FORBIDDEN_STATUS_TOKENS)
                    if claim.get("status") != "BLOCKED":
                        self.assertNotIn(claim.get("value"), FORBIDDEN_VALUE_TOKENS)

    def test_contract_field_count_is_eleven(self):
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                self.assertEqual(len(by_slot[slot]["contract"]), 11)


class AdZeroValidatorSimulationTests(unittest.TestCase):
    """In-memory RED/GREEN check of the validator transitions this guard allows.

    Synthetic claim dicts only; nothing is written to any ledger. A sourced
    HYPOTHESIS update must be accepted (validator-compliant research stays
    possible) while a forged VERIFIED claim and an unsourced HYPOTHESIS claim
    must be refused.
    """

    SOURCE_KINDS = {"huc:include/hucc/pcengine.inc": "CALLER_SOURCE"}

    def test_sourced_hypothesis_update_is_accepted(self):
        claim = {
            "status": "HYPOTHESIS",
            "value": "Caller-side HuCC SDK note only (not callee behavior; no callee execution)",
            "sources": ["huc:include/hucc/pcengine.inc"],
            "confidence": "SOURCE_SUPPORTED",
        }
        self.assertIsNone(
            adjudicate_claim(claim, self.SOURCE_KINDS, field="arguments", context="AD simulation")
        )

    def test_forged_verified_claim_is_rejected(self):
        claim = {
            "status": "VERIFIED",
            "value": "forged promotion without an executed reference callee",
            "sources": ["huc:include/hucc/pcengine.inc"],
            "confidence": "SOURCE_SUPPORTED",
        }
        with self.assertRaisesRegex(ValueError, "VERIFIED is not represented"):
            adjudicate_claim(claim, self.SOURCE_KINDS, field="returns", context="AD simulation")

    def test_unsourced_hypothesis_claim_is_rejected(self):
        claim = {
            "status": "HYPOTHESIS",
            "value": "unsourced text must not promote a contract field",
            "sources": [],
            "confidence": "SOURCE_SUPPORTED",
        }
        with self.assertRaisesRegex(ValueError, "invalid HYPOTHESIS claim"):
            adjudicate_claim(claim, self.SOURCE_KINDS, field="returns", context="AD simulation")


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

    def test_dev_state_vocabulary(self):
        dev = _dev_by_id()
        for slot, expect in AD_ZERO.items():
            with self.subTest(slot=slot):
                row = dev[slot]
                self.assertEqual(row.get("candidate_name"), expect["name"])
                self.assertIn(row.get("state"), {"NOT_READY", "DEV_CALLABLE", "BLOCKED"})

    def test_dev_callable_requires_ledger_override_and_approval(self):
        dev = _dev_by_id()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                row = dev[slot]
                state = row.get("state")
                implementation = row.get("implementation")
                expected_source = f"src/overrides/slot_{slot:02X}.s"
                if state == "NOT_READY":
                    # NOT_READY is independent of implementation presence
                    # (mirrors tools/dev_implementations.py: only BLOCKED
                    # forbids an implementation; NOT_READY may carry an
                    # unapproved implementation). NOT_READY is never
                    # DEV_CALLABLE and never PASS; approval and evidence are
                    # neither required nor promoting here. When an
                    # implementation is present, override/source/license must
                    # agree.
                    self.assertNotEqual(state, "DEV_CALLABLE")
                    if implementation is None:
                        self.assertIsNone(implementation)
                        self.assertFalse(
                            (ROOT / expected_source).is_file(),
                            f"override {expected_source} present without ledger implementation",
                        )
                    else:
                        self.assertIsInstance(implementation, dict)
                        self.assertEqual(implementation.get("source"), expected_source)
                        self.assertTrue((ROOT / expected_source).is_file())
                        self.assertTrue(
                            isinstance(implementation.get("license"), str)
                            and implementation["license"].strip()
                        )
                elif state == "BLOCKED":
                    self.assertIsNone(implementation)
                    self.assertTrue(isinstance(row.get("reason"), str) and row["reason"])
                elif state == "DEV_CALLABLE":
                    # Limited DEV addition is allowed only when ledger state,
                    # override file and owner approval all agree (mirrors
                    # tools/dev_implementations.py; unapproved DEV_CALLABLE
                    # is refused).
                    self.assertIsInstance(implementation, dict)
                    self.assertEqual(implementation.get("source"), expected_source)
                    self.assertTrue((ROOT / expected_source).is_file())
                    self.assertTrue(
                        isinstance(implementation.get("license"), str)
                        and implementation["license"].strip()
                    )
                    for kind in ("host_evidence", "real_core_evidence"):
                        paths = row.get(kind)
                        self.assertTrue(paths, f"{kind} required for DEV_CALLABLE")
                        for path in paths:
                            target = (ROOT / path).resolve()
                            self.assertTrue(
                                target.is_relative_to(ROOT.resolve()) and target.is_file(),
                                f"missing {kind} file: {path}",
                            )
                    approval = row.get("approval", {})
                    self.assertTrue(
                        isinstance(approval.get("approved_by"), str) and approval["approved_by"].strip()
                    )
                    self.assertTrue(
                        isinstance(approval.get("review_ref"), str) and approval["review_ref"].strip()
                    )

    def test_dev_abi_contract_never_verified(self):
        dev = _dev_by_id()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                abi = dev[slot].get("abi_contract", {})
                self.assertIn(abi.get("status"), {"UNKNOWN", "PROJECT_SPEC_ONLY"})
                self.assertNotEqual(abi.get("status"), "VERIFIED")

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
        # An empty read contributes no contract value: every field that has
        # not been promoted by a validator-accepted update keeps UNKNOWN.
        by_slot = _contracts_by_slot()
        for slot in AD_ZERO:
            with self.subTest(slot=slot):
                contract = by_slot[slot]["contract"]
                for field in CONTRACT_FIELDS:
                    claim = contract[field]
                    if claim.get("status") in ("UNKNOWN", "BLOCKED"):
                        self.assertEqual(claim.get("value"), "UNKNOWN")

    def test_negative_values_never_promote_contract(self):
        self.assertFalse(_is_valid_ad_address(-1))
        self.assertFalse(_is_valid_ad_size(-1))
        # Anti-promotion for out-of-domain inputs is enforced by the
        # contract invariant tests above; this stays a pure host-model
        # domain check so negative inputs can never become contract text.


if __name__ == "__main__":
    unittest.main()
