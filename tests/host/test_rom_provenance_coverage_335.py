"""Issue #335: upload .pce origin/reproducibility coverage lock (host-only).

Synthetic checks only: no cc65, no builds, no ./rom/ access. This file locks
the #335 acceptance split so a new publication path cannot slip in silently:

- smoke fixture (ci.yml): automated origin record plus same-input
  reproducibility verification is wired fail-closed before the handoff.
- DEV + derived probe ROMs (api-source.yml): the DEV builder manifest is
  verifier-capable (``--reproduce dev``) but workflow wiring is still
  pending, and the derived probe builders record only ``pinned_cc65`` (no
  ``source_sha``, ``working_tree_dirty``, or ``cc65_revision``), so
  ``check_record`` rejects them and they stay on human review (see
  docs/provenance.md "PCE 出所と再現性の検査").
- GPL-derived-code screening stays a documented method+limits statement plus
  human review, never a passing scan.

A new upload .pce family, a broad pattern, a manifest-schema drift, or a
silent wiring change fails closed here and must update this test and the
docs together (Refs #335; this test alone never closes #335).
"""
import json
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import artifact_guard  # noqa: E402
import rom_provenance as rp  # noqa: E402
from environment import DEPENDENCIES  # noqa: E402

COMMIT = "a" * 40
OTHER = "b" * 40
ROM = bytes(range(256)) * 4

FULL_ORIGIN_BUILDERS = ("build.py", "build_rom.py")
# build_rom.py delegates normal DEV build/manifest to build_multibank_experimental.py
# (multibank normal-dev profile); the full origin record is written there.
FULL_ORIGIN_DELEGATES = {
    "build_rom.py": ("build_multibank_experimental.py",),
}
PROBE_BUILDERS = (
    "build_startup.py",
    "build_reset_entry.py",
    "build_cd_media_state.py",
    "build_cdread.py",
    "build_cdload_exec.py",
    "build_cdreset.py",
)
FULL_ORIGIN_KEYS = ('"source_sha"', '"working_tree_dirty"', '"cc65_revision"')

# Staged .pce publication patterns known today (mirrors
# artifact_guard.APPROVED_ROM_UPLOADS; any addition/removal fails closed).
EXPECTED_APPROVED_ROM_UPLOADS = frozenset({
    ("api-source.yml", ".intake/.artifact-stage/build/debug/bios-dev/*.pce"),
    ("api-source.yml", ".intake/.artifact-stage/build/debug/bios-dev/contract-probes/*.pce"),
    ("api-source.yml", ".intake/.artifact-stage/build/debug/startup-probe/*.pce"),
    ("api-source.yml", ".intake/.artifact-stage/build/debug/cdread-probe/*.pce"),
    ("api-source.yml", ".intake/.artifact-stage/build/debug/cdload-exec/*.pce"),
    ("api-source.yml", ".intake/.artifact-stage/build/debug/cdreset-probe/*.pce"),
    ("ci.yml", ".intake/.artifact-stage/build/debug/*.pce"),
    ("nightly.yml", ".intake/.artifact-stage/build/debug/*.pce"),
    ("nightly-bios.yml", ".intake/.artifact-stage/build/debug/bios-dev/*.pce"),
})

GPL_SECTION_HEADING = "GPL 由来コードの混入検査の方法と限界"
GPL_LIMIT_MARKERS = (
    "provenance_guard",
    "artifact_guard",
    "人のレビュー",
    "検出できない",
    "Issue #105",
    "署名されておらず",
)


def _builder_text(name):
    return (ROOT / "tools" / name).read_text(encoding="utf-8")


def _workflow_text(name):
    return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")


def _full_record(rom=ROM, **overrides):
    manifest = {
        "schema_version": 1,
        "status": "original-smoke-fixture-not-bios",
        "source_sha": COMMIT,
        "working_tree_dirty": False,
        "rom_bytes": len(rom),
        "rom_sha256": rp.sha256(rom),
        "cc65_revision": DEPENDENCIES["cc65"]["revision"],
        "release_eligible": False,
    }
    manifest.update(overrides)
    return manifest


