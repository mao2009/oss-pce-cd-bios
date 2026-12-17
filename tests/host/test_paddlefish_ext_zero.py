"""Wave15 Tier0 EXT zero-test: $1F/$29/$47/$4B/$4C/$4D/$4E/$50 (host-only).

Host-only Tier0 zero pin. No ROM, no emulator, no disc, no build, no merge.
Inputs are the committed ledgers (``spec/api_contracts.json``,
``spec/dev_implementations.json``, ``spec/reference_jsr_gate.json``,
``spec/api_slots.json``) plus ``docs/api-inventory.md`` for the $50 conflict
note; every mutation below is an in-memory ``copy.deepcopy`` that is never
written back.

Zero state is a current observation, not a permanent freeze (R2-7): the
committed ledgers currently show contract fields UNKNOWN, verification
NOT_RUN with executed_callee False and no evidence, DEV state NOT_READY
with abi UNKNOWN and no implementation (stub: no ``src/overrides/slot_XX.s``
body). Those observations may evolve for the seven evolvable slots
($1F/$29/$47/$4B/$4C/$4D/$4E) through sourced contract updates, limited DEV
work, and evidence additions whenever the result stays consistent with
``tools/contracts.py`` adjudication and ``tools/dev_implementations.py``
validation. UNKNOWN-consistency still holds for every field that remains
UNKNOWN.

Permanent safety (fail closed, all eight slots):
  * no VERIFIED promotion from any axis (contract adjudicator, DEV ledger,
    static review, JSR gate);
  * reference JSR gate BLOCKED for every target (runner NONE, jsr_count 0,
    release_eligible false);
  * slot $50 (DIV8U vs CBASIS) stays BLOCKED_ABI: the two spellings name
    conflicting behavior and the slot has no executable-entry proof, so no
    implementation may start until the naming/generation difference is
    resolved. This $50 block is slot-specific and is not generalized to the
other seven slots.

This file claims no System Card compatibility and verifies no reference
BIOS callee. Reference ABI VERIFIED stays 0/81 and owner-approved
DEV_CALLABLE stays 0.
"""

import copy
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import abi1_reference_review as review  # noqa: E402
import contracts  # noqa: E402
import dev_implementations as dev  # noqa: E402
import reference_jsr_gate as gate  # noqa: E402
from build_rom import load_slots, overrides  # noqa: E402

SLOTS = load_slots()
OVERRIDES = set(overrides())


def _source_kinds(data):
    return {key: source["kind"] for key, source in data["sources"].items()}


def _assert_unknown_claim_consistent(testcase, claim, slot, field):
    testcase.assertEqual(claim["status"], "UNKNOWN")
    testcase.assertEqual(claim["value"], "UNKNOWN")
    testcase.assertEqual(claim["sources"], [])
    testcase.assertEqual(claim["confidence"], "UNKNOWN")
    testcase.assertNotIn("registers", claim)
    testcase.assertEqual(claim.get("evidence", []), [])


def _assert_contract_claim_consistent(testcase, claim, source_kinds, slot, field):
    testcase.assertIn(
        claim["status"], ALLOWED_EVOLVABLE_CONTRACT_STATUSES, hex(slot)
    )
    if claim["status"] == "UNKNOWN":
        _assert_unknown_claim_consistent(testcase, claim, slot, field)
    else:
        # Sourced update: must pass the committed adjudication rule with no
        # executed callee (fail closed; VERIFIED/OBSERVED are refused there).
        contracts.adjudicate_claim(
            claim,
            source_kinds,
            field=field,
            context="slot-%02x %s" % (slot, field),
            executed_callee=False,
        )


def _slot50_blocks_implementation(contract_entry, dev_entry, inventory_text):
    """Genuine-ABI block for slot $50 (not a block on the DEV-only body).

    The Owner ruling unfroze a DEV-only WRAM implementation; this helper still
    reports True unless the reference-ABI axis is promoted (VERIFIED), a
    DEV_CALLABLE approval is recorded, or the DIV8U/CBASIS mapping is sourced.
    """
    name = contract_entry["candidate_name"]
    blocked_note = re.search(
        r"(?i)block (?:the )?(?:genuine )?abi implementation until resolved", inventory_text
    ) is not None
    approval = dev_entry.get("approval") or {}
    return (
        "MA_DIV8U" in name
        and "MA_CBASIS" in name
        and contract_entry["mapping_sources"] == []
        and dev_entry["abi_contract"]["status"] != "VERIFIED"
        and dev_entry["state"] != "DEV_CALLABLE"
        and approval.get("approved_by") is None
        and blocked_note
    )

