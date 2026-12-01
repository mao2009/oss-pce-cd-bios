#!/usr/bin/env bash
# System dependency installer for the Linux x86_64 bootstrap host.
# Single source of truth: tools/system_deps.json (never duplicate the list here).
# Modes: --check (default, read-only), --dry-run (print only), --install (apt-get),
# --help. Only --install mutates the system (via apt-get); every other mode is read-only.
set -u
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
DEPS_JSON="${ROOT}/tools/system_deps.json"

usage() {
    cat <<'EOF'
usage: setup-system-deps.sh [--check|--dry-run|--install|--help]

  --check    (default) read-only: report missing required apt packages, exit 0/1
  --dry-run  print the apt-get command --install would run, change nothing
  --install  run apt-get to install missing required packages (only mutating mode)
  --help     print this message

Package list source: tools/system_deps.json ("required": true entries only).
Optional desktop/SDL packages are reported as INFO and never installed here.
Exit: 0 satisfied, 1 missing/error, 2 unsupported OS.
EOF
}

mode="--check"
for arg in "$@"; do
    case "${arg}" in
        --check|--dry-run|--install|--help) mode="${arg}" ;;
        *) echo "setup-system-deps.sh: unknown argument: ${arg}" >&2; usage >&2; exit 1 ;;
    esac
done
if [[ "${mode}" == "--help" ]]; then
    usage
    exit 0
fi

if [[ "$(uname -s)" != "Linux" ]]; then
    echo "setup-system-deps.sh: BLOCKED: supported bootstrap host is Linux (got: $(uname -s))" >&2
    exit 2
fi
if [[ "$(uname -m)" != "x86_64" ]]; then
    echo "setup-system-deps.sh: BLOCKED: unsupported arch: $(uname -m) (supported bootstrap host: Linux x86_64)" >&2
    exit 2
fi
if [[ ! -f "${DEPS_JSON}" ]]; then
    echo "setup-system-deps.sh: BLOCKED: missing ${DEPS_JSON}" >&2
    exit 1
fi
command -v python3 >/dev/null 2>&1 || { echo "setup-system-deps.sh: BLOCKED: python3 is required to read tools/system_deps.json" >&2; exit 1; }
command -v dpkg >/dev/null 2>&1 || { echo "setup-system-deps.sh: BLOCKED: dpkg is required to probe apt packages" >&2; exit 1; }

# Read-only: required/optional package names via guarded temp capture
# (python3 so no jq dependency). R17-2: the python producer exit code is
# checked and the JSON schema validated; any failure fails closed (exit 1,
# never an empty-array proceed).
DEPS_TMP=""
if ! DEPS_TMP="$(mktemp 2>/dev/null)"; then
    echo "setup-system-deps.sh: BLOCKED: mktemp failed (cannot stage package list)" >&2
    exit 1
fi
DEPS_REQ_TMP="${DEPS_TMP}.req"
DEPS_OPT_TMP="${DEPS_TMP}.opt"
trap 'rm -f "${DEPS_TMP:-}" "${DEPS_TMP:-}.req" "${DEPS_TMP:-}.opt"' EXIT
if ! python3 - "${DEPS_JSON}" >"${DEPS_REQ_TMP}" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
if data.get("schema") != 1:
    sys.exit(2)
pkgs = data.get("apt_packages")
if not isinstance(pkgs, list):
    sys.exit(2)
for entry in pkgs:
    if not isinstance(entry, dict):
        sys.exit(2)
    if not isinstance(entry.get("name"), str) or not entry["name"]:
        sys.exit(2)
    if not isinstance(entry.get("required"), bool):
        sys.exit(2)
for entry in pkgs:
    if entry.get("required"):
        print(entry["name"])
PY
then
    echo "setup-system-deps.sh: BLOCKED: failed to read ${DEPS_JSON} (invalid JSON or schema mismatch)" >&2
    exit 1
fi
if ! python3 - "${DEPS_JSON}" >"${DEPS_OPT_TMP}" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
if data.get("schema") != 1:
    sys.exit(2)
pkgs = data.get("apt_packages")
if not isinstance(pkgs, list):
    sys.exit(2)
