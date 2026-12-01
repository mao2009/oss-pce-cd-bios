"""Wave3 pilot W2 (Tier0): host-only ledger guards for the 81-slot API ledgers.

Host-only. No ROM, no emulator, no build, no merge, no private ``./rom/``
input is read or executed. All inputs are the committed JSON ledgers under
``spec/`` plus in-memory forged copies (never written back). Real-core /
commercial-media behaviour is NOT_RUN here; the only claim is that the
ledgers still pin the unverified state and that forged VERIFIED promotion
is refused by the checker functions.

Grounding (stated so the tier is auditable, not implied compatibility):

* SAFETY_INVARIANT: docs/725-failclosed-invariants.md I2 (release_eligible
  stays false), I3 (owner-approved DEV_CALLABLE stays 0), I4 (reference ABI
  VERIFIED stays 0/81), I5 (reference JSR permitted stays 0/81, jsr_count 0).
  Checkers: tools/failclosed_gate.py, tools/dev_implementations.py,
  tools/contracts.py, tools/reference_jsr_gate.py.
* PROJECT_CONTRACT: docs/provenance.md (this project is NOT a compatible
  System Card BIOS; unverified candidate mapping only) and
  docs/testing.md evidence boundaries (host-model checks are distinct from
  synthetic-disc real-core diagnostics, callable BIOS API execution,
  homebrew boot, and commercial-game compatibility, none of which run here).

What this file pins:

* spec/api_slots.json lists exactly 81 ordered slots (0..80).
* spec/api_contracts.json never carries VERIFIED (raw-text scan plus every
  per-slot verification == NOT_RUN, and validate_contracts passes).
* spec/reference_jsr_gate.json restates BLOCKED + release_eligible false
  (slot 1 pinned; resolve() stays non-permitting with jsr_count 0).
* spec/dev_implementations.json counts are consistent: 18 DEV ROM
  implementations present on disk (informational only, never an ABI or
  approval claim) and 63 stubs, 81 rows total, release_eligible false,
  abi_verified 0, owner-approved DEV_CALLABLE 0.
* Negative tests: a forged "VERIFIED" string is rejected by the checker
  functions (adjudicate_claim, validate_contracts, dev.validate,
  reference_jsr_gate.validate_ledger / is_execution_permitted).
"""
import copy
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import sys

sys.path.insert(0, str(ROOT / "tools"))

import build_rom  # noqa: E402
import contracts  # noqa: E402
import dev_implementations as dev  # noqa: E402
import reference_jsr_gate as jsr_gate  # noqa: E402

SLOTS_PATH = ROOT / "spec" / "api_slots.json"
CONTRACTS_PATH = ROOT / "spec" / "api_contracts.json"
JSR_GATE_PATH = ROOT / "spec" / "reference_jsr_gate.json"
DEV_LEDGER_PATH = ROOT / "spec" / "dev_implementations.json"

EXPECTED_SLOTS = 81
EXPECTED_DEV_IMPLEMENTED = 18  # informational: src/overrides/slot_*.s present
EXPECTED_DEV_STUB = 63  # informational: 81 - 18 unimplemented slots
EXPECTED_VERIFICATION = {"status": "NOT_RUN", "executed_callee": False, "evidence": []}
ALLOWED_CONTRACT_STATUSES = frozenset({"UNKNOWN", "HYPOTHESIS", "BLOCKED"})


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class ApiSlotsGuard(unittest.TestCase):
    """spec/api_slots.json pins exactly 81 ordered candidate slots."""

    def test_slots_file_has_81_ordered_slots(self):
        payload = _load_json(SLOTS_PATH)
        slots = payload.get("slots")
        self.assertIsInstance(slots, list)
        self.assertEqual(len(slots), EXPECTED_SLOTS, "api_slots.json must list 81 slots")
        self.assertEqual([s.get("id") for s in slots], list(range(EXPECTED_SLOTS)))
        for entry in slots:
            self.assertIsInstance(entry.get("candidate_name"), str)
            self.assertTrue(entry["candidate_name"].strip())

    def test_slots_match_contract_ledger_inventory(self):
        slots = _load_json(SLOTS_PATH)["slots"]
        contracts_data = _load_json(CONTRACTS_PATH)
        apis = contracts_data.get("apis")
        self.assertEqual(len(apis), EXPECTED_SLOTS)
        for slot_entry, api in zip(slots, apis):
            self.assertEqual(api.get("slot"), slot_entry.get("id"))
            self.assertEqual(api.get("candidate_name"), slot_entry.get("candidate_name"))
            expected_entry = f"0x{0xE000 + 3 * slot_entry['id']:04X}"
            self.assertEqual(api.get("candidate_entry"), expected_entry)