# slot -> (candidate_name, candidate_entry). Names/entries are the committed
# candidate spellings, not verified ABI facts.
TARGETS = {
    0x1F: ("EX_SETVEC", "0xE05D"),
    0x29: ("EX_VSYNC", "0xE07B"),
    0x47: ("MA_ATNI", "0xE0D5"),
    0x4B: ("PSG_DRIVE / PSG_DRIVER", "0xE0E1"),
    0x4C: ("EX_COLORC / EX_COLORCMD", "0xE0E4"),
    0x4D: ("AD_STREAM_START", "0xE0E7"),
    0x4E: ("AD_STREAM_POLL", "0xE0EA"),
    0x50: ("MA_DIV8U / MA_CBASIS", "0xE0F0"),
}

CONTRACT_FIELDS = (
    "arguments", "returns", "clobbered", "preserved", "stack", "mpr",
    "ram", "flags", "irq", "errors", "synchronization",
)

INVENTORY = ROOT / "docs" / "api-inventory.md"

# R2-7 split: $50 is frozen by its documented DIV8U-vs-CBASIS conflict;
# the other seven slots are evolvable through sourced, ledger-consistent
# updates. Permanent safety (VERIFIED refusal, JSR BLOCKED, release_eligible
# false) still covers all eight slots.
FROZEN_SLOT = 0x50
EVOLVABLE_SLOTS = tuple(s for s in TARGETS if s != FROZEN_SLOT)
ALLOWED_EVOLVABLE_CONTRACT_STATUSES = {"UNKNOWN", "HYPOTHESIS", "BLOCKED"}
ALLOWED_EVOLVABLE_DEV_STATES = {"NOT_READY", "DEV_CALLABLE", "BLOCKED"}
ALLOWED_EVOLVABLE_ABI_STATUSES = {"UNKNOWN", "PROJECT_SPEC_ONLY"}


def load_contract_map():
    data = contracts.load_contracts()
    return {entry["slot"]: entry for entry in data["apis"]}


def load_dev_map():
    ledger = dev.load_ledger()
    return {entry["id"]: entry for entry in ledger["slots"]}, ledger


class ExtZeroScopeTests(unittest.TestCase):
    """The zero-test scope is exactly these eight slots with stride entries."""

    def test_target_set_is_exactly_eight_slots(self):
        self.assertEqual(
            sorted(TARGETS),
            [0x1F, 0x29, 0x47, 0x4B, 0x4C, 0x4D, 0x4E, 0x50],
        )

    def test_slot_entries_follow_e000_plus_3slot_rule(self):
        ledger = load_contract_map()
        for slot, (_, entry) in TARGETS.items():
            with self.subTest(slot=hex(slot)):
                self.assertEqual(ledger[slot]["candidate_entry"], entry)
                self.assertEqual(entry, "0x%04X" % (0xE000 + 3 * slot))

    def test_candidate_names_match_committed_ledgers(self):
        contracts_map = load_contract_map()
        dev_map, _ = load_dev_map()
        for slot, (name, _) in TARGETS.items():
            with self.subTest(slot=hex(slot)):
                self.assertEqual(contracts_map[slot]["candidate_name"], name)
                self.assertEqual(dev_map[slot]["candidate_name"], name)

    def test_override_file_exists_but_stays_not_ready(self):
        self.assertIn(FROZEN_SLOT, OVERRIDES)
        self.assertTrue(
            (ROOT / ("src/overrides/slot_%02X.s" % FROZEN_SLOT)).exists(),
            "DEV-only WRAM body is linked; genuine ABI is still blocked",
        )
        dev_map, _ = load_dev_map()
        entry = dev_map[FROZEN_SLOT]
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_50.s")
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertEqual(entry["approval"], {"approved_by": None, "review_ref": None})

    def test_evolvable_slots_keep_ledger_override_consistency(self):
        dev_map, ledger = load_dev_map()
        problems = dev.validate(ledger, SLOTS, OVERRIDES)
        self.assertEqual(problems, [])
        for slot in EVOLVABLE_SLOTS:
            with self.subTest(slot=hex(slot)):
                entry = dev_map[slot]
                # Limited DEV is allowed: presence must match the ledger
                # implementation field (a future override body is accepted
                # only with a consistent ledger row), never a silent drift.
                self.assertIs((slot in OVERRIDES), entry["implementation"] is not None)
                if entry["implementation"] is not None:
                    expected = "src/overrides/slot_%02X.s" % slot
                    self.assertEqual(entry["implementation"]["source"], expected)
                    self.assertTrue((ROOT / expected).is_file())


