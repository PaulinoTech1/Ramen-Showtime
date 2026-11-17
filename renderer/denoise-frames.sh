#!/usr/bin/env bash
# denoise-frames.sh — OptiX-denoise and tone map a directory of EXR frames.
#
# Usage:
#   denoise-frames.sh FRAMES_DIR OUT_DIR [--imgtool PATH] [--no-denoise]
#     [--skip-existing]
#
# For every FRAMES_DIR/frame_NNNN.exr (from render-clip.sh --format exr,
# ideally --film gbuffer so albedo/normal guide the denoiser):
#   imgtool denoise-optix  -> OUT_DIR/denoised/frame_NNNN.exr
#   imgtool convert --aces-filmic -> OUT_DIR/frame_NNNN.png
# The PNGs are ready for ffmpeg (e.g. scripts/ or render-clip's
# stitch command). --no-denoise tone maps the raw frames only (for
# side-by-side comparison). imgtool must come from a GPU (OptiX) build
# of PBRT for denoise-optix; found via --imgtool, $IMGTOOL, or next to
# $PBRT_BIN. Fail-closed: any frame failure aborts.
set -euo pipefail

usage() { sed -n '2,16p' "$0" >&2; exit 2; }

[ "$#" -ge 2 ] || usage
IN="$1"; OUT="$2"; shift 2
IMGTOOL="${IMGTOOL:-}"; DENOISE=1; SKIP_EXISTING=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --imgtool) IMGTOOL="$2"; shift 2;;
    --no-denoise) DENOISE=0; shift;;
    --skip-existing) SKIP_EXISTING=1; shift;;
    *) echo "denoise-frames.sh: unknown option: $1" >&2; usage;;
  esac
done
if [ -z "$IMGTOOL" ] && [ -n "${PBRT_BIN:-}" ]; then
  for cand in "$(dirname "$PBRT_BIN")/imgtool.exe" "$(dirname "$PBRT_BIN")/imgtool"; do
    if [ -x "$cand" ]; then IMGTOOL="$cand"; break; fi
  done
fi
[ -n "$IMGTOOL" ] && [ -x "$IMGTOOL" ] || {
  echo "denoise-frames.sh: imgtool not found (set --imgtool, IMGTOOL, or PBRT_BIN)" >&2; exit 1; }
[ -d "$IN" ] || { echo "denoise-frames.sh: frames dir not found: $IN" >&2; exit 1; }

shopt -s nullglob
FRAMES=("$IN"/frame_[0-9][0-9][0-9][0-9].exr)
[ "${#FRAMES[@]}" -gt 0 ] || { echo "denoise-frames.sh: no frame_NNNN.exr in $IN" >&2; exit 1; }
mkdir -p "$OUT/denoised"

n=0
for f in "${FRAMES[@]}"; do
  base="$(basename "$f" .exr)"
  png="$OUT/$base.png"
  if [ "$SKIP_EXISTING" -eq 1 ] && [ -s "$png" ]; then continue; fi
  src="$f"
  if [ "$DENOISE" -eq 1 ]; then
    dn="$OUT/denoised/$base.exr"
    "$IMGTOOL" denoise-optix --outfile "$dn" "$f"
    [ -s "$dn" ] || { echo "denoise-frames.sh: denoise produced nothing for $f" >&2; exit 1; }
    src="$dn"
  fi
  # convert warns that auxiliary G-buffer channels are dropped; expected.
  "$IMGTOOL" convert --aces-filmic --outfile "$png.partial.png" "$src" 2>/dev/null
  mv -f "$png.partial.png" "$png"
  n=$((n + 1))
done
echo "denoise-frames.sh: wrote $n PNG frames to $OUT (denoise=$DENOISE)"