class ApiContractsNeverVerifiedGuard(unittest.TestCase):
    """spec/api_contracts.json never carries VERIFIED (Tier0 pin)."""

    def test_raw_text_contains_no_verified_token(self):
        raw = CONTRACTS_PATH.read_text(encoding="utf-8")
        self.assertNotIn("VERIFIED", raw, "api_contracts.json must never contain VERIFIED")

    def test_every_verification_is_not_run_without_executed_callee(self):
        apis = _load_json(CONTRACTS_PATH)["apis"]
        self.assertEqual(len(apis), EXPECTED_SLOTS)
        for api in apis:
            with self.subTest(slot=api.get("slot")):
                self.assertEqual(api.get("verification"), EXPECTED_VERIFICATION)
                self.assertEqual(api.get("mapping_status"), "HYPOTHESIS")
                self.assertEqual(api.get("provenance_status"), "PENDING")
                self.assertEqual(api.get("implementation_status"), "NOT_STARTED")

    def test_no_contract_field_is_promoted(self):
        apis = _load_json(CONTRACTS_PATH)["apis"]
        for api in apis:
            for field, claim in (api.get("contract") or {}).items():
                with self.subTest(slot=api.get("slot"), field=field):
                    self.assertIn(claim.get("status"), ALLOWED_CONTRACT_STATUSES)

    def test_committed_ledger_passes_validate_contracts(self):
        data = _load_json(CONTRACTS_PATH)
        inventory = _load_json(SLOTS_PATH)
        inventory_text = (ROOT / "docs" / "api-inventory.md").read_text(encoding="utf-8")
        # Must return normally for the committed unexecuted research ledger.
        self.assertIsNone(contracts.validate_contracts(data, inventory, inventory_text))