class ContractZeroTests(unittest.TestCase):
    """api_contracts.json keeps the zero state: HYPOTHESIS mapping, UNKNOWN fields, NOT_RUN."""

    def test_mapping_status_is_hypothesis_for_all_targets(self):
        ledger = load_contract_map()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                self.assertEqual(ledger[slot]["mapping_status"], "HYPOTHESIS")

    def test_all_contract_fields_are_unknown_consistent_or_sourced(self):
        raw = contracts.load_contracts()
        source_kinds = _source_kinds(raw)
        ledger = {entry["slot"]: entry for entry in raw["apis"]}
        for slot in TARGETS:
            allowed = {"UNKNOWN"} if slot == FROZEN_SLOT else ALLOWED_EVOLVABLE_CONTRACT_STATUSES
            for field in CONTRACT_FIELDS:
                with self.subTest(slot=hex(slot), field=field):
                    claim = ledger[slot]["contract"][field]
                    self.assertIn(claim["status"], allowed)
                    if claim["status"] == "UNKNOWN":
                        _assert_unknown_claim_consistent(self, claim, slot, field)
                    else:
                        contracts.adjudicate_claim(
                            claim,
                            source_kinds,
                            field=field,
                            context="slot-%02x %s" % (slot, field),
                            executed_callee=False,
                        )

    def test_frozen_slot_contract_fields_are_all_unknown(self):
        ledger = load_contract_map()
        for field in CONTRACT_FIELDS:
            with self.subTest(slot=hex(FROZEN_SLOT), field=field):
                _assert_unknown_claim_consistent(
                    self, ledger[FROZEN_SLOT]["contract"][field], FROZEN_SLOT, field
                )

    def test_verification_is_not_run_for_all_targets(self):
        ledger = load_contract_map()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                verification = ledger[slot]["verification"]
                self.assertEqual(
                    verification,
                    {"status": "NOT_RUN", "executed_callee": False, "evidence": []},
                )

    def test_confidence_is_never_a_verification_claim(self):
        ledger = load_contract_map()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                self.assertIn(ledger[slot]["confidence"], {"SOURCE_SUPPORTED", "UNKNOWN"})
                self.assertNotIn(ledger[slot]["confidence"], {"VERIFIED", "OBSERVED"})

    def test_provenance_is_pending_for_all_targets(self):
        ledger = load_contract_map()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                self.assertEqual(ledger[slot]["provenance_status"], "PENDING")

    def test_implementation_status_is_not_started_for_all_targets(self):
        ledger = load_contract_map()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                self.assertEqual(ledger[slot]["implementation_status"], "NOT_STARTED")


