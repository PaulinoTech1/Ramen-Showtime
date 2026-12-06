"""Generalized EDL-to-FFmpeg timeline renderer (Phase 1).

Replaces hardcoded 10s mix scripts with a project-driven FFmpeg pipeline:
- V1 video track with topmost-clip overlap resolution and black gap frames.
- Audio mixing across A1, A2, and V1 embedded audio honoring mute, solo,
  gainDb, fadeIn, fadeOut, pan, and positive/negative offsetMs.
- Uses sample-exact silence concatenation (anullsrc + concat) instead of
  adelay, preserving the repo's verified timing guarantee from scripts/mix-scene.sh.
- Verifies finished MP4 with ffprobe and 1-second RMS audio metering.
"""

from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .color_grade import get_grade_vf


@dataclass(frozen=True)
class ExportPreset:
    id: str
    label: str
    width: int
    height: int
    crf: int
    x264_preset: str
    audio_bitrate: str


EXPORT_PRESETS: Dict[str, ExportPreset] = {
    "draft_720p": ExportPreset(
        id="draft_720p",
        label="Draft 720p (Fast, CRF 23)",
        width=1280,
        height=720,
        crf=23,
        x264_preset="veryfast",
        audio_bitrate="160k",
    ),
    "master_1080p": ExportPreset(
        id="master_1080p",
        label="Master 1080p (CRF 18)",
        width=1920,
        height=1080,
        crf=18,
        x264_preset="medium",
        audio_bitrate="192k",
    ),
    "high_1080p": ExportPreset(
        id="high_1080p",
        label="High 1080p (CRF 14)",
        width=1920,
        height=1080,
        crf=14,
        x264_preset="slow",
        audio_bitrate="256k",
    ),
}


def probe_media(path: Path) -> Dict[str, Any]:
    """Inspect a media file with ffprobe and return duration, dimensions, and audio presence."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe not found on PATH")
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path.name}: {proc.stderr.strip()}")
    info = json.loads(proc.stdout or "{}")
    fmt = info.get("format", {})
    streams = info.get("streams", [])
    duration = float(fmt.get("duration") or 0.0)
    width: Optional[int] = None
    height: Optional[int] = None
    has_video = False
    has_audio = False
    for st in streams:
        ctype = st.get("codec_type")
        if ctype == "video" and not has_video:
            has_video = True
            width = int(st.get("width") or 0) or None
            height = int(st.get("height") or 0) or None
            if duration <= 0 and st.get("duration"):
                duration = float(st["duration"])
        elif ctype == "audio":
            has_audio = True
            if duration <= 0 and st.get("duration"):
                duration = float(st["duration"])
    kind = "video" if has_video else "audio"
    return {
        "kind": kind,
        "duration": round(max(0.0, duration), 6),
        "width": width,
        "height": height,
        "has_audio": has_audio,
        "has_video": has_video,
    }


def _clip_duration(clip: Dict[str, Any]) -> float:
    return max(0.0, float(clip.get("out", 0.0)) - float(clip.get("in", 0.0)))


def _clip_end(clip: Dict[str, Any]) -> float:
    return float(clip.get("start", 0.0)) + _clip_duration(clip)


def _is_audible(clip: Dict[str, Any], clips: List[Dict[str, Any]]) -> bool:
    if clip.get("muted"):
        return False
    any_solo = any(bool(c.get("solo")) for c in clips)
    if any_solo and not clip.get("solo"):
        return False
    return True


def resolve_video_segments(
    clips: List[Dict[str, Any]],
    total_duration: float,
    asset_map: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Resolve non-overlapping V1 intervals across [0, total_duration].

    Matches timeline-core.js videoClipAt(): at any time t, the covering V1 clip
    with the greatest `start` wins; uncovered regions become black gaps.
    """
    v1_clips: List[Dict[str, Any]] = []
    for c in clips:
        if c.get("track") != "V1" or c.get("placeholder"):
            continue
        fname = c.get("fileName")
        if not fname or fname not in asset_map:
            continue
        if _clip_duration(c) <= 1e-4:
            continue
        v1_clips.append(c)

    boundaries = {0.0, total_duration}
    for c in v1_clips:
        s = max(0.0, min(total_duration, float(c["start"])))
        e = max(0.0, min(total_duration, _clip_end(c)))
        if e > s + 1e-4:
            boundaries.add(round(s, 6))
            boundaries.add(round(e, 6))

    pts = sorted(boundaries)
    segments: List[Dict[str, Any]] = []
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        dur = b - a
        if dur < 1e-4:
            continue
        mid = (a + b) / 2.0
        covering = [c for c in v1_clips if float(c["start"]) <= mid < _clip_end(c)]
        if covering:
            covering.sort(key=lambda c: float(c["start"]), reverse=True)
            top = covering[0]
            src_in = float(top["in"]) + (a - float(top["start"]))
            segments.append(
                {
                    "kind": "clip",
                    "start": a,
                    "end": b,
                    "duration": dur,
                    "clip_id": top.get("id"),
                    "name": top.get("name", "Clip"),
                    "path": asset_map[top["fileName"]]["stored_path"],
                    "src_in": max(0.0, src_in),
                }
            )
        else:
            segments.append({"kind": "gap", "start": a, "end": b, "duration": dur})

    # Merge adjacent identical gaps if any
    merged: List[Dict[str, Any]] = []
    for seg in segments:
        if merged and seg["kind"] == "gap" and merged[-1]["kind"] == "gap":
            merged[-1]["end"] = seg["end"]
            merged[-1]["duration"] += seg["duration"]
        else:
            merged.append(seg)
    return merged


