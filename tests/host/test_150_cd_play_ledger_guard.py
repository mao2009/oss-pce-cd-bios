"""Host guard for the Issue #150 CD_PLAY ($06) caller-ABI ledger.

Scope: docs-only. No emulator, no ROM, no System Card callee execution.
Implements the ledger-check sketched in docs/research/150-cd-play-abi.md §4
("台帳検査案 (今回は未実装)"): pin that spec/api_contracts.json keeps CD_PLAY
(slot 6) at UNKNOWN/HYPOTHESIS with no callee verification, and that the
ledger document never claims VERIFIED/OBSERVED and never equates raw SCSI
($D8/$D9/$DA/$DD) observations with the BIOS ABI.

Refs #150. Parent #15 is Refs only (this guard does not complete BIOS API
behaviour or game compatibility).
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "150-cd-play-abi.md"
SPEC = ROOT / "spec" / "api_contracts.json"
UNRESOLVED = ROOT / "docs" / "cdda-unresolved-facts.md"
CORE_OBS = ROOT / "docs" / "cdda-core-observation.md"

ALLOWED_CONTRACT = {"UNKNOWN", "HYPOTHESIS"}
ALLOWED_MAPPING = {"HYPOTHESIS", "UNKNOWN"}
FORBIDDEN_STATUS = {"VERIFIED", "OBSERVED"}


def load_cd_play():
    data = json.loads(SPEC.read_text(encoding="utf-8"))
    apis = data.get("apis", [])
    for entry in apis:
        if entry.get("slot") == 6 and entry.get("candidate_name") == "CD_PLAY":
            return entry
    raise AssertionError("CD_PLAY slot 6 not found in spec/api_contracts.json")


class SpecJsonPinsTest(unittest.TestCase):
    def test_cd_play_stays_unverified(self):
        entry = load_cd_play()
        self.assertEqual(entry.get("provenance_status"), "PENDING")
        self.assertEqual(entry.get("implementation_status"), "NOT_STARTED")
        verification = entry.get("verification", {})
        self.assertEqual(verification.get("status"), "NOT_RUN")
        self.assertFalse(verification.get("executed_callee"))

    def test_cd_play_contract_fields_stay_unknown_or_hypothesis(self):
        entry = load_cd_play()
        contract = entry.get("contract", {})
        self.assertTrue(contract, "CD_PLAY contract must exist")
        for field, claim in contract.items():
            status = claim.get("status")
            self.assertIn(
                status,
                ALLOWED_CONTRACT,
                f"contract.{field}.status must stay UNKNOWN/HYPOTHESIS, got {status!r}",
            )
            self.assertNotIn(status, FORBIDDEN_STATUS)

    def test_cd_play_mapping_stays_hypothesis(self):
        entry = load_cd_play()
        self.assertIn(entry.get("mapping_status"), ALLOWED_MAPPING)
        for obs in entry.get("name_observations", []):
            self.assertIn(obs.get("status"), ALLOWED_MAPPING)


class LedgerDocPinsTest(unittest.TestCase):
    def test_doc_disclaims_verified(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("VERIFIED の項目はない", text)

    def test_doc_claims_no_positive_verified_or_observed_status(self):
        lines = DOC.read_text(encoding="utf-8").splitlines()
        for line in lines:
            if "VERIFIED" in line or "OBSERVED" in line:
                # Only the negative disclaimers are allowed; any table cell or
                # prose claiming VERIFIED/OBSERVED as achieved status fails.
                self.assertRegex(
                    line,
                    r"ない|含まない|変更しない|未実装",
                    f"positive VERIFIED/OBSERVED claim forbidden: {line!r}",
                )

    def test_doc_keeps_evidence_vocabulary(self):
        text = DOC.read_text(encoding="utf-8")
        for token in ("CALLER", "HLE", "UNKNOWN", "BLOCKED"):
            self.assertIn(token, text, f"evidence token {token} missing from ledger")

    def test_doc_keeps_scsi_bios_separation(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("## 4. 生SCSIコマンドとBIOS ABIの切り分け", text)
        self.assertIn("ゲストの CD_PLAY 呼出を経由していない", text)
        self.assertIn("対応づけとして主張しない", text)
        for sig in ("$D8", "$D9", "$DA", "$DD"):
            self.assertIn(sig, text)

    def test_doc_keeps_caller_codes_as_caller(self):
        text = DOC.read_text(encoding="utf-8")
        for token in ("_bh", "_dh", "CDPLAY_MUTE", "CDPLAY_REPEAT", "CDPLAY_NORMAL"):
            self.assertIn(token, text)
        # Mode/type codes are caller-side (HuCC) knowledge, not BIOS proof.
        self.assertIn("CALLER", text)


class CrossDocSeparationTest(unittest.TestCase):
    def test_unresolved_facts_keep_abi_unknown(self):
        text = UNRESOLVED.read_text(encoding="utf-8")
        self.assertIn("CD_PLAY", text)
        self.assertIn("UNKNOWN のまま", text)

    def test_core_observation_stays_scsi_only(self):
        text = CORE_OBS.read_text(encoding="utf-8")
        self.assertIn("診断のみ", text)
        self.assertIn("ABI は UNKNOWN", text)


if __name__ == "__main__":
    unittest.main()
