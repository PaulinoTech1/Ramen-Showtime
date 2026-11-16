#!/usr/bin/env bash
# render-frame.sh — render ONE frame from a Ramen-Showtime scene JSON.
#
# Usage:
#   render-frame.sh SCENE.json OUT.png [--spp N] [--integrator NAME]
#     [--seed N] [--nthreads N] [--maxdepth N] [--width W] [--height H]
#     [--format png|exr] [--asset-root DIR]...
#     [--camera-position X Y Z] [--camera-lookat X Y Z] [--pbrt PATH]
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
  sed -n '2,14p' "$0" >&2
  exit 2
}

[ "$#" -ge 2 ] || usage
SCENE="$1"; OUT="$2"; shift 2
SPP=""; INTEGRATOR=""; SEED="0"; NTHREADS="2"; MAXDEPTH=""
WIDTH=""; HEIGHT=""; FORMAT=""; CAMPOS=(); CAMLOOK=(); ASSET_ROOTS=()
PBRT_BIN="${PBRT_BIN:-}"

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
    *) echo "render-frame.sh: unknown option: $1" >&2; usage;;
  esac
done

[ -f "$SCENE" ] || { echo "render-frame.sh: scene not found: $SCENE" >&2; exit 1; }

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
python3 - "$SCENE" "$WORK/scene.json" "$SPP" "$INTEGRATOR" "$MAXDEPTH" "$WIDTH" "$HEIGHT" "$FORMAT" <<'EOF'
import json, sys
src, dst, spp, integ, maxd, w, h, fmt = sys.argv[1:9]
with open(src, encoding="utf-8") as f:
    scene = json.load(f)
render = scene.setdefault("render", {})
if spp: render["spp"] = int(spp)
if integ: render["integrator"] = integ
if maxd: render["maxdepth"] = int(maxd)
if w: render["width"] = int(w)
if h: render["height"] = int(h)
if fmt: render["format"] = fmt
with open(dst, "w", encoding="utf-8") as f:
    json.dump(scene, f)
EOF

SCENE_DIR="$(cd "$(dirname "$SCENE")" && pwd)"
CONV_ARGS=("$WORK/scene.json" "$WORK/scene.pbrt" --output-image "$OUT" --scene-dir "$SCENE_DIR")
if [ "${#ASSET_ROOTS[@]}" -gt 0 ]; then
  for root in "${ASSET_ROOTS[@]}"; do CONV_ARGS+=(--asset-root "$root"); done
fi
[ "${#CAMPOS[@]}" -eq 3 ] && CONV_ARGS+=(--camera-position "${CAMPOS[@]}")
[ "${#CAMLOOK[@]}" -eq 3 ] && CONV_ARGS+=(--camera-lookat "${CAMLOOK[@]}")
python3 "$SCRIPT_DIR/scene_to_pbrt.py" "${CONV_ARGS[@]}"

mkdir -p "$(dirname "$OUT")"
# The output filename is baked into the Film directive by the
# converter; no --outfile override (it only adds a warning).
"$PBRT_BIN" --nthreads "$NTHREADS" --seed "$SEED" "$WORK/scene.pbrt"

[ -s "$OUT" ] || { echo "render-frame.sh: pbrt produced no output at $OUT" >&2; exit 1; }
echo "render-frame.sh: wrote $OUT"
