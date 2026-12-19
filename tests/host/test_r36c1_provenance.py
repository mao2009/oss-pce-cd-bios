"""R36-C1: bind dev-multibank provenance inputs to actual profile/map/root.

Focused host regressions for the provenance hole where the formal dev-multibank
map hash could be bypassed by an experimental-map key, and where map/root/profile
binding was too permissive.
"""
from __future__ import annotations

import shutil

import copy
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import sys
sys.path.insert(0, str(ROOT / "tools"))

from build_multibank_experimental import (  # noqa: E402
    PROFILE_ID,
    _KNOWN_MAP_KEYS,
    map_required_multibank_input_keys,
    multibank_inputs,
    run_profile,
    verify_multibank_manifest,
)
from environment import requires_cc65  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, data: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)
    return path


def _make_dev_multibank_root(tmp: str) -> Path:
    """Minimal synthetic root for a non-empty dev-multibank map (slot $10)."""
    root = Path(tmp) / "root"
    (root / "src" / "overrides").mkdir(parents=True)
    (root / "src" / "trampoline").mkdir(parents=True)
    (root / "src" / "bank1").mkdir(parents=True)
    (root / "spec").mkdir(parents=True)
    (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                root / "tests" / "integration" / "ipl_loader_rom.s")
    # Real build inputs required by the formal path.
    for rel in ("src/boot.s", "src/boot_cd_continue.s", "src/cd_media_state.s", "src/cd_toc_select.s", "src/cd_load_exec_probe.s",
            "src/bank0.cfg", "src/bank1.cfg", "src/trampoline/far_call.inc"):
        _write(root / rel, (ROOT / rel).read_bytes())
    slot = 0x10
    slot_hex = f"{slot:02X}"
    entry = 0xE000 + 3 * slot
    _write(
        root / "src" / "overrides" / f"slot_{slot_hex}.s",
        f'.setcpu "huc6280"\n.segment "OVERRIDES"\n.export api_slot_{slot_hex}\napi_slot_{slot_hex}:\n    rts\n',
    )
    _write(
        root / "src" / "trampoline" / f"multibank_dispatcher_{slot_hex}.s",
        f'.setcpu "huc6280"\n.segment "OVERRIDES"\n.export api_slot_{slot_hex}\nFAR_BANK = 1\napi_slot_{slot_hex}:\n.include "far_call.inc"\n',
    )
    _write(
        root / "src" / "bank1" / f"slot_{slot_hex}_bank1.s",
        f'.setcpu "huc6280"\n.segment "CODE"\n.export api_slot_{slot_hex}\napi_slot_{slot_hex}:\n    clc\n    lda #$A5\n    rts\n',
    )
    _write(
        root / "spec" / "multibank_map_dev.json",
        json.dumps({
            "schema_version": 1,
            "profile": "dev-multibank",
            "slots": {
                slot_hex: {
                    "bank": 1,
                    "dispatcher": "bank0",
                    "body": "bank1",
                    "entry": f"0x{entry:04X}",
                    "body_start": "0xC000",
                }
            },
            "banks": {
                "0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7},
                "1": {"role": f"proof_slot_{slot_hex}", "window": "0xC000-0xDFFF", "mpr": 6},
            },
            "shared_routines": {"bank0": []},
        }, indent=2) + "\n",
    )
    # Canonical provenance requires a git repo at the source root.
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.invalid"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True, capture_output=True)
    return root


def _manifest_from_build(out: Path) -> dict:
    return json.loads((out / "manifest.json").read_text(encoding="utf-8"))


def _clean_for_positive(manifest: dict) -> dict:
    # Normalize dirty flag for hash/binding positives in a dirty worktree.
    m = copy.deepcopy(manifest)
    m["working_tree_dirty"] = False
    return m


