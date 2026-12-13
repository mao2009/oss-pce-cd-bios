"""Pre-development contract checks for EX_VSYNC (slot $29, Issue #51) -- DEV only.

Fixture-driven: the record lives in tests/fixtures/ex_vsync_contract.json and
this module judges it plus the VDC status facts it cites. The checker is proven
falsifiable: every contract-violating mutant below MUST be reported. A checker
that accepts a mutant fails this suite.

Scope: static contract/ledger checking and a host VDC status model only. No
HuC6280 execution, no real-core or hardware evidence. The genuine System Card
EX_VSYNC ABI stays UNKNOWN/HYPOTHESIS (docs/51-ex-vsync-contract.md,
docs/51-ex-vsync-predev.md). NOT a compatible System Card BIOS.
release_eligible=false.
"""
import copy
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
ENTRY = "0xE07B"
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "ex_vsync_contract.json"
DOC = ROOT / "docs" / "51-ex-vsync-predev.md"
CONTRACT_FIELDS = (
    "arguments", "returns", "clobbered", "preserved", "stack", "mpr",
    "ram", "flags", "irq", "errors", "synchronization",
)


def load_fixture():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def contract_map():
    return {entry["slot"]: entry for entry in contracts.load_contracts()["apis"]}


def violations(record):
    """Contract violations of a fixture record. Empty list = conforms."""
    found = []
    if record.get("api") != "EX_VSYNC":
        found.append(f"api must be EX_VSYNC, got {record.get('api')!r}")
    if record.get("slot") != SLOT or record.get("slot_hex") != "0x29":
        found.append(f"slot must be 41/0x29, got {record.get('slot')!r}/{record.get('slot_hex')!r}")
    if record.get("entry") != ENTRY:
        found.append(f"entry must be {ENTRY}, got {record.get('entry')!r}")
    if "BLOCKED_ABI" not in str(record.get("status", "")):
        found.append("status must record BLOCKED_ABI")
    if record.get("release_eligible") is not False:
        found.append("release_eligible must be false")
    if record.get("genuine_abi_verified") is not False:
        found.append("genuine ABI must not be claimed")
    if record.get("dev_callable") is not False:
        found.append("DEV_CALLABLE must not be claimed")
    caller = record.get("caller_only_facts") or {}
    if caller.get("entry") != ENTRY or caller.get("name") != "EX_VSYNC":
        found.append("caller-only facts must stay name+entry only at the documented entry")

    unknown = record.get("unknown_contract_fields")
    if not isinstance(unknown, list) or len(unknown) != len(set(unknown)) \
            or sorted(unknown) != sorted(CONTRACT_FIELDS):
        found.append(f"unknown_contract_fields must be exactly the 11 contract fields, got {unknown!r}")

    dev_contract = record.get("dev_contract") or {}
    if dev_contract.get("implementation") is not None:
        found.append("no DEV implementation may be registered")
    if dev_contract.get("invented_semantics") != []:
        found.append(f"invented semantics are forbidden, got {dev_contract.get('invented_semantics')!r}")

    forbidden = record.get("forbidden_semantics")
    if not isinstance(forbidden, list) or not forbidden:
        found.append("forbidden_semantics must list the ungrounded wait/IRQ choices")
    elif set(forbidden) & set(dev_contract.get("invented_semantics") or []):
        found.append("a forbidden semantic is also recorded as invented")

    facts = record.get("hardware_facts") or {}
    status = facts.get("vdc_status") or {}
    if status.get("vblank_bit") != 0x20:
        found.append("VD must be bit 5 ($20)")
    if status.get("read_mask") != 0x3F:
        found.append("status read must mask to 6 bits")
    if status.get("read_clears_status") is not True:
        found.append("status read must clear the latch")
    if status.get("read_deasserts_irq1") is not True:
        found.append("status read must deassert IRQ1")
    if status.get("vblank_latched_only_when_cr_bit3") is not True:
        found.append("VD must latch only with CR VBlank IE")
    if not facts.get("vectors"):
        found.append("hardware vectors must not be empty")
    return found


