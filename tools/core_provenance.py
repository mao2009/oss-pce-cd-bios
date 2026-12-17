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
* A real-core harness runs a *generated probe* that links the debugger objects, not the
  libretro ``.so``. ``linked_artifacts`` binds every linked input to the manifest; the probe
  binary is then identified through those inputs (and its own SHA-256 is still recorded).
  A manifest for the normal core cannot cover them, so a normal-core/debugger mix is refused.
* A path or directory name is never used to decide the revision. A core stored under
  ``geargrafx-<pin>/`` is still auxiliary if its manifest says 1.8.10.

Scopes
------
``FORMAL``    manifest revision and source archive equal the pin; usable for a formal gate.
``AUXILIARY`` a known non-pin validation core (1.8.10 today); never satisfies a formal gate.
``CANDIDATE`` the explicitly selected candidate core; never satisfies a formal gate.
``UNKNOWN``   anything missing, contradictory, or unidentifiable. Fail closed.

Selectable revisions
--------------------
The pin is the default and the only formal identity. ``GEARGRAFX_CORE_REVISION`` may name
the pin (an explicit default) or a known candidate (``CANDIDATE_CORES``) exactly; any other
value is refused. Candidate mode requires exactly the candidate revision: the pin, an
auxiliary core, an unknown revision, or a different source archive is refused. Selecting a
candidate never changes ``tools/dependencies.json`` and never promotes evidence to FORMAL.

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
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCIES_PATH = ROOT / "tools" / "dependencies.json"

SCHEMA = "pce-core-provenance-v1"
FIELD = "core_provenance"
LEGACY_PIN_FIELD = "geargrafx_revision"
MANIFEST_ENV = "GEARGRAFX_CORE_MANIFEST"
MANIFEST_NAME = ".core-provenance.json"
# The generated-probe build record written by geargrafx_api.compile_probe.  Kept here so
# identify_core can recognise a probe (and refuse it) without importing the harness module.
PROBE_BUILD_SUFFIX = ".build.json"

FORMAL = "FORMAL"
AUXILIARY = "AUXILIARY"
UNKNOWN = "UNKNOWN"
IDENTIFIED = "IDENTIFIED"
REFUSED = "REFUSED"

# Evidence-level outcome vocabulary (the harness log's own "status"). Only PASS is a success;
# FAIL/BLOCKED/SKIP/NOT_RUN, a missing status or null are never formal, whatever provenance says.
EVIDENCE_SUCCESS_STATUSES = frozenset({"PASS"})
EVIDENCE_FAILURE_STATUSES = frozenset({"FAIL", "BLOCKED", "SKIP", "NOT_RUN"})

# Owner-approved auxiliary validation core (brief: keep the pin, use 1.8.10 as auxiliary).
# Only the revision is pinned here; this repository does not pin 1.8.10's source archive,
# so a 1.8.10 manifest can never be formal regardless of what it declares.
AUXILIARY_CORES = {"76f526f66741ca0c3b4eb7d3ce23afd4d8f92158": "1.8.10"}

SELECTION_ENV = "GEARGRAFX_CORE_REVISION"
PIN_MODE = "PIN"
CANDIDATE_MODE = "CANDIDATE"
CANDIDATE = "CANDIDATE"  # validation scope of an explicitly selected candidate core
# Deliberately selectable non-default cores (Issue #1237 re-pin evaluation). These are NOT
# pins: the default remains the dependency pin, and a candidate can never satisfy a formal
# gate. Selection is exact-match only, so a typo or an arbitrary SHA is refused.
# Empty since the #1237 re-pin: the only candidate (0a74ecf7) became the pin, and a pin must
# never also be named a candidate. The state machine is kept for a future candidate.
CANDIDATE_CORES = {}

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
    linked_inputs_sha256: str | None = None
    linked_input_count: int | None = None
    artifact_role: str | None = None
    selected_revision: str | None = None
    selection_mode: str | None = None
    selection_selector: str | None = None

    def evidence_fields(self):
        """Additive, hash/revision-only fields for an evidence document (no paths, no media)."""
        return {"schema": SCHEMA, "required_revision": self.required_revision,
                "executed_revision": self.executed_revision,
                "executed_core_sha256": self.executed_core_sha256,
                "source_archive_sha256": self.source_archive_sha256,
                "validation_scope": self.validation_scope, "status": self.status,
                "auxiliary_label": self.auxiliary_label, "manifest_sha256": self.manifest_sha256,
                "runtime_version_claim": self.runtime_version_claim,
                "linked_inputs_sha256": self.linked_inputs_sha256,
                "linked_input_count": self.linked_input_count,
                "artifact_role": self.artifact_role,
                "selected_revision": self.selected_revision,
                "selection_mode": self.selection_mode,
                "selection_selector": self.selection_selector,
                "reasons": list(self.reasons)}