for entry in pkgs:
    if not isinstance(entry, dict):
        sys.exit(2)
    if not isinstance(entry.get("name"), str) or not entry["name"]:
        sys.exit(2)
    if not isinstance(entry.get("required"), bool):
        sys.exit(2)
for entry in pkgs:
    if not entry.get("required"):
        print(entry["name"])
PY
then
    echo "setup-system-deps.sh: BLOCKED: failed to read ${DEPS_JSON} (invalid JSON or schema mismatch)" >&2
    exit 1
fi
mapfile -t REQUIRED_PKGS < "${DEPS_REQ_TMP}"
mapfile -t OPTIONAL_PKGS < "${DEPS_OPT_TMP}"
# R18-2: zero required entries is a config error, not a pass. Fail closed
# here, before any dpkg probe loop or apt-get path below.
if [[ ${#REQUIRED_PKGS[@]} -eq 0 ]]; then
    echo "setup-system-deps.sh: BLOCKED: ${DEPS_JSON} lists no required entries (refusing empty pass)" >&2
    exit 1
fi
rm -f "${DEPS_TMP}" "${DEPS_REQ_TMP}" "${DEPS_OPT_TMP}"
trap - EXIT

is_installed() {
    dpkg -s "$1" 2>/dev/null | grep -q '^Status: install ok installed$'
}

missing=()
for pkg in ${REQUIRED_PKGS[@]+"${REQUIRED_PKGS[@]}"}; do
    if ! is_installed "${pkg}"; then
        missing+=("${pkg}")
    fi
done

optional_missing=()
for pkg in ${OPTIONAL_PKGS[@]+"${OPTIONAL_PKGS[@]}"}; do
    if ! is_installed "${pkg}"; then
        optional_missing+=("${pkg}")
    fi
done

case "${mode}" in
    --check)
        if [[ ${#missing[@]} -eq 0 ]]; then
            echo "setup-system-deps.sh: OK: all required system packages installed."
        else
            echo "setup-system-deps.sh: MISSING required packages: ${missing[*]}" >&2
            echo "setup-system-deps.sh: run: bash scripts/setup-system-deps.sh --install" >&2
        fi
        if [[ ${#optional_missing[@]} -gt 0 ]]; then
            echo "setup-system-deps.sh: INFO: optional desktop/SDL packages absent: ${optional_missing[*]}"
        fi
        [[ ${#missing[@]} -eq 0 ]]
        ;;
    --dry-run)
        if [[ ${#missing[@]} -eq 0 ]]; then
            echo "setup-system-deps.sh: DRY-RUN: satisfied, no apt-get needed."
        else
            echo "setup-system-deps.sh: DRY-RUN: would run:"
            echo "  sudo apt-get update"
            printf '  sudo apt-get install -y'
            printf ' %q' "${missing[@]}"
            printf '\n'
        fi
        if [[ ${#optional_missing[@]} -gt 0 ]]; then
            echo "setup-system-deps.sh: INFO: optional desktop/SDL packages absent (not installed by --install): ${optional_missing[*]}"
        fi
        [[ ${#missing[@]} -eq 0 ]]
        ;;
    --install)
        if [[ ${#missing[@]} -eq 0 ]]; then
            echo "setup-system-deps.sh: OK: all required system packages installed (nothing to do)."
            exit 0
        fi
        echo "setup-system-deps.sh: installing missing required packages: ${missing[*]}"
        if [[ "$(id -u)" -eq 0 ]]; then
            if ! apt-get update; then
                echo "setup-system-deps.sh: ERROR: apt-get update failed; not running install" >&2
                exit 1
            fi
            apt-get install -y -- "${missing[@]}"
        else
            command -v sudo >/dev/null 2>&1 || { echo "setup-system-deps.sh: BLOCKED: need root or sudo for apt-get" >&2; exit 1; }
            if ! sudo apt-get update; then
                echo "setup-system-deps.sh: ERROR: sudo apt-get update failed; not running install" >&2
                exit 1
            fi
            sudo apt-get install -y -- "${missing[@]}"
        fi
        ;;
esac
