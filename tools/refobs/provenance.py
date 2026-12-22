"""Execution-environment and executed-input provenance (Issue #1230, Lane I).

This module binds one approved observation to the environment that ran it and
to the exact input bytes that were executed. It is bookkeeping and fail-closed
control code only: it performs no execution, makes no System Card ABI claim and
never reads ROM or media content to decide whether a target is registered. The
default project state is unchanged -- ``GENUINE_EXECUTION_DISABLED``, the JSR
gate stays ``BLOCKED`` and no API becomes release-eligible.

Three trust boundaries are covered:

- :class:`ProvenanceManifest` is a frozen, strictly validated record of the
  probe binary, the pinned core, the executor identity, the ROM, the execution
  environment and the run limits. :meth:`ProvenanceManifest.digest` is a
  domain-separated digest of exactly those fields, and
  :meth:`ProvenanceManifest.verify_binding` compares it with the *actual*
  permit, approval and binding values of one attempt.
- :func:`open_verified_input` hashes one descriptor, not a path, and copies the
  verified bytes into an anonymous ``memfd`` before yielding it. A rename or
  replacement of the path after the open can therefore not substitute the
  input that is consumed. :func:`check_target_registered` refuses an unknown
  target digest against an explicit caller-supplied registry before any
  launch.
- :func:`verify_launch` composes those three steps into one launch
  preparation: the manifest binding is checked first, then the explicit
  registry, then the verified memfd is sealed write/shrink/grow (and then
  seal-seal) before it is yielded. If the platform cannot seal it, the launch
  is refused rather than handed a writable descriptor. No process is started,
  so a refusal always precedes any launch.

Every failure is a fixed :class:`~refobs.contract.Refused` code. No path,
hash, register value or media content is ever put into a code.
"""
import errno
import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None

from .approval import ApprovalRecord
from .authority import ExecutionBinding
from .contract import Limits, Permit, Refused
from .permit import is_environment_id, is_sha256

PROVENANCE_SCHEMA = "refobs-provenance-manifest/v1"

# Fixed domain prefixes keep a manifest or limits digest from being valid in
# any other protocol that hashes a similar payload.
_MANIFEST_DOMAIN = b"pce-refobs/provenance-manifest/v1\x00"
_LIMITS_DOMAIN = b"pce-refobs/provenance-limits/v1\x00"

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")

# Verified inputs are small by construction (a probe binary or one BIOS image).
# The bound is checked from the descriptor before any byte is read, so a huge
# or growing source cannot exhaust memory.
MAX_VERIFIED_INPUT_BYTES = 16 * 1024 * 1024

# Linux memfd seals (asm-generic/fcntl.h). ``getattr`` keeps a platform without
# them a fixed refusal instead of an ImportError: ``_F_ADD_SEALS`` is None there
# and no writable descriptor is ever yielded.
_F_SEAL_SEAL = getattr(fcntl, "F_SEAL_SEAL", 0x0001)
_F_SEAL_SHRINK = getattr(fcntl, "F_SEAL_SHRINK", 0x0002)
_F_SEAL_GROW = getattr(fcntl, "F_SEAL_GROW", 0x0004)
_F_SEAL_WRITE = getattr(fcntl, "F_SEAL_WRITE", 0x0008)
_F_ADD_SEALS = getattr(fcntl, "F_ADD_SEALS", None)
_F_GET_SEALS = getattr(fcntl, "F_GET_SEALS", None)
_WRITE_SEALS = _F_SEAL_WRITE | _F_SEAL_SHRINK | _F_SEAL_GROW
# The full seal set a launch descriptor must carry: no write, no resize, and
# no further seal can be added or removed afterwards.
REQUIRED_MEMFD_SEALS = _WRITE_SEALS | _F_SEAL_SEAL


def _is_token(value):
    return isinstance(value, str) and _TOKEN.fullmatch(value) is not None


