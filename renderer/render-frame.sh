#!/usr/bin/env bash
# render-frame.sh — render ONE frame from a Ramen-Showtime scene JSON.
#
# Usage:
#   render-frame.sh SCENE.json OUT.png [--spp N] [--integrator NAME]
#     [--seed N] [--nthreads N] [--maxdepth N] [--width W] [--height H]
#     [--format png|exr] [--asset-root DIR]...
#     [--camera-position X Y Z] [--camera-lookat X Y Z] [--pbrt PATH]
#     [--device auto|gpu|cpu] [--resolve-device] [--film rgb|gbuffer]
#
# --film gbuffer writes PBRT's GBufferFilm (EXR only: OUT must end in
# .exr) with albedo/normal channels for imgtool denoise-optix.
#
# --device (default auto): auto renders path/volpath on the GPU when
# the pbrt binary has --gpu (PBRT's GPU renderer implements volpath
# only) and everything else (bdpt, ambientocclusion, ...) on the CPU.
# gpu fails closed for a non-GPU integrator or a CPU-only binary.
# --resolve-device prints the device that would be used and exits.
#
# The scene's render block supplies defaults; flags override it.
# --format overrides render.format; it must agree with OUT's
# extension (the converter fails closed on a mismatch). Asset paths
# (PLY/imagemap files) resolve against the scene file's directory;
# --asset-root adds a directory outside it (may be repeated).
# The pbrt binary is found via --pbrt, $PBRT_BIN, the default PBRT
# build dir, or PATH, in that order. Build it first with build-pbrt.sh.
#
# Fail-closed: any failure (bad scene, converter error, pbrt nonzero
# exit, missing/empty output) aborts with a nonzero exit code.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  sed -n '2,24p' "$0" >&2
  exit 2
}

# Integrators PBRT's GPU (wavefront) renderer honors; it replaces any
# other integrator with volpath, so those must render on the CPU.
GPU_INTEGRATORS=" path volpath "

# python3 on Windows can be the Microsoft Store stub; fall back to python.
pick_python() {
  if [ -n "${PYTHON:-}" ]; then echo "$PYTHON"; return; fi
  for p in python3 python; do
    if "$p" -c 'import sys' >/dev/null 2>&1; then echo "$p"; return; fi
  done
  echo "render-frame.sh: no working python3/python found" >&2; exit 1
}

[ "$#" -ge 2 ] || usage
SCENE="$1"; OUT="$2"; shift 2
SPP=""; INTEGRATOR=""; SEED="0"; NTHREADS="2"; MAXDEPTH=""
WIDTH=""; HEIGHT=""; FORMAT=""; CAMPOS=(); CAMLOOK=(); ASSET_ROOTS=()
PBRT_BIN="${PBRT_BIN:-}"; DEVICE="auto"; RESOLVE_ONLY=0; FILM=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    --spp) SPP="$2"; shift 2;;
    --integrator) INTEGRATOR="$2"; shift 2;;
    --seed) SEED="$2"; shift 2;;
    --nthreads) NTHREADS="$2"; shift 2;;
    --maxdepth) MAXDEPTH="$2"; shift 2;;
    --width) WIDTH="$2"; shift 2;;
    --height) HEIGHT="$2"; shift 2;;
    --format) FORMAT="$2"; shift 2;;
    --asset-root) ASSET_ROOTS+=("$2"); shift 2;;
    --camera-position) CAMPOS=("$2" "$3" "$4"); shift 4;;
    --camera-lookat) CAMLOOK=("$2" "$3" "$4"); shift 4;;
    --pbrt) PBRT_BIN="$2"; shift 2;;
    --device) DEVICE="$2"; shift 2;;
    --resolve-device) RESOLVE_ONLY=1; shift;;
    --film) FILM="$2"; shift 2;;
    *) echo "render-frame.sh: unknown option: $1" >&2; usage;;
  esac
done

case "$DEVICE" in auto|gpu|cpu) ;; *)
  echo "render-frame.sh: --device must be auto, gpu, or cpu (got: $DEVICE)" >&2; exit 2;;
esac
[ -f "$SCENE" ] || { echo "render-frame.sh: scene not found: $SCENE" >&2; exit 1; }
PY="$(pick_python)"

if [ -z "$PBRT_BIN" ]; then
  for cand in "$HOME/workspace/pbrt-build/pbrt-v4/build/pbrt" \
              "$HOME/pbrt-v4/build/pbrt"; do
    if [ -x "$cand" ]; then PBRT_BIN="$cand"; break; fi
  done
