"""Executed-core provenance for real-core evidence (Issue #1224).

Why this module exists
----------------------
Real-core evidence used to record only ``geargrafx_revision``: the *required* pin from
``tools/dependencies.json``. That field says what the repository asked for, not what
actually executed. An isolated TOOLS_DIR can point the pin-named directory at another
build (for example Geargrafx 1.8.10), so a pin field can be true while the executed core
is different. This module separates the two and refuses to guess.

Trust boundary
---------------
* ``required_revision`` / ``required_source_sha256``: the repository pin. Configuration,
  not executed identity.
* A build-time manifest (``SCHEMA`` document) is trusted metadata *only* in the sense that
  it is written by the build that produced the artifact. It is unsigned: a caller who can
  write the manifest can lie, exactly as with any local file. What it does provide is an
  artifact-to-source mapping (executable SHA-256 -> revision + source archive SHA-256) that
  can be checked against the bytes on disk.
* The libretro ``retro_get_system_info`` version string is a *runtime claim* compiled into
  the binary. It can contradict a manifest, but it can never establish identity on its own.
* A path or directory name is never used to decide the revision. A core stored under
  ``geargrafx-<pin>/`` is still auxiliary if its manifest says 1.8.10.

Scopes
------
``FORMAL``    manifest revision and source archive equal the pin; usable for a formal gate.
``AUXILIARY`` a known non-pin validation core (1.8.10 today); never satisfies a formal gate.
``UNKNOWN``   anything missing, contradictory, or unidentifiable. Fail closed.

Evidence compatibility
----------------------
``annotate_evidence`` only *adds* ``core_provenance``. It never edits or reinterprets
existing fields (``geargrafx_revision`` keeps its historical pin-only meaning). Evidence
written before this field existed is ``UNKNOWN`` forever: it is never retroactively
attributed to a core.
"""
import copy
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCIES_PATH = ROOT / "tools" / "dependencies.json"

SCHEMA = "pce-core-provenance-v1"
FIELD = "core_provenance"
LEGACY_PIN_FIELD = "geargrafx_revision"
MANIFEST_ENV = "GEARGRAFX_CORE_MANIFEST"

FORMAL = "FORMAL"
AUXILIARY = "AUXILIARY"
UNKNOWN = "UNKNOWN"
IDENTIFIED = "IDENTIFIED"
REFUSED = "REFUSED"

# Owner-approved auxiliary validation core (brief: keep the pin, use 1.8.10 as auxiliary).
# Only the revision is pinned here; this repository does not pin 1.8.10's source archive,
# so a 1.8.10 manifest can never be formal regardless of what it declares.
AUXILIARY_CORES = {"76f526f66741ca0c3b4eb7d3ce23afd4d8f92158": "1.8.10"}