def _canonical_json(payload):
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def limits_digest(limits):
    """Domain-separated digest of one :class:`~refobs.contract.Limits`.

    ``max_seconds`` is normalized to float so ``Limits(max_seconds=30)`` and
    ``Limits(max_seconds=30.0)`` -- equal values -- cannot produce different
    digests. A non-finite value is refused: it has no canonical JSON form.
    """
    if type(limits) is not Limits:
        raise Refused("PROVENANCE_LIMITS_MISMATCH")
    try:
        encoded = _canonical_json({
            "max_calls": limits.max_calls,
            "max_instructions": limits.max_instructions,
            "max_seconds": float(limits.max_seconds),
        })
    except (OverflowError, TypeError, ValueError):
        raise Refused("PROVENANCE_LIMITS_MISMATCH") from None
    return hashlib.sha256(_LIMITS_DOMAIN + encoded).hexdigest()


@dataclass(frozen=True)
class ProvenanceManifest:
    """Frozen provenance of one approved observation attempt.

    The field set is fixed. Every field is a validated token or sha256 hex
    string, so there is no free-form metadata that could carry a path, media
    content or an unvalidated claim.
    """

    schema: str
    probe_binary_sha256: str
    pinned_core_sha256: str
    executor_id: str
    rom_sha256: str
    environment_id: str
    limits_digest: str

    def __post_init__(self):
        self._validate()

    def _validate(self):
        if self.schema != PROVENANCE_SCHEMA:
            raise Refused("PROVENANCE_MANIFEST_INVALID")
        if not is_sha256(self.probe_binary_sha256):
            raise Refused("PROVENANCE_MANIFEST_INVALID")
        if not is_sha256(self.pinned_core_sha256):
            raise Refused("PROVENANCE_MANIFEST_INVALID")
        if not _is_token(self.executor_id):
            raise Refused("PROVENANCE_MANIFEST_INVALID")
        if not is_sha256(self.rom_sha256):
            raise Refused("PROVENANCE_MANIFEST_INVALID")
        if not is_environment_id(self.environment_id):
            raise Refused("PROVENANCE_MANIFEST_INVALID")
        if not is_sha256(self.limits_digest):
            raise Refused("PROVENANCE_MANIFEST_INVALID")

    def canonical_payload(self):
        """Deterministic, typed payload of the fixed field set."""
        return {
            "schema": self.schema,
            "probe_binary_sha256": self.probe_binary_sha256,
            "pinned_core_sha256": self.pinned_core_sha256,
            "executor_id": self.executor_id,
            "rom_sha256": self.rom_sha256,
            "environment_id": self.environment_id,
            "limits_digest": self.limits_digest,
        }

    def digest(self):
        """Domain-separated sha256 over the sorted canonical payload."""
        return hashlib.sha256(
            _MANIFEST_DOMAIN + _canonical_json(self.canonical_payload())
        ).hexdigest()

    def verify_binding(self, *, permit, approval, binding,
                       probe_binary_sha256, pinned_core_sha256, executor_id):
        """Compare this manifest with the actual values of one attempt.

        ``permit`` is a :class:`~refobs.contract.Permit`, ``approval`` an
        :class:`~refobs.approval.ApprovalRecord`, ``binding`` an
        :class:`~refobs.authority.ExecutionBinding`, and the remaining
        arguments are the probe binary digest, the pinned core digest and the
        executor identity token actually used.

        Returns ``None`` when every value matches. Otherwise raises
        :class:`~refobs.contract.Refused` with the first violated fixed code,
        in this order: ``PROVENANCE_MANIFEST_INVALID`` (malformed argument),
        ``PROVENANCE_ROM_MISMATCH``, ``PROVENANCE_EXECUTOR_MISMATCH``,
        ``PROVENANCE_ENVIRONMENT_MISMATCH``, ``PROVENANCE_LIMITS_MISMATCH``,
        ``PROVENANCE_PROBE_MISMATCH``, ``PROVENANCE_CORE_MISMATCH``.
        """
        self._validate()
        if not (isinstance(permit, Permit)
                and isinstance(approval, ApprovalRecord)
                and isinstance(binding, ExecutionBinding)
                and is_sha256(probe_binary_sha256)
                and is_sha256(pinned_core_sha256)
                and _is_token(executor_id)):
            raise Refused("PROVENANCE_MANIFEST_INVALID")

        if (permit.rom_sha256 != self.rom_sha256
                or approval.rom_sha256 != self.rom_sha256
                or binding.rom_sha256 != self.rom_sha256):
            raise Refused("PROVENANCE_ROM_MISMATCH")

        if approval.executor_id != self.executor_id or executor_id != self.executor_id:
            raise Refused("PROVENANCE_EXECUTOR_MISMATCH")

        if (permit.environment_id != self.environment_id
                or approval.environment_id != self.environment_id
                or binding.environment_id != self.environment_id):
            raise Refused("PROVENANCE_ENVIRONMENT_MISMATCH")

        if (limits_digest(permit.limits) != self.limits_digest
                or limits_digest(approval.limits) != self.limits_digest):
            raise Refused("PROVENANCE_LIMITS_MISMATCH")

        if probe_binary_sha256 != self.probe_binary_sha256:
            raise Refused("PROVENANCE_PROBE_MISMATCH")

        if pinned_core_sha256 != self.pinned_core_sha256:
            raise Refused("PROVENANCE_CORE_MISMATCH")

        return None


