"""Issue #1055: blackbox contract ledger guards.

Host-only, deterministic. Validates that the 81-row blackbox contract ledger is
generated from canonical ledgers + BB overlay, stays fail-closed, and does not
promote genuine ABI/JSR/release eligibility.
"""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SLOTS = ROOT / "spec/api_slots.json"
DEV = ROOT / "spec/dev_implementations.json"
CONTRACTS = ROOT / "spec/api_contracts.json"
JSR = ROOT / "spec/reference_jsr_gate.json"
OVERLAY = ROOT / "spec/blackbox_contract_overlay.json"
LEDGER = ROOT / "spec/blackbox_contracts.json"
GEN = ROOT / "tools/generate_blackbox_contracts.py"

BB_STATES = {
    "BB_UNTESTED",
    "BB_CONTRACT_DEFINED",
    "BB_DEV_BEHAVIOR_VERIFIED",
    "BB_SYNTHETIC_VERIFIED",
    "BB_STUB_STOP_VERIFIED",
    "BB_BLOCKED_ABI",
    "BB_BLOCKED_DEPENDENCY",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


class TestBlackboxLedgerGeneration(unittest.TestCase):
    def test_generator_check_mode(self):
        r = subprocess.run([sys.executable, str(GEN), "--check"], cwd=ROOT,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_deterministic_output(self):
        a = load(LEDGER)
        r = subprocess.run([sys.executable, str(GEN), "--out", "/dev/stdout"], cwd=ROOT,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        b = json.loads(r.stdout)
        self.assertEqual(a, b)


class TestBlackboxLedgerStructure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = load(LEDGER)
        cls.slots = cls.ledger["slots"]
        cls.by_id = {r["derived"]["slot"]: r for r in cls.slots}

    def test_81_rows_in_order(self):
        self.assertEqual(len(self.slots), 81)
        self.assertEqual([r["derived"]["slot"] for r in self.slots], list(range(81)))

    def test_no_duplicate_ids(self):
        ids = [r["derived"]["slot"] for r in self.slots]
        self.assertEqual(len(ids), len(set(ids)))

    def test_required_derived_fields(self):
        for r in self.slots:
            d = r["derived"]
            for k in ("slot", "slot_hex", "candidate_name", "candidate_entry",
                      "dev_impl_class", "dev_impl_state", "reference_jsr_execution",
                      "reference_jsr_release_eligible", "genuine_abi_verified",
                      "release_eligible"):
                self.assertIn(k, d)

    def test_required_bb_fields(self):
        for r in self.slots:
            b = r["bb"]
            for k in ("bb_verification_state", "input_registers", "output_registers",
                      "memory_io", "allowed_side_effects", "forbidden_side_effects",
                      "initial_state", "termination", "timeout_ms", "fixture_kind",
                      "execution_environment", "contract_under_test", "provenance",
                      "test_selection_tags", "execution_cost", "blocked_reason", "cases"):
                self.assertIn(k, b)

    def test_bb_states_valid(self):
        for r in self.slots:
            self.assertIn(r["bb"]["bb_verification_state"], BB_STATES)

    def test_summary_counts(self):
        s = self.ledger["summary"]
        self.assertEqual(s["total"], 81)
        self.assertEqual(s["dev_impl"] + s["stub_impl"], 81)
        self.assertEqual(s["genuine_abi_verified"], 0)
        self.assertEqual(s["reference_jsr_allowed"], 0)
        self.assertFalse(s["release_eligible"])
        for state, n in s["bb_states"].items():
            self.assertEqual(n, sum(1 for r in self.slots if r["bb"]["bb_verification_state"] == state))


class TestBlackboxLedgerCanonicalConsistency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = load(LEDGER)
        cls.api = {s["id"]: s for s in load(SLOTS)["slots"]}
        cls.dev = {s["id"]: s for s in load(DEV)["slots"]}
        cls.contracts = {a["slot"]: a for a in load(CONTRACTS)["apis"]}
        cls.jsr = load(JSR)["slots"]

    def test_derived_matches_canonical(self):
        for r in self.ledger["slots"]:
            sid = r["derived"]["slot"]
            self.assertEqual(r["derived"]["candidate_name"], self.api[sid]["candidate_name"])
            self.assertEqual(r["derived"]["candidate_entry"], f"0xE{sid*3:03X}")
            has_impl = self.dev[sid].get("implementation") is not None
            self.assertEqual(r["derived"]["dev_impl_class"], "DEV" if has_impl else "STUB")
            self.assertEqual(r["derived"]["dev_impl_state"], self.dev[sid]["state"])
            j = self.jsr.get(str(sid))
            expected_exec = (j or {}).get("execution", "BLOCKED")
            self.assertEqual(r["derived"]["reference_jsr_execution"], expected_exec)
            self.assertFalse(r["derived"]["genuine_abi_verified"])
            self.assertFalse(r["derived"]["release_eligible"])

    def test_safety_invariants_not_promoted(self):
        for r in self.ledger["slots"]:
            d = r["derived"]
            self.assertFalse(d["genuine_abi_verified"])
            self.assertFalse(d["release_eligible"])
            self.assertEqual(d["reference_jsr_execution"], "BLOCKED")
            self.assertFalse(d["reference_jsr_release_eligible"])
            self.assertEqual(d["dev_impl_state"], "NOT_READY")


class TestBlackboxLedgerOverlay(unittest.TestCase):
    def test_overlay_has_81_slots(self):
        ov = load(OVERLAY)
        self.assertEqual(len(ov["slots"]), 81)
        self.assertEqual(sorted(int(k) for k in ov["slots"]), list(range(81)))

    def test_overlay_only_bb_specific(self):
        # Overlay must not contain canonical-derived keys that belong to generated ledger.
        forbidden = {"candidate_name", "candidate_entry", "dev_impl_class",
                     "reference_jsr_execution", "genuine_abi_verified", "release_eligible"}
        ov = load(OVERLAY)
        for k, v in ov["slots"].items():
            self.assertTrue(forbidden.isdisjoint(v.keys()), f"slot {k} duplicates derived keys")

    def test_invalid_state_rejected(self):
        import tempfile, os, shutil
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # copy needed files
            for p in ["spec/api_slots.json","spec/dev_implementations.json","spec/api_contracts.json","spec/reference_jsr_gate.json","tools/generate_blackbox_contracts.py"]:
                (tmp/p).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT/p, tmp/p)
            ov = load(OVERLAY)
            ov["slots"]["0"]["bb_verification_state"] = "BLACKBOX_PASS"  # old/invalid for BB ledger
            (tmp/"spec/blackbox_contract_overlay.json").write_text(json.dumps(ov))
            r = subprocess.run([sys.executable, str(tmp/"tools/generate_blackbox_contracts.py"), "--out", str(tmp/"out.json")],
                               cwd=tmp, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("invalid bb_verification_state", r.stderr + r.stdout)
