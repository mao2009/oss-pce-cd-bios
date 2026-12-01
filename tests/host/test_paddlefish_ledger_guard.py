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
* spec/dev_implementations.json is structurally consistent: 81 rows total
  whose implemented/stub partition matches the src/overrides/slot_*.s set
  (no numeric count is pinned, so a legitimate 19th DEV addition is not
  rejected for count reasons), release_eligible false, abi_verified 0.
  summary() counts must match the ledger rows, so a legitimate
  DEV_CALLABLE + owner approval is accepted (approvals are independent of
  the genuine-ABI VERIFIED axis per tools/dev_implementations.py), while
  unapproved DEV_CALLABLE, forged VERIFIED, and any release eligibility
  stay refused. Filesystem presence is informational only,
  never an ABI or approval claim.
* Negative tests: a forged "VERIFIED" string is rejected by the checker
  functions (adjudicate_claim, validate_contracts, dev.validate,
  reference_jsr_gate.validate_ledger / is_execution_permitted).
"""
import copy
import json
import logging
import unittest
import unittest.mock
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
# Informational observation only (2026-12-01, base origin/main 00b497db):
# 18 src/overrides/slot_*.s files present / 63 stubs. Never asserted; the
# DevLedgerCountsGuard pins only structural invariants (implemented + stub
# == 81, override set == ledger implemented set, sets disjoint), so a
# legitimate 19th DEV addition passes the count-structure checks.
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
    """spec/dev_implementations.json stays structurally consistent (Tier0 pin).

    No numeric count is pinned (R2-1): the guards assert only that
    implemented + stub == 81, that the src/overrides/slot_*.s set equals the
    ledger implemented set, and that the two sets are disjoint. Filesystem
    presence is informational only, not approval, not ABI verification, and
    not compatibility. Approvals are independent of the genuine-ABI VERIFIED
    axis (R3-3, per tools/dev_implementations.py): summary() counts must
    match the ledger rows, a legitimate DEV_CALLABLE + owner approval is
    accepted, while unapproved DEV_CALLABLE, forged VERIFIED, and any
    release eligibility stay refused; abi_verified stays 0.

    Informational observation (2026-12-01): 18 overrides present / 63 stubs,
    recorded here as a non-blocking log, never as an assertion.
    """

    def test_ledger_lists_81_rows_and_refuses_release(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        self.assertEqual(ledger.get("schema_version"), 1)
        self.assertIs(ledger.get("release_eligible"), False)
        entries = ledger.get("slots")
        self.assertIsInstance(entries, list)
        self.assertEqual(len(entries), EXPECTED_SLOTS)
        self.assertEqual(sorted(e.get("id") for e in entries), list(range(EXPECTED_SLOTS)))

    def test_implemented_plus_stub_totals_81_and_matches_overrides(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        override_slots = set(build_rom.overrides(ROOT))
        entries = ledger.get("slots")
        self.assertIsInstance(entries, list)
        implemented_rows = {
            e.get("id") for e in entries if e.get("implementation") is not None
        }
        stub_rows = {
            e.get("id") for e in entries if e.get("implementation") is None
        }
        # (1) implemented + stub total == 81 (no numeric pin on either part).
        self.assertEqual(len(implemented_rows) + len(stub_rows), EXPECTED_SLOTS)
        self.assertEqual(len(entries), EXPECTED_SLOTS)
        # (3) implemented/stub sets are disjoint and partition 0..80.
        self.assertEqual(implemented_rows & stub_rows, set())
        self.assertEqual(implemented_rows | stub_rows, set(range(EXPECTED_SLOTS)))
        # (2) override set (src/overrides/slot_*.s) equals ledger implemented set.
        self.assertEqual(implemented_rows, override_slots)
        # dev.summary counting is reused; only the structural total is pinned.
        summary = dev.summary(ledger, override_slots)
        self.assertEqual(
            summary.get("dev_rom_callable") + summary.get("dev_rom_unimplemented"),
            EXPECTED_SLOTS,
        )
        self.assertEqual(summary.get("dev_rom_callable"), len(implemented_rows))
        self.assertEqual(summary.get("dev_rom_unimplemented"), len(stub_rows))
        # Informational only: current split is logged, never asserted.
        logging.getLogger(__name__).info(
            "informational dev-ledger split: %d implemented / %d stubs (not pinned)",
            len(implemented_rows),
            len(stub_rows),
        )

    def test_implemented_rows_are_not_approval_or_abi_claims(self):
        """R3-3: summary-vs-ledger consistency; approvals independent of VERIFIED.

        tools/dev_implementations.py treats DEV_CALLABLE + owner approval as
        independent of the genuine-ABI VERIFIED axis, so this guard must not
        pin dev_callable_approved == 0 / owner_approved == 0 unconditionally.
        It verifies summary() matches the ledger rows, accepts a synthetic
        legitimate DEV_CALLABLE + owner approval, and still refuses unapproved
        DEV_CALLABLE, forged VERIFIED, and any release eligibility.
        """
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        override_slots = set(build_rom.overrides(ROOT))
        slots = build_rom.load_slots(SLOTS_PATH)
        summary = dev.summary(ledger, override_slots)
        # Summary-vs-ledger consistency: counts are derived, never hardcoded.
        # No unconditional 0-pin on approvals (R3-3); only the genuine-ABI
        # axis (abi_verified) and release eligibility stay pinned at 0/false.
        manual_callable = sum(
            1 for e in ledger["slots"] if e.get("state") == "DEV_CALLABLE"
        )
        manual_owner = sum(
            1
            for e in ledger["slots"]
            if isinstance(e.get("approval"), dict)
            and isinstance(e["approval"].get("approved_by"), str)
            and e["approval"]["approved_by"].strip()
            and isinstance(e["approval"].get("review_ref"), str)
            and e["approval"]["review_ref"].strip()
        )
        manual_verified = sum(
            1
            for e in ledger["slots"]
            if (e.get("abi_contract") or {}).get("status") == "VERIFIED"
        )
        self.assertEqual(summary.get("dev_callable_approved"), manual_callable)
        self.assertEqual(summary.get("owner_approved"), manual_owner)
        self.assertEqual(summary.get("abi_verified"), manual_verified)
        self.assertEqual(summary.get("abi_verified"), 0)
        self.assertIs(summary.get("release_eligible"), False)
        self.assertIs(ledger.get("release_eligible"), False)
        # Filesystem presence alone is not an approval or ABI claim: every
        # implemented row that is not DEV_CALLABLE must lack owner approval.
        implemented_ids = {
            e.get("id")
            for e in ledger["slots"]
            if e.get("implementation") is not None
        }
        self.assertGreater(len(implemented_ids), 0)
        for entry in ledger["slots"]:
            if entry.get("id") in implemented_ids and entry.get("state") != "DEV_CALLABLE":
                self.assertFalse(
                    isinstance(entry.get("approval"), dict)
                    and isinstance(entry["approval"].get("approved_by"), str)
                    and entry["approval"]["approved_by"].strip()
                    and isinstance(entry["approval"].get("review_ref"), str)
                    and entry["approval"]["review_ref"].strip(),
                    f"implemented slot {entry.get('id')} must not carry owner approval",
                )
        # Synthetic legitimate DEV_CALLABLE + owner approval is accepted
        # (independent of VERIFIED). Pick an implemented row whose recorded
        # host/real-core evidence files already exist, so only state+approval
        # change; no ledger or src/overrides file is written.
        evidences = next(
            e["id"]
            for e in ledger["slots"]
            if e.get("implementation") is not None
            and e.get("host_evidence")
            and e.get("real_core_evidence")
            and all(
                (ROOT / path).is_file()
                for path in list(e.get("host_evidence") or [])
                + list(e.get("real_core_evidence") or [])
            )
        )
        legit = copy.deepcopy(ledger)
        next(e for e in legit["slots"] if e["id"] == evidences)["state"] = "DEV_CALLABLE"
        next(e for e in legit["slots"] if e["id"] == evidences)["approval"] = {
            "approved_by": "owner",
            "review_ref": "issue-324",
        }
        self.assertEqual(
            dev.validate(legit, slots, override_slots, ROOT),
            [],
            "legitimate DEV_CALLABLE + owner approval must be accepted",
        )
        legit_summary = dev.summary(legit, override_slots)
        self.assertEqual(
            legit_summary.get("dev_callable_approved"), manual_callable + 1
        )
        self.assertEqual(legit_summary.get("owner_approved"), manual_owner + 1)
        self.assertEqual(legit_summary.get("abi_verified"), 0)
        self.assertIs(legit_summary.get("release_eligible"), False)
        # ... but the same row without approval is still refused.
        unapproved = copy.deepcopy(ledger)
        bad = next(e for e in unapproved["slots"] if e["id"] == evidences)
        bad["state"] = "DEV_CALLABLE"
        bad["approval"] = {"approved_by": None, "review_ref": None}
        self.assertTrue(
            any(
                "approved_by" in problem
                for problem in dev.validate(unapproved, slots, override_slots, ROOT)
            ),
            "unapproved DEV_CALLABLE must still be refused",
        )
        # ... forged VERIFIED on the legitimate row is still refused.
        forged_verified = copy.deepcopy(legit)
        next(e for e in forged_verified["slots"] if e["id"] == evidences)[
            "abi_contract"
        ] = {"status": "VERIFIED", "note": "forged promotion, must be refused"}
        self.assertTrue(
            any(
                "VERIFIED" in problem
                for problem in dev.validate(
                    forged_verified, slots, override_slots, ROOT
                )
            ),
            "forged VERIFIED must still be refused",
        )
        # ... and any release eligibility is still refused.
        forged_release = copy.deepcopy(legit)
        forged_release["release_eligible"] = True
        self.assertTrue(
            any(
                "release_eligible" in problem
                for problem in dev.validate(
                    forged_release, slots, override_slots, ROOT
                )
            ),
            "release_eligible true must still be refused",
        )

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

    def test_mismatched_override_ledger_is_refused(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        real_overrides = set(build_rom.overrides(ROOT))
        # Direction 1: override present on disk but ledger row lacks implementation.
        forged_missing = copy.deepcopy(ledger)
        implemented_id = next(
            e["id"] for e in forged_missing["slots"] if e.get("implementation") is not None
        )
        next(
            e for e in forged_missing["slots"] if e["id"] == implemented_id
        )["implementation"] = None
        problems = dev.validate(forged_missing, slots, real_overrides, ROOT)
        self.assertTrue(
            any("lacks an implementation" in problem for problem in problems),
            f"override/ledger mismatch must be refused, got: {problems}",
        )
        # Direction 2: ledger row claims an implementation the override set lacks.
        forged_extra = copy.deepcopy(ledger)
        stub_id = next(
            e["id"] for e in forged_extra["slots"] if e.get("implementation") is None
        )
        next(e for e in forged_extra["slots"] if e["id"] == stub_id)[
            "implementation"
        ] = {
            "source": f"src/overrides/slot_{stub_id:02X}.s",
            "license": "MIT (repository LICENSE)",
        }
        problems = dev.validate(forged_extra, slots, real_overrides, ROOT)
        self.assertTrue(
            any("claims an implementation" in problem for problem in problems),
            f"override/ledger mismatch must be refused, got: {problems}",
        )

    def test_forged_release_eligible_true_is_refused(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        forged["release_eligible"] = True
        problems = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(
            any("release_eligible" in problem for problem in problems),
            f"release_eligible true must be refused, got: {problems}",
        )

    def test_nineteenth_dev_count_progress_is_not_rejected_but_promotion_still_is(self):
        """Positive-progress simulation (R2-1): in-memory 19th DEV only.

        A deepcopy of the ledger plus a fake override set gains one stub slot;
        no ledger file or src/overrides file is written. The count-structure
        checks and dev.validate (with the single new backing file treated as
        present via mock) must accept the new split, while VERIFIED /
        unapproved DEV_CALLABLE / release_eligible promotion is still refused.
        """
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        real_overrides = set(build_rom.overrides(ROOT))
        new_id = next(
            e["id"] for e in ledger["slots"] if e.get("implementation") is None
        )
        forged = copy.deepcopy(ledger)
        next(e for e in forged["slots"] if e["id"] == new_id)["implementation"] = {
            "source": f"src/overrides/slot_{new_id:02X}.s",
            "license": "MIT (repository LICENSE)",
            "provenance": "synthetic 19th-DEV progress simulation (in-memory only)",
        }
        fake_overrides = set(real_overrides) | {new_id}
        # Count-structure checks accept the 19th DEV (no numeric pin).
        implemented = {
            e["id"] for e in forged["slots"] if e.get("implementation") is not None
        }
        stubs = {e["id"] for e in forged["slots"] if e.get("implementation") is None}
        self.assertEqual(len(implemented) + len(stubs), EXPECTED_SLOTS)
        self.assertEqual(implemented & stubs, set())
        self.assertEqual(implemented, fake_overrides)
        summary = dev.summary(forged, fake_overrides)
        self.assertEqual(
            summary.get("dev_rom_callable") + summary.get("dev_rom_unimplemented"),
            EXPECTED_SLOTS,
        )
        # The reused validator accepts the new split once the one new backing
        # file is treated as present (mocked; no filesystem writes).
        real_is_file = Path.is_file
        expected_new = ROOT / f"src/overrides/slot_{new_id:02X}.s"

        def _fake_is_file(path):
            if path == expected_new:
                return True
            return real_is_file(path)

        with unittest.mock.patch.object(Path, "is_file", _fake_is_file):
            self.assertEqual(dev.validate(forged, slots, fake_overrides, ROOT), [])
            # ... but promotion of the 19th DEV row is still refused.
            forged_verified = copy.deepcopy(forged)
            next(
                e for e in forged_verified["slots"] if e["id"] == new_id
            )["abi_contract"] = {"status": "VERIFIED", "note": "forged"}
            self.assertTrue(
                any(
                    "VERIFIED" in problem
                    for problem in dev.validate(
                        forged_verified, slots, fake_overrides, ROOT
                    )
                ),
                "19th DEV with VERIFIED must still be refused",
            )
            forged_unapproved = copy.deepcopy(forged)
            unapproved = next(
                e for e in forged_unapproved["slots"] if e["id"] == new_id
            )
            unapproved["state"] = "DEV_CALLABLE"
            unapproved["approval"] = {"approved_by": None, "review_ref": None}
            self.assertTrue(
                any(
                    "approved_by" in problem
                    for problem in dev.validate(
                        forged_unapproved, slots, fake_overrides, ROOT
                    )
                ),
                "19th DEV unapproved DEV_CALLABLE must still be refused",
            )
            forged_release = copy.deepcopy(forged)
            forged_release["release_eligible"] = True
            self.assertTrue(
                any(
                    "release_eligible" in problem
                    for problem in dev.validate(
                        forged_release, slots, fake_overrides, ROOT
                    )
                ),
                "19th DEV with release_eligible true must still be refused",
            )


if __name__ == "__main__":
    unittest.main()