def _replace(key_path, value):
    def apply(record):
        node = record
        for key in key_path[:-1]:
            node = node[key]
        node[key_path[-1]] = value
    return apply


def _drop_unknown_field(field):
    def apply(record):
        record["unknown_contract_fields"].remove(field)
    return apply


MUTANTS = {
    "promote_field_to_known": _drop_unknown_field("synchronization"),
    "register_implementation": _replace(("dev_contract", "implementation"), "src/ex_vsync.s"),
    "invent_wait_semantic": _replace(("dev_contract", "invented_semantics"), ["wait for VD set"]),
    "claim_abi_verified": _replace(("genuine_abi_verified",), True),
    "claim_dev_callable": _replace(("dev_callable",), True),
    "claim_release_eligible": _replace(("release_eligible",), True),
    "promote_status": _replace(("status",), "DEV_CALLABLE"),
    "move_entry": _replace(("entry",), "0xE07C"),
    "rename_api": _replace(("api",), "EX_SYNCHRO"),
    "drop_read_to_clear": _replace(("hardware_facts", "vdc_status", "read_clears_status"), False),
    "drop_irq_deassert": _replace(("hardware_facts", "vdc_status", "read_deasserts_irq1"), False),
    "latch_without_ie": _replace(("hardware_facts", "vdc_status", "vblank_latched_only_when_cr_bit3"), False),
    "drop_forbidden_semantics": _replace(("forbidden_semantics",), []),
}


class ContractFixtureTests(unittest.TestCase):
    def test_real_fixture_conforms(self):
        self.assertEqual(violations(load_fixture()), [])

    def test_checker_rejects_every_contract_mutant(self):
        for name, transform in MUTANTS.items():
            with self.subTest(mutant=name):
                record = copy.deepcopy(load_fixture())
                transform(record)
                self.assertNotEqual(violations(record), [], f"checker accepted mutant {name}")

    def test_benign_normalization_still_conforms(self):
        record = load_fixture()
        record["unknown_contract_fields"] = list(reversed(record["unknown_contract_fields"]))
        record["forbidden_semantics"] = list(reversed(record["forbidden_semantics"]))
        self.assertEqual(violations(record), [])


class LedgerGuardTests(unittest.TestCase):
    def test_reference_contract_fields_stay_unknown(self):
        entry = contract_map()[SLOT]
        self.assertEqual(entry["candidate_name"], "EX_VSYNC")
        self.assertEqual(entry["candidate_entry"], ENTRY)
        self.assertEqual(set(entry["contract"]), set(CONTRACT_FIELDS))
        for field, claim in entry["contract"].items():
            with self.subTest(field=field):
                self.assertEqual(claim["status"], "UNKNOWN")
                self.assertEqual(claim["value"], "UNKNOWN")
                self.assertEqual(claim["sources"], [])
                self.assertEqual(claim["confidence"], "UNKNOWN")
        self.assertEqual(entry["verification"],
                         {"status": "NOT_RUN", "executed_callee": False, "evidence": []})

    def test_dev_ledger_has_no_implementation(self):
        ledger = dev.load_ledger()
        entry = next(s for s in ledger["slots"] if s["id"] == SLOT)
        self.assertEqual(entry["candidate_name"], "EX_VSYNC")
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["implementation"])
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertIs(ledger["release_eligible"], False)

    def test_no_override_body_exists(self):
        self.assertNotIn(SLOT, overrides())
        self.assertFalse((ROOT / "src" / "overrides" / "slot_29.s").exists())

    def test_reference_jsr_gate_stays_blocked(self):
        ledger, data = gate.load()
        record = gate.resolve(SLOT, ledger, data)
        self.assertEqual(record["execution"], "BLOCKED")
        self.assertIs(record["execution_permitted"], False)
        self.assertEqual(record["candidate_entry"], ENTRY)


