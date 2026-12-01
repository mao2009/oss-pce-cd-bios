"""Wave3 W7 (Tier1): host-only EX display/input/version guards ($1E/$21/$22/$23/$2E-$33).

Host-only. No ROM, no emulator, no BIOS build, no reference JSR
execution, no commercial media, and no ``./rom/`` content is read at
any point. All inputs are the committed JSON ledgers under ``spec/``,
the committed override sources under ``src/overrides/``, and in-memory
forged copies (never written back). A PASS here is not evidence of
System Card BIOS compatibility and never promotes any slot toward
reference-ABI VERIFIED.

Scope (10 candidate slots):

* ``$1E`` (30) EX_GETVER  -- DEV (src/overrides/slot_1E.s), X=3/Y=0/A-preserved.
* ``$21`` (33) EX_JOYSNS  -- DEV (src/overrides/slot_21.s), pad-1 $1000 read only.
* ``$22`` (34) EX_JOYREP  -- DEV (src/overrides/slot_22.s), plain RTS.
* ``$23`` (35) EX_SCRSIZ  -- DEV (src/overrides/slot_23.s), VDC MWR R09 low from A.
* ``$2E`` (46) EX_BGON    -- DEV (src/overrides/slot_2E.s), CR R05 BB shadow.
* ``$2F``-``$33`` (47-51) EX_BGOFF/SPRON/SPROFF/DSPON/DSPOFF -- stubs (no override).

What this file pins:

* DEV vs stub status matches spec/dev_implementations.json and the
  src/overrides/slot_*.s filesystem (5 DEV + 5 stubs in scope).
* No VERIFIED promotion on either axis: committed ledgers carry no
  VERIFIED token, dev.validate()/contracts.validate_contracts() pass,
  and forged VERIFIED rows are refused by the checker functions.
* Input-domain model for the 5-port candidate domain: ports 0-4 are the
  only valid JOYSNS port ids; anything else is refused by the model.
  The DEV JOYSNS body itself reads pad 1 only via $1000 (no port
  argument), so multi-port use is out of contract here.
"""

import copy
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "tools"))

import build_rom  # noqa: E402
import contracts  # noqa: E402
import dev_implementations as dev  # noqa: E402
import reference_jsr_gate as jsr_gate  # noqa: E402

SLOTS_PATH = ROOT / "spec" / "api_slots.json"
CONTRACTS_PATH = ROOT / "spec" / "api_contracts.json"
DEV_LEDGER_PATH = ROOT / "spec" / "dev_implementations.json"
JSR_GATE_PATH = ROOT / "spec" / "reference_jsr_gate.json"

# Scoped candidate slots: $1E/$21/$22/$23/$2E-$33.
SCOPED_IDS = (30, 33, 34, 35, 46, 47, 48, 49, 50, 51)
SCOPED_NAMES = {
    30: "EX_GETVER",
    33: "EX_JOYSNS",
    34: "EX_JOYREP",
    35: "EX_SCRSIZ",
    46: "EX_BGON",
    47: "EX_BGOFF",
    48: "EX_SPRON",
    49: "EX_SPROFF",
    50: "EX_DSPON",
    51: "EX_DSPOFF",
}
EXPECTED_DEV_IDS = frozenset({30, 33, 34, 35, 46})
EXPECTED_STUB_IDS = frozenset({47, 48, 49, 50, 51})
EXPECTED_ABI = {
    30: "PROJECT_SPEC_ONLY",
    33: "PROJECT_SPEC_ONLY",
    34: "PROJECT_SPEC_ONLY",
    35: "PROJECT_SPEC_ONLY",
    46: "PROJECT_SPEC_ONLY",
    47: "UNKNOWN",
    48: "UNKNOWN",
    49: "UNKNOWN",
    50: "UNKNOWN",
    51: "UNKNOWN",
}
EXPECTED_SOURCES = {
    30: "src/overrides/slot_1E.s",
    33: "src/overrides/slot_21.s",
    34: "src/overrides/slot_22.s",
    35: "src/overrides/slot_23.s",
    46: "src/overrides/slot_2E.s",
}

GETVER_MAJOR = 3
GETVER_MINOR = 0

