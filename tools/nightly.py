"""Compare main HEAD to success-only artifacts; skip-only runs have no baseline.

Two independent state kinds share this planner: the original HuCARD fixture
Nightly (the default, byte-compatible with its historical state) and the BIOS
DEV Nightly. Each kind has its own artifact name, state file, workflow path and
schema, so one Nightly can never use the other's success marker.
"""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]

SCHEMA = "hucard-bootstrap-v1"
STATUS = "smoke-fixture-not-bios"
BIOS_SCHEMA = "bios-dev-nightly-v1"
BIOS_STATUS = "bios-dev-experimental-not-compatible"
# Profiles built by the BIOS Nightly. Only the default DEV ROM has an approved
# public upload pattern; the experimental multibank image is built, verified
# and recorded, never uploaded.
BIOS_PROFILES = ("dev-multibank", "multibank-experimental")
BIOS_PUBLISHED_PROFILES = ("dev-multibank",)
BIOS_PROFILE_DIRECTORIES = {"dev-multibank": "bios-dev",
                            "multibank-experimental": "bios-dev-multibank"}
BIOS_ROM_BYTES = 256 * 1024
BIOS_WARNING = (
    "EXPERIMENTAL DEVELOPMENT ROM - NOT A RELEASE. Not a compatible System Card "
    "BIOS. ABI UNVERIFIED, release_eligible=false, reference JSR gate BLOCKED. "
    "No proprietary firmware, commercial ROM or disc data is included.")
SHA40 = re.compile(r"[0-9a-f]{40}")
SHA64 = re.compile(r"[0-9a-f]{64}")


class Kind:
    """The identity of one Nightly state family."""

    def __init__(self, label, schema, status, state_artifact, state_file, workflow_path,
                 public_artifact_prefix=None):
        self.label = label
        self.schema = schema
        self.status = status
        self.state_artifact = state_artifact
        self.state_file = state_file
        self.workflow_path = workflow_path
        # The ROM artifact that must still exist before this kind may skip.
        # None keeps the historical fixture behavior unchanged.
        self.public_artifact_prefix = public_artifact_prefix


FIXTURE = Kind("fixture", SCHEMA, STATUS, "nightly-success-state", "nightly-state.json",
               ".github/workflows/nightly.yml")
BIOS = Kind("bios", BIOS_SCHEMA, BIOS_STATUS, "nightly-bios-success-state", "nightly-bios-state.json",
            ".github/workflows/nightly-bios.yml", public_artifact_prefix="nightly-bios-dev-")
KINDS = {"fixture": FIXTURE, "bios": BIOS}


def _common_state(baseline, kind):
    return (isinstance(baseline, dict) and baseline.get("schema") == kind.schema
            and baseline.get("source_ref") == "main"
            and isinstance(baseline.get("source_sha"), str)
            and SHA40.fullmatch(baseline["source_sha"]) is not None)


def valid_state(baseline):
    return (_common_state(baseline, FIXTURE)
            and isinstance(baseline.get("rom_sha256"), str)
            and SHA64.fullmatch(baseline["rom_sha256"]) is not None
            and baseline.get("status") == FIXTURE.status)


def valid_bios_state(baseline):
    """A BIOS state is trusted only when it records every built profile, the
    exact publication split, and an unchanged non-release safety state."""
    if not (_common_state(baseline, BIOS) and baseline.get("status") == BIOS.status):
        return False
    roms = baseline.get("roms")
    if not isinstance(roms, list) or len(roms) != len(BIOS_PROFILES):
        return False
    profiles = []
    for entry in roms:
        if not (isinstance(entry, dict)
                and entry.get("profile") in BIOS_PROFILES
                and isinstance(entry.get("rom"), str) and entry["rom"]
                and isinstance(entry.get("rom_sha256"), str)
                and SHA64.fullmatch(entry["rom_sha256"]) is not None
                and entry.get("rom_bytes") == BIOS_ROM_BYTES
                and entry.get("published") is (entry["profile"] in BIOS_PUBLISHED_PROFILES)):
            return False
        profiles.append(entry["profile"])
    return (sorted(profiles) == sorted(BIOS_PROFILES)
            and baseline.get("abi") == "UNVERIFIED"
            and baseline.get("release_eligible") is False
            and baseline.get("release_gate") == "BLOCKED")


def _validator(kind):
    return valid_bios_state if kind is BIOS else valid_state