HEX40 = re.compile(r"[0-9a-f]{40}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_REQUIRED_KEYS = frozenset({"schema", "component", "revision", "source_archive_sha256", "artifacts"})
_OPTIONAL_KEYS = frozenset({"source_integrity_sha256", "build"})
_CHUNK = 1 << 20


class ManifestError(ValueError):
    """A build-time manifest is malformed or self-contradictory. Fail closed."""


class FormalEvidenceRejected(ValueError):
    """The provenance cannot be used for a formal (pinned-core) gate."""


@dataclass(frozen=True)
class CoreProvenance:
    required_revision: str
    validation_scope: str
    status: str
    reasons: tuple = ()
    executed_revision: str | None = None
    executed_core_sha256: str | None = None
    source_archive_sha256: str | None = None
    manifest_sha256: str | None = None
    auxiliary_label: str | None = None
    runtime_version_claim: str | None = None

    def evidence_fields(self):
        """Additive, hash/revision-only fields for an evidence document (no paths, no media)."""
        return {"schema": SCHEMA, "required_revision": self.required_revision,
                "executed_revision": self.executed_revision,
                "executed_core_sha256": self.executed_core_sha256,
                "source_archive_sha256": self.source_archive_sha256,
                "validation_scope": self.validation_scope, "status": self.status,
                "auxiliary_label": self.auxiliary_label, "manifest_sha256": self.manifest_sha256,
                "runtime_version_claim": self.runtime_version_claim,
                "reasons": list(self.reasons)}


def _load_dependencies():
    try:
        return json.loads(DEPENDENCIES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ManifestError(f"cannot read {DEPENDENCIES_PATH.name}: {error}") from error


def required_revision(dependencies=None):
    """The Geargrafx revision this repository requires (the pin). Never an executed identity."""
    deps = _load_dependencies() if dependencies is None else dependencies
    try:
        revision = deps["geargrafx"]["revision"]
    except (KeyError, TypeError) as error:
        raise ManifestError("dependencies document has no geargrafx revision") from error
    if not isinstance(revision, str) or not HEX40.fullmatch(revision):
        raise ManifestError("pinned geargrafx revision is not a 40-hex lowercase SHA")
    return revision


def required_source_sha256(dependencies=None):
    """The pinned Geargrafx source archive SHA-256."""
    deps = _load_dependencies() if dependencies is None else dependencies
    try:
        digest = deps["geargrafx"]["sha256"]
    except (KeyError, TypeError) as error:
        raise ManifestError("dependencies document has no geargrafx sha256") from error
    if not isinstance(digest, str) or not HEX64.fullmatch(digest):
        raise ManifestError("pinned geargrafx sha256 is not a 64-hex lowercase digest")
    return digest


def _artifact_path(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ManifestError(f"artifact path must be a non-empty POSIX relative path: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ManifestError(f"artifact path must stay relative and inside the build: {value!r}")
    return value


def parse_manifest(doc):
    """Validate a build-time manifest document and return a normalised deep copy.

    Raises ManifestError for anything unexpected. Unknown keys are refused rather than
    ignored so a typo cannot silently drop a provenance field.
    """
    if not isinstance(doc, dict):
        raise ManifestError("manifest must be a JSON object")
    keys = set(doc)
    missing = _REQUIRED_KEYS - keys
    extra = keys - _REQUIRED_KEYS - _OPTIONAL_KEYS
    if missing:
        raise ManifestError(f"manifest missing keys: {', '.join(sorted(missing))}")
    if extra:
        raise ManifestError(f"manifest has unexpected keys: {', '.join(sorted(extra))}")
    if doc["schema"] != SCHEMA:
        raise ManifestError(f"manifest schema {doc['schema']!r} is not {SCHEMA!r}")
    if doc["component"] != "geargrafx":
        raise ManifestError(f"manifest component {doc['component']!r} is not 'geargrafx'")
    revision = doc["revision"]
    if not isinstance(revision, str) or not HEX40.fullmatch(revision):
        raise ManifestError("manifest revision must be a 40-hex lowercase SHA")
    archive = doc["source_archive_sha256"]
    if not isinstance(archive, str) or not HEX64.fullmatch(archive):
        raise ManifestError("manifest source_archive_sha256 must be a 64-hex lowercase digest")
    artifacts = doc["artifacts"]
    if not isinstance(artifacts, dict) or not artifacts:
        raise ManifestError("manifest artifacts must be a non-empty object")
    normalised_artifacts = {}
    for path, digest in artifacts.items():
        normalised_artifacts[_artifact_path(path)] = _digest(digest, f"artifact {path!r} sha256")
    result = {"schema": SCHEMA, "component": "geargrafx", "revision": revision,
              "source_archive_sha256": archive, "artifacts": normalised_artifacts}
    if "source_integrity_sha256" in doc:
        result["source_integrity_sha256"] = _digest(doc["source_integrity_sha256"],
                                                   "source_integrity_sha256")
    if "build" in doc:
        build = doc["build"]
        if not isinstance(build, dict) or not all(
                isinstance(key, str) and isinstance(value, (str, int, bool)) for key, value in build.items()):
            raise ManifestError("manifest build must be an object of string keys and scalar values")
        result["build"] = dict(build)
    return result


def _digest(value, label):
    if not isinstance(value, str) or not HEX64.fullmatch(value):
        raise ManifestError(f"{label} must be a 64-hex lowercase digest")
    return value


def _no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ManifestError(f"duplicate manifest key {key!r}")
        obj[key] = value
    return obj


def load_manifest(path):
    """Read and validate a manifest file. Unreadable, non-UTF-8, duplicate-key or malformed -> ManifestError."""
    try:
        raw = Path(path).read_bytes()
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates)
    except ManifestError:
        raise
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ManifestError(f"manifest unreadable: {error}") from error
    return parse_manifest(doc)


def manifest_sha256(manifest):
    """SHA-256 of the canonical manifest bytes (dict input) or the file bytes (path input)."""
    if isinstance(manifest, (str, Path)):
        return hashlib.sha256(Path(manifest).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def build_manifest(revision, source_archive_sha256, artifacts, *, source_integrity_sha256=None,
                   build=None):
    """Validate and return a build-time manifest document (the producer's entry point)."""
    doc = {"schema": SCHEMA, "component": "geargrafx", "revision": revision,
           "source_archive_sha256": source_archive_sha256, "artifacts": dict(artifacts)}
    if source_integrity_sha256 is not None:
        doc["source_integrity_sha256"] = source_integrity_sha256
    if build is not None:
        doc["build"] = dict(build)
    return parse_manifest(doc)


def write_manifest(path, manifest):
    """Atomically write a validated manifest (production code path for the build)."""
    doc = parse_manifest(manifest)
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(doc, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def core_sha256(path):
    """SHA-256 of the core artifact, read in bounded chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _claim_revision(claim):
    """Map a runtime version claim to a revision, or None when it is not comparable.

    A 40-hex claim is a revision. The known auxiliary label ('1.8.10') maps to its
    revision. Anything else is unparsed: it is recorded, never guessed into a revision.
    """
    if not isinstance(claim, str):
        return None
    text = claim.strip()
    if HEX40.fullmatch(text):
        return text
    for revision, label in AUXILIARY_CORES.items():
        if text == label:
            return revision
    return None


def _refused(required, reasons, *, core_digest=None, manifest_digest=None, claim=None):
    return CoreProvenance(required_revision=required, validation_scope=UNKNOWN, status=REFUSED,
                          reasons=tuple(reasons), executed_core_sha256=core_digest,
                          manifest_sha256=manifest_digest, runtime_version_claim=claim)


def identify_core(core_path=None, manifest=None, manifest_path=None, runtime_version=None,
                  dependencies=None):
    """Identify the executed core from a build-time manifest bound to the artifact bytes.

    ``manifest`` is a parsed/normalised document or a raw mapping; ``manifest_path`` reads one
    from disk. Passing both is ambiguous and refused. Any missing, unreadable or contradictory
    input yields status REFUSED with validation_scope UNKNOWN; this function does not raise for
    runtime inputs (parse_manifest/load_manifest do raise for programmatic validation).
    """
    required = required_revision(dependencies)
    required_archive = required_source_sha256(dependencies)
    claim = runtime_version if isinstance(runtime_version, str) else None
    reasons = []
    manifest_digest = None
    doc = None
    if manifest is not None and manifest_path is not None:
        reasons.append("both manifest and manifest_path were given; identity is ambiguous")
    elif manifest_path is not None:
        try:
            manifest_digest = manifest_sha256(manifest_path)
            doc = load_manifest(manifest_path)
        except (ManifestError, OSError) as error:
            reasons.append(f"build-time manifest unusable: {error}")
    elif manifest is not None:
        try:
            doc = parse_manifest(manifest)
            manifest_digest = manifest_sha256(doc)
        except ManifestError as error:
            reasons.append(f"build-time manifest unusable: {error}")
    else:
        reasons.append("no build-time manifest: executed core revision is unknown")

    digest = None
    if core_path is None:
        reasons.append("no core artifact was given")
    else:
        try:
            digest = core_sha256(core_path)
        except OSError as error:
            reasons.append(f"core artifact unreadable: {error}")

    executed = archive = label = None
    if doc is not None and digest is not None:
        if digest not in set(doc["artifacts"].values()):
            reasons.append("core binary sha256 does not match any build-time manifest artifact "
                           "(substituted or rebuilt binary)")
        else:
            executed = doc["revision"]
            archive = doc["source_archive_sha256"]
            if executed == required:
                if archive != required_archive:
                    reasons.append("manifest names the pinned revision but a different source "
                                   "archive sha256")
            elif executed in AUXILIARY_CORES:
                label = AUXILIARY_CORES[executed]
                if archive == required_archive:
                    reasons.append("auxiliary revision claims the pinned source archive sha256 "
                                   "(pin and auxiliary are conflated)")
            else:
                reasons.append("manifest revision is neither the required pin nor a known "
                               "auxiliary core")

    if runtime_version is not None:
        claimed = _claim_revision(runtime_version)
        if claimed is None:
            reasons.append(f"runtime version claim {runtime_version!r} is not a comparable revision")
        elif executed is not None and claimed != executed:
            reasons.append(f"runtime version claim {runtime_version!r} contradicts the manifest "
                           f"revision {executed}")

    if reasons:
        return _refused(required, reasons, core_digest=digest, manifest_digest=manifest_digest,
                        claim=claim)
    scope = FORMAL if executed == required else AUXILIARY
    return CoreProvenance(required_revision=required, validation_scope=scope, status=IDENTIFIED,
                          executed_revision=executed, executed_core_sha256=digest,
                          source_archive_sha256=archive, manifest_sha256=manifest_digest,
                          auxiliary_label=label, runtime_version_claim=claim)


def satisfies_formal_gate(provenance):
    """True only for an identified, pinned-core provenance with the pinned source archive."""
    return (isinstance(provenance, CoreProvenance) and provenance.status == IDENTIFIED
            and provenance.validation_scope == FORMAL
            and provenance.executed_revision == provenance.required_revision
            and provenance.source_archive_sha256 == required_source_sha256())


def require_formal(provenance):
    """Raise FormalEvidenceRejected unless the provenance may be used for a formal gate."""
    if not satisfies_formal_gate(provenance):
        reasons = getattr(provenance, "reasons", ())
        raise FormalEvidenceRejected(
            "not formal evidence: " + ("; ".join(reasons) if reasons else
                                       f"scope {getattr(provenance, 'validation_scope', None)!r}"))
    return provenance


def evidence_fields(provenance):
    """Additive evidence fields for one provenance record."""
    return provenance.evidence_fields()


def annotate_evidence(evidence, provenance):
    """Return a copy of ``evidence`` with ``core_provenance`` added; never overwrite or reinterpret.

    Legacy fields such as ``geargrafx_revision`` keep their historical pin-only meaning.
    """
    if not isinstance(evidence, dict):
        raise ValueError("evidence must be a mapping")
    if FIELD in evidence:
        raise ValueError(f"evidence already carries {FIELD!r}; refusing to overwrite it")
    annotated = copy.deepcopy(evidence)
    annotated[FIELD] = provenance.evidence_fields()
    return annotated


def _field(evidence):
    if not isinstance(evidence, dict):
        return None
    value = evidence.get(FIELD)
    if not isinstance(value, dict):
        return None
    if value.get("schema") != SCHEMA or value.get("status") != IDENTIFIED:
        return None
    if not (isinstance(value.get("executed_revision"), str)
            and HEX40.fullmatch(value["executed_revision"])):
        return None
    return value


def evidence_scope(evidence):
    """FORMAL/AUXILIARY for validly annotated evidence, else UNKNOWN.

    Evidence without the field (all pre-#1224 evidence) is UNKNOWN, never inferred from
    ``geargrafx_revision``.
    """
    field = _field(evidence)
    if field is None:
        return UNKNOWN
    scope = field.get("validation_scope")
    return scope if scope in (FORMAL, AUXILIARY) else UNKNOWN


def evidence_auxiliary_label(evidence):
    """The auxiliary core label (e.g. '1.8.10') for auxiliary evidence, else None."""
    if evidence_scope(evidence) != AUXILIARY:
        return None
    field = _field(evidence)
    label = field.get("auxiliary_label") if field else None
    return label if isinstance(label, str) else None


def evidence_satisfies_formal_gate(evidence, dependencies=None):
    """True only for evidence that itself carries a consistent pinned-core provenance."""
    field = _field(evidence)
    if field is None or field.get("validation_scope") != FORMAL:
        return False
    required = required_revision(dependencies)
    archive = required_source_sha256(dependencies)
    return (field.get("required_revision") == required
            and field.get("executed_revision") == required
            and field.get("source_archive_sha256") == archive
            and isinstance(field.get("executed_core_sha256"), str)
            and HEX64.fullmatch(field["executed_core_sha256"]) is not None)
