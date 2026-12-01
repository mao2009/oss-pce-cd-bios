#!/bin/bash
# User-space desktop/MCP dependency fetch for Issue #915 live validation.
# No sudo, no system-wide install, no repo writes outside the build trees it
# creates under $PREFIX (default /tmp/pce-desktop). Every failure exits
# non-zero with a BLOCKED: reason (missing host tool, download failure, SDL
# configure/build/install failure). A PASS here (prints DESKTOP-DEPS-READY)
# means cmake+SDL3 are available user-space; the actual Geargrafx desktop
# build still runs via scripts/setup-geargrafx.sh --desktop (repo-documented
# path) with PKG_CONFIG_PATH/LD_LIBRARY_PATH exported.
#
# SDL pin: docs/emulator-geargrafx.md canonical is release-3.2.28
# (git rev 7f3ae3d57459e59943a4ecfefc8f6277ec6bf540). SDL_VERSION defaults to
# 3.2.28 to match that pin. Override SDL_VERSION only to reproduce an older
# local prefix (e.g. 3.2.10); a non-canonical value is a recorded deviation.
#
# R17-4 provenance contract: the READY line always prints the ACTUAL
# pkg-config-verified SDL3 version, never the requested value blindly. A
# successful run records `$PREFIX/.verified-sdl3` (version+rev); a later run
# reuses the prefix only when that marker matches the requested SDL_VERSION
# (and the canonical rev when the canonical version is requested), otherwise
# it fails closed unless `--allow-clobber` (or FETCH_DESKTOP_ALLOW_CLOBBER=1)
# explicitly permits a rebuild. A version mismatch never prints READY.
#
# Intentional non-canonical deviations from the docs/emulator-geargrafx.md
# committed git-clone procedure (recorded here, not hidden): this script
# fetches the release tarball (no git checkout, so no rev-parse pin check is
# possible on this path), configures SDL3 with the headless OFF pins below
# instead of the doc's plain `-DSDL_TESTS=OFF -DSDL_EXAMPLES=OFF`, installs
# into the user-space $PREFIX instead of /tmp/pce-sdl3-install, and falls
# back to a user-space CMake when the host CMake is absent. The canonical
# pin (release-3.2.28 / rev 7f3ae3d57459e59943a4ecfefc8f6277ec6bf540) is
# unchanged; only the fetch mechanics differ, and any SDL_VERSION override
# is an additional recorded deviation.
#
# Headless SDL configure (no X11/Wayland dev packages required): the exact
# flags below follow SDL docs/README-cmake.md ("CMake fails to build without
# X11 or Wayland support": add -DSDL_UNIX_CONSOLE_BUILD=ON when windows are
# not needed). The explicit OFF pins keep the build host-independent (a prior
# local prefix auto-enabled OPENGLES from host EGL); dummy video/audio/camera
# and offscreen stay at SDL defaults (ON). Headless MCP needs no video backend
# at runtime (Geargrafx calls SDL_Init(0)) but still needs SDL3 headers/lib
# at build time.
#
# Known follow-on requirement (not resolved here): the Geargrafx desktop
# Linux Makefile links `-lGL`, which needs the libgl1-mesa-dev symlink
# (repo-documented sudo prerequisite). This script probes for it and prints a
# NOTE-BLOCKED-RISK line when absent; setup-geargrafx.sh --desktop is then
# expected to fail closed at the link step until the owner installs it.
# Observed wave14 (2026-11-30): all desktop sources compiled against the
# user-space SDL3 above, then the final link
# `g++ -o geargrafx ... -lGL -ldl -latomic $(pkg-config --libs sdl3)`
# failed with `/usr/bin/ld: cannot find -lGL` (Makefile.common:95).
# Owner action required: `sudo apt-get install libgl1-mesa-dev`
# (one entry of the docs/emulator-geargrafx.md prerequisite list).
set -u
PREFIX="${PREFIX:-/tmp/pce-desktop}"
SDL_VERSION="${SDL_VERSION:-3.2.28}"
CMAKE_VERSION="${CMAKE_VERSION:-3.30.5}"
BUILD_TIMEOUT="${BUILD_TIMEOUT:-1500}"
# Wave-8 P1: version allowlist — strict X.Y.Z before any mkdir/curl.
# Rejects traversal (../, /) and flag-injection spellings that would
# otherwise escape the -o tarball path or the source-dir name.
if [[ ! "$SDL_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then echo "BLOCKED: refusing non-allowlisted SDL_VERSION '$SDL_VERSION' (want X.Y.Z)" >&2; exit 1; fi
if [[ ! "$CMAKE_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then echo "BLOCKED: refusing non-allowlisted CMAKE_VERSION '$CMAKE_VERSION' (want X.Y.Z)" >&2; exit 1; fi
CANONICAL_SDL_VERSION="3.2.28"
CANONICAL_SDL_REV="7f3ae3d57459e59943a4ecfefc8f6277ec6bf540"
ALLOW_CLOBBER="${FETCH_DESKTOP_ALLOW_CLOBBER:-0}"
for _arg in "$@"; do
    case "$_arg" in
        --allow-clobber) ALLOW_CLOBBER=1 ;;
        -h|--help)
            echo "usage: fetch-desktop-deps-userspace.sh [--allow-clobber]" >&2
            echo "  PREFIX must be absolute; default /tmp/pce-desktop" >&2
            echo "  use a dedicated PREFIX per session; single writer per PREFIX" >&2
            echo "  do not rebuild while a PREFIX is in use; do not share /tmp/pce-desktop across parallel sessions" >&2
            exit 0 ;;
        *) echo "BLOCKED: unknown argument: $_arg" >&2; exit 2 ;;
    esac
done
# Exact headless flags, printed at configure time for the build record.
SDL_HEADLESS_FLAGS=(-DSDL_UNIX_CONSOLE_BUILD=ON -DSDL_X11=OFF -DSDL_WAYLAND=OFF -DSDL_OPENGL=OFF -DSDL_OPENGLES=OFF)
# R18-1 physical-path root refusal + R18-3 marker/prefix strictness helpers.
# All writes stay under PREFIX; every expansion below is quoted (whitespace-safe).
_canon_path() {
    if command -v readlink >/dev/null 2>&1 && readlink -f "/" >/dev/null 2>&1; then
        readlink -f "$1" 2>/dev/null || printf '%s' "$1"
    else
        printf '%s' "$1"
    fi
}
_prefix_is_under() {
    _pi_cand="$(_canon_path "$1")"
    _pi_pre="$2"
    case "$_pi_cand" in
        "$_pi_pre"/*|"$_pi_pre") return 0 ;;
        *) return 1 ;;
    esac
}
# All writes stay under PREFIX: refuse a relative PREFIX outright,
# refuse traversal spellings containing /../ or /./ before any mkdir,
# and refuse the filesystem root (writing tarballs/build output to /).
case "$PREFIX" in
    */../*|*/./*|*/..|*/.) echo "BLOCKED: refusing traversal PREFIX '$PREFIX'" >&2; exit 1 ;;
esac
# Wave-8 P1 spelling canonicalization: loop-strip trailing slashes and
# collapse leading // (while-case) so the PHYS comparison below is exact.
while :; do
    case "$PREFIX" in
        "/") break ;;
        //*) PREFIX="${PREFIX#/}"; continue ;;
        */) PREFIX="${PREFIX%/}"; continue ;;
        *) break ;;
    esac