def decide(current, baseline, kind=FIXTURE):
    if not SHA40.fullmatch(current):
        raise ValueError("invalid current SHA")
    return not (_validator(kind)(baseline) and baseline["source_sha"] == current)


def gh(*arguments):
    for attempt in range(3):
        try:
            return subprocess.run(["gh", *arguments], capture_output=True, text=True, check=True).stdout
        except subprocess.CalledProcessError as error:
            transient = re.search(r"HTTP (429|5\d\d)|timeout|timed out|connection reset", error.stderr or "", re.I)
            if arguments[0] != "api" or not transient or attempt == 2:
                raise
            time.sleep(attempt + 1)


def api(*arguments):
    try:
        return json.loads(gh("api", *arguments))
    except (subprocess.CalledProcessError, ValueError, OSError) as error:
        raise ValueError("GitHub API unavailable/invalid response; Nightly decision indeterminate") from error


def _public_artifact_available(repository, kind, source_sha, run_id, run):
    """The public ROM artifact still exists, unexpired, from the owning run.

    Metadata only: the ROM bytes are never downloaded to make a skip decision.
    """
    if kind.public_artifact_prefix is None:
        return True
    name = kind.public_artifact_prefix + source_sha
    pages = api("--paginate", "--slurp",
                f"repos/{repository}/actions/artifacts?name={name}&per_page=100")
    if (not isinstance(pages, list) or any(not isinstance(page, dict)
            or not isinstance(page.get("artifacts"), list) for page in pages)):
        raise ValueError("GitHub API invalid artifact inventory; Nightly decision indeterminate")
    run_repository = run.get("repository")
    for page in pages:
        for item in page["artifacts"]:
            if not (isinstance(item, dict) and {"name", "expired", "workflow_run"} <= item.keys()
                    and isinstance(item["workflow_run"], dict)
                    and {"id", "head_sha", "head_branch", "repository_id",
                         "head_repository_id"} <= item["workflow_run"].keys()):
                raise ValueError("GitHub API invalid artifact inventory; Nightly decision indeterminate")
            owner = item["workflow_run"]
            if item["expired"] is not False or item["name"] != name:
                continue
            if (str(owner["id"]) == str(run_id) and owner["head_sha"] == source_sha
                    and owner["head_branch"] == "main"
                    and owner["repository_id"] == owner["head_repository_id"]
                    and (not isinstance(run_repository, dict)
                         or owner["repository_id"] == run_repository.get("id"))):
                return True
    return False


def _pages(endpoint, required_key):
    """Validated pages of one list endpoint.

    Every page must be an object carrying `required_key` as a list. An empty
    list is valid; a missing or wrongly typed key is an invalid response, never
    an empty page.
    """
    pages = api("--paginate", "--slurp", endpoint)
    if not isinstance(pages, list) or any(
            not isinstance(page, dict) or not isinstance(page.get(required_key), list)
            for page in pages):
        raise ValueError("GitHub API invalid paginated response; Nightly decision indeterminate")
    return pages


def _required_contexts(repository):
    """The required status-check names declared by main's ruleset, never a copy in this repo."""
    rules = api(f"repos/{repository}/rules/branches/main")
    if not isinstance(rules, list):
        raise ValueError("GitHub API invalid main rules; Nightly decision indeterminate")
    contexts = set()
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("GitHub API invalid main rules; Nightly decision indeterminate")
        if rule.get("type") != "required_status_checks":
            continue
        parameters = rule.get("parameters")
        checks = parameters.get("required_status_checks") if isinstance(parameters, dict) else None
        if not isinstance(checks, list):
            raise ValueError("GitHub API invalid required status checks; Nightly decision indeterminate")
        for check in checks:
            if not isinstance(check, dict) or not isinstance(check.get("context"), str) or not check["context"]:
                raise ValueError("GitHub API invalid required status checks; Nightly decision indeterminate")
            contexts.add(check["context"])
    if not contexts:
        raise ValueError("main declares no required status checks; cannot verify CI")
    return contexts