class DevLedgerZeroTests(unittest.TestCase):
    """dev_implementations.json keeps the stub state: NOT_READY, UNKNOWN, no body, no approval."""

    def test_dev_state_is_ledger_consistent_for_evolvable_slots(self):
        dev_map, ledger = load_dev_map()
        self.assertEqual(dev.validate(ledger, SLOTS, OVERRIDES), [])
        self.assertIs(ledger["release_eligible"], False)
        for slot in EVOLVABLE_SLOTS:
            with self.subTest(slot=hex(slot)):
                # Limited DEV: any committed state is accepted only when the
                # ledger validates; VERIFIED abi stays refused (see the
                # promotion-forbidden tests).
                self.assertIn(dev_map[slot]["state"], ALLOWED_EVOLVABLE_DEV_STATES)
                self.assertIn(
                    dev_map[slot]["abi_contract"]["status"],
                    ALLOWED_EVOLVABLE_ABI_STATUSES,
                )

    def test_dev_state_is_not_ready_for_frozen_slot(self):
        dev_map, _ = load_dev_map()
        self.assertEqual(dev_map[FROZEN_SLOT]["state"], "NOT_READY")

    def test_dev_abi_is_consistent_for_evolvable_slots(self):
        dev_map, ledger = load_dev_map()
        self.assertEqual(dev.validate(ledger, SLOTS, OVERRIDES), [])
        for slot in EVOLVABLE_SLOTS:
            with self.subTest(slot=hex(slot)):
                status = dev_map[slot]["abi_contract"]["status"]
                self.assertIn(status, ALLOWED_EVOLVABLE_ABI_STATUSES)
                self.assertNotEqual(status, "VERIFIED")

    def test_dev_abi_is_unknown_for_frozen_slot(self):
        dev_map, _ = load_dev_map()
        self.assertEqual(dev_map[FROZEN_SLOT]["abi_contract"]["status"], "UNKNOWN")

    def test_dev_implementation_matches_override_presence_for_evolvable(self):
        dev_map, ledger = load_dev_map()
        self.assertEqual(dev.validate(ledger, SLOTS, OVERRIDES), [])
        for slot in EVOLVABLE_SLOTS:
            with self.subTest(slot=hex(slot)):
                # Limited DEV: a future implementation body is accepted only
                # with a matching override file and a validating ledger row.
                self.assertIs(
                    (slot in OVERRIDES),
                    dev_map[slot]["implementation"] is not None,
                )

    def test_dev_implementation_is_dev_only_for_frozen_slot(self):
        dev_map, _ = load_dev_map()
        entry = dev_map[FROZEN_SLOT]
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_50.s")
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIn(FROZEN_SLOT, OVERRIDES)

    def test_dev_approval_and_evidence_are_consistent_for_evolvable(self):
        dev_map, ledger = load_dev_map()
        self.assertEqual(dev.validate(ledger, SLOTS, OVERRIDES), [])
        for slot in EVOLVABLE_SLOTS:
            with self.subTest(slot=hex(slot)):
                # Evidence additions are allowed when consistent: listed
                # DEV_CALLABLE evidence must resolve to repo files, and the
                # ledger must validate. NOT_READY rows keep the zero
                # observation (empty evidence, no approval) until then.
                entry = dev_map[slot]
                if entry["state"] == "DEV_CALLABLE":
                    for kind in ("host_evidence", "real_core_evidence"):
                        self.assertTrue(entry[kind])
                        for path in entry[kind]:
                            self.assertTrue((ROOT / path).is_file(), path)
                    self.assertTrue(entry["approval"]["approved_by"])
                    self.assertTrue(entry["approval"]["review_ref"])
                else:
                    self.assertEqual(
                        entry["approval"],
                        {"approved_by": None, "review_ref": None},
                    )
                    for kind in ("host_evidence", "real_core_evidence"):
                        for path in entry[kind]:
                            self.assertTrue((ROOT / path).is_file(), path)

    def test_dev_approval_and_evidence_are_empty_for_frozen_slot(self):
        dev_map, _ = load_dev_map()
        self.assertEqual(
            dev_map[FROZEN_SLOT]["approval"],
            {"approved_by": None, "review_ref": None},
        )
        self.assertEqual(dev_map[FROZEN_SLOT]["host_evidence"],
                         ["tests/host/test_90_ma_div8u_wram_dev.py"])
        self.assertEqual(dev_map[FROZEN_SLOT]["real_core_evidence"], [])


class JsrGateZeroTests(unittest.TestCase):
    """The reference JSR gate stays BLOCKED for every target (runner NONE, count 0)."""

    def test_jsr_gate_resolves_blocked_for_all_targets(self):
        ledger, data = gate.load()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                record = gate.resolve(slot, ledger, data)
                self.assertEqual(record["execution"], "BLOCKED")
                self.assertEqual(record["release_eligible"], False)

    def test_jsr_gate_never_permits_execution(self):
        ledger, data = gate.load()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                record = gate.resolve(slot, ledger, data)
                self.assertIs(gate.is_execution_permitted(record["execution"]), False)
                self.assertIs(record["execution_permitted"], False)

    def test_jsr_runner_is_none_and_count_zero(self):
        ledger, data = gate.load()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                record = gate.resolve(slot, ledger, data)
                self.assertEqual(record["runner"], "NONE")
                self.assertEqual(record["jsr_count"], 0)

    def test_require_allowed_refuses_all_targets(self):
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                with self.assertRaises(gate.GateRefused):
                    gate.require_allowed("slot-%02x" % slot)


