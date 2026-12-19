"""R50-D: the EX_DSPON locator must only accept a sibling .dbg that is the trusted build's.

ROM/bank SHA256 checks against manifest.json prove the ROM bytes, not where the
sibling ld65 debug info came from. locate_slot_body() therefore compares the
sibling .dbg against the debug info emitted by the same trusted source rebuild
that verify_dev_rom() accepts, and rejects any stale/substituted/foreign dbg
before a mutant is constructed.

Host-only: no Geargrafx execution here. The real-core run stays in
tests/integration/geargrafx_dev_dspon.py.
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))

from environment import cc65_skip_reason  # noqa: E402

import build_rom  # noqa: E402
import geargrafx_dev_dspon as dspon  # noqa: E402

SLOT = 0x32
SLOT_HEX = f"{SLOT:02X}"


def _slot_file_ids(dbg):
    mods = {m["id"] for m in dbg.get("mod", []) if Path(m.get("name", "")).name == f"slot_{SLOT_HEX}.o"}
    return {f["id"] for f in dbg.get("file", [])
            if any(x in mods for x in str(f.get("mod", "")).split("+"))}


def _slot_span_ids(dbg, file_ids):
    spans = {s["id"]: s for s in dbg.get("span", []) if "id" in s}
    ids = []
    for line in dbg.get("line", []):
        if line.get("file") in file_ids:
            ids.extend(sid for sid in filter(None, line.get("span", "").split("+")) if sid in spans)
    return ids


def _rewrite_dbg(path, mutate):
    records = dspon.parse_dbg(path.read_text(encoding="utf-8"))
    mutate(records)
    lines = []
    for kind, rows in records.items():
        for fields in rows:
            body = ",".join(f'{k}="{v}"' if any(c in v for c in " ,") else f"{k}={v}"
                            for k, v in fields.items())
            lines.append(f"{kind}\t{body}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@unittest.skipIf(cc65_skip_reason() is not None, f"cc65 unavailable: {cc65_skip_reason()}")
class R50dDsponDbgIdentity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="r50d-dspon-dbg-")
        cls.base = Path(cls._tmp.name) / "base"
        build_rom.build(cls.base)
        cls.rom = cls.base / "dev-only-not-compatible-syscard3.pce"
        cls.data = cls.rom.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _copy(self):
        dst = Path(self._tmp.name) / f"case-{self._testMethodName}"
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(self.base, dst)
        return dst

    def _locate(self, folder):
        rom = folder / self.rom.name
        return dspon.locate_slot_body(rom.read_bytes(), rom, SLOT,
                                      manifest=dspon._manifest_for_rom(rom), root=ROOT)

    def _assert_dbg_rejected(self, folder):
        with self.assertRaises(ValueError) as ctx:
            self._locate(folder)
        self.assertIn("BLOCKED", str(ctx.exception))
        return str(ctx.exception)

    def test_positive_trusted_dbg_accepted(self):
        loc = self._locate(self.base)
        self.assertEqual(loc["slot"], SLOT)
        self.assertEqual(loc["rom_sha256"], __import__("hashlib").sha256(self.data).hexdigest())
        self.assertTrue(loc["spans"])

    def test_missing_dbg_rejected(self):
        folder = self._copy()
        (folder / "dev.dbg").unlink()
        self.assertIn("debug info missing", self._assert_dbg_rejected(folder))

    def test_dbg_from_other_build_rejected(self):
        # Same ROM, dbg from a build of *different* sources (one extra NOP in slot_32.s).
        folder = self._copy()
        alt_root = Path(self._tmp.name) / "alt-root"
        if alt_root.exists():
            shutil.rmtree(alt_root)
        shutil.copytree(ROOT / "src", alt_root / "src")
        (alt_root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                    alt_root / "tests" / "integration" / "ipl_loader_rom.s")
        shutil.copytree(ROOT / "spec", alt_root / "spec")
        slot_src = alt_root / "src" / "overrides" / f"slot_{SLOT_HEX}.s"
        text = slot_src.read_text(encoding="utf-8")
        self.assertIn("api_slot_32:\n", text)
        # One extra instruction shifts the body layout, so the alt dbg really differs.
        slot_src.write_text(text.replace("api_slot_32:\n", "api_slot_32:\n    nop\n", 1), encoding="utf-8")
        alt_out = Path(self._tmp.name) / "alt-out"
        build_rom.build(alt_out, root=alt_root)
        shutil.copy2(alt_out / "dev.dbg", folder / "dev.dbg")
        self.assertIn("not the trusted build", self._assert_dbg_rejected(folder))

    def test_dbg_identity_mismatch_other_bank_dbg_rejected(self):
        folder = self._copy()
        shutil.copy2(folder / "bank1.dbg", folder / "dev.dbg")
        self.assertIn("not the trusted build", self._assert_dbg_rejected(folder))

    def test_same_entry_different_body_end_rejected(self):
        folder = self._copy()
        dbg = dspon.parse_dbg((folder / "dev.dbg").read_text(encoding="utf-8"))
        span_ids = set(_slot_span_ids(dbg, _slot_file_ids(dbg)))

        def mutate(records):
            spans = [s for s in records["span"] if s["id"] in span_ids]
            last = max(spans, key=lambda s: int(s["start"], 0) + int(s["size"], 0))
            last["size"] = str(int(last["size"], 0) + 1)

        _rewrite_dbg(folder / "dev.dbg", mutate)
        self.assertIn("not the trusted build", self._assert_dbg_rejected(folder))

    def test_stale_dbg_symbol_rejected(self):
        folder = self._copy()

        def mutate(records):
            for sym in records["sym"]:
                if sym.get("name") == f"api_slot_{SLOT_HEX}" and "val" in sym:
                    sym["val"] = f"0x{int(sym['val'], 0) - 1:04X}"
                    return
            raise AssertionError("api slot symbol missing in fixture dbg")

        _rewrite_dbg(folder / "dev.dbg", mutate)
        self.assertIn("not the trusted build", self._assert_dbg_rejected(folder))

    def test_adjacent_slot_span_rejected(self):
        folder = self._copy()
        dbg = dspon.parse_dbg((folder / "dev.dbg").read_text(encoding="utf-8"))
        own_files = _slot_file_ids(dbg)
        other_span = next(
            sid for line in dbg["line"] if line.get("file") not in own_files
            for sid in filter(None, line.get("span", "").split("+"))
            if any(s["id"] == sid for s in dbg["span"]))

        def mutate(records):
            for line in records["line"]:
                if line.get("file") in own_files and line.get("span"):
                    line["span"] = other_span
                    return
            raise AssertionError("no slot line record in fixture dbg")

        _rewrite_dbg(folder / "dev.dbg", mutate)
        self.assertIn("not the trusted build", self._assert_dbg_rejected(folder))

    def test_invalid_instruction_span_rejected(self):
        folder = self._copy()
        dbg = dspon.parse_dbg((folder / "dev.dbg").read_text(encoding="utf-8"))
        span_ids = set(_slot_span_ids(dbg, _slot_file_ids(dbg)))

        def mutate(records):
            for span in records["span"]:
                if span["id"] in span_ids:
                    span["size"] = "0"
                    return
            raise AssertionError("no slot span in fixture dbg")

        _rewrite_dbg(folder / "dev.dbg", mutate)
        self.assertIn("not the trusted build", self._assert_dbg_rejected(folder))


if __name__ == "__main__":
    unittest.main()