# Candidate 5-port domain (docs/api-inventory.md: JOYSNS "5 ports").
# The DEV body reads pad 1 only; the model pins the valid id set and
# refuses everything else so a caller cannot smuggle an out-of-range
# port into a compatibility claim.
JOYSNS_VALID_PORTS = frozenset({0, 1, 2, 3, 4})


def candidate_entry(slot_id):
    """Candidate jump-table address $E000 + 3 * slot (mapping hypothesis)."""
    return "0x%04X" % (0xE000 + 3 * slot_id)


def getver_model(a):
    """DEV EX_GETVER model: A preserved, X=major, Y=minor."""
    return {"a": a & 0xFF, "x": GETVER_MAJOR, "y": GETVER_MINOR}


def joysns_nibble_model(dir_nibble, btn_nibble):
    """DEV EX_JOYSNS model: A = (dir<<4) | btn, active-low nibbles as read."""
    return (((dir_nibble & 0x0F) << 4) | (btn_nibble & 0x0F)) & 0xFF


def joysns_port_allowed(port):
    """True only for strict-int ports 0-4. Bool/bytes/str/float are refused."""
    return type(port) is int and port in JOYSNS_VALID_PORTS


def joysns_port_require(port):
    """Return the port id or raise ValueError for any out-of-domain input."""
    if not joysns_port_allowed(port):
        raise ValueError("JOYSNS port out of domain 0-4: %r" % (port,))
    return port


def joyrep_model(state):
    """DEV EX_JOYREP model: plain RTS, identical state out."""
    return dict(state)


def scrsiz_model(a):
    """DEV EX_SCRSIZ model: MWR R09 low byte programmed from A."""
    return {"mwr_low": a & 0xFF, "mwr_high": 0x00, "ar": 0x09}


