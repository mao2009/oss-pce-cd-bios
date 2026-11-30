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
if [[ ! -f "${DEPS_JSON}" ]]; then
    echo "setup-system-deps.sh: BLOCKED: missing ${DEPS_JSON}" >&2
    exit 1
fi
command -v python3 >/dev/null 2>&1 || { echo "setup-system-deps.sh: BLOCKED: python3 is required to read tools/system_deps.json" >&2; exit 1; }
command -v dpkg >/dev/null 2>&1 || { echo "setup-system-deps.sh: BLOCKED: dpkg is required to probe apt packages" >&2; exit 1; }

# Read-only: required package names, one per line (python3 so no jq dependency).
mapfile -t REQUIRED_PKGS < <(python3 - "${DEPS_JSON}" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
for entry in data["apt_packages"]:
    if entry.get("required"):
        print(entry["name"])
PY
)
mapfile -t OPTIONAL_PKGS < <(python3 - "${DEPS_JSON}" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
for entry in data["apt_packages"]:
    if not entry.get("required"):
        print(entry["name"])
PY
)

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
            apt-get update
            apt-get install -y -- "${missing[@]}"
        else
            command -v sudo >/dev/null 2>&1 || { echo "setup-system-deps.sh: BLOCKED: need root or sudo for apt-get" >&2; exit 1; }
            sudo apt-get update
            sudo apt-get install -y -- "${missing[@]}"
        fi
        ;;
esac
