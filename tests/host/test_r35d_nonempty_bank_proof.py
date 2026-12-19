"""R35-D: prove non-empty dev-multibank map build+verify path (synthetic, temp-root).

This is a SYNTHETIC FIXTURE proof only.
It does NOT claim formal DEV API migration completion.
It does NOT modify the shipping spec/multibank_map_dev.json; the synthetic
fixture is built in a temp root and is independent of shipping-map state.
It does NOT relax any existing public API contract.

What this proves:
- the formal normal-dev multibank build path (build_rom.build, profile dev-multibank)
  accepts a real non-empty map when the mapped slot is a declared normal-dev override
  in that build root, and produces a structurally verified 256 KiB image;
- the declared extra bank contains actual linked code bytes (not FF padding);
- bank0 API table entry for the mapped slot points to a bank0 dispatcher;
- the dispatcher contains exactly one JSR to the mapped body start ($C000);
- multibank structural verification passes for the built image (map/dispatcher/body/
  physical position/entry checks as implemented by verify_multibank).

What this does NOT prove:
- no real DEV public API was migrated to extra bank in the shipping map;
- no ABI/calling-convention compatibility claim for any real API;
- no boot/runtime/emulator execution of the synthetic slot beyond static structure;
- no release/compatibility claim.
"""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import tools.build_rom as build_rom
from tools.build_multibank_experimental import (
    load_multibank_map,
    parse_dbg,
    run_profile,
    verify_multibank,
)


SLOT = 0x10
SLOT_HEX = f"{SLOT:02X}"
BANK = 1
BODY_START = 0xC000
ENTRY = 0xE000 + 3 * SLOT


