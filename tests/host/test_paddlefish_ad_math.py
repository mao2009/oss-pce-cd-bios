"""Wave3 W6 (writer, isolated): ADPCM slot guards ($10-$17 refusal) + MATH div-zero safety.

Host-only Tier1. No ROM, no emulator, no build, no merge, no reference JSR,
no commercial-media access. This file pins the following and nothing else:

- Slots $10-$17 (decimal 16-23: AD_RESET/AD_TRANS/AD_READ/AD_WRITE/AD_PLAY/
  AD_CPLAY/AD_STOP/AD_STAT) refuse release: top-level
  spec/dev_implementations.json ``release_eligible`` is present and exactly
  ``False``; every AD row keeps its required keys (absence is an error,
  never success), stays unapproved (NOT_READY with null approval, or a
  fully-evidenced DEV_CALLABLE / reasoned BLOCKED as legitimate progress),
  keeps abi UNKNOWN/PROJECT_SPEC_ONLY (never VERIFIED), and never smuggles
  per-slot ``release_eligible=True``. The canonical refusal is
  ``tools/dev_implementations.validate`` (top-level must be false) plus the
  ``tools/build_rom.release_gate`` BLOCKED refusal; forged ``True`` is a
  detected problem, never a pass.
- Contract pins allow legitimate progress (HYPOTHESIS with sources +
  confidence SOURCE_SUPPORTED, or reasoned BLOCKED with value/confidence
  UNKNOWN and no sources required, per canonical adjudicate_claim) while
  refusing forged promotion (VERIFIED/OBSERVED or HYPOTHESIS without
  sources/confidence). Strict ``== UNKNOWN`` pins were
  over-fixation: they would fail a legitimate sourced update.
- Existing host judges (tools/adreset_fixture.py, tools/ad_trans_fixture.py)
  keep their fail-closed verdicts: BLOCKED for malformed input, REJECTED for
  out-of-scope/unauthorized requests, FAIL for mutated observations. The best
  synthetic verdict (MODEL_OK / model PASS) is never a callee PASS.
- MATH divide-by-zero is must-be-refused by a pure-python oracle defined in
  THIS file (independent of tools/ models). The tools/ div models encode a
  project-internal contract (MA_DIV16U: q=$FFFF on div-zero; MA_DIV16S: q=0,
  r=dividend, C=1), not the reference System Card ABI.
- MATH multiply boundaries (0/1/255/256/65535) cross-checked against plain
  Python integer arithmetic.

Not a System Card BIOS compatibility claim. UNKNOWN means unmeasured.
"""

import copy
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import sys

sys.path.insert(0, str(ROOT / "tools"))
import ad_trans_fixture as adtrans  # noqa: E402
import adreset_fixture as adreset  # noqa: E402
import build_rom as buildrom  # noqa: E402
import dev_implementations as devledger  # noqa: E402
import ma_div16s_model as div16s  # noqa: E402
import ma_div16u_model as div16u  # noqa: E402
import ma_mul8s_model as mul8s  # noqa: E402
import ma_mul16s_model as mul16s  # noqa: E402
import ma_mul16u_abi_model as mul16u  # noqa: E402
from build_rom import load_slots as build_load_slots  # noqa: E402
from build_rom import overrides as build_overrides  # noqa: E402


# ---------------------------------------------------------------------------
# Pure-python oracles (independent of tools/ models; plain int arithmetic).
# ---------------------------------------------------------------------------

def must_refuse_div_zero(divisor):
    """Tier1 gate: any divide step with divisor == 0 must be refused.

    Exact-int only: bool is a subclass of int, so True/False are not valid
    divisors and must also be refused rather than coerced.
    """
    if type(divisor) is not int:
        return True
    return divisor == 0


def py_mul16u(a, b):
    """Unsigned 16x16 -> 32-bit product (plain Python ints)."""
    return ((a & 0xFFFF) * (b & 0xFFFF)) & 0xFFFFFFFF


def py_mul16s(a, b):
    """Signed 16x16 -> 32-bit two's-complement product (plain Python ints)."""
    sa = (a & 0xFFFF) - 0x10000 if a & 0x8000 else a & 0xFFFF
    sb = (b & 0xFFFF) - 0x10000 if b & 0x8000 else b & 0xFFFF
    return (sa * sb) & 0xFFFFFFFF


AD_SLOTS = (
    (0x10, "AD_RESET"),
    (0x11, "AD_TRANS"),
    (0x12, "AD_READ"),
    (0x13, "AD_WRITE"),
    (0x14, "AD_PLAY"),
    (0x15, "AD_CPLAY"),
    (0x16, "AD_STOP"),
    (0x17, "AD_STAT"),
)

MUL_BOUNDARY = (0, 1, 255, 256, 65535)

