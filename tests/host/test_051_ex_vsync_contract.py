"""Issue #51: pin the BLOCKED_ABI record for $29 EX_VSYNC (host-only).

`$29` has a caller-side label and entry only; every callable field is UNKNOWN.
`docs/51-ex-vsync-contract.md` records the confirmed/UNKNOWN split and why no
DEV body is added. This test keeps that record honest and fail-closed:

* no ``src/overrides/slot_29.s`` body exists (no guessed EX_VSYNC);
* the DEV ledger keeps ``$29`` NOT_READY with no implementation;
* the reference contract keeps every field UNKNOWN and never VERIFIED;
* the reference JSR gate stays BLOCKED for ``$29``;
* the contract document states BLOCKED_ABI and claims no ABI/DEV_CALLABLE.

This is not System Card ABI evidence and verifies no reference callee.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import contracts  # noqa: E402
import dev_implementations as dev  # noqa: E402
import reference_jsr_gate as gate  # noqa: E402
from build_rom import overrides  # noqa: E402

SLOT = 0x29
DOC = ROOT / "docs" / "51-ex-vsync-contract.md"
CONTRACT_FIELDS = (
    "arguments", "returns", "clobbered", "preserved", "stack", "mpr",
    "ram", "flags", "irq", "errors", "synchronization",
)


def contract_map():
    data = contracts.load_contracts()
    return {entry["slot"]: entry for entry in data["apis"]}


class ContractRecordTests(unittest.TestCase):
    def test_candidate_identity(self):
        entry = contract_map()[SLOT]
        self.assertEqual(entry["candidate_name"], "EX_VSYNC")
        self.assertEqual(entry["candidate_entry"], "0xE07B")
        self.assertEqual(entry["mapping_status"], "HYPOTHESIS")

    def test_every_contract_field_stays_unknown(self):
        entry = contract_map()[SLOT]
        # キー集合はテスト側の literal で独立にピンする（追加・削除のどちらも検出する）。
        self.assertEqual(len(CONTRACT_FIELDS), len(set(CONTRACT_FIELDS)))
        self.assertEqual(set(entry["contract"]), set(CONTRACT_FIELDS))
        for field in CONTRACT_FIELDS:
            with self.subTest(field=field):
                claim = entry["contract"][field]
                self.assertEqual(claim["status"], "UNKNOWN")
                self.assertEqual(claim["value"], "UNKNOWN")
                self.assertEqual(claim["sources"], [])
                self.assertEqual(claim["confidence"], "UNKNOWN")
        self.assertEqual(entry["verification"],
                         {"status": "NOT_RUN", "executed_callee": False, "evidence": []})
        self.assertFalse(any(claim["status"] == "VERIFIED" for claim in entry["contract"].values()))

    def test_dev_ledger_has_no_implementation(self):
        ledger = dev.load_ledger()
        entry = next(s for s in ledger["slots"] if s["id"] == SLOT)
        self.assertEqual(entry["candidate_name"], "EX_VSYNC")
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["implementation"])
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(entry["host_evidence"], [])
        self.assertEqual(entry["real_core_evidence"], [])
        self.assertIsNone(entry["approval"]["approved_by"])
        self.assertIs(ledger["release_eligible"], False)

    def test_no_override_body_exists(self):
        self.assertNotIn(SLOT, overrides())
        self.assertFalse((ROOT / "src" / "overrides" / "slot_29.s").exists())

    def test_reference_jsr_gate_stays_blocked(self):
        ledger, data = gate.load()
        record = gate.resolve(SLOT, ledger, data)
        self.assertEqual(record["execution"], "BLOCKED")
        self.assertIs(record["execution_permitted"], False)
        self.assertEqual(record["candidate_entry"], "0xE07B")


class ContractDocumentTests(unittest.TestCase):
    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")

    def test_document_records_blocked_abi(self):
        self.assertIn("BLOCKED_ABI", self.text)
        self.assertIn("EX_VSYNC", self.text)
        self.assertIn("$29", self.text)
        self.assertIn("$E07B", self.text)
        self.assertIn("UNKNOWN", self.text)
        self.assertIn("release_eligible=false", self.text)

    def test_document_claims_no_abi_or_callable_state(self):
        self.assertIn("NOT genuine ABI", self.text)
        self.assertIn("NOT DEV_CALLABLE", self.text)
        self.assertNotIn("ABI VERIFIED: PASS", self.text)
        # A positive promotion marker must never appear in this record.
        self.assertNotIn("genuine_abi_verified\": true", self.text)

    def test_document_labels_evidence_as_caller_only(self):
        self.assertIn("CALLER-ONLY", self.text)
        self.assertIn("HYPOTHESIS as callee contract", self.text)
        # 件数の表示は検証結果ではないことを明記する。
        self.assertIn("entry counts, unchanged by this document", self.text)

    def test_document_matches_the_ledgers(self):
        data = json.loads((ROOT / "spec" / "api_slots.json").read_text(encoding="utf-8"))
        entry = data["slots"][SLOT]
        self.assertEqual(entry["id"], SLOT)
        self.assertEqual(entry["candidate_name"], "EX_VSYNC")
        self.assertEqual(contract_map()[SLOT]["candidate_entry"], "0xE07B")
        self.assertIn("$E07B", self.text)


if __name__ == "__main__":
    unittest.main()
