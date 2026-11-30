#!/bin/bash
# User-space desktop/MCP dependency fetch for Issue #915 live validation.
# No sudo, no system-wide install, no repo writes outside the build trees it
# creates under $PREFIX (default /tmp/pce-desktop). Every failure exits
# non-zero with a BLOCKED: reason (missing host tool, missing system X11 /
# Wayland dev libraries for SDL3, download failure). A PASS here (prints
# DESKTOP-DEPS-READY) means cmake+SDL3 are available user-space; the actual
# Geargrafx desktop build still runs via scripts/setup-geargrafx.sh --desktop
# (repo-documented path) with PKG_CONFIG_PATH/LD_LIBRARY_PATH exported.
set -u
PREFIX="${PREFIX:-/tmp/pce-desktop}"
SDL_VERSION="${SDL_VERSION:-3.2.10}"
CMAKE_VERSION="${CMAKE_VERSION:-3.30.5}"
mkdir -p "$PREFIX"
cd "$PREFIX"

need() { command -v "$1" >/dev/null 2>&1 || { echo "BLOCKED: missing host tool: $1" >&2; exit 1; }; }
need curl; need make; need gcc; need g++
[ "$(uname -s)" = "Linux" ] || { echo "BLOCKED: Linux x86_64 bootstrap host required" >&2; exit 1; }

if ! command -v cmake >/dev/null 2>&1; then
    echo "fetching cmake $CMAKE_VERSION ..."
    curl -fsSL -o "cmake-$CMAKE_VERSION.tar.gz" \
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
    curl -fsSL -o "SDL3-$SDL_VERSION.tar.gz" \
      "https://github.com/libsdl-org/SDL/releases/download/release-$SDL_VERSION/SDL3-$SDL_VERSION.tar.gz" \
      || { echo "BLOCKED: SDL3 download failed" >&2; exit 1; }
    tar xzf "SDL3-$SDL_VERSION.tar.gz"
    # NOTE: SDL3 configure requires X11 or Wayland development libraries
    # (system packages, need administrator install). Without them this step
    # fails closed here with SDL's own message; that is the documented
    # BLOCKED_ENV for desktop/MCP live validation on minimal containers.
    cmake -S "SDL3-$SDL_VERSION" -B build-sdl -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_INSTALL_PREFIX="$PREFIX" -DSDL_SHARED=ON -DSDL_STATIC=OFF \
      -DSDL_TESTS=OFF -DSDL_INSTALL=ON \
      || { echo "BLOCKED: SDL3 configure failed (X11/Wayland dev libraries required)" >&2; exit 1; }
    cmake --build build-sdl -j"${JOBS:-4}" \
      || { echo "BLOCKED: SDL3 build failed" >&2; exit 1; }
    cmake --install build-sdl \
      || { echo "BLOCKED: SDL3 install failed" >&2; exit 1; }
fi
pkg-config --modversion sdl3 || { echo "BLOCKED: SDL3 not visible via pkg-config" >&2; exit 1; }
echo "DESKTOP-DEPS-READY: cmake + SDL3 user-space (export PKG_CONFIG_PATH/LD_LIBRARY_PATH as above)"
