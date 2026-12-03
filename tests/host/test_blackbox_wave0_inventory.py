"""Host guard: Wave 0 inventory is derived, deterministic, and complete."""
from __future__ import annotations

import json, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GEN = ROOT / "tools/generate_blackbox_wave0_inventory.py"
OUT = ROOT / "spec/blackbox_wave0_inventory.json"


def load(p): return json.loads(p.read_text(encoding="utf-8"))


class TestWave0Inventory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = load(OUT)
        cls.rows = cls.doc["slots"]
        cls.by = {r["slot"]: r for r in cls.rows}

    def test_generator_check(self):
        r = subprocess.run([sys.executable, str(GEN), "--check"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_81_rows_in_order(self):
        self.assertEqual([r["slot"] for r in self.rows], list(range(81)))

    def test_required_fields(self):
        req = {"slot","slot_hex","candidate_name","candidate_entry","name_certainty","entry_certainty",
               "public_spec_presence","existing_observation_evidence","call_contract_certainty",
               "execution_permission_state","required_fixtures","required_observation_features",
               "unresolved_items","executability","issue_pr_correspondence","subsystem","canonical_refs"}
        for r in self.rows:
            self.assertEqual(req, set(r.keys()), f"slot {r['slot']}")

    def test_contract_confidence_counts(self):
        s = self.doc["summary"]["contract_confidence"]
        self.assertEqual(s.get("UNKNOWN",0), 78)
        self.assertEqual(s.get("PARTIAL",0), 3)
        self.assertEqual(s.get("KNOWN",0), 0)

    def test_execution_permission_blocked(self):
        for r in self.rows:
            eps = r["execution_permission_state"]
            self.assertEqual(eps["reference_jsr_execution"], "BLOCKED")
            self.assertFalse(eps["pure_bios_execution_allowed_now"])
            self.assertFalse(eps["reference_jsr_release_eligible"])

    def test_pure_bios_observation_none(self):
        self.assertEqual(self.doc["summary"]["pure_bios_observation"], 0)
        for r in self.rows:
            self.assertEqual(r["existing_observation_evidence"]["pure_bios_observation"], "NONE")

    def test_canonical_refs_present(self):
        for r in self.rows:
            for k in ("api_slots","api_contracts","dev_implementations","reference_jsr_gate","blackbox_contracts"):
                self.assertIn(k, r["canonical_refs"])

    def test_owner_permission_note_scoped(self):
        note = self.doc["owner_permission_note"]
        self.assertIn("GRANTED", note["syscard3_pce_local_readonly_geargrafx_observation"])
        self.assertIn("reference JSR safety gate blanket allow", note["not_granted"])
        self.assertIn("genuine ABI VERIFIED promotion", note["not_granted"])


if __name__ == "__main__":
    unittest.main()