# Contract pins allow legitimate sourced progress (HYPOTHESIS with sources +
# confidence SOURCE_SUPPORTED, or reasoned BLOCKED with value/confidence
# UNKNOWN and no sources required, matching canonical
# tools/contracts.py::adjudicate_claim) while refusing forged promotion.
# VERIFIED/OBSERVED can only come from an executed
# reference callee (verification is NOT_RUN for every slot), so they are
# always refused here.
ALLOWED_AD_CONTRACT_STATUS = frozenset({"UNKNOWN", "HYPOTHESIS", "BLOCKED"})
FORBIDDEN_AD_PROMOTION = frozenset({"VERIFIED", "OBSERVED"})
# Reference-BIOS-axis value tokens refused wherever a value/status is read
# (parity with sibling AD-guard suites): VERIFIED alone is not enough.
FORBIDDEN_AD_VALUE_TOKENS = frozenset({"VERIFIED", "OBSERVED", "DEV_CALLABLE", "PASS"})
# DEV ledger: NOT_READY is the current refusal state; DEV_CALLABLE (with full
# owner approval + evidence + implementation) and BLOCKED (with reason) are
# legitimate limited-DEV progress. abi PROJECT_SPEC_ONLY is legitimate
# project-spec work; VERIFIED is the reference-BIOS axis and is refused.
ALLOWED_AD_DEV_STATE = frozenset({"NOT_READY", "DEV_CALLABLE", "BLOCKED"})
ALLOWED_AD_ABI_STATUS = frozenset({"UNKNOWN", "PROJECT_SPEC_ONLY"})
REQUIRED_AD_DEV_KEYS = frozenset({
    "id", "candidate_name", "state", "abi_contract",
    "implementation", "host_evidence", "real_core_evidence", "approval",
})


def load_dev_doc():
    return json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))