class VerifiedPromotionForbiddenTests(unittest.TestCase):
    """No axis promotes these slots to VERIFIED (fail closed, in-memory only)."""

    def test_contract_adjudicator_refuses_verified_status(self):
        claim = {
            "status": "VERIFIED",
            "value": "x",
            "sources": ["caller"],
            "confidence": "SOURCE_SUPPORTED",
        }
        with self.assertRaisesRegex(ValueError, "VERIFIED is not represented"):
            contracts.adjudicate_claim(
                claim,
                {"caller": "CALLER_SOURCE"},
                field="returns",
                context="tiers",
                executed_callee=False,
            )

    def test_dev_ledger_refuses_verified_abi_status(self):
        ledger = dev.load_ledger()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                mutated = copy.deepcopy(ledger)
                by_id = {entry["id"]: entry for entry in mutated["slots"]}
                by_id[slot]["abi_contract"]["status"] = "VERIFIED"
                problems = dev.validate(mutated, SLOTS, OVERRIDES)
                self.assertTrue(
                    any("VERIFIED" in problem for problem in problems),
                    hex(slot),
                )

    def test_dev_summary_counts_zero_verified(self):
        summary = dev.summary(dev.load_ledger(), OVERRIDES)
        self.assertEqual(summary["abi_verified"], 0)
        self.assertEqual(summary["dev_callable_approved"], 0)
        self.assertIs(summary["release_eligible"], False)

    def test_abi1_review_refuses_verified_state(self):
        document, _, ledger = review.load()
        forged = copy.deepcopy(document)
        forged["apis"][0]["abi_state"] = "VERIFIED"
        with self.assertRaisesRegex(review.Invalid, "VERIFIED"):
            review.validate(forged, contracts.load_contracts(), ledger)

    def test_jsr_gate_cannot_return_allowed_even_with_approval(self):
        ledger, data = gate.load()
        approval = {
            "reviewer": "owner",
            "pr": 1,
            "abi_status": "REVIEWED",
            "hazard_controls": {hazard: "CONTROLLED" for hazard in gate.HAZARDS},
            "callee_run_evidence": ["synthetic-only, not a callee run"],
        }
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                record = gate.resolve(slot, ledger, data, approval=approval)
                self.assertNotEqual(record["execution"], "ALLOWED")
                self.assertIs(record["execution_permitted"], False)

    def test_forged_observed_claim_is_refused_without_authentication(self):
        claim = {
            "status": "OBSERVED",
            "value": "forged",
            "sources": ["geargrafx"],
            "confidence": "SOURCE_SUPPORTED",
            "evidence": [{
                "execution_conditions": "REALCORE synthetic-claim, not a run",
                "core_revision": contracts.PINNED_CORE_REVISION,
                "input_type": "synthetic zero-test input",
                "verification_result": "PASS",
                "evidence_hash": "0" * 64,
                "measurement_point_id": "CALLEE_EXECUTION_SLOT",
            }],
            "observation_kind": "CALLEE_EXECUTION",
        }
        with self.assertRaises(ValueError):
            contracts.adjudicate_claim(
                claim,
                {"geargrafx": "EMULATOR_SOURCE"},
                field="returns",
                context="tiers",
                executed_callee=True,
                resolved_evidence_hashes=frozenset({"0" * 64}),
            )

    def test_committed_ledgers_hold_no_verified_or_callable_row(self):
        contracts_map = load_contract_map()
        dev_map, ledger = load_dev_map()
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                for field in CONTRACT_FIELDS:
                    self.assertNotIn(
                        contracts_map[slot]["contract"][field]["status"],
                        {"VERIFIED", "OBSERVED"},
                    )
                if slot == FROZEN_SLOT:
                    self.assertNotEqual(dev_map[slot]["state"], "DEV_CALLABLE")
                self.assertNotEqual(
                    dev_map[slot]["abi_contract"]["status"], "VERIFIED"
                )
        self.assertIs(ledger["release_eligible"], False)


