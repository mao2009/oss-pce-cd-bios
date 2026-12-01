"""Host-only Tier1 boundary semantics for CD slots $07 / $09 / $0A / $0B / $0C.

Scope: synthetic host model only. All media below are author-defined inline
dicts with the same shape as the committed slot fixtures; no fixture file is
read or modified, no ROM or emulator is touched, and no reference callee is
called (reference JSR count stays 0).

Evidence grounding: HOST_MODEL (synthetic in-file vectors) + PROJECT_CONTRACT
(author-defined boundary model replicated from the existing slot judges).
A passing run validates only this boundary model. It is not genuine BIOS ABI
evidence: the genuine callee ABI for every slot below stays BLOCKED_ABI /
NOT_RUN with release_eligible false (pinned by the ledger test in this file).

Why the fixtures are restated, not loaded: the committed slot tests pin exact
wiring (a new reference to a fixture path or candidate string outside their
allowlist fails their suite). Restating the small synthetic media inline keeps
those pins green while covering the same boundary semantics.

Boundary axes (44 fixed vectors, VECTORS table):
- track 0 / 1 / 99 / 100 (zero, present, absent, far-absent)
- LBA -1 / 0 / max / max+1 (below medium, first LBA, last valid LBA,
  one-past-end, past-end)
- bool-vs-int strictness (True is never int 1; float/str/None refused)
- empty medium (no tracks) and unknown/malformed medium (never POSITIVE)

Slot models (replicated, fixtures unmodified):
- $07 search: POSITIVE only for an int LBA inside an *audio* track range.
- $09 stat gate: every (mode, medium) pair stays UNKNOWN with a BLOCKED
  verdict; nothing here may promote to PASS / OBSERVED / VERIFIED.
- $0A subq: POSITIVE only while PLAYING, with int track/LBA inside the
  medium and on the reported track. Track type is not consulted.
- $0B slot model: track / bcd / lba queries. BCD is strict two-digit
  upper-or-lower hex with both nibbles <= 9. Lead-out LBA is an
  author-defined POSITIVE region (last track end + 1, not measured).
- $0C track attributes: delegated to tools/cdcontnts_track_judge.judge
  (imported, not copied). Malformed media give UNKNOWN there.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import cdcontnts_track_judge as track_tool  # noqa: E402  (existing $0C judge)

POSITIVE, NEGATIVE, UNKNOWN, BLOCKED = "POSITIVE", "NEGATIVE", "UNKNOWN", "BLOCKED"

# ---------------------------------------------------------------------------
# Inline synthetic media (same shape as the committed fixtures, restated here
# so no fixture file is read or modified).
# ---------------------------------------------------------------------------

# Search / subq shape: data track 1 [0, 99], audio track 2 [100, 199].
MEDIUM_S2 = {
    "synthetic": True,
    "leadout_lba": 200,
    "tracks": [
        {"no": 1, "type": "data", "start": 0, "end": 99},
        {"no": 2, "type": "audio", "start": 100, "end": 199},
    ],
}
S2_LAST_VALID_LBA = 199  # last LBA of the audio track; lead-out is 200.

# $0B shape: data track 1 (pregap 0..149, index01 150..299) + audio track 2
# (pregap 300..449, index01 450..599); lead-out 600 is author-defined.
MEDIUM_D2 = {
    "synthetic": True,
    "leadout_lba": 600,
    "tracks": [
        {"no": 1, "type": "data", "pregap_start": 0, "index01": 150, "end": 299},
        {"no": 2, "type": "audio", "pregap_start": 300, "index01": 450, "end": 599},
    ],
}
D2_LAST_INDEX_LBA = 599  # last INDEX01 LBA; lead-out (600) is POSITIVE here.

# $0C shape: mixed-mode medium + empty medium. None means "no medium loaded".
MEDIUM_MIXED = {
    "synthetic": True,
    "leadout_lba": 300,
    "tracks": [
        {"no": 1, "type": "data", "start": 0, "end": 99},
        {"no": 2, "type": "audio", "start": 100, "end": 199},
        {"no": 3, "type": "audio", "start": 200, "end": 299},
    ],
}
MEDIUM_EMPTY = {"synthetic": True, "leadout_lba": 0, "tracks": []}

# Malformed media: well-formedness is not assumed; judges must never answer
# POSITIVE for these.
MEDIUM_UNKNOWN_SHAPE = {"synthetic": True, "leadout_lba": "200", "tracks": []}
MEDIUM_UNKNOWN_EMPTY_DICT = {}

HEX_DIGITS = "0123456789abcdefABCDEF"
STAT_MODES_SOURCED = ("0x00", "0x01")  # caller-sourced vocabulary (F02/F03)
STAT_MODE_PROBE = "0x02"  # invalid-mode probe vocabulary (F25)


# ---------------------------------------------------------------------------
# Replicated judges (logic copied from the existing slot host tests;
# fixtures unmodified, no callee executed).
# ---------------------------------------------------------------------------

def _medium_usable(medium):
    """Fail-closed shape check for the track-list media used here.

    The committed slot judges assume a well-formed medium; this boundary
    model additionally refuses malformed media (missing/non-int lead-out,
    missing track list) with NEGATIVE instead of raising, so an unknown
    medium can never read as POSITIVE.
    """
    if not isinstance(medium, dict):
        return False
    if type(medium.get("leadout_lba")) is not int:
        return False
    tracks = medium.get("tracks")
    return isinstance(tracks, list)


def search_judge(medium, track, lba):
    """Replicated $07 reference judge: audio-range membership with strict ints."""
    if not _medium_usable(medium):
        return NEGATIVE
    if type(track) is bool:
        return NEGATIVE
    if type(track) is not int or type(lba) is not int:
        return NEGATIVE
    entry = next((t for t in medium["tracks"] if t["no"] == track), None)
    if entry is None or entry["type"] != "audio":
        return NEGATIVE
    if entry["start"] <= lba <= entry["end"]:
        return POSITIVE
    return NEGATIVE


def _is_plain_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def subq_judge(state, medium, track, lba):
    """Replicated $0A reference judge: Q position valid only while PLAYING."""
    if state != "PLAYING":
        return NEGATIVE
    if not _medium_usable(medium):
        return NEGATIVE
    if not (_is_plain_int(lba) and _is_plain_int(track)):
        return NEGATIVE
    if lba < 0 or lba >= medium["leadout_lba"]:
        return NEGATIVE
    entry = next((t for t in medium["tracks"] if t["no"] == track), None)
    if entry is None:
        return NEGATIVE
    return POSITIVE if entry["start"] <= lba <= entry["end"] else NEGATIVE


def decode_bcd_strict(text):
    """Replicated $0B BCD decoder: strict two-digit hex, nibbles <= 9."""
    if type(text) is not str or len(text) != 2:
        raise ValueError("malformed BCD: wrong length")
    if any(c not in HEX_DIGITS for c in text):
        raise ValueError("malformed BCD: non-hex digit")
    hi, lo = int(text[0], 16), int(text[1], 16)
    if hi > 9 or lo > 9:
        raise ValueError("invalid BCD: nibble above 9")
    return hi * 10 + lo


def dinfo_track_result(medium, number):
    if number == 0:
        return NEGATIVE, None
    entry = next((t for t in medium["tracks"] if t["no"] == number), None)
    if entry is None:
        return NEGATIVE, None
    return POSITIVE, {"type": entry["type"], "index01": entry["index01"],
                      "end": entry["end"]}


def dinfo_judge(medium, kind, value, present=True):
    """Replicated $0B reference judge. Never a PASS/VERIFIED verdict."""
    if not present:
        return NEGATIVE
    if kind == "bcd":
        try:
            number = decode_bcd_strict(value)
        except ValueError:
            return NEGATIVE
        verdict, _ = dinfo_track_result(medium, number)
        return verdict
    if kind == "track":
        if type(value) is not int:
            return NEGATIVE
        verdict, _ = dinfo_track_result(medium, value)
        return verdict
    if kind == "lba":
        if type(value) is not int:
            return NEGATIVE
        if value == medium["leadout_lba"]:
            return POSITIVE
        if value < 0 or value > medium["leadout_lba"]:
            return NEGATIVE
        for track in medium["tracks"]:
            if track["pregap_start"] <= value < track["index01"]:
                return POSITIVE
            if track["index01"] <= value <= track["end"]:
                return POSITIVE
    return NEGATIVE


def stat_gate_boundary(mode, medium):
    """Replicated $09 outcome: any (mode, medium) stays UNKNOWN / BLOCKED.

    The committed gate refuses every promotion because the callee ABI is
    UNKNOWN. Boundary-shaped inputs (out-of-range modes, empty or malformed
    media, bool/None modes) must not change that: the verdict stays BLOCKED
    and the expectation stays UNKNOWN.
    """
    _ = (mode, medium)  # inputs are recorded, never promoted.
    return BLOCKED, UNKNOWN


# ---------------------------------------------------------------------------
# Fixed vectors: (slot, vector_id, inputs, expected).
# Count: 15 ($07) + 6 ($09) + 11 ($0A) + 12 ($0B) = 44.
# $0C is covered by dedicated tests below (12 vectors via the imported tool).
# ---------------------------------------------------------------------------

VECTORS = [
    # $07 search: audio-range membership on MEDIUM_S2.
    ("$07", "audio_start", {"track": 2, "lba": 100}, POSITIVE),
    ("$07", "audio_middle", {"track": 2, "lba": 150}, POSITIVE),
    ("$07", "audio_end_max", {"track": 2, "lba": 199}, POSITIVE),
    ("$07", "leadout_max_plus_1", {"track": 2, "lba": 200}, NEGATIVE),
    ("$07", "past_leadout", {"track": 2, "lba": 201}, NEGATIVE),
    ("$07", "before_audio_track", {"track": 2, "lba": 99}, NEGATIVE),
    ("$07", "negative_lba", {"track": 2, "lba": -1}, NEGATIVE),
    ("$07", "lba_zero_wrong_track", {"track": 2, "lba": 0}, NEGATIVE),
    ("$07", "track_zero", {"track": 0, "lba": 100}, NEGATIVE),
    ("$07", "track_one_data", {"track": 1, "lba": 0}, NEGATIVE),
    ("$07", "track_99_absent", {"track": 99, "lba": 100}, NEGATIVE),
    ("$07", "track_100_absent", {"track": 100, "lba": 100}, NEGATIVE),
    ("$07", "bool_track_strict", {"track": True, "lba": 100}, NEGATIVE),
    ("$07", "float_lba_strict", {"track": 2, "lba": 100.0}, NEGATIVE),
    ("$07", "string_lba_strict", {"track": 2, "lba": "100"}, NEGATIVE),
    # $09 stat gate: every boundary input stays UNKNOWN / BLOCKED.
    ("$09", "mode_sourced_busy", {"mode": "0x00", "medium": "synthetic-audio"}, UNKNOWN),
    ("$09", "mode_sourced_ready", {"mode": "0x01", "medium": "synthetic-audio"}, UNKNOWN),
    ("$09", "mode_probe_invalid", {"mode": "0x02", "medium": "synthetic-audio"}, UNKNOWN),
    ("$09", "mode_out_of_range", {"mode": "0x03", "medium": "synthetic-audio"}, UNKNOWN),
    ("$09", "mode_bool_strict", {"mode": True, "medium": "synthetic-audio"}, UNKNOWN),
    ("$09", "no_medium", {"mode": "0x01", "medium": "none"}, UNKNOWN),
    # $0A subq and $0B vectors are appended below via helpers.
]


def _subq_vectors():
    return [
        ("$0A", "playing_start", {"state": "PLAYING", "track": 1, "lba": 0}, POSITIVE),
        ("$0A", "playing_track1_end", {"state": "PLAYING", "track": 1, "lba": 99}, POSITIVE),
        ("$0A", "playing_audio_start", {"state": "PLAYING", "track": 2, "lba": 100}, POSITIVE),
        ("$0A", "playing_audio_end_max", {"state": "PLAYING", "track": 2, "lba": 199}, POSITIVE),
        ("$0A", "leadout_max_plus_1", {"state": "PLAYING", "track": 2, "lba": 200}, NEGATIVE),
        ("$0A", "negative_lba", {"state": "PLAYING", "track": 1, "lba": -1}, NEGATIVE),
        ("$0A", "track_zero", {"state": "PLAYING", "track": 0, "lba": 100}, NEGATIVE),
        ("$0A", "track_99_absent", {"state": "PLAYING", "track": 99, "lba": 100}, NEGATIVE),
        ("$0A", "track_100_absent", {"state": "PLAYING", "track": 100, "lba": 100}, NEGATIVE),
        ("$0A", "bool_track_strict", {"state": "PLAYING", "track": True, "lba": 100}, NEGATIVE),
        ("$0A", "not_started", {"state": "NOT_STARTED", "track": 1, "lba": 0}, NEGATIVE),
    ]


def _dinfo_vectors():
    return [
        ("$0B", "track_1", {"kind": "track", "value": 1}, POSITIVE),
        ("$0B", "track_zero", {"kind": "track", "value": 0}, NEGATIVE),
        ("$0B", "track_99_absent", {"kind": "track", "value": 99}, NEGATIVE),
        ("$0B", "track_100_absent", {"kind": "track", "value": 100}, NEGATIVE),
        ("$0B", "lba_zero_pregap", {"kind": "lba", "value": 0}, POSITIVE),
        ("$0B", "lba_last_index_max", {"kind": "lba", "value": 599}, POSITIVE),
        ("$0B", "lba_leadout_model", {"kind": "lba", "value": 600}, POSITIVE),
        ("$0B", "lba_past_leadout", {"kind": "lba", "value": 601}, NEGATIVE),
        ("$0B", "lba_negative", {"kind": "lba", "value": -1}, NEGATIVE),
        ("$0B", "bcd_01", {"kind": "bcd", "value": "01"}, POSITIVE),
        ("$0B", "bcd_00_zero", {"kind": "bcd", "value": "00"}, NEGATIVE),
        ("$0B", "bcd_10_absent", {"kind": "bcd", "value": "10"}, NEGATIVE),
    ]


# $0C vectors run through the imported tool judge.
CONTNTS_VECTORS = [
    ("mixed", 1, POSITIVE),
    ("mixed", 2, POSITIVE),
    ("mixed", 3, POSITIVE),
    ("mixed", 0, NEGATIVE),
    ("mixed", 4, NEGATIVE),
    ("mixed", 99, NEGATIVE),
    ("mixed", 100, NEGATIVE),
    ("mixed", True, NEGATIVE),
    ("mixed", "2", NEGATIVE),
    ("mixed", 2.0, NEGATIVE),
    ("none", 1, NEGATIVE),
    ("empty", 1, NEGATIVE),
]


def _contnts_medium(name):
    if name == "none":
        return None
    if name == "empty":
        return MEDIUM_EMPTY
    return MEDIUM_MIXED


def dispatch(slot, inputs):
    """Route one fixed vector to its replicated judge (or the tool judge)."""
    if slot == "$07":
        return search_judge(MEDIUM_S2, inputs["track"], inputs["lba"])
    if slot == "$09":
        _, expected = stat_gate_boundary(inputs["mode"], inputs["medium"])
        return expected
    if slot == "$0A":
        return subq_judge(inputs["state"], MEDIUM_S2, inputs["track"], inputs["lba"])
    if slot == "$0B":
        return dinfo_judge(MEDIUM_D2, inputs["kind"], inputs["value"])
    raise AssertionError(f"unknown slot in vector: {slot}")


ALL_VECTORS = (
    [v for v in VECTORS if v[0] in ("$07", "$09")] + _subq_vectors() + _dinfo_vectors()
)


class FixedVectorTests(unittest.TestCase):
    def test_vector_count_covers_the_boundary_axes(self):
        self.assertGreaterEqual(len(ALL_VECTORS), 30)
        slots = {v[0] for v in ALL_VECTORS}
        self.assertTrue({"$07", "$09", "$0A", "$0B"} <= slots)

    def test_every_fixed_vector_matches_its_expected_verdict(self):
        for slot, vid, inputs, expected in ALL_VECTORS:
            with self.subTest(slot=slot, vector=vid):
                self.assertEqual(dispatch(slot, inputs), expected)

    def test_vector_ids_are_unique(self):
        ids = [(v[0], v[1]) for v in ALL_VECTORS]
        self.assertEqual(len(ids), len(set(ids)))


class SearchBoundaryTests(unittest.TestCase):
    """$07 search: audio-range membership, strict ints, off-by-one lead-out."""

    def test_audio_interior_is_positive_and_edges_flip(self):
        self.assertEqual(search_judge(MEDIUM_S2, 2, 100), POSITIVE)
        self.assertEqual(search_judge(MEDIUM_S2, 2, S2_LAST_VALID_LBA), POSITIVE)
        self.assertEqual(search_judge(MEDIUM_S2, 2, S2_LAST_VALID_LBA + 1), NEGATIVE)

    def test_track_boundaries_zero_one_99_100(self):
        for track in (0, 1, 99, 100):
            with self.subTest(track=track):
                self.assertEqual(search_judge(MEDIUM_S2, track, 100), NEGATIVE)
        self.assertEqual(search_judge(MEDIUM_S2, 1, 0), NEGATIVE)

    def test_lba_boundaries_minus1_zero_max_maxplus1(self):
        self.assertEqual(search_judge(MEDIUM_S2, 2, -1), NEGATIVE)
        self.assertEqual(search_judge(MEDIUM_S2, 2, 0), NEGATIVE)
        self.assertEqual(search_judge(MEDIUM_S2, 2, S2_LAST_VALID_LBA), POSITIVE)
        self.assertEqual(search_judge(MEDIUM_S2, 2, S2_LAST_VALID_LBA + 1), NEGATIVE)

    def test_bool_is_never_int_one(self):
        self.assertEqual(search_judge(MEDIUM_S2, True, 100), NEGATIVE)
        alt = {"tracks": [{"no": 1, "type": "audio", "start": 0, "end": 99}],
               "leadout_lba": 100, "synthetic": True}
        self.assertEqual(search_judge(alt, True, 50), NEGATIVE)
        self.assertEqual(search_judge(alt, 1, 50), POSITIVE)

    def test_empty_and_unknown_media_never_positive(self):
        self.assertEqual(search_judge(MEDIUM_EMPTY, 1, 0), NEGATIVE)
        self.assertEqual(search_judge(MEDIUM_UNKNOWN_SHAPE, 1, 0), NEGATIVE)
        self.assertEqual(search_judge(MEDIUM_UNKNOWN_EMPTY_DICT, 1, 0), NEGATIVE)


class StatGateBoundaryTests(unittest.TestCase):
    """$09 stat gate: boundary inputs stay UNKNOWN / BLOCKED, never promote."""

    def test_sourced_modes_and_probe_stay_unknown(self):
        for mode in (STAT_MODES_SOURCED + (STAT_MODE_PROBE,)):
            with self.subTest(mode=mode):
                self.assertEqual(stat_gate_boundary(mode, "synthetic-audio"), (BLOCKED, UNKNOWN))

    def test_out_of_range_and_malformed_modes_stay_unknown(self):
        for mode in ("0x03", "0x7F", True, False, None, 1.0, ""):
            with self.subTest(mode=repr(mode)):
                self.assertEqual(stat_gate_boundary(mode, "synthetic-audio"), (BLOCKED, UNKNOWN))

    def test_empty_and_unknown_media_stay_unknown(self):
        for medium in ("none", "", None, {}, {"tracks": []}):
            with self.subTest(medium=repr(medium)):
                self.assertEqual(stat_gate_boundary("0x01", medium), (BLOCKED, UNKNOWN))


class SubqBoundaryTests(unittest.TestCase):
    """$0A subq: PLAYING-gated position, strict ints, lead-out edge."""

    def test_playing_interior_positive_and_leadout_flips(self):
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 2, 100), POSITIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 2, S2_LAST_VALID_LBA), POSITIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 2, S2_LAST_VALID_LBA + 1), NEGATIVE)

    def test_track_boundaries_zero_one_99_100(self):
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 1, 0), POSITIVE)
        for track in (0, 99, 100):
            with self.subTest(track=track):
                self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, track, 100), NEGATIVE)

    def test_lba_boundaries_minus1_zero_max_maxplus1(self):
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 1, -1), NEGATIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 1, 0), POSITIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 2, S2_LAST_VALID_LBA), POSITIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 2, S2_LAST_VALID_LBA + 1), NEGATIVE)

    def test_bool_and_malformed_types_refused(self):
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, True, 100), NEGATIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 2, 100.0), NEGATIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 2, "100"), NEGATIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, None, 100), NEGATIVE)

    def test_non_playing_states_have_no_position(self):
        for state in ("NOT_STARTED", "STOPPED", "PAUSED", "playing", ""):
            with self.subTest(state=state):
                self.assertEqual(subq_judge(state, MEDIUM_S2, 2, 150), NEGATIVE)

    def test_empty_and_unknown_media_never_positive(self):
        self.assertEqual(subq_judge("PLAYING", MEDIUM_EMPTY, 1, 0), NEGATIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_UNKNOWN_SHAPE, 1, 0), NEGATIVE)


class DinfoBoundaryTests(unittest.TestCase):
    """$0B model: track / bcd / lba boundaries with strict BCD and lead-out."""

    def test_track_boundaries_zero_one_99_100(self):
        self.assertEqual(dinfo_judge(MEDIUM_D2, "track", 1), POSITIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "track", 2), POSITIVE)
        for value in (0, 3, 99, 100):
            with self.subTest(value=value):
                self.assertEqual(dinfo_judge(MEDIUM_D2, "track", value), NEGATIVE)

    def test_lba_boundaries_minus1_zero_max_leadout_past(self):
        self.assertEqual(dinfo_judge(MEDIUM_D2, "lba", -1), NEGATIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "lba", 0), POSITIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "lba", D2_LAST_INDEX_LBA), POSITIVE)
        # Lead-out is an author-defined POSITIVE region (differs from $07/$0A).
        self.assertEqual(dinfo_judge(MEDIUM_D2, "lba", 600), POSITIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "lba", 601), NEGATIVE)

    def test_bool_and_malformed_lba_refused(self):
        self.assertEqual(dinfo_judge(MEDIUM_D2, "lba", True), NEGATIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "lba", 150.0), NEGATIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "track", True), NEGATIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "track", 2.0), NEGATIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "track", "2"), NEGATIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "track", None), NEGATIVE)

    def test_strict_bcd_boundaries(self):
        self.assertEqual(dinfo_judge(MEDIUM_D2, "bcd", "01"), POSITIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "bcd", "02"), POSITIVE)
        for value in ("00", "10", "99", "0A", "3F", "A0", "F1", "2", "G1", "0a", 1, True, None):
            with self.subTest(value=repr(value)):
                self.assertEqual(dinfo_judge(MEDIUM_D2, "bcd", value), NEGATIVE)

    def test_no_medium_present_is_always_negative(self):
        for query in ({"kind": "track", "value": 1}, {"kind": "bcd", "value": "02"},
                      {"kind": "lba", "value": 150}):
            with self.subTest(query=query):
                self.assertEqual(dinfo_judge(MEDIUM_D2, query["kind"], query["value"],
                                             present=False), NEGATIVE)


class ContntsBoundaryTests(unittest.TestCase):
    """$0C track attributes via the imported tool judge (not a copy)."""

    def test_tool_judge_matches_every_fixed_vector(self):
        for media_name, track, expected in CONTNTS_VECTORS:
            with self.subTest(media=media_name, track=repr(track)):
                verdict, _ = track_tool.judge(_contnts_medium(media_name), track)
                self.assertEqual(verdict, expected)

    def test_track_boundaries_zero_one_99_100(self):
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, 1)[0], POSITIVE)
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, 3)[0], POSITIVE)
        for track in (0, 4, 99, 100):
            with self.subTest(track=track):
                self.assertEqual(track_tool.judge(MEDIUM_MIXED, track)[0], NEGATIVE)

    def test_bool_is_never_int_one(self):
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, True)[0], NEGATIVE)
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, False)[0], NEGATIVE)
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, 1)[0], POSITIVE)

    def test_empty_none_and_malformed_media_never_positive(self):
        verdict, _ = track_tool.judge(None, 1)
        self.assertEqual(verdict, NEGATIVE)
        verdict, _ = track_tool.judge(MEDIUM_EMPTY, 1)
        self.assertEqual(verdict, NEGATIVE)
        for bad in (MEDIUM_UNKNOWN_SHAPE, MEDIUM_UNKNOWN_EMPTY_DICT, {"synthetic": False}):
            with self.subTest(medium=repr(bad)[:40]):
                verdict, _ = track_tool.judge(bad, 1)
                self.assertIn(verdict, (NEGATIVE, UNKNOWN))
                self.assertNotEqual(verdict, POSITIVE)


class MetamorphicTests(unittest.TestCase):
    """Metamorphic relations: one-step boundary moves flip or hold verdicts."""

    def test_max_to_maxplus1_flips_positive_to_negative(self):
        self.assertEqual((search_judge(MEDIUM_S2, 2, S2_LAST_VALID_LBA),
                          search_judge(MEDIUM_S2, 2, S2_LAST_VALID_LBA + 1)),
                         (POSITIVE, NEGATIVE))
        self.assertEqual((subq_judge("PLAYING", MEDIUM_S2, 2, S2_LAST_VALID_LBA),
                          subq_judge("PLAYING", MEDIUM_S2, 2, S2_LAST_VALID_LBA + 1)),
                         (POSITIVE, NEGATIVE))
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, 3)[0], POSITIVE)
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, 4)[0], NEGATIVE)

    def test_track_zero_is_negative_everywhere(self):
        self.assertEqual(search_judge(MEDIUM_S2, 0, 0), NEGATIVE)
        self.assertEqual(subq_judge("PLAYING", MEDIUM_S2, 0, 0), NEGATIVE)
        self.assertEqual(dinfo_judge(MEDIUM_D2, "track", 0), NEGATIVE)
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, 0)[0], NEGATIVE)

    def test_bool_true_never_equals_int_one(self):
        pairs = [
            search_judge(MEDIUM_S2, True, 100) == search_judge(MEDIUM_S2, 1, 100),
            track_tool.judge(MEDIUM_MIXED, True)[0] == track_tool.judge(MEDIUM_MIXED, 1)[0],
        ]
        self.assertEqual(search_judge(MEDIUM_S2, True, 100), NEGATIVE)
        self.assertEqual(track_tool.judge(MEDIUM_MIXED, True)[0], NEGATIVE)
        # Where int 1 is POSITIVE, True must differ (strictness holds).
        alt = {"tracks": [{"no": 1, "type": "audio", "start": 0, "end": 99}],
               "leadout_lba": 100, "synthetic": True}
        self.assertNotEqual(search_judge(alt, True, 50), search_judge(alt, 1, 50))
        self.assertNotEqual(pairs[1], True)

    def test_lenient_judges_are_caught_by_negatives(self):
        def lenient_search(track, lba):
            if type(track) is not int or type(lba) is not int:
                return NEGATIVE
            return POSITIVE if 0 <= lba < MEDIUM_S2["leadout_lba"] else NEGATIVE

        caught = [vid for slot, vid, inputs, expected in ALL_VECTORS
                  if slot == "$07" and expected == NEGATIVE
                  and lenient_search(inputs["track"], inputs["lba"]) == POSITIVE]
        self.assertGreaterEqual(len(caught), 1)

        def lenient_subq(track, lba):
            return POSITIVE if _is_plain_int(track) and _is_plain_int(lba) else NEGATIVE

        caught_subq = [vid for slot, vid, inputs, expected in ALL_VECTORS
                       if slot == "$0A" and expected == NEGATIVE
                       and lenient_subq(inputs["track"], inputs["lba"]) == POSITIVE]
        self.assertGreaterEqual(len(caught_subq), 1)

    def test_stat_gate_never_promotes(self):
        for slot, vid, inputs, expected in ALL_VECTORS:
            if slot != "$09":
                continue
            with self.subTest(vector=vid):
                self.assertEqual(expected, UNKNOWN)
                self.assertEqual(stat_gate_boundary(inputs["mode"], inputs["medium"]),
                                 (BLOCKED, UNKNOWN))


class LedgerPinTests(unittest.TestCase):
    """Project-contract pin: genuine slot rows stay NOT_RUN / unexecuted.

    Reads only spec/api_contracts.json by integer slot (no candidate strings
    for the wiring-pinned slot), so this file adds no new wiring references.
    """

    def test_genuine_rows_stay_not_run_and_unexecuted(self):
        contracts = json.loads((ROOT / "spec" / "api_contracts.json").read_text(encoding="utf-8"))
        by_slot = {entry.get("slot"): entry for entry in contracts["apis"]}
        for slot in (7, 9, 10, 11, 12):
            with self.subTest(slot=slot):
                row = by_slot[slot]
                self.assertEqual(row["verification"]["status"], "NOT_RUN")
                self.assertIs(row["verification"]["executed_callee"], False)
                self.assertEqual(row["verification"]["evidence"], [])
                self.assertEqual(row["mapping_status"], "HYPOTHESIS")


if __name__ == "__main__":
    unittest.main()
