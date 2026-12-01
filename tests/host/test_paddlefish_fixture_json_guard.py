#!/usr/bin/env python3
"""Wave3 pilot W1: host-only Tier0 guard for fixture JSON validity.

Scope is HOST_MODEL only and limited to exactly the SCOPED_JSON set below
(nine slot fixtures + the single-sector mode2 fixture + two #365
evidence files; the #367 TSV ledger is presence-only here). This test reads
those checked-in synthetic fixtures under tests/fixtures/ as plain JSON
text and checks their shape (parses, required keys, sane value ranges,
unique case ids). It never opens ./rom/, never runs an emulator, core,
BIOS, or build, and never executes any reference callee. It makes no claim
about fixtures outside SCOPED_JSON.

Grounding (PROJECT_CONTRACT / SAFETY_INVARIANT): every scoped slot
fixture declares itself synthetic, BLOCKED_ABI, release_eligible=false
and execution NOT_RUN; the mode2 fixture declares itself a
NON_EXECUTING_FIXTURE; the 365 rows declare a SYNTHETIC bios. This
guard pins those disciplines so a fixture edit cannot silently promote
an author-defined model to a verified BIOS claim. A PASS here is not
evidence of System Card BIOS compatibility.

File-hash note: sha256 digests are computed only as a stability aid
for reviewers (exact bytes hashed). They are informational, not a
compatibility claim, and no digest is pinned in this file.
"""
import copy
import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures"

# (filename, expected slot marker). cdstat-slot09 uses a numeric slot by design.
SLOT_FILES = {
    "cdcontnts-track-cases.json": "$0C",
    "cddinfo-slot0b-cases.json": "$0B",
    "cdfade-slot0f-cases.json": "$0F",
    "cdpause-slot08-cases.json": "$08",
    "cdpcmrd-slot0e-cases.json": "$0E",
    "cdsearch-slot07-cases.json": "$07",
    "cdstat-slot09-cases.json": 9,
    "cdsubq-slot0a-cases.json": "$0A",
    "cdsubrq-subrd-slot0d-cases.json": "$0D",
}
MODE2_FILE = "cd-read-mode2-single-sector.json"
EVIDENCE_365_FILES = (
    "365-st-boundary-evidence.json",
    "365-st-boundary-v2-evidence.json",
)
# 367 evidence is a TSV ledger, not JSON: existence-only check in 367TsvNoteTests.
TSV_367_FILE = "367_device_write_sites.tsv"

SCOPED_JSON = sorted(list(SLOT_FILES) + [MODE2_FILE] + list(EVIDENCE_365_FILES))

SLOT_REQUIRED_KEYS = (
    "schema",
    "issue",
    "slot",
    "candidate_name",
    "abi_status",
    "release_eligible",
    "execution",
    "provenance",
    "callee_abi",
    "cases",
)
MODE2_REQUIRED_KEYS = (
    "schema",
    "issue",
    "status",
    "mode",
    "gate",
    "cases",
    "fixture_sectors",
    "executes_reference_bios",
    "callee_real_core_runs",
)
EVIDENCE_365_REQUIRED_KEYS = (
    "bios",
    "issue",
    "observation_kind",
    "core_revision",
    "cases",
)

# Slot-fixture case outcomes. BLOCKED appears by design (callee-dependent
# cases that would need the reference JSR, which is never called).
SLOT_OUTCOMES = ("POSITIVE", "NEGATIVE", "UNKNOWN", "BLOCKED")
MODE2_POLARITIES = ("positive", "negative")


# Bare claim words that must never appear in a scoped fixture, even in
# lowercase (checked against upper-cased raw text with word boundaries, so
# "unverified" and "observed_vector" stay allowed). Parity with
# test_cdstat_slot09_fixture.py FORBIDDEN_WORDS.
FORBIDDEN_WORDS = ("PASS", "VERIFIED", "OBSERVED", "DEV_CALLABLE")


def forbidden_hits(raw):
    """Return the forbidden words present in raw text (case-insensitive)."""
    upper = raw.upper()
    return [word for word in FORBIDDEN_WORDS if re.search(r"\b" + word + r"\b", upper)]


