"""81-slot regeneration verification for the Phase ABI-3 static triage (Issue #476).

No private image is needed: the tests build a synthetic 81-entry image, so the
decoder and the projection are exercised without any reference ROM. What they
verify is the *regeneration* property of the provisional ledger:

* the same input produces the same 81-slot projection (determinism), and a
  changed callee byte changes it (the determinism check is sensitive);
* the 81 slots are a partition of the seven ABI-1 slots already tracked in
  ``spec/abi1_reference_review.json`` and 74 further slots, each exactly once;
* the projection carries no canonical-identity field and no execution
  permission, so it cannot be read as ROM identity or as a permission to call
  the reference BIOS.

Canonical ROM identity is NOT established here. That needs an owner-confirmed
SHA-256 (and header presence) for the reference image, which is still open on
Issue #476; a hash supplied by the caller is only a comparison value, never a
proof of identity.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import reference_rom_static_audit as audit  # noqa: E402
from environment import requires_cc65  # noqa: E402

ABI1_LEDGER = ROOT / "spec" / "abi1_reference_review.json"
ALL_SLOTS = tuple(range(audit.ENTRY_COUNT))
IDENTITY_KEY = ("sha256", "crc32", "checksum", "md5", "identity", "canonical")


def abi1_slots():
    """The seven Phase ABI-1 slots already tracked, read from their committed ledger."""
    ledger = json.loads(ABI1_LEDGER.read_text(encoding="utf-8"))
    return tuple(sorted(int(api_id.split("-")[1], 16) for api_id in ledger["scope"]["priority_api_ids"]))


def synthetic_image(overrides=None):
    """A headerless 8 KiB API bank with the 81-entry JMP table and distinct RTS callees.

    ``overrides`` maps a slot to replacement callee bytes; every callee is a
    project-own test fixture, not reference code.
    """
    bank = bytearray(b"\xff" * audit.BANK_BYTES)
    for index in ALL_SLOTS:
        offset = index * audit.ENTRY_STRIDE
        target = 0xF000 + index * 4
        bank[offset:offset + 3] = bytes([audit.JMP_ABS, target & 0xFF, target >> 8])
        callee = (overrides or {}).get(index, b"\x60")  # RTS
        bank[target - 0xE000:target - 0xE000 + len(callee)] = callee
    return bytes(bank)


def walk_keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from walk_keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_keys(value)


@requires_cc65
class RegenerationTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.image = self.directory / "synthetic.pce"
        self.image.write_bytes(synthetic_image())

    def audit_all(self):
        return audit.audit_image(self.image, ALL_SLOTS, synthetic=True)

    def test_the_81_slots_are_exactly_the_seven_abi1_slots_and_74_new_ones(self):
        result = self.audit_all()
        slots = [record["slot"] for record in result["apis"]]
        self.assertEqual(slots, list(ALL_SLOTS))
        existing = set(abi1_slots())
        self.assertEqual(len(existing), 7)
        self.assertTrue(existing <= set(slots))
        self.assertEqual(len(set(slots) - existing), 74)

    def test_each_slot_is_projected_once_with_a_matching_api_id(self):
        result = self.audit_all()
        api_ids = [record["api_id"] for record in result["apis"]]
        self.assertEqual(api_ids, [f"slot-{slot:02x}" for slot in ALL_SLOTS])
        self.assertEqual(len(api_ids), len(set(api_ids)))

    def test_the_same_input_regenerates_the_identical_projection(self):
        first = self.audit_all()
        second = self.audit_all()
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))

    def test_a_changed_callee_byte_changes_the_projection(self):
        # Sensitivity: a determinism check is only meaningful if the projection can differ at all.
        self.image.write_bytes(synthetic_image({5: b"\x58\x60"}))  # CLI; RTS
        changed = self.audit_all()
        self.image.write_bytes(synthetic_image())
        baseline = self.audit_all()
        self.assertNotEqual(json.dumps(changed, sort_keys=True), json.dumps(baseline, sort_keys=True))
        self.assertEqual(changed["apis"][5]["callee"]["hazard_counts"]["IRQ_ENABLE"], 1)
        self.assertEqual(baseline["apis"][5]["callee"]["hazard_counts"]["IRQ_ENABLE"], 0)

    def test_the_projection_carries_no_identity_or_permission_field(self):
        result = self.audit_all()
        for key in walk_keys(result):
            with self.subTest(key=key):
                self.assertFalse(any(token in key.lower() for token in IDENTITY_KEY), key)
        self.assertEqual(result["provenance"]["trust"], "LOCAL_ONLY_NOT_VERIFIED")
        self.assertEqual(result["execution_permission"], "NOT_PRODUCED_BY_THIS_TOOL")
        self.assertNotIn(result["execution_permission"], {"ALLOWED", "PERMITTED", "PASS"})
        self.assertEqual(result["scope"], "STATIC_PROFILE_ONLY")

    def test_the_jump_table_is_eighty_one_entries(self):
        result = self.audit_all()
        table = result["jump_table"]
        self.assertEqual(table["entry_count"], 81)
        self.assertEqual(table["entry_stride_bytes"], 3)
        self.assertTrue(table["all_entries_are_jmp_abs"])
        self.assertEqual(table["distinct_targets"], 81)


if __name__ == "__main__":
    unittest.main()
