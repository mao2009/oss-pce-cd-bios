"""Wave3 W8: BURAM $18-$1D Tier1 safety guards (HOST MODEL, SYNTHETIC ONLY).

Host-only. No emulator, no BIOS/ROM byte, no reference JSR, no ./rom/ content,
no build, and no real backup-RAM or user save is read or written. Every case
runs against in-memory synthetic fixtures through the existing host models:

- tools/bm_format_model.py  ($18 BM_FORMAT destructive-confirmation gate)
- tools/buram_free_judge.py ($19 BM_FREE free-space judge)
- tools/bm_delete_judge.py  ($1C BM_DELETE delete judge; name-gate shared
  with the $1A/$1B/$1D 12-byte name rule)
- files_list() below         ($1D BM_FILES enumeration: PROJECT-INVENTED,
  in-memory read of a bm_delete_judge mock image in stored order; NOT a
  System Card routine and NOT the real backup-RAM format)

Evidence class: HOST_MODEL. SYNTHETIC only. release_eligible=false.
Reference ABI VERIFIED 0/81, reference JSR 0/81, owner-approved DEV_CALLABLE 0
are unchanged by this file. Genuine $18-$1D callee behavior stays UNKNOWN and
BLOCKED_ABI per docs/research/302-bm-format-contract.md,
docs/305-bm-free-contract.md, and docs/38-bm-delete-contract.md.
"""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import bm_delete_judge as dj  # noqa: E402
import bm_format_model as fm  # noqa: E402
import buram_free_judge as fj  # noqa: E402

# Evidence markers pinned by TestEvidenceMarkers below.
EVIDENCE_CLASS = "HOST_MODEL"
SYNTHETIC = True
RELEASE_ELIGIBLE = False
SLOTS_UNDER_TEST = (0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D)

N_A = b"\x00\x00FILE_A    "
N_B = b"\x00\x00FILE_B    "
N_C = b"\x00\x00FILE_C    "
N_MISSING = b"\x00\x00NOPE      "

FILES_OK = "OK"
FILES_NOT_FORMATTED = "NOT_FORMATTED"
FILES_CORRUPTED = "CORRUPTED"


def files_list(image):
    """PROJECT-INVENTED synthetic $1D enumeration over a bm_delete_judge mock image.

    Read-only: returns (status, names-or-None, snapshot). Names are the stored
    12-byte entries in stored order. Unformatted images refuse the listing
    (NOT_FORMATTED); structure/audit failures refuse it (CORRUPTED) without
    calling any delete path. SYNTHETIC ONLY; not a BIOS routine.
    """
    if not dj._is_snapshotable(image):
        return FILES_CORRUPTED, None, dj._empty_image()
    if dj._clean_errors(image) is not None:
        return FILES_CORRUPTED, None, dj._snapshot(image)
    if not image["formatted"]:
        return FILES_NOT_FORMATTED, None, dj._snapshot(image)
    return FILES_OK, [bytes(e["name"]) for e in image["entries"]], dj._snapshot(image)


def _formatted(size=fm.MIN_CAPACITY):
    image = bytearray(size)
    image[:len(fm.SIGNATURE)] = fm.SIGNATURE
    return bytes(image)


