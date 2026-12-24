"""Slot $02 CD_BASE prepared DEV body: model, source shape, size, and non-link guards.

PREPARED / UNLINKED (docs/02-cd-base-dev-contract.md). The reference System Card
CD_BASE ABI is UNKNOWN; this is a project-defined DEV contract only. No
src/overrides/slot_02.s exists and no build input references the fixture.

Checks:
- the model matches CD_BASE_DEV_V1 and the fixture's algorithm shape;
- the fixture assembles to exactly 64 B and decodes as instructions only;
- $02 is linked as a project-own DEV override (PR #1340) while the ledger
  keeps id 2 NOT_READY (not DEV_CALLABLE, no owner approval) and no ABI
  state is promoted.

Host-only. No real core, no boot, no ABI verification, no compatibility claim.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_rom import decode, overrides  # noqa: E402
from environment import executable, requires_cc65  # noqa: E402

BODY = ROOT / "tests" / "fixtures" / "cd_base" / "slot_02.s"
CONTRACT_DOC = ROOT / "docs" / "02-cd-base-dev-contract.md"
DEV_LEDGER = ROOT / "spec" / "dev_implementations.json"
API_CONTRACTS = ROOT / "spec" / "api_contracts.json"
JSR_GATE = ROOT / "spec" / "reference_jsr_gate.json"

BODY_SIZE = 0x40  # 64 B, measured with the pinned cc65
ERR_NO_TOC = 0x82
ERR_RANGE = 0x83


def cd_base_dev(toc_state: int, lba: int):
    """CD_BASE_DEV_V1: -> (A, C, cells) with cells None on error."""
    if toc_state != 0:
        return ERR_NO_TOC, 1, None
    if (lba >> 16) >= 0x20:
        return ERR_RANGE, 1, None
    return 0x00, 0, {"hi": (lba >> 16) & 0xFF, "mid": (lba >> 8) & 0xFF,
                    "lo": lba & 0xFF, "magic": 0xA5, "valid": 0x01}


class ModelTests(unittest.TestCase):
    def test_success_cases_seed_recbase0(self):
        for lba in (0, 1, 150, 265, 0x12345, 0x1FFFF):
            with self.subTest(lba=hex(lba)):
                a, c, cells = cd_base_dev(0, lba)
                self.assertEqual((a, c), (0, 0))
                self.assertEqual((cells["hi"], cells["mid"], cells["lo"]),
                                 ((lba >> 16) & 0xFF, (lba >> 8) & 0xFF, lba & 0xFF))
                self.assertEqual((cells["magic"], cells["valid"]), (0xA5, 0x01))

    def test_toc_state_error_never_fabricates_a_base(self):
        for state in (0x91, 0x9A, 0xFF):
            a, c, cells = cd_base_dev(state, 0x1234)
            self.assertEqual((a, c, cells), (ERR_NO_TOC, 1, None))

    def test_out_of_read6_range_is_refused(self):
        for lba in (0x200000, 0xFFFFFF):
            self.assertEqual(cd_base_dev(0, lba), (ERR_RANGE, 1, None))


class SourceTests(unittest.TestCase):
    def test_slot_02_override_is_linked(self):
        linked = overrides()
        self.assertIn(0x02, linked)
        self.assertEqual(linked[0x02].name, "slot_02.s")

    def test_no_build_input_references_the_fixture(self):
        needle = "tests/fixtures/cd_base/slot_02.s"
        for folder in ("tools", "src", "spec", "scripts", "Makefile"):
            path = ROOT / folder
            files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]
            for f in files:
                if f.suffix not in (".py", ".s", ".inc", ".cfg", ".json", ".sh") and f.name != "Makefile":
                    continue
                if needle in f.read_text(encoding="utf-8", errors="replace"):
                    self.fail(f"fixture referenced by {f}")

    def test_contract_doc_states_the_non_claims(self):
        text = " ".join(CONTRACT_DOC.read_text(encoding="utf-8").split())
        for phrase in ("PROJECT_SPEC_ONLY", "UNLINKED", "UNKNOWN",
                       "not the reference", "release_eligible: false", "62 B"):
            self.assertIn(phrase, text)


class NonPromotionTests(unittest.TestCase):
    def test_ledger_row_is_not_ready_with_dev_implementation(self):
        ledger = json.loads(DEV_LEDGER.read_text(encoding="utf-8"))
        row = next(s for s in ledger["slots"] if s["id"] == 0x02)
        self.assertEqual(row["state"], "NOT_READY")
        self.assertIsNotNone(row["implementation"])
        self.assertEqual(row["implementation"]["source"], "src/overrides/slot_02.s")
        self.assertNotEqual(row["abi_contract"]["status"], "VERIFIED")
        self.assertEqual(row["approval"], {"approved_by": None, "review_ref": None})

    def test_no_abi_or_jsr_promotion(self):
        contracts = json.loads(API_CONTRACTS.read_text(encoding="utf-8"))
        api = next(a for a in contracts["apis"] if a["slot"] == 0x02)
        self.assertNotEqual(api["mapping_status"], "VERIFIED")
        self.assertNotIn("VERIFIED", json.dumps(api["contract"]))
        gate = json.loads(JSR_GATE.read_text(encoding="utf-8"))
        slot_gate = gate["slots"]["2"]
        self.assertEqual(slot_gate["execution"], "BLOCKED")
        self.assertFalse(slot_gate["release_eligible"])


class AssembledBodyTests(unittest.TestCase):
    @requires_cc65
    def test_fixture_assembles_to_64_bytes_and_decodes_as_code(self):
        ca65, ld65 = executable("ca65"), executable("ld65")
        cfg = ('MEMORY { ROM: start = $E000, size = $2000, file = %O; }\n'
               'SEGMENTS { CODE: load = ROM, type = ro, start = $E000; }\n')
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            src = work / "slot_02.s"
            src.write_text(BODY.read_text(encoding="utf-8"), encoding="utf-8")
            (work / "mem.cfg").write_text(cfg, encoding="utf-8")
            obj, binfile = work / "out.o", work / "out.bin"
            subprocess.run([ca65, str(src), "-o", str(obj)], check=True,
                           timeout=60, env={**os.environ})
            subprocess.run([ld65, "-C", str(work / "mem.cfg"), "-o", str(binfile), str(obj)],
                           check=True, timeout=60, env={**os.environ})
            blob = binfile.read_bytes()
        self.assertEqual(len(blob), BODY_SIZE)
        address, remaining = 0xE000, bytes(blob)
        while remaining:
            length, mnemonic, _op = decode(remaining, address)
            self.assertNotEqual(mnemonic, ".byte", f"data at ${address:04X}")
            address += length
            remaining = remaining[length:]


if __name__ == "__main__":
    unittest.main()