@dataclass(frozen=True)
class CoreSelection:
    """The core revision this process is allowed to execute (pin by default)."""

    mode: str
    revision: str
    label: str | None = None
    selector: str | None = None

    def evidence_fields(self):
        """Additive evidence fields: the selected SHA, the mode and the opt-in selector."""
        return {"mode": self.mode, "selected_revision": self.revision,
                "label": self.label, "selector": self.selector}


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


def select_core(environ=None):
    """The selectable core revision: the pin by default, a candidate only when named exactly.

    ``GEARGRAFX_CORE_REVISION`` must equal the pin (an explicit default) or a key of
    ``CANDIDATE_CORES``. Anything else raises: there is no nearest match, no wildcard and no
    value that disables the check.
    """
    required = required_revision()
    environment = os.environ if environ is None else environ
    requested = environment.get(SELECTION_ENV)
    if requested is None or not requested.strip():
        return CoreSelection(mode=PIN_MODE, revision=required)
    requested = requested.strip().lower()
    selector = f"{SELECTION_ENV}={requested}"
    if requested == required:
        return CoreSelection(mode=PIN_MODE, revision=required, selector=selector)
    candidate = CANDIDATE_CORES.get(requested)
    if candidate is not None:
        return CoreSelection(mode=CANDIDATE_MODE, revision=requested,
                             label=candidate["label"], selector=selector)
    raise ManifestError(f"{SELECTION_ENV}={requested!r} is not a selectable core revision; use "
                        f"the pin {required} (default) or one of {sorted(CANDIDATE_CORES)}")


def require_reported_revision(reported, environ=None):
    """Fail unless the core's reported revision is exactly the selected revision.

    With no selection the selected revision is the pin, so the default check is unchanged.
    In candidate mode the candidate is required exactly: the pin, an auxiliary core and an
    unknown revision all fail. Returns the selection so callers can record it in evidence.
    """
    selection = select_core(environ)
    observed = reported.strip().lower() if isinstance(reported, str) else reported
    if observed != selection.revision:
        raise ValueError(
            f"Geargrafx core reports revision {reported!r}, not the selected "
            f"{selection.mode.lower()} revision {selection.revision}; rebuild with make setup")
    return selection


def pin_identity_problem(identity, required=None):
    """Why a recorded ``core_revision_identity`` is not formal pin identity, or None.

    ``identity`` is the additive mapping real-core harnesses record
    (``CoreSelection.evidence_fields()``): ``mode``, ``selected_revision`` and the optional
    ``label``/``selector``. A pin-bound consumer may accept only mode ``PIN`` with exactly
    the required revision: candidate, auxiliary, unknown, missing, malformed and
    self-contradictory identities are refused with a reason. ``required`` defaults to the
    dependency pin. This checks the identity mapping alone; a consumer that also reads the
    legacy pin field must additionally require it to equal ``selected_revision``.
    """
    pin = required_revision() if required is None else required
    if not isinstance(identity, dict):
        return "identity is missing or not a mapping"
    mode = identity.get("mode")
    selected = identity.get("selected_revision")
    if mode not in (PIN_MODE, CANDIDATE_MODE):
        return f"identity mode {mode!r} is neither {PIN_MODE!r} nor {CANDIDATE_MODE!r}"
    if not isinstance(selected, str) or not selected:
        return "identity selected_revision is missing or not a non-empty string"
    if mode == CANDIDATE_MODE:
        return (f"candidate identity (mode {CANDIDATE_MODE}, selected {selected}) is never "
                "formal pin evidence")
    if selected != pin:
        if selected in CANDIDATE_CORES:
            return f"identity claims PIN mode for the candidate revision {selected}"
        if selected in AUXILIARY_CORES:
            return f"identity claims PIN mode for the auxiliary revision {selected}"
        return f"identity selected revision {selected} is not the required pin {pin}"
    label = identity.get("label")
    if label is not None:
        return f"identity claims PIN mode with a core label {label!r}"
    selector = identity.get("selector")
    if selector is not None:
        if not isinstance(selector, str) or not selector.startswith(SELECTION_ENV + "="):
            return f"identity selector {selector!r} is malformed"
        if selector.split("=", 1)[1].strip().lower() != selected:
            return f"identity selector {selector!r} contradicts selected revision {selected}"
    return None