class TestEvidenceMarkers(unittest.TestCase):
    """Synthetic + release-ineligible markers (HOST_MODEL, no hardware)."""

    def test_evidence_markers_pin_synthetic_host_only(self):
        self.assertEqual(EVIDENCE_CLASS, "HOST_MODEL")
        self.assertTrue(SYNTHETIC)
        self.assertFalse(RELEASE_ELIGIBLE)
        self.assertEqual(SLOTS_UNDER_TEST, (0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D))

    def test_models_are_import_clean_and_do_no_io(self):
        for name in ("bm_format_model.py", "buram_free_judge.py", "bm_delete_judge.py"):
            tree = ast.parse((ROOT / "tools" / name).read_text(encoding="utf-8"))
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(a.name.split(".")[0] for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports.add(node.module.split(".")[0])
            self.assertEqual(imports, set(), f"{name} must import nothing (host model)")
            src = (ROOT / "tools" / name).read_text(encoding="utf-8")
            for token in ("open(", "read_bytes", "write_bytes", "socket", "subprocess"):
                self.assertNotIn(token, src, f"{name} must not do I/O")


class TestFormatDestructiveConfirmation(unittest.TestCase):
    """$18 BM_FORMAT: exact-True confirmation gate (synthetic model)."""

    def test_default_without_flag_refuses(self):
        image = bytes(fm.MIN_CAPACITY)
        self.assertEqual(fm.format_image(image), (fm.REFUSED_UNCONFIRMED, image))

    def test_falsy_and_truthy_non_true_values_refuse(self):
        for flag in (False, None, 0, 1, "yes", b"yes", 1.0):
            with self.subTest(flag=flag):
                image = bytes(fm.MIN_CAPACITY)
                status, out = fm.format_image(image, allow_destructive=flag)
                self.assertEqual(status, fm.REFUSED_UNCONFIRMED)
                self.assertEqual(out, image)

    def test_confirmed_blank_formats_with_signature_and_zero_body(self):
        status, out = fm.format_image(bytes(256), allow_destructive=True)
        self.assertEqual(status, fm.OK)
        self.assertEqual(len(out), 256)
        self.assertEqual(out[:len(fm.SIGNATURE)], fm.SIGNATURE)
        self.assertEqual(fm.classify(out), fm.VALID)
        self.assertEqual(out[len(fm.SIGNATURE):], bytes(256 - len(fm.SIGNATURE)))

    def test_confirmed_invalid_signature_recovers_without_mutating_input(self):
        corrupt = bytearray(_formatted())
        corrupt[0] ^= 0xFF
        before = bytes(corrupt)
        self.assertEqual(fm.classify(before), fm.INVALID)
        status, out = fm.format_image(before, allow_destructive=True)
        self.assertEqual(status, fm.OK)
        self.assertEqual(fm.classify(out), fm.VALID)
        self.assertEqual(before, bytes(corrupt))

    def test_confirmed_on_formatted_refuses_double_initialization(self):
        image = _formatted()
        status, out = fm.format_image(image, allow_destructive=True)
        self.assertEqual(status, fm.ALREADY_FORMATTED)
        self.assertEqual(out, image)

    def test_unconfirmed_on_formatted_still_refuses(self):
        image = _formatted()
        status, out = fm.format_image(image, allow_destructive=False)
        self.assertEqual(status, fm.REFUSED_UNCONFIRMED)
        self.assertEqual(out, image)

    def test_confirmed_short_image_reports_capacity(self):
        image = bytes(fm.MIN_CAPACITY - 1)
        status, out = fm.format_image(image, allow_destructive=True)
        self.assertEqual(status, fm.INSUFFICIENT_CAPACITY)
        self.assertEqual(out, image)

    def test_non_bytes_input_raises_type_error(self):
        with self.assertRaises(TypeError):
            fm.format_image([0] * fm.MIN_CAPACITY, allow_destructive=True)
        with self.assertRaises(TypeError):
            fm.format_image("not-bytes", allow_destructive=True)


class TestDeleteMissingFile(unittest.TestCase):
    """$1C BM_DELETE: missing-file and unformatted guards (synthetic model)."""

    def test_missing_name_returns_not_found_byte_identical(self):
        img = dj.make_image(entries=[(N_A, b"hello")])
        outcome, out = dj.judge(img, N_MISSING)
        self.assertEqual(outcome, dj.NOT_FOUND)
        self.assertTrue(dj._images_equal(out, img))

    def test_empty_formatted_image_is_not_found(self):
        outcome, out = dj.judge(dj.make_image(entries=[]), N_A)
        self.assertEqual(outcome, dj.NOT_FOUND)
        self.assertEqual(out["entries"], [])

    def test_double_delete_second_is_not_found(self):
        img = dj.make_image(entries=[(N_A, b"a")])
        first, once = dj.judge(img, N_A)
        self.assertEqual(first, dj.OK)
        second, twice = dj.judge(once, N_A)
        self.assertEqual(second, dj.NOT_FOUND)
        self.assertTrue(dj._images_equal(twice, once))

    def test_case_differs_is_a_different_name(self):
        img = dj.make_image(entries=[(b"\x00\x00FOO       ", b"upper")])
        outcome, _ = dj.judge(img, b"\x00\x00foo       ")
        self.assertEqual(outcome, dj.NOT_FOUND)

    def test_unformatted_returns_not_formatted_byte_identical(self):
        img = dj.make_image(entries=[(N_A, b"a")], formatted=False)
        outcome, out = dj.judge(img, N_A)
        self.assertEqual(outcome, dj.NOT_FORMATTED)
        self.assertTrue(dj._images_equal(out, img))

    def test_success_removes_only_target_in_order(self):
        img = dj.make_image(entries=[(N_A, b"a"), (N_B, b"bb"), (N_C, b"ccc")])
        status, out = dj.judge(img, N_B)
        self.assertEqual(status, dj.OK)
        self.assertEqual([bytes(e["name"]) for e in out["entries"]], [N_A, N_C])
        self.assertEqual([bytes(e["data"]) for e in out["entries"]], [b"a", b"ccc"])
        self.assertEqual(out["end"], dj.mock_used(out["entries"]))


class TestFreeOnUnformatted(unittest.TestCase):
    """$19 BM_FREE: unformatted/size/header guards (synthetic model)."""

    def test_fresh_image_reports_all_blocks_free(self):
        verdict, free, _ = fj.judge_free(fj.make_image())
        self.assertEqual((verdict, free), (fj.OK, fj.NDATA))

    def test_full_image_reports_zero_free_but_stays_ok(self):
        verdict, free, _ = fj.judge_free(fj.make_image(used=range(fj.NDATA)))
        self.assertEqual((verdict, free), (fj.OK, 0))

    def test_erased_and_blank_are_unformatted_with_no_free_count(self):
        for image in (fj.ERASED, fj.BLANK):
            with self.subTest(head=image[:4]):
                verdict, free, _ = fj.judge_free(image)
                self.assertEqual((verdict, free), (fj.UNFORMATTED, None))

    def test_wrong_size_is_bad_size(self):
        image = fj.make_image()
        for size in (0, fj.SIZE - 1, fj.SIZE + 1):
            with self.subTest(size=size):
                verdict, free, _ = fj.judge_free((image + bytes(size))[:size])
                self.assertEqual((verdict, free), (fj.BAD_SIZE, None))

    def test_magic_mismatch_is_invalid_not_unformatted(self):
        data = bytearray(fj.make_image())
        data[0:4] = b"XXXX"
        self.assertEqual(fj.judge_free(bytes(data))[0], fj.INVALID_HEADER)

    def test_checksum_mismatch_is_invalid_header(self):
        image = fj.make_image()
        data = bytearray(image)
        data[15] = (data[15] + 1) & 0xFF
        self.assertEqual(fj.judge_free(bytes(data))[0], fj.INVALID_HEADER)


class TestFilesEnumeration(unittest.TestCase):
    """$1D BM_FILES: empty/full enumeration guards (synthetic model)."""

    def test_empty_formatted_image_lists_zero_names(self):
        status, names, snap = files_list(dj.make_image(entries=[]))
        self.assertEqual(status, FILES_OK)
        self.assertEqual(names, [])
        self.assertTrue(dj._images_equal(snap, dj.make_image(entries=[])))

    def test_enumeration_returns_names_in_stored_order(self):
        img = dj.make_image(entries=[(N_A, b"a"), (N_B, b"bb"), (N_C, b"ccc")])
        status, names, _ = files_list(img)
        self.assertEqual(status, FILES_OK)
        self.assertEqual(names, [N_A, N_B, N_C])

    def test_full_image_still_enumerates_all_names(self):
        img = dj.make_image(entries=[(N_A, b"x" * (2048 - 18))])
        status, names, _ = files_list(img)
        self.assertEqual(status, FILES_OK)
        self.assertEqual(names, [N_A])

    def test_unformatted_image_refuses_listing(self):
        img = dj.make_image(entries=[(N_A, b"a")], formatted=False)
        status, names, snap = files_list(img)
        self.assertEqual(status, FILES_NOT_FORMATTED)
        self.assertIsNone(names)
        self.assertTrue(dj._images_equal(snap, img))

    def test_corrupt_images_refuse_listing(self):
        dup = {"entries": [{"name": N_A, "data": b"a"}, {"name": N_A, "data": b"b"}],
               "formatted": True, "capacity": 2048, "end": 2 * (18 + 1)}
        status, names, _ = files_list(dup)
        self.assertEqual(status, FILES_CORRUPTED)
        self.assertIsNone(names)
        good = dj.make_image(entries=[(N_A, b"a")])
        bad = dj._snapshot(good)
        bad["end"] = bad["end"] + 1
        status, names, _ = files_list(bad)
        self.assertEqual(status, FILES_CORRUPTED)
        self.assertIsNone(names)

    def test_listing_matches_delete_order_after_middle_delete(self):
        img = dj.make_image(entries=[(N_A, b"a"), (N_B, b"bb"), (N_C, b"ccc")])
        _, deleted = dj.judge(img, N_B)
        status, names, _ = files_list(deleted)
        self.assertEqual(status, FILES_OK)
        self.assertEqual(names, [N_A, N_C])


class TestNameLengthBoundaries(unittest.TestCase):
    """$1A/$1B/$1C/$1D: 12-byte name boundaries (synthetic gate)."""

    def test_exactly_12_bytes_is_accepted(self):
        self.assertTrue(dj.validate_input(b"\x00\x00PAD       "))
        img = dj.make_image(entries=[(b"\x00\x00PAD       ", b"d")])
        self.assertEqual(dj.judge(img, b"\x00\x00PAD       ")[0], dj.OK)

    def test_11_13_and_empty_names_are_refused_without_mutation(self):
        img = dj.make_image(entries=[(N_A, b"a")])
        for bad in (b"", b"short", b"\x00\x00PAD      ", b"\x00\x00PAD        ",
                    b"this name is far too long"):
            with self.subTest(bad=bad):
                outcome, out = dj.judge(img, bad)
                self.assertEqual(outcome, dj.REFUSED)
                self.assertTrue(dj._images_equal(out, img))

    def test_non_bytes_names_are_refused(self):
        img = dj.make_image(entries=[(N_A, b"a")])
        for bad in ("FILE_A", None, 12345, ["x"], {"n": 1}):
            with self.subTest(bad=bad):
                outcome, out = dj.judge(img, bad)
                self.assertEqual(outcome, dj.REFUSED)
                self.assertTrue(dj._images_equal(out, img))

    def test_bytearray_12_is_accepted(self):
        img = dj.make_image(entries=[(bytearray(N_A), bytearray(b"a"))])
        self.assertEqual(dj.judge(img, bytearray(N_A))[0], dj.OK)

    def test_nul_containing_12_bytes_exact_matches(self):
        name = b"\x00\x00A\x00B       "
        self.assertEqual(len(name), 12)
        img = dj.make_image(entries=[(name, b"d")])
        self.assertEqual(dj.judge(img, name)[0], dj.OK)
        self.assertEqual(dj.judge(img, N_A)[0], dj.NOT_FOUND)

    def test_nonzero_uniqueness_prefix_is_a_different_name(self):
        img = dj.make_image(entries=[(b"\x01\x02FILE_A    ", b"d")])
        self.assertEqual(dj.judge(img, b"\x01\x02FILE_A    ")[0], dj.OK)
        self.assertEqual(dj.judge(img, b"\x00\x00FILE_A    ")[0], dj.NOT_FOUND)

    def test_every_single_bit_flip_of_name_is_not_ok(self):
        img = dj.make_image(entries=[(N_A, b"hello")])
        self.assertEqual(dj.mutation_self_check(img, N_A), 12 * 8)


if __name__ == "__main__":
    unittest.main()