def _probe_style_record(rom=ROM, **overrides):
    """What a derived probe builder records today: pinned toolchain only."""
    manifest = {
        "status": "development-startup-checkpoint-not-compatible-bios",
        "mode": "debug",
        "rom_sha256": rp.sha256(rom),
        "rom_bytes": len(rom),
        "original_api_rom_sha256": rp.sha256(rom),
        "pinned_cc65": DEPENDENCIES["cc65"]["revision"],
        "release_eligible": False,
    }
    manifest.update(overrides)
    return manifest


def _is_broad_upload_pattern(pattern):
    """True for a publication pattern that could sweep unintended files."""
    text = pattern.strip().strip("'\"")
    if text in ("*", "**", "/*", "/*.pce", "*.pce"):
        return True
    if "**" in text:
        return True
    segments = [seg for seg in text.split("/") if seg not in ("", ".")]
    return any("*" in seg for seg in segments[:-1])


def gpl_provenance_statement_present(text):
    """True only when the GPL method+limits statement names its tools and limits."""
    if GPL_SECTION_HEADING not in text:
        return False
    tail = text.split(GPL_SECTION_HEADING, 1)[1]
    return all(marker in tail for marker in GPL_LIMIT_MARKERS)


class OriginSchemaTests(unittest.TestCase):
    def test_smoke_and_dev_builders_record_full_origin(self):
        for name in FULL_ORIGIN_BUILDERS:
            with self.subTest(builder=name):
                text = _builder_text(name)
                for key in FULL_ORIGIN_KEYS:
                    if key in text:
                        continue
                    delegates = FULL_ORIGIN_DELEGATES.get(name, ())
                    self.assertTrue(
                        any(key in _builder_text(delegate) for delegate in delegates),
                        f"{name} missing {key} and no declared delegate records it")

    def test_probe_builders_record_only_pinned_toolchain(self):
        # If a probe builder later gains source_sha/cc65_revision, this
        # fails closed: update the coverage matrix and docs/provenance.md.
        for name in PROBE_BUILDERS:
            with self.subTest(builder=name):
                text = _builder_text(name)
                self.assertIn('"pinned_cc65"', text)
                for key in FULL_ORIGIN_KEYS:
                    self.assertNotIn(key, text)

    def test_verifier_accepts_full_origin_record(self):
        self.assertEqual([], rp.check_record(ROM, _full_record(), COMMIT))

    def test_verifier_rejects_probe_style_record_without_source(self):
        # The documented reason derived probes stay on human review.
        problems = rp.check_record(ROM, _probe_style_record(), COMMIT)
        self.assertTrue(problems)
        joined = "\n".join(problems)
        self.assertTrue("source_sha" in joined or "cc65_revision" in joined)

    def test_tampered_inputs_fail_against_matching_record(self):
        tampered = bytearray(ROM)
        tampered[17] ^= 0x01
        cases = {
            "tampered byte": (bytes(tampered), _full_record()),
            "forged digest": (ROM, _full_record(rom_sha256="0" * 64)),
            "size mismatch": (ROM + b"\xff", _full_record()),
            "wrong commit": (ROM, _full_record(source_sha=OTHER)),
            "dirty tree": (ROM, _full_record(working_tree_dirty=True)),
            "unpinned cc65": (ROM, _full_record(cc65_revision="0" * 40)),
            "release claim": (ROM, _full_record(release_eligible=True)),
        }
        for label, (rom, manifest) in cases.items():
            with self.subTest(label=label):
                self.assertTrue(rp.check_record(rom, manifest, COMMIT))
        # The untouched pair still passes, so the failures above are real.
        self.assertEqual([], rp.check_record(ROM, _full_record(), COMMIT))