def _push_targets_main(triggers):
    """Whether a workflow's on: triggers include push to main."""
    if isinstance(triggers, str):
        return triggers == "push"
    if isinstance(triggers, list):
        return "push" in triggers
    if not isinstance(triggers, dict):
        return False
    if "push" not in triggers:
        return False
    push = triggers["push"]
    if push is None:   # bare `push:` means every branch
        return True
    if not isinstance(push, dict):
        return True
    branches, ignored = push.get("branches"), push.get("branches-ignore")
    if branches is not None:
        if not isinstance(branches, list) or not branches:
            raise ValueError("workflow push branches is not a non-empty list")
        return any(fnmatch.fnmatchcase("main", str(pattern)) for pattern in branches)
    if ignored is not None:
        if not isinstance(ignored, list):
            raise ValueError("workflow push branches-ignore is not a list")
        return not any(fnmatch.fnmatchcase("main", str(pattern)) for pattern in ignored)
    # GitHub runs a push workflow restricted to tags only for tags, never for a branch.
    if "tags" in push or "tags-ignore" in push:
        return False
    return True


def _workflow_definitions(root):
    """{workflow file: (push-to-main?, job ids and literal job names)} for the selected commit."""
    try:
        import yaml
    except ImportError as error:
        raise ValueError("PyYAML is unavailable; cannot classify main push workflows") from error
    workflows = {}
    for path in sorted((Path(root) / ".github/workflows").glob("*.y*ml")):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as error:
            raise ValueError(f"cannot parse workflow {path.name}: {error}") from error
        if not isinstance(document, dict):
            raise ValueError(f"workflow {path.name} is not a mapping")
        jobs = document.get("jobs")
        if not isinstance(jobs, dict):
            raise ValueError(f"workflow {path.name} has no jobs mapping")
        definitions = set()
        for job_id, body in jobs.items():
            if not isinstance(job_id, str):
                raise ValueError(f"workflow {path.name} has a non-string job id")
            definitions.add(job_id)
            if isinstance(body, dict) and isinstance(body.get("name"), str):
                definitions.add(body["name"])
        triggers = document["on"] if "on" in document else document.get(True)
        workflows[path.name] = (_push_targets_main(triggers), definitions)
    if not workflows:
        raise ValueError("no workflow files found; cannot classify required checks")
    return workflows


def required_ci_scope(repository, root=ROOT):
    """Required contexts, split by whether main push CI can produce them.

    PR-only required checks (for example real-core harness jobs) cannot exist on a
    main push, so they are recorded as not applicable instead of being required
    forever. Any context that a main push workflow defines stays required.
    """
    contexts = _required_contexts(repository)
    workflows = _workflow_definitions(root)
    applicable, not_applicable = set(), set()
    for context in sorted(contexts):
        definitions = [push_main for push_main, names in workflows.values() if context in names]
        if not definitions:
            raise ValueError(f"required check {context!r} is not defined by any workflow")
        (applicable if any(definitions) else not_applicable).add(context)
    return contexts, applicable, not_applicable


def verify_required_ci(repository, sha, root=ROOT):
    """Refuse publication unless main push Required CI succeeded for this exact SHA.

    Required contexts come from main's live ruleset. Contexts produced only by
    pull-request workflows cannot exist on a main push and are recorded as not
    applicable; a context defined by a main push workflow must be present and
    successful. Jobs are read per push run, so a PR check can never satisfy it.
    """
    contexts, applicable, not_applicable = required_ci_scope(repository, root)
    runs = [run for page in _pages(
        f"repos/{repository}/actions/runs?head_sha={sha}&branch=main&event=push&per_page=100",
        "workflow_runs") for run in page["workflow_runs"]]
    if not runs:
        raise ValueError(f"no main push workflow run exists for {sha}; required CI is missing")
    for run in runs:
        if not (isinstance(run, dict)
                and isinstance(run.get("id"), int)
                and isinstance(run.get("head_sha"), str) and SHA40.fullmatch(run["head_sha"])
                and isinstance(run.get("head_branch"), str)
                and isinstance(run.get("event"), str)
                and isinstance(run.get("status"), str)
                and isinstance(run.get("path"), str)):
            raise ValueError("GitHub API invalid workflow run; Nightly decision indeterminate")
        if run["head_sha"] != sha or run["head_branch"] != "main" or run["event"] != "push":
            raise ValueError("main push workflow run identity does not match the selected commit")
        if run["status"] != "completed":
            raise ValueError(f"main push CI is still {run['status']} for {sha}; refusing to publish")
    jobs = []
    for run in runs:
        run_jobs = [job for page in _pages(
            f"repos/{repository}/actions/runs/{run['id']}/jobs?per_page=100", "jobs") for job in page["jobs"]]
        for job in run_jobs:
            if not (isinstance(job, dict)
                    and isinstance(job.get("id"), int)
                    and isinstance(job.get("name"), str) and job["name"]
                    and isinstance(job.get("head_sha"), str) and SHA40.fullmatch(job["head_sha"])
                    and isinstance(job.get("status"), str)
                    and (job.get("conclusion") is None or isinstance(job.get("conclusion"), str))
                    and isinstance(job.get("run_id"), int)):
                raise ValueError("GitHub API invalid job; Nightly decision indeterminate")
            if job["run_id"] != run["id"]:
                raise ValueError(f"job {job['id']} belongs to run {job['run_id']}, not the queried run {run['id']}")
            if job["head_sha"] != sha:
                raise ValueError("main push job belongs to another commit; Nightly decision indeterminate")
            jobs.append(job)
    for context in sorted(contexts):
        matching = [job for job in jobs if job["name"] == context]
        if not matching and context in not_applicable:
            continue
        if not matching:
            raise ValueError(f"required check {context!r} is missing from main push CI for {sha}")
        latest = max(matching, key=lambda job: job["id"])
        if latest["status"] != "completed" or latest["conclusion"] != "success":
            raise ValueError(f"required check {context!r} is {latest['status']}/{latest['conclusion']}, "
                             "not completed success")
    return {"sha": sha, "required": sorted(contexts), "verified_push": sorted(applicable),
            "not_applicable_push": sorted(not_applicable)}


