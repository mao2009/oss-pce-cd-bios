#!/usr/bin/env bash
# Read-only environment doctor for the Linux x86_64 bootstrap host.
# Never mutates the system: no apt-get, no sudo, no repo writes. Compile probes
# use a mktemp tempdir that is always removed. Package expectations come from
# tools/system_deps.json (never duplicated here).
# Exit: 0 all required checks OK, 1 required checks missing, 2 unsupported OS.
set -u
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
DEPS_JSON="${ROOT}/tools/system_deps.json"

usage() {
    cat <<'EOF'
usage: doctor.sh [--check|--dry-run|--install|--help]

  --check    (default) read-only: probe host tools and report, exit 0/1/2
  --dry-run  same read-only probes, plus print the apt-get command that would fix gaps
  --install  read-only: report gaps and point at scripts/setup-system-deps.sh --install (never runs apt-get here)
  --help     print this message

Required (exit 1 when missing): Linux x86_64, python3 >= 3.10, gcc, g++, make,
curl, git, ar. Optional desktop/SDL items (pkg-config, cmake >= 3.16, sdl3/gl
modules, -lGL link, GUI display) are INFO only and never fail the gate.
Exit: 0 ok, 1 missing, 2 unsupported OS.
EOF
}

mode="--check"
for arg in "$@"; do
    case "${arg}" in
        --check|--dry-run|--install|--help) mode="${arg}" ;;
        *) echo "doctor.sh: unknown argument: ${arg}" >&2; usage >&2; exit 1 ;;
    esac
done
if [[ "${mode}" == "--help" ]]; then
    usage
    exit 0
fi

# Unsupported-OS gate first (exit 2), before any tool probing.
OS_NAME="$(uname -s)"
ARCH="$(uname -m)"
if [[ "${OS_NAME}" != "Linux" ]]; then
    echo "doctor.sh: UNSUPPORTED OS: ${OS_NAME} (supported bootstrap host: Linux x86_64)" >&2
    exit 2
fi
if [[ "${ARCH}" != "x86_64" ]]; then
    echo "doctor.sh: UNSUPPORTED ARCH: ${ARCH} (supported bootstrap host: Linux x86_64)" >&2
    exit 2
fi
echo "doctor.sh: host: ${OS_NAME} ${ARCH}"

missing=()
info_missing=()

note_ok() { echo "doctor.sh: OK: $1"; }
note_missing() { echo "doctor.sh: MISSING: $1" >&2; missing+=("$1"); }
note_info() { echo "doctor.sh: INFO: optional: $1"; info_missing+=("$1"); }

version_ge() {
    # version_ge HAVE MIN -> true when HAVE >= MIN (numeric dotted, via sort -V).
    [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n 1)" == "$2" ]]
}

probe_present() {
    # probe_present LABEL CMD... -> records OK (with first version line) or MISSING.
    local label="$1"
    shift
    if ! command -v "$1" >/dev/null 2>&1; then
        note_missing "${label} (command not found: $1)"
        return 1
    fi
    local line
    line="$("$@" 2>&1 | head -n 1)" || line=""
    if [[ -n "${line}" ]]; then
        note_ok "${label}: ${line}"
    else
        note_ok "${label} present"
    fi
    return 0
}

# --- Required: python3 >= 3.10 ---
if command -v python3 >/dev/null 2>&1; then
    PY_VER="$(python3 --version 2>&1 | awk '{print $2}')"
    if [[ -n "${PY_VER}" ]] && version_ge "${PY_VER}" "3.10"; then
        note_ok "python3 ${PY_VER} (>= 3.10)"
    else
        note_missing "python3 >= 3.10 (found: ${PY_VER:-unknown})"
    fi
else
    note_missing "python3 >= 3.10 (command not found: python3)"
fi

# --- Required: toolchain / fetch tools (presence + version line) ---
probe_present "gcc" gcc --version || true
probe_present "g++" g++ --version || true
probe_present "make" make --version || true
probe_present "curl" curl --version || true
probe_present "git" git --version || true
probe_present "ar (binutils)" ar --version || true

# --- Optional: pkg-config / cmake (version lines, INFO only) ---
if command -v pkg-config >/dev/null 2>&1; then
    note_ok "pkg-config $(pkg-config --version 2>/dev/null || echo present)"
else
    note_info "pkg-config absent (desktop/SDL probes skipped)"