def slot_promotion_reasons(doc, raw):
    """Reasons a slot fixture doc must be refused as a promotion attempt."""
    reasons = []
    if doc.get("abi_status") != "BLOCKED_ABI":
        reasons.append("abi_status must stay BLOCKED_ABI")
    if doc.get("release_eligible") is not False:
        reasons.append("release_eligible must be false")
    if doc.get("execution") != "NOT_RUN":
        reasons.append("execution must be NOT_RUN")
    for word in forbidden_hits(raw):
        reasons.append(f"forbidden word {word} present")
    return reasons


def evidence_365_promotion_reasons(doc, raw):
    """Reasons a #365 evidence doc must be refused as a promotion attempt."""
    reasons = []
    if doc.get("bios") != "SYNTHETIC":
        reasons.append("bios must stay SYNTHETIC")
    for word in forbidden_hits(raw):
        reasons.append(f"forbidden word {word} present")
    return reasons


def load_fixture(name):
    path = FIX / name
    with path.open(encoding="utf-8") as handle:
        return json.load(handle), path.read_text(encoding="utf-8")


def medium_tracks(doc):
    """Yield every author-defined medium track number declared by a fixture."""
    medium = doc.get("medium")
    if isinstance(medium, dict):
        for track in medium.get("tracks", []):
            if isinstance(track, dict) and "no" in track:
                yield track["no"]
    media = doc.get("media")
    if isinstance(media, dict):
        for medium_def in media.values():
            if isinstance(medium_def, dict):
                for track in medium_def.get("tracks", []):
                    if isinstance(track, dict) and "no" in track:
                        yield track["no"]
    io_range = doc.get("io_range")
    if isinstance(io_range, dict):
        for number in io_range.get("track_numbers", []):
            yield number


class JsonParsesTests(unittest.TestCase):
    def test_scoped_files_parse_to_dict(self):
        for name in SCOPED_JSON:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                self.assertIsInstance(doc, dict, f"{name} must be a JSON object")

    def test_scoped_files_are_non_empty(self):
        for name in SCOPED_JSON:
            with self.subTest(fixture=name):
                self.assertGreater((FIX / name).stat().st_size, 0)


class RequiredKeysTests(unittest.TestCase):
    def test_slot_fixtures_have_required_keys(self):
        for name in SLOT_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                for key in SLOT_REQUIRED_KEYS:
                    self.assertIn(key, doc, f"{name} is missing {key!r}")

    def test_mode2_fixture_has_required_keys(self):
        doc, _raw = load_fixture(MODE2_FILE)
        for key in MODE2_REQUIRED_KEYS:
            self.assertIn(key, doc, f"{MODE2_FILE} is missing {key!r}")

    def test_365_evidence_files_have_required_keys(self):
        for name in EVIDENCE_365_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                for key in EVIDENCE_365_REQUIRED_KEYS:
                    self.assertIn(key, doc, f"{name} is missing {key!r}")

    def test_case_lists_are_non_empty(self):
        for name in SCOPED_JSON:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                self.assertIsInstance(doc["cases"], list)
                self.assertGreater(len(doc["cases"]), 0, f"{name} has no cases")


class NoVerifiedClaimTests(unittest.TestCase):
    def test_slot_fixtures_stay_blocked_and_ineligible(self):
        for name in SLOT_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                self.assertEqual(doc["abi_status"], "BLOCKED_ABI")
                self.assertIs(doc["release_eligible"], False)
                self.assertEqual(doc["execution"], "NOT_RUN")

    def test_mode2_fixture_stays_non_executing(self):
        doc, _raw = load_fixture(MODE2_FILE)
        self.assertEqual(doc["status"], "NON_EXECUTING_FIXTURE")
        self.assertIs(doc["executes_reference_bios"], False)
        self.assertEqual(doc["callee_real_core_runs"], 0)
        self.assertEqual(doc["gate"]["expected_execution"], "BLOCKED")

    def test_365_evidence_stays_synthetic(self):
        for name in EVIDENCE_365_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                self.assertEqual(doc["bios"], "SYNTHETIC")
                self.assertEqual(doc["issue"], 365)

    def test_no_forbidden_word_in_scoped_raw_text(self):
        # All four bare claim words are refused case-insensitively: the raw
        # text is upper-cased before the word-boundary search, so a lowercase
        # "verified by run" insertion is still caught while "unverified" and
        # "observed_vector" stay allowed (no word boundary inside them).
        for name in SCOPED_JSON:
            with self.subTest(fixture=name):
                _doc, raw = load_fixture(name)
                self.assertEqual(
                    forbidden_hits(raw),
                    [],
                    f"{name} must not claim {forbidden_hits(raw)}",
                )


