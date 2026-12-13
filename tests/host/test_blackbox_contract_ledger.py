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

    def test_case_result_model_is_separate_from_bb_states(self):
        model = self.ledger["state_model"]["case_result_model"]
        self.assertEqual(model["states"], [
            "PASS", "FAIL", "NOT_RUN", "NOT_APPLICABLE",
            "BLOCKED_ABI", "BLOCKED_IMPLEMENTATION", "BLOCKED_ENVIRONMENT",
        ])
        self.assertEqual(set(model["manifest_required_states"]), {"PASS", "FAIL"})
        self.assertTrue(set(model["states"]).isdisjoint(BB_STATES))
        self.assertNotIn("PASS", model["ledger_accepted_states"])
        self.assertNotIn("FAIL", model["ledger_accepted_states"])

    def test_summary_counts(self):
        s = self.ledger["summary"]
        self.assertEqual(s["total"], 81)
        self.assertEqual(s["dev_impl"] + s["stub_impl"], 81)
        self.assertEqual(s["genuine_abi_verified"], 0)
        self.assertEqual(s["reference_jsr_allowed"], 0)
        self.assertFalse(s["release_eligible"])
        for state, n in s["bb_states"].items():
            self.assertEqual(n, sum(1 for r in self.slots if r["bb"]["bb_verification_state"] == state))


class TestCaseResultModelAlignment(unittest.TestCase):
    def test_promotion_keys_match_case_result_model(self):
        # R2 (#1196): the generator's promotion-key list is the single
        # source's PROMOTION_FLAGS, not a re-declaration that can drift.
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import blackbox_case_result
            import generate_blackbox_contracts
        finally:
            sys.path.pop(0)
        self.assertEqual(set(blackbox_case_result.PROMOTION_FLAGS),
                         generate_blackbox_contracts.REQUIRED_PROMOTION_KEYS)