fi
if command -v cmake >/dev/null 2>&1; then
    CMAKE_VER="$(cmake --version 2>/dev/null | head -n 1 | awk '{print $3}')"
    if [[ -n "${CMAKE_VER}" ]] && version_ge "${CMAKE_VER}" "3.16"; then
        note_ok "cmake ${CMAKE_VER} (>= 3.16 preferred; 3.28.3 verified)"
    else
        note_info "cmake version below 3.16 preferred floor (found: ${CMAKE_VER:-unknown})"
    fi
else
    note_info "cmake absent (user-space fallback only if absent; see docs/development-environment.md)"
fi

# --- pkg-config module probes (optional, INFO only) ---
if command -v pkg-config >/dev/null 2>&1; then
    if pkg-config --exists sdl3 2>/dev/null; then
        note_ok "pkg-config module sdl3: $(pkg-config --modversion sdl3 2>/dev/null)"
    else
        note_info "pkg-config module sdl3 absent (desktop build unavailable)"
    fi
    if pkg-config --exists gl 2>/dev/null; then
        note_ok "pkg-config module gl: $(pkg-config --modversion gl 2>/dev/null)"
    else
        note_info "pkg-config module gl absent"
    fi
else
    note_info "pkg-config module probes skipped (no pkg-config)"
fi