class PromotionMutantTests(unittest.TestCase):
    """In-memory mutants prove the promotion judges refuse unsafe edits."""

    def test_promotion_mutants_are_refused(self):
        slot_base, _slot_raw = load_fixture("cdstat-slot09-cases.json")
        evidence_base, _evidence_raw = load_fixture(EVIDENCE_365_FILES[0])

        def slot_doc(mutator):
            doc = copy.deepcopy(slot_base)
            mutator(doc)
            return doc, json.dumps(doc, ensure_ascii=False)

        def evidence_doc(mutator):
            doc = copy.deepcopy(evidence_base)
            mutator(doc)
            return doc, json.dumps(doc, ensure_ascii=False)

        release_doc, release_raw = slot_doc(lambda d: d.update(release_eligible=True))
        abi_doc, abi_raw = slot_doc(lambda d: d.update(abi_status="RESOLVED"))
        exec_doc, exec_raw = slot_doc(lambda d: d.update(execution="RUN"))
        verified_doc, verified_raw = slot_doc(
            lambda d: d["cases"][0].update(basis="verified by run")
        )
        bios_doc, bios_raw = evidence_doc(lambda d: d.update(bios="REAL"))
        mutants = {
            "release_eligible_true": (slot_promotion_reasons(release_doc, release_raw), "release_eligible"),
            "abi_status_resolved": (slot_promotion_reasons(abi_doc, abi_raw), "abi_status"),
            "execution_run": (slot_promotion_reasons(exec_doc, exec_raw), "execution"),
            "lowercase_verified_insertion": (
                slot_promotion_reasons(verified_doc, verified_raw),
                "VERIFIED",
            ),
            "bios_real": (evidence_365_promotion_reasons(bios_doc, bios_raw), "bios"),
        }
        for name, (reasons, needle) in mutants.items():
            with self.subTest(mutant=name):
                self.assertTrue(reasons, f"{name} must be refused")
                self.assertTrue(
                    any(needle in reason for reason in reasons),
                    f"{name}: {reasons} must mention {needle!r}",
                )


