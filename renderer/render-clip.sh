#!/usr/bin/env bash
# render-clip.sh — render a frame range for a camera move, stitch to mp4.
#
# Usage:
#   render-clip.sh SCENE.json KEYS.json OUT.mp4 [--fps N] [--spp N]
#     [--integrator NAME] [--width W] [--height H] [--seed N]
#     [--nthreads N] [--pbrt PATH] [--allow-large]
#     [--device auto|gpu|cpu|both] [--frames-dir DIR] [--no-video]
#
# --device (default auto) is passed to render-frame.sh for every
# frame: auto = GPU for path/volpath when the binary has --gpu, CPU
# otherwise. both = opt-in split: a GPU worker and a CPU worker
# (--nthreads threads) pull frames from one shared queue, so both
# devices stay busy. both requires a GPU-capable integrator
# (path/volpath) and a GPU build. GPU and CPU frames differ slightly
# in noise, so a split clip can flicker; frames.txt in the frames
# directory records which device rendered each frame.
# --frames-dir keeps the PNG frames (and frames.txt) in DIR instead of
# a temp dir. --no-video skips the ffmpeg stitch (OUT is not written),
# for machines without ffmpeg.
#
# KEYS.json: {"frames": [{"frame": 0, "position": [x,y,z],
#                          "lookAt": [x,y,z]}, ...]}
# Keyframes must start at frame 0 with strictly increasing frame
# numbers. Cameras between keyframes interpolate linearly. Total
# frames = last keyframe frame + 1. Up/fov come from the scene file.
#
# VM GUARD: this VM has 1.5 shared CPUs; real renders run on
# PS5Killer. Without --allow-large, the clip is refused when frames
# > 48, resolution exceeds 640x360, or spp > 32. Pass --allow-large
# only when you know the machine can take it.
#
# Fail-closed: any frame failure aborts the whole clip.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  sed -n '2,26p' "$0" >&2
  exit 2
}

# python3 on Windows can be the Microsoft Store stub; fall back to python.
pick_python() {
  if [ -n "${PYTHON:-}" ]; then echo "$PYTHON"; return; fi
  for p in python3 python; do
    if "$p" -c 'import sys' >/dev/null 2>&1; then echo "$p"; return; fi
  done
  echo "render-clip.sh: no working python3/python found" >&2; exit 1
}

[ "$#" -ge 3 ] || usage
SCENE="$1"; KEYS="$2"; OUT="$3"; shift 3
FPS="24"; SPP=""; INTEGRATOR=""; WIDTH=""; HEIGHT=""; SEED="0"
NTHREADS="2"; PBRT_BIN="${PBRT_BIN:-}"; ALLOW_LARGE=0
DEVICE="auto"; FRAMES_DIR=""; NO_VIDEO=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --fps) FPS="$2"; shift 2;;
    --spp) SPP="$2"; shift 2;;
    --integrator) INTEGRATOR="$2"; shift 2;;
    --width) WIDTH="$2"; shift 2;;
    --height) HEIGHT="$2"; shift 2;;
    --seed) SEED="$2"; shift 2;;
    --nthreads) NTHREADS="$2"; shift 2;;
    --pbrt) PBRT_BIN="$2"; shift 2;;
    --allow-large) ALLOW_LARGE=1; shift;;
    --device) DEVICE="$2"; shift 2;;
    --frames-dir) FRAMES_DIR="$2"; shift 2;;
    --no-video) NO_VIDEO=1; shift;;
    *) echo "render-clip.sh: unknown option: $1" >&2; usage;;
  esac
done

case "$DEVICE" in auto|gpu|cpu|both) ;; *)
  echo "render-clip.sh: --device must be auto, gpu, cpu, or both (got: $DEVICE)" >&2; exit 2;;
esac
[ -f "$SCENE" ] || { echo "render-clip.sh: scene not found: $SCENE" >&2; exit 1; }
[ -f "$KEYS" ] || { echo "render-clip.sh: keyframes not found: $KEYS" >&2; exit 1; }
[ "$NO_VIDEO" -eq 1 ] || command -v ffmpeg >/dev/null || {
  echo "render-clip.sh: ffmpeg not found (use --no-video --frames-dir DIR to render frames only)" >&2; exit 1; }
