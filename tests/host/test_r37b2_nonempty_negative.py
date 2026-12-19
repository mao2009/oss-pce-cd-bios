"""R37-B2: negative/tamper cases for independent non-empty dev-multibank verification.

Proves independent verifiers reject tampered non-empty-map ROMs for the right reason.
Each case states which verifier level catches it (layout / structure / identity) and
asserts a specific error pattern.

Levels:
- layout    = build_rom.verify_dev_rom_layout (map/placement consistency, no per-bank dbg)
- structure = build_rom.verify_dev_rom_structure (layout + structural body/dispatcher checks)
- identity  = build_rom.verify_dev_rom (independent rebuild + full byte compare; manifest cross-check)

Synthetic fixtures only (temp root). No real DEV API migration. No release/compat claim.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import tools.build_rom as build_rom
from tools.build_multibank_experimental import parse_dbg, verify_multibank

SLOT = 0x10
SLOT_HEX = f"{SLOT:02X}"
BANK = 1
BODY_START = 0xC000
ENTRY = 0xE000 + 3 * SLOT

SLOT2 = 0x11
SLOT2_HEX = f"{SLOT2:02X}"
BANK2 = 2
BODY2_START = 0xC000
ENTRY2 = 0xE000 + 3 * SLOT2


def _make_temp_root(tmp: str) -> Path:
    """Minimal synthetic root (1 mapped slot $10 -> bank1)."""
    root = Path(tmp) / "root"
    (root / "src" / "overrides").mkdir(parents=True)
    (root / "src" / "trampoline").mkdir(parents=True)
    (root / "src" / "bank1").mkdir(parents=True)
    (root / "spec").mkdir(parents=True)
    (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                root / "tests" / "integration" / "ipl_loader_rom.s")

    for rel in ("src/boot.s", "src/boot_cd_continue.s", "src/cd_media_state.s", "src/cd_toc_select.s", "src/cd_load_exec_probe.s",
            "src/bank0.cfg", "src/bank1.cfg", "src/trampoline/far_call.inc"):
        shutil.copy2(ROOT / rel, root / rel)

    (root / "src" / "overrides" / f"slot_{SLOT_HEX}.s").write_text(
        f'; SYNTHETIC TEST-ONLY placeholder.\n.setcpu "huc6280"\n.segment "OVERRIDES"\n'
        f'.export api_slot_{SLOT_HEX}\napi_slot_{SLOT_HEX}:\n    rts\n',
        encoding="utf-8",
    )
    (root / "src" / "trampoline" / f"multibank_dispatcher_{SLOT_HEX}.s").write_text(
        f'; SYNTHETIC TEST-ONLY dispatcher (slot ${SLOT_HEX}).\n.setcpu "huc6280"\n'
        f'.segment "OVERRIDES"\n.export api_slot_{SLOT_HEX}\nFAR_BANK = {BANK}\n'
        f'api_slot_{SLOT_HEX}:\n.include "far_call.inc"\n',
        encoding="utf-8",
    )
    (root / "src" / "bank1" / f"slot_{SLOT_HEX}_bank{BANK}.s").write_text(
        f'; SYNTHETIC TEST-ONLY body (slot ${SLOT_HEX}, bank{BANK}).\n.setcpu "huc6280"\n'
        f'.segment "CODE"\n.export api_slot_{SLOT_HEX}\napi_slot_{SLOT_HEX}:\n'
        "    clc\n    lda #$A5\n    ldx #$5A\n    rts\n",
        encoding="utf-8",
    )
    (root / "spec" / "multibank_map_dev.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "profile": "dev-multibank",
                "slots": {
                    SLOT_HEX: {
                        "bank": BANK,
                        "dispatcher": "bank0",
                        "body": f"bank{BANK}",
                        "entry": f"0x{ENTRY:04X}",
                        "body_start": f"0x{BODY_START:04X}",
                    }
                },
                "banks": {
                    "0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7},
                    "1": {"role": f"proof_slot_{SLOT_HEX}", "window": "0xC000-0xDFFF", "mpr": 6},
                },
                "shared_routines": {"bank0": []},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return root


def _make_temp_root_2banks(tmp: str) -> Path:
    """Minimal synthetic root (2 mapped slots: $10->bank1, $11->bank2)."""
    root = _make_temp_root(tmp)
    (root / "src" / "bank2").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "src" / "bank2.cfg", root / "src" / "bank2.cfg")

    (root / "src" / "overrides" / f"slot_{SLOT2_HEX}.s").write_text(
        f'; SYNTHETIC TEST-ONLY placeholder.\n.setcpu "huc6280"\n.segment "OVERRIDES"\n'
        f'.export api_slot_{SLOT2_HEX}\napi_slot_{SLOT2_HEX}:\n    rts\n',
        encoding="utf-8",
    )
    (root / "src" / "trampoline" / f"multibank_dispatcher_{SLOT2_HEX}.s").write_text(
        f'; SYNTHETIC TEST-ONLY dispatcher (slot ${SLOT2_HEX}).\n.setcpu "huc6280"\n'
        f'.segment "OVERRIDES"\n.export api_slot_{SLOT2_HEX}\nFAR_BANK = {BANK2}\n'
        f'api_slot_{SLOT2_HEX}:\n.include "far_call.inc"\n',
        encoding="utf-8",
    )
    (root / "src" / "bank2" / f"slot_{SLOT2_HEX}_bank{BANK2}.s").write_text(
        f'; SYNTHETIC TEST-ONLY body (slot ${SLOT2_HEX}, bank{BANK2}).\n.setcpu "huc6280"\n'
        f'.segment "CODE"\n.export api_slot_{SLOT2_HEX}\napi_slot_{SLOT2_HEX}:\n'
        "    clc\n    nop\n    lda #$5A\n    ldx #$A5\n    rts\n",
        encoding="utf-8",
    )
    (root / "spec" / "multibank_map_dev.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "profile": "dev-multibank",
                "slots": {
                    SLOT_HEX: {
                        "bank": BANK,
                        "dispatcher": "bank0",
                        "body": f"bank{BANK}",
                        "entry": f"0x{ENTRY:04X}",
                        "body_start": f"0x{BODY_START:04X}",
                    },
                    SLOT2_HEX: {
                        "bank": BANK2,
                        "dispatcher": "bank0",
                        "body": f"bank{BANK2}",
                        "entry": f"0x{ENTRY2:04X}",
                        "body_start": f"0x{BODY2_START:04X}",
                    },
                },
                "banks": {
                    "0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7},
                    "1": {"role": f"proof_slot_{SLOT_HEX}", "window": "0xC000-0xDFFF", "mpr": 6},
                    "2": {"role": f"proof_slot_{SLOT2_HEX}", "window": "0xC000-0xDFFF", "mpr": 6},
                },
                "shared_routines": {"bank0": []},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return root


def _build_fixture(tmp: str):
    root = _make_temp_root(tmp)
    out = Path(tmp) / "out"
    target = build_rom.build(out, "debug", root=root)
    data = bytearray(target.read_bytes())
    dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
    bank1_dbg = parse_dbg((out / "bank1.dbg").read_text(encoding="utf-8"))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    return root, out, data, dbg, bank1_dbg, manifest


def _build_fixture_2banks(tmp: str):
    root = _make_temp_root_2banks(tmp)
    out = Path(tmp) / "out"
    target = build_rom.build(out, "debug", root=root)
    data = bytearray(target.read_bytes())
    dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
    bank1_dbg = parse_dbg((out / "bank1.dbg").read_text(encoding="utf-8"))
    bank2_dbg = parse_dbg((out / "bank2.dbg").read_text(encoding="utf-8"))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    return root, out, data, dbg, {1: bank1_dbg, 2: bank2_dbg}, manifest


class TestR37B2NonEmptyNegative(unittest.TestCase):
    def test_undeclared_bank_nonff_rejected_by_layout(self):
        # Catches at: LAYOUT (verify_image undeclared-bank FF check).
        # Also caught by structure/identity because they include layout checks.
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            tampered = bytearray(data)
            tampered[2 * build_rom.BANK_BYTES + 0x10] = 0x00  # bank2 undeclared
            with self.assertRaisesRegex(ValueError, r"bank2 not all padding \(undeclared non-FF bank\)"):
                build_rom.verify_dev_rom_layout(bytes(tampered), root)
            with self.assertRaisesRegex(ValueError, r"bank2 not all padding \(undeclared non-FF bank\)"):
                build_rom.verify_dev_rom_structure(bytes(tampered), dbg, root, extra_bank_dbgs={1: bank1_dbg})
            # Identity: layout runs first, so it fails at layout with the same reason.
            with self.assertRaisesRegex(ValueError, r"bank2 not all padding \(undeclared non-FF bank\)"):
                build_rom.verify_dev_rom(bytes(tampered), root)

    def test_declared_extra_bank_missing_all_ff_rejected_by_layout(self):
        # Catches at: LAYOUT (declared extra bank must be present/non-FF).
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            tampered = bytearray(data)
            start = 1 * build_rom.BANK_BYTES
            tampered[start:start + build_rom.BANK_BYTES] = b"\xFF" * build_rom.BANK_BYTES
            with self.assertRaisesRegex(ValueError, r"bank1 declared by map but all padding \(missing body\)"):
                build_rom.verify_dev_rom_layout(bytes(tampered), root)
            with self.assertRaisesRegex(ValueError, r"bank1 declared by map but all padding \(missing body\)"):
                build_rom.verify_dev_rom_structure(bytes(tampered), dbg, root, extra_bank_dbgs={1: bank1_dbg})
            with self.assertRaisesRegex(ValueError, r"bank1 declared by map but all padding \(missing body\)"):
                build_rom.verify_dev_rom(bytes(tampered), root)

    def test_dispatcher_byte_tampered_rejected_by_structure_and_identity(self):
        # Catches at: STRUCTURE (dispatcher control-flow / JSR-target contract).
        # Identity also catches (byte-identical rebuild compare).
        # Layout does NOT catch this in-range dispatcher-body tamper because layout
        # skips override body verification (no dbg / override_bodies=False).
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            bank0 = bytearray(data[: build_rom.BANK_BYTES])
            # Locate dispatcher JSR $C000 in bank0 and retarget to $C001.
            jsr_body = bytes([0x20, BODY_START & 0xFF, (BODY_START >> 8) & 0xFF])
            pos = bytes(bank0).find(jsr_body)
            self.assertNotEqual(pos, -1, "fixture must contain dispatcher JSR to body_start")
            tampered = bytearray(data)
            tampered[pos] = 0x20
            tampered[pos + 1] = 0x01  # $C001 instead of $C000
            tampered[pos + 2] = 0xC0

            # Layout: known limitation (no override/disaptcher body verification).
            build_rom.verify_dev_rom_layout(bytes(tampered), root)

            # Structure: dispatcher must JSR to mapped body_start only.
            with self.assertRaisesRegex(
                ValueError,
                r"(only JSR \$C000 allowed|dispatcher must contain exactly one JSR \$C000|breaks straight-line ordering proof|JSR \$C001 outside bank0 body \(bad cross-bank call\))",
            ):
                build_rom.verify_dev_rom_structure(bytes(tampered), dbg, root, extra_bank_dbgs={1: bank1_dbg})

            # Identity: full byte compare catches any tamper.
            with self.assertRaisesRegex(ValueError, r"not byte-identical to an independent rebuild from trusted sources"):
                build_rom.verify_dev_rom(bytes(tampered), root)

    def test_body_byte_tampered_in_extra_bank_rejected_by_structure_and_identity(self):
        # Catches at: STRUCTURE (instruction boundary mismatch in body decode).
        # Identity also catches.
        # Layout does NOT catch body byte tamper (no per-bank body structural check).
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            tampered = bytearray(data)
            body_off = build_rom.BANK_BYTES + 0  # bank1 body_start $C000 -> offset 0 in bank1
            self.assertEqual(tampered[body_off], 0x18)  # CLC in fixture
            tampered[body_off] = 0xA9  # breaks instruction length (LDA imm) vs span size 1

            # Layout: no per-bank body inspection.
            build_rom.verify_dev_rom_layout(bytes(tampered), root)

            # Structure: decoded instruction length mismatches debug-info span.
            with self.assertRaisesRegex(ValueError, r"slot \$10 body \$C000: instruction boundary mismatch"):
                build_rom.verify_dev_rom_structure(bytes(tampered), dbg, root, extra_bank_dbgs={1: bank1_dbg})

            # Identity: byte compare.
            with self.assertRaisesRegex(ValueError, r"not byte-identical to an independent rebuild from trusted sources"):
                build_rom.verify_dev_rom(bytes(tampered), root)

    def test_bank_contents_swapped_between_declared_banks_rejected(self):
        # Catches at: STRUCTURE (body label/span/bytes do not match mapped slot for bank).
        # Identity also catches.
        # Uses 2-bank fixture: swap bank1<->bank2 contents and pass swapped dbgs so the
        # dbg matches bytes but the map/slot-body binding is wrong.
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank_dbgs, _manifest = _build_fixture_2banks(tmp)
            tampered = bytearray(data)
            b1 = bytes(tampered[1 * build_rom.BANK_BYTES:2 * build_rom.BANK_BYTES])
            b2 = bytes(tampered[2 * build_rom.BANK_BYTES:3 * build_rom.BANK_BYTES])
            tampered[1 * build_rom.BANK_BYTES:2 * build_rom.BANK_BYTES] = b2
            tampered[2 * build_rom.BANK_BYTES:3 * build_rom.BANK_BYTES] = b1

            # Layout: declared banks are present/non-FF; no body-to-slot binding check.
            build_rom.verify_dev_rom_layout(bytes(tampered), root)

            # Structure: with swapped dbgs (matching swapped bytes) the map binding is wrong.
            # Bank1 now contains slot $11 body but map requires slot $10 body in bank1.
            with self.assertRaisesRegex(
                ValueError,
                r"(body for slot \$10 missing from bank debug info|slot \$10 body label .* != map body_start|mismatched body)",
            ):
                build_rom.verify_dev_rom_structure(
                    bytes(tampered), dbg, root, extra_bank_dbgs={1: bank_dbgs[2], 2: bank_dbgs[1]})

            # Identity: byte compare catches swapped banks.
            with self.assertRaisesRegex(ValueError, r"not byte-identical to an independent rebuild from trusted sources"):
                build_rom.verify_dev_rom(bytes(tampered), root)

    def test_body_placed_in_wrong_bank_rejected_by_structure(self):
        # Catches at: STRUCTURE (wrong bank bytes for declared slot body).
        # Identity also catches.
        # Variant: bank1 gets bank2's body bytes while bank2 stays as bank2 (no swap);
        # bank2 is also declared, so this is "wrong body in bank1" (mismatch), not undeclared.
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank_dbgs, _manifest = _build_fixture_2banks(tmp)
            tampered = bytearray(data)
            b2 = bytes(tampered[2 * build_rom.BANK_BYTES:3 * build_rom.BANK_BYTES])
            # Put bank2's body into bank1; leave bank2 unchanged.
            tampered[1 * build_rom.BANK_BYTES:2 * build_rom.BANK_BYTES] = b2

            # Layout: both declared banks present.
            build_rom.verify_dev_rom_layout(bytes(tampered), root)

            # Structure: bank1 dbg expects slot $10, but bytes are slot $11's body.
            # Decode/label checks catch mismatch.
            with self.assertRaisesRegex(
                ValueError,
                r"(instruction boundary mismatch|body for slot \$10 missing from bank debug info|mismatched body|not a linked instruction boundary)",
            ):
                build_rom.verify_dev_rom_structure(
                    bytes(tampered), dbg, root, extra_bank_dbgs={1: bank_dbgs[1], 2: bank_dbgs[2]})

            # Identity: byte compare.
            with self.assertRaisesRegex(ValueError, r"not byte-identical to an independent rebuild from trusted sources"):
                build_rom.verify_dev_rom(bytes(tampered), root)

    def test_api_table_entry_changed_rejected_by_structure_and_identity(self):
        # Catches at: STRUCTURE (table JMP target != linked dispatcher label).
        # Identity also catches.
        # Layout does NOT catch an in-range target retarget for an overridden slot
        # because layout verifies table opcodes/ranges/markers but not override label binding.
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            bank0 = bytes(data[: build_rom.BANK_BYTES])
            table_off = 3 * SLOT
            self.assertEqual(bank0[table_off], 0x4C)
            orig_target = bank0[table_off + 1] | (bank0[table_off + 2] << 8)
            # Retarget to another in-range address that does not collide with a stub target.
            # Stubs are at $E100 + 5*k, so $E101 is in-range but not a stub entry point.
            new_target = 0xE101 if orig_target != 0xE101 else 0xE102
            tampered = bytearray(data)
            tampered[table_off + 1] = new_target & 0xFF
            tampered[table_off + 2] = (new_target >> 8) & 0xFF

            # Layout: known limitation for overridden-slot in-range retarget.
            build_rom.verify_dev_rom_layout(bytes(tampered), root)

            # Structure: verify_overrides catches table JMP != linked label.
            with self.assertRaisesRegex(
                ValueError,
                rf"API \$10 table JMP \$[{new_target:04X}]{{4}} != linked api_slot_10 \$[0-9A-F]{{4}}",
            ):
                build_rom.verify_dev_rom_structure(bytes(tampered), dbg, root, extra_bank_dbgs={1: bank1_dbg})

            # Identity: byte compare.
            with self.assertRaisesRegex(ValueError, r"not byte-identical to an independent rebuild from trusted sources"):
                build_rom.verify_dev_rom(bytes(tampered), root)

    def test_map_disagrees_with_rom_layout_wrong_body_start_rejected_by_structure(self):
        # Catches at: STRUCTURE (dispatcher JSR target disagrees with map body_start).
        # Identity also catches (byte mismatch).
        # Tamper ROM dispatcher to JSR $C010 while map says body_start=$C000.
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            bank0 = bytes(data[: build_rom.BANK_BYTES])
            jsr_body = bytes([0x20, BODY_START & 0xFF, (BODY_START >> 8) & 0xFF])
            pos = bytes(bank0).find(jsr_body)
            self.assertNotEqual(pos, -1)
            tampered = bytearray(data)
            tampered[pos + 1] = 0x10  # JSR $C010 instead of $C000
            tampered[pos + 2] = 0xC0

            # Layout: no dispatcher/body binding check.
            build_rom.verify_dev_rom_layout(bytes(tampered), root)

            # Structure: dispatcher must JSR to mapped body_start ($C000).
            with self.assertRaisesRegex(
                ValueError,
                r"(only JSR \$C000 allowed|dispatcher must contain exactly one JSR \$C000|breaks straight-line ordering proof|JSR \$C010 outside bank0 body \(bad cross-bank call\))",
            ):
                build_rom.verify_dev_rom_structure(bytes(tampered), dbg, root, extra_bank_dbgs={1: bank1_dbg})

            # Identity: byte compare.
            with self.assertRaisesRegex(ValueError, r"not byte-identical to an independent rebuild from trusted sources"):
                build_rom.verify_dev_rom(bytes(tampered), root)

    def test_map_disagrees_with_rom_layout_wrong_entry_rejected_by_structure(self):
        # Catches at: LAYOUT+STRUCTURE (R36-03 strict loader rejects malformed map;
        # entry disagrees with slot table address).
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            bad_root = Path(tmp) / "bad_root2"
            shutil.copytree(root, bad_root)
            map_path = bad_root / "spec" / "multibank_map_dev.json"
            m = json.loads(map_path.read_text(encoding="utf-8"))
            m["slots"][SLOT_HEX]["entry"] = "0xE033"  # wrong slot entry
            map_path.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")

            # Strict map validation now rejects at layout/load time too.
            with self.assertRaisesRegex(
                ValueError,
                r"(map entry \$E033 != table address \$E030|wrong entry|\$10 map entry \$E033 != table address \$E030)",
            ):
                build_rom.verify_dev_rom_layout(bytes(data), bad_root)

            # Structure catches: dispatcher/entry contract mismatch.
            with self.assertRaisesRegex(
                ValueError,
                r"(map entry \$E033 != table address \$E030|wrong entry|\$10 map entry \$E033 != table address \$E030)",
            ):
                build_rom.verify_dev_rom_structure(bytes(data), dbg, bad_root, extra_bank_dbgs={1: bank1_dbg})

    def test_rom_and_manifest_tampered_together_rejected_by_identity(self):
        # Catches at: IDENTITY (independent rebuild byte compare).
        # Even if manifest rom_sha256 is updated to match the tampered ROM, the ROM must
        # still match the trusted rebuild. A manifest never makes bytes trusted.
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, manifest = _build_fixture(tmp)
            tampered = bytearray(data)
            # Tamper a body byte (keeps layout plausible in this location) and update manifest to match.
            tampered[build_rom.BANK_BYTES + 2] = tampered[build_rom.BANK_BYTES + 2] ^ 0xFF
            bad_manifest = dict(manifest)
            bad_manifest["rom_sha256"] = hashlib.sha256(bytes(tampered)).hexdigest()
            manifest_path = Path(tmp) / "manifest-tampered.json"
            manifest_path.write_text(json.dumps(bad_manifest, indent=2) + "\n", encoding="utf-8")

            # Identity: rebuild comparison rejects even though manifest matches tampered ROM.
            with self.assertRaisesRegex(ValueError, r"not byte-identical to an independent rebuild from trusted sources"):
                build_rom.verify_dev_rom(bytes(tampered), root, manifest=manifest_path)

    def test_manifest_tampered_alone_rejected_by_identity(self):
        # Catches at: IDENTITY (manifest rom_sha256 cross-check against rebuild).
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, manifest = _build_fixture(tmp)
            bad_manifest = dict(manifest)
            bad_manifest["rom_sha256"] = "00" * 32
            manifest_path = Path(tmp) / "manifest-bad.json"
            manifest_path.write_text(json.dumps(bad_manifest, indent=2) + "\n", encoding="utf-8")

            with self.assertRaisesRegex(
                ValueError,
                r"DEV ROM manifest rom_sha256 disagrees with the independent rebuild",
            ):
                build_rom.verify_dev_rom(bytes(data), root, manifest=manifest_path)

    def test_missing_per_bank_dbg_for_structure_verification_rejected(self):
        # Catches at: STRUCTURE (explicit per-bank dbg required for declared extra bank).
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            # No extra_bank_dbgs provided.
            with self.assertRaisesRegex(
                ValueError,
                r"multibank DEV ROM structural verification requires per-bank debug info for bank1",
            ):
                build_rom.verify_dev_rom_structure(bytes(data), dbg, root, extra_bank_dbgs=None)

            # Wrong bank key also rejected (bank1 missing).
            with self.assertRaisesRegex(
                ValueError,
                r"multibank DEV ROM structural verification requires per-bank debug info for bank1",
            ):
                build_rom.verify_dev_rom_structure(bytes(data), dbg, root, extra_bank_dbgs={2: bank1_dbg})

    def test_reserved_e800_efff_non_ff_rejected_by_layout(self):
        # Catches at: LAYOUT (bank0 reserved overlay region must remain FF).
        # Also caught by structure/identity since they include layout/bank verification.
        with tempfile.TemporaryDirectory() as tmp:
            root, out, data, dbg, bank1_dbg, _manifest = _build_fixture(tmp)
            tampered = bytearray(data)
            # $E800 is bank0 offset 0x800.
            tampered[0x800] = 0x00
            with self.assertRaisesRegex(ValueError, r"reserved \$E800-\$EFFF region not all padding at \$E800"):
                build_rom.verify_dev_rom_layout(bytes(tampered), root)
            with self.assertRaisesRegex(ValueError, r"reserved \$E800-\$EFFF region not all padding at \$E800"):
                build_rom.verify_dev_rom_structure(bytes(tampered), dbg, root, extra_bank_dbgs={1: bank1_dbg})
            # Identity: layout runs first.
            with self.assertRaisesRegex(ValueError, r"reserved \$E800-\$EFFF region not all padding at \$E800"):
                build_rom.verify_dev_rom(bytes(tampered), root)
