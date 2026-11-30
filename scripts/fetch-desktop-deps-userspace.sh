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
# Exact headless flags, printed at configure time for the build record.
SDL_HEADLESS_FLAGS=(-DSDL_UNIX_CONSOLE_BUILD=ON -DSDL_X11=OFF -DSDL_WAYLAND=OFF -DSDL_OPENGL=OFF -DSDL_OPENGLES=OFF)
mkdir -p "$PREFIX"
cd "$PREFIX"

need() { command -v "$1" >/dev/null 2>&1 || { echo "BLOCKED: missing host tool: $1" >&2; exit 1; }; }
need curl; need make; need gcc; need g++; need timeout
[ "$(uname -s)" = "Linux" ] || { echo "BLOCKED: Linux x86_64 bootstrap host required" >&2; exit 1; }

if ! command -v cmake >/dev/null 2>&1; then
    echo "fetching cmake $CMAKE_VERSION ..."
    timeout 900 curl -fsSL --connect-timeout 15 --max-time 850 -o "cmake-$CMAKE_VERSION.tar.gz" \
      "https://github.com/Kitware/CMake/releases/download/v$CMAKE_VERSION/cmake-$CMAKE_VERSION-linux-x86_64.tar.gz" \
      || { echo "BLOCKED: cmake download failed" >&2; exit 1; }
    tar xzf "cmake-$CMAKE_VERSION.tar.gz"
    export PATH="$PREFIX/cmake-$CMAKE_VERSION-linux-x86_64/bin:$PATH"
fi
command -v cmake >/dev/null 2>&1 || { echo "BLOCKED: cmake unavailable" >&2; exit 1; }

export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig:$PREFIX/lib64/pkgconfig:${PKG_CONFIG_PATH:-}"
export LD_LIBRARY_PATH="$PREFIX/lib:$PREFIX/lib64:${LD_LIBRARY_PATH:-}"
if ! pkg-config --exists sdl3 2>/dev/null; then
    echo "fetching SDL3 $SDL_VERSION ..."
    timeout 900 curl -fsSL --connect-timeout 15 --max-time 850 -o "SDL3-$SDL_VERSION.tar.gz" \
      "https://github.com/libsdl-org/SDL/releases/download/release-$SDL_VERSION/SDL3-$SDL_VERSION.tar.gz" \
      || { echo "BLOCKED: SDL3 download failed" >&2; exit 1; }
    tar xzf "SDL3-$SDL_VERSION.tar.gz"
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
pkg-config --modversion sdl3 || { echo "BLOCKED: SDL3 not visible via pkg-config" >&2; exit 1; }
if [ "$(gcc -print-file-name=libGL.so)" = "libGL.so" ]; then
    echo "NOTE-BLOCKED-RISK: libGL.so dev symlink absent (gcc cannot find -lGL);"
    echo "NOTE-BLOCKED-RISK: setup-geargrafx.sh --desktop links -lGL and is expected to fail"
    echo "NOTE-BLOCKED-RISK: closed until the owner installs libgl1-mesa-dev (see docs/emulator-geargrafx.md)."
else
    echo "DESKTOP-LINK-CHECK: libGL.so present at $(gcc -print-file-name=libGL.so)"
fi
echo "DESKTOP-DEPS-READY: cmake + SDL3 $SDL_VERSION user-space (export PKG_CONFIG_PATH/LD_LIBRARY_PATH as above)"
