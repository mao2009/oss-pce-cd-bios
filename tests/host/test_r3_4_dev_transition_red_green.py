"""R3-4 RED->GREEN mutation tests for canonical DEV transition guards.

These tests drive the ACTUAL assertion helpers in the five changed files with
staged in-memory rows. They are not standalone re-implementations.
"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "host"))

import build_rom
import tools.contracts as contracts
import tools.dev_implementations as dev

import test_paddlefish_buram_zero as buram_zero
import test_paddlefish_ex_display as ex_display
import test_paddlefish_ext_zero as ext_zero
import test_paddlefish_math_oracle as math_oracle
import test_paddlefish_setmeta as setmeta

DEV_LEDGER_PATH = ROOT / "spec" / "dev_implementations.json"
CONTRACTS_PATH = ROOT / "spec" / "api_contracts.json"
SLOTS_PATH = ROOT / "spec" / "api_slots.json"


def _base_dev_entry(slot_id, *, implemented=False, state="NOT_READY"):
    entry = {
        "id": slot_id,
        "candidate_name": None,
        "state": state,
        "abi_contract": {"status": "UNKNOWN"},
        "implementation": None,
        "approval": {"approved_by": None, "review_ref": None},
        "host_evidence": [],
        "real_core_evidence": [],
    }
    # Fill candidate name from ledger template
    ledger = dev.load_ledger(DEV_LEDGER_PATH)
    for e in ledger["slots"]:
        if e.get("id") == slot_id:
            entry["candidate_name"] = e.get("candidate_name")
            break
    if implemented:
        entry["implementation"] = {
            "source": "src/overrides/slot_%02X.s" % slot_id,
            "license": "project",
        }
    return entry


class R34DevTransitionRedGreenTests(unittest.TestCase):
    def test_setmeta_helper_positive_and_negative(self):
        helper = setmeta.scoped_implementation_problems
        def make_by_id(target_id, entry):
            out = {}
            for sid in setmeta.SCOPED_IDS:
                if sid == target_id:
                    out[sid] = entry
                else:
                    e = _base_dev_entry(sid, implemented=False)
                    e["candidate_name"] = None
                    # candidate names from ledger
                    led = dev.load_ledger(DEV_LEDGER_PATH)
                    for row in led["slots"]:
                        if row["id"] == sid:
                            e["candidate_name"] = row["candidate_name"]
                    out[sid] = e
            return out
        # Positive: unimplemented NOT_READY
        by_id = make_by_id(0x38, _base_dev_entry(0x38, implemented=False))
        # fix candidate name
        for row in dev.load_ledger(DEV_LEDGER_PATH)["slots"]:
            if row["id"] == 0x38:
                by_id[0x38]["candidate_name"] = row["candidate_name"]
        self.assertEqual(helper(by_id, set()), [])
        # implemented unapproved
        e = _base_dev_entry(0x38, implemented=True, state="NOT_READY")
        for row in dev.load_ledger(DEV_LEDGER_PATH)["slots"]:
            if row["id"] == 0x38:
                e["candidate_name"] = row["candidate_name"]
        by_id = make_by_id(0x38, e)
        self.assertEqual(helper(by_id, {0x38}), [])
        # +host evidence (still unapproved NOT_READY)
        e["host_evidence"] = ["docs/api-inventory.md"]
        self.assertEqual(helper(by_id, {0x38}), [])
        # +real-core unapproved
        e["real_core_evidence"] = ["docs/api-inventory.md"]
        self.assertEqual(helper(by_id, {0x38}), [])
        # approved DEV_CALLABLE full evidence
        e["state"] = "DEV_CALLABLE"
        e["approval"] = {"approved_by": "owner", "review_ref": "PR"}
        self.assertEqual(helper(by_id, {0x38}), [])
        # Negative: forged VERIFIED
        forged = copy.deepcopy(e)
        forged["abi_contract"] = {"status": "VERIFIED"}
        self.assertTrue(helper(make_by_id(0x38, forged), {0x38}))
        # missing approval
        noapp = copy.deepcopy(e)
        noapp["approval"] = {"approved_by": None, "review_ref": None}
        noapp["state"] = "DEV_CALLABLE"
        self.assertTrue(helper(make_by_id(0x38, noapp), {0x38}))
        # missing host evidence
        nohost = copy.deepcopy(e)
        nohost["host_evidence"] = []
        self.assertTrue(helper(make_by_id(0x38, nohost), {0x38}))
        # missing real-core evidence
        noreal = copy.deepcopy(e)
        noreal["real_core_evidence"] = []
        self.assertTrue(helper(make_by_id(0x38, noreal), {0x38}))
        # ledger/impl mismatch
        mismatch = copy.deepcopy(_base_dev_entry(0x38, implemented=False))
        self.assertTrue(helper(make_by_id(0x38, mismatch), {0x38}))

    def test_buram_helper_positive_and_negative(self):
        helper = buram_zero._assert_scoped_row_allows_zero_or_dev
        tc = self
        # unimplemented NOT_READY (zero stub)
        e0 = _base_dev_entry(0x1A, implemented=False)
        e0["candidate_name"] = buram_zero.SCOPED_NAMES[0x1A]
        helper(tc, e0, 0x1A, set())
        # DEV_CALLABLE row with missing evidence -> raises (approval present)
        devrow = _base_dev_entry(0x1A, implemented=False, state="DEV_CALLABLE")
        devrow["candidate_name"] = buram_zero.SCOPED_NAMES[0x1A]
        devrow["approval"] = {"approved_by": "owner", "review_ref": "PR"}
        devrow["host_evidence"] = []
        devrow["real_core_evidence"] = ["docs/api-inventory.md"]
        with self.assertRaises(AssertionError):
            helper(tc, devrow, 0x1A, set())
        # Negative missing approval raises
        bad = copy.deepcopy(devrow)
        bad["approval"] = {"approved_by": None, "review_ref": None}
        bad["host_evidence"] = ["docs/api-inventory.md"]
        with self.assertRaises(AssertionError):
            helper(tc, bad, 0x1A, set())

    def test_ex_display_helper_positive_and_negative(self):
        helper = ex_display.display_slot_problems
        # unimplemented
        e0 = _base_dev_entry(0x2E, implemented=False)
        self.assertEqual(helper(e0, False), [])
        # implemented unapproved
        e1 = _base_dev_entry(0x2E, implemented=True, state="NOT_READY")
        e1["abi_contract"] = {"status": "PROJECT_SPEC_ONLY", "note": "n"}
        self.assertEqual(helper(e1, True), [])
        # +evidence still NOT_READY allowed (approval null)
        e1["host_evidence"] = ["docs/api-inventory.md"]
        e1["real_core_evidence"] = ["docs/api-inventory.md"]
        self.assertEqual(helper(e1, True), [])
        # approved DEV_CALLABLE
        e1["state"] = "DEV_CALLABLE"
        e1["approval"] = {"approved_by": "owner", "review_ref": "PR"}
        self.assertEqual(helper(e1, True), [])
        # Negative forged VERIFIED
        fv = copy.deepcopy(e1)
        fv["abi_contract"]["status"] = "VERIFIED"
        self.assertTrue(helper(fv, True))
        # missing approval for DEV_CALLABLE
        ma = copy.deepcopy(e1)
        ma["approval"] = {"approved_by": None, "review_ref": None}
        self.assertTrue(helper(ma, True))
        # missing evidence for DEV_CALLABLE
        me = copy.deepcopy(e1)
        me["host_evidence"] = []
        self.assertTrue(helper(me, True))

    def test_ext_zero_frozen_slot_lift_fails(self):
        # frozen slot 0x50 must remain blocked
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        dev_map = {e["id"]: e for e in ledger["slots"]}
        contracts_data = json.loads(CONTRACTS_PATH.read_text())
        # find contract entry for 0x50
        api = contracts_data["apis"][0x50]
        inv_text = (ROOT / "docs" / "api-inventory.md").read_text()
        self.assertTrue(ext_zero._slot50_blocks_implementation(api, dev_map[0x50], inv_text))
        # lift attempt: mark DEV_CALLABLE/impl -> should no longer block
        lifted_dev = copy.deepcopy(dev_map[0x50])
        lifted_dev["state"] = "DEV_CALLABLE"
        lifted_dev["implementation"] = {"source": "src/overrides/slot_50.s", "license": "x"}
        self.assertFalse(ext_zero._slot50_blocks_implementation(api, lifted_dev, inv_text))

    def test_math_oracle_helper_negative_controls(self):
        inst = math_oracle.MathAbiBlockedLedgerTests()
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        # DEV slot blocked helper allows callable now; forged VERIFIED abi should still be caught by api helper
        contracts_data = json.loads(CONTRACTS_PATH.read_text())
        # missing approval handled by state branch; call _assert_dev_slot_blocked with allow_callable False on DEV_CALLABLE row should fail
        # Build a forged ledger row
        by_id = {e["id"]: e for e in ledger["slots"]}
        # Use slot 71 (DEV_ATNI) which is NOT_READY; attempt elevation
        forged_ledger = copy.deepcopy(ledger)
        fentry = next(e for e in forged_ledger["slots"] if e["id"] == 71)
        fentry["state"] = "DEV_CALLABLE"
        fentry["approval"] = {"approved_by": "owner", "review_ref": "PR"}
        fentry["implementation"] = {"source": "src/overrides/slot_47.s", "license": "x"}
        fentry["host_evidence"] = ["docs/api-inventory.md"]
        fentry["real_core_evidence"] = ["docs/api-inventory.md"]
        # Should not raise? helper with allow_callable True passes; with False expects NOT_READY -> fail
        with self.assertRaises(AssertionError):
            inst._assert_dev_slot_blocked(forged_ledger, 71, {"UNKNOWN"}, allow_callable=False)

    def test_sourced_hypothesis_passes_adjudication(self):
        data = json.loads(CONTRACTS_PATH.read_text())
        src_kinds = ext_zero._source_kinds(data)
        # Use slot 0 claim
        claim = data["apis"][0]["contract"]["returns"]
        # Ensure HYPOTHESIS sourced passes
        ext_zero._assert_contract_claim_consistent(self, claim, src_kinds, 0, "returns")

    def test_release_gate_elevation_refused(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        forged["release_eligible"] = True
        probs = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(any("release_eligible" in p for p in probs))

    def test_nonexistent_evidence_path_refused(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        # find a DEV_CALLABLE row if any else make one
        target = next((e for e in forged["slots"] if e.get("state") == "DEV_CALLABLE"), None)
        if target is None:
            target = next(e for e in forged["slots"] if e.get("id") == 0x3A)
            target["state"] = "DEV_CALLABLE"
            target["approval"] = {"approved_by": "o", "review_ref": "r"}
            target["implementation"] = {"source": "src/overrides/slot_3A.s", "license": "x"}
            target["host_evidence"] = ["nope/missing.md"]
            target["real_core_evidence"] = ["docs/api-inventory.md"]
        target["host_evidence"] = ["nope/missing.md"]
        probs = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(any("missing" in p or "file missing" in p for p in probs))

    def test_invalid_ref_path_and_forged_verified_refused(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        target = next(e for e in forged["slots"] if e.get("id") == 0x3A)
        target["abi_contract"] = {"status": "VERIFIED", "note": "forged promotion"}
        probs = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(any("VERIFIED" in p for p in probs))

    def test_setmeta_actual_assertion_allows_staged_evidence_for_impl_not_ready(self):
        # R4: exercise the CHANGED assertion path, not only the helper.
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        forged = copy.deepcopy(ledger)
        # Pick a scoped implemented NOT_READY row if present; otherwise fabricate.
        target = None
        for e in forged["slots"]:
            if e["id"] in setmeta.SCOPED_IDS and e.get("implementation") is not None:
                target = e
                break
        if target is None:
            target = next(e for e in forged["slots"] if e["id"] in setmeta.SCOPED_IDS)
            target["implementation"] = {"source": f"src/overrides/slot_{target['id']:02X}.s", "license": "x"}
        target["state"] = "NOT_READY"
        target.setdefault("approval", {})
        target["approval"]["approved_by"] = None
        target["approval"]["review_ref"] = None
        target["real_core_evidence"] = ["docs/api-inventory.md"]
        target["host_evidence"] = ["docs/api-inventory.md"]
        tc = setmeta.NoHardwareClaimTest("test_scoped_real_core_evidence_stays_empty_for_stubs")
        with unittest.mock.patch.object(setmeta.dev, "load_ledger", return_value=forged):
            # New assertion: implemented NOT_READY may carry staged evidence.
            tc.test_scoped_real_core_evidence_stays_empty_for_stubs()

    def test_setmeta_actual_assertion_rejects_stub_evidence(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        forged = copy.deepcopy(ledger)
        target = next((e for e in forged["slots"] if e["id"] in setmeta.SCOPED_IDS
                       and e.get("implementation") is None), None)
        if target is None:
            target = next(e for e in forged["slots"] if e["id"] in setmeta.SCOPED_IDS)
            target["implementation"] = None
        target["real_core_evidence"] = ["docs/api-inventory.md"]
        tc = setmeta.NoHardwareClaimTest("test_scoped_real_core_evidence_stays_empty_for_stubs")
        with unittest.mock.patch.object(setmeta.dev, "load_ledger", return_value=forged):
            with self.assertRaises(AssertionError):
                tc.test_scoped_real_core_evidence_stays_empty_for_stubs()

    def test_ex_display_actual_assertion_allows_dev_callable_with_approval(self):
        # R4: exercise changed assertion path in ex_display.
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        forged = copy.deepcopy(ledger)
        target_id = next(iter(ex_display.COMMITTED_DEV_IDS))
        target = next(e for e in forged["slots"] if e["id"] == target_id)
        target["state"] = "DEV_CALLABLE"
        target["approval"] = {"approved_by": "owner", "review_ref": "PR"}
        target["host_evidence"] = ["docs/api-inventory.md"]
        target["real_core_evidence"] = ["docs/api-inventory.md"]
        tc = ex_display.ScopedLedgerPinTest("test_dev_rows_are_not_ready_without_owner_approval")
        with unittest.mock.patch.object(ex_display.dev, "load_ledger", return_value=forged), \
             unittest.mock.patch.object(ex_display.build_rom, "overrides", return_value=set()):
            tc.test_dev_rows_are_not_ready_without_owner_approval()


    def test_buram_actual_assertion_allows_hypothesis(self):
        # R2-2: exercise changed assertion in buram_zero.
        contracts = json.loads((ROOT / "spec" / "api_contracts.json").read_text())
        for api in contracts["apis"]:
            if api["slot"] in buram_zero.SCOPED_IDS:
                for f in ("arguments", "returns", "clobbered", "preserved",
                          "stack", "mpr", "ram", "flags", "irq", "errors", "synchronization"):
                    api["contract"][f]["status"] = "HYPOTHESIS"
        tc = buram_zero.NoVerifiedPromotionTest("test_scoped_contract_fields_stay_unknown")
        with unittest.mock.patch.object(buram_zero, "_load_json",
                                         side_effect=lambda p: contracts if p == buram_zero.CONTRACTS_PATH else json.loads(Path(p).read_text())):
            tc.test_scoped_contract_fields_stay_unknown()

    def test_buram_actual_assertion_rejects_verified(self):
        contracts = json.loads((ROOT / "spec" / "api_contracts.json").read_text())
        target = next(a for a in contracts["apis"] if a["slot"] in buram_zero.SCOPED_IDS)
        target["contract"]["returns"]["status"] = "VERIFIED"
        tc = buram_zero.NoVerifiedPromotionTest("test_scoped_contract_fields_stay_unknown")
        with unittest.mock.patch.object(buram_zero, "_load_json",
                                         side_effect=lambda p: contracts if p == buram_zero.CONTRACTS_PATH else json.loads(Path(p).read_text())):
            with self.assertRaises(AssertionError):
                tc.test_scoped_contract_fields_stay_unknown()

    def test_ext_zero_actual_assertion_allows_dev_callable_nonfrozen(self):
        # R2-2: exercise changed assertion in ext_zero.
        contracts_map = ext_zero.load_contract_map()
        dev_map, ledger = ext_zero.load_dev_map()
        forged_dev = copy.deepcopy(dev_map)
        forged_ledger = copy.deepcopy(ledger)
        # pick a non-frozen target slot that exists in TARGETS
        target = next(s for s in ext_zero.TARGETS if s != ext_zero.FROZEN_SLOT)
        forged_dev[target]["state"] = "DEV_CALLABLE"
        forged_dev[target]["abi_contract"] = dict(forged_dev[target].get("abi_contract") or {}, status="PROJECT_SPEC_ONLY")
        forged_dev[target]["approval"] = {"approved_by": "owner", "review_ref": "PR"}
        forged_dev[target]["host_evidence"] = ["docs/api-inventory.md"]
        forged_dev[target]["real_core_evidence"] = ["docs/api-inventory.md"]
        tc = ext_zero.VerifiedPromotionForbiddenTests("test_committed_ledgers_hold_no_verified_or_callable_row")
        with unittest.mock.patch.object(ext_zero, "load_contract_map", return_value=contracts_map), \
             unittest.mock.patch.object(ext_zero, "load_dev_map", return_value=(forged_dev, forged_ledger)):
            tc.test_committed_ledgers_hold_no_verified_or_callable_row()

    def test_ext_zero_actual_assertion_rejects_frozen_dev_callable(self):
        contracts_map = ext_zero.load_contract_map()
        dev_map, ledger = ext_zero.load_dev_map()
        forged_dev = copy.deepcopy(dev_map)
        forged_ledger = copy.deepcopy(ledger)
        forged_dev[ext_zero.FROZEN_SLOT]["state"] = "DEV_CALLABLE"
        tc = ext_zero.VerifiedPromotionForbiddenTests("test_committed_ledgers_hold_no_verified_or_callable_row")
        with unittest.mock.patch.object(ext_zero, "load_contract_map", return_value=contracts_map), \
             unittest.mock.patch.object(ext_zero, "load_dev_map", return_value=(forged_dev, forged_ledger)):
            with self.assertRaises(AssertionError):
                tc.test_committed_ledgers_hold_no_verified_or_callable_row()

    def test_math_oracle_actual_assertion_allows_callable_with_evidence(self):
        # R2-2: exercise changed _assert_dev_slot_blocked allow_callable path.
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        forged = copy.deepcopy(ledger)
        target = next(e for e in forged["slots"] if e.get("id") in math_oracle.MathAbiBlockedLedgerTests.DEV_MUL_IDS)
        target["state"] = "DEV_CALLABLE"
        target["approval"] = {"approved_by": "owner", "review_ref": "PR"}
        target["host_evidence"] = ["docs/api-inventory.md"]
        target["real_core_evidence"] = ["docs/api-inventory.md"]
        tc = math_oracle.MathAbiBlockedLedgerTests("test_mul_register_abi_is_blocked")
        tc._assert_dev_slot_blocked(forged, target["id"], {"PROJECT_SPEC_ONLY"}, allow_callable=True)

    def test_math_oracle_actual_assertion_rejects_callable_without_approval(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        forged = copy.deepcopy(ledger)
        target = next(e for e in forged["slots"] if e.get("id") in math_oracle.MathAbiBlockedLedgerTests.DEV_MUL_IDS)
        target["state"] = "DEV_CALLABLE"
        target["approval"] = {"approved_by": None, "review_ref": None}
        target["host_evidence"] = ["docs/api-inventory.md"]
        target["real_core_evidence"] = ["docs/api-inventory.md"]
        tc = math_oracle.MathAbiBlockedLedgerTests("test_mul_register_abi_is_blocked")
        with self.assertRaises(AssertionError):
            tc._assert_dev_slot_blocked(forged, target["id"], {"PROJECT_SPEC_ONLY"}, allow_callable=True)


if __name__ == "__main__":
    unittest.main()