class R36C1ProvenanceBindingTests(unittest.TestCase):
    def test_map_required_keys_derived_from_actual_dev_map(self):
        dev_map = json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))
        keys = set(map_required_multibank_input_keys(dev_map, map_key="spec/multibank_map_dev.json", profile="dev-multibank"))
        self.assertIn("spec/multibank_map_dev.json", keys)
        self.assertNotIn("spec/multibank_map.json", keys)
        # Keys are derived from the actual dev map content (not hardcoded legacy).
        if "3F" in (dev_map.get("slots") or {}):
            self.assertIn("src/bank1/slot_3F_bank1.s", keys)
            self.assertIn("src/trampoline/multibank_dispatcher.s", keys)
            self.assertIn("src/bank1.cfg", keys)
        if "34" not in (dev_map.get("slots") or {}):
            self.assertNotIn("src/bank2/slot_34_bank2.s", keys)
            self.assertNotIn("src/trampoline/multibank_dispatcher_34.s", keys)
        if "45" not in (dev_map.get("slots") or {}):
            self.assertNotIn("src/bank3/slot_45_bank3.s", keys)
            self.assertNotIn("src/trampoline/multibank_dispatcher_45.s", keys)

    def test_map_required_keys_include_experimental_map_inputs(self):
        exp_map = json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))
        keys = set(map_required_multibank_input_keys(exp_map, map_key="spec/multibank_map.json", profile=PROFILE_ID))
        self.assertIn("spec/multibank_map.json", keys)
        self.assertIn("src/bank1.cfg", keys)
        self.assertIn("src/bank2.cfg", keys)
        self.assertIn("src/bank3.cfg", keys)
        self.assertIn("src/bank1/slot_3F_bank1.s", keys)
        self.assertIn("src/bank2/slot_34_bank2.s", keys)
        self.assertIn("src/bank3/slot_45_bank3.s", keys)

    def test_multibank_inputs_reject_root_outside_map_path(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            (root / "src" / "overrides").mkdir(parents=True)
            (root / "spec").mkdir(parents=True)
            (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                        root / "tests" / "integration" / "ipl_loader_rom.s")
            # copy minimal real inputs
            for rel in ("src/bank0.cfg", "src/trampoline/far_call.inc"):
                _write(root / rel, (ROOT / rel).read_bytes())
            outside = Path(td) / "outside_map.json"
            outside.write_text((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                multibank_inputs({}, frozenset(), root=root, map_path=outside)
            self.assertIn("inside root", str(ctx.exception))

    def test_multibank_inputs_dev_map_does_not_track_experimental_map_or_unused_3f(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_dev_multibank_root(td)
            tracked = multibank_inputs({}, frozenset(), root=root, map_path=root / "spec" / "multibank_map_dev.json")
            self.assertIn("spec/multibank_map_dev.json", tracked)
            self.assertNotIn("spec/multibank_map.json", tracked)
            self.assertNotIn("src/bank1/slot_3F_bank1.s", tracked)
            self.assertNotIn("src/trampoline/multibank_dispatcher.s", tracked)
            # Slot $10 is mapped in dev-multibank: its placeholder override must be tracked.
            self.assertIn("src/overrides/slot_10.s", tracked)

    @requires_cc65
    def test_formal_map_hash_missing_but_experimental_key_present_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_dev_multibank_root(td)
            out = Path(td) / "out"
            run_profile(out, "debug", profile_id="dev-multibank", rom_name="dev-only-not-compatible-syscard3.pce",
                        root=root, map_path=root / "spec" / "multibank_map_dev.json")
            manifest = _clean_for_positive(_manifest_from_build(out))
            # Simulate old/bad manifest: drop formal dev-map key, inject experimental key.
            # The experimental map file exists in root so the only reason for rejection is
            # the missing required dev-map key (not an unreadable file).
            _write(root / "spec" / "multibank_map.json", (ROOT / "spec" / "multibank_map.json").read_bytes())
            rec = manifest["multibank_inputs_sha256"]
            self.assertIn("spec/multibank_map_dev.json", rec)
            del rec["spec/multibank_map_dev.json"]
            rec["spec/multibank_map.json"] = _sha256(root / "spec" / "multibank_map.json")
            with self.assertRaises(ValueError) as ctx:
                verify_multibank_manifest(manifest, expected_profile="dev-multibank",
                                          root=root, map_path=root / "spec" / "multibank_map_dev.json")
            self.assertIn("missing required input", str(ctx.exception))

    @requires_cc65
    def test_dev_multibank_profile_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_dev_multibank_root(td)
            out = Path(td) / "out"
            run_profile(out, "debug", profile_id="dev-multibank", rom_name="dev-only-not-compatible-syscard3.pce",
                        root=root, map_path=root / "spec" / "multibank_map_dev.json")
            manifest = _clean_for_positive(_manifest_from_build(out))
            # Wrong expected profile.
            with self.assertRaises(ValueError):
                verify_multibank_manifest(manifest, expected_profile=PROFILE_ID,
                                          root=root, map_path=root / "spec" / "multibank_map.json")
            # Manifest profile tampered to experimental but dev map/path binding expected.
            bad = copy.deepcopy(manifest)
            bad["profile"] = PROFILE_ID
            bad["run_conditions"]["profile"] = PROFILE_ID
            with self.assertRaises(ValueError):
                verify_multibank_manifest(bad, expected_profile="dev-multibank",
                                          root=root, map_path=root / "spec" / "multibank_map_dev.json")

    @requires_cc65
    def test_root_outside_map_path_rejected_no_basename_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_dev_multibank_root(td)
            out = Path(td) / "out"
            run_profile(out, "debug", profile_id="dev-multibank", rom_name="dev-only-not-compatible-syscard3.pce",
                        root=root, map_path=root / "spec" / "multibank_map_dev.json")
            manifest = _clean_for_positive(_manifest_from_build(out))
            outside = Path(td) / "outside"
            outside.mkdir()
            # Same basename as the real map, but outside root.
            outside_map = outside / "multibank_map_dev.json"
            outside_map.write_text((root / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                verify_multibank_manifest(manifest, expected_profile="dev-multibank",
                                          root=root, map_path=outside_map)
            self.assertIn("inside root", str(ctx.exception))

    @requires_cc65
    def test_mapped_slot_placeholder_override_change_invalidates_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_dev_multibank_root(td)
            out = Path(td) / "out"
            run_profile(out, "debug", profile_id="dev-multibank", rom_name="dev-only-not-compatible-syscard3.pce",
                        root=root, map_path=root / "spec" / "multibank_map_dev.json")
            manifest = _clean_for_positive(_manifest_from_build(out))
            rec = manifest["multibank_inputs_sha256"]
            self.assertIn("src/overrides/slot_10.s", rec)
            # Mutate the placeholder override after build: manifest must reject.
            p = root / "src" / "overrides" / "slot_10.s"
            p.write_text(p.read_text(encoding="utf-8") + "; changed\n", encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                verify_multibank_manifest(manifest, expected_profile="dev-multibank",
                                          root=root, map_path=root / "spec" / "multibank_map_dev.json")
            self.assertIn("mismatch", str(ctx.exception))

    @requires_cc65
    def test_correct_formal_dev_multibank_manifest_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_dev_multibank_root(td)
            out = Path(td) / "out"
            run_profile(out, "debug", profile_id="dev-multibank", rom_name="dev-only-not-compatible-syscard3.pce",
                        root=root, map_path=root / "spec" / "multibank_map_dev.json")
            manifest = _clean_for_positive(_manifest_from_build(out))
            got = verify_multibank_manifest(manifest, expected_profile="dev-multibank",
                                            root=root, map_path=root / "spec" / "multibank_map_dev.json")
            self.assertEqual(got["profile"], "dev-multibank")
            self.assertEqual(got["map_path"], "spec/multibank_map_dev.json")

    @requires_cc65
    def test_correct_experimental_manifest_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            run_profile(out, "debug")
            manifest = _clean_for_positive(_manifest_from_build(out))
            # Explicit profile/root/map_path binding is accepted.
            got = verify_multibank_manifest(
                manifest,
                expected_profile=PROFILE_ID,
                root=ROOT,
                map_path=ROOT / "spec" / "multibank_map.json",
            )
            self.assertEqual(got["profile"], PROFILE_ID)
            # Legacy call shape still accepted for experimental profile.
            got2 = verify_multibank_manifest(manifest)
            self.assertEqual(got2["profile"], PROFILE_ID)


if __name__ == "__main__":
    unittest.main()
