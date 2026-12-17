"""Compare main HEAD to success-only artifacts; skip-only runs have no baseline.

Two independent state kinds share this planner: the original HuCARD fixture
Nightly (the default, byte-compatible with its historical state) and the BIOS
DEV Nightly. Each kind has its own artifact name, state file, workflow path and
schema, so one Nightly can never use the other's success marker.
"""
import argparse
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
BIOS_ROM_BYTES = 256 * 1024
BIOS_WARNING = (
    "EXPERIMENTAL DEVELOPMENT ROM - NOT A RELEASE. Not a compatible System Card "
    "BIOS. ABI UNVERIFIED, release_eligible=false, reference JSR gate BLOCKED. "
    "No proprietary firmware, commercial ROM or disc data is included.")
SHA40 = re.compile(r"[0-9a-f]{40}")
SHA64 = re.compile(r"[0-9a-f]{64}")


class Kind:
    """The identity of one Nightly state family."""

    def __init__(self, label, schema, status, state_artifact, state_file, workflow_path):
        self.label = label
        self.schema = schema
        self.status = status
        self.state_artifact = state_artifact
        self.state_file = state_file
        self.workflow_path = workflow_path


FIXTURE = Kind("fixture", SCHEMA, STATUS, "nightly-success-state", "nightly-state.json",
               ".github/workflows/nightly.yml")
BIOS = Kind("bios", BIOS_SCHEMA, BIOS_STATUS, "nightly-bios-success-state", "nightly-bios-state.json",
            ".github/workflows/nightly-bios.yml")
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
        if _validator(kind)(baseline) and baseline["source_sha"] == run.get("head_sha"):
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
    args = parser.parse_args()
    kind = KINDS[args.kind]
    current = args.source_sha or os.environ["SOURCE_SHA"]
    if args.command == "plan":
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