class ReproducibilityWiringTests(unittest.TestCase):
    def test_verifier_supports_smoke_and_dev_reproduce(self):
        self.assertEqual(
            rp.BUILDERS["smoke"], ("build.py", "smoke-test-not-bios.pce"))
        self.assertEqual(
            rp.BUILDERS["dev"], ("build_rom.py", "dev-only-not-compatible-syscard3.pce"))

    def test_identical_inputs_reproduce_identical_digests(self):
        self.assertEqual([], rp.check_reproducible(ROM, bytes(ROM)))
        self.assertTrue(rp.check_reproducible(ROM, ROM[:-1] + b"\x00"))

    def test_smoke_reproduce_wired_before_ci_handoff(self):
        # Sharded CI (Issue #846): --reproduce lives in
        # ci_sharding.STATIC_MAKE_TARGETS["static:repro"] (single source of
        # truth, covered in detail by test_rom_provenance.WiringTests); this
        # locks the contract that the rebuild, the rebuild comparison, and
        # the handoff-pair check run before the intermediate handoff.
        import ci_sharding as shard

        self.assertIn("static:repro", shard.STATIC_UNITS)
        repro = shard.STATIC_MAKE_TARGETS["static:repro"]
        joined = " ".join(arg for cmd in repro for arg in cmd)
        self.assertIn("--reproduce", joined)
        self.assertLess(joined.index("--reproduce"), joined.index("build/rom-provenance/a/"))
        self.assertLess(joined.index("build/rom-provenance/a/"), joined.index("--rom"))
        text = _workflow_text("ci.yml")
        self.assertIn(
            "tools/rom_provenance.py --rom build/debug/smoke-test-not-bios.pce "
            "--manifest build/debug/manifest.json", text)
        self.assertLess(text.index("Aggregate shard evidence"), text.index("Hand off the test fixture"))

    def test_api_source_provenance_wiring_still_pending(self):
        # --reproduce dev is verifier-capable but not wired into
        # api-source.yml (docs/provenance.md "制限" records this). Wiring it
        # must flip this test and update the docs together, never silently.
        text = _workflow_text("api-source.yml")
        self.assertNotIn("rom_provenance", text)
        self.assertNotIn("--reproduce", text)


class UploadInventoryTests(unittest.TestCase):
    def test_staged_pce_upload_set_matches_expected(self):
        self.assertEqual(
            set(artifact_guard.APPROVED_ROM_UPLOADS), set(EXPECTED_APPROVED_ROM_UPLOADS))

    def test_every_pce_upload_pattern_is_approved_and_narrow(self):
        approved = {pattern for _, pattern in EXPECTED_APPROVED_ROM_UPLOADS}
        for workflow in ("ci.yml", "api-source.yml", "nightly.yml", "nightly-bios.yml"):
            with self.subTest(workflow=workflow):
                patterns = artifact_guard.upload_patterns(_workflow_text(workflow))
                for pattern in patterns:
                    self.assertFalse(
                        _is_broad_upload_pattern(pattern),
                        f"broad upload pattern {pattern!r} needs explicit #335 review")
                    if ".pce" in pattern:
                        self.assertIn(pattern, approved)

    def test_broad_pattern_classifier(self):
        for broad in ("*", "**", "*.pce", "/*", "build/*/*.pce", "a/**/b.pce"):
            with self.subTest(pattern=broad):
                self.assertTrue(_is_broad_upload_pattern(broad))
        for narrow in (
            "intermediate/",
            ".intake/.artifact-stage/build/debug/*.pce",
            ".intake/.artifact-stage/build/debug/bios-dev/contract-probes/*.pce",
            ".intake/.artifact-stage/verdict/cdread-verdict.json",
        ):
            with self.subTest(pattern=narrow):
                self.assertFalse(_is_broad_upload_pattern(narrow))


class GplDocsTests(unittest.TestCase):
    def test_provenance_docs_state_gpl_method_and_limits(self):
        text = (ROOT / "docs" / "provenance.md").read_text(encoding="utf-8")
        self.assertTrue(gpl_provenance_statement_present(text))

    def test_gpl_statement_detector_rejects_incomplete_text(self):
        self.assertFalse(gpl_provenance_statement_present("unrelated document"))
        heading_only = GPL_SECTION_HEADING + "\n\nnothing else documented\n"
        self.assertFalse(gpl_provenance_statement_present(heading_only))


if __name__ == "__main__":
    unittest.main()
