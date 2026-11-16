#!/usr/bin/env bash
# build-pbrt.sh — fetch PBRT-v4 at the pinned commit and build it.
#
# Usage:
#   build-pbrt.sh [--jobs N] [--source-dir DIR] [--build-dir DIR]
#                 [--allow-checkout]
#
# The pin lives in pbrt.lock.json next to this script: repository URL
# and exact commit SHA. The script clones PBRT OUTSIDE this repo
# (default: ~/workspace/pbrt-build/pbrt-v4), verifies the checkout
# SHA matches the lock, configures with CMake (Release), and builds.
# PBRT source is never copied into this repo.
#
# If the source dir already exists at a different commit, the script
# refuses to touch it unless --allow-checkout is given AND the tree
# is clean, in which case it checks out the pinned SHA.
#
# Linux OpenGL headers: PBRT's CMake requires them. If
# /usr/include/GL/gl.h is missing, the script uses a sysroot at
# $PBRT_GL_SYSROOT (default ~/workspace/pbrt-build/sysroot) built by
# extracting the mesa-common-dev and libgl-dev .debs without sudo;
# see README.md. If neither exists, it stops with instructions.
#
# Fail-closed: any mismatch or failed step aborts nonzero.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCK="$SCRIPT_DIR/pbrt.lock.json"

JOBS="$(nproc 2>/dev/null || echo 2)"
[ "$JOBS" -gt 4 ] && JOBS=4
SOURCE_DIR="${HOME}/workspace/pbrt-build/pbrt-v4"
BUILD_DIR=""
ALLOW_CHECKOUT=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --jobs) JOBS="$2"; shift 2;;
    --source-dir) SOURCE_DIR="$2"; shift 2;;
    --build-dir) BUILD_DIR="$2"; shift 2;;
    --allow-checkout) ALLOW_CHECKOUT=1; shift;;
    *) echo "build-pbrt.sh: unknown option: $1" >&2; exit 2;;
  esac
done
[ -z "$BUILD_DIR" ] && BUILD_DIR="$SOURCE_DIR/build"

command -v git >/dev/null || { echo "build-pbrt.sh: git not found" >&2; exit 1; }
command -v cmake >/dev/null || { echo "build-pbrt.sh: cmake not found" >&2; exit 1; }
command -v python3 >/dev/null || { echo "build-pbrt.sh: python3 not found" >&2; exit 1; }
[ -f "$LOCK" ] || { echo "build-pbrt.sh: lock file not found: $LOCK" >&2; exit 1; }

REPO_URL="$(python3 -c "import json; print(json.load(open('$LOCK'))['repository'])")"
PIN_SHA="$(python3 -c "import json; print(json.load(open('$LOCK'))['commit'])")"
echo "build-pbrt.sh: pin is $REPO_URL @ $PIN_SHA"

if [ -d "$SOURCE_DIR/.git" ]; then
  HEAD_SHA="$(git -C "$SOURCE_DIR" rev-parse HEAD)"
  if [ "$HEAD_SHA" != "$PIN_SHA" ]; then
    if [ "$ALLOW_CHECKOUT" -eq 1 ] && [ -z "$(git -C "$SOURCE_DIR" status --porcelain)" ]; then
      echo "build-pbrt.sh: clean tree at $HEAD_SHA; checking out pinned $PIN_SHA"
      git -C "$SOURCE_DIR" checkout --quiet "$PIN_SHA"
    else
      echo "build-pbrt.sh: $SOURCE_DIR is at $HEAD_SHA, not the pinned $PIN_SHA." >&2
      echo "Re-run with --allow-checkout (clean tree only) or remove the directory." >&2
      exit 1
    fi
  fi
elif [ -e "$SOURCE_DIR" ]; then
  echo "build-pbrt.sh: $SOURCE_DIR exists but is not a git checkout; refusing." >&2
  exit 1
else
  echo "build-pbrt.sh: cloning $REPO_URL"
  git clone --quiet "$REPO_URL" "$SOURCE_DIR"
  git -C "$SOURCE_DIR" checkout --quiet "$PIN_SHA"
fi

HEAD_SHA="$(git -C "$SOURCE_DIR" rev-parse HEAD)"
[ "$HEAD_SHA" = "$PIN_SHA" ] || {
  echo "build-pbrt.sh: checkout SHA $HEAD_SHA != pinned $PIN_SHA; refusing to build." >&2
  exit 1
}
echo "build-pbrt.sh: checkout verified at $HEAD_SHA"

# PBRT vendors its third-party dependencies (OpenEXR, zlib, stb, ...)
# as git submodules. They must be initialized or CMake stops.
# --depth 1 fetches only the recorded commit of each submodule
# (full histories are large; openvdb alone is hundreds of MB).
# --force re-checks-out the recorded commit, repairing a tree left
# half-initialized by an interrupted earlier run.
echo "build-pbrt.sh: initializing submodules"
git -C "$SOURCE_DIR" submodule update --init --recursive --depth 1 --force --quiet
[ -d "$SOURCE_DIR/src/ext/openexr/src" ] || {
  echo "build-pbrt.sh: OpenEXR submodule did not initialize." >&2; exit 1; }

# OpenGL headers (Linux only; PBRT CMake requires them).
CMAKE_ARGS=(-DCMAKE_BUILD_TYPE=Release)
if [ "$(uname -s)" = "Linux" ]; then
  if [ -f /usr/include/GL/gl.h ]; then
    echo "build-pbrt.sh: using system OpenGL headers"
  else
    SYSROOT="${PBRT_GL_SYSROOT:-$HOME/workspace/pbrt-build/sysroot}"
    GL_LIB="/lib/x86_64-linux-gnu/libGL.so.1"
    [ -f "$SYSROOT/usr/include/GL/gl.h" ] || {
      echo "build-pbrt.sh: no OpenGL headers at /usr/include/GL/gl.h or $SYSROOT." >&2
      echo "Install mesa-common-dev + libgl-dev (sudo), or build the no-sudo sysroot" >&2
      echo "documented in renderer/README.md, then re-run." >&2
      exit 1
    }
    [ -f "$GL_LIB" ] || {
      echo "build-pbrt.sh: runtime libGL not found at $GL_LIB" >&2; exit 1; }
    echo "build-pbrt.sh: using OpenGL headers from $SYSROOT"
    CMAKE_ARGS+=(-DOPENGL_INCLUDE_DIR="$SYSROOT/usr/include"
                 -DOPENGL_gl_LIBRARY="$GL_LIB"
                 -DCMAKE_PREFIX_PATH="$SYSROOT/usr")
  fi
fi

echo "build-pbrt.sh: configuring (build dir $BUILD_DIR)"
cmake -S "$SOURCE_DIR" -B "$BUILD_DIR" "${CMAKE_ARGS[@]}"

echo "build-pbrt.sh: building with $JOBS job(s)"
START="$(date +%s)"
cmake --build "$BUILD_DIR" -j "$JOBS"
END="$(date +%s)"
echo "build-pbrt.sh: build took $((END - START))s"

BIN="$BUILD_DIR/pbrt"
[ -x "$BIN" ] || { echo "build-pbrt.sh: no pbrt binary at $BIN" >&2; exit 1; }
"$BIN" --help >/dev/null 2>&1 || {
  echo "build-pbrt.sh: $BIN --help failed; the binary does not run." >&2; exit 1; }
echo "build-pbrt.sh: OK: $BIN"
echo "build-pbrt.sh: set PBRT_BIN=$BIN or pass --pbrt to the render scripts."
