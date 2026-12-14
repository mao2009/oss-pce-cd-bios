"""Issue #1224: executed-core provenance for real-core evidence.

Host-only: synthetic manifest documents and tiny synthetic core files in a temporary directory.
No Geargrafx core, no BIOS build, no ROM/CD media, and no ./rom/ content is read here.

The tests pin the trust boundary of tools/core_provenance.py:
* the required revision is the pin from tools/dependencies.json, never a path or config;
* the executed revision comes from a build-time manifest bound to the executable's SHA-256;
* a runtime version string is a claim that can only contradict, never establish, identity;
* 1.8.10 is AUXILIARY and can never satisfy a formal (pinned-core) gate;
* legacy evidence without the additive field is UNKNOWN forever, never retroactively formal.
"""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import core_provenance as cp  # noqa: E402

PIN = json.loads((ROOT / "tools" / "dependencies.json").read_text())["geargrafx"]
PIN_REVISION = PIN["revision"]
PIN_ARCHIVE = PIN["sha256"]
AUX_REVISION = "76f526f66741ca0c3b4eb7d3ce23afd4d8f92158"
AUX_LABEL = "1.8.10"
OTHER_ARCHIVE = "c" * 64
CORE_BYTES = b"synthetic geargrafx core fixture\n"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def manifest(revision=PIN_REVISION, archive=PIN_ARCHIVE, core_sha=None, **extra):
    doc = {"schema": cp.SCHEMA, "component": "geargrafx", "revision": revision,
           "source_archive_sha256": archive,
           "artifacts": {"platforms/libretro/geargrafx_libretro.so": core_sha or sha256(CORE_BYTES)}}
    doc.update(extra)
    return doc


class CoreProvenanceTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name)
        self.core = self.dir / "geargrafx_libretro.so"
        self.core.write_bytes(CORE_BYTES)

    def tearDown(self):
        self._dir.cleanup()

    def identify(self, doc=None, **kwargs):
        return cp.identify_core(core_path=self.core, manifest=doc, **kwargs)

    # --- correct identification ------------------------------------------------

    def test_required_revision_is_the_dependency_pin(self):
        self.assertEqual(cp.required_revision(), PIN_REVISION)
        self.assertEqual(cp.required_source_sha256(), PIN_ARCHIVE)
        self.assertNotEqual(cp.required_revision(), AUX_REVISION)

    def test_pinned_manifest_identifies_formal(self):
        prov = self.identify(manifest(), runtime_version=PIN_REVISION)
        self.assertEqual(prov.status, cp.IDENTIFIED)
        self.assertEqual(prov.validation_scope, cp.FORMAL)
        self.assertEqual(prov.required_revision, PIN_REVISION)
        self.assertEqual(prov.executed_revision, PIN_REVISION)
        self.assertEqual(prov.executed_core_sha256, sha256(CORE_BYTES))
        self.assertEqual(prov.source_archive_sha256, PIN_ARCHIVE)
        self.assertTrue(cp.satisfies_formal_gate(prov))
        cp.require_formal(prov)  # must not raise

    def test_1810_manifest_identifies_auxiliary(self):
        prov = self.identify(manifest(AUX_REVISION, OTHER_ARCHIVE), runtime_version=AUX_LABEL)
        self.assertEqual(prov.status, cp.IDENTIFIED)
        self.assertEqual(prov.validation_scope, cp.AUXILIARY)
        self.assertEqual(prov.executed_revision, AUX_REVISION)
        self.assertEqual(prov.auxiliary_label, AUX_LABEL)
        self.assertFalse(cp.satisfies_formal_gate(prov))

    def test_path_name_never_decides_the_revision(self):
        # A core under a directory named after the pin is still 1.8.10 if the manifest says so.
        pinned_dir = self.dir / f"geargrafx-{PIN_REVISION}" / "platforms/libretro"
        pinned_dir.mkdir(parents=True)
        core = pinned_dir / "geargrafx_libretro.so"
        core.write_bytes(CORE_BYTES)
        prov = cp.identify_core(core_path=core, manifest=manifest(AUX_REVISION, OTHER_ARCHIVE))
        self.assertEqual(prov.validation_scope, cp.AUXILIARY)
        self.assertFalse(cp.satisfies_formal_gate(prov))

    # --- never conflated -------------------------------------------------------

    def test_pin_and_auxiliary_are_never_conflated(self):
        # Auxiliary revision claiming the pinned source archive is refused, not promoted.
        aux_with_pin_archive = self.identify(manifest(AUX_REVISION, PIN_ARCHIVE))
        self.assertEqual(aux_with_pin_archive.status, cp.REFUSED)
        self.assertEqual(aux_with_pin_archive.validation_scope, cp.UNKNOWN)
        self.assertFalse(cp.satisfies_formal_gate(aux_with_pin_archive))
        # Pin revision claiming another source archive is refused, never formal.
        pin_with_other_archive = self.identify(manifest(PIN_REVISION, OTHER_ARCHIVE))
        self.assertEqual(pin_with_other_archive.status, cp.REFUSED)
        self.assertFalse(cp.satisfies_formal_gate(pin_with_other_archive))

    def test_unknown_revision_is_refused(self):
        prov = self.identify(manifest("d" * 40, OTHER_ARCHIVE))
        self.assertEqual(prov.status, cp.REFUSED)
        self.assertEqual(prov.validation_scope, cp.UNKNOWN)
        self.assertFalse(cp.satisfies_formal_gate(prov))

    # --- mismatch detection ----------------------------------------------------

    def test_runtime_revision_mismatch_is_detected(self):
        prov = self.identify(manifest(PIN_REVISION, PIN_ARCHIVE), runtime_version=AUX_LABEL)
        self.assertEqual(prov.status, cp.REFUSED)
        self.assertFalse(cp.satisfies_formal_gate(prov))
        self.assertTrue(any("runtime" in reason for reason in prov.reasons))

    def test_binary_hash_mismatch_is_detected(self):
        doc = manifest(core_sha="e" * 64)  # manifest names a different executable
        prov = self.identify(doc)
        self.assertEqual(prov.status, cp.REFUSED)
        self.assertIsNone(prov.executed_revision)
        self.assertFalse(cp.satisfies_formal_gate(prov))
        self.assertTrue(any("sha256" in reason for reason in prov.reasons))

    # --- fail closed -----------------------------------------------------------

    def test_missing_identification_fails_closed(self):
        no_manifest = self.identify(None)
        self.assertEqual((no_manifest.status, no_manifest.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertIsNone(no_manifest.executed_revision)
        self.assertFalse(cp.satisfies_formal_gate(no_manifest))
        with self.assertRaises(cp.FormalEvidenceRejected):
            cp.require_formal(no_manifest)

        missing_core = cp.identify_core(core_path=self.dir / "absent.so", manifest=manifest())
        self.assertEqual(missing_core.status, cp.REFUSED)
        self.assertFalse(cp.satisfies_formal_gate(missing_core))

        no_core = cp.identify_core(core_path=None, manifest=manifest())
        self.assertEqual(no_core.status, cp.REFUSED)
        self.assertFalse(cp.satisfies_formal_gate(no_core))

        malformed = manifest()
        del malformed["revision"]
        self.assertEqual(self.identify(malformed).status, cp.REFUSED)

        unreadable = cp.identify_core(core_path=self.core, manifest_path=self.dir / "absent.json")
        self.assertEqual(unreadable.status, cp.REFUSED)
        self.assertFalse(cp.satisfies_formal_gate(unreadable))

    def test_manifest_validation_is_strict(self):
        bad_docs = [
            manifest(revision=PIN_REVISION.upper()),
            manifest(archive="c" * 63),
            manifest(core_sha="not-a-sha"),
            manifest(extra_key="x"),
            manifest(artifacts={}),
            manifest(artifacts={"../escape.so": "a" * 64}),
            manifest(artifacts={"/absolute.so": "a" * 64}),
            manifest(schema="other-schema"),
            manifest(component="other"),
        ]
        for doc in bad_docs:
            with self.subTest(doc=doc):
                with self.assertRaises(cp.ManifestError):
                    cp.parse_manifest(doc)
        with self.assertRaises(cp.ManifestError):
            cp.parse_manifest("not a mapping")

    def test_duplicate_json_keys_are_refused(self):
        path = self.dir / "duplicate.json"
        path.write_text('{"schema": "%s", "schema": "%s"}' % (cp.SCHEMA, cp.SCHEMA))
        with self.assertRaises(cp.ManifestError):
            cp.load_manifest(path)

    def test_build_and_write_manifest_roundtrip(self):
        doc = cp.build_manifest(PIN_REVISION, PIN_ARCHIVE, {"platforms/libretro/geargrafx_libretro.so":
                                                           sha256(CORE_BYTES)},
                                source_integrity_sha256="d" * 64, build={"mode": "libretro"})
        path = self.dir / ".core-provenance.json"
        cp.write_manifest(path, doc)
        self.assertEqual(cp.load_manifest(path), doc)
        self.assertFalse((self.dir / ".core-provenance.json.tmp").exists())
        prov = cp.identify_core(core_path=self.core, manifest_path=path)
        self.assertEqual(prov.validation_scope, cp.FORMAL)
        with self.assertRaises(cp.ManifestError):
            cp.build_manifest(PIN_REVISION.upper(), PIN_ARCHIVE, {"a.so": "a" * 64})

    # --- evidence schema is additive and backward compatible -------------------

    def test_legacy_evidence_is_never_retroactively_formal(self):
        legacy = {"schema_version": 1, "geargrafx_revision": PIN_REVISION, "status": "PASS"}
        self.assertEqual(cp.evidence_scope(legacy), cp.UNKNOWN)
        self.assertFalse(cp.evidence_satisfies_formal_gate(legacy))
        self.assertIsNone(cp.evidence_auxiliary_label(legacy))

    def test_annotate_adds_fields_without_reinterpreting_legacy_ones(self):
        legacy = {"schema_version": 1, "geargrafx_revision": PIN_REVISION, "status": "PASS"}
        original = copy.deepcopy(legacy)
        auxiliary = self.identify(manifest(AUX_REVISION, OTHER_ARCHIVE))
        annotated = cp.annotate_evidence(legacy, auxiliary)
        self.assertEqual(legacy, original)  # input is not mutated
        for key, value in original.items():
            self.assertEqual(annotated[key], value)  # no legacy field is reinterpreted
        self.assertEqual(annotated[cp.FIELD]["validation_scope"], cp.AUXILIARY)
        self.assertEqual(cp.evidence_scope(annotated), cp.AUXILIARY)
        self.assertFalse(cp.evidence_satisfies_formal_gate(annotated))
        self.assertEqual(cp.evidence_auxiliary_label(annotated), AUX_LABEL)

        formal = cp.annotate_evidence(legacy, self.identify(manifest()))
        self.assertTrue(cp.evidence_satisfies_formal_gate(formal))

        with self.assertRaises(ValueError):
            cp.annotate_evidence(annotated, formal)  # never overwrite existing provenance

    def test_auxiliary_result_cannot_pass_a_formal_gate(self):
        auxiliary = self.identify(manifest(AUX_REVISION, OTHER_ARCHIVE))
        self.assertFalse(cp.satisfies_formal_gate(auxiliary))
        with self.assertRaises(cp.FormalEvidenceRejected):
            cp.require_formal(auxiliary)
        annotated = cp.annotate_evidence({"geargrafx_revision": PIN_REVISION}, auxiliary)
        self.assertFalse(cp.evidence_satisfies_formal_gate(annotated))

    def test_evidence_fields_are_hash_and_revision_only(self):
        prov = self.identify(manifest(), runtime_version=PIN_REVISION)
        fields = cp.evidence_fields(prov)
        self.assertEqual(fields["schema"], cp.SCHEMA)
        self.assertEqual(fields["required_revision"], PIN_REVISION)
        self.assertEqual(fields["executed_revision"], PIN_REVISION)
        self.assertEqual(fields["executed_core_sha256"], sha256(CORE_BYTES))
        self.assertEqual(fields["source_archive_sha256"], PIN_ARCHIVE)
        self.assertEqual(fields["validation_scope"], cp.FORMAL)
        self.assertNotIn("path", fields)


if __name__ == "__main__":
    unittest.main()