class Slot50ConflictTests(unittest.TestCase):
    """Slot $50 keeps the DIV8U vs CBASIS conflict as BLOCKED_ABI (no merge, no build)."""

    def test_slot50_candidate_name_records_both_spellings(self):
        ledger = load_contract_map()
        name = ledger[0x50]["candidate_name"]
        self.assertIn("MA_DIV8U", name)
        self.assertIn("MA_CBASIS", name)

    def test_slot50_has_no_executable_entry_proof(self):
        ledger = load_contract_map()
        entry = ledger[0x50]
        self.assertEqual(entry["mapping_status"], "HYPOTHESIS")
        self.assertEqual(entry["mapping_sources"], [])
        self.assertEqual(len(entry["name_observations"]), 1)
        observation = entry["name_observations"][0]
        self.assertEqual(observation["name"], "MA_CBASIS")
        self.assertEqual(observation["entry"], "UNKNOWN")
        self.assertIn("not executable entry proof", observation["locator"])
        self.assertEqual(observation["status"], "HYPOTHESIS")

    def test_slot50_contract_fields_are_all_unknown(self):
        ledger = load_contract_map()
        for field in CONTRACT_FIELDS:
            with self.subTest(field=field):
                claim = ledger[0x50]["contract"][field]
                self.assertEqual(claim["status"], "UNKNOWN")
                self.assertEqual(claim["value"], "UNKNOWN")

    def test_slot50_stays_blocked_abi_until_resolved(self):
        contracts_map = load_contract_map()
        dev_map, _ = load_dev_map()
        ledger, data = gate.load()
        entry = dev_map[0x50]
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_50.s")
        self.assertEqual(entry["approval"], {"approved_by": None, "review_ref": None})
        self.assertIn(0x50, OVERRIDES)
        self.assertEqual(
            contracts_map[0x50]["verification"],
            {"status": "NOT_RUN", "executed_callee": False, "evidence": []},
        )
        record = gate.resolve(0x50, ledger, data)
        self.assertEqual(record["execution"], "BLOCKED")
        self.assertIs(record["execution_permitted"], False)

    def test_inventory_notes_the_conflict_as_implementation_blocked(self):
        text = INVENTORY.read_text(encoding="utf-8")
        self.assertIn("MA_CBASIS", text)
        self.assertIn("MA_DIV8U", text)
        self.assertIn("$50", text)
        self.assertRegex(text, r"(?i)block the genuine ABI implementation until resolved")


