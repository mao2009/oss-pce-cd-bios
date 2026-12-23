"""#1165: per-bank manifest SHA-256 binding for every used bank (host-only).

Audit gap (PR #1164 review R1-03): the manifest carried ``bank2_sha256`` /
``bank3_sha256`` for the experimental profile and ``bank3_sha256`` for normal
DEV, but they were only shape-checked (64-hex). Nothing bound them to the
map's exact bank set or to the linked 256 KiB image, and the execution
evidence path carried bank0/bank1 only.
"""
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from multibank_link import (  # noqa: E402
    BANK_BYTES,
    IMAGE_BYTES,
    manifest_bank_sha_fields,
    recorded_bank_sha_fields,
    verify_bank_sha_bindings,
)

DEV_MAP = json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))
EXPERIMENTAL_MAP = json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))


def _blob(fill: int) -> bytes:
    return bytes([fill]) * BANK_BYTES


def _image(banks: dict) -> bytes:
    data = bytearray(b"\xFF" * IMAGE_BYTES)
    for bank, blob in banks.items():
        if len(blob) != BANK_BYTES:
            raise ValueError("test fixture bank size")
        data[bank * BANK_BYTES:(bank + 1) * BANK_BYTES] = blob
    return bytes(data)


def _manifest(map_dict: dict, image: bytes) -> dict:
    manifest = {}
    for field in manifest_bank_sha_fields(map_dict):
        bank = int(field.removeprefix("bank").removesuffix("_sha256"))
        manifest[field] = hashlib.sha256(
            image[bank * BANK_BYTES:(bank + 1) * BANK_BYTES]).hexdigest()
    return manifest


class BankShaFieldSetTests(unittest.TestCase):
    def test_dev_map_fields_cover_every_used_bank(self):
        # normal DEV: bank0 common, $3F in bank1, $03 CD_READ code_data in
        # bank2, $45 in bank3, $42 in bank4, $44 in bank5, $41/$4F in bank6,
        # #1248 logo code_data in bank7.
        self.assertEqual(manifest_bank_sha_fields(DEV_MAP),
                         ("bank0_sha256", "bank1_sha256", "bank2_sha256",
                          "bank3_sha256", "bank4_sha256", "bank5_sha256",
                          "bank6_sha256", "bank7_sha256"))

    def test_experimental_map_fields_cover_every_used_bank(self):
        # experimental additionally places $34 in bank2, $42 in bank4 and
        # the #1248 logo code_data unit in bank7.
        self.assertEqual(manifest_bank_sha_fields(EXPERIMENTAL_MAP),
                         ("bank0_sha256", "bank1_sha256", "bank2_sha256",
                          "bank3_sha256", "bank4_sha256", "bank5_sha256",
                          "bank6_sha256", "bank7_sha256"))

    def test_recorded_fields_are_numeric_order_and_ignore_other_keys(self):
        manifest = {"source_sha256": "x", "bank10_sha256": "a", "bank2_sha256": "b",
                    "bank0_sha256": "c", "foo": "d"}
        self.assertEqual(recorded_bank_sha_fields(manifest),
                         ("bank0_sha256", "bank2_sha256", "bank10_sha256"))

    def test_invalid_map_shapes_refused(self):
        for bad in (None, [], {}, {"banks": []},
                    {"banks": {"32": {"role": "x"}}},
                    {"banks": {"zero": {"role": "x"}}}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    manifest_bank_sha_fields(bad)


class BankShaImageBindingTests(unittest.TestCase):
    def _dev_image(self):
        return _image({0: _blob(0x00), 1: _blob(0x11), 3: _blob(0x33)})

    def test_positive_dev_and_experimental_profiles(self):
        for map_dict, banks in (
            (DEV_MAP, {0: 0x00, 1: 0x11, 3: 0x33}),
            (EXPERIMENTAL_MAP, {0: 0x00, 1: 0x11, 2: 0x22, 3: 0x33, 4: 0x44,
                                5: 0x55, 7: 0x77}),
        ):
            with self.subTest(profile=map_dict["profile"]):
                image = _image({b: _blob(v) for b, v in banks.items()})
                manifest = _manifest(map_dict, image)
                bound = verify_bank_sha_bindings(image, manifest, map_dict)
                self.assertEqual(set(bound), set(manifest_bank_sha_fields(map_dict)))
                for field, digest in bound.items():
                    self.assertEqual(manifest[field], digest)

    def test_undeclared_bank_field_refused(self):
        image = self._dev_image()
        manifest = _manifest(DEV_MAP, image)
        manifest["bank8_sha256"] = "ab" * 32
        with self.assertRaisesRegex(ValueError, "undeclared"):
            verify_bank_sha_bindings(image, manifest, DEV_MAP)

    def test_missing_bank_field_refused(self):
        image = self._dev_image()
        manifest = _manifest(DEV_MAP, image)
        del manifest["bank3_sha256"]
        with self.assertRaisesRegex(ValueError, "bank3_sha256"):
            verify_bank_sha_bindings(image, manifest, DEV_MAP)

    def test_malformed_bank_field_refused(self):
        image = self._dev_image()
        manifest = _manifest(DEV_MAP, image)
        manifest["bank1_sha256"] = "not-hex"
        with self.assertRaisesRegex(ValueError, "bank1_sha256"):
            verify_bank_sha_bindings(image, manifest, DEV_MAP)

    def test_forged_bank_field_refused(self):
        image = self._dev_image()
        manifest = _manifest(DEV_MAP, image)
        # Shape-valid forgery: exactly what the old 64-hex-only check accepted.
        manifest["bank3_sha256"] = "99" * 32
        with self.assertRaisesRegex(ValueError, "bank3_sha256"):
            verify_bank_sha_bindings(image, manifest, DEV_MAP)

    def test_bank_contents_swapped_refused(self):
        image = self._dev_image()
        manifest = _manifest(DEV_MAP, image)
        swapped = bytearray(image)
        one = BANK_BYTES
        three = 3 * BANK_BYTES
        swapped[one:one + BANK_BYTES], swapped[three:three + BANK_BYTES] = (
            image[three:three + BANK_BYTES], image[one:one + BANK_BYTES])
        with self.assertRaises(ValueError):
            verify_bank_sha_bindings(bytes(swapped), manifest, DEV_MAP)

    def test_image_shape_refused(self):
        manifest = _manifest(DEV_MAP, self._dev_image())
        for bad in (b"", b"\xFF" * (IMAGE_BYTES - 1), "not-bytes", None):
            with self.subTest(bad_type=type(bad).__name__):
                with self.assertRaises(ValueError):
                    verify_bank_sha_bindings(bad, manifest, DEV_MAP)
        with self.assertRaises(ValueError):
            verify_bank_sha_bindings(self._dev_image(), [], DEV_MAP)


if __name__ == "__main__":
    unittest.main()