# --- Trivial libGL link probe in an isolated tempdir (optional, INFO only) ---
# R17-3: mktemp failure or an unverifiable tempdir SKIPs this optional probe
# (warning only, never a gate or a write outside the verified owned dir).
if command -v gcc >/dev/null 2>&1; then
    TMPDIR_PROBE=""
    if ! TMPDIR_PROBE="$(mktemp -d 2>/dev/null)"; then
        note_info "-lGL link probe skipped (mktemp failed)"
    else
        _doctor_tmp_ok=0
        _doctor_tmp_base="${TMPDIR:-/tmp}"
        if [[ -n "${TMPDIR_PROBE}" && -d "${TMPDIR_PROBE}" && -w "${TMPDIR_PROBE}" ]]; then
            case "${TMPDIR_PROBE}" in
                "${_doctor_tmp_base%/}"/*) _doctor_tmp_ok=1 ;;
            esac
            if [[ ${_doctor_tmp_ok} -eq 0 ]]; then
                case "${TMPDIR_PROBE}" in
                    /tmp/*) _doctor_tmp_ok=1 ;;
                esac
            fi
        fi
        if [[ ${_doctor_tmp_ok} -ne 1 ]]; then
            note_info "-lGL link probe skipped (unverifiable tempdir)"
        else
            trap 'rm -rf -- "${TMPDIR_PROBE:-}"' EXIT
            printf 'int main(void){return 0;}\n' > "${TMPDIR_PROBE}/t.c"
            if gcc "${TMPDIR_PROBE}/t.c" -lGL -o "${TMPDIR_PROBE}/t" >/dev/null 2>&1; then
                note_ok "-lGL link probe passed"
            else
                note_info "-lGL link probe failed (libgl1-mesa-dev likely absent; desktop link stays BLOCKED)"
            fi
            rm -rf -- "${TMPDIR_PROBE}"
            trap - EXIT
        fi
        unset _doctor_tmp_ok _doctor_tmp_base
    fi
    unset TMPDIR_PROBE
else
    note_info "-lGL link probe skipped (no gcc)"
fi

# --- SDL3 compile probe (optional, INFO only) ---
if command -v pkg-config >/dev/null 2>&1 && command -v gcc >/dev/null 2>&1 \
    && pkg-config --exists sdl3 2>/dev/null; then
    TMPDIR_SDL=""
    if ! TMPDIR_SDL="$(mktemp -d 2>/dev/null)"; then
        note_info "sdl3 compile probe skipped (mktemp failed)"
    else
        _doctor_tmp_ok=0
        _doctor_tmp_base="${TMPDIR:-/tmp}"
        if [[ -n "${TMPDIR_SDL}" && -d "${TMPDIR_SDL}" && -w "${TMPDIR_SDL}" ]]; then
            case "${TMPDIR_SDL}" in
                "${_doctor_tmp_base%/}"/*) _doctor_tmp_ok=1 ;;
            esac
            if [[ ${_doctor_tmp_ok} -eq 0 ]]; then
                case "${TMPDIR_SDL}" in
                    /tmp/*) _doctor_tmp_ok=1 ;;
                esac
            fi
        fi
        if [[ ${_doctor_tmp_ok} -ne 1 ]]; then
            note_info "sdl3 compile probe skipped (unverifiable tempdir)"
        else
            trap 'rm -rf -- "${TMPDIR_SDL:-}"' EXIT
            printf '#include <SDL3/SDL.h>\nint main(void){return 0;}\n' > "${TMPDIR_SDL}/s.c"
            # shellcheck disable=SC2046
            if gcc "${TMPDIR_SDL}/s.c" -o "${TMPDIR_SDL}/s" $(pkg-config --cflags --libs sdl3) >/dev/null 2>&1; then
                note_ok "sdl3 compile probe passed"
            else
                note_info "sdl3 compile probe failed (headers/libs incomplete)"
            fi
            rm -rf -- "${TMPDIR_SDL}"
            trap - EXIT
        fi
        unset _doctor_tmp_ok _doctor_tmp_base
    fi
    unset TMPDIR_SDL
else
    note_info "sdl3 compile probe skipped (needs gcc + pkg-config sdl3)"
fi

# --- GUI feasibility (informational only, never a gate) ---
if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
    note_ok "GUI feasible (DISPLAY='${DISPLAY:-}' WAYLAND_DISPLAY='${WAYLAND_DISPLAY:-}')"
else
    echo "doctor.sh: INFO: headless (no DISPLAY/WAYLAND_DISPLAY); GUI/MCP runtime not feasible here"
fi

# --- Required apt packages from the single source of truth (read-only dpkg probe) ---
# R17-2: the SSOT read is required (missing/unreadable/invalid fails the gate);
# optional desktop probes above stay INFO-only. The python producer exit code
# is checked and the schema validated; any failure fails closed.
if [[ ! -f "${DEPS_JSON}" ]]; then
    note_missing "tools/system_deps.json (required single source not found: ${DEPS_JSON})"
elif ! command -v python3 >/dev/null 2>&1; then
    note_missing "tools/system_deps.json probe (command not found: python3)"
elif ! command -v dpkg >/dev/null 2>&1; then
    note_missing "tools/system_deps.json probe (command not found: dpkg)"
else
    DEPS_REQ_TMP=""
    if ! DEPS_REQ_TMP="$(mktemp 2>/dev/null)"; then
        note_missing "tools/system_deps.json probe (mktemp failed)"
    else
        trap 'rm -f "${DEPS_REQ_TMP:-}"' EXIT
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
            note_missing "tools/system_deps.json unreadable or schema mismatch (expected schema 1 with apt_packages name/required entries)"
        else
            mapfile -t REQUIRED_PKGS < "${DEPS_REQ_TMP}"
            # R18-2: zero required entries is a config error, not a pass.
            if [[ ${#REQUIRED_PKGS[@]} -eq 0 ]]; then
                note_missing "tools/system_deps.json lists no required entries (refusing empty pass)"
            else
            for pkg in ${REQUIRED_PKGS[@]+"${REQUIRED_PKGS[@]}"}; do
                if ! dpkg -s "${pkg}" 2>/dev/null | grep -q '^Status: install ok installed$'; then
                    note_missing "apt package ${pkg} (see tools/system_deps.json)"
                fi
            done
            fi
        fi
        rm -f "${DEPS_REQ_TMP}"
        trap - EXIT
    fi
    unset DEPS_REQ_TMP
fi

# --- Verdict ---
if [[ ${#missing[@]} -gt 0 ]]; then
    echo "doctor.sh: RESULT: ${#missing[@]} required check(s) missing:" >&2
    for item in "${missing[@]}"; do
        echo "doctor.sh:   - ${item}" >&2
    done
    if [[ "${mode}" == "--dry-run" || "${mode}" == "--install" ]]; then
        echo "doctor.sh: fix with: bash scripts/setup-system-deps.sh --install (runs apt-get; needs root/sudo)"
        echo "doctor.sh: preview with: bash scripts/setup-system-deps.sh --dry-run"
    fi
    exit 1
fi
if [[ "${mode}" == "--dry-run" ]]; then
    echo "doctor.sh: DRY-RUN: satisfied, no apt-get needed."
fi
if [[ "${mode}" == "--install" ]]; then
    echo "doctor.sh: nothing to install (all required checks OK); this script never runs apt-get."
fi
echo "doctor.sh: RESULT: OK: all required checks satisfied."
exit 0