class ValueRangesTests(unittest.TestCase):
    def test_slot_ids_match(self):
        for name, expected_slot in SLOT_FILES.items():
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                self.assertEqual(doc["slot"], expected_slot)

    def test_mode2_gate_slot_and_mode(self):
        doc, _raw = load_fixture(MODE2_FILE)
        self.assertEqual(doc["gate"]["slot"], 3)
        self.assertEqual(doc["mode"]["dh"], 2)
        self.assertEqual(doc["mode"]["sectors_per_request"], 1)
        self.assertEqual(doc["fixture_sectors"], 16)

    def test_declared_medium_tracks_are_valid_track_numbers(self):
        # Only fixtures that declare a medium are checked; cdfade (playback
        # context) and cdstat (case list only) declare no medium by design.
        for name in SLOT_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                numbers = list(medium_tracks(doc))
                if not numbers:
                    self.assertNotIn("medium", doc)
                    self.assertNotIn("media", doc)
                    continue
                for number in numbers:
                    self.assertIs(type(number), int, f"{name}: non-int track {number!r}")
                    self.assertGreaterEqual(number, 1)
                    self.assertLessEqual(number, 99)

    def test_positive_case_tracks_are_valid_track_numbers(self):
        # NEGATIVE/UNKNOWN/BLOCKED cases deliberately carry out-of-range or
        # malformed track values (0, -1, 256, bool, str, ...); only POSITIVE
        # cases must name a real track on the synthetic medium. Wherever a
        # POSITIVE case carries a track field it must be a strict int 1..99
        # (bool is not an int); cases without a track field (fade/pause/pcm
        # shapes) carry no track claim and are not checked here.
        for name in SLOT_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                for case in doc["cases"]:
                    if case.get("expected") != "POSITIVE":
                        continue
                    if "track" in case:
                        value = case["track"]
                        self.assertIs(type(value), int, f"{name}:{case.get('id')}")
                        self.assertGreaterEqual(value, 1, f"{name}:{case.get('id')}")
                        self.assertLessEqual(value, 99, f"{name}:{case.get('id')}")
                    if case.get("kind") == "track":
                        value = case.get("value")
                        self.assertIs(type(value), int, f"{name}:{case.get('id')}")
                        self.assertGreaterEqual(value, 1, f"{name}:{case.get('id')}")
                        self.assertLessEqual(value, 99, f"{name}:{case.get('id')}")

    def test_slot_case_outcomes_use_known_vocabulary(self):
        for name in SLOT_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                for case in doc["cases"]:
                    self.assertIn(
                        case.get("expected"),
                        SLOT_OUTCOMES,
                        f"{name}:{case.get('id')} has unknown outcome",
                    )

    def test_mode2_cases_use_known_polarity_and_sane_lba_count(self):
        doc, _raw = load_fixture(MODE2_FILE)
        for case in doc["cases"]:
            with self.subTest(case=case.get("id")):
                self.assertIn(case.get("polarity"), MODE2_POLARITIES)
                self.assertIs(type(case["lba"]), int)
                self.assertGreaterEqual(case["lba"], 0)
                self.assertIs(type(case["count"]), int)
                self.assertGreaterEqual(case["count"], 0)

    def test_365_rows_have_case_and_row_shape(self):
        for name in EVIDENCE_365_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                self.assertEqual(doc["observation_kind"], "REAL_CORE_EXECUTION")
                self.assertRegex(str(doc["core_revision"]), r"^[0-9a-f]{40}$")
                for case in doc["cases"]:
                    self.assertIsInstance(case.get("case"), str)
                    self.assertTrue(case["case"])
                    self.assertIsInstance(case.get("row"), dict)


class DuplicateCaseTests(unittest.TestCase):
    def test_slot_and_mode2_case_ids_are_unique(self):
        for name in list(SLOT_FILES) + [MODE2_FILE]:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                ids = [case.get("id") for case in doc["cases"]]
                for ident in ids:
                    self.assertIsInstance(ident, str, f"{name} has non-string id")
                    self.assertTrue(ident, f"{name} has an empty id")
                self.assertEqual(
                    len(ids),
                    len(set(ids)),
                    f"{name} has duplicate case ids",
                )

    def test_365_case_names_are_unique(self):
        for name in EVIDENCE_365_FILES:
            with self.subTest(fixture=name):
                doc, _raw = load_fixture(name)
                names = [case.get("case") for case in doc["cases"]]
                self.assertEqual(len(names), len(set(names)))


class HashStabilityNoteTests(unittest.TestCase):
    def test_scoped_files_hash_cleanly(self):
        # Informational only: proves the exact bytes hashed, so a silent
        # fixture edit shows up as a diff here. Digests are not pinned and
        # carry no compatibility meaning.
        for name in SCOPED_JSON:
            with self.subTest(fixture=name):
                digest = hashlib.sha256((FIX / name).read_bytes()).hexdigest()
                self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_367_tsv_evidence_exists_alongside(self):
        # The #367 device-write ledger is TSV, not JSON, so it is outside
        # this JSON guard; pin only its presence and non-emptiness.
        path = FIX / TSV_367_FILE
        self.assertTrue(path.is_file(), f"{TSV_367_FILE} must exist")
        self.assertGreater(path.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