def bgon_model(shadow_lo, magic):
    """DEV EX_BGON model: initialized shadow -> set BB, C=0; else C=1, no write."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    applied = shadow_lo | 0x80
    return applied, 0xA5, 0, applied


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dev_entry(slot_id):
    ledger = dev.load_ledger(DEV_LEDGER_PATH)
    return next(e for e in ledger["slots"] if e.get("id") == slot_id)


class ScopedLedgerPinTest(unittest.TestCase):
    """The 10 scoped rows pin 5 DEV + 5 stubs with exact names/entries."""

    def test_scoped_names_match_api_slots_inventory(self):
        slots = {s["id"]: s["candidate_name"] for s in _load_json(SLOTS_PATH)["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(slots[slot_id], SCOPED_NAMES[slot_id])

    def test_candidate_entries_follow_e000_plus_3slot(self):
        apis = {a["slot"]: a for a in _load_json(CONTRACTS_PATH)["apis"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(apis[slot_id]["candidate_entry"], candidate_entry(slot_id))
                self.assertEqual(apis[slot_id]["candidate_name"], SCOPED_NAMES[slot_id])

    def test_dev_rows_carry_implementation_and_stub_rows_carry_none(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                if slot_id in EXPECTED_DEV_IDS:
                    self.assertIsNotNone(entry.get("implementation"))
                    self.assertEqual(entry["implementation"]["source"], EXPECTED_SOURCES[slot_id])
                    self.assertTrue((ROOT / EXPECTED_SOURCES[slot_id]).is_file())
                else:
                    self.assertIn(slot_id, EXPECTED_STUB_IDS)
                    self.assertIsNone(entry.get("implementation"))

    def test_dev_rows_are_not_ready_without_owner_approval(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                self.assertEqual(entry.get("state"), "NOT_READY")
                self.assertIsNone(entry.get("approval", {}).get("approved_by"))
                self.assertIsNone(entry.get("approval", {}).get("review_ref"))

    def test_abi_status_is_project_only_for_dev_and_unknown_for_stubs(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(by_id[slot_id]["abi_contract"]["status"], EXPECTED_ABI[slot_id])

    def test_override_filesystem_matches_scoped_dev_stub_split(self):
        override_slots = set(build_rom.overrides(ROOT))
        for slot_id in EXPECTED_DEV_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertIn(slot_id, override_slots)
        for slot_id in EXPECTED_STUB_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertNotIn(slot_id, override_slots)

    def test_scoped_entries_keep_candidate_entry_shape(self):
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                entry = candidate_entry(slot_id)
                self.assertRegex(entry, r"^0xE0[0-9A-F]{2}$")
                self.assertEqual(int(entry, 16), 0xE000 + 3 * slot_id)


class NoVerifiedPromotionTest(unittest.TestCase):
    """Neither ledger axis carries VERIFIED; forgeries are refused."""

    def test_dev_ledger_raw_text_has_no_verified_row(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        for entry in ledger["slots"]:
            with self.subTest(slot=entry.get("id")):
                self.assertNotEqual(entry.get("abi_contract", {}).get("status"), "VERIFIED")

    def test_dev_summary_counts_zero_verified_and_no_release(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        summary = dev.summary(ledger, set(build_rom.overrides(ROOT)))
        self.assertEqual(summary.get("abi_verified"), 0)
        self.assertEqual(summary.get("dev_callable_approved"), 0)
        self.assertEqual(summary.get("owner_approved"), 0)
        self.assertIs(summary.get("release_eligible"), False)
        self.assertIs(ledger.get("release_eligible"), False)

    def test_scoped_api_contracts_verification_stays_not_run(self):
        apis = {a["slot"]: a for a in _load_json(CONTRACTS_PATH)["apis"]}
        for slot_id in SCOPED_IDS:
            with self.subTest(slot=hex(slot_id)):
                self.assertEqual(
                    apis[slot_id]["verification"],
                    {"status": "NOT_RUN", "executed_callee": False, "evidence": []},
                )
                self.assertEqual(apis[slot_id]["mapping_status"], "HYPOTHESIS")

    def test_committed_ledgers_pass_validators(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        self.assertEqual(dev.validate(ledger, slots, set(build_rom.overrides(ROOT)), ROOT), [])
        data = _load_json(CONTRACTS_PATH)
        inventory = _load_json(SLOTS_PATH)
        inventory_text = (ROOT / "docs" / "api-inventory.md").read_text(encoding="utf-8")
        self.assertIsNone(contracts.validate_contracts(data, inventory, inventory_text))

    def test_forged_dev_verified_row_is_refused(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        slots = build_rom.load_slots(SLOTS_PATH)
        forged = copy.deepcopy(ledger)
        target = next(e for e in forged["slots"] if e["id"] == 30)
        target["abi_contract"] = {"status": "VERIFIED", "note": "forged promotion"}
        problems = dev.validate(forged, slots, set(build_rom.overrides(ROOT)), ROOT)
        self.assertTrue(any("VERIFIED" in p for p in problems), f"must refuse VERIFIED: {problems}")

    def test_forged_reference_verified_claim_is_refused(self):
        forged = {
            "status": "VERIFIED",
            "value": "forged promotion",
            "sources": ["huc:include/hucc/pcengine.inc"],
            "confidence": "SOURCE_SUPPORTED",
        }
        source_kinds = {"huc:include/hucc/pcengine.inc": "CALLER_SOURCE"}
        with self.assertRaisesRegex(ValueError, "VERIFIED is not represented"):
            contracts.adjudicate_claim(forged, source_kinds, field="returns", context="w7-ex-display")
        gate_ledger, contracts_data = jsr_gate.load(JSR_GATE_PATH, CONTRACTS_PATH)
        forged_gate = copy.deepcopy(gate_ledger)
        forged_gate["slots"]["1"] = dict(forged_gate["slots"]["1"])
        forged_gate["slots"]["1"]["execution"] = "ALLOWED"
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            jsr_gate.validate_ledger(forged_gate, contracts_data)


class GetverGuardTest(unittest.TestCase):
    """$1E EX_GETVER: DEV version pin (3, 0) with A preserved, no ABI claim."""

    def test_version_model_reports_3_0_and_preserves_a(self):
        for a in (0x00, 0x11, 0xFF):
            with self.subTest(a=hex(a)):
                self.assertEqual(getver_model(a), {"a": a, "x": 3, "y": 0})

    def test_version_bytes_match_override_source_constants(self):
        text = (ROOT / EXPECTED_SOURCES[30]).read_text(encoding="utf-8")
        self.assertIn("major_version = 3", text)
        self.assertIn("minor_version = 0", text)
        self.assertIn("ldx #major_version", text)
        self.assertIn("ldy #minor_version", text)
        self.assertIn("rts", text.lower())

    def test_getver_source_disclaims_reference_abi(self):
        text = (ROOT / EXPECTED_SOURCES[30]).read_text(encoding="utf-8")
        self.assertIn("NOT from any proprietary BIOS code", text)
        self.assertIn("is not a reference BIOS value", text)
        self.assertIn("DEV ONLY", text)

    def test_getver_ledger_entry_pins_dev_source(self):
        entry = _dev_entry(30)
        self.assertEqual(entry["candidate_name"], "EX_GETVER")
        self.assertEqual(entry["implementation"]["source"], EXPECTED_SOURCES[30])
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")


class JoysnsPortDomainTest(unittest.TestCase):
    """$21 EX_JOYSNS input domain: port ids 0-4 valid, all else refused."""

    def test_valid_ports_0_through_4_are_accepted(self):
        for port in (0, 1, 2, 3, 4):
            with self.subTest(port=port):
                self.assertTrue(joysns_port_allowed(port))
                self.assertEqual(joysns_port_require(port), port)

    def test_out_of_range_int_ports_are_refused(self):
        for port in (-1, 5, 6, 127, 255, 256, 0x1000):
            with self.subTest(port=port):
                self.assertFalse(joysns_port_allowed(port))
                with self.assertRaisesRegex(ValueError, "out of domain"):
                    joysns_port_require(port)

    def test_non_int_port_types_are_refused(self):
        for port in (None, "0", "1", b"1", 1.0, 2.5, True, False, [1], (1,), {1: 1}):
            with self.subTest(port=repr(port)):
                self.assertFalse(joysns_port_allowed(port))
                with self.assertRaises(ValueError):
                    joysns_port_require(port)

    def test_bool_is_refused_despite_int_subclass(self):
        # type() is int rejects True/False even though isinstance(True, int).
        self.assertIsInstance(True, int)
        self.assertFalse(joysns_port_allowed(True))
        self.assertFalse(joysns_port_allowed(False))

    def test_nibble_model_covers_active_low_combinations(self):
        self.assertEqual(joysns_nibble_model(0x0F, 0x0F), 0xFF)
        self.assertEqual(joysns_nibble_model(0x0F, 0x07), 0xF7)
        self.assertEqual(joysns_nibble_model(0x0E, 0x0F), 0xEF)
        self.assertEqual(joysns_nibble_model(0x00, 0x00), 0x00)

    def test_dev_body_reads_pad1_only_and_preserves_mpr0(self):
        text = (ROOT / EXPECTED_SOURCES[33]).read_text(encoding="utf-8")
        self.assertIn("sta a:$1000", text)
        self.assertIn("lda a:$1000", text)
        self.assertIn("DEV_EXPERIMENTAL", text)
        self.assertIn("NOT the reference", text)
        self.assertIn("tma #$01", text)
        self.assertIn("tam #$01", text)
        self.assertIn("$2101,x", text)

    def test_joysns_ledger_entry_pins_pad1_dev_contract(self):
        entry = _dev_entry(33)
        self.assertEqual(entry["implementation"]["source"], EXPECTED_SOURCES[33])
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertIn("DEV_EXPERIMENTAL", entry["abi_contract"]["note"])


class JoyrepGuardTest(unittest.TestCase):
    """$22 EX_JOYREP: plain-RTS DEV contract, every register preserved."""

    def test_model_preserves_full_guest_state(self):
        before = {"a": 0x12, "x": 0x34, "y": 0x56, "p": 0xB4, "sp": 0x06,
                  "mpr": [0x00, 0xF8, 0x01, 0x02, 0x03, 0x04, 0x05, 0x00]}
        self.assertEqual(joyrep_model(before), before)

    def test_body_is_layout_nop_then_rts_with_no_memory_operand(self):
        lines = []
        for line in (ROOT / EXPECTED_SOURCES[34]).read_text(encoding="utf-8").splitlines():
            code = line.split(";", 1)[0].strip()
            if not code or code.startswith(".") or code.startswith("api_slot_22:"):
                continue
            lines.append(code)
        self.assertEqual(lines, ["nop", "rts"])
        self.assertNotRegex("\n".join(lines), r"\$")

    def test_joyrep_ledger_entry_names_plain_rts_without_unknown(self):
        entry = _dev_entry(34)
        self.assertEqual(entry["implementation"]["source"], EXPECTED_SOURCES[34])
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertIn("RTS", entry["abi_contract"]["note"])


class ScrsizGuardTest(unittest.TestCase):
    """$23 EX_SCRSIZ: DEV MWR-low-from-A contract with VDC I/O discipline."""

    def test_model_programs_mwr_low_from_a(self):
        for a in (0x00, 0x07, 0x80, 0xFF):
            with self.subTest(a=hex(a)):
                self.assertEqual(scrsiz_model(a), {"mwr_low": a, "mwr_high": 0x00, "ar": 0x09})

    def test_source_performs_vdc_mwr_io_and_preserves_regs(self):
        text = (ROOT / EXPECTED_SOURCES[35]).read_text(encoding="utf-8")
        self.assertIn("lda #$09", text)
        self.assertIn("sta a:$0000", text)
        self.assertIn("sta a:$0002", text)
        self.assertIn("stz a:$0003", text)
        self.assertIn("tma #$01", text)
        self.assertIn("tam #$01", text)
        self.assertIn("DEV_EXPERIMENTAL", text)
        self.assertIn("NOT the reference", text)

    def test_scrsiz_ledger_entry_pins_dev_source(self):
        entry = _dev_entry(35)
        self.assertEqual(entry["implementation"]["source"], EXPECTED_SOURCES[35])
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")


class DisplayFamilyGuardTest(unittest.TestCase):
    """$2E DEV BGON vs $2F-$33 stubs: BB mask, shadow, and stub pins."""

    def test_bgon_model_sets_bb_and_holds_other_bits(self):
        for lo in (0x00, 0x40, 0x0F, 0xFF):
            with self.subTest(lo=hex(lo)):
                got, magic, carry, written = bgon_model(lo, 0xA5)
                self.assertEqual((got, magic, carry, written), (lo | 0x80, 0xA5, 0, lo | 0x80))
                self.assertEqual(got & 0x7F, lo & 0x7F)

    def test_bgon_uninitialized_shadow_is_rejected_without_write(self):
        for lo, magic in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x5A)):
            with self.subTest(lo=hex(lo), magic=hex(magic)):
                self.assertEqual(bgon_model(lo, magic), (lo, magic, 1, None))

    def test_bgon_source_uses_shadow_and_bb_mask(self):
        text = (ROOT / EXPECTED_SOURCES[46]).read_text(encoding="utf-8")
        for token in ("lda $2502", "lda $2503", "cmp #$A5", "sta $2502",
                      "ora #$80", "sta a:$0000", "sta a:$0002", 'tam #$01'):
            with self.subTest(token=token):
                self.assertIn(token, text)

    def test_bgoff_spron_sproff_dspon_dspoff_are_stubs(self):
        ledger = dev.load_ledger(DEV_LEDGER_PATH)
        by_id = {e["id"]: e for e in ledger["slots"]}
        for slot_id, name in ((47, "EX_BGOFF"), (48, "EX_SPRON"), (49, "EX_SPROFF"),
                              (50, "EX_DSPON"), (51, "EX_DSPOFF")):
            with self.subTest(slot=hex(slot_id)):
                entry = by_id[slot_id]
                self.assertEqual(entry["candidate_name"], name)
                self.assertEqual(entry["state"], "NOT_READY")
                self.assertIsNone(entry.get("implementation"))
                self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
                self.assertEqual(entry.get("host_evidence"), [])
                self.assertEqual(entry.get("real_core_evidence"), [])

    def test_stub_slots_have_no_override_source_file(self):
        for slot_id in (0x2F, 0x30, 0x31, 0x32, 0x33):
            with self.subTest(slot=hex(slot_id)):
                self.assertFalse((ROOT / "src" / "overrides" / ("slot_%02X.s" % slot_id)).is_file())

    def test_bgon_ledger_entry_pins_dev_source_and_shadow_contract(self):
        entry = _dev_entry(46)
        self.assertEqual(entry["implementation"]["source"], EXPECTED_SOURCES[46])
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertIn("PROJECT_SPEC_ONLY", entry["abi_contract"]["status"])


if __name__ == "__main__":
    unittest.main()