class ForgedVerifiedRejected(unittest.TestCase):
    """Negative tests: a forged VERIFIED string is rejected by the checkers.

    All forgeries are in-memory copies; no ledger file is written.
    """

    def test_adjudicate_claim_rejects_verified_status(self):
        forged = {
            "status": "VERIFIED",
            "value": "forged promotion",
            "sources": ["huc:include/hucc/pcengine.inc"],
            "confidence": "SOURCE_SUPPORTED",
        }
        source_kinds = {"huc:include/hucc/pcengine.inc": "CALLER_SOURCE"}
        with self.assertRaisesRegex(ValueError, "VERIFIED is not represented"):
            contracts.adjudicate_claim(
                forged, source_kinds, field="returns", context="ledger-guard"
            )

    def test_adjudicate_claim_rejects_verified_even_with_executed_callee(self):
        forged = {
            "status": "VERIFIED",
            "value": "forged promotion",
            "sources": ["huc:include/hucc/pcengine.inc"],
            "confidence": "SOURCE_SUPPORTED",
        }
        source_kinds = {"huc:include/hucc/pcengine.inc": "CALLER_SOURCE"}
        with self.assertRaisesRegex(ValueError, "VERIFIED is not represented"):
            contracts.adjudicate_claim(
                forged,
                source_kinds,
                field="returns",
                context="ledger-guard",
                executed_callee=True,
            )

    def test_validate_contracts_rejects_forged_verified_verification(self):
        data = _load_json(CONTRACTS_PATH)
        inventory = _load_json(SLOTS_PATH)
        inventory_text = (ROOT / "docs" / "api-inventory.md").read_text(encoding="utf-8")
        forged = copy.deepcopy(data)
        forged["apis"][0]["verification"] = {
            "status": "VERIFIED",
            "executed_callee": True,
            "evidence": [],
        }
        with self.assertRaises(ValueError):
            contracts.validate_contracts(forged, inventory, inventory_text)

    def test_dev_validate_rejects_forged_verified_abi_row(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        forged["slots"][0]["abi_contract"] = {
            "status": "VERIFIED",
            "note": "forged promotion, must be refused",
        }
        problems = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(
            any("VERIFIED" in problem for problem in problems),
            f"forged VERIFIED row must be refused, got: {problems}",
        )


class ReferenceJsrGateGuard(unittest.TestCase):
    """spec/reference_jsr_gate.json stays BLOCKED + release_eligible false."""

    def test_committed_gate_restates_blocked_without_release(self):
        gate = _load_json(JSR_GATE_PATH)
        self.assertEqual(gate.get("schema"), jsr_gate.SCHEMA)
        self.assertEqual(gate.get("claim_ledger"), "spec/api_contracts.json")
        entry = gate["slots"]["1"]
        self.assertEqual(entry.get("candidate_entry"), "0xE003")
        self.assertEqual(entry.get("execution"), "BLOCKED")
        self.assertIs(entry.get("release_eligible"), False)
        self.assertEqual(set(entry.get("hazard_controls", {})), set(jsr_gate.HAZARDS))
        for hazard, state in entry["hazard_controls"].items():
            self.assertIn(state, jsr_gate.CONTROL_STATES, f"hazard {hazard}")

    def test_resolve_never_permits_execution(self):
        ledger, contracts_data = jsr_gate.load(JSR_GATE_PATH, CONTRACTS_PATH)
        record = jsr_gate.resolve(1, ledger, contracts_data)
        self.assertEqual(record.get("execution"), "BLOCKED")
        self.assertIs(record.get("execution_permitted"), False)
        self.assertIs(record.get("release_eligible"), False)
        self.assertEqual(record.get("jsr_count"), 0)
        self.assertFalse(jsr_gate.is_execution_permitted(record.get("execution")))

    def test_require_allowed_always_refuses(self):
        with self.assertRaises(jsr_gate.GateRefused):
            jsr_gate.require_allowed("slot-01")

    def test_forged_allowed_ledger_is_rejected_by_validator(self):
        ledger, contracts_data = jsr_gate.load(JSR_GATE_PATH, CONTRACTS_PATH)
        forged = copy.deepcopy(ledger)
        forged["slots"]["1"] = dict(forged["slots"]["1"])
        forged["slots"]["1"]["execution"] = "ALLOWED"
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            jsr_gate.validate_ledger(forged, contracts_data)

    def test_forged_release_eligible_true_is_rejected_by_validator(self):
        ledger, contracts_data = jsr_gate.load(JSR_GATE_PATH, CONTRACTS_PATH)
        forged = copy.deepcopy(ledger)
        forged["slots"]["1"] = dict(forged["slots"]["1"])
        forged["slots"]["1"]["release_eligible"] = True
        with self.assertRaisesRegex(ValueError, "release_eligible"):
            jsr_gate.validate_ledger(forged, contracts_data)

    def test_permission_test_accepts_only_exact_allowed(self):
        self.assertTrue(jsr_gate.is_execution_permitted("ALLOWED"))
        for decoy in ("BLOCKED", "MATERIALS_COMPLETE", "", "allowed", " ALLOWED ", None):
            with self.subTest(value=decoy):
                self.assertFalse(jsr_gate.is_execution_permitted(decoy))


class DevLedgerCountsGuard(unittest.TestCase):
    """spec/dev_implementations.json counts stay consistent (Tier0 pin).

    18 DEV / 63 stub are informational filesystem counts (DEV ROM override
    files present vs absent). They are not approval, not ABI verification,
    and not compatibility: owner-approved DEV_CALLABLE stays 0 and
    abi_verified stays 0.
    """

    def test_ledger_lists_81_rows_and_refuses_release(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        self.assertEqual(ledger.get("schema_version"), 1)
        self.assertIs(ledger.get("release_eligible"), False)
        entries = ledger.get("slots")
        self.assertIsInstance(entries, list)
        self.assertEqual(len(entries), EXPECTED_SLOTS)
        self.assertEqual(sorted(e.get("id") for e in entries), list(range(EXPECTED_SLOTS)))

    def test_dev_stub_counts_match_filesystem_overrides(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        override_slots = set(build_rom.overrides(ROOT))
        self.assertEqual(len(override_slots), EXPECTED_DEV_IMPLEMENTED)
        summary = dev.summary(ledger, override_slots)
        self.assertEqual(summary.get("dev_rom_callable"), EXPECTED_DEV_IMPLEMENTED)
        self.assertEqual(summary.get("dev_rom_unimplemented"), EXPECTED_DEV_STUB)
        self.assertEqual(
            EXPECTED_DEV_IMPLEMENTED + EXPECTED_DEV_STUB, EXPECTED_SLOTS
        )
        implemented_rows = {
            e.get("id") for e in ledger["slots"] if e.get("implementation") is not None
        }
        self.assertEqual(implemented_rows, override_slots)

    def test_implemented_rows_are_not_approval_or_abi_claims(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        override_slots = set(build_rom.overrides(ROOT))
        summary = dev.summary(ledger, override_slots)
        self.assertEqual(summary.get("dev_callable_approved"), 0)
        self.assertEqual(summary.get("owner_approved"), 0)
        self.assertEqual(summary.get("abi_verified"), 0)
        self.assertIs(summary.get("release_eligible"), False)

    def test_committed_ledger_passes_dev_validate(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        problems = dev.validate(ledger, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertEqual(problems, [])

    def test_forged_dev_callable_without_approval_is_refused(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        target = next(e for e in forged["slots"] if e.get("implementation") is not None)
        target["state"] = "DEV_CALLABLE"
        target["approval"] = {"approved_by": None, "review_ref": None}
        problems = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(
            any("approved_by" in problem for problem in problems),
            f"unapproved DEV_CALLABLE must be refused, got: {problems}",
        )


if __name__ == "__main__":
    unittest.main()