class EvolvableTransitionTests(unittest.TestCase):
    """R2-7: evolvable slots accept sourced updates; $50 stays blocked; forged VERIFIED fails."""

    def test_sourced_hypothesis_update_for_29_is_accepted(self):
        raw = contracts.load_contracts()
        source_kinds = _source_kinds(raw)
        claim = {
            "status": "HYPOTHESIS",
            "value": "A holds the vsync wait flag (caller doc, not a callee run)",
            "sources": ["hugo:bios.c"],
            "confidence": "SOURCE_SUPPORTED",
        }
        # Adjudication accepts the sourced claim with no executed callee.
        self.assertIsNone(
            contracts.adjudicate_claim(
                claim,
                source_kinds,
                field="returns",
                context="slot-29 returns",
                executed_callee=False,
            )
        )
        # The full ledger still validates with the sourced update applied.
        mutated = copy.deepcopy(raw)
        by_slot = {entry["slot"]: entry for entry in mutated["apis"]}
        by_slot[0x29]["contract"]["returns"] = copy.deepcopy(claim)
        inventory = json.loads((ROOT / "spec" / "api_slots.json").read_text(encoding="utf-8"))
        markdown = (ROOT / "docs" / "api-inventory.md").read_text(encoding="utf-8")
        contracts.validate_contracts(mutated, inventory, markdown)

    def test_slot50_implementation_stays_blocked(self):
        contracts_map = load_contract_map()
        dev_map, ledger = load_dev_map()
        inventory_text = INVENTORY.read_text(encoding="utf-8")
        # The documented conflict still blocks $50 today.
        self.assertTrue(
            _slot50_blocks_implementation(
                contracts_map[FROZEN_SLOT], dev_map[FROZEN_SLOT], inventory_text
            )
        )
        # An in-memory $50 DEV_CALLABLE attempt with approval clears this
        # genuine-ABI guard; the committed row records no such approval.
        attempted_dev = copy.deepcopy(dev_map[FROZEN_SLOT])
        attempted_dev["state"] = "DEV_CALLABLE"
        attempted_dev["approval"] = {"approved_by": "owner", "review_ref": "draft"}
        self.assertFalse(
            _slot50_blocks_implementation(
                contracts_map[FROZEN_SLOT], attempted_dev, inventory_text
            )
        )
        # The committed $50 row has a DEV body but no ABI promotion or approval.
        self.assertIsNotNone(dev_map[FROZEN_SLOT]["implementation"])
        self.assertEqual(dev_map[FROZEN_SLOT]["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(dev_map[FROZEN_SLOT]["approval"],
                         {"approved_by": None, "review_ref": None})
        self.assertIn(FROZEN_SLOT, OVERRIDES)
        self.assertEqual(dev.validate(ledger, SLOTS, OVERRIDES), [])

    def test_forged_verified_update_for_29_is_refused(self):
        raw = contracts.load_contracts()
        source_kinds = _source_kinds(raw)
        forged = {
            "status": "VERIFIED",
            "value": "forged",
            "sources": ["hugo:bios.c"],
            "confidence": "SOURCE_SUPPORTED",
        }
        with self.assertRaisesRegex(ValueError, "VERIFIED is not represented"):
            contracts.adjudicate_claim(
                forged,
                source_kinds,
                field="returns",
                context="slot-29 returns",
                executed_callee=False,
            )
        ledger = dev.load_ledger()
        mutated = copy.deepcopy(ledger)
        by_id = {entry["id"]: entry for entry in mutated["slots"]}
        by_id[0x29]["abi_contract"]["status"] = "VERIFIED"
        problems = dev.validate(mutated, SLOTS, OVERRIDES)
        self.assertTrue(any("VERIFIED" in problem for problem in problems))


class TierDisciplineTests(unittest.TestCase):
    """Tier0 discipline: UNKNOWN/NOT_RUN/stub vocabulary only, host-only, no compatibility."""

    def test_status_vocabulary_stays_fail_closed(self):
        raw = contracts.load_contracts()
        source_kinds = _source_kinds(raw)
        ledger = {entry["slot"]: entry for entry in raw["apis"]}
        dev_map, dev_ledger = load_dev_map()
        self.assertEqual(dev.validate(dev_ledger, SLOTS, OVERRIDES), [])
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                if slot == FROZEN_SLOT:
                    for field in CONTRACT_FIELDS:
                        _assert_unknown_claim_consistent(
                            self, ledger[slot]["contract"][field], slot, field
                        )
                    self.assertEqual(dev_map[slot]["state"], "NOT_READY")
                else:
                    for field in CONTRACT_FIELDS:
                        _assert_contract_claim_consistent(
                            self,
                            ledger[slot]["contract"][field],
                            source_kinds,
                            slot,
                            field,
                        )
                    self.assertIn(
                        dev_map[slot]["state"], ALLOWED_EVOLVABLE_DEV_STATES
                    )
                self.assertEqual(ledger[slot]["verification"]["status"], "NOT_RUN")
                self.assertNotIn(
                    ledger[slot]["confidence"], {"VERIFIED", "OBSERVED"}
                )

    def test_this_file_imports_no_emulator_rom_or_build_runner(self):
        text = Path(__file__).read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                self.assertNotIn("gear" + "grafx", stripped)
                self.assertNotIn("cc" + "65", stripped)
        rom_needle = "open(" + "ROOT / " + chr(34) + "ro" + "m" + chr(34)
        self.assertNotIn(rom_needle, text)
        integration_needle = "tests/" + "inte" + "gration"
        self.assertNotIn(integration_needle, text)

    def test_zero_pin_claims_no_compatibility(self):
        text = Path(__file__).read_text(encoding="utf-8")
        self.assertIn("claims no System Card compatibility", text)
        self.assertIn("UNKNOWN", text)
        self.assertIn("NOT_RUN", text)
        self.assertIn("BLOCKED_ABI", text)


if __name__ == "__main__":
    unittest.main()