def _run_ffmpeg(cmd: List[str], step_label: str) -> None:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        tail = "\n".join(err.splitlines()[-12:])
        raise RuntimeError(f"FFmpeg failed during {step_label}: {tail}")


def compute_rms_table(video_path: Path, sample_rate: int = 16000) -> List[Dict[str, Any]]:
    """Compute 1-second RMS dB readings across the output audio stream."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return []
    proc = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(video_path),
            "-map",
            "0:a:0",
            "-f",
            "f32le",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        return []
    data = proc.stdout
    n = len(data) // 4
    if n == 0:
        return []
    samples = struct.unpack(f"<{n}f", data[: n * 4])
    table: List[Dict[str, Any]] = []
    for sec_idx, offset in enumerate(range(0, n, sample_rate)):
        seg = samples[offset : offset + sample_rate]
        if not seg:
            continue
        rms = math.sqrt(sum(s * s for s in seg) / len(seg))
        db = 20.0 * math.log10(rms) if rms > 1e-12 else -99.0
        table.append({"second": sec_idx, "rms_db": round(db, 1)})
    return table


def render_project_to_mp4(
    project: Dict[str, Any],
    assets: List[Dict[str, Any]],
    output_path: Path,
    preset_id: str = "master_1080p",
    grade_id: str = "none",
    loudnorm: bool = False,
    master_fade_sec: float = 0.0,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """Render a Ramen Showtime project JSON + assets into a verified MP4."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")

    preset = EXPORT_PRESETS.get(preset_id, EXPORT_PRESETS["master_1080p"])
    fps = int(project.get("fps") or 30)
    if fps not in (24, 30, 60):
        fps = 30
    clips: List[Dict[str, Any]] = list(project.get("clips") or [])

    asset_map: Dict[str, Dict[str, Any]] = {}
    for a in assets:
        if Path(a["stored_path"]).is_file():
            asset_map[a["file_name"]] = a

    # Calculate total duration from non-placeholder clips that have resolved media
    # (or fall back to all clips if the user wants a black/audio-only timeline).
    total_duration = 0.0
    for c in clips:
        if not c.get("placeholder") and c.get("fileName") in asset_map:
            total_duration = max(total_duration, _clip_end(c))
    if total_duration <= 0.05:
        raise RuntimeError(
            "Timeline has no linked media clips to render. Import media and place/replace a clip first."
        )

    def _emit(pct: float, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    _emit(0.05, f"Planning timeline ({total_duration:.2f}s @ {fps} fps, {preset.width}x{preset.height})")

    video_segments = resolve_video_segments(clips, total_duration, asset_map)
    audio_clips: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for c in clips:
        if c.get("placeholder") or not _is_audible(c, clips):
            continue
        fname = c.get("fileName")
        if not fname or fname not in asset_map:
            continue
        asset = asset_map[fname]
        if not asset.get("has_audio", False):
            continue
        audio_clips.append((c, asset))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ramen_render_") as tmp:
        work = Path(tmp)

        # 1. Build video track segment-by-segment then concat cleanly
        seg_files: List[Path] = []
        n_v = max(1, len(video_segments))
        for idx, seg in enumerate(video_segments):
            _emit(0.10 + 0.35 * (idx / n_v), f"Preparing video segment {idx + 1}/{len(video_segments)}")
            seg_out = work / f"vseg_{idx:04d}.mp4"
            vf = (
                f"scale={preset.width}:{preset.height}:force_original_aspect_ratio=decrease,"
                f"pad={preset.width}:{preset.height}:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"setsar=1,fps={fps},format=yuv420p"
            )
            if seg["kind"] == "gap":
                cmd = [
                    ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-t",
                    f"{seg['duration']:.6f}",
                    "-i",
                    f"color=c=black:s={preset.width}x{preset.height}:r={fps}",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-crf",
                    str(max(12, preset.crf - 2)),
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                    str(seg_out),
                ]
            else:
                cmd = [
                    ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    f"{seg['src_in']:.6f}",
                    "-t",
                    f"{seg['duration']:.6f}",
                    "-i",
                    str(seg["path"]),
                    "-an",
                    "-vf",
                    vf,
                    "-c:v",
                    "libx264",
                    "-crf",
                    str(max(12, preset.crf - 2)),
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                    str(seg_out),
                ]
            _run_ffmpeg(cmd, f"video segment {idx}")
            seg_files.append(seg_out)

        video_track = work / "video_track.mp4"
        if len(seg_files) == 1:
            shutil.copy2(seg_files[0], video_track)
        else:
            concat_list = work / "vconcat.txt"
            concat_list.write_text(
                "\n".join(f"file '{p.as_posix()}'" for p in seg_files) + "\n",
                encoding="utf-8",
            )
            _run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_list),
                    "-c",
                    "copy",
                    str(video_track),
                ],
                "video concat",
            )

        # 2. Build sample-exact audio tracks (silence-concat method, never adelay)
        _emit(0.50, f"Mixing {len(audio_clips)} audible track(s) (sample-exact concat)")
        track_wavs: List[Path] = []
        for idx, (clip, asset) in enumerate(audio_clips):
            shift = float(clip.get("offsetMs") or 0.0) / 1000.0
            span_start = float(clip.get("start", 0.0)) + shift
            span_end = _clip_end(clip) + shift
            vis_start = max(0.0, span_start)
            vis_end = min(total_duration, span_end)
            if vis_end - vis_start < 0.005:
                continue

            src_in = float(clip.get("in", 0.0)) + (vis_start - span_start)
            seg_dur = vis_end - vis_start
            gain_db = float(clip.get("gainDb", 0.0))
            fade_in = max(0.0, float(clip.get("fadeIn", 0.0)))
            fade_out = max(0.0, float(clip.get("fadeOut", 0.0)))
            pan = max(-1.0, min(1.0, float(clip.get("pan", 0.0))))

            # Constant-power stereo pan gains
            angle = (pan + 1.0) * math.pi / 4.0
            left_g = math.cos(angle)
            right_g = math.sin(angle)

            af_parts = [
                "aresample=48000",
                "aformat=channel_layouts=stereo",
                f"volume={gain_db:.2f}dB",
            ]
            if fade_in > 0.001:
                af_parts.append(f"afade=t=in:st=0:d={min(fade_in, seg_dur):.6f}")
            if fade_out > 0.001:
                fo = min(fade_out, seg_dur)
                st = max(0.0, seg_dur - fo)
                af_parts.append(f"afade=t=out:st={st:.6f}:d={fo:.6f}")
            af_parts.append(f"pan=stereo|c0={left_g:.5f}*c0|c1={right_g:.5f}*c1")

            seg_wav = work / f"aseg_{idx:04d}.wav"
            _run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    f"{max(0.0, src_in):.6f}",
                    "-t",
                    f"{seg_dur:.6f}",
                    "-i",
                    str(asset["stored_path"]),
                    "-vn",
                    "-af",
                    ",".join(af_parts),
                    "-c:a",
                    "pcm_s16le",
                    str(seg_wav),
                ],
                f"audio clip {idx}",
            )

            # Pad leading & trailing silence via concat (verified sample-exact)
            full_wav = work / f"atrack_{idx:04d}.wav"
            inputs: List[str] = []
            n_parts = 0
            if vis_start > 0.001:
                inputs.extend(["-f", "lavfi", "-t", f"{vis_start:.6f}", "-i", "anullsrc=r=48000:cl=stereo"])
                n_parts += 1
            inputs.extend(["-i", str(seg_wav)])
            n_parts += 1
            tail = total_duration - vis_end
            if tail > 0.001:
                inputs.extend(["-f", "lavfi", "-t", f"{tail:.6f}", "-i", "anullsrc=r=48000:cl=stereo"])
                n_parts += 1

            if n_parts == 1:
                shutil.copy2(seg_wav, full_wav)
            else:
                labels = "".join(f"[{i}:a]" for i in range(n_parts))
                _run_ffmpeg(
                    [
                        ffmpeg,
                        "-y",
                        "-v",
                        "error",
                        *inputs,
                        "-filter_complex",
                        f"{labels}concat=n={n_parts}:v=0:a=1[a]",
                        "-map",
                        "[a]",
                        "-c:a",
                        "pcm_s16le",
                        str(full_wav),
                    ],
                    f"audio pad {idx}",
                )
            track_wavs.append(full_wav)

        mix_wav = work / "mix_master.wav"
        if not track_wavs:
            _run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-t",
                    f"{total_duration:.6f}",
                    "-i",
                    "anullsrc=r=48000:cl=stereo",
                    "-c:a",
                    "pcm_s16le",
                    str(mix_wav),
                ],
                "silent audio bed",
            )
        elif len(track_wavs) == 1:
            _run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(track_wavs[0]),
                    "-af",
                    "alimiter=limit=0.89",
                    "-c:a",
                    "pcm_s16le",
                    str(mix_wav),
                ],
                "single-track limit",
            )
        else:
            mix_inputs: List[str] = []
            for tw in track_wavs:
                mix_inputs.extend(["-i", str(tw)])
            labels = "".join(f"[{i}:a]" for i in range(len(track_wavs)))
            _run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    *mix_inputs,
                    "-filter_complex",
                    f"{labels}amix=inputs={len(track_wavs)}:normalize=0,alimiter=limit=0.89[a]",
                    "-map",
                    "[a]",
                    "-c:a",
                    "pcm_s16le",
                    str(mix_wav),
                ],
                "audio mix",
            )

        # 3. Final encode & mux
        grade_vf = get_grade_vf(grade_id)
        _emit(0.75, f"Encoding final MP4 ({preset.label}, grade={grade_id})")
        partial_out = output_path.with_suffix(".partial.mp4")
        vf_parts = []
        if grade_vf:
            vf_parts.append(grade_vf)
        if master_fade_sec > 0.05 and total_duration > master_fade_sec * 2.1:
            vf_parts.append(f"fade=t=in:st=0:d={master_fade_sec:.3f}")
            vf_parts.append(f"fade=t=out:st={max(0.0, total_duration - master_fade_sec):.3f}:d={master_fade_sec:.3f}")
        grade_args = ["-vf", ",".join(vf_parts + ["format=yuv420p"])] if vf_parts else []
        af_master = []
        if loudnorm:
            af_master.append("loudnorm=I=-16:TP=-1.5:LRA=11")
        if master_fade_sec > 0.05 and total_duration > master_fade_sec * 2.1:
            af_master.append(f"afade=t=in:st=0:d={master_fade_sec:.3f}")
            af_master.append(f"afade=t=out:st={max(0.0, total_duration - master_fade_sec):.3f}:d={master_fade_sec:.3f}")
        audio_master_args = ["-af", ",".join(af_master)] if af_master else []
        _run_ffmpeg(
            [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-i",
                str(video_track),
                "-i",
                str(mix_wav),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                *grade_args,
                "-c:v",
                "libx264",
                "-crf",
                str(preset.crf),
                "-preset",
                preset.x264_preset,
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                *audio_master_args,
                "-c:a",
                "aac",
                "-b:a",
                preset.audio_bitrate,
                "-shortest",
                str(partial_out),
            ],
            "final mux",
        )
        partial_out.replace(output_path)

    _emit(0.92, "Verifying output streams and audio RMS levels")
    info = probe_media(output_path)
    rms_table = compute_rms_table(output_path)
    peak_rms = max((r["rms_db"] for r in rms_table), default=-99.0)

    _emit(1.0, "Render complete")
    return {
        "file_name": output_path.name,
        "output_path": str(output_path),
        "preset": preset.id,
        "grade": grade_id,
        "loudnorm": bool(loudnorm),
        "master_fade_sec": float(master_fade_sec),
        "fps": fps,
        "width": info["width"] or preset.width,
        "height": info["height"] or preset.height,
        "duration": info["duration"],
        "size_bytes": output_path.stat().st_size,
        "video_segments": len(video_segments),
        "audio_tracks_mixed": len(track_wavs),
        "peak_rms_db": peak_rms,
        "rms_table": rms_table,
    }
