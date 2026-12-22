"""Host-only tests for execution provenance (Issue #1230, Lane I).

Synthetic only: no probe, core, BIOS, emulator or reference callee runs here,
and no test reads ``./rom`` or commercial media. The manifest and the input
checks are pure bookkeeping over temporary files and in-memory values; a
matching manifest is never ABI evidence.
"""
import hashlib
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import provenance, sanitize  # noqa: E402
from refobs.approval import ApprovalRecord  # noqa: E402
from refobs.authority import ExecutionBinding  # noqa: E402
from refobs.contract import Limits, Permit, Refused  # noqa: E402

SLOT = 2
ENTRY = 0xE006
ROM = "a" * 64
OTHER_ROM = "d" * 64
BRAM = "b" * 64
PROBE = "c" * 64
OTHER_PROBE = "e" * 64
CORE = "f" * 64
OTHER_CORE = "0" * 64
EXECUTOR = "native-probe:geargrafx"
OTHER_EXECUTOR = "host-model:synthetic"
ENVIRONMENT = "local-linux-x86_64"
OTHER_ENVIRONMENT = "other-environment"


def memfd_sealing_supported():
    """Whether this host can actually seal a memfd (sandboxes may block it)."""
    if fcntl is None or not hasattr(fcntl, "F_ADD_SEALS") or not hasattr(os, "memfd_create"):
        return False
    try:
        # The probe must be created sealable, exactly like the launch memfd:
        # F_ADD_SEALS on a memfd without MFD_ALLOW_SEALING fails with EPERM and
        # would make this host look seal-less.
        descriptor = os.memfd_create(
            "refobs-seal-probe", getattr(os, "MFD_ALLOW_SEALING", 0))
    except OSError:
        return False
    try:
        fcntl.fcntl(descriptor, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SEAL)
    except OSError:
        return False
    finally:
        os.close(descriptor)
    return True


SEALING_SUPPORTED = memfd_sealing_supported()


def manifest(**overrides):
    values = dict(
        schema=provenance.PROVENANCE_SCHEMA,
        probe_binary_sha256=PROBE,
        pinned_core_sha256=CORE,
        executor_id=EXECUTOR,
        rom_sha256=ROM,
        environment_id=ENVIRONMENT,
        limits_digest=provenance.limits_digest(Limits()),
    )
    values.update(overrides)
    return provenance.ProvenanceManifest(**values)