def _seal_memfd(descriptor):
    """Seal a private memfd so it can only be read.

    ``F_SEAL_WRITE|F_SEAL_SHRINK|F_SEAL_GROW`` are added first and
    ``F_SEAL_SEAL`` last, so neither the descriptor's contents nor its size can
    change afterwards and no later seal can be removed. A platform without
    memfd seals, or a failed seal, is a fixed refusal: a writable descriptor is
    never handed to a launch path.
    """
    if _F_ADD_SEALS is None:
        raise Refused("PROVENANCE_SEAL_UNAVAILABLE")
    try:
        fcntl.fcntl(descriptor, _F_ADD_SEALS, _WRITE_SEALS)
        fcntl.fcntl(descriptor, _F_ADD_SEALS, _F_SEAL_SEAL)
        if _F_GET_SEALS is not None:
            present = fcntl.fcntl(descriptor, _F_GET_SEALS)
            if (present & REQUIRED_MEMFD_SEALS) != REQUIRED_MEMFD_SEALS:
                raise Refused("PROVENANCE_SEAL_UNAVAILABLE")
    except OSError:
        raise Refused("PROVENANCE_SEAL_UNAVAILABLE") from None


@contextmanager
def open_verified_input(path, expected_sha256):
    """Yield a private descriptor whose bytes are exactly the verified input.

    The source is opened ``O_RDONLY|O_NOFOLLOW|O_CLOEXEC`` and must be a
    regular file within :data:`MAX_VERIFIED_INPUT_BYTES`. The digest is
    computed over *that descriptor*, never a re-opened path, and only after it
    matches is the same byte string copied into an anonymous ``memfd``. The
    yielded descriptor is the memfd; a rename, replacement, symlink swap or
    in-place rewrite of ``path`` after the open cannot change what the caller
    reads. The descriptor is closed when the context exits.

    This is the unsealed primitive; :func:`verify_launch` is the launch
    boundary that seals the descriptor before handing it out.
    """
    if not is_sha256(expected_sha256):
        raise Refused("PROVENANCE_MANIFEST_INVALID")

    flags = os.O_RDONLY
    flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_CLOEXEC", 0)
    # O_NONBLOCK keeps a FIFO or device from blocking before fstat refuses it.
    flags |= getattr(os, "O_NONBLOCK", 0)
    try:
        source = os.open(os.fspath(path), flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise Refused("PROVENANCE_INPUT_NOT_REGULAR") from None
        raise Refused("PROVENANCE_INPUT_UNREADABLE") from None
    try:
        info = os.fstat(source)
        if not stat.S_ISREG(info.st_mode):
            raise Refused("PROVENANCE_INPUT_NOT_REGULAR")
        if info.st_size > MAX_VERIFIED_INPUT_BYTES:
            raise Refused("PROVENANCE_INPUT_TOO_LARGE")
        # One bounded read of the descriptor: the bytes hashed below are the
        # bytes copied to the memfd, never a second look at the path.
        data = os.pread(source, info.st_size, 0)
        if len(data) != info.st_size:
            raise Refused("PROVENANCE_INPUT_UNREADABLE")
    finally:
        os.close(source)

    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise Refused("PROVENANCE_INPUT_MISMATCH")

    if not hasattr(os, "memfd_create"):
        raise Refused("PROVENANCE_MEMFD_UNAVAILABLE")
    try:
        private = os.memfd_create(
            "refobs-verified-input",
            getattr(os, "MFD_CLOEXEC", 0) | getattr(os, "MFD_ALLOW_SEALING", 0))
    except OSError:
        raise Refused("PROVENANCE_MEMFD_UNAVAILABLE") from None
    try:
        written = 0
        while written < len(data):
            written += os.write(private, data[written:])
        os.lseek(private, 0, os.SEEK_SET)
    except OSError:
        os.close(private)
        raise Refused("PROVENANCE_MEMFD_UNAVAILABLE") from None
    except BaseException:
        os.close(private)
        raise
    try:
        yield private
    finally:
        os.close(private)


def check_target_registered(sha256, registry):
    """Refuse an unregistered execution target before any launch.

    ``registry`` is the caller's explicit, reviewed collection of allowed
    sha256 digests (a mapping's keys are used). There is no default registry
    and this function never opens a ROM or media path: it only compares the
    digest the caller already has against the digests the caller supplied.
    """
    if not is_sha256(sha256):
        raise Refused("PROVENANCE_MANIFEST_INVALID")
    if registry is None or isinstance(registry, (str, bytes)):
        raise Refused("PROVENANCE_REGISTRY_INVALID")
    if isinstance(registry, dict):
        entries = registry.keys()
    else:
        try:
            entries = tuple(registry)
        except TypeError:
            raise Refused("PROVENANCE_REGISTRY_INVALID") from None
    known = set()
    for entry in entries:
        if not is_sha256(entry):
            raise Refused("PROVENANCE_REGISTRY_INVALID")
        known.add(entry)
    if sha256 not in known:
        raise Refused("PROVENANCE_TARGET_UNREGISTERED")
    return None


@contextmanager
def verify_launch(manifest, path, *, permit, approval, binding,
                  probe_binary_sha256, pinned_core_sha256, executor_id,
                  registry):
    """Prepare one launch: bind, register, then yield a sealed input descriptor.

    This composes, in order:

    1. :meth:`ProvenanceManifest.verify_binding` -- the manifest must match the
       actual ``permit``, ``approval``, ``binding``, probe digest, pinned core
       digest and executor identity of this attempt.
    2. :func:`check_target_registered` -- the probe digest must appear in the
       caller's explicit, reviewed ``registry``; there is no default registry.
    3. :func:`open_verified_input` -- the path is hashed through one
       ``O_NOFOLLOW`` descriptor, and the verified memfd is sealed with
       :data:`REQUIRED_MEMFD_SEALS` before it is yielded. A platform without
       memfd seals is refused (``PROVENANCE_SEAL_UNAVAILABLE``) instead of
       handing out a writable descriptor.

    No process is started here, so every refusal above happens before a launch
    could occur. The yielded value is the sealed memfd descriptor; it is closed
    when the context exits.
    """
    if not isinstance(manifest, ProvenanceManifest):
        raise Refused("PROVENANCE_MANIFEST_INVALID")
    manifest.verify_binding(
        permit=permit,
        approval=approval,
        binding=binding,
        probe_binary_sha256=probe_binary_sha256,
        pinned_core_sha256=pinned_core_sha256,
        executor_id=executor_id,
    )
    check_target_registered(probe_binary_sha256, registry)
    with open_verified_input(path, probe_binary_sha256) as descriptor:
        _seal_memfd(descriptor)
        yield descriptor
