"""Issue #1274 CR-02: the #1248 real-core scenario judge must require the stop observation.

The integration script `geargrafx_1248_normal_boot.py` used to compute its verdict
only from VRAM/palette/frame stability. A probe response with `DONE.reached_idle
= false` and no `idle_loop` checkpoint therefore passed. This host test feeds
synthetic probe responses to the pure judge: the legacy expression accepts the
missing-stop mutant (RED evidence), the current judge rejects every such mutant.

Host-only: no cc65, no Geargrafx, no ROM build.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))

import geargrafx_1248_normal_boot as N  # noqa: E402

EXP = ([1] * 16, [2] * 1408, [3] * 1024)  # (palette, tile words, BAT words), linked dump sizes
IDLE = 0xF028


def observation(*, reached_idle=True, checkpoint=True, pc=IDLE, a=3, x=3,
                wrapper=True, main=True, mainret=True, done=True, frames=True):
    o = {
        "VRAM": [{"bat_words_hex": "".join(f"{w:04x}" for w in EXP[2]),
                  "tile_words_hex": "".join(f"{w:04x}" for w in EXP[1])}],
        "PALETTE": [{"words": list(EXP[0])}],
        "FRAME": ([{"fnv1a64": "same", "nonzero_bytes": 10},
                   {"fnv1a64": "same", "nonzero_bytes": 10}] if frames else []),
        "CKPT": ([{"name": "idle_loop", "pc": pc, "a": a, "x": x}] if checkpoint else []),
        "DONE": ([{"reached_idle": reached_idle, "seen_wrapper": wrapper,
                   "seen_main": main, "seen_mainret": mainret}] if done else []),
    }
    return o


def legacy_verdict(o, want_match=True):
    """The pre-#1274 verdict expression, kept only to prove what it accepted."""
    v = o["VRAM"][0]
    got_bat = [int(v["bat_words_hex"][i:i + 4], 16) for i in range(0, len(v["bat_words_hex"]), 4)]
    got_tiles = [int(v["tile_words_hex"][i:i + 4], 16) for i in range(0, len(v["tile_words_hex"]), 4)]
    cmp_ = N.compare_vram(got_bat, got_tiles, EXP)
    pal_ok = o["PALETTE"][0]["words"] == EXP[0]
    frames = o.get("FRAME", [])
    stable = len(frames) == 2 and frames[0]["fnv1a64"] == frames[1]["fnv1a64"]
    ok_vram = cmp_["bat_mismatched"] == 0 and cmp_["tile_mismatched"] == 0
    frame_ok = stable and (not want_match or (frames and frames[0]["nonzero_bytes"] > 0))
    return (ok_vram == want_match) and (pal_ok or not want_match) and frame_ok


class JudgeScenarioTests(unittest.TestCase):
    def test_valid_observation_is_accepted(self):
        result = N.judge_scenario(observation(), EXP, True, IDLE, (3, 3))
        self.assertTrue(result["verdict"])
        self.assertEqual(result["idle"]["pc"], IDLE)

    def test_legacy_expression_accepted_the_missing_stop(self):
        # RED evidence for the review finding: the old verdict only looked at
        # VRAM/palette/frames, so a logo-rendered run that never reached the
        # stop address was a PASS.
        o = observation(reached_idle=False, checkpoint=False)
        self.assertTrue(legacy_verdict(o))

    def test_missing_stop_is_rejected(self):
        cases = {
            "done_missing": observation(done=False),
            "reached_idle_false": observation(reached_idle=False),
            "checkpoint_missing": observation(checkpoint=False),
            "checkpoint_pc_wrong": observation(pc=IDLE + 1),
            "media_state_wrong": observation(a=2, x=2),
            "logo_ok_but_no_stop": observation(reached_idle=False, checkpoint=False),
            "duplicate_done": observation(),
        }
        cases["duplicate_done"]["DONE"].append(dict(cases["duplicate_done"]["DONE"][0]))
        for name, o in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                N.judge_scenario(o, EXP, True, IDLE, (3, 3))

    def test_expected_ax_is_optional_for_other_configurations(self):
        # The stub variants stop in their own loop with A/X from the reset prefix;
        # their caller passes that pair explicitly.
        o = observation(pc=0xE80C, a=0xF8, x=0xFF)
        N.judge_scenario(o, EXP, True, 0xE80C, (0xF8, 0xFF))
        with self.assertRaises(ValueError):
            N.judge_scenario(o, EXP, True, 0xE80C, (3, 3))


if __name__ == "__main__":
    unittest.main()