def _artifact_path(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ManifestError(f"artifact path must be a non-empty POSIX relative path: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ManifestError(f"artifact path must stay relative and inside the build: {value!r}")
    return value


def require_relative_posix_path(value):
    """A non-empty POSIX relative path that stays inside its root, or ManifestError."""
    return _artifact_path(value)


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


def require_sha256(value, label):
    """A lowercase 64-hex SHA-256 digest, or ManifestError."""
    if not isinstance(value, str) or not HEX64.fullmatch(value):
        raise ManifestError(f"{label} must be a 64-hex lowercase digest")
    return value


_digest = require_sha256


def reject_duplicate_keys(pairs):
    """json object_pairs_hook: refuse duplicate JSON keys instead of silently keeping the last."""
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ManifestError(f"duplicate manifest key {key!r}")
        obj[key] = value
    return obj


_no_duplicates = reject_duplicate_keys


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


def sha256_file(path):
    """Streaming SHA-256 of a file, read in bounded chunks (never the whole file in memory)."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


# Historical name used by the core/manifest code; both callers share one streaming implementation.
core_sha256 = sha256_file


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


def _refused(required, reasons, *, core_digest=None, manifest_digest=None, claim=None,
             linked_digest=None, linked_count=None, role=None, selection=None):
    return CoreProvenance(required_revision=required, validation_scope=UNKNOWN, status=REFUSED,
                          reasons=tuple(reasons), executed_core_sha256=core_digest,
                          manifest_sha256=manifest_digest, runtime_version_claim=claim,
                          linked_inputs_sha256=linked_digest, linked_input_count=linked_count,
                          artifact_role=role,
                          selected_revision=getattr(selection, "revision", None),
                          selection_mode=getattr(selection, "mode", None),
                          selection_selector=getattr(selection, "selector", None))


def _linked_digests(linked_artifacts):
    """Hash caller-supplied linked build inputs; returns ({relative path: sha256}, reasons)."""
    if linked_artifacts is None:
        return None, []
    if not isinstance(linked_artifacts, dict) or not linked_artifacts:
        return {}, ["linked artifacts must be a non-empty mapping of manifest-relative path to file"]
    digests, reasons = {}, []
    for relative, path in sorted(linked_artifacts.items()):
        try:
            _artifact_path(relative)
        except ManifestError as error:
            reasons.append(f"linked input path unusable: {error}")
            continue
        try:
            digests[relative] = core_sha256(path)
        except (OSError, TypeError) as error:
            reasons.append(f"linked input {relative!r} unreadable: {error}")
    return digests, reasons


def _linked_digest(digests):
    """One hash over the sorted linked input set, or (None, None) when nothing was hashed."""
    if not digests:
        return None, None
    payload = "".join(f"{relative}\0{digest}\n" for relative, digest in sorted(digests.items()))
    return hashlib.sha256(payload.encode()).hexdigest(), len(digests)


def discover_manifest(artifacts):
    """Every distinct ``.core-provenance.json`` beside (a parent of) the given artifacts.

    Paths are only used to *find* candidate manifests. Identity is still decided by hashing the
    artifact bytes against the manifest, so a manifest placed beside a tree it does not describe
    is refused, never trusted because of its location.
    """
    found = set()
    for artifact in artifacts:
        try:
            path = Path(artifact).resolve()
        except (OSError, TypeError):
            continue
        for parent in path.parents:
            candidate = parent / MANIFEST_NAME
            if candidate.is_file():
                found.add(candidate)
    return sorted(found)


def _check_revision(executed, archive, selection, required, required_archive):
    """Return (auxiliary label, reasons) for a manifest revision/archive pair under a selection.

    The selection decides what is acceptable: the pin by default, exactly the candidate when
    it was explicitly selected. A known revision is never accepted merely because it is known.
    """
    reasons, label = [], None
    if selection.mode == CANDIDATE_MODE:
        if executed == selection.revision:
            expected = CANDIDATE_CORES[executed]["source_archive_sha256"]
            if archive == required_archive:
                reasons.append("candidate revision claims the pinned source archive sha256 "
                               "(pin and candidate are conflated)")
            elif archive != expected:
                reasons.append("candidate revision claims a source archive sha256 that is not "
                               "the recorded candidate archive")
        elif executed == required:
            reasons.append("manifest names the pinned revision but the candidate revision was selected")
        else:
            reasons.append("manifest revision is not the selected candidate revision")
    elif executed == required:
        if archive != required_archive:
            reasons.append("manifest names the pinned revision but a different source archive sha256")
    elif executed in AUXILIARY_CORES:
        label = AUXILIARY_CORES[executed]
        if archive == required_archive:
            reasons.append("auxiliary revision claims the pinned source archive sha256 "
                           "(pin and auxiliary are conflated)")
    elif executed in CANDIDATE_CORES:
        reasons.append(f"candidate core {executed} is not selected; set "
                       f"{SELECTION_ENV}={executed} to run it (never a formal gate)")
    else:
        reasons.append("manifest revision is neither the required pin nor a known auxiliary core")
    return label, reasons


def identify_core(core_path=None, manifest=None, manifest_path=None, runtime_version=None,
                  dependencies=None, linked_artifacts=None, environ=None, generated_probe=False):
    """Identify the executed artifact from a build-time manifest bound to its bytes.

    ``manifest`` is a parsed/normalised document or a raw mapping; ``manifest_path`` reads one
    from disk. Passing both is ambiguous and refused. With neither, the manifest is resolved
    from ``GEARGRAFX_CORE_MANIFEST`` or, failing that, from the ``.core-provenance.json`` beside
    the artifact(s) (exactly one candidate or refused).

    ``linked_artifacts`` maps manifest-relative paths to the actual files linked into a
    *generated* probe (``geargrafx_api.compile_probe``). Each linked input must be a manifest
    artifact with the same SHA-256; the probe itself is then identified through those inputs
    instead of through an unrelated libretro ``.so``. Without it, ``core_path`` itself must be
    a manifest artifact (the normal core-binary case).

    ``generated_probe`` marks ``core_path`` as a generated probe even when its build record
    could not be loaded. A probe is *never* identified as a normal core binary: a missing or
    invalid build record yields REFUSED/UNKNOWN, whatever manifest (explicit, environment or
    adjacent) names the probe's own digest. A ``.build.json`` beside ``core_path`` implies it.

    Any missing, unreadable or contradictory input yields status REFUSED with validation_scope
    UNKNOWN; this function does not raise for runtime inputs (parse_manifest/load_manifest do
    raise for programmatic validation).
    """
    required = required_revision(dependencies)
    required_archive = required_source_sha256(dependencies)
    try:
        selection = select_core(environ)
    except ManifestError as error:
        return _refused(required, [f"core revision selection unusable: {error}"])
    claim = runtime_version if isinstance(runtime_version, str) else None
    reasons = []
    manifest_digest = None
    doc = None
    probe = (bool(generated_probe) or linked_artifacts is not None
             or (core_path is not None and Path(str(core_path) + PROBE_BUILD_SUFFIX).exists()))
    linked, linked_reasons = _linked_digests(linked_artifacts)
    reasons.extend(linked_reasons)
    linked_digest, linked_count = _linked_digest(linked)
    if probe and linked is None:
        reasons.append("generated probe is not bound to its linked inputs "
                       "(missing or invalid probe build record); it is never identified as a core binary")

    if manifest is not None and manifest_path is not None:
        reasons.append("both manifest and manifest_path were given; identity is ambiguous")
    elif manifest_path is None and manifest is None:
        environment = os.environ if environ is None else environ
        configured = environment.get(MANIFEST_ENV)
        if configured:
            manifest_path = configured
        else:
            artifacts = [core_path] if core_path is not None else []
            if isinstance(linked_artifacts, dict):
                artifacts += [path for path in linked_artifacts.values()
                              if isinstance(path, (str, Path))]
            candidates = discover_manifest(artifacts)
            if len(candidates) == 1:
                manifest_path = candidates[0]
            elif candidates:
                reasons.append("multiple build-time manifests beside the artifacts; identity is "
                               "ambiguous")
            else:
                reasons.append("no build-time manifest for the executed artifact: revision is unknown")
    if manifest_path is not None:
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

    digest = None
    if core_path is None:
        reasons.append("no executed artifact was given")
    else:
        try:
            digest = core_sha256(core_path)
        except OSError as error:
            reasons.append(f"executed artifact unreadable: {error}")

    executed = archive = label = None
    role = "generated-probe" if probe else None
    if doc is not None and digest is not None:
        if probe:
            bound = linked is not None
            for relative, object_digest in (linked or {}).items():
                recorded = doc["artifacts"].get(relative)
                if recorded is None:
                    reasons.append(f"linked input {relative!r} is not a build-time manifest artifact")
                    bound = False
                elif recorded != object_digest:
                    reasons.append(f"linked input {relative!r} sha256 is not the build-time manifest "
                                   "artifact (substituted or rebuilt)")
                    bound = False
            if bound:
                executed, archive = doc["revision"], doc["source_archive_sha256"]
                label, more = _check_revision(executed, archive, selection, required, required_archive)
                reasons.extend(more)
        else:
            role = "core-binary"
            if digest not in set(doc["artifacts"].values()):
                reasons.append("executed binary sha256 does not match any build-time manifest artifact "
                               "(substituted or rebuilt binary)")
            else:
                executed, archive = doc["revision"], doc["source_archive_sha256"]
                label, more = _check_revision(executed, archive, selection, required, required_archive)
                reasons.extend(more)

    if runtime_version is not None:
        claimed = _claim_revision(runtime_version)
        if claimed is None:
            reasons.append(f"runtime version claim {runtime_version!r} is not a comparable revision")
        elif executed is not None and claimed != executed:
            reasons.append(f"runtime version claim {runtime_version!r} contradicts the manifest "
                           f"revision {executed}")

    if reasons:
        return _refused(required, reasons, core_digest=digest, manifest_digest=manifest_digest,
                        claim=claim, linked_digest=linked_digest, linked_count=linked_count,
                        role=role, selection=selection)
    scope = CANDIDATE if selection.mode == CANDIDATE_MODE else (
        FORMAL if executed == required else AUXILIARY)
    return CoreProvenance(required_revision=required, validation_scope=scope, status=IDENTIFIED,
                          executed_revision=executed, executed_core_sha256=digest,
                          source_archive_sha256=archive, manifest_sha256=manifest_digest,
                          auxiliary_label=label, runtime_version_claim=claim,
                          linked_inputs_sha256=linked_digest, linked_input_count=linked_count,
                          artifact_role=role, selected_revision=selection.revision,
                          selection_mode=selection.mode, selection_selector=selection.selector)


def satisfies_formal_gate(provenance):
    """True only for an identified, pinned-core provenance with the pinned source archive."""
    return (isinstance(provenance, CoreProvenance) and provenance.status == IDENTIFIED
            and provenance.validation_scope == FORMAL
            and provenance.executed_revision == provenance.required_revision
            and provenance.source_archive_sha256 == required_source_sha256())


def satisfies_candidate_gate(provenance):
    """True only for an identified candidate that was explicitly selected. Never formal."""
    return (isinstance(provenance, CoreProvenance) and provenance.status == IDENTIFIED
            and provenance.validation_scope == CANDIDATE
            and provenance.selection_mode == CANDIDATE_MODE
            and provenance.executed_revision in CANDIDATE_CORES
            and provenance.executed_revision == provenance.selected_revision)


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
    return scope if scope in (FORMAL, AUXILIARY, CANDIDATE) else UNKNOWN


def evidence_auxiliary_label(evidence):
    """The auxiliary core label (e.g. '1.8.10') for auxiliary evidence, else None."""
    if evidence_scope(evidence) != AUXILIARY:
        return None
    field = _field(evidence)
    label = field.get("auxiliary_label") if field else None
    return label if isinstance(label, str) else None


def evidence_satisfies_formal_gate(evidence, dependencies=None):
    """True only for *successful* evidence that itself carries a consistent pinned-core provenance.

    The evidence's own status is part of the gate: PASS is the only success value. FAIL, BLOCKED,
    SKIP, NOT_RUN, a missing status and null are all refused, so provenance can never turn a failed
    or unexecuted run into a formal success.
    """
    if not isinstance(evidence, dict):
        return False
    status = evidence.get("status")
    if not isinstance(status, str) or status not in EVIDENCE_SUCCESS_STATUSES:
        return False
    field = _field(evidence)
    if field is None or field.get("validation_scope") != FORMAL:
        return False
    required = required_revision(dependencies)
    archive = required_source_sha256(dependencies)
    if not (field.get("required_revision") == required
            and field.get("executed_revision") == required
            and field.get("source_archive_sha256") == archive
            and isinstance(field.get("executed_core_sha256"), str)
            and HEX64.fullmatch(field["executed_core_sha256"]) is not None):
        return False
    if field.get("artifact_role") == "generated-probe":
        # A generated probe is only formal through manifest-bound linked inputs; evidence that
        # merely names the probe binary (or has no binding at all) is not enough.
        count = field.get("linked_input_count")
        digest = field.get("linked_inputs_sha256")
        return (isinstance(count, int) and not isinstance(count, bool) and count > 0
                and isinstance(digest, str) and HEX64.fullmatch(digest) is not None)
    return field.get("artifact_role") == "core-binary"