def permit_obj(**overrides):
    values = dict(
        permit_id="permit-test",
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        not_after=1e9,
        limits=Limits(),
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        save_data_protected=True,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return Permit(**values)


def approval_obj(**overrides):
    values = dict(
        approval_id="approval-1",
        key_id="test-owner-key",
        environment_id=ENVIRONMENT,
        environment_key_fingerprint="1" * 64,
        executor_id=EXECUTOR,
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        limits=Limits(),
        save_data_protected=True,
        issued_at=1000.0,
        not_after=1030.0,
        nonce="2" * 64,
    )
    values.update(overrides)
    return ApprovalRecord(**values)


def binding_obj(**overrides):
    values = dict(
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return ExecutionBinding(**values)


class ProvenanceManifestTests(unittest.TestCase):
    def assert_refused(self, code, callable_, *args, **kwargs):
        with self.assertRaises(Refused) as caught:
            callable_(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_valid_manifest_accepts_the_fixed_field_set(self):
        value = manifest()
        self.assertEqual(value.rom_sha256, ROM)
        self.assertEqual(value.executor_id, EXECUTOR)

    def test_every_field_is_strictly_validated(self):
        cases = (
            {"schema": "refobs-provenance-manifest/v2"},
            {"schema": ""},
            {"probe_binary_sha256": "not-a-digest"},
            {"pinned_core_sha256": "A" * 64},
            {"executor_id": "not a token"},
            {"executor_id": ""},
            {"rom_sha256": None},
            {"environment_id": "../escape"},
            {"limits_digest": "0" * 63},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.assert_refused(
                    "PROVENANCE_MANIFEST_INVALID", manifest, **overrides)

    def test_no_free_form_extra_field(self):
        with self.assertRaises(TypeError):
            provenance.ProvenanceManifest(
                schema=provenance.PROVENANCE_SCHEMA,
                probe_binary_sha256=PROBE,
                pinned_core_sha256=CORE,
                executor_id=EXECUTOR,
                rom_sha256=ROM,
                environment_id=ENVIRONMENT,
                limits_digest=provenance.limits_digest(Limits()),
                note="free-form",
            )

    def test_digest_is_deterministic_and_field_sensitive(self):
        base = manifest()
        self.assertEqual(base.digest(), manifest().digest())
        self.assertRegex(base.digest(), r"^[0-9a-f]{64}$")
        variants = (
            manifest(probe_binary_sha256=OTHER_PROBE),
            manifest(pinned_core_sha256=OTHER_CORE),
            manifest(executor_id=OTHER_EXECUTOR),
            manifest(rom_sha256=OTHER_ROM),
            manifest(environment_id=OTHER_ENVIRONMENT),
            manifest(limits_digest=provenance.limits_digest(Limits(max_calls=2))),
        )
        digests = {base.digest()} | {variant.digest() for variant in variants}
        self.assertEqual(len(digests), 1 + len(variants))

    def test_limits_digest_normalizes_equal_values(self):
        self.assertEqual(
            provenance.limits_digest(Limits(max_seconds=30)),
            provenance.limits_digest(Limits(max_seconds=30.0)),
        )
        self.assertNotEqual(
            provenance.limits_digest(Limits()),
            provenance.limits_digest(Limits(max_calls=2)),
        )
        self.assert_refused(
            "PROVENANCE_LIMITS_MISMATCH", provenance.limits_digest, "limits")


class VerifyBindingTests(unittest.TestCase):
    def setUp(self):
        self.manifest = manifest()
        self.permit = permit_obj()
        self.approval = approval_obj()
        self.binding = binding_obj()

    def verify(self, **overrides):
        values = dict(
            permit=self.permit,
            approval=self.approval,
            binding=self.binding,
            probe_binary_sha256=PROBE,
            pinned_core_sha256=CORE,
            executor_id=EXECUTOR,
        )
        values.update(overrides)
        return self.manifest.verify_binding(**values)

    def assert_refused(self, code, **overrides):
        with self.assertRaises(Refused) as caught:
            self.verify(**overrides)
        self.assertEqual(caught.exception.code, code)

    def test_matching_manifest_is_accepted(self):
        self.assertIsNone(self.verify())

    def test_rom_mismatch_refused_from_each_source(self):
        for source in ("permit", "approval", "binding"):
            with self.subTest(source=source):
                object_ = {"permit": permit_obj, "approval": approval_obj,
                           "binding": binding_obj}[source]
                self.assert_refused(
                    "PROVENANCE_ROM_MISMATCH",
                    **{source: object_(rom_sha256=OTHER_ROM)},
                )

    def test_executor_mismatch_refused(self):
        self.assert_refused("PROVENANCE_EXECUTOR_MISMATCH", executor_id=OTHER_EXECUTOR)
        self.assert_refused(
            "PROVENANCE_EXECUTOR_MISMATCH",
            approval=approval_obj(executor_id=OTHER_EXECUTOR),
        )

    def test_environment_mismatch_refused_from_each_source(self):
        for source in ("permit", "approval", "binding"):
            with self.subTest(source=source):
                object_ = {"permit": permit_obj, "approval": approval_obj,
                           "binding": binding_obj}[source]
                self.assert_refused(
                    "PROVENANCE_ENVIRONMENT_MISMATCH",
                    **{source: object_(environment_id=OTHER_ENVIRONMENT)},
                )

    def test_limits_mismatch_refused_from_each_source(self):
        widened = Limits(max_instructions=1_000_001)
        self.assert_refused(
            "PROVENANCE_LIMITS_MISMATCH", permit=permit_obj(limits=widened))
        self.assert_refused(
            "PROVENANCE_LIMITS_MISMATCH", approval=approval_obj(limits=widened))

    def test_probe_mismatch_refused(self):
        self.assert_refused("PROVENANCE_PROBE_MISMATCH", probe_binary_sha256=OTHER_PROBE)

    def test_core_mismatch_refused(self):
        self.assert_refused("PROVENANCE_CORE_MISMATCH", pinned_core_sha256=OTHER_CORE)

    def test_malformed_binding_values_refused(self):
        cases = (
            {"permit": object()},
            {"approval": object()},
            {"binding": object()},
            {"probe_binary_sha256": "not-a-digest"},
            {"pinned_core_sha256": None},
            {"executor_id": "not a token"},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.assert_refused("PROVENANCE_MANIFEST_INVALID", **overrides)


class OpenVerifiedInputTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.directory = Path(self._tmp.name)
        self.path = self.directory / "input.bin"
        self.data = b"synthetic verified input bytes"
        self.path.write_bytes(self.data)
        self.sha256 = hashlib.sha256(self.data).hexdigest()

    def assert_refused(self, code, path, expected_sha256):
        with self.assertRaises(Refused) as caught:
            with provenance.open_verified_input(path, expected_sha256):
                pass
        self.assertEqual(caught.exception.code, code)

    def test_verified_input_yields_the_bytes(self):
        with provenance.open_verified_input(self.path, self.sha256) as fd:
            self.assertEqual(os.pread(fd, len(self.data) + 1, 0), self.data)

    def test_memfd_is_created_sealable(self):
        # F_ADD_SEALS only works on a memfd created with MFD_ALLOW_SEALING, so
        # the flag is asserted even on hosts whose sandbox blocks the seal
        # itself (the seal path would otherwise silently never work).
        flags_seen = {}
        real = os.memfd_create

        def capture(*args, **kwargs):
            flags_seen["flags"] = args[1] if len(args) > 1 else kwargs.get("flags", 0)
            return real(*args, **kwargs)

        with mock.patch.object(provenance.os, "memfd_create", side_effect=capture):
            with provenance.open_verified_input(self.path, self.sha256) as fd:
                self.assertEqual(os.pread(fd, len(self.data) + 1, 0), self.data)
        self.assertTrue(
            flags_seen["flags"] & getattr(os, "MFD_ALLOW_SEALING", 0),
            "the launch memfd must be sealable",
        )

    def test_wrong_content_refused(self):
        self.assert_refused("PROVENANCE_INPUT_MISMATCH", self.path, "0" * 64)

    def test_missing_input_refused(self):
        self.assert_refused(
            "PROVENANCE_INPUT_UNREADABLE", self.directory / "absent.bin", self.sha256)

    def test_oversized_input_refused_before_reading(self):
        large = self.directory / "large.bin"
        with open(large, "wb") as handle:
            handle.truncate(provenance.MAX_VERIFIED_INPUT_BYTES + 1)
        self.assert_refused("PROVENANCE_INPUT_TOO_LARGE", large, self.sha256)

    def test_symlink_refused(self):
        link = self.directory / "link.bin"
        os.symlink(self.path, link)
        self.assert_refused("PROVENANCE_INPUT_NOT_REGULAR", link, self.sha256)

    def test_non_regular_file_refused(self):
        self.assert_refused(
            "PROVENANCE_INPUT_NOT_REGULAR", self.directory, self.sha256)

    def test_path_replacement_after_open_cannot_substitute_the_input(self):
        replacement = b"different bytes written over the path"
        with provenance.open_verified_input(self.path, self.sha256) as fd:
            other = self.directory / "other.bin"
            other.write_bytes(replacement)
            # Rename a different file over the verified path: the path now
            # names other content while the yielded descriptor is unchanged.
            os.replace(other, self.path)
            self.assertEqual(self.path.read_bytes(), replacement)
            self.assertEqual(os.pread(fd, len(replacement) + 1, 0), self.data)

    def test_invalid_expected_digest_refused(self):
        self.assert_refused("PROVENANCE_MANIFEST_INVALID", self.path, "not-a-digest")


class TargetRegistryTests(unittest.TestCase):
    TARGET = "a" * 64

    def test_registered_target_is_accepted(self):
        self.assertIsNone(
            provenance.check_target_registered(self.TARGET, frozenset({self.TARGET})))
        self.assertIsNone(
            provenance.check_target_registered(self.TARGET, {self.TARGET: "reviewed"}))
        self.assertIsNone(
            provenance.check_target_registered(self.TARGET, (self.TARGET, "b" * 64)))

    def test_unregistered_target_refused(self):
        with self.assertRaises(Refused) as caught:
            provenance.check_target_registered(self.TARGET, frozenset({"b" * 64}))
        self.assertEqual(caught.exception.code, "PROVENANCE_TARGET_UNREGISTERED")

    def test_missing_or_malformed_registry_refused(self):
        for registry in (None, "", b"", 42, frozenset({"not-a-digest"})):
            with self.subTest(registry=registry):
                with self.assertRaises(Refused) as caught:
                    provenance.check_target_registered(self.TARGET, registry)
                self.assertEqual(caught.exception.code, "PROVENANCE_REGISTRY_INVALID")

    def test_invalid_target_digest_refused(self):
        with self.assertRaises(Refused) as caught:
            provenance.check_target_registered("not-a-digest", frozenset())
        self.assertEqual(caught.exception.code, "PROVENANCE_MANIFEST_INVALID")


class VerifyLaunchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.directory = Path(self._tmp.name)
        self.path = self.directory / "probe.bin"
        self.data = b"synthetic launch input bytes"
        self.path.write_bytes(self.data)
        self.probe_sha256 = hashlib.sha256(self.data).hexdigest()
        self.manifest = manifest(probe_binary_sha256=self.probe_sha256)
        self.registry = {self.probe_sha256: "reviewed"}

    def launch(self, *, path=None, **overrides):
        values = dict(
            manifest=self.manifest,
            permit=permit_obj(),
            approval=approval_obj(),
            binding=binding_obj(),
            probe_binary_sha256=self.probe_sha256,
            pinned_core_sha256=CORE,
            executor_id=EXECUTOR,
            registry=self.registry,
        )
        values.update(overrides)
        return provenance.verify_launch(
            values.pop("manifest"),
            self.path if path is None else path,
            **values,
        )

    def assert_refused(self, code, *, path=None, **overrides):
        entered = False
        with self.assertRaises(Refused) as caught:
            with self.launch(path=path, **overrides):
                entered = True
        self.assertEqual(caught.exception.code, code)
        self.assertFalse(entered)

    @unittest.skipUnless(SEALING_SUPPORTED, "memfd sealing is unavailable")
    def test_registered_input_is_accepted(self):
        with self.launch() as descriptor:
            self.assertEqual(
                os.pread(descriptor, len(self.data) + 1, 0), self.data)

    def test_unregistered_target_is_refused_before_the_input_is_opened(self):
        # The input path does not exist: reaching the open would be
        # PROVENANCE_INPUT_UNREADABLE, so the registry refusal proves order.
        self.assert_refused(
            "PROVENANCE_TARGET_UNREGISTERED",
            registry=frozenset(),
            path=self.directory / "absent.bin",
        )

    def test_manifest_probe_mismatch_is_refused(self):
        self.assert_refused(
            "PROVENANCE_PROBE_MISMATCH", probe_binary_sha256=OTHER_PROBE)

    def test_input_digest_mismatch_is_refused(self):
        self.path.write_bytes(b"substituted launch bytes")
        self.assert_refused("PROVENANCE_INPUT_MISMATCH")

    @unittest.skipUnless(SEALING_SUPPORTED, "memfd sealing is unavailable")
    def test_path_swap_cannot_substitute_the_yielded_input(self):
        replacement = b"different bytes written over the path"
        with self.launch() as descriptor:
            other = self.directory / "other.bin"
            other.write_bytes(replacement)
            os.replace(other, self.path)
            self.assertEqual(self.path.read_bytes(), replacement)
            self.assertEqual(
                os.pread(descriptor, len(replacement) + 1, 0), self.data)

    def test_symlink_is_refused(self):
        link = self.directory / "link.bin"
        os.symlink(self.path, link)
        self.assert_refused("PROVENANCE_INPUT_NOT_REGULAR", path=link)

    @unittest.skipUnless(SEALING_SUPPORTED, "memfd sealing is unavailable")
    def test_write_through_the_yielded_descriptor_is_refused(self):
        with self.launch() as descriptor:
            with self.assertRaises(OSError):
                os.write(descriptor, b"x")
            with self.assertRaises(OSError):
                os.ftruncate(descriptor, 0)
            self.assertEqual(
                os.pread(descriptor, len(self.data) + 1, 0), self.data)

    @unittest.skipUnless(SEALING_SUPPORTED, "memfd sealing is unavailable")
    def test_yielded_descriptor_carries_the_required_seals(self):
        with self.launch() as descriptor:
            present = fcntl.fcntl(descriptor, fcntl.F_GET_SEALS)
            self.assertEqual(
                present & provenance.REQUIRED_MEMFD_SEALS,
                provenance.REQUIRED_MEMFD_SEALS,
            )

    def test_unavailable_sealing_fails_closed(self):
        with mock.patch.object(provenance, "_F_ADD_SEALS", None):
            self.assert_refused("PROVENANCE_SEAL_UNAVAILABLE")

    def test_seal_order_is_write_seals_then_seal_seal(self):
        calls = []

        class RecordingFcntl:
            def fcntl(self, descriptor, command, argument=None):
                calls.append((command, argument))
                if command == provenance._F_GET_SEALS:
                    return provenance.REQUIRED_MEMFD_SEALS
                return 0

        with mock.patch.object(provenance, "fcntl", RecordingFcntl()):
            provenance._seal_memfd(0)
        self.assertEqual(calls, [
            (provenance._F_ADD_SEALS, provenance._WRITE_SEALS),
            (provenance._F_ADD_SEALS, provenance._F_SEAL_SEAL),
            (provenance._F_GET_SEALS, None),
        ])

    @unittest.skipUnless(fcntl is not None, "fcntl is not available")
    def test_failed_sealing_fails_closed(self):
        with mock.patch.object(provenance, "_F_ADD_SEALS", -1):
            self.assert_refused("PROVENANCE_SEAL_UNAVAILABLE")

    def test_host_without_sealing_refuses_the_launch(self):
        # Simulate the host deterministically instead of skipping on a sealing
        # host: a host-conditional skip is an unlisted SKIP in CI evidence and
        # would prove nothing on the hosts that can seal.
        with mock.patch.object(provenance, "_F_ADD_SEALS", None):
            self.assert_refused("PROVENANCE_SEAL_UNAVAILABLE")


class SanitizeProvenanceCodesTests(unittest.TestCase):
    CODES = (
        "PROVENANCE_MANIFEST_INVALID",
        "PROVENANCE_LIMITS_MISMATCH",
        "PROVENANCE_ROM_MISMATCH",
        "PROVENANCE_EXECUTOR_MISMATCH",
        "PROVENANCE_ENVIRONMENT_MISMATCH",
        "PROVENANCE_PROBE_MISMATCH",
        "PROVENANCE_CORE_MISMATCH",
        "PROVENANCE_INPUT_NOT_REGULAR",
        "PROVENANCE_INPUT_UNREADABLE",
        "PROVENANCE_INPUT_TOO_LARGE",
        "PROVENANCE_INPUT_MISMATCH",
        "PROVENANCE_MEMFD_UNAVAILABLE",
        "PROVENANCE_SEAL_UNAVAILABLE",
        "PROVENANCE_REGISTRY_INVALID",
        "PROVENANCE_TARGET_UNREGISTERED",
    )

    def test_provenance_codes_are_kept(self):
        for code in self.CODES:
            with self.subTest(code=code):
                self.assertIn(code, sanitize.ABORT_CODES)
                self.assertEqual(sanitize.sanitize_code(code), code)

    def test_unknown_code_still_collapses_to_abort(self):
        for code in ("PROVENANCE_NOT_A_REAL_CODE", "arbitrary", ""):
            with self.subTest(code=code):
                self.assertEqual(sanitize.sanitize_code(code), "ABORT")


if __name__ == "__main__":
    unittest.main()