PY="$(pick_python)"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
if [ -n "$FRAMES_DIR" ]; then
  mkdir -p "$FRAMES_DIR"
  FRAMES="$(cd "$FRAMES_DIR" && pwd)"
else
  FRAMES="$WORK/frames"; mkdir -p "$FRAMES"
fi
mkdir -p "$WORK/claim"
: > "$FRAMES/frames.txt"

# Validate keyframes, resolve resolution/spp, emit per-frame cameras.
# Output: first line "FRAMES n WIDTH w HEIGHT h SPP s", then one
# "frame px py pz lx ly lz" line per frame.
PLAN="$("$PY" - "$SCENE" "$KEYS" "$SPP" "$WIDTH" "$HEIGHT" <<'EOF'
import json, sys
scene_path, keys_path, spp_o, w_o, h_o = sys.argv[1:6]
with open(scene_path, encoding="utf-8") as f:
    scene = json.load(f)
with open(keys_path, encoding="utf-8") as f:
    keys = json.load(f)
if not isinstance(keys, dict) or "frames" not in keys:
    sys.exit("keyframes: expected {\"frames\": [...]}")
kf = keys["frames"]
if not isinstance(kf, list) or not kf:
    sys.exit("keyframes: frames must be a non-empty list")
prev = -1
for i, k in enumerate(kf):
    if set(k) != {"frame", "position", "lookAt"}:
        sys.exit(f"keyframes[{i}]: expected exactly frame/position/lookAt")
    if not isinstance(k["frame"], int) or k["frame"] <= prev:
        sys.exit(f"keyframes[{i}]: frame numbers must be strictly increasing integers")
    prev = k["frame"]
    for field in ("position", "lookAt"):
        v = k[field]
        if not isinstance(v, list) or len(v) != 3 or \
           any(isinstance(c, bool) or not isinstance(c, (int, float)) for c in v):
            sys.exit(f"keyframes[{i}].{field}: expected [x, y, z] numbers")
if kf[0]["frame"] != 0:
    sys.exit("keyframes: first keyframe must be frame 0")
total = kf[-1]["frame"] + 1
render = scene.get("render", {})
width = int(w_o) if w_o else int(render.get("width", 256))
height = int(h_o) if h_o else int(render.get("height", 256))
spp = int(spp_o) if spp_o else int(render.get("spp", 16))
print(f"FRAMES {total} WIDTH {width} HEIGHT {height} SPP {spp}")
for frame in range(total):
    # find surrounding keyframes
    a = kf[0]
    b = kf[-1]
    for k in kf:
        if k["frame"] <= frame:
            a = k
        if k["frame"] >= frame:
            b = k
            break
    if a["frame"] == b["frame"]:
        t = 0.0
    else:
        t = (frame - a["frame"]) / (b["frame"] - a["frame"])
    pos = [a["position"][i] + t * (b["position"][i] - a["position"][i]) for i in range(3)]
    look = [a["lookAt"][i] + t * (b["lookAt"][i] - a["lookAt"][i]) for i in range(3)]
    print(frame, *pos, *look)
EOF
)" || { echo "render-clip.sh: keyframe validation failed" >&2; exit 1; }
PLAN="$(printf '%s\n' "$PLAN" | tr -d '\r')"

read -r _ NFRAMES _ W _ H _ S <<<"$PLAN"
if [ "$ALLOW_LARGE" -eq 0 ]; then
  if [ "$NFRAMES" -gt 48 ] || [ "$((W * H))" -gt 230400 ] || [ "$S" -gt 32 ]; then
    echo "render-clip.sh: refusing ${NFRAMES} frames at ${W}x${H}, ${S} spp on this machine." >&2
    echo "Real renders run on PS5Killer. Re-run with --allow-large to override." >&2
    exit 1
  fi
fi

FRAME_ARGS=()
[ -n "$SPP" ] && FRAME_ARGS+=(--spp "$SPP")
[ -n "$INTEGRATOR" ] && FRAME_ARGS+=(--integrator "$INTEGRATOR")
[ -n "$WIDTH" ] && FRAME_ARGS+=(--width "$WIDTH")
[ -n "$HEIGHT" ] && FRAME_ARGS+=(--height "$HEIGHT")
[ -n "$PBRT_BIN" ] && FRAME_ARGS+=(--pbrt "$PBRT_BIN")

echo "$PLAN" | tail -n +2 > "$WORK/plan.txt"