def find_baseline(repository, current_run, kind=FIXTURE):
    # Paginate artifacts, not workflow runs: skipped successful runs have no marker.
    pages = api("--paginate", "--slurp",
                f"repos/{repository}/actions/artifacts?name={kind.state_artifact}&per_page=100")
    if (not isinstance(pages, list) or any(not isinstance(page, dict)
            or not isinstance(page.get("artifacts"), list) for page in pages)):
        raise ValueError("GitHub API invalid artifact inventory; Nightly decision indeterminate")
    artifacts = sorted((item for page in pages for item in page["artifacts"]
                        if not item["expired"]), key=lambda item: item["id"], reverse=True)
    seen_runs = set()
    for item in artifacts:
        run_id = item["workflow_run"]["id"]
        if str(run_id) == current_run or run_id in seen_runs:
            continue
        seen_runs.add(run_id)
        run = api(f"repos/{repository}/actions/runs/{run_id}")
        if not isinstance(run, dict) or not {"status", "conclusion", "path", "head_branch", "head_sha"} <= run.keys():
            raise ValueError("GitHub API invalid workflow metadata; Nightly decision indeterminate")
        # A marker uploaded before a later job failure must never count as success.
        if (run["status"] != "completed" or run["conclusion"] != "success"
                or run["path"] != kind.workflow_path
                or run["head_branch"] != "main"):
            continue
        with tempfile.TemporaryDirectory(prefix=f"pce-{kind.label}-nightly-state-") as directory:
            try:
                gh("run", "download", str(run_id), "--repo", repository,
                   "--name", kind.state_artifact, "--dir", directory)
                baseline = json.loads((Path(directory) / kind.state_file).read_text())
            except (subprocess.CalledProcessError, OSError, json.JSONDecodeError):
                continue  # expired/racing/legacy state -> conservatively rebuild
        if (_validator(kind)(baseline) and baseline["source_sha"] == run.get("head_sha")
                and _public_artifact_available(repository, kind, baseline["source_sha"], run_id, run)):
            return baseline
    return None


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _safety_inputs():
    """Audit hashes of the safety ledgers.

    Enforcement is the manifest's source-SHA and clean-tree check, not this
    hash: these values let a reader identify the ledgers a state was built
    from, and valid_bios_state() deliberately does not trust them as proof.
    """
    paths = ("spec/rom_pins.json", "spec/rom_pin_history.json", "spec/dev_implementations.json",
             "spec/reference_jsr_gate.json", "spec/abi1_reference_review.json", "spec/api_contracts.json")
    missing = [name for name in paths if not (ROOT / name).is_file()]
    if missing:
        raise ValueError(f"safety inputs are missing from the checkout: {missing}")
    return {name: _sha256(ROOT / name) for name in paths}


DEV_PIN_NAME = re.compile(r"(^|[-_/\s])dev([-_/\s]|$)", re.I)
DEV_PIN_TOKENS = ("dev-multibank", "multibank-experimental", "build_rom", "dev-only-not-compatible")