def _make_temp_root(tmp: str) -> Path:
    """Minimal synthetic root for formal-path non-empty-map proof.

    Uses the real boot/bank cfg/far_call.inc sources, but only one synthetic
    mapped slot (no real API override bodies copied) so the proof is isolated
    and does not stress bank0 capacity. The build path exercised is the same
    formal dev-multibank path (build_rom.build / run_profile).
    """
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
        shutil.copy2(ROOT / rel, root / rel)
    # Minimal spec: only the dev-multibank map is required for this root.
    # Legacy experimental $3F inputs / spec/multibank_map.json are intentionally
    # NOT copied: this proof map does not reference them and provenance must be
    # derived from the actual selected profile/map/root.
    # (api_slots.json is read from the tool's global SLOTS_FILE by build_rom.)

    # Synthetic override file required by build_rom.build() gate
    # (mapped slots are excluded from normal override assembly by run_profile,
    # but build_rom.build() requires the mapped slot to exist as a normal-dev override).
    (root / "src" / "overrides" / f"slot_{SLOT_HEX}.s").write_text(
        "; SYNTHETIC TEST-ONLY placeholder for R35-D non-empty-map proof.\n"
        "; Not a real DEV API implementation. Not assembled in mapped-slot build.\n"
        ".setcpu \"huc6280\"\n"
        ".segment \"OVERRIDES\"\n"
        f".export api_slot_{SLOT_HEX}\n"
        f"api_slot_{SLOT_HEX}:\n"
        "    rts\n",
        encoding="utf-8",
    )
    # Dispatcher: exact far_call.inc pattern (same contract as PoC dispatchers).
    (root / "src" / "trampoline" / f"multibank_dispatcher_{SLOT_HEX}.s").write_text(
        f"; SYNTHETIC TEST-ONLY dispatcher for R35-D non-empty-map proof (slot ${SLOT_HEX}).\n"
        "; Proves formal dev-multibank build/verify path accepts a real mapped body.\n"
        "; NOT a real DEV API migration. NOT ABI-verified.\n"
        ".setcpu \"huc6280\"\n"
        ".segment \"OVERRIDES\"\n"
        f".export api_slot_{SLOT_HEX}\n"
        f"FAR_BANK = {BANK}\n"
        f"api_slot_{SLOT_HEX}:\n"
        ".include \"far_call.inc\"\n",
        encoding="utf-8",
    )
    # Body: real linked code in extra bank. Trivial, deterministic, no MPR/T-flag ops.
    (root / "src" / "bank1" / f"slot_{SLOT_HEX}_bank{BANK}.s").write_text(
        f"; SYNTHETIC TEST-ONLY body for R35-D non-empty-map proof (slot ${SLOT_HEX}, bank{BANK}).\n"
        "; Real linked bytes, reachable via dispatcher JSR $C000. No MPR ops.\n"
        "; NOT a real DEV API implementation. NOT ABI-verified.\n"
        ".setcpu \"huc6280\"\n"
        ".segment \"CODE\"\n"
        f".export api_slot_{SLOT_HEX}\n"
        f"api_slot_{SLOT_HEX}:\n"
        "    clc\n"
        "    lda #$A5\n"
        "    ldx #$5A\n"
        "    rts\n",
        encoding="utf-8",
    )
    # Non-empty formal dev-multibank map (synthetic proof mapping only).
    (root / "spec" / "multibank_map_dev.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "profile": "dev-multibank",
                "slots": {
                    SLOT_HEX: {
                        "bank": BANK,
                        "dispatcher": "bank0",
                        "body": "bank1",
                        "entry": f"0x{ENTRY:04X}",
                        "body_start": f"0x{BODY_START:04X}",
                    }
                },
                "banks": {
                    "0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7},
                    "1": {
                        "role": f"proof_slot_{SLOT_HEX}",
                        "window": "0xC000-0xDFFF",
                        "mpr": 6,
                    },
                },
                "shared_routines": {"bank0": []},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return root


class TestR35DNonEmptyBankProof(unittest.TestCase):
    def test_synthetic_fixture_is_isolated_from_shipping_map(self):
        # This proof is SYNTHETIC/TEMP-ROOT ONLY. It must not mutate the shipping
        # formal dev-multibank map, and it must not depend on the shipping map
        # being empty. The shipping map may legitimately become non-empty when a
        # real-API migration lands; this synthetic proof remains valid either way.
        shipping_path = ROOT / "spec" / "multibank_map_dev.json"
        before = shipping_path.read_bytes()
        shipping = json.loads(before.decode("utf-8"))
        self.assertEqual(shipping.get("profile"), "dev-multibank")
        self.assertEqual(shipping.get("schema_version"), 1)
        self.assertIsInstance(shipping.get("slots"), dict)
        self.assertIsInstance(shipping.get("banks"), dict)

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_temp_root(tmp)
            fixture_map_path = root / "spec" / "multibank_map_dev.json"
            # Fixture is a different file (temp root), not the shipping map.
            self.assertNotEqual(fixture_map_path.resolve(), shipping_path.resolve())
            fixture = json.loads(fixture_map_path.read_text(encoding="utf-8"))
            # Fixture is intentionally non-empty (synthetic proof mapping).
            self.assertIn(SLOT_HEX, fixture["slots"])
            self.assertEqual(fixture["slots"][SLOT_HEX]["bank"], BANK)
            # Shipping map content was not mutated by creating/reading fixture.
            self.assertEqual(shipping_path.read_bytes(), before)

    def test_formal_build_path_accepts_nonempty_map_and_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_temp_root(tmp)
            out = Path(tmp) / "out"
            # Formal normal-dev build path.
            target = build_rom.build(out, "debug", root=root)
            self.assertTrue(target.is_file())
            data = target.read_bytes()
            self.assertEqual(len(data), build_rom.IMAGE_BYTES)

            bank0 = bytes(data[: build_rom.BANK_BYTES])
            bank1 = bytes(data[build_rom.BANK_BYTES : 2 * build_rom.BANK_BYTES])

            # Extra bank is not padding: actual body bytes are present.
            self.assertNotEqual(bank1, b"\xFF" * build_rom.BANK_BYTES)
            # Body is linked at bank window start ($C000 offset 0 in bank image).
            # Expected bytes: CLC; LDA #$A5; LDX #$5A; RTS
            self.assertEqual(bank1[:5], bytes([0x18, 0xA9, 0xA5, 0xA2, 0x5A]))
            self.assertEqual(bank1[5], 0x60)  # RTS

            # Bank0 table entry for SLOT points to dispatcher (JMP abs opcode present).
            table_off = 3 * SLOT
            self.assertEqual(bank0[table_off], 0x4C)
            disp_addr = bank0[table_off + 1] | (bank0[table_off + 2] << 8)
            self.assertGreaterEqual(disp_addr, 0xE100)
            self.assertLess(disp_addr, 0xE800)

            # Dispatcher contains JSR $C000 (body_start) - static reachability evidence.
            # Scan bank0 bytes in OVERRIDES area for JSR lo hi = 20 00 C0.
            jsr_body = bytes([0x20, BODY_START & 0xFF, (BODY_START >> 8) & 0xFF])
            self.assertIn(jsr_body, bank0[0x100:])  # after API table

            # Manifest records the non-empty mapping / extra bank.
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["profile"], "dev-multibank")
            self.assertIn(SLOT, manifest["overridden_slots"])
            self.assertTrue(manifest["bank1_sha256"])
            self.assertNotEqual(manifest["bank1_sha256"], hashlib.sha256(b"\xFF" * 8192).hexdigest())

            # Explicit structural verification using built debug info (same contract as builder).
            dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
            bank1_dbg = parse_dbg((out / "bank1.dbg").read_text(encoding="utf-8"))
            load_multibank_map(root / "spec" / "multibank_map_dev.json", expected_profile="dev-multibank")
            overridden_set = set(manifest["overridden_slots"])
            verify_multibank(
                bank0,
                data,
                dbg,
                overridden_set,
                extra_banks={1: (bank1, bank1_dbg)},
                map_path=root / "spec" / "multibank_map_dev.json",
            )

    def test_run_profile_dev_multibank_accepts_nonempty_map(self):
        # Same proof via run_profile(profile_id='dev-multibank') explicit call.
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_temp_root(tmp)
            out = Path(tmp) / "out2"
            target = run_profile(
                out,
                "debug",
                profile_id="dev-multibank",
                rom_name="dev-only-not-compatible-syscard3.pce",
                root=root,
                map_path=root / "spec" / "multibank_map_dev.json",
            )
            data = Path(target).read_bytes()
            self.assertEqual(len(data), build_rom.IMAGE_BYTES)
            bank1 = bytes(data[build_rom.BANK_BYTES : 2 * build_rom.BANK_BYTES])
            self.assertEqual(bank1[:6], bytes([0x18, 0xA9, 0xA5, 0xA2, 0x5A, 0x60]))
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["profile"], "dev-multibank")
            self.assertIn(SLOT, manifest["overridden_slots"])



    def test_independent_verifiers_accept_nonempty_dev_multibank_rom(self):
        """R36-B1: independent verifiers accept a valid non-empty dev-multibank ROM.

        Layout verifies map/placement consistency without per-bank dbg.
        Structure verifies with explicit per-bank dbg.
        Identity rebuilds from trusted source and compares full ROM bytes.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_temp_root(tmp)
            out = Path(tmp) / "out"
            target = build_rom.build(out, "debug", root=root)
            data = target.read_bytes()
            self.assertEqual(len(data), 256 * 1024)

            # Layout (no per-bank dbg): must accept valid non-empty ROM.
            build_rom.verify_dev_rom_layout(data, root)

            # Identity: independent rebuild + full byte compare.
            build_rom.verify_dev_rom(data, root)

            # Structure: explicit per-bank debug info required/provided.
            dbg = parse_dbg((out / "dev.dbg").read_text())
            bank1_dbg = parse_dbg((out / "bank1.dbg").read_text())
            build_rom.verify_dev_rom_structure(
                data, dbg, root, extra_bank_dbgs={1: bank1_dbg})


if __name__ == "__main__":
    unittest.main()