class TestBlackboxEvidenceSchemaDoc(unittest.TestCase):
    DOC = ROOT / "docs/blackbox-evidence-schema-design.md"

    def test_case_verdict_doc_matches_seven_state_model(self):
        # R1 (#1196): the design doc must not list INCONCLUSIVE as a case
        # verdict; it is not in the #1059 seven-state model.
        text = self.DOC.read_text(encoding="utf-8")
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import blackbox_case_result
        finally:
            sys.path.pop(0)
        expected = "|".join(blackbox_case_result.CASE_RESULT_STATES)
        self.assertIn(f'"verdict": "{expected}"', text)
        self.assertNotIn("| `INCONCLUSIVE` |", text)
        self.assertNotIn("INCONCLUSIVE|", text)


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

    def _run_gen(self, ov_mutator, dev_mutator=None):
        import tempfile, shutil
        td = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, td, True)
        tmp = Path(td)
        for p in ["spec/api_slots.json","spec/dev_implementations.json","spec/api_contracts.json","spec/reference_jsr_gate.json","tools/generate_blackbox_contracts.py","tools/blackbox_case_result.py"]:
            (tmp/p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT/p, tmp/p)
        ov = load(OVERLAY)
        ov_mutator(ov)
        (tmp/"spec/blackbox_contract_overlay.json").write_text(json.dumps(ov))
        if dev_mutator:
            dev = load(DEV)
            dev_mutator(dev)
            (tmp/"spec/dev_implementations.json").write_text(json.dumps(dev))
        self._last_out = tmp / "out.json"
        r = subprocess.run([sys.executable, str(tmp/"tools/generate_blackbox_contracts.py"), "--out", str(self._last_out)],
                           cwd=tmp, capture_output=True, text=True)
        return r

    def test_invalid_state_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "bb_verification_state": "BLACKBOX_PASS"}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("invalid bb_verification_state", r.stderr + r.stdout)

    def test_verified_state_rejected_without_evidence_schema(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "bb_verification_state": "BB_DEV_BEHAVIOR_VERIFIED"}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("evidence schema", r.stderr + r.stdout)

    def test_extra_overlay_slot_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("81", dict(ov["slots"]["0"])))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("slot set mismatch", r.stderr + r.stdout)

    def test_missing_overlay_slot_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].pop("80"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("slot set mismatch", r.stderr + r.stdout)

    def test_missing_required_field_rejected(self):
        def m(ov):
            del ov["slots"]["0"]["termination"]
        r = self._run_gen(m)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("missing keys", r.stderr + r.stdout)

    def test_duplicate_canonical_id_rejected(self):
        def md(dev):
            dev["slots"].append(dict(dev["slots"][0]))
        r = self._run_gen(lambda ov: None, dev_mutator=md)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("duplicate", r.stderr + r.stdout)

    def test_overlay_schema_version_rejected(self):
        r = self._run_gen(lambda ov: ov.__setitem__("schema_version", 2))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("schema_version", r.stderr + r.stdout)

    def test_overlay_schema_id_rejected(self):
        r = self._run_gen(lambda ov: ov.__setitem__("schema", "wrong"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("schema", r.stderr + r.stdout)

    def test_overlay_extra_root_key_rejected(self):
        r = self._run_gen(lambda ov: ov.__setitem__("extra", True))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unexpected root keys", r.stderr + r.stdout)

    def test_cases_null_element_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [None]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cases", r.stderr + r.stdout)

    def test_provenance_non_string_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "provenance": [123]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("provenance", r.stderr + r.stdout)

    def test_test_selection_tags_non_string_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "test_selection_tags": [{}]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("test_selection_tags", r.stderr + r.stdout)

    def test_schema_version_bool_rejected(self):
        r = self._run_gen(lambda ov: ov.__setitem__("schema_version", True))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("schema_version", r.stderr + r.stdout)

    def test_schema_version_float_rejected(self):
        r = self._run_gen(lambda ov: ov.__setitem__("schema_version", 1.0))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("schema_version", r.stderr + r.stdout)

    def test_schema_version_string_rejected(self):
        r = self._run_gen(lambda ov: ov.__setitem__("schema_version", "1"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("schema_version", r.stderr + r.stdout)

    def test_status_field_note_type_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"],
                             "input_registers": {**ov["slots"]["0"]["input_registers"], "note": 123}}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("note", r.stderr + r.stdout)

    def test_timeout_ms_note_type_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"],
                             "timeout_ms": {**ov["slots"]["0"]["timeout_ms"], "note": []}}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("note", r.stderr + r.stdout)

    def _valid_case(self, **kw):
        c = {
            "case_id": "case-1",
            "case_schema_version": 1,
            "verdict": "NOT_RUN",
            "evidence_kind": "REPO_STATIC",
            "evidence_refs": ["spec/api_contracts.json"],
            "sanitization": {
                "no_rom_bytes": True, "no_private_paths": True,
                "no_disassembly": True, "no_nonpublic_media": True,
            },
            "promotion": {
                "genuine_abi_verified": False, "reference_jsr_execution": False,
                "reference_jsr_release_eligible": False, "release_eligible": False,
                "compatibility_claim": False,
            },
            "provenance": ["spec/api_contracts.json"],
            "note": "repo-static-evidence-only",
        }
        c.update(kw)
        return c

    def test_valid_case_accepted(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [self._valid_case()]}))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_case_invalid_verdict_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [self._valid_case(verdict="MAYBE")]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("invalid verdict", r.stderr + r.stdout)

    def test_case_missing_verdict_rejected(self):
        case = self._valid_case()
        del case["verdict"]
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("missing keys", r.stderr + r.stdout)
        self.assertNotIn("PASS", r.stderr + r.stdout)

    def test_case_null_verdict_rejected(self):
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [self._valid_case(verdict=None)]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("must be string", r.stderr + r.stdout)

    def test_case_bool_verdict_rejected(self):
        for bad in (True, False, 1, ["NOT_RUN"]):
            with self.subTest(verdict=bad):
                r = self._run_gen(lambda ov, v=bad: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [self._valid_case(verdict=v)]}))
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("must be string", r.stderr + r.stdout)

    def test_case_unknown_result_state_rejected(self):
        for bad in ("UNKNOWN", "PASSED", "INCONCLUSIVE", ""):
            with self.subTest(verdict=bad):
                r = self._run_gen(lambda ov, v=bad: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [self._valid_case(verdict=v)]}))
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("invalid verdict", r.stderr + r.stdout)

    BLOCKED_NOTES = {
        "BLOCKED_ABI": "blocked-abi",
        "BLOCKED_IMPLEMENTATION": "blocked-implementation",
        "BLOCKED_ENVIRONMENT": "blocked-environment",
    }

    def test_blocked_case_result_never_promotes_abi_jsr_or_release(self):
        for state in ("NOT_RUN", "NOT_APPLICABLE", "BLOCKED_ABI", "BLOCKED_IMPLEMENTATION", "BLOCKED_ENVIRONMENT"):
            note = self.BLOCKED_NOTES.get(state, "repo-static-evidence-only")
            with self.subTest(verdict=state):
                r = self._run_gen(lambda ov, s=state, n=note: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [self._valid_case(verdict=s, note=n)]}))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                ledger = json.loads(self._last_out.read_text(encoding="utf-8"))
                self.assertEqual(ledger["summary"]["genuine_abi_verified"], 0)
                self.assertEqual(ledger["summary"]["reference_jsr_allowed"], 0)
                self.assertFalse(ledger["summary"]["release_eligible"])
                row = ledger["slots"][0]
                self.assertFalse(row["derived"]["genuine_abi_verified"])
                self.assertEqual(row["derived"]["reference_jsr_execution"], "BLOCKED")
                self.assertFalse(row["derived"]["reference_jsr_release_eligible"])
                self.assertFalse(row["derived"]["release_eligible"])

    def test_blocked_verdict_requires_matching_note(self):
        # R2 (#1196): BLOCKED_* requires the matching blocked reason code;
        # an empty or mismatched note is rejected (acceptance: BLOCKED_ABI
        # with an empty note).
        for state, note in (("BLOCKED_ABI", ""),
                            ("BLOCKED_ABI", "blocked-environment"),
                            ("BLOCKED_IMPLEMENTATION", ""),
                            ("BLOCKED_ENVIRONMENT", "blocked-abi")):
            with self.subTest(verdict=state, note=note):
                r = self._run_gen(lambda ov, s=state, n=note: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [self._valid_case(verdict=s, note=n)]}))
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("requires note", r.stderr + r.stdout)

    def test_blocked_verdict_with_matching_note_accepted(self):
        for state, note in self.BLOCKED_NOTES.items():
            with self.subTest(verdict=state):
                r = self._run_gen(lambda ov, s=state, n=note: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [self._valid_case(verdict=s, note=n)]}))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_execution_result_verdict_rejected(self):
        for v in ("PASS", "FAIL"):
            with self.subTest(verdict=v):
                case = self._valid_case(verdict=v, evidence_kind="PURE_BIOS_OBSERVED")
                r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("execution-result verdicts", r.stderr + r.stdout)

    def test_inconclusive_outside_1059_model_rejected(self):
        # INCONCLUSIVE is a #1067 design-doc label, not one of the #1059 seven states.
        case = self._valid_case(verdict="INCONCLUSIVE", evidence_kind="PURE_BIOS_OBSERVED")
        r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("invalid verdict", r.stderr + r.stdout)

    def test_case_promotion_true_rejected(self):
        case = self._valid_case()
        case["promotion"]["genuine_abi_verified"] = True
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("must be false", r.stderr + r.stdout)

    def test_case_private_path_rejected(self):
        case = self._valid_case(evidence_refs=["/home/loach/secret.json"])
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("rejected", r.stderr + r.stdout)

    def test_case_id_private_path_rejected(self):
        case = self._valid_case(case_id="/home/loach/case")
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("rejected", r.stderr + r.stdout)

    def test_case_hash_like_token_rejected(self):
        case = self._valid_case(note="id " + "a" * 64)
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("a" * 64, r.stderr + r.stdout)

    def test_case_sanitization_false_rejected(self):
        case = self._valid_case()
        case["sanitization"]["no_rom_bytes"] = False
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("must be true", r.stderr + r.stdout)

    def test_case_unknown_key_rejected(self):
        case = self._valid_case()
        case["extra"] = "bad"
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unexpected keys", r.stderr + r.stdout)
        self.assertNotIn("extra", r.stderr + r.stdout)

    def test_pure_bios_observed_case_cannot_claim_pass(self):
        case = self._valid_case(verdict="PASS", evidence_kind="PURE_BIOS_OBSERVED", note="obs")
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("execution-result verdicts", r.stderr + r.stdout)

    def test_invalid_case_error_does_not_echo_raw_value(self):
        case = self._valid_case(verdict="PASS")
        case["verdict"] = "BAD\x00SECRET"  # not in enum; should not be echoed verbatim in a dangerous way
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("BAD\x00SECRET", r.stderr + r.stdout)

    def test_duplicate_case_id_rejected(self):
        c1 = self._valid_case(case_id="case-dup-1")
        c2 = self._valid_case(case_id="case-dup-1")
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c1, c2]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("duplicate case_id", r.stderr + r.stdout)

    def test_unhashable_verdict_rejected_controlled(self):
        case = self._valid_case()
        case["verdict"] = ["NOT_RUN"]
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("must be string", r.stderr + r.stdout)

    def test_unknown_key_does_not_echo_secret(self):
        case = self._valid_case()
        case["SYNTH_SECRET_KEY"] = "bad"
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("SYNTH_SECRET_KEY", r.stderr + r.stdout)
        self.assertIn("unexpected keys", r.stderr + r.stdout)

    def test_note_rejects_embedded_absolute_path(self):
        case = self._valid_case(note="input at /opt/example/private.bin")
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("/opt/example/private.bin", r.stderr + r.stdout)

    def test_note_rejects_secret_like_string(self):
        case = self._valid_case(note="SECRET_TEST_VALUE")
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        # rejected by safe-char/format policy (underscore/caps allowed? underscore not in allowlist) - must be rejected
        out = (r.stderr + r.stdout).lower()
        self.assertTrue("rejected" in out or "fail-closed" in out or "invalid format" in out)

    def test_evidence_ref_rejects_url(self):
        case = self._valid_case(evidence_refs=["https://example.invalid/private"])
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("example.invalid", r.stderr + r.stdout)

    def test_evidence_ref_rejects_private_path_components(self):
        for ref in ["rom/example.bin", "home/example/private.bin"]:
            with self.subTest(ref=ref):
                case = self._valid_case(evidence_refs=[ref])
                r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
                self.assertNotEqual(r.returncode, 0)

    def test_r10_04_nonexistent_repo_ref_rejected_fail_closed(self):
        # Synthetic negative control (no real non-public data): lexical shape is
        # not enough; repo-relative refs must resolve to an existing repo file.
        for ref in ["docs/customer-confidential-label.txt", "spec/does-not-exist.json"]:
            with self.subTest(ref=ref):
                case = self._valid_case(evidence_refs=[ref])
                r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("does not exist", r.stderr + r.stdout)
                self.assertNotIn("customer-confidential-label", r.stderr + r.stdout)

    def test_r10_04_nonexistent_repo_provenance_rejected_fail_closed(self):
        ref = "docs/customer-confidential-label.txt"
        case = self._valid_case(provenance=[ref])
        r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not exist", r.stderr + r.stdout)

    def test_evidence_ref_rejects_traversal(self):
        case = self._valid_case(evidence_refs=["docs/../example.md"])
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)

    def test_case_id_requires_approved_prefix(self):
        case = self._valid_case(case_id="privateid-1")
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("approved public case prefix", r.stderr + r.stdout)

    def test_hex_token_adjoining_alnum_rejected(self):
        case = self._valid_case(note="repo-static-evidence-only")
        case["evidence_refs"] = ["spec/" + "a" * 32 + ".json"]
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)

    def test_r4_01_nested_private_components_rejected(self):
        for ref in ["docs/rom/example.bin", "docs/example/private.bin"]:
            for field in ("evidence_refs", "provenance"):
                with self.subTest(ref=ref, field=field):
                    case = self._valid_case()
                    case[field] = [ref] if field == "evidence_refs" else [ref]
                    r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
                    self.assertNotEqual(r.returncode, 0)
                    self.assertNotIn(ref.split("/")[-1], r.stderr + r.stdout)

    def test_r4_01_adjoining_hex_ref_rejected(self):
        ref = "docs/z" + "a" * 32 + "z.md"
        for field in ("evidence_refs", "provenance"):
            with self.subTest(field=field):
                case = self._valid_case()
                case[field] = [ref]
                r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
                self.assertNotEqual(r.returncode, 0)
                self.assertNotIn("a" * 32, r.stderr + r.stdout)

    def test_r4_01_adjoining_hex_case_id_rejected(self):
        cid = "case-" + "b" * 32
        case = self._valid_case(case_id=cid)
        r = self._run_gen(lambda ov: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [case]}))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("b" * 32, r.stderr + r.stdout)

    def test_r4_02_trailing_newline_rejected(self):
        for ref in ["docs/example.md\n", "docs/example.md\r\n"]:
            with self.subTest(ref=repr(ref)):
                case = self._valid_case(evidence_refs=[ref])
                r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
                self.assertNotEqual(r.returncode, 0)

    def test_r4_02_trailing_slash_dot_consecutive_slash_rejected(self):
        for ref in ["docs/example.md/", "docs/example.md.", "docs//example.md"]:
            with self.subTest(ref=ref):
                case = self._valid_case(evidence_refs=[ref])
                r = self._run_gen(lambda ov, c=case: ov["slots"].__setitem__("0", {**ov["slots"]["0"], "cases": [c]}))
                self.assertNotEqual(r.returncode, 0)