def _pin_state(roms):
    """No approved pin may describe a ROM built here; never update a pin."""
    manifest = ROOT / "spec/rom_pins.json"
    data = json.loads(manifest.read_text())
    if not isinstance(data, dict):
        raise ValueError("ROM pin manifest is not an object; cannot prove that no DEV ROM pin exists")
    text = json.dumps(data, sort_keys=True)
    names = [Path(entry["rom"]).name for entry in roms]
    if any(name in text for name in names) or any(p in text for p in BIOS_PROFILES):
        raise ValueError("a DEV ROM pin now exists; the Nightly must not claim or update it without an Owner decision")
    pins = data.get("roms")
    if not isinstance(pins, list):
        raise ValueError("ROM pin manifest has no roms list; cannot prove that no DEV ROM pin exists")
    for pin in pins:
        if not isinstance(pin, dict):
            raise ValueError("ROM pin manifest entry is not an object; cannot prove that no DEV ROM pin exists")
        config = pin.get("config") if isinstance(pin.get("config"), dict) else {}
        identity = " ".join(str(value) for value in
                            (pin.get("id"), pin.get("family"), config.get("builder"), config.get("variant"))
                            if value)
        if not identity:
            raise ValueError("ROM pin entry has no identity fields; cannot prove that it is not a DEV ROM pin")
        if DEV_PIN_NAME.search(identity) or any(token in identity.lower() for token in DEV_PIN_TOKENS):
            raise ValueError(f"ROM pin {identity!r} may describe a DEV ROM; the Nightly must not claim or update it "
                             "without an Owner decision")
    return {"manifest_sha256": _sha256(manifest),
            "status": "NOT_APPLICABLE: no approved pin names a DEV ROM"}


def release_gate():
    """Run the real release gate and require its documented refusal."""
    result = subprocess.run([sys.executable, str(ROOT / "tools/build_rom.py"), "--release-gate"],
                            cwd=ROOT, capture_output=True, text=True)
    message = (result.stderr or result.stdout).strip()
    if result.returncode != 3 or not message.startswith("BLOCKED:"):
        raise ValueError(f"release gate did not refuse as expected (exit {result.returncode}): {message}")
    return message


def record_fixture(current):
    decide(current, None)
    manifest = json.loads(Path("build/debug/manifest.json").read_text())
    if manifest["source_sha"] != current or manifest["working_tree_dirty"]:
        raise ValueError("artifact source does not match clean selected main commit")
    state = {"schema": SCHEMA, "source_ref": "main", "source_sha": current,
             "rom_sha256": manifest["rom_sha256"], "status": STATUS}
    Path("build/nightly-state.json").write_text(json.dumps(state, indent=2) + "\n")


