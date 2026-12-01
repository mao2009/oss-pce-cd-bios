"""81-slot coverage-map pin test (Wave3 W12, OBSERVATION_ONLY).

Host-only Tier0: parses ``spec/api_slots.json`` and
``spec/dev_implementations.json`` as a coverage map, pins 81 rows,
counts DEV vs stub as an informational ledger observation, and pins
that at least one host test file exists per area group (A-F) via a
filename scan.

This is an OBSERVATION_ONLY ledger guard, not a success claim:
it never executes a ROM, never touches an emulator, never reads a
private image, never builds, and never marks any System Card ABI as
VERIFIED. Reference-ABI VERIFIED stays 0/81; every DEV ledger row
stays on the DEV-ROM axis only.

Groups (Area column of docs/api-inventory.md, 16+8+6+33+9+9 = 81):
  A CD     slots 0-15
  B ADPCM  slots 16-23
  C BURAM  slots 24-29
  D EX     slots 30-62
  E MATH   slots 63-71
  F EXT    slots 72-80 (dispatchers + provisional names)

Filename-scan patterns (informational existence pins, not behavior
proof): each group must match >= 1 file under tests/host/.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API_SLOTS_FILE = ROOT / "spec" / "api_slots.json"
DEV_LEDGER_FILE = ROOT / "spec" / "dev_implementations.json"
HOST_TEST_DIR = ROOT / "tests" / "host"

# Informational pin of the current ledger observation (DEV-only axis,
# unverified against any reference System Card). If the ledger grows a
# new DEV override this pin fails loudly so the map is updated.
EXPECTED_DEV_IDS = frozenset(
    {30, 33, 34, 35, 46, 58, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 79}
)
EXPECTED_DEV_COUNT = 18
EXPECTED_STUB_COUNT = 63

GROUPS = {
    # group: (label, range inclusive, filename regex over tests/host/*.py)
    "A": ("CD", range(0, 16), re.compile(r"(^|_)cd")),
    "B": ("ADPCM", range(16, 24), re.compile(r"(^|_)ad_")),
    "C": ("BURAM", range(24, 30), re.compile(r"(bm_|buram)")),
    "D": ("EX", range(30, 63), re.compile(r"(^|_)(ex_|api_)")),
    "E": ("MATH", range(63, 72), re.compile(r"(^|_)ma_")),
    "F": (
        "EXT",
        range(72, 81),
        re.compile(
            r"(slot4a|psg|grp|memopen|color|stream"
            r"|api_table|public_api_ledger|geargrafx_slots"
            r"|reference_jsr_gate)"
        ),
    ),
}


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _api_slots():
    return _load_json(API_SLOTS_FILE)["slots"]


def _dev_slots():
    return _load_json(DEV_LEDGER_FILE)["slots"]


def _host_test_names():
    return sorted(
        p.name for p in HOST_TEST_DIR.glob("test_*.py") if p.is_file()
    )


class CovermapRowCountTests(unittest.TestCase):
    def test_api_slots_has_81_rows(self):
        self.assertEqual(len(_api_slots()), 81)

    def test_dev_ledger_has_81_rows(self):
        self.assertEqual(len(_dev_slots()), 81)

    def test_slot_ids_cover_0_to_80_in_both_files(self):
        self.assertEqual(
            sorted(s["id"] for s in _api_slots()), list(range(81))
        )
        self.assertEqual(
            sorted(s["id"] for s in _dev_slots()), list(range(81))
        )

    def test_no_duplicate_ids_in_either_file(self):
        api_ids = [s["id"] for s in _api_slots()]
        dev_ids = [s["id"] for s in _dev_slots()]
        self.assertEqual(len(set(api_ids)), 81)
        self.assertEqual(len(set(dev_ids)), 81)

    def test_candidate_names_agree_between_ledgers(self):
        api_names = {s["id"]: s["candidate_name"] for s in _api_slots()}
        for entry in _dev_slots():
            with self.subTest(slot=entry["id"]):
                self.assertEqual(
                    entry["candidate_name"], api_names[entry["id"]]
                )


class CovermapGroupPartitionTests(unittest.TestCase):
    def test_groups_partition_all_81_slots_without_overlap(self):
        covered = []
        for _label, span, _pat in GROUPS.values():
            covered.extend(span)
        self.assertEqual(sorted(covered), list(range(81)))

    def test_group_sizes_match_inventory_areas(self):
        sizes = {g: len(span) for g, (_l, span, _p) in GROUPS.items()}
        self.assertEqual(
            sizes, {"A": 16, "B": 8, "C": 6, "D": 33, "E": 9, "F": 9}
        )

    def test_group_a_cd_has_host_tests(self):
        names = _host_test_names()
        hits = [n for n in names if GROUPS["A"][2].search(n)]
        self.assertGreaterEqual(len(hits), 1, "group A (CD) has no test file")

    def test_group_b_adpcm_has_host_tests(self):
        names = _host_test_names()
        hits = [n for n in names if GROUPS["B"][2].search(n)]
        self.assertGreaterEqual(
            len(hits), 1, "group B (ADPCM) has no test file"
        )

    def test_group_c_buram_has_host_tests(self):
        names = _host_test_names()
        hits = [n for n in names if GROUPS["C"][2].search(n)]
        self.assertGreaterEqual(
            len(hits), 1, "group C (BURAM) has no test file"
        )

    def test_group_d_ex_has_host_tests(self):
        names = _host_test_names()
        hits = [n for n in names if GROUPS["D"][2].search(n)]
        self.assertGreaterEqual(len(hits), 1, "group D (EX) has no test file")

    def test_group_e_math_has_host_tests(self):
        names = _host_test_names()
        hits = [n for n in names if GROUPS["E"][2].search(n)]
        self.assertGreaterEqual(
            len(hits), 1, "group E (MATH) has no test file"
        )

    def test_group_f_ext_has_host_tests(self):
        names = _host_test_names()
        hits = [n for n in names if GROUPS["F"][2].search(n)]
        self.assertGreaterEqual(
            len(hits), 1, "group F (EXT) has no test file"
        )


class CovermapDevStubCountTests(unittest.TestCase):
    """DEV vs stub counts are informational ledger observations only."""

    def _split(self):
        dev = sorted(
            s["id"] for s in _dev_slots() if s.get("implementation") is not None
        )
        stub = sorted(
            s["id"] for s in _dev_slots() if s.get("implementation") is None
        )
        return dev, stub

    def test_dev_plus_stub_covers_all_81(self):
        dev, stub = self._split()
        self.assertEqual(len(dev) + len(stub), 81)
        self.assertEqual(sorted(dev + stub), list(range(81)))

    def test_dev_count_is_18_informational(self):
        dev, _stub = self._split()
        self.assertEqual(len(dev), EXPECTED_DEV_COUNT)

    def test_stub_count_is_63_informational(self):
        _dev, stub = self._split()
        self.assertEqual(len(stub), EXPECTED_STUB_COUNT)

    def test_dev_id_set_matches_expected_observation(self):
        dev, _stub = self._split()
        self.assertEqual(frozenset(dev), EXPECTED_DEV_IDS)

    def test_every_dev_row_has_source_license_provenance_shape(self):
        for entry in _dev_slots():
            if entry.get("implementation") is None:
                continue
            with self.subTest(slot=entry["id"]):
                impl = entry["implementation"]
                self.assertIsInstance(impl.get("source"), str)
                self.assertTrue(impl["source"].strip())
                self.assertIsInstance(impl.get("license"), str)
                self.assertTrue(impl["license"].strip())


class CovermapNoVerifiedTests(unittest.TestCase):
    """Fail if VERIFIED appears as a row claim.

    Row-level check only (``state`` / ``abi_contract.status``). Prose
    occurrences of the word VERIFIED in scope notes or disclaimers
    (e.g. "VERIFIED is never set here") are not row claims and must
    not trip this guard; the dedicated disclaimer test below pins why.
    """

    def test_no_slot_state_is_verified(self):
        bad = [
            s["id"] for s in _dev_slots() if s.get("state") == "VERIFIED"
        ]
        self.assertEqual(bad, [])

    def test_no_abi_contract_status_is_verified(self):
        bad = [
            s["id"]
            for s in _dev_slots()
            if isinstance(s.get("abi_contract"), dict)
            and s["abi_contract"].get("status") == "VERIFIED"
        ]
        self.assertEqual(bad, [])

    def test_all_rows_remain_not_ready(self):
        bad = [
            (s["id"], s.get("state"))
            for s in _dev_slots()
            if s.get("state") != "NOT_READY"
        ]
        self.assertEqual(bad, [])

    def test_scope_disclaimer_wording_is_not_a_row_claim(self):
        # Documents the prose-vs-claim distinction: the ledger scope note
        # contains the substring "VERIFIED" as a never-set disclaimer,
        # while zero rows claim it. A naive whole-file substring check
        # would false-positive here; row checks above are the gate.
        raw = DEV_LEDGER_FILE.read_text(encoding="utf-8")
        self.assertIn("VERIFIED", raw)
        ledger = _load_json(DEV_LEDGER_FILE)
        verified_rows = sum(
            1
            for s in ledger["slots"]
            if s.get("state") == "VERIFIED"
            or (
                isinstance(s.get("abi_contract"), dict)
                and s["abi_contract"].get("status") == "VERIFIED"
            )
        )
        self.assertEqual(verified_rows, 0)

    def test_release_eligible_stays_false(self):
        ledger = _load_json(DEV_LEDGER_FILE)
        self.assertIs(ledger["release_eligible"], False)


class CovermapLedgerHygieneTests(unittest.TestCase):
    def test_api_slots_schema_version_is_1(self):
        self.assertEqual(_load_json(API_SLOTS_FILE)["schema_version"], 1)

    def test_dev_ledger_schema_version_is_1(self):
        self.assertEqual(_load_json(DEV_LEDGER_FILE)["schema_version"], 1)

    def test_every_dev_row_carries_approval_and_evidence_keys(self):
        for entry in _dev_slots():
            with self.subTest(slot=entry["id"]):
                self.assertIn("approval", entry)
                self.assertIn("host_evidence", entry)
                self.assertIn("real_core_evidence", entry)

    def test_every_api_slot_has_candidate_name(self):
        for slot in _api_slots():
            with self.subTest(slot=slot["id"]):
                self.assertIsInstance(slot.get("candidate_name"), str)
                self.assertTrue(slot["candidate_name"].strip())


if __name__ == "__main__":
    unittest.main()
