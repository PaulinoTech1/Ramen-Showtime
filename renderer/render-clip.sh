#!/usr/bin/env bash
# render-clip.sh — render a frame range for a camera move, stitch to mp4.
#
# Usage:
#   render-clip.sh SCENE.json KEYS.json OUT.mp4 [--fps N] [--spp N]
#     [--integrator NAME] [--width W] [--height H] [--seed N]
#     [--nthreads N] [--pbrt PATH] [--allow-large]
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
  sed -n '2,13p' "$0" >&2
  exit 2
}

[ "$#" -ge 3 ] || usage
SCENE="$1"; KEYS="$2"; OUT="$3"; shift 3
FPS="24"; SPP=""; INTEGRATOR=""; WIDTH=""; HEIGHT=""; SEED="0"
NTHREADS="2"; PBRT_BIN="${PBRT_BIN:-}"; ALLOW_LARGE=0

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
    *) echo "render-clip.sh: unknown option: $1" >&2; usage;;
  esac
done

[ -f "$SCENE" ] || { echo "render-clip.sh: scene not found: $SCENE" >&2; exit 1; }
[ -f "$KEYS" ] || { echo "render-clip.sh: keyframes not found: $KEYS" >&2; exit 1; }
command -v ffmpeg >/dev/null || { echo "render-clip.sh: ffmpeg not found" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/frames"

# Validate keyframes, resolve resolution/spp, emit per-frame cameras.
# Output: first line "FRAMES n WIDTH w HEIGHT h SPP s", then one
# "frame px py pz lx ly lz" line per frame.
PLAN="$(python3 - "$SCENE" "$KEYS" "$SPP" "$WIDTH" "$HEIGHT" <<'EOF'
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
while read -r frame px py pz lx ly lz; do
  echo "render-clip.sh: frame $frame/$((NFRAMES - 1))"
  PBRT_BIN="${PBRT_BIN:-}" bash "$SCRIPT_DIR/render-frame.sh" "$SCENE" \
    "$WORK/frames/frame_$(printf '%04d' "$frame").png" \
    --seed "$SEED" --nthreads "$NTHREADS" \
    --camera-position "$px" "$py" "$pz" \
    --camera-lookat "$lx" "$ly" "$lz" \
    "${FRAME_ARGS[@]}"
done < "$WORK/plan.txt"

mkdir -p "$(dirname "$OUT")"
ffmpeg -y -v error -framerate "$FPS" -i "$WORK/frames/frame_%04d.png" \
  -c:v libx264 -crf 18 -pix_fmt yuv420p "$OUT"
[ -s "$OUT" ] || { echo "render-clip.sh: ffmpeg produced no output at $OUT" >&2; exit 1; }
echo "render-clip.sh: wrote $OUT ($NFRAMES frames, ${W}x${H}, ${FPS} fps)"