def vdc_step(cr_ie, status, irq1, op):
    """Pinned-core VDC status model: one operation. Returns (status, irq1, read_value)."""
    if op == "vblank":
        if cr_ie:
            status |= 0x20
            irq1 = True
        return status, irq1, None
    if op == "read":
        value = status & 0x3F
        return 0, False, value
    raise ValueError(f"unknown op {op!r}")


def _mutant_no_clear(cr_ie, status, irq1, op):
    new_status, new_irq, value = vdc_step(cr_ie, status, irq1, op)
    if op == "read":
        return status, new_irq, value
    return new_status, new_irq, value


def _mutant_no_deassert(cr_ie, status, irq1, op):
    new_status, new_irq, value = vdc_step(cr_ie, status, irq1, op)
    if op == "read":
        return new_status, irq1, value
    return new_status, new_irq, value


def _mutant_latch_always(cr_ie, status, irq1, op):
    if op == "vblank":
        return status | 0x20, True, None
    return vdc_step(cr_ie, status, irq1, op)


def _mutant_never_latch(cr_ie, status, irq1, op):
    if op == "vblank":
        return status, irq1, None
    return vdc_step(cr_ie, status, irq1, op)


MODEL_MUTANTS = {
    "read_does_not_clear": _mutant_no_clear,
    "read_keeps_irq1": _mutant_no_deassert,
    "vblank_latches_without_cr_ie": _mutant_latch_always,
    "vblank_never_latches": _mutant_never_latch,
}


class VdcStatusModelTests(unittest.TestCase):
    def setUp(self):
        self.vectors = load_fixture()["hardware_facts"]["vectors"]

    def matches(self, model, vector):
        status, irq1, value = model(
            vector["cr_ie"], vector["status_before"], vector["irq1_before"], vector["op"])
        return (status, irq1, value) == (
            vector["status_after"], vector["irq1_after"], vector["read_value"])

    def test_real_model_matches_every_pinned_core_vector(self):
        for vector in self.vectors:
            with self.subTest(vector=vector["name"]):
                self.assertTrue(self.matches(vdc_step, vector))

    def test_every_alternative_model_is_rejected(self):
        for name, model in MODEL_MUTANTS.items():
            with self.subTest(mutant=name):
                self.assertFalse(
                    all(self.matches(model, vector) for vector in self.vectors),
                    f"model mutant {name} is indistinguishable from the pinned-core facts")

    def test_polling_consumes_the_vblank_event(self):
        status, irq1, value = vdc_step(True, 0, False, "vblank")
        self.assertEqual((status, irq1), (0x20, True))
        status, irq1, value = vdc_step(True, status, irq1, "read")
        self.assertEqual((value, status, irq1), (0x20, 0, False))
        # The event is gone: a caller's IRQ handler can no longer observe it.
        self.assertEqual(vdc_step(True, status, irq1, "read"), (0, False, 0))


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")

    def test_document_separates_the_three_evidence_classes(self):
        for marker in ("Confirmed public hardware facts", "Project-own DEV contract",
                       "UNKNOWN reference ABI"):
            self.assertIn(marker, self.text)
        self.assertIn("BLOCKED_ABI", self.text)
        self.assertIn("EX_VSYNC", self.text)
        self.assertIn("$29", self.text)
        self.assertIn("E07B", self.text)

    def test_document_claims_no_abi_or_callable_state(self):
        self.assertIn("NOT genuine ABI", self.text)
        self.assertIn("NOT DEV_CALLABLE", self.text)
        self.assertIn("release_eligible=false", self.text)
        self.assertNotIn("ABI VERIFIED: PASS", self.text)
        self.assertNotIn("genuine_abi_verified\": true", self.text)


if __name__ == "__main__":
    unittest.main()
