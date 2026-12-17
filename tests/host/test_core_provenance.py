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
from unittest import mock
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



PROBE_BYTES = b"generated probe fixture\n"
OBJECT_BYTES = b"linked debugger object fixture\n"
OBJECT_REL = "platforms/libretro/core.o"


class LinkedArtifactProvenanceTest(unittest.TestCase):
    """R2/R4: a generated probe is identified through its linked inputs, never the libretro .so."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name)
        self.tree = self.dir / "geargrafx-debugger"
        self.object = self.tree / OBJECT_REL
        self.object.parent.mkdir(parents=True)
        self.object.write_bytes(OBJECT_BYTES)
        self.probe = self.dir / "probe"
        self.probe.write_bytes(PROBE_BYTES)
        self.core = self.dir / "geargrafx_libretro.so"
        self.core.write_bytes(CORE_BYTES)
        self.manifest_path = self.tree / cp.MANIFEST_NAME

    def tearDown(self):
        self._dir.cleanup()

    def debugger_manifest(self, object_sha=None):
        return manifest(artifacts={OBJECT_REL: object_sha or sha256(OBJECT_BYTES)})

    def identify(self, doc=None, linked=True, **kwargs):
        return cp.identify_core(core_path=self.probe,
                                linked_artifacts={OBJECT_REL: self.object} if linked else None,
                                manifest=doc, environ={}, **kwargs)

    def test_manifest_bound_probe_is_formal(self):
        prov = self.identify(self.debugger_manifest())
        self.assertEqual((prov.status, prov.validation_scope), (cp.IDENTIFIED, cp.FORMAL))
        self.assertEqual(prov.artifact_role, "generated-probe")
        self.assertEqual(prov.executed_core_sha256, sha256(PROBE_BYTES))
        self.assertEqual(prov.linked_input_count, 1)
        self.assertIsNotNone(prov.linked_inputs_sha256)
        self.assertTrue(cp.satisfies_formal_gate(prov))

    def test_normal_core_manifest_cannot_identify_a_debugger_probe(self):
        # The regression from review 6332843884: a manifest for the normal libretro .so must
        # never make evidence FORMAL when execution is a probe linked from debugger objects.
        prov = self.identify(manifest())
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertIsNone(prov.executed_revision)
        self.assertFalse(cp.satisfies_formal_gate(prov))
        self.assertTrue(any("linked input" in reason for reason in prov.reasons))

    def test_substituted_object_is_refused(self):
        self.object.write_bytes(b"rebuilt object")
        prov = self.identify(self.debugger_manifest())
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertFalse(cp.satisfies_formal_gate(prov))

    def test_missing_manifest_is_refused(self):
        prov = self.identify(None)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertFalse(cp.satisfies_formal_gate(prov))

    def test_adjacent_manifest_is_resolved_for_the_normal_path(self):
        # R4: without GEARGRAFX_CORE_MANIFEST the manifest beside the linked inputs is used.
        cp.write_manifest(self.manifest_path, self.debugger_manifest())
        prov = self.identify(None)
        self.assertEqual((prov.status, prov.validation_scope), (cp.IDENTIFIED, cp.FORMAL))
        self.assertTrue(cp.satisfies_formal_gate(prov))

    def test_corrupt_adjacent_manifest_is_refused(self):
        self.manifest_path.write_text("{broken")
        prov = self.identify(None)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertFalse(cp.satisfies_formal_gate(prov))

    def test_path_alone_never_identifies(self):
        # A normal-core manifest placed beside the debugger tree is still refused by content.
        cp.write_manifest(self.manifest_path, manifest())
        prov = self.identify(None)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertFalse(cp.satisfies_formal_gate(prov))

    def test_ambiguous_adjacent_manifests_are_refused(self):
        cp.write_manifest(self.manifest_path, self.debugger_manifest())
        cp.write_manifest(self.tree / "platforms" / cp.MANIFEST_NAME, self.debugger_manifest())
        prov = self.identify(None)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertTrue(any("ambiguous" in reason for reason in prov.reasons))

    def test_env_manifest_cannot_override_the_linked_inputs(self):
        cp.write_manifest(self.manifest_path, self.debugger_manifest())
        prov = cp.identify_core(core_path=self.probe,
                                linked_artifacts={OBJECT_REL: self.object},
                                manifest_path=self.dir / "normal.json",
                                environ={})
        # An explicitly named but missing manifest is refused (no silent fallback).
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))

    def test_core_binary_path_still_identifies_by_hash(self):
        prov = cp.identify_core(core_path=self.core, manifest=manifest(), environ={})
        self.assertEqual(prov.artifact_role, "core-binary")
        self.assertEqual(prov.validation_scope, cp.FORMAL)

    def test_generated_probe_never_falls_back_to_core_binary_identity(self):
        # R5-03: even when a normal-core manifest registers the probe's own digest, and even
        # with an explicit manifest / env var / adjacent manifest, a probe without a valid
        # build record is REFUSED, never identified as a normal core binary.
        normal_with_probe = manifest(core_sha=sha256(PROBE_BYTES))
        explicit = cp.identify_core(core_path=self.probe, linked_artifacts=None,
                                    manifest=normal_with_probe, generated_probe=True, environ={})
        self.assertEqual((explicit.status, explicit.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertFalse(cp.satisfies_formal_gate(explicit))
        path = self.dir / "normal.json"
        cp.write_manifest(path, normal_with_probe)
        by_path = cp.identify_core(core_path=self.probe, linked_artifacts=None,
                                   manifest_path=path, generated_probe=True, environ={})
        self.assertEqual((by_path.status, by_path.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        by_env = cp.identify_core(core_path=self.probe, linked_artifacts=None, generated_probe=True,
                                 environ={cp.MANIFEST_ENV: str(path)})
        self.assertEqual((by_env.status, by_env.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        cp.write_manifest(self.manifest_path, normal_with_probe)
        by_adjacent = cp.identify_core(core_path=self.probe, linked_artifacts=None,
                                      generated_probe=True, environ={})
        self.assertEqual((by_adjacent.status, by_adjacent.validation_scope), (cp.REFUSED, cp.UNKNOWN))

    def test_probe_build_record_beside_the_probe_implies_generated_probe(self):
        # No explicit flag: the .build.json sidecar marks a probe, so a normal-core manifest
        # naming the probe digest still cannot identify it.
        Path(str(self.probe) + cp.PROBE_BUILD_SUFFIX).write_text("{broken")
        prov = cp.identify_core(core_path=self.probe, linked_artifacts=None,
                                manifest=manifest(core_sha=sha256(PROBE_BYTES)), environ={})
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertFalse(cp.satisfies_formal_gate(prov))

    def test_probe_digest_in_normal_manifest_is_not_enough_with_linked_inputs(self):
        prov = self.identify(manifest(core_sha=sha256(PROBE_BYTES)))
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertFalse(cp.satisfies_formal_gate(prov))

    def test_formal_gate_requires_the_evidence_own_success_status(self):
        # N3: provenance alone never makes failed or unexecuted evidence a formal success.
        core_provenance = cp.identify_core(core_path=self.core, manifest=manifest(), environ={})
        formal = cp.annotate_evidence({"geargrafx_revision": PIN_REVISION, "status": "PASS"},
                                      core_provenance)
        self.assertTrue(cp.evidence_satisfies_formal_gate(formal))
        for status in ("FAIL", "BLOCKED", "SKIP", "NOT_RUN", None, "", "pass", 1, ["PASS"]):
            with self.subTest(status=status):
                broken = copy.deepcopy(formal)
                broken["status"] = status
                self.assertFalse(cp.evidence_satisfies_formal_gate(broken))
        missing = copy.deepcopy(formal)
        del missing["status"]
        self.assertFalse(cp.evidence_satisfies_formal_gate(missing))
        # The provenance scope itself is unchanged; only the evidence-level gate is stricter.
        self.assertEqual(cp.evidence_scope(formal), cp.FORMAL)



# Issue #1237 re-pin: the only candidate (0a74ecf7) became the pin, so CANDIDATE_CORES is
# empty - a pin is never also named a candidate. These tests install a synthetic candidate
# entry so the CANDIDATE state machine stays covered; it is never a real core.
CANDIDATE_REVISION = "a" * 40
CANDIDATE_ARCHIVE = "b" * 64
CANDIDATE_ENV = {cp.SELECTION_ENV: CANDIDATE_REVISION}
CANDIDATE_TABLE = {CANDIDATE_REVISION: {"label": "synthetic-candidate",
                                       "source_archive_sha256": CANDIDATE_ARCHIVE}}


class CandidateSelectionTest(unittest.TestCase):
    """Issue #1237: an explicitly selected candidate core, never a weaker default check."""

    def setUp(self):
        self._candidate = mock.patch.dict(cp.CANDIDATE_CORES, CANDIDATE_TABLE)
        self._candidate.start()
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name)
        self.core = self.dir / "geargrafx_libretro.so"
        self.core.write_bytes(CORE_BYTES)

    def tearDown(self):
        self._candidate.stop()
        self._dir.cleanup()

    def identify(self, doc, environ):
        return cp.identify_core(core_path=self.core, manifest=doc, environ=environ)

    # --- default: the pin, exactly as before -----------------------------------

    def test_default_selection_is_the_pin(self):
        selection = cp.select_core({})
        self.assertEqual((selection.mode, selection.revision), (cp.PIN_MODE, PIN_REVISION))
        self.assertIsNone(selection.selector)
        self.assertEqual(cp.select_core({}).revision, PIN_REVISION)
        self.assertEqual(cp.require_reported_revision(PIN_REVISION, {}).mode, cp.PIN_MODE)

    def test_pin_is_accepted_in_default_mode(self):
        prov = self.identify(manifest(), {})
        self.assertEqual((prov.status, prov.validation_scope), (cp.IDENTIFIED, cp.FORMAL))
        self.assertEqual(prov.selected_revision, PIN_REVISION)
        self.assertTrue(cp.satisfies_formal_gate(prov))
        self.assertFalse(cp.satisfies_candidate_gate(prov))

    def test_candidate_is_rejected_in_default_mode(self):
        prov = self.identify(manifest(CANDIDATE_REVISION, CANDIDATE_ARCHIVE), {})
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertFalse(cp.satisfies_formal_gate(prov))
        self.assertFalse(cp.satisfies_candidate_gate(prov))
        with self.assertRaisesRegex(ValueError, "not the selected pin revision"):
            cp.require_reported_revision(CANDIDATE_REVISION, {})

    # --- candidate: opt-in and exact ------------------------------------------

    def test_candidate_is_accepted_only_in_candidate_mode(self):
        prov = self.identify(manifest(CANDIDATE_REVISION, CANDIDATE_ARCHIVE), CANDIDATE_ENV)
        self.assertEqual((prov.status, prov.validation_scope), (cp.IDENTIFIED, cp.CANDIDATE))
        self.assertEqual(prov.executed_revision, CANDIDATE_REVISION)
        self.assertEqual(prov.selected_revision, CANDIDATE_REVISION)
        self.assertEqual(prov.selection_mode, cp.CANDIDATE_MODE)
        self.assertEqual(prov.selection_selector, f"{cp.SELECTION_ENV}={CANDIDATE_REVISION}")
        self.assertTrue(cp.satisfies_candidate_gate(prov))
        self.assertFalse(cp.satisfies_formal_gate(prov))
        self.assertEqual(cp.require_reported_revision(CANDIDATE_REVISION, CANDIDATE_ENV).revision,
                         CANDIDATE_REVISION)

    def test_candidate_selection_records_the_sha_in_evidence(self):
        prov = self.identify(manifest(CANDIDATE_REVISION, CANDIDATE_ARCHIVE), CANDIDATE_ENV)
        fields = cp.evidence_fields(prov)
        self.assertEqual(fields["selected_revision"], CANDIDATE_REVISION)
        self.assertEqual(fields["selection_mode"], cp.CANDIDATE_MODE)
        self.assertEqual(fields["selection_selector"], f"{cp.SELECTION_ENV}={CANDIDATE_REVISION}")
        annotated = cp.annotate_evidence({"geargrafx_revision": PIN_REVISION}, prov)
        self.assertEqual(annotated["geargrafx_revision"], PIN_REVISION)  # never reinterpreted
        self.assertEqual(cp.evidence_scope(annotated), cp.CANDIDATE)
        self.assertFalse(cp.evidence_satisfies_formal_gate(annotated))

    def test_candidate_mode_rejects_the_pin(self):
        prov = self.identify(manifest(), CANDIDATE_ENV)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertTrue(any("pinned revision" in reason for reason in prov.reasons))
        with self.assertRaisesRegex(ValueError, "not the selected candidate revision"):
            cp.require_reported_revision(PIN_REVISION, CANDIDATE_ENV)

    def test_unknown_sha_is_rejected_in_candidate_mode(self):
        unknown = "e" * 40
        with self.assertRaises(cp.ManifestError):
            cp.select_core({cp.SELECTION_ENV: unknown})
        with self.assertRaises(ValueError):
            cp.require_reported_revision(unknown, CANDIDATE_ENV)
        prov = self.identify(manifest(unknown, OTHER_ARCHIVE), CANDIDATE_ENV)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))

    def test_unknown_selection_value_is_refused_not_ignored(self):
        # A bogus selector value is a failure, never a silent fallback to the default.
        prov = self.identify(manifest(), {cp.SELECTION_ENV: "not-a-revision"})
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertTrue(any("not a selectable core revision" in reason for reason in prov.reasons))

    def test_candidate_revision_with_the_pin_archive_is_refused(self):
        prov = self.identify(manifest(CANDIDATE_REVISION, PIN_ARCHIVE), CANDIDATE_ENV)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertTrue(any("conflated" in reason for reason in prov.reasons))

    def test_candidate_revision_with_an_unrecorded_archive_is_refused(self):
        prov = self.identify(manifest(CANDIDATE_REVISION, OTHER_ARCHIVE), CANDIDATE_ENV)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertTrue(any("recorded candidate archive" in reason for reason in prov.reasons))

    def test_auxiliary_is_not_accepted_when_a_candidate_is_selected(self):
        prov = self.identify(manifest(AUX_REVISION, OTHER_ARCHIVE), CANDIDATE_ENV)
        self.assertEqual((prov.status, prov.validation_scope), (cp.REFUSED, cp.UNKNOWN))
        self.assertTrue(any("selected candidate revision" in reason for reason in prov.reasons))

    def test_explicit_pin_selection_is_still_pin_mode(self):
        selection = cp.select_core({cp.SELECTION_ENV: PIN_REVISION})
        self.assertEqual((selection.mode, selection.revision), (cp.PIN_MODE, PIN_REVISION))
        self.assertEqual(selection.selector, f"{cp.SELECTION_ENV}={PIN_REVISION}")
        self.assertEqual(self.identify(manifest(), {cp.SELECTION_ENV: PIN_REVISION}).validation_scope,
                         cp.FORMAL)

    def test_selection_never_weakens_the_default_without_the_variable(self):
        # An empty value behaves like no selection: the pin remains required.
        self.assertEqual(cp.select_core({cp.SELECTION_ENV: "  "}).revision, PIN_REVISION)


if __name__ == "__main__":
    unittest.main()