fi
if [ -z "$PBRT_BIN" ]; then PBRT_BIN="$(command -v pbrt || true)"; fi
[ -n "$PBRT_BIN" ] && [ -x "$PBRT_BIN" ] || {
  echo "render-frame.sh: no pbrt binary found. Set PBRT_BIN or run renderer/build-pbrt.sh first." >&2
  exit 1
}

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# Apply render-block overrides to a temp copy of the scene JSON.
# The copy lives in $WORK, so the converter is told the ORIGINAL
# scene directory for asset resolution (see --scene-dir below).
# Prints the effective integrator (the converter's default is "path").
EFFECTIVE_INTEGRATOR="$("$PY" - "$SCENE" "$WORK/scene.json" "$SPP" "$INTEGRATOR" "$MAXDEPTH" "$WIDTH" "$HEIGHT" "$FORMAT" "$FILM" <<'EOF'
import json, sys
src, dst, spp, integ, maxd, w, h, fmt, film = sys.argv[1:10]
with open(src, encoding="utf-8") as f:
    scene = json.load(f)
render = scene.setdefault("render", {})
if spp: render["spp"] = int(spp)
if integ: render["integrator"] = integ
if maxd: render["maxdepth"] = int(maxd)
if w: render["width"] = int(w)
if h: render["height"] = int(h)
if fmt: render["format"] = fmt
if film: render["film"] = film
with open(dst, "w", encoding="utf-8") as f:
    json.dump(scene, f)
print(render.get("integrator", "path"))
EOF
)" || { echo "render-frame.sh: scene override step failed" >&2; exit 1; }
EFFECTIVE_INTEGRATOR="$(printf '%s' "$EFFECTIVE_INTEGRATOR" | tr -d '\r')"

# Resolve the device.
BIN_HAS_GPU=0
if "$PBRT_BIN" --help 2>&1 | grep -q -- '--gpu'; then BIN_HAS_GPU=1; fi
INTEG_ON_GPU=0
case "$GPU_INTEGRATORS" in *" $EFFECTIVE_INTEGRATOR "*) INTEG_ON_GPU=1;; esac
case "$DEVICE" in
  auto)
    if [ "$BIN_HAS_GPU" -eq 1 ] && [ "$INTEG_ON_GPU" -eq 1 ]; then USE_DEVICE=gpu; else USE_DEVICE=cpu; fi;;
  gpu)
    [ "$BIN_HAS_GPU" -eq 1 ] || { echo "render-frame.sh: --device gpu: $PBRT_BIN has no --gpu option (CPU-only build)" >&2; exit 1; }
    [ "$INTEG_ON_GPU" -eq 1 ] || { echo "render-frame.sh: --device gpu: integrator \"$EFFECTIVE_INTEGRATOR\" is CPU-only (PBRT's GPU renderer would silently substitute volpath); use --device cpu or auto" >&2; exit 1; }
    USE_DEVICE=gpu;;
  cpu) USE_DEVICE=cpu;;
esac
if [ "$RESOLVE_ONLY" -eq 1 ]; then echo "$USE_DEVICE"; exit 0; fi
echo "render-frame.sh: device $USE_DEVICE (integrator $EFFECTIVE_INTEGRATOR, requested $DEVICE)" >&2

SCENE_DIR="$(cd "$(dirname "$SCENE")" && pwd)"
CONV_ARGS=("$WORK/scene.json" "$WORK/scene.pbrt" --output-image "$OUT" --scene-dir "$SCENE_DIR")
if [ "${#ASSET_ROOTS[@]}" -gt 0 ]; then
  for root in "${ASSET_ROOTS[@]}"; do CONV_ARGS+=(--asset-root "$root"); done
fi
[ "${#CAMPOS[@]}" -eq 3 ] && CONV_ARGS+=(--camera-position "${CAMPOS[@]}")
[ "${#CAMLOOK[@]}" -eq 3 ] && CONV_ARGS+=(--camera-lookat "${CAMLOOK[@]}")
"$PY" "$SCRIPT_DIR/scene_to_pbrt.py" "${CONV_ARGS[@]}"

mkdir -p "$(dirname "$OUT")"
# The output filename is baked into the Film directive by the
# converter; no --outfile override (it only adds a warning).
if [ "$USE_DEVICE" = gpu ]; then
  "$PBRT_BIN" --gpu --seed "$SEED" "$WORK/scene.pbrt"
else
  "$PBRT_BIN" --nthreads "$NTHREADS" --seed "$SEED" "$WORK/scene.pbrt"
fi

[ -s "$OUT" ] || { echo "render-frame.sh: pbrt produced no output at $OUT" >&2; exit 1; }
echo "render-frame.sh: wrote $OUT"
