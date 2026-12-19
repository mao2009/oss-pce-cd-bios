"""R37-C2: trusted DEV ROM cache invalidation on real build-input changes.

Proves the same-process _trusted_dev_rom cache cannot reuse stale trust when a
formal map or an included/provenance-relevant source input changes.

Synthetic temp-root only. No real ROM/BIOS assets. No trust-boundary weakening:
identity is still independent rebuild + byte compare.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import tools.build_rom as build_rom

SLOT = 0x10
SLOT_HEX = f"{SLOT:02X}"
BANK = 1
BODY_START = 0xC000
ENTRY = 0xE000 + 3 * SLOT


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_temp_root(tmp: str) -> Path:
    """Minimal synthetic dev-multibank root (same shape as R35-D proof)."""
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
        f"; SYNTHETIC R37-C2 placeholder (not a real API).\n"
        ".setcpu \"huc6280\"\n"
        ".segment \"OVERRIDES\"\n"
        f".export api_slot_{SLOT_HEX}\n"
        f"api_slot_{SLOT_HEX}:\n"
        "    rts\n",
        encoding="utf-8",
    )
    (root / "src" / "trampoline" / f"multibank_dispatcher_{SLOT_HEX}.s").write_text(
        f"; SYNTHETIC R37-C2 dispatcher (slot ${SLOT_HEX}).\n"
        ".setcpu \"huc6280\"\n"
        ".segment \"OVERRIDES\"\n"
        f".export api_slot_{SLOT_HEX}\n"
        f"FAR_BANK = {BANK}\n"
        f"api_slot_{SLOT_HEX}:\n"
        ".include \"far_call.inc\"\n",
        encoding="utf-8",
    )
    (root / "src" / "bank1" / f"slot_{SLOT_HEX}_bank{BANK}.s").write_text(
        f"; SYNTHETIC R37-C2 body (slot ${SLOT_HEX}, bank{BANK}).\n"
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


def _mutate_same_size_preserve_mtime(path: Path, old: bytes, new: bytes) -> None:
    """Deterministic same-size mutation that preserves mtime (defeats stat-only cache keys)."""
    assert isinstance(old, (bytes, bytearray))
    assert isinstance(new, (bytes, bytearray))
    assert len(new) == len(old), (len(new), len(old))
    assert new != old
    st = path.stat()
    path.write_bytes(new)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    st2 = path.stat()
    # Guard: the test only proves the stale-cache case if stat stayed identical.
    assert st2.st_size == st.st_size
    assert st2.st_mtime_ns == st.st_mtime_ns


class R37C2CacheInvalidationTests(unittest.TestCase):
    def setUp(self):
        build_rom._trusted_dev_rom_cache_clear()

    def tearDown(self):
        build_rom._trusted_dev_rom_cache_clear()

    def _build_and_verify(self, root: Path, out: Path) -> bytes:
        rom = build_rom.build(out, "debug", root=root)
        data = rom.read_bytes()
        build_rom.verify_dev_rom(data, root=root)
        return data

    def test_included_source_same_size_mtime_mutation_invalidates_cache(self):
        """A provenance-relevant included .s body change must not reuse stale trusted ROM."""
        with tempfile.TemporaryDirectory() as td:
            root = _make_temp_root(td)
            out = Path(td) / "out"
            rom_a = self._build_and_verify(root, out)

            # Mutate an actual build input (mapped body source). Same size + preserved mtime
            # means a stat-only fingerprint would wrongly reuse the cached trusted rebuild.
            body = root / "src" / "bank1" / f"slot_{SLOT_HEX}_bank{BANK}.s"
            old = body.read_bytes()
            new = old.replace(b"#$A5", b"#$A6")
            _mutate_same_size_preserve_mtime(body, old, new)

            # Stale/tampered case: the old ROM must NOT pass after the input changed.
            # The cache must re-evaluate (rebuild from mutated sources) and reject mismatch.
            with self.assertRaises(ValueError) as ctx:
                build_rom.verify_dev_rom(rom_a, root=root)
            self.assertIn("not byte-identical to an independent rebuild", str(ctx.exception))

            # The mutated source is valid; rebuilding produces a different ROM that is trusted.
            build_rom._trusted_dev_rom_cache_clear()
            out2 = Path(td) / "out2"
            rom_b = build_rom.build(out2, "debug", root=root).read_bytes()
            self.assertNotEqual(rom_a, rom_b)
            build_rom.verify_dev_rom(rom_b, root=root)

    def test_formal_dev_map_same_size_mtime_mutation_is_reevaluated_and_bad_input_rejected(self):
        """A formal dev-map mutation must invalidate cache; bad map input is rejected."""
        with tempfile.TemporaryDirectory() as td:
            root = _make_temp_root(td)
            out = Path(td) / "out"
            rom_a = self._build_and_verify(root, out)

            # Same-size, same-mtime mutation of the formal dev multibank map.
            # "bank": 1 -> "bank": 9 keeps length but references an undeclared bank: bad input.
            map_path = root / "spec" / "multibank_map_dev.json"
            old = map_path.read_bytes()
            new = old.replace(b'"bank": 1', b'"bank": 9')
            _mutate_same_size_preserve_mtime(map_path, old, new)

            # Cache must not reuse stale trust. Rebuild must see the mutated map and reject it.
            with self.assertRaises((ValueError, OSError, RuntimeError)) as ctx:
                build_rom.verify_dev_rom(rom_a, root=root)
            msg = str(ctx.exception)
            self.assertTrue(
                ("undeclared bank" in msg)
                or ("bank" in msg.lower() and ("invalid" in msg.lower() or "undeclared" in msg.lower() or "mismatch" in msg.lower()))
                or ("not byte-identical" in msg),
                msg,
            )

            # Restored original map is trusted again for its matching ROM.
            build_rom._trusted_dev_rom_cache_clear()
            map_path.write_bytes(old)
            st = os.stat(map_path)
            os.utime(map_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
            out2 = Path(td) / "out2"
            rom_restored = build_rom.build(out2, "debug", root=root).read_bytes()
            self.assertEqual(rom_a, rom_restored)
            build_rom.verify_dev_rom(rom_restored, root=root)

    def test_formal_dev_map_content_change_invalidates_cache_even_when_stat_preserved(self):
        """A valid dev-map slot-key change (same size/mtime) must not let an old ROM pass."""
        with tempfile.TemporaryDirectory() as td:
            root = _make_temp_root(td)
            out = Path(td) / "out"
            rom_a = self._build_and_verify(root, out)

            # Change slot key "10" -> "11" (same length). Slot $11 has no override in root,
            # so build_rom.build() rejects it as non-override slot: bad input.
            map_path = root / "spec" / "multibank_map_dev.json"
            old = map_path.read_bytes()
            new = old.replace(b'"10"', b'"11"')
            _mutate_same_size_preserve_mtime(map_path, old, new)

            # Stale cache must not accept old ROM; mutated map must be re-evaluated and rejected.
            with self.assertRaises((ValueError, OSError, RuntimeError)) as ctx:
                build_rom.verify_dev_rom(rom_a, root=root)
            msg = str(ctx.exception)
            self.assertTrue(
                ("non-override slot" in msg)
                or ("$11" in msg)
                or ("not byte-identical" in msg)
                or ("map" in msg.lower()),
                msg,
            )


if __name__ == "__main__":
    unittest.main()
