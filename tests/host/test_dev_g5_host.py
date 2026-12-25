"""Host gates for the G5 DEV profile ROM (Issue #798). No core needed; needs pinned cc65.

The G5 profile reuses the normal DEV build (18 overrides, byte-identical) and
the experimental triple-link wiring ($02 CD_BASE proto + $03 CD_READ link +
$33 EX_DSPOFF) behind an explicit `--profile g5-experimental` entry. It never
claims genuine ABI compatibility.
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.environment import requires_cc65

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
sys.path.insert(0, str(ROOT / "tests" / "host"))

from tools import build_dev_g5  # noqa: E402
from tools import build_experimental_bios_boot as exp  # noqa: E402
from tools import build_rom  # noqa: E402


def _make_chain_disc(folder, mode="debug"):
    """Single-sector synthetic disc with the standard payload embedded at INDEX01=0."""
    from tools import make_cd_image
    from tools.build_cdload_exec import USER_OFFSET, encode_sector
    from tools.build_experimental_bios_boot import build_experimental_payload
    from tools.experimental_track_selection import selection_from_cue, snapshot_media
    from tools.make_cd_image import BIN_NAME, CUE_NAME, RAW_BYTES, build_image
    media = folder / "media"
    build_image(media)
    cue0 = media / CUE_NAME
    build_dir = folder / "pay"
    code, syms = build_experimental_payload(build_dir, mode)
    raw = bytearray((media / BIN_NAME).read_bytes())
    raw[0 * RAW_BYTES + USER_OFFSET:0 * RAW_BYTES + USER_OFFSET + 2048] = encode_sector(0, code)
    (media / BIN_NAME).write_bytes(bytes(raw))
    cue = snapshot_media(cue0, folder / "mounted")
    return cue, code, syms, selection_from_cue(cue, cue)


@requires_cc65
class DevG5ProfileHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        cls.base_dir = cls.folder / "base"
        cls.normal_path = build_rom.build(cls.base_dir, root=ROOT)
        cls.normal = cls.normal_path.read_bytes()
        cls.cue, cls.code, cls.syms, cls.selected = _make_chain_disc(cls.folder)
        cls.out = cls.folder / "bios-dev-g5"
        cls.g5_path = build_dev_g5.build_g5_dev_rom(cls.normal_path, cls.out, "debug",
                                                    cls.cue, cls.code, cls.syms)
        cls.g5 = cls.g5_path.read_bytes()
        cls.manifest = json.loads((cls.out / "manifest.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_output_files(self):
        self.assertEqual(self.g5_path.name, build_dev_g5.G5_ROM_NAME)
        self.assertTrue((self.out / "manifest.json").is_file())
        self.assertTrue((self.out / "trace-labels.txt").is_file())
        self.assertEqual(len(self.g5), build_rom.IMAGE_BYTES)
        self.assertEqual(self.g5[build_rom.BANK_BYTES:],
                         b"\xff" * (build_rom.IMAGE_BYTES - build_rom.BANK_BYTES))

    def test_normal_dev_rom_untouched(self):
        # The profile build must not mutate its normal input, and the input
        # must still be byte-identical to an independent rebuild.
        self.assertEqual(self.normal_path.read_bytes(), self.normal)
        with tempfile.TemporaryDirectory() as tmp:
            fresh = build_rom.build(Path(tmp) / "fresh", root=ROOT)
            self.assertEqual(fresh.read_bytes(), self.normal)
        build_rom.verify_dev_rom(self.normal,
                                 manifest=self.base_dir / "manifest.json")

    def test_api_area_diff_confined_to_api_region(self):
        normal, g5 = self.normal, self.g5
        self.assertEqual(len(normal), len(g5))
        diff = [i for i in range(0x1000) if normal[i] != g5[i]]
        # Exact pre-patch identity is enforced inside the builder against an
        # API-only reference (validate_prepatch_api_area), because the
        # #1241 fail-closed stubs legitimately shift the whole API area.
        # Here the wiring must still take effect and nothing at or above the
        # probe overlay ($E800) or in BOOT ($F000+) may move.
        slot02 = self.manifest["labels"]["api_slot_02"] - 0xE000
        windows = (set(range(slot02, slot02 + 5))
                   | set(range(3 * 0x33, 3 * 0x33 + 3))
                   | set(range(3 * 0x03, 3 * 0x03 + 3)))
        self.assertTrue(diff, "G5 wiring must take effect (no silent no-op)")
        self.assertTrue(set(diff) <= set(range(0x800)),
                        f"API-area diff outside $E000-$E7FF: {[hex(i) for i in diff if i >= 0x800][:8]}")
        for window in (set(range(slot02, slot02 + 5)),
                       set(range(3 * 0x33, 3 * 0x33 + 3)),
                       set(range(3 * 0x03, 3 * 0x03 + 3))):
            self.assertTrue(set(diff) & window, "a wiring window took no effect")

    def test_wired_entries_are_jmp_to_boot(self):
        # Slots $03/$33: direct table JMP to the BOOT body. Slot $02 keeps the
        # documented two-stage wiring (table -> api_slot_02 -> JMP proto+NOPs).
        for slot, name in ((0x03, "cd_read_link_entry"), (0x33, "experimental_slot_33")):
            at = 3 * slot
            self.assertEqual(self.g5[at], 0x4C, f"slot ${slot:02X} entry is not JMP")
            target = self.g5[at + 1] | (self.g5[at + 2] << 8)
            self.assertEqual(target, self.manifest["labels"][name])
            self.assertGreaterEqual(target, 0xF000)
            self.assertLess(target, 0xFFF6)
        at = 3 * 0x02
        self.assertEqual(self.g5[at], 0x4C)
        stage1 = self.g5[at + 1] | (self.g5[at + 2] << 8)
        self.assertEqual(stage1, self.manifest["labels"]["api_slot_02"])
        proto = self.manifest["labels"]["cd_base_proto_entry"]
        second = bytes(self.g5[stage1 - 0xE000:stage1 - 0xE000 + 5])
        self.assertEqual(second, bytes((0x4C, proto & 0xFF, (proto >> 8) & 0xFF, 0xEA, 0xEA)))
        self.assertGreaterEqual(proto, 0xF000)
        self.assertLess(proto, 0xFFF6)

    def test_eighteen_overrides_kept(self):
        # Fail-closed bank-dispatched slots (#1241) are intentionally stubs,
        # not the normal DEV dispatchers; every other override is unchanged.
        fail_closed = build_rom.g5_fail_closed_slots(ROOT)
        for slot in sorted(build_rom.overrides(ROOT)):
            if slot in (0x02, 0x03, 0x33) or slot in fail_closed:
                continue
            at = 3 * slot
            self.assertEqual(self.g5[at], 0x4C, f"slot ${slot:02X} entry is not JMP")
            new = self.g5[at + 1] | (self.g5[at + 2] << 8)
            old = self.normal[at + 1] | (self.normal[at + 2] << 8)
            if slot == 0x46:
                # Bank0 wrapper by contract: its tail JMP operand follows $45.
                slot45 = self.g5[3 * 0x45 + 1] | (self.g5[3 * 0x45 + 2] << 8)
                self.assertIn(bytes((0x4C, slot45 & 0xFF, (slot45 >> 8) & 0xFF)),
                              self.g5[new - 0xE000:new - 0xE000 + 16])
                continue
            # The fail-closed stubs shift later bodies; the body bytes must be
            # unchanged, only their address may move.
            self.assertEqual(self.g5[new - 0xE000:new - 0xE000 + 8],
                             self.normal[old - 0xE000:old - 0xE000 + 8],
                             f"override slot ${slot:02X} body changed")

    def test_bank_dispatched_entries_are_fail_closed_stubs(self):
        """Option B in the G5 DEV profile: exact stub, X=slot, non-returning."""
        from test_g5_4f_bank_dispatch_safety import (_classify, _entry_target,
                                                    _reject_stub, _wrapper_tail_jump)
        unimpl = self.manifest["labels"]["api_unimplemented"]
        slots = build_rom.g5_fail_closed_slots(ROOT)
        for slot in sorted(slots):
            with self.subTest(slot=f"${slot:02X}"):
                target = _reject_stub(self.g5, slot, unimpl)
                self.assertEqual(_classify(self.g5, slot, unimpl), ("fail_closed", target))
        # $46 is a bank0 wrapper by contract: it tail-jumps to the $45 stub,
        # so the reject carries X=$45. X=$46 remains an Owner decision.
        _target, jmp_target, _wrapper = _wrapper_tail_jump(self.g5, 0x46)
        self.assertEqual(jmp_target, _entry_target(self.g5, 0x45))

    def test_vectors_and_probe_overlay(self):
        reset = int.from_bytes(self.g5[0x1FFE:0x2000], "little")
        self.assertEqual(reset, self.manifest["symbols"]["experimental_bios_reset"])
        self.assertEqual(self.g5[reset & 0x1FFF], 0x78)  # SEI first
        # $E800-$EFFF probe overlay stays padding.
        self.assertEqual(self.g5[0x0800:0x1000], b"\xff" * 0x800)

    def test_manifest_gates(self):
        manifest = self.manifest
        self.assertEqual(manifest["rom_name"], build_dev_g5.G5_ROM_NAME)
        self.assertEqual(manifest["rom_sha256"], hashlib.sha256(self.g5).hexdigest())
        self.assertEqual(manifest["rom_bytes"], build_rom.IMAGE_BYTES)
        self.assertFalse(manifest["release_eligible"])
        self.assertFalse(manifest["dev_callable"])
        self.assertIn(manifest["system_card_abi"], ("NO_CLAIM",))
        self.assertIn("g5_profile", manifest)
        profile = manifest["g5_profile"]
        self.assertEqual(profile["profile"], "g5-experimental")
        self.assertEqual(profile["normal_dev_rom_sha256"], hashlib.sha256(self.normal).hexdigest())
        # 26 pre-#1204 overrides + $33 EX_DSPOFF and $47 MA_ATNI (OVERRIDES_HI)
        # + $01 CD_RESET, $03 CD_READ, $02 CD_BASE and $1D BM_FILES (DEV-only bodies).
        self.assertEqual(profile["normal_dev_overrides"], 36)
        self.assertEqual(profile["experimental_slots"], ["$02", "$03", "$33"])
        # The G5 entry point always passes the derived fail-closed set to the
        # generic experimental builder (whose fail_closed_slots=None path is
        # intentionally not G5: see the #1241 research record).
        derived = build_rom.g5_fail_closed_slots(ROOT)
        self.assertEqual(profile["fail_closed_slots"],
                         [f"${s:02X}" for s in sorted(derived)])
        self.assertEqual(derived, frozenset({0x3F, 0x41, 0x42, 0x43, 0x44, 0x45, 0x4F}))
        self.assertEqual(profile["reference_jsr"], "0/81")
        self.assertEqual(profile["abi_verified"], "0/81")
        self.assertFalse(profile["release_eligible"])

    def test_g5_manifest_normal_dev_rom_has_no_local_path(self):
        # Regression for CodeRabbit Minor (discussion_r4583010764): the G5
        # manifest must not leak the local checkout path via normal_dev_rom.
        # RED on the old `str(base_path)` implementation, GREEN on `base_path.name`.
        profile = self.manifest["g5_profile"]
        expected = self.normal_path.name
        self.assertEqual(profile["normal_dev_rom"], expected)
        value = profile["normal_dev_rom"]
        self.assertFalse(Path(value).is_absolute(),
                         f"normal_dev_rom must not be absolute: {value!r}")
        self.assertNotIn("/", value, "normal_dev_rom must be a basename, not a path")
        self.assertNotIn("\\", value, "normal_dev_rom must be a basename, not a path")
        self.assertNotIn("/home/", value)
        self.assertNotIn("/Users/", value)
        self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", value),
                           f"normal_dev_rom must not contain a Windows drive path: {value!r}")
        # G5-added metadata as a whole must not embed the local work directory.
        blob = json.dumps(profile, sort_keys=True)
        for leaked in (str(self.folder), str(self.base_dir), str(self.out)):
            self.assertNotIn(leaked, blob,
                             f"G5 metadata leaks local directory {leaked!r}")
        self.assertNotIn("/home/", blob)
        self.assertNotIn("/Users/", blob)
        self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", blob),
                           "G5 metadata must not contain a Windows drive path")

    def test_g5_manifest_sha_and_gates_preserved(self):
        # normal_dev_rom_sha256 unchanged, ROM bytes unchanged, gates kept.
        profile = self.manifest["g5_profile"]
        self.assertEqual(profile["normal_dev_rom_sha256"],
                         hashlib.sha256(self.normal).hexdigest())
        self.assertEqual(self.manifest["rom_sha256"], hashlib.sha256(self.g5).hexdigest())
        self.assertEqual(len(self.normal), build_rom.IMAGE_BYTES)
        self.assertEqual(len(self.g5), build_rom.IMAGE_BYTES)
        # 26 pre-#1204 overrides + $33 EX_DSPOFF and $47 MA_ATNI (OVERRIDES_HI)
        # + $01 CD_RESET, $03 CD_READ, $02 CD_BASE and $1D BM_FILES (DEV-only bodies).
        self.assertEqual(profile["normal_dev_overrides"], 36)
        self.assertEqual(profile["normal_dev_overrides"], len(build_rom.overrides(ROOT)))
        self.assertEqual(profile["experimental_slots"], ["$02", "$03", "$33"])
        self.assertFalse(profile["release_eligible"])
        self.assertFalse(profile["dev_callable"])
        self.assertFalse(self.manifest["release_eligible"])
        self.assertFalse(self.manifest["dev_callable"])
        # Existing g5_profile key structure is preserved.
        for key in ("profile", "normal_dev_rom", "normal_dev_rom_sha256",
                    "normal_dev_overrides", "experimental_slots", "entry",
                    "synthetic_only", "reference_jsr", "abi_verified",
                    "dev_callable", "release_eligible", "genuine_abi"):
            self.assertIn(key, profile, f"g5_profile lost key {key!r}")

    def test_rejects_cue_without_payload(self):
        from tools import make_cd_image
        fresh = self.folder / "fresh-media"
        make_cd_image.build_image(fresh)
        cue = fresh / make_cd_image.CUE_NAME
        from tools.experimental_track_selection import snapshot_media
        mounted = snapshot_media(cue, self.folder / "fresh-mounted")
        with self.assertRaisesRegex(ValueError, "payload"):
            build_dev_g5.build_g5_dev_rom(self.normal_path, self.folder / "bad1",
                                          "debug", mounted, self.code, self.syms)

    def test_rejects_output_equal_to_base_dir(self):
        with self.assertRaisesRegex(ValueError, "must not be the normal DEV ROM directory"):
            build_dev_g5.build_g5_dev_rom(self.normal_path, self.base_dir,
                                          "debug", self.cue, self.code, self.syms)
        # The normal manifest is intact (nothing was written).
        build_rom.verify_dev_rom(self.normal,
                                 manifest=self.base_dir / "manifest.json")

    def test_profile_rebuild_is_idempotent(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bios-dev-g5"
            first = build_dev_g5.run_profile(out, "debug")
            first_bytes = first.read_bytes()
            second = build_dev_g5.run_profile(out, "debug")
            self.assertEqual(second.read_bytes(), first_bytes)
            # The generated disc manifest describes the finalized media.
            disc_manifest = json.loads((out / "media" / "disc-manifest.json").read_text())
            final_bin = (out / "media" / "oss-pce-cd-test.bin").read_bytes()
            self.assertEqual(disc_manifest["bin_sha256"], hashlib.sha256(final_bin).hexdigest())
            from tools.make_cd_image import RAW_BYTES
            from tools.build_cdload_exec import USER_OFFSET
            sector0 = final_bin[0 * RAW_BYTES + USER_OFFSET:0 * RAW_BYTES + USER_OFFSET + 2048]
            self.assertEqual(disc_manifest["user_data_sha256"][0],
                             hashlib.sha256(sector0).hexdigest())

    def test_rebuild_refuses_foreign_snapshot_content(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bios-dev-g5"
            first = build_dev_g5.run_profile(out, "debug")
            first_bytes = first.read_bytes()
            # A rebuild reuses the identical snapshot (same ROM bytes).
            self.assertEqual(build_dev_g5.run_profile(out, "debug").read_bytes(), first_bytes)
            # Unknown content in the snapshot directory is refused, never deleted.
            (out / "media" / "mounted" / "user-placed.txt").write_text("do not touch")
            with self.assertRaisesRegex(ValueError, "refusing to replace unknown content"):
                build_dev_g5.run_profile(out, "debug")
            self.assertEqual((out / "media" / "mounted" / "user-placed.txt").read_text(),
                             "do not touch")

    @unittest.skipUnless(hasattr(os, "symlink"), "OS symlink not supported")
    def test_snapshot_symlinks_refused_fail_closed(self):
        # R2: snapshot reuse must not follow symlinks. RED against the old
        # is_dir()/is_file() check, which tracks links and reuses them.
        import shutil
        from tools.make_cd_image import BIN_NAME, CUE_NAME
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            out = folder / "bios-dev-g5"
            first = build_dev_g5.run_profile(out, "debug")
            first_bytes = first.read_bytes()
            # Baseline: a second consecutive build succeeds with identical ROM SHA.
            self.assertEqual(build_dev_g5.run_profile(out, "debug").read_bytes(),
                             first_bytes)
            media = out / "media"
            mounted = media / "mounted"
            rom_name = build_dev_g5.G5_ROM_NAME

            def rebuild_refused():
                with self.assertRaisesRegex(ValueError, "refusing to replace unknown content"):
                    build_dev_g5.run_profile(out, "debug")
                # Fail-closed: the G5 ROM is untouched by the refused rebuild.
                self.assertEqual((out / rom_name).read_bytes(), first_bytes)

            # (a) mounted itself is a symlink to an external identical copy.
            external = folder / "external"
            external.mkdir()
            shutil.copy2(media / CUE_NAME, external / CUE_NAME)
            shutil.copy2(media / BIN_NAME, external / BIN_NAME)
            (external / "do-not-touch.txt").write_text("external")
            ext_snapshot = {p.name: p.read_bytes() for p in sorted(external.iterdir())}
            shutil.rmtree(mounted)
            mounted.symlink_to(external, target_is_directory=True)
            rebuild_refused()
            # The symlink is left in place and the link target is unchanged.
            self.assertTrue(mounted.is_symlink())
            self.assertEqual({p.name: p.read_bytes() for p in sorted(external.iterdir())},
                             ext_snapshot)
            # Restoring the genuine snapshot rebuilds to identical bytes.
            mounted.unlink()
            self.assertEqual(build_dev_g5.run_profile(out, "debug").read_bytes(),
                             first_bytes)

            # (b) the CUE entry is a symlink (identical content).
            real_cue = mounted / CUE_NAME
            cue_bytes = real_cue.read_bytes()
            cue_copy = folder / "cue-copy"
            cue_copy.write_bytes(cue_bytes)
            real_cue.unlink()
            real_cue.symlink_to(cue_copy)
            rebuild_refused()
            self.assertTrue(real_cue.is_symlink())
            self.assertEqual(cue_copy.read_bytes(), cue_bytes)
            real_cue.unlink()
            real_cue.write_bytes(cue_bytes)
            self.assertEqual(build_dev_g5.run_profile(out, "debug").read_bytes(),
                             first_bytes)

            # (c) the BIN entry is a symlink (identical content).
            real_bin = mounted / BIN_NAME
            bin_bytes = real_bin.read_bytes()
            bin_copy = folder / "bin-copy"
            bin_copy.write_bytes(bin_bytes)
            real_bin.unlink()
            real_bin.symlink_to(bin_copy)
            rebuild_refused()
            self.assertTrue(real_bin.is_symlink())
            self.assertEqual(bin_copy.read_bytes(), bin_bytes)
            real_bin.unlink()
            real_bin.write_bytes(bin_bytes)
            self.assertEqual(build_dev_g5.run_profile(out, "debug").read_bytes(),
                             first_bytes)

            # (d) corrupt content is refused and never repaired or deleted.
            raw = bytearray(real_bin.read_bytes())
            raw[100] ^= 0xFF
            real_bin.write_bytes(bytes(raw))
            rebuild_refused()
            self.assertEqual(real_bin.read_bytes(), bytes(raw))

    @unittest.skipUnless(hasattr(os, "symlink"), "OS symlink not supported")
    def test_symlinked_output_refused_before_generation(self):
        # R4: a symlinked output directory is refused before any write, in
        # both entry points. RED on code that only guards generated leaves.
        from tools.make_cd_image import BIN_NAME
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            external = folder / "external"
            external.mkdir()
            sentinel = external / BIN_NAME
            sentinel.write_bytes(b"SENTINEL" * 512)
            ext_before = {p.name: p.read_bytes() for p in sorted(external.iterdir())}
            link = folder / "linked-out"
            link.symlink_to(external, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "is a symlink"):
                build_dev_g5.run_profile(link, "debug")
            with self.assertRaisesRegex(ValueError, "is a symlink"):
                build_dev_g5.build_g5_dev_rom(self.normal_path, link, "debug",
                                              self.cue, self.code, self.syms)
            self.assertTrue(link.is_symlink())
            self.assertEqual({p.name: p.read_bytes() for p in sorted(external.iterdir())},
                             ext_before)
            # A genuine directory still builds the identical ROM.
            out = folder / "bios-dev-g5"
            self.assertEqual(build_dev_g5.run_profile(out, "debug").read_bytes(),
                             self.g5)

    def test_rom_name_traversal_refused(self):
        # R5: rom_name is constrained to a safe single .pce filename.
        # Directory traversal, absolute/UNC/drive paths, dot names, empty
        # names, NUL bytes, and collisions with generated leaves are all
        # refused before mkdir/build/writes. RED on unvalidated rom_name.
        bad_names = ["../outside.pce", "/tmp/outside.pce", "C:\\outside.pce",
                     "..\\outside.pce", "manifest.json", "trace-labels.txt",
                     ".", "..", "", "bad\x00.pce", "sub/dir.pce"]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            sentinel = folder / "sentinel.txt"
            sentinel.write_bytes(b"sentinel")
            for name in bad_names:
                out = folder / "bios-dev-g5"
                with self.assertRaises(ValueError, msg=f"rom_name {name!r} must be refused"):
                    build_dev_g5.build_g5_dev_rom(self.normal_path, out, "debug",
                                                  self.cue, self.code, self.syms,
                                                  rom_name=name)
            self.assertEqual(sentinel.read_bytes(), b"sentinel")
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["sentinel.txt"])
            # Valid names still build the identical ROM.
            good = folder / "good"
            path = build_dev_g5.build_g5_dev_rom(self.normal_path, good, "debug",
                                                  self.cue, self.code, self.syms,
                                                  rom_name="valid.pce")
            self.assertEqual(path.name, "valid.pce")
            self.assertEqual(path.read_bytes(), self.g5)

    @unittest.skipUnless(hasattr(os, "symlink"), "OS symlink not supported")
    def test_media_symlink_refused_before_writes(self):
        # R2: a symlinked media directory is refused before build_image
        # writes through it. RED against the old code, which builds first.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            out = folder / "bios-dev-g5"
            out.mkdir()
            ext_media = folder / "ext-media"
            ext_media.mkdir()
            (ext_media / "do-not-touch.txt").write_text("external")
            (out / "media").symlink_to(ext_media, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "plain directory"):
                build_dev_g5.run_profile(out, "debug")
            self.assertEqual(sorted(p.name for p in ext_media.iterdir()),
                             ["do-not-touch.txt"])
            self.assertEqual((ext_media / "do-not-touch.txt").read_text(), "external")

    def test_run_profile_refuses_normal_dev_dir_before_writes(self):
        # R3: an output equal to the normal DEV ROM directory is refused
        # before mkdir/build/build_image cause any side effect. RED against
        # the old run_profile(), which wrote first and refused later.
        import os
        from unittest.mock import patch
        normal = (build_rom.ROOT / "build" / "debug" / "bios-dev").resolve()

        def snapshot(directory):
            if not directory.is_dir():
                return None
            return (sorted(p.name for p in directory.iterdir()),
                    {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()})

        before = snapshot(normal)
        variants = [
            normal,
            normal / "." / ".." / "bios-dev",
            Path(os.path.join(str(normal), ".", "..", "bios-dev")),
        ]
        for variant in variants:
            with patch.object(build_dev_g5, "build") as mock_build, \
                    patch.object(build_dev_g5, "build_image") as mock_image:
                with self.assertRaisesRegex(ValueError,
                                             "must not be the normal DEV ROM directory"):
                    build_dev_g5.run_profile(variant, "debug")
            # Refused before build()/build_image() were ever reached.
            mock_build.assert_not_called()
            mock_image.assert_not_called()
        if before is None:
            self.assertFalse(normal.exists(),
                             "refused run must not create the normal DEV directory")
        else:
            # Existing entries byte-identical, no new files/dirs added.
            self.assertEqual(snapshot(normal), before)

    @unittest.skipUnless(hasattr(os, "symlink"), "OS symlink not supported")
    def test_run_profile_refuses_symlinked_normal_dev_dir(self):
        # R3/R6: a symlink pointing at the normal DEV ROM directory is the
        # same conflict after resolution, and is refused before any writes.
        # Fully contained in tmp (ROOT is pointed at an isolated fake
        # tree): the real build tree is never touched. A pre-existing
        # marker must survive the refused run byte-identical (never
        # overwritten or deleted, even on test failure since nothing in the
        # guarded directory is ever written).
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fake_root = folder / "root"
            normal = fake_root / "build" / "debug" / "bios-dev"
            normal.mkdir(parents=True)
            marker = normal / ".r3-probe"
            marker.write_bytes(b"pre-existing")
            before = (sorted(p.name for p in normal.iterdir()),
                      {p.name: p.read_bytes() for p in normal.iterdir() if p.is_file()})
            link = folder / "dev-link"
            link.symlink_to(normal, target_is_directory=True)
            with patch.object(build_dev_g5, "ROOT", fake_root), \
                    patch.object(build_dev_g5, "build") as mock_build, \
                    patch.object(build_dev_g5, "build_image") as mock_image:
                with self.assertRaisesRegex(ValueError,
                                             "must not be the normal DEV ROM directory"):
                    build_dev_g5.run_profile(link, "debug")
            mock_build.assert_not_called()
            mock_image.assert_not_called()
            self.assertEqual(marker.read_bytes(), b"pre-existing")
            self.assertEqual((sorted(p.name for p in normal.iterdir()),
                              {p.name: p.read_bytes() for p in normal.iterdir()
                               if p.is_file()}), before)

    @unittest.skipUnless(hasattr(os, "symlink"), "OS symlink not supported")
    def test_media_leaf_symlink_refused_before_generation(self):
        # CodeRabbit Major (r4584335925): a pre-planted symlink at a
        # generated media leaf must be refused before build_image writes
        # through it into an external file. RED on code that only checks
        # the media directory itself.
        from tools.make_cd_image import BIN_NAME
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            out = folder / "bios-dev-g5"
            media = out / "media"
            media.mkdir(parents=True)
            sentinel = folder / "sentinel.bin"
            sentinel.write_bytes(b"SENTINEL" * 256)
            (media / BIN_NAME).symlink_to(sentinel)
            with self.assertRaisesRegex(ValueError, "is a symlink"):
                build_dev_g5.run_profile(out, "debug")
            self.assertTrue((media / BIN_NAME).is_symlink())
            self.assertEqual(sentinel.read_bytes(), b"SENTINEL" * 256)

    @unittest.skipUnless(hasattr(os, "symlink"), "OS symlink not supported")
    def test_payload_leaf_symlink_refused_before_generation(self):
        # Same class: a symlinked assembler output inside payload-build
        # must be refused before ca65/ld65 write through it.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            out = folder / "bios-dev-g5"
            pay = out / "payload-build"
            pay.mkdir(parents=True)
            sentinel = folder / "sentinel.o"
            sentinel.write_bytes(b"SENTINEL" * 128)
            (pay / "cd_load_exec_payload.o").symlink_to(sentinel)
            with self.assertRaisesRegex(ValueError, "is a symlink"):
                build_dev_g5.run_profile(out, "debug")
            self.assertTrue((pay / "cd_load_exec_payload.o").is_symlink())
            self.assertEqual(sentinel.read_bytes(), b"SENTINEL" * 128)

    @unittest.skipUnless(hasattr(os, "symlink"), "OS symlink not supported")
    def test_final_manifest_symlink_refused_before_writes(self):
        # The G5 manifest / trace / ROM targets are recreated on every
        # build; a pre-planted symlink there must be refused before any of
        # them is written.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            out = folder / "bios-dev-g5"
            out.mkdir()
            sentinel = folder / "sentinel.json"
            sentinel.write_bytes(b'{"sentinel": true}')
            (out / "manifest.json").symlink_to(sentinel)
            with self.assertRaisesRegex(ValueError, "is a symlink"):
                build_dev_g5.run_profile(out, "debug")
            self.assertTrue((out / "manifest.json").is_symlink())
            self.assertEqual(sentinel.read_bytes(), b'{"sentinel": true}')
            self.assertFalse((out / build_dev_g5.G5_ROM_NAME).exists())

    def test_rejects_tampered_base(self):
        tampered = self.folder / "tampered-base"
        tampered.mkdir(exist_ok=True)
        bad = tampered / self.normal_path.name
        raw = bytearray(self.normal)
        raw[0x009] ^= 0xFF
        bad.write_bytes(bytes(raw))
        (tampered / "manifest.json").write_text(
            (self.base_dir / "manifest.json").read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            build_dev_g5.build_g5_dev_rom(bad, self.folder / "bad2",
                                          "debug", self.cue, self.code, self.syms)

    def test_build_rom_profile_dev_is_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dev"
            with patch("sys.argv", ["build_rom.py", "--mode", "debug", "--output", str(out)]):
                self.assertEqual(build_rom.main(), 0)
            rom = out / "dev-only-not-compatible-syscard3.pce"
            self.assertEqual(rom.read_bytes(), self.normal)

    def test_build_rom_profile_g5_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bios-dev-g5"
            argv = ["build_rom.py", "--mode", "debug", "--profile", "g5-experimental",
                    "--output", str(out)]
            with patch("sys.argv", argv):
                self.assertEqual(build_rom.main(), 0)
            rom = out / build_dev_g5.G5_ROM_NAME
            data = rom.read_bytes()
            self.assertEqual(len(data), build_rom.IMAGE_BYTES)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["g5_profile"]["profile"], "g5-experimental")
            # Same selection (INDEX01=0/track=1) -> same ROM bytes as the fixture build.
            self.assertEqual(data, self.g5)

    def test_build_rom_profile_g5_needs_cue_or_generates_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bios-dev-g5"
            argv = ["build_rom.py", "--mode", "debug", "--profile", "g5-experimental",
                    "--output", str(out), "--cue", str(self.folder / "nope.cue")]
            with patch("sys.argv", argv):
                self.assertNotEqual(build_rom.main(), 0)

    def test_run_profile_with_prepared_cue(self):
        # A caller-prepared CUE embedding the default payload builds the same ROM.
        from tools import make_cd_image
        from tools.build_cdload_exec import USER_OFFSET, encode_sector
        from tools.build_experimental_bios_boot import build_experimental_payload
        from tools.experimental_track_selection import snapshot_media
        from tools.make_cd_image import BIN_NAME, CUE_NAME, RAW_BYTES, build_image
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            media = folder / "media"
            build_image(media)
            code, _ = build_experimental_payload(folder / "pay", "debug")
            raw = bytearray((media / BIN_NAME).read_bytes())
            raw[0 * RAW_BYTES + USER_OFFSET:0 * RAW_BYTES + USER_OFFSET + 2048] = \
                encode_sector(0, code)
            (media / BIN_NAME).write_bytes(bytes(raw))
            cue = snapshot_media(media / CUE_NAME, folder / "mounted")
            out = folder / "bios-dev-g5-cue"
            path = build_dev_g5.run_profile(out, "debug", cue)
            self.assertEqual(path.read_bytes(), self.g5)


if __name__ == "__main__":
    unittest.main()