done
case "$PREFIX" in
    /) echo "BLOCKED: refusing filesystem-root PREFIX '/'" >&2; exit 1 ;;
    /*) ;;
    *) echo "BLOCKED: PREFIX must be absolute (got '$PREFIX')" >&2; exit 1 ;;
esac
# R18-1: refuse a symlink PREFIX outright (e.g. a link spelling of /).
if [ -L "$PREFIX" ]; then echo "BLOCKED: refusing symlink PREFIX '$PREFIX'" >&2; exit 1; fi
# R19-3: pre-mkdir ancestor walk — lstat every lexical ancestor from PREFIX
# upward before creating anything; refuse symlink/non-directory ancestors
# with BLOCKED (no mkdir yet). Keeps the post-mkdir physical recheck below.
# Whitespace-safe: every expansion is quoted.
_R19_WALK="$PREFIX"
while :; do
    if [ -L "$_R19_WALK" ]; then echo "BLOCKED: refusing symlink ancestor '$_R19_WALK' for PREFIX '$PREFIX'" >&2; exit 1; fi
    if [ -e "$_R19_WALK" ] && [ ! -d "$_R19_WALK" ]; then echo "BLOCKED: refusing non-directory ancestor '$_R19_WALK' for PREFIX '$PREFIX'" >&2; exit 1; fi
    if [ "$_R19_WALK" = "/" ]; then break; fi
    _R19_PARENT="$(dirname "$_R19_WALK")"
    if [ "$_R19_PARENT" = "$_R19_WALK" ]; then break; fi
    _R19_WALK="$_R19_PARENT"
done
mkdir -p "$PREFIX" || { echo "BLOCKED: cannot create PREFIX $PREFIX" >&2; exit 1; }
cd "$PREFIX" || { echo "BLOCKED: cannot cd to PREFIX $PREFIX" >&2; exit 1; }
_CUR_PWD="$(pwd)" || { echo "BLOCKED: pwd failed in PREFIX $PREFIX" >&2; exit 1; }
[ "$_CUR_PWD" = "$PREFIX" ] || { echo "BLOCKED: PREFIX pwd mismatch (at '$_CUR_PWD', want '$PREFIX'); refusing to proceed in caller CWD" >&2; exit 1; }
# R18-1: refuse the physical filesystem root (catches //, /./, symlink spellings
# whose logical $PREFIX spelling passed the checks above).
_PHYSICAL_PWD="$(pwd -P)" || { echo "BLOCKED: pwd -P failed in PREFIX $PREFIX" >&2; exit 1; }
[ "$_PHYSICAL_PWD" != "/" ] || { echo "BLOCKED: refusing filesystem-root PREFIX '$PREFIX' (physical path is /)" >&2; exit 1; }
# Wave-8 P1: physical==logical-canonical — the normalized PREFIX spelling
# must equal the physical CWD. Catches symlink-final, symlink-parent, and
# residual // spellings while allowing plain absolute + whitespace paths.
[ "$_PHYSICAL_PWD" = "$PREFIX" ] || { echo "BLOCKED: refusing non-canonical PREFIX '$PREFIX' (physical path is '$_PHYSICAL_PWD')" >&2; exit 1; }
_CANON_PREFIX="$(_canon_path "$PREFIX")"
if [ "$_CANON_PREFIX" != "/" ]; then _CANON_PREFIX="${_CANON_PREFIX%/}"; fi
# R19-2/R20-2: shared post-verify — the resolved sdl3.pc and its libdir
# must BOTH resolve non-empty under PREFIX and the pkg-config version must
# match SDL_VERSION. An empty/failed --path or --variable=libdir answer is
# BLOCKED (no READY, no marker write). Used BOTH on the reuse path and
# after install on the build path (before marker write + READY).
_r19_verify_resolved_sdl3() {
    _R19_V_VER="$(pkg-config --modversion sdl3 2>/dev/null)" || { echo "BLOCKED: SDL3 version query failed; refusing READY" >&2; return 1; }
    if [ -z "${_R19_V_VER:-}" ]; then
        echo "BLOCKED: SDL3 version query failed or empty; refusing READY" >&2
        return 1
    fi
    if [ "$_R19_V_VER" != "$SDL_VERSION" ]; then
        echo "BLOCKED: SDL3 version mismatch (pkg-config reports '$_R19_V_VER', requested '$SDL_VERSION'); refusing READY" >&2
        return 1
    fi
    _R19_V_PC="$(pkg-config --path sdl3 2>/dev/null)" || { echo "BLOCKED: cannot verify SDL3 under PREFIX $PREFIX (pkg-config --path sdl3 failed); refusing READY" >&2; return 1; }
    _R19_V_LIBDIR="$(pkg-config --variable=libdir sdl3 2>/dev/null)" || { echo "BLOCKED: cannot verify SDL3 under PREFIX $PREFIX (pkg-config --variable=libdir sdl3 failed); refusing READY" >&2; return 1; }
    if [ -z "${_R19_V_PC:-}" ]; then
        echo "BLOCKED: cannot verify SDL3 under PREFIX $PREFIX (pkg-config --path sdl3 empty or failed); refusing READY" >&2
        return 1
    fi
    if ! _prefix_is_under "$_R19_V_PC" "$_CANON_PREFIX"; then
        echo "BLOCKED: resolved sdl3.pc '$_R19_V_PC' is outside PREFIX $PREFIX; pass --allow-clobber to rebuild" >&2
        return 1
    fi
    if [ -z "${_R19_V_LIBDIR:-}" ]; then
        echo "BLOCKED: cannot verify SDL3 under PREFIX $PREFIX (pkg-config --variable=libdir sdl3 empty or failed); refusing READY" >&2
        return 1
    fi
    if ! _prefix_is_under "$_R19_V_LIBDIR" "$_CANON_PREFIX"; then
        echo "BLOCKED: resolved sdl3 libdir '$_R19_V_LIBDIR' is outside PREFIX $PREFIX; pass --allow-clobber to rebuild" >&2
        return 1
    fi
    return 0
}
# Wave-8 P1: pre-seeded child symlink guards — refuse symlinked build inputs
# before any curl/tar/cmake use (CWD is already $PREFIX here).
# Note: GNU tar by default strips leading / from member names (no -P flag
# is passed anywhere in this script), so archives cannot plant absolute
# paths; these guards close the pre-seeded-symlink vector where curl -o,
# tar extraction, or cmake -B would otherwise follow a planted link.
if [ -L "build-sdl" ]; then echo "BLOCKED: refusing symlinked build-sdl in PREFIX '$PREFIX'" >&2; exit 1; fi
if [ -L "SDL3-$SDL_VERSION" ]; then echo "BLOCKED: refusing symlinked SDL3-$SDL_VERSION in PREFIX '$PREFIX'" >&2; exit 1; fi
if [ -L "SDL3-$SDL_VERSION.tar.gz" ]; then echo "BLOCKED: refusing symlinked SDL3-$SDL_VERSION.tar.gz in PREFIX '$PREFIX'" >&2; exit 1; fi
if [ -L "cmake-$CMAKE_VERSION.tar.gz" ]; then echo "BLOCKED: refusing symlinked cmake-$CMAKE_VERSION.tar.gz in PREFIX '$PREFIX'" >&2; exit 1; fi

need() { command -v "$1" >/dev/null 2>&1 || { echo "BLOCKED: missing host tool: $1" >&2; exit 1; }; }
need curl; need make; need gcc; need g++; need timeout
[ "$(uname -s)" = "Linux" ] || { echo "BLOCKED: Linux x86_64 bootstrap host required" >&2; exit 1; }

if ! command -v cmake >/dev/null 2>&1; then
    echo "fetching cmake $CMAKE_VERSION ..."
    timeout 900 curl -fsSL --connect-timeout 15 --max-time 850 -o "cmake-$CMAKE_VERSION.tar.gz" \
      "https://github.com/Kitware/CMake/releases/download/v$CMAKE_VERSION/cmake-$CMAKE_VERSION-linux-x86_64.tar.gz" \
      || { echo "BLOCKED: cmake download failed" >&2; exit 1; }
    tar xzf "cmake-$CMAKE_VERSION.tar.gz" \
      || { echo "BLOCKED: cmake archive extraction failed" >&2; exit 1; }
    export PATH="$PREFIX/cmake-$CMAKE_VERSION-linux-x86_64/bin:$PATH"
fi
command -v cmake >/dev/null 2>&1 || { echo "BLOCKED: cmake unavailable" >&2; exit 1; }

export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig:$PREFIX/lib64/pkgconfig:${PKG_CONFIG_PATH:-}"
export LD_LIBRARY_PATH="$PREFIX/lib:$PREFIX/lib64:${LD_LIBRARY_PATH:-}"
MARKER="$PREFIX/.verified-sdl3"
MARKER_VERSION=""
MARKER_REV=""
# R19-1: marker type safety — lstat before ANY read. A symlink, hardlink
# (nlink>1), or non-regular file is BLOCKED with exit 1; --allow-clobber
# does NOT override this (the unsafe marker must be removed by the owner
# first). This check runs before any sed/read so a FIFO can never block.
if [ -L "$MARKER" ]; then echo "BLOCKED: refusing symlink marker '$MARKER' (owner must remove it first)" >&2; exit 1; fi
if [ -e "$MARKER" ]; then
    if [ ! -f "$MARKER" ]; then echo "BLOCKED: refusing non-regular marker '$MARKER' (owner must remove it first)" >&2; exit 1; fi
    if command -v stat >/dev/null 2>&1; then
        _MARKER_NLINK="$(stat -c %h "$MARKER" 2>/dev/null || echo unknown)"
        if [ "$_MARKER_NLINK" = "unknown" ]; then echo "BLOCKED: cannot stat marker '$MARKER'" >&2; exit 1; fi
        if [ "$_MARKER_NLINK" != "1" ]; then echo "BLOCKED: refusing hardlinked marker '$MARKER' (nlink=$_MARKER_NLINK; owner must remove it first)" >&2; exit 1; fi
    else
        echo "BLOCKED: cannot verify marker link count (stat unavailable)" >&2; exit 1
    fi
    MARKER_VERSION="$(sed -n 's/^version=//p' "$MARKER" | head -n 1)"
    MARKER_REV="$(sed -n 's/^rev=//p' "$MARKER" | head -n 1)"
fi
_HAVE_SDL=0
_ACTUAL_SDL=""
if pkg-config --exists sdl3 2>/dev/null; then
    _HAVE_SDL=1
    _ACTUAL_SDL="$(pkg-config --modversion sdl3 2>/dev/null)" \
      || { echo "BLOCKED: SDL3 version query failed" >&2; exit 1; }
fi
NEED_BUILD=1
# R18-3: strict marker rev (non-empty AND canonical-rev-or-tarball-sentinel).
_MARKER_OK=0
if [ "$MARKER_VERSION" = "$SDL_VERSION" ] && [ -n "$MARKER_REV" ]; then
    if [ "$MARKER_REV" = "tarball:release-$SDL_VERSION" ]; then
        _MARKER_OK=1
    elif [ "$SDL_VERSION" = "$CANONICAL_SDL_VERSION" ] && [ "$MARKER_REV" = "$CANONICAL_SDL_REV" ]; then
        _MARKER_OK=1
    fi
fi
# R18-3: prefix consistency — the resolved sdl3.pc and its libdir must live
# under PREFIX (canonicalized string-prefix match; readlink -f where
# available, else literal comparison). Falls back to requiring an sdl3.pc
# directly under PREFIX when pkg-config lacks --path/--variable support.
_PREFIX_CONSISTENT=1
if [ "$_HAVE_SDL" = "1" ]; then
    _CHOSEN_PC=""
    _CHOSEN_LIBDIR=""
    _CHOSEN_PC="$(pkg-config --path sdl3 2>/dev/null || true)"
    _CHOSEN_LIBDIR="$(pkg-config --variable=libdir sdl3 2>/dev/null || true)"
    _PC_CHECKED=0
    _LIBDIR_CHECKED=0
    if [ -n "${_CHOSEN_PC:-}" ]; then
        _PC_CHECKED=1
        if ! _prefix_is_under "$_CHOSEN_PC" "$_CANON_PREFIX"; then
            _PREFIX_CONSISTENT=0
        fi
    fi
    if [ -n "${_CHOSEN_LIBDIR:-}" ]; then
        _LIBDIR_CHECKED=1
        if ! _prefix_is_under "$_CHOSEN_LIBDIR" "$_CANON_PREFIX"; then
            _PREFIX_CONSISTENT=0
        fi
    fi
    if [ "$_PC_CHECKED" = "0" ] && [ "$_LIBDIR_CHECKED" = "0" ]; then
        if [ ! -f "$PREFIX/lib/pkgconfig/sdl3.pc" ] && [ ! -f "$PREFIX/lib64/pkgconfig/sdl3.pc" ]; then
            _PREFIX_CONSISTENT=0
        fi
    fi
fi
if [ "$_HAVE_SDL" = "1" ] && [ "$_ACTUAL_SDL" = "$SDL_VERSION" ] && [ "$_MARKER_OK" = "1" ] && [ "$_PREFIX_CONSISTENT" = "1" ]; then
    NEED_BUILD=0
elif [ "$_HAVE_SDL" = "1" ] || [ -f "$MARKER" ]; then
    if [ "$ALLOW_CLOBBER" = "1" ]; then
        echo "rebuilding SDL3 $SDL_VERSION (existing '${_ACTUAL_SDL:-none}/marker:${MARKER_VERSION:-none}/rev:${MARKER_REV:-none}' mismatches request or PREFIX; --allow-clobber given) ..."
    else
        echo "BLOCKED: existing SDL3 '${_ACTUAL_SDL:-none}' (marker '${MARKER_VERSION:-none}' rev '${MARKER_REV:-none}') mismatches requested $SDL_VERSION or PREFIX $PREFIX; pass --allow-clobber to rebuild, or export a matching PREFIX" >&2
        exit 1
    fi
fi
if [ "$NEED_BUILD" = "1" ]; then
    # R19-4: invalidate stale reuse qualification before ANY mutation
    # (download/extract/build/install/marker-write) in this build run.
    # R19-1 already BLOCKED symlink/hardlink/non-regular markers above, so
    # only a verified regular file can reach here; remove it so a partial
    # failure leaves no marker (next request must rebuild or BLOCK). The old
    # version string stays in MARKER_VERSION/MARKER_REV for BLOCKED messages.
    if [ -e "$MARKER" ] || [ -L "$MARKER" ]; then
        rm -f "$MARKER" || { echo "BLOCKED: cannot invalidate stale marker $MARKER (version '${MARKER_VERSION:-none}')" >&2; exit 1; }
    fi
    echo "fetching SDL3 $SDL_VERSION ..."
    timeout 900 curl -fsSL --connect-timeout 15 --max-time 850 -o "SDL3-$SDL_VERSION.tar.gz" \
      "https://github.com/libsdl-org/SDL/releases/download/release-$SDL_VERSION/SDL3-$SDL_VERSION.tar.gz" \
      || { echo "BLOCKED: SDL3 download failed" >&2; exit 1; }
    tar xzf "SDL3-$SDL_VERSION.tar.gz" \
      || { echo "BLOCKED: SDL3 archive extraction failed" >&2; exit 1; }
    echo "SDL headless flags: ${SDL_HEADLESS_FLAGS[*]}"
    timeout 600 cmake -S "SDL3-$SDL_VERSION" -B build-sdl -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_INSTALL_PREFIX="$PREFIX" -DSDL_SHARED=ON -DSDL_STATIC=OFF \
      -DSDL_TESTS=OFF -DSDL_INSTALL=ON "${SDL_HEADLESS_FLAGS[@]}" \
      || { echo "BLOCKED: SDL3 configure failed (see $PREFIX/build-sdl/CMakeFiles/CMakeOutput.log)" >&2; exit 1; }
    timeout "$BUILD_TIMEOUT" cmake --build build-sdl -j"${JOBS:-4}" \
      || { echo "BLOCKED: SDL3 build failed" >&2; exit 1; }
    timeout 600 cmake --install build-sdl \
      || { echo "BLOCKED: SDL3 install failed" >&2; exit 1; }
fi
ACTUAL_SDL_VERSION="$(pkg-config --modversion sdl3 2>/dev/null)" \
  || { echo "BLOCKED: SDL3 not visible via pkg-config" >&2; exit 1; }
[ -n "$ACTUAL_SDL_VERSION" ] || { echo "BLOCKED: SDL3 version query returned empty" >&2; exit 1; }
[ "$ACTUAL_SDL_VERSION" = "$SDL_VERSION" ] \
  || { echo "BLOCKED: SDL3 version mismatch (pkg-config reports '$ACTUAL_SDL_VERSION', requested '$SDL_VERSION'); refusing READY" >&2; exit 1; }
if [ "$NEED_BUILD" = "0" ]; then
    # R18-3/R19-2 reuse: shared post-verify and never rewrite the marker
    # (marker rewrite happens only after a verified build in the same run,
    # so a stale/empty rev can never self-heal).
    _r19_verify_resolved_sdl3 || exit 1
else
    # R18-3 build path: the source tree must exist; never synthesize a
    # tarball rev into the marker when it is absent (fail closed instead).
    # R19-2: shared post-verify runs after install and before the marker
    # write, so an install that created no local pc (external same-version
    # pc adopted) fails closed with no marker and no READY.
    # R19-4: the stale marker was already invalidated on build entry, so a
    # failure here leaves no marker for the next request to reuse.
    if [ ! -d "SDL3-$SDL_VERSION" ]; then
        echo "BLOCKED: SDL3 source directory 'SDL3-$SDL_VERSION' absent after fetch; refusing to synthesize rev" >&2
        exit 1
    fi
    _r19_verify_resolved_sdl3 || exit 1
    ACTUAL_SDL_REV=""
    if command -v git >/dev/null 2>&1; then
        ACTUAL_SDL_REV="$(git -C "SDL3-$SDL_VERSION" rev-parse HEAD 2>/dev/null || true)"
    fi
    if [ -z "$ACTUAL_SDL_REV" ]; then
        ACTUAL_SDL_REV="tarball:release-$ACTUAL_SDL_VERSION"
    fi
    if [ "$SDL_VERSION" = "$CANONICAL_SDL_VERSION" ] && [ "$ACTUAL_SDL_REV" != "$CANONICAL_SDL_REV" ] && [ "$ACTUAL_SDL_REV" != "tarball:release-$CANONICAL_SDL_VERSION" ]; then
        echo "BLOCKED: SDL3 rev mismatch (got '$ACTUAL_SDL_REV', want canonical '$CANONICAL_SDL_REV'); refusing READY" >&2
        exit 1
    fi
    # R19-1: publish via a securely-created exclusive temp regular file
    # (mktemp in PREFIX, verified -f and ! -L) + atomic mv onto the marker
    # path. Plain mv renames over a symlink itself (never follows it), and
    # clobber does NOT override the type rejection above: an unsafe marker
    # must be removed by the owner first. Publish failure exits nonzero
    # with no READY.
    _MARKER_TMP="$(mktemp "$PREFIX/.verified-sdl3.tmp.XXXXXX")" || { echo "BLOCKED: cannot create marker temp file in $PREFIX" >&2; exit 1; }
    if [ ! -f "$_MARKER_TMP" ] || [ -L "$_MARKER_TMP" ]; then echo "BLOCKED: marker temp file is not a regular file '$_MARKER_TMP'" >&2; rm -f "$_MARKER_TMP"; exit 1; fi
    {
        echo "version=$ACTUAL_SDL_VERSION"
        echo "rev=$ACTUAL_SDL_REV"
    } > "$_MARKER_TMP" || { echo "BLOCKED: cannot write marker temp file $_MARKER_TMP" >&2; rm -f "$_MARKER_TMP"; exit 1; }
    mv -- "$_MARKER_TMP" "$MARKER" || { echo "BLOCKED: cannot publish marker $MARKER" >&2; rm -f "$_MARKER_TMP"; exit 1; }
fi
echo "NOTE-NON-CANONICAL: tarball + headless-flags user-space fetch into \$PREFIX; canonical git-clone procedure lives in docs/emulator-geargrafx.md (pin release-$CANONICAL_SDL_VERSION rev $CANONICAL_SDL_REV)."
if [ "$SDL_VERSION" != "$CANONICAL_SDL_VERSION" ]; then
    echo "NOTE-NON-CANONICAL: SDL_VERSION=$SDL_VERSION differs from canonical $CANONICAL_SDL_VERSION (recorded deviation)."
fi
if [ "$(gcc -print-file-name=libGL.so)" = "libGL.so" ]; then
    echo "NOTE-BLOCKED-RISK: libGL.so dev symlink absent (gcc cannot find -lGL);"
    echo "NOTE-BLOCKED-RISK: setup-geargrafx.sh --desktop links -lGL and is expected to fail"
    echo "NOTE-BLOCKED-RISK: closed until the owner installs libgl1-mesa-dev (see docs/emulator-geargrafx.md)."
else
    echo "DESKTOP-LINK-CHECK: libGL.so present at $(gcc -print-file-name=libGL.so)"
fi
echo "DESKTOP-DEPS-READY: cmake + SDL3 $ACTUAL_SDL_VERSION user-space (export PKG_CONFIG_PATH/LD_LIBRARY_PATH as above)"