def record_bios(build_dirs, current):
    if not build_dirs:
        raise ValueError("BIOS record requires at least one --build-dir")
    decide(current, None)
    roms, toolchains = [], []
    for directory in map(Path, build_dirs):
        manifests, pces = sorted(directory.glob("manifest.json")), sorted(directory.glob("*.pce"))
        if len(manifests) != 1 or len(pces) != 1:
            raise ValueError(f"{directory}: expected exactly one manifest.json and one *.pce")
        manifest = json.loads(manifests[0].read_text())
        profile, rom = manifest.get("profile"), pces[0]
        if profile not in BIOS_PROFILES:
            raise ValueError(f"{directory}: profile {profile!r} is not a BIOS Nightly target")
        if any(entry["profile"] == profile for entry in roms):
            raise ValueError(f"{directory}: duplicate profile {profile!r}")
        if directory.name != BIOS_PROFILE_DIRECTORIES[profile]:
            raise ValueError(f"{directory}: profile {profile!r} does not match its build directory")
        if manifest.get("source_sha") != current:
            raise ValueError(f"{directory}: manifest source does not match the selected main commit")
        if manifest.get("working_tree_dirty") is not False:
            raise ValueError(f"{directory}: manifest was built from an unclean tree")
        if manifest.get("status") != "development-diagnostic-not-compatible-bios":
            raise ValueError(f"{directory}: manifest is not a development diagnostic")
        if manifest.get("mode") != "debug":
            raise ValueError(f"{directory}: manifest mode is not debug")
        if manifest.get("abi") != "UNVERIFIED":
            raise ValueError(f"{directory}: ABI state is not UNVERIFIED")
        if manifest.get("release_eligible") is not False:
            raise ValueError(f"{directory}: release_eligible is not false")
        if manifest.get("rom_bytes") != BIOS_ROM_BYTES or rom.stat().st_size != BIOS_ROM_BYTES:
            raise ValueError(f"{directory}: ROM is not the expected {BIOS_ROM_BYTES} bytes")
        actual = _sha256(rom)
        if manifest.get("rom_sha256") != actual:
            raise ValueError(f"{directory}: ROM SHA-256 does not match its manifest")
        toolchains.append({"cc65_revision": manifest.get("cc65_revision"),
                           "tool_versions": manifest.get("tool_versions")})
        roms.append({"profile": profile, "rom": rom.as_posix(), "rom_sha256": actual,
                     "rom_bytes": rom.stat().st_size,
                     "published": profile in BIOS_PUBLISHED_PROFILES})
    if sorted(entry["profile"] for entry in roms) != sorted(BIOS_PROFILES):
        raise ValueError(f"expected profiles {BIOS_PROFILES}, got {[entry['profile'] for entry in roms]}")
    if any(toolchain != toolchains[0] for toolchain in toolchains):
        raise ValueError("toolchain differs between BIOS profiles")
    if not toolchains[0]["cc65_revision"] or not toolchains[0]["tool_versions"]:
        raise ValueError("toolchain is not recorded in the manifests")
    gate_message = release_gate()
    state = {"schema": BIOS_SCHEMA, "source_ref": "main", "source_sha": current,
             "status": BIOS_STATUS, "roms": roms, "abi": "UNVERIFIED",
             "release_eligible": False, "release_gate": "BLOCKED",
             "release_gate_message": gate_message, "toolchain": toolchains[0],
             "safety_inputs_sha256_audit": _safety_inputs(), "rom_pins": _pin_state(roms),
             "warning": BIOS_WARNING}
    output = Path("build") / BIOS.state_file
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(state, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=sorted(KINDS), default="fixture",
                        help="state family: fixture (HuCARD, default) or bios")
    parser.add_argument("command", choices=["plan", "record"])
    parser.add_argument("--build-dir", action="append", default=[],
                        help="BIOS record: a build output directory with one manifest.json and one *.pce")
    parser.add_argument("--source-sha",
                        help="exact main commit to record (defaults to SOURCE_SHA from the environment)")
    parser.add_argument("--ref",
                        help="trigger ref to require (only refs/heads/main is accepted when supplied)")
    parser.add_argument("--event-sha",
                        help="workflow event SHA that the checked-out HEAD must equal when supplied")
    args = parser.parse_args()
    kind = KINDS[args.kind]
    if args.ref is not None and os.environ.get("GITHUB_REF") not in (None, args.ref):
        raise ValueError(f"--ref {args.ref!r} disagrees with GITHUB_REF={os.environ['GITHUB_REF']!r}")
    if args.event_sha is not None and os.environ.get("GITHUB_SHA") not in (None, args.event_sha):
        raise ValueError(f"--event-sha {args.event_sha!r} disagrees with GITHUB_SHA={os.environ['GITHUB_SHA']!r}")
    if kind is BIOS and args.command == "plan" and (args.ref is None or args.event_sha is None):
        raise ValueError("BIOS plan requires --ref and --event-sha")
    if kind is BIOS and args.command == "record" and args.event_sha is None:
        raise ValueError("BIOS record requires --event-sha (the owning run SHA)")
    current = args.source_sha or os.environ["SOURCE_SHA"]
    if args.ref is not None and args.ref != "refs/heads/main":
        raise ValueError(f"Nightly runs only from refs/heads/main, not {args.ref!r}")
    if args.event_sha is not None and args.event_sha != current:
        raise ValueError(f"checked-out HEAD {current} does not match the workflow event SHA {args.event_sha}")
    if args.command == "plan":
        if kind is BIOS:
            verify_required_ci(os.environ["GITHUB_REPOSITORY"], current)
        baseline = find_baseline(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_RUN_ID"], kind)
        build = decide(current, baseline, kind)
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write(f"build={str(build).lower()}\nsource_sha={current}\n")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            summary.write(f"Main: `{current}`\n\nBuild: `{build}`. Baseline: "
                          f"`{baseline.get('source_sha') if baseline else 'none'}`\n")
    elif kind is BIOS:
        record_bios(args.build_dir, current)
    else:
        record_fixture(current)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"nightly: {error}") from error