def _contains_forbidden_token(obj):
    """True when any string leaf under obj equals a refused value token."""
    if isinstance(obj, str):
        return obj in FORBIDDEN_AD_VALUE_TOKENS
    if isinstance(obj, dict):
        return any(_contains_forbidden_token(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_contains_forbidden_token(v) for v in obj)
    return False


def _canonical_dev_problems(doc, slot_id):
    """Problems canonical dev_implementations.validate reports for this slot.

    ad_release_problems stays fail-closed: anything the canonical ledger
    validator rejects (missing DEV ROM implementation, absent evidence files,
    BLOCKED-with-implementation, ...) must not pass here. An unavailable
    validator is itself a problem, never a pass.
    """
    try:
        canonical = devledger.validate(doc, build_load_slots(), set(build_overrides()))
    except Exception as exc:  # noqa: BLE001
        return [f"slot {slot_id:02X}: canonical dev validator unavailable ({exc}); refusing pass"]
    prefix = f"slot {slot_id}:"
    return [f"canonical dev ledger refuses: {p}" for p in canonical if p.startswith(prefix)]


def ad_release_problems(doc):
    """Fail-closed refusal check for AD slots $10-$17 (pure, in-memory).

    Returns [] only for the correct refusal state; any missing required
    field (absence = error, never success) or forged ``release_eligible``
    promotion is a problem. Per-slot ``release_eligible`` is correctly
    absent today: only a present-and-True value is a problem there, while
    the top-level key must always be present and exactly False.
    """
    problems = []
    if not isinstance(doc, dict):
        return ["ledger must be a JSON object"]
    if "release_eligible" not in doc:
        problems.append("top-level release_eligible missing (absence is an error, never success)")
    elif doc["release_eligible"] is not False:
        problems.append("top-level release_eligible must be exactly False (forged True refused)")
    raw = doc.get("slots")
    if not isinstance(raw, list):
        return problems + ["slots must be a list"]
    by_id = {e.get("id"): e for e in raw if isinstance(e, dict)}
    for slot_id, name in AD_SLOTS:
        label = f"slot {slot_id:02X}"
        if slot_id not in by_id:
            problems.append(f"{label}: missing from ledger (absence is an error)")
            continue
        row = by_id[slot_id]
        for key in sorted(REQUIRED_AD_DEV_KEYS):
            if key not in row:
                problems.append(f"{label}: required key {key!r} missing (absence is an error)")
        if row.get("candidate_name") != name:
            problems.append(f"{label}: candidate_name {row.get('candidate_name')!r} != {name!r}")
        state = row.get("state")
        if state not in ALLOWED_AD_DEV_STATE:
            problems.append(f"{label}: state {state!r} is not a refusal/progress state")
            continue
        abi = row.get("abi_contract") if isinstance(row.get("abi_contract"), dict) else None
        abi_status = abi.get("status") if isinstance(abi, dict) else None
        if abi_status not in ALLOWED_AD_ABI_STATUS:
            problems.append(f"{label}: abi_contract.status {abi_status!r} is a promotion (refused)")
        if row.get("release_eligible") is True:
            problems.append(f"{label}: per-slot release_eligible True is forged (refused)")
        approval = row.get("approval")
        if not isinstance(approval, dict) or "approved_by" not in approval or "review_ref" not in approval:
            problems.append(f"{label}: approval must be an object with approved_by/review_ref (absence is an error)")
            continue
        if state == "NOT_READY":
            if approval.get("approved_by") is not None or approval.get("review_ref") is not None:
                problems.append(f"{label}: NOT_READY must carry null approval (unapproved refusal)")
        elif state == "DEV_CALLABLE":
            # Legitimate limited-DEV progress mirrors canonical
            # dev_implementations._approved_problems: owner approval strings
            # plus non-empty host_evidence and real_core_evidence file lists;
            # still never release eligible (top-level stays False, gate still BLOCKED).
            if not (isinstance(approval.get("approved_by"), str) and approval["approved_by"].strip()
                    and isinstance(approval.get("review_ref"), str) and approval["review_ref"].strip()):
                problems.append(f"{label}: DEV_CALLABLE needs owner approval strings")
            for kind in ("host_evidence", "real_core_evidence"):
                paths = row.get(kind)
                if not (isinstance(paths, list) and paths
                        and all(isinstance(p, str) and p.strip() for p in paths)):
                    problems.append(f"{label}: DEV_CALLABLE needs non-empty {kind} file list (canonical)")
            # Defer to the canonical validator: refuse to pass what it rejects
            # (missing DEV ROM implementation, absent evidence files, ...).
            problems.extend(_canonical_dev_problems(doc, slot_id))
        elif state == "BLOCKED":
            # Canonical BLOCKED is a reasoned refusal with no implementation.
            # Defer to dev_implementations.validate for that case: refuse to
            # pass what the canonical validator rejects.
            if not (isinstance(row.get("reason"), str) and row["reason"].strip()):
                problems.append(f"{label}: BLOCKED needs a non-empty reason (canonical)")
            if row.get("implementation") is not None:
                problems.append(f"{label}: BLOCKED must not claim an implementation (canonical rejects)")
            else:
                problems.extend(_canonical_dev_problems(doc, slot_id))
        if (isinstance(abi_status, str) and abi_status in FORBIDDEN_AD_VALUE_TOKENS
                or _contains_forbidden_token(row.get("abi_contract"))
                or "VERIFIED" in json.dumps(row)):
            problems.append(f"{label}: reference-BIOS-axis token"
                            f" (VERIFIED/OBSERVED/DEV_CALLABLE/PASS) is refused")
    return problems


def ad_contract_problems(entry):
    """Fail-closed contract check for one AD api_contracts entry (pure, in-memory)."""
    problems = []
    contract = entry.get("contract")
    if not isinstance(contract, dict) or not contract:
        return ["contract must be a non-empty object (absence is an error)"]
    for field, claim in contract.items():
        status = claim.get("status") if isinstance(claim, dict) else None
        if status not in ALLOWED_AD_CONTRACT_STATUS:
            problems.append(f"{field}: status {status!r} is a promotion (refused)")
            continue
        if status in FORBIDDEN_AD_PROMOTION:
            problems.append(f"{field}: {status} is a forged promotion (refused)")
        if status == "HYPOTHESIS":
            # Canonical adjudicate_claim: HYPOTHESIS needs non-empty sources
            # AND confidence SOURCE_SUPPORTED (sources alone never promote).
            if not (isinstance(claim.get("sources"), list) and claim["sources"]):
                problems.append(f"{field}: HYPOTHESIS needs sources (sourced update required)")
            if claim.get("confidence") != "SOURCE_SUPPORTED":
                problems.append(f"{field}: HYPOTHESIS needs confidence SOURCE_SUPPORTED (canonical)")
        elif status == "BLOCKED":
            # Canonical BLOCKED carries value/confidence UNKNOWN and needs no
            # sources (sources may cite the blocking evidence, never required).
            if claim.get("value") != "UNKNOWN" or claim.get("confidence") != "UNKNOWN":
                problems.append(f"{field}: BLOCKED must carry value/confidence UNKNOWN (canonical)")
        value = claim.get("value")
        if isinstance(value, str) and value in FORBIDDEN_AD_VALUE_TOKENS:
            problems.append(f"{field}: value token {value!r} is refused"
                            " (VERIFIED/OBSERVED/DEV_CALLABLE/PASS)")
    verification = entry.get("verification", {})
    if verification != {"status": "NOT_RUN", "executed_callee": False, "evidence": []}:
        problems.append("verification must stay NOT_RUN (no executed callee)")
    return problems


def load_contracts():
    doc = json.loads((ROOT / "spec" / "api_contracts.json").read_text(encoding="utf-8"))
    return {entry["slot"]: entry for entry in doc["apis"]}


def load_slots():
    doc = json.loads((ROOT / "spec" / "api_slots.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in doc["slots"]}


def load_dev():
    doc = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in doc["slots"]}


class AdSlotIdentityTests(unittest.TestCase):
    def test_slot_ids_10_to_17_map_to_ad_names(self):
        slots = load_slots()
        for slot_id, name in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                self.assertIn(slot_id, slots)
                self.assertEqual(slots[slot_id]["candidate_name"], name)

    def test_slot_entries_are_hypothesis_not_verified(self):
        contracts = load_contracts()
        for slot_id, name in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                entry = contracts[slot_id]
                self.assertEqual(entry["candidate_name"], name)
                self.assertEqual(entry["mapping_status"], "HYPOTHESIS")
                self.assertNotEqual(entry["mapping_status"], "VERIFIED")
                self.assertNotIn("VERIFIED", json.dumps(entry.get("verification", {})))

    def test_ad_contract_fields_stay_unpromoted(self):
        # Allows legitimate HYPOTHESIS (sources + confidence
        # SOURCE_SUPPORTED) or reasoned BLOCKED (value/confidence UNKNOWN,
        # no sources required); refuses VERIFIED/OBSERVED or unsourced
        # HYPOTHESIS. Absence of the contract object or of a claim status
        # is an error, never success.
        contracts = load_contracts()
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                self.assertIn("contract", contracts[slot_id], "contract missing (absence is an error)")
                self.assertEqual(ad_contract_problems(contracts[slot_id]), [])
                for field, record in contracts[slot_id]["contract"].items():
                    with self.subTest(field=field):
                        self.assertIn(record.get("status"), ALLOWED_AD_CONTRACT_STATUS)
                        self.assertNotIn(record.get("status"), FORBIDDEN_AD_PROMOTION)

    def test_ad_dev_ledger_stays_unapproved_or_evidenced(self):
        # Current refusal is NOT_READY + UNKNOWN + null approval; a fully
        # approval+evidence DEV_CALLABLE or a reasoned BLOCKED is legitimate
        # limited progress. VERIFIED or approval-without-basis is refused.
        doc = load_dev_doc()
        dev = {entry["id"]: entry for entry in doc["slots"]}
        for slot_id, name in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                self.assertIn(slot_id, dev, "slot missing from ledger (absence is an error)")
                row = dev[slot_id]
                for key in sorted(REQUIRED_AD_DEV_KEYS):
                    self.assertIn(key, row, f"required key {key!r} missing (absence is an error)")
                self.assertEqual(row["candidate_name"], name)
                self.assertIn(row["state"], ALLOWED_AD_DEV_STATE)
                self.assertIn(row["abi_contract"]["status"], ALLOWED_AD_ABI_STATUS)
                self.assertNotEqual(row["abi_contract"]["status"], "VERIFIED")
                self.assertNotIn("VERIFIED", json.dumps(row))
                if row["state"] == "NOT_READY":
                    self.assertIsNone(row["approval"]["approved_by"])
                    self.assertIsNone(row["approval"]["review_ref"])

    def test_ad_slots_refuse_release_without_approval(self):
        # Scope: AD $10-$17 release refusal with DEV-approval vs genuine-ABI
        # vs release-eligibility as independent axes. Absence of any required
        # field is an error, never a vacuous pass; every AD slot is checked,
        # not $10 only. Approval is canonical-conditional (mirrors
        # ad_release_problems with no new rules): NOT_READY carries null
        # approval; DEV_CALLABLE carries owner approval strings plus
        # non-empty host_evidence/real_core_evidence file lists; BLOCKED
        # carries no approval-value pin beyond the keys present (reason and
        # implementation are checked by the shared judge). Release stays
        # refused in every case (top-level False, per-slot never True).
        doc = load_dev_doc()
        self.assertIn("release_eligible", doc, "top-level release_eligible missing (absence is an error)")
        self.assertIs(doc["release_eligible"], False)
        self.assertEqual(ad_release_problems(doc), [])
        dev = {entry["id"]: entry for entry in doc["slots"]}
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                self.assertIn(slot_id, dev, "slot missing from ledger (absence is an error)")
                row = dev[slot_id]
                for key in sorted(REQUIRED_AD_DEV_KEYS):
                    self.assertIn(key, row, f"required key {key!r} missing (absence is an error)")
                # Release-eligibility axis (independent of approval/ABI).
                self.assertIsNot(row.get("release_eligible"), True, "per-slot release_eligible True is forged")
                # Genuine-ABI axis (independent of approval/release).
                self.assertIn(row["abi_contract"]["status"], ALLOWED_AD_ABI_STATUS)
                self.assertNotEqual(row["abi_contract"]["status"], "VERIFIED")
                self.assertNotIn("VERIFIED", json.dumps(row))
                # DEV-approval axis (canonical-conditional, same as judge).
                approval = row["approval"]
                self.assertIn("approved_by", approval, "approval.approved_by missing (absence is an error)")
                self.assertIn("review_ref", approval, "approval.review_ref missing (absence is an error)")
                state = row.get("state")
                if state == "NOT_READY":
                    self.assertIsNone(approval["approved_by"])
                    self.assertIsNone(approval["review_ref"])
                elif state == "DEV_CALLABLE":
                    self.assertIsInstance(approval["approved_by"], str)
                    self.assertTrue(approval["approved_by"].strip())
                    self.assertIsInstance(approval["review_ref"], str)
                    self.assertTrue(approval["review_ref"].strip())
                    for kind in ("host_evidence", "real_core_evidence"):
                        paths = row.get(kind)
                        self.assertIsInstance(paths, list, f"{kind} must be a list (canonical)")
                        self.assertTrue(paths, f"DEV_CALLABLE needs non-empty {kind} (canonical)")
                        for path in paths:
                            self.assertIsInstance(path, str)
                            self.assertTrue(path.strip())
                # BLOCKED pins no approval values here; the shared judge
                # (ad_release_problems == [] above) covers reason/implementation.

    def test_ad_release_approval_and_abi_mutants_share_judge(self):
        # Same judge path (ad_release_problems) for clean/mutant fixtures;
        # DEV-approval vs genuine-ABI vs release-eligibility stay independent.
        # Unapproved DEV_CALLABLE and genuine VERIFIED are refused; an
        # approved DEV_CALLABLE (canonical approval + evidence) still refuses
        # release (top-level stays False, build gate stays BLOCKED).
        # Unapproved DEV_CALLABLE (state claims progress without basis).
        unapproved = load_dev_doc()
        row = next(e for e in unapproved["slots"] if e.get("id") == 0x10)
        row["state"] = "DEV_CALLABLE"
        row["approval"] = {"approved_by": None, "review_ref": None}
        row["host_evidence"] = []
        row["real_core_evidence"] = []
        self.assertTrue(ad_release_problems(unapproved), "unapproved DEV_CALLABLE must be rejected")
        # Genuine VERIFIED ABI is refused even with null approval and release False.
        verified = load_dev_doc()
        vrow = next(e for e in verified["slots"] if e.get("id") == 0x11)
        vrow["abi_contract"] = {"status": "VERIFIED", "note": "forged"}
        self.assertTrue(ad_release_problems(verified), "genuine VERIFIED must be rejected")
        # Approved DEV_CALLABLE (canonical approval + evidence lists) still
        # refuses release: approval/evidence honored, top-level stays False.
        approved = load_dev_doc()
        arow = next(e for e in approved["slots"] if e.get("id") == 0x10)
        arow["state"] = "DEV_CALLABLE"
        arow["approval"] = {"approved_by": "owner", "review_ref": "ref-001"}
        arow["host_evidence"] = ["tests/host/test_paddlefish_ad_math.py"]
        arow["real_core_evidence"] = ["tools/dev_implementations.py"]
        self.assertIs(approved["release_eligible"], False)
        self.assertIsNot(arow.get("release_eligible"), True)
        # Slot $10 is now a project-defined DEV implementation (PROJECT_SPEC_ONLY),
        # not an UNKNOWN stub; the release/approval gate must still refuse.
        self.assertEqual(arow["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        problems = ad_release_problems(approved)
        label = "slot 10"
        self.assertFalse(any("needs owner approval strings" in p and label in p for p in problems),
                         f"canonical approval must be honored: {problems}")
        self.assertFalse(any("needs non-empty" in p and label in p for p in problems),
                         f"canonical evidence lists must be honored: {problems}")
        self.assertIs(approved["release_eligible"], False)
        with self.assertRaises(buildrom.ReleaseBlocked):
            buildrom.release_gate(set(build_overrides()))

    def test_ad_release_missing_field_is_rejected_not_passed(self):
        # Absence = error: each required-field deletion must yield problems.
        mutants = {
            "top-level release_eligible": lambda d: d.pop("release_eligible", None),
            "slot 0x10 row": lambda d: d.__setitem__(
                "slots", [e for e in d["slots"] if not (isinstance(e, dict) and e.get("id") == 0x10)]),
            "slot 0x17 approval": lambda d: next(
                e for e in d["slots"] if e.get("id") == 0x17).pop("approval", None),
            "slot 0x12 state": lambda d: next(
                e for e in d["slots"] if e.get("id") == 0x12).pop("state", None),
            "slot 0x14 abi_contract": lambda d: next(
                e for e in d["slots"] if e.get("id") == 0x14).pop("abi_contract", None),
        }
        for name, mutate in mutants.items():
            with self.subTest(mutant=name):
                doc = load_dev_doc()
                mutate(doc)
                self.assertTrue(ad_release_problems(doc), f"missing-field mutant {name!r} must be rejected")

    def test_ad_forged_release_eligible_is_rejected(self):
        # Negative control: forging top-level or per-slot True must be
        # detected by this file's guard AND by the canonical ledger validator.
        slots = build_load_slots()
        overridden = set(build_overrides())
        for label, mutate in (
            ("top-level True", lambda d: d.__setitem__("release_eligible", True)),
            ("per-slot 0x10 True", lambda d: next(
                e for e in d["slots"] if e.get("id") == 0x10).__setitem__("release_eligible", True)),
            ("per-slot 0x17 True", lambda d: next(
                e for e in d["slots"] if e.get("id") == 0x17).__setitem__("release_eligible", True)),
        ):
            with self.subTest(forgery=label):
                doc = load_dev_doc()
                mutate(doc)
                self.assertTrue(ad_release_problems(doc), f"forged {label} must be rejected")
        forged = load_dev_doc()
        forged["release_eligible"] = True
        self.assertTrue(devledger.validate(forged, slots, overridden),
                        "canonical dev_implementations.validate must flag forged release_eligible True")
        # The build release gate still refuses (missing DEV overrides for AD
        # slots, and override presence alone never proves implementation).
        with self.assertRaises(buildrom.ReleaseBlocked):
            buildrom.release_gate(set(build_overrides()))


class AdUnknownBlockedPreservedTests(unittest.TestCase):
    def test_ad_reset_trans_contracts_stay_unpromoted(self):
        contracts = load_contracts()
        for slot_id in (0x10, 0x11):
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(ad_contract_problems(contracts[slot_id]), [])
                for field in ("arguments", "returns", "clobbered", "flags", "errors"):
                    with self.subTest(field=field):
                        self.assertIn(
                            contracts[slot_id]["contract"][field]["status"],
                            ALLOWED_AD_CONTRACT_STATUS,
                        )

    def test_ad_read_write_play_cplay_stop_stat_stay_unpromoted(self):
        contracts = load_contracts()
        for slot_id in (0x12, 0x13, 0x14, 0x15, 0x16, 0x17):
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(ad_contract_problems(contracts[slot_id]), [])
                for field in ("arguments", "returns", "clobbered", "flags", "errors",
                              "synchronization", "mpr", "ram", "irq", "stack", "preserved"):
                    with self.subTest(field=field):
                        self.assertIn(
                            contracts[slot_id]["contract"][field]["status"],
                            ALLOWED_AD_CONTRACT_STATUS,
                        )

    def test_unknown_tokens_spelled_canonically_or_sourced(self):
        # UNKNOWN claims keep the canonical "UNKNOWN" spelling; a HYPOTHESIS
        # update may carry a non-UNKNOWN value but must cite sources and carry
        # confidence SOURCE_SUPPORTED; a BLOCKED update carries value/confidence
        # UNKNOWN with no sources required. VERIFIED/OBSERVED/DEV_CALLABLE/PASS
        # values are always refused.
        contracts = load_contracts()
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                for field, record in contracts[slot_id]["contract"].items():
                    with self.subTest(field=field):
                        self.assertIn(record.get("status"), ALLOWED_AD_CONTRACT_STATUS)
                        self.assertNotIn(record.get("status"), FORBIDDEN_AD_PROMOTION)
                        if record.get("status") == "UNKNOWN":
                            if "value" in record:
                                self.assertEqual(record["value"], "UNKNOWN")
                        elif record.get("status") == "HYPOTHESIS":
                            self.assertTrue(record.get("sources"), "HYPOTHESIS update must cite sources")
                            self.assertEqual(record.get("confidence"), "SOURCE_SUPPORTED")
                        else:  # BLOCKED: value/confidence UNKNOWN, no sources required
                            self.assertEqual(record.get("value"), "UNKNOWN")
                            self.assertEqual(record.get("confidence"), "UNKNOWN")
                        self.assertNotIn(record.get("value"), FORBIDDEN_AD_VALUE_TOKENS)

    def test_ad_forged_contract_promotion_is_rejected(self):
        # Negative control: in-memory promotion to VERIFIED/OBSERVED (or an
        # unsourced HYPOTHESIS) must be detected, while the committed ledger
        # stays clean. No spec file is modified.
        contracts = load_contracts()
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(ad_contract_problems(contracts[slot_id]), [])
                forged = copy.deepcopy(contracts[slot_id])
                forged["contract"]["returns"] = {
                    "status": "VERIFIED", "value": "VERIFIED", "sources": [], "confidence": "VERIFIED",
                }
                self.assertTrue(ad_contract_problems(forged), "VERIFIED forgery must be rejected")
                unsourced = copy.deepcopy(contracts[slot_id])
                first = next(iter(unsourced["contract"]))
                unsourced["contract"][first] = {
                    "status": "HYPOTHESIS", "value": "guessed", "sources": [], "confidence": "UNKNOWN",
                }
                self.assertTrue(ad_contract_problems(unsourced), "unsourced HYPOTHESIS must be rejected")

    def test_ad_slots_have_no_verified_abi(self):
        contracts = load_contracts()
        for slot_id, _ in AD_SLOTS:
            with self.subTest(slot=hex(slot_id)):
                self.assertNotEqual(contracts[slot_id]["mapping_status"], "VERIFIED")
                self.assertNotIn("VERIFIED", json.dumps(contracts[slot_id]))


class AdResetJudgePreservedTests(unittest.TestCase):
    def test_model_ok_for_wellformed_resets(self):
        for name in ("idle_reset", "transfer_boundary", "playing_boundary"):
            with self.subTest(name=name):
                case = adreset.CASES[name]
                self.assertEqual(adreset.judge(case, adreset.model(case)), adreset.MODEL_OK)

    def test_malformed_case_is_blocked(self):
        good = {"entry": 0xE030, "state_after": "IDLE", "busy_after": 0, "polls": 1, "aborted": False}
        self.assertEqual(adreset.judge("not-a-dict", good), adreset.BLOCKED)
        self.assertEqual(adreset.judge({"entry": "E030", "op": "reset", "state": "IDLE"}, good),
                         adreset.BLOCKED)
        self.assertEqual(adreset.judge({"entry": 0xE030, "op": "reset", "state": "HALF"}, good),
                         adreset.BLOCKED)
        self.assertEqual(adreset.judge({"entry": 0xE030, "op": "reset", "state": "IDLE",
                                        "execution_allowed": 1}, good), adreset.BLOCKED)

    def test_out_of_scope_entry_is_rejected(self):
        case = adreset.CASES["out_of_scope_entry"]
        obs = {"entry": 0xE00C, "state_after": "IDLE", "busy_after": 0, "polls": 1, "aborted": False}
        self.assertEqual(adreset.judge(case, obs), adreset.REJECTED)

    def test_forbidden_execution_flags_rejected(self):
        for flag in adreset.FORBIDDEN_FLAGS:
            with self.subTest(flag=flag):
                case = adreset.case("IDLE", **{flag: True})
                obs = {"entry": 0xE030, "state_after": "IDLE", "busy_after": 0,
                       "polls": 1, "aborted": False}
                self.assertEqual(adreset.judge(case, obs), adreset.REJECTED)

    def test_mutated_observations_fail(self):
        case = adreset.CASES["transfer_boundary"]
        good = {"entry": 0xE030, "state_after": "IDLE", "busy_after": 0, "polls": 1, "aborted": True}
        mutations = {
            "stuck_busy": {"busy_after": 1},
            "survives_reset": {"state_after": "PLAYING"},
            "over_budget": {"polls": adreset.POLL_BUDGET + 1},
            "zero_polls": {"polls": 0},
            "abort_flag_wrong": {"aborted": False},
            "wrong_entry": {"entry": 0xE00C},
        }
        for name, patch in mutations.items():
            with self.subTest(mutation=name):
                self.assertEqual(adreset.judge(case, {**good, **patch}), adreset.FAIL)

    def test_missing_observation_blocked(self):
        case = adreset.CASES["idle_reset"]
        self.assertEqual(adreset.judge(case, {}), adreset.BLOCKED)
        self.assertEqual(adreset.judge(case, {"state_after": "IDLE"}), adreset.BLOCKED)
        self.assertEqual(adreset.judge(case, {"entry": "0xE030", "state_after": "IDLE",
                                              "busy_after": 0, "polls": 1, "aborted": False}),
                         adreset.BLOCKED)


class AdTransJudgePreservedTests(unittest.TestCase):
    def _req(self, **over):
        req = {"media": True, "busy": False, "count": 1, "lba": 0, "dest": 0}
        req.update(over)
        return req

    def test_validate_ok_for_single_sector(self):
        self.assertIsNone(adtrans.validate(self._req(), 16))

    def test_no_media_rejected(self):
        self.assertEqual(adtrans.validate(self._req(media=False), 16), "REJECT_NO_MEDIA")

    def test_busy_rejected(self):
        self.assertEqual(adtrans.validate(self._req(busy=True), 16), "REJECT_BUSY")

    def test_count_not_one_rejected(self):
        for count in (0, 2, 256):
            with self.subTest(count=count):
                self.assertEqual(adtrans.validate(self._req(count=count), 16), "REJECT_COUNT")

    def test_lba_dest_range_rejected(self):
        self.assertEqual(adtrans.validate(self._req(lba=16), 16), "REJECT_LBA")
        self.assertEqual(adtrans.validate(self._req(lba=-1), 16), "REJECT_LBA")
        self.assertEqual(adtrans.validate(self._req(dest=adtrans.ADPCM_RAM), 16), "REJECT_DEST")
        self.assertEqual(adtrans.validate(self._req(dest=adtrans.ADPCM_RAM - 1), 16), "REJECT_DEST")

    def test_reject_types_and_ram_untouched(self):
        for bad in ({"media": 1}, {"busy": 0}, {"count": True}, {"lba": 0.0}, {"dest": "0"}):
            with self.subTest(bad=bad):
                self.assertEqual(adtrans.validate(self._req(**bad), 16), "REJECT_TYPE")
        before = bytearray(256)
        after = bytearray(before)
        outcome = adtrans.model_transfer(self._req(media=False), 16, after)
        self.assertNotEqual(outcome, "OK")
        self.assertEqual(bytes(after), bytes(before))
        self.assertEqual(adtrans.judge(self._req(media=False), 16, outcome, bytes(before), bytes(after)),
                         "PASS")


class DivZeroMustBeRefusedTests(unittest.TestCase):
    def test_oracle_refuses_every_zero_divisor(self):
        for dividend in (0, 1, 255, 256, 65535, 0x8000, 0xFFFF):
            with self.subTest(dividend=dividend):
                self.assertTrue(must_refuse_div_zero(0))
                self.assertFalse(must_refuse_div_zero(dividend if dividend != 0 else 1))

    def test_oracle_rejects_non_int_divisors(self):
        for bad in (True, False, "0", 0.0, None):
            with self.subTest(bad=repr(bad)):
                self.assertTrue(must_refuse_div_zero(bad))

    def test_oracle_permits_nonzero_divisors(self):
        for divisor in (1, 2, 255, 256, 32768, 65535):
            with self.subTest(divisor=divisor):
                self.assertFalse(must_refuse_div_zero(divisor))

    def test_div16u_model_divzero_is_project_contract_not_abi(self):
        self.assertEqual(div16u.expected(0x1234, 0)[:4], (0xFFFF, 0x1234, 1, 0))
        self.assertEqual(div16u.expected(0, 0)[:3], (0xFFFF, 0, 1))

    def test_div16s_model_divzero_is_project_contract_not_abi(self):
        for dividend in (0, 1, 0x7FFF, 0x8000, 0xFFFF):
            with self.subTest(dividend=hex(dividend)):
                q, r, c, v, _, _ = div16s.expected(dividend, 0)
                self.assertEqual((q, c, v), (0, 1, 0))
                self.assertEqual(r, dividend)

    def test_div16u_judge_flags_missing_carry_on_divzero(self):
        bad = (0x1234, 0x1234, 0, 0, 1, 0)
        self.assertTrue(div16u.check_case(0x1234, 0, bad))

    def test_div16s_judge_flags_missing_carry_on_divzero(self):
        bad = (5, 5, 0, 0, 0, 0)
        self.assertTrue(div16s.check_case(5, 0, bad))

    def test_divzero_never_yields_silent_quotient(self):
        for dividend in (0, 1, 255, 256, 65535):
            with self.subTest(dividend=dividend):
                self.assertTrue(must_refuse_div_zero(0))
                qu, ru = div16u.expected(dividend, 0)[:2]
                self.assertEqual((qu, ru), (0xFFFF, dividend))
                qs, rs, cs, _vs, _n, _z = div16s.expected(dividend, 0)
                self.assertEqual(cs, 1)
                self.assertEqual(rs, dividend)
                self.assertEqual(qs, 0)

    def test_zero_dividend_nonzero_divisor_is_zero_quotient(self):
        self.assertEqual(div16u.expected(0, 1)[:2], (0, 0))
        self.assertEqual(div16s.expected(0, 5)[:2], (0, 0))


class MulBoundaryTests(unittest.TestCase):
    def test_mul16u_zero_boundary(self):
        for operand in MUL_BOUNDARY:
            with self.subTest(operand=operand):
                self.assertEqual(mul16u.model_product_word(0, operand), 0)
                self.assertEqual(mul16u.model_product_word(operand, 0), 0)
                self.assertEqual(py_mul16u(0, operand), 0)

    def test_mul16u_one_identity(self):
        for operand in MUL_BOUNDARY:
            with self.subTest(operand=operand):
                self.assertEqual(mul16u.model_product_word(1, operand), operand)
                self.assertEqual(mul16u.model_product_word(operand, 1), operand)

    def test_mul16u_255_256_carry_boundary(self):
        self.assertEqual(mul16u.model_product_word(255, 255), 65025)
        self.assertEqual(mul16u.model_product_word(255, 256), 65280)
        self.assertEqual(mul16u.model_product_word(256, 256), 65536)
        self.assertEqual(py_mul16u(255, 256), 65280)
        self.assertEqual(py_mul16u(256, 256), 65536)

    def test_mul16u_65535_max_pair(self):
        self.assertEqual(mul16u.model_product_word(65535, 65535), 0xFFFE0001)
        self.assertEqual(py_mul16u(65535, 65535), 0xFFFE0001)
        self.assertEqual(mul16u.model_product_word(65535, 65535), py_mul16u(65535, 65535))

    def test_mul16s_signed_boundaries(self):
        self.assertEqual(mul16s.expected(0x8000, 0x8000), 0x40000000)
        self.assertEqual(mul16s.expected(0xFFFF, 0xFFFF), 1)
        self.assertEqual(mul16s.expected(0xFFFF, 1), 0xFFFFFFFF)
        self.assertEqual(mul16s.expected(0, 0x8000), 0)
        for a, b in ((0x8000, 0x8000), (0xFFFF, 0xFFFF), (0x8000, 0x0001), (0x7FFF, 0x7FFF)):
            with self.subTest(pair=(hex(a), hex(b))):
                self.assertEqual(mul16s.expected(a, b), py_mul16s(a, b))

    def test_mul8s_zero_one_boundaries(self):
        for operand in (0, 1, 255, 256 - 1, 128):
            with self.subTest(operand=operand):
                self.assertEqual(mul8s.expected(0, operand & 0xFF), 0)
                self.assertEqual(mul8s.expected(operand & 0xFF, 0), 0)
        self.assertEqual(mul8s.expected(1, 1), 1)
        self.assertEqual(mul8s.expected(0xFF, 0xFF), 1)

    def test_mul_models_agree_with_python_int(self):
        for a in MUL_BOUNDARY:
            for b in MUL_BOUNDARY:
                with self.subTest(pair=(a, b)):
                    self.assertEqual(mul16u.model_product_word(a, b), py_mul16u(a, b))
                    self.assertEqual(mul16s.expected(a, b), py_mul16s(a, b))

    def test_mul16u_bytes_match_word_little_endian(self):
        for a, b in ((0, 0), (1, 65535), (255, 256), (65535, 65535), (0x1234, 0x0100)):
            with self.subTest(pair=(hex(a), hex(b))):
                word = mul16u.model_product_word(a, b)
                expect = tuple((word >> (8 * i)) & 0xFF for i in range(4))
                self.assertEqual(mul16u.model_product_bytes(a, b), expect)


if __name__ == "__main__":
    unittest.main()