# A worker walks the plan in order and renders every frame it can
# claim. Claims are atomic (mkdir succeeds for exactly one worker), so
# with two workers the faster device simply takes more frames.
# Appends "frame device seconds" to frames.txt per rendered frame.
worker() {
  local dev="$1" frame px py pz lx ly lz t0 t1
  while read -r frame px py pz lx ly lz; do
    [ -e "$WORK/failed" ] && return 1
    mkdir "$WORK/claim/$frame" 2>/dev/null || continue
    echo "render-clip.sh: frame $frame/$((NFRAMES - 1)) on $dev"
    t0="$(date +%s.%N)"
    if ! PBRT_BIN="${PBRT_BIN:-}" bash "$SCRIPT_DIR/render-frame.sh" "$SCENE" \
        "$FRAMES/frame_$(printf '%04d' "$frame").png" \
        --seed "$SEED" --nthreads "$NTHREADS" --device "$dev" \
        --camera-position "$px" "$py" "$pz" \
        --camera-lookat "$lx" "$ly" "$lz" \
        "${FRAME_ARGS[@]}"; then
      echo "render-clip.sh: frame $frame failed on $dev" >&2
      : > "$WORK/failed"
      return 1
    fi
    t1="$(date +%s.%N)"
    echo "$frame $dev $(awk -v a="$t0" -v b="$t1" 'BEGIN { printf "%.2f", b - a }')" >> "$FRAMES/frames.txt"
  done < "$WORK/plan.txt"
}

if [ "$DEVICE" = both ]; then
  # Preflight: the GPU worker must be able to render this scene, or
  # the split would silently become CPU-only (or PBRT would swap in
  # volpath for a CPU-only integrator).
  PROBE_ARGS=()
  [ -n "$INTEGRATOR" ] && PROBE_ARGS+=(--integrator "$INTEGRATOR")
  [ -n "$PBRT_BIN" ] && PROBE_ARGS+=(--pbrt "$PBRT_BIN")
  PBRT_BIN="${PBRT_BIN:-}" bash "$SCRIPT_DIR/render-frame.sh" "$SCENE" "$WORK/probe.png" \
    --device gpu --resolve-device "${PROBE_ARGS[@]}" >/dev/null || {
    echo "render-clip.sh: --device both needs a GPU build and a path/volpath integrator" >&2; exit 1; }
  echo "render-clip.sh: splitting $NFRAMES frames across GPU and CPU ($NTHREADS threads)"
  GPU_EXIT=0; CPU_EXIT=0
  worker gpu & GPU_PID=$!
  worker cpu & CPU_PID=$!
  wait "$GPU_PID" || GPU_EXIT=$?
  wait "$CPU_PID" || CPU_EXIT=$?
  if [ "$GPU_EXIT" -ne 0 ] || [ "$CPU_EXIT" -ne 0 ]; then
    echo "render-clip.sh: split render failed (gpu worker exit $GPU_EXIT, cpu worker exit $CPU_EXIT)" >&2
    exit 1
  fi
else
  worker "$DEVICE"
fi

# Fail closed unless every frame exists.
for ((f = 0; f < NFRAMES; f++)); do
  [ -s "$FRAMES/frame_$(printf '%04d' "$f").png" ] || {
    echo "render-clip.sh: frame $f missing" >&2; exit 1; }
done
sort -n -o "$FRAMES/frames.txt" "$FRAMES/frames.txt"
echo "render-clip.sh: frames by device: $(awk '{ n[$2]++ } END { for (d in n) printf "%s=%d ", d, n[d] }' "$FRAMES/frames.txt")"

if [ "$NO_VIDEO" -eq 1 ]; then
  echo "render-clip.sh: --no-video: $NFRAMES frames in $FRAMES (no mp4 written)"
  exit 0
fi

mkdir -p "$(dirname "$OUT")"
ffmpeg -y -v error -framerate "$FPS" -i "$FRAMES/frame_%04d.png" \
  -c:v libx264 -crf 18 -pix_fmt yuv420p "$OUT"
[ -s "$OUT" ] || { echo "render-clip.sh: ffmpeg produced no output at $OUT" >&2; exit 1; }
echo "render-clip.sh: wrote $OUT ($NFRAMES frames, ${W}x${H}, ${FPS} fps)"
