#!/usr/bin/env bash
# upscale-1080p.sh — lanczos upscale of a 720p render to 1920x1080.
#
# This is an upscale, not new detail: the generation pipeline only
# produces 1280x720. Audio is copied untouched.
#
# Usage: scripts/upscale-1080p.sh renders/<scene>.mp4 renders/<scene>-1080p.mp4
# Preset override: PRESET=medium scripts/upscale-1080p.sh in.mp4 out.mp4
# (default preset slow is high quality but slow on shared CPUs.)
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <in.mp4> <out.mp4>" >&2
  exit 2
fi
IN="$1"
OUT="$2"
PRESET="${PRESET:-slow}"
[ -f "$IN" ] || { echo "missing input: $IN" >&2; exit 1; }

W="$(ffprobe -v error -select_streams v:0 -show_entries stream=width -of csv=p=0 "$IN")"
H="$(ffprobe -v error -select_streams v:0 -show_entries stream=height -of csv=p=0 "$IN")"
[ "$W" = "1280" ] && [ "$H" = "720" ] \
  || { echo "refusing ${W}x${H} input: script upscales 1280x720 only" >&2; exit 1; }

mkdir -p "$(dirname "$OUT")"
ffmpeg -y -v error -i "$IN" -vf scale=1920:1080:flags=lanczos \
  -c:v libx264 -crf 17 -preset "$PRESET" -c:a copy "$OUT"
ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,duration \
  -show_entries format=duration,size -of default=noprint_wrappers=1 "$OUT"
