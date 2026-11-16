#!/usr/bin/env bash
# mix-scene.sh — reproduce the verified Depths of Darkness audio mix.
#
# Drops the clip's generated audio track and mixes real sound effects:
#   flame bed: forge fire crackle, source window 0.5-8.0s, -20 LUFS,
#              fade in 0.8s, fade out over its last 1.0s, placed at 1.5s
#   crow:      rooster crow, source window 2.5-5.5s, -14 LUFS, placed at 7.0s
#
# The mix is built for 10 second clips (the generation pipeline's fixed
# length). It refuses any clip whose duration is not 10 seconds.
#
# Usage: scripts/mix-scene.sh sources/<clip>.mp4 renders/<scene>.mp4
#
# Method note: the delayed tracks are built by concatenating silence
# with the trimmed segment. Do NOT "simplify" this to adelay: an adelay
# based mix silently dropped the leading delay in testing (the crow
# landed at 0s instead of 7s) while the container still claimed 10s.
# The concat construction is sample-exact and verified by the RMS
# table printed at the end of every run.
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <clip.mp4> <out.mp4>" >&2
  exit 2
fi
CLIP="$1"
OUT="$2"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FORGE="$ROOT/audio/forge_fire.mp3"
CROW="$ROOT/audio/medium_rooster_crowing.ogg"

for f in "$CLIP" "$FORGE" "$CROW"; do
  [ -f "$f" ] || { echo "missing input: $f" >&2; exit 1; }
done
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null \
  || { echo "ffmpeg/ffprobe required" >&2; exit 1; }

DUR="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$CLIP")"
DUR_INT="$(printf '%.0f' "$DUR")"
[ "$DUR_INT" -eq 10 ] || { echo "refusing clip of ${DUR}s: mix is built for 10s clips" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# Flame segment: 7.5s window, normalized, fades, 48k mono.
ffmpeg -y -v error -ss 0.5 -t 7.5 -i "$FORGE" -af \
  "loudnorm=I=-20:TP=-1:LRA=11:linear=true,afade=t=in:st=0:d=0.8,afade=t=out:st=6.5:d=1.0,aresample=48000,aformat=channel_layouts=mono" \
  "$WORK/flame_seg.wav"
# Flame track: 1.5s silence + 7.5s segment + 1.0s silence = 10s.
ffmpeg -y -v error -f lavfi -t 1.5 -i anullsrc=r=48000:cl=mono \
  -i "$WORK/flame_seg.wav" -f lavfi -t 1 -i anullsrc=r=48000:cl=mono \
  -filter_complex "[0:a][1:a][2:a]concat=n=3:v=0:a=1[a]" -map "[a]" \
  "$WORK/flame10.wav"

# Crow segment: loud 3s window, normalized, 48k mono.
ffmpeg -y -v error -ss 2.5 -t 3 -i "$CROW" -af \
  "loudnorm=I=-14:TP=-1:LRA=11:linear=true,aresample=48000" \
  "$WORK/crow3.wav"
# Crow track: 7s silence + 3s crow = 10s.
ffmpeg -y -v error -f lavfi -t 7 -i anullsrc=r=48000:cl=mono \
  -i "$WORK/crow3.wav" \
  -filter_complex "[0:a][1:a]concat=n=2:v=0:a=1[a]" -map "[a]" \
  "$WORK/crow10.wav"

# Mix both tracks, limit, mux with the video (generated audio dropped).
ffmpeg -y -v error -i "$WORK/flame10.wav" -i "$WORK/crow10.wav" \
  -filter_complex "[0:a][1:a]amix=inputs=2:normalize=0,alimiter=limit=0.89[a]" \
  -map "[a]" "$WORK/mix10.wav"
mkdir -p "$(dirname "$OUT")"
ffmpeg -y -v error -i "$CLIP" -i "$WORK/mix10.wav" \
  -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -shortest "$OUT"

# Verify: 10s of audio, silence at 0s, flames rising, crow dominant 7-10s.
ffmpeg -v error -i "$OUT" -map 0:a -f f32le -ac 1 -ar 16000 - | python3 -c "
import sys, struct, math
data = sys.stdin.buffer.read()
n = len(data)//4
print('mixed audio seconds:', round(n/16000,2))
samples = struct.unpack('<%df' % n, data[:n*4])
sr = 16000; win = sr
for i in range(0, n, win):
    seg = samples[i:i+win]
    rms = math.sqrt(sum(s*s for s in seg)/len(seg)) if seg else 0
    db = 20*math.log10(rms) if rms > 0 else -99
    print(f'{i/sr:4.0f}s RMS {db:6.1f} dB')
"
ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,duration \
  -of default=noprint_wrappers=1 "$OUT"
