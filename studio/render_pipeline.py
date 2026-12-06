"""Phase 4, 5, 7: Quality Ladders, Instant 3D Previz Renderer, Resumable PBRT+OptiX Runner, and Automated QC."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import StudioConfig
from .director import compile_shot_sequence
from .ffmpeg_renderer import compute_rms_table, probe_media
from .libraries import LIGHTING_RIGS
from .ply_loader import load_ascii_ply
from .toolchain import probe_toolchain


@dataclass(frozen=True)
class QualityLadder:
    id: str
    label: str
    backend: str  # "previz_3d" | "pbrt"
    width: int
    height: int
    spp: int
    film: str  # "rgb" | "gbuffer"
    denoise: bool
    est_sec_per_frame_3090ti: float


QUALITY_LADDERS: Dict[str, QualityLadder] = {
    "previz_3d_fast": QualityLadder(
        id="previz_3d_fast",
        label="Instant 3D Previz (640x360, Software Camera-Accurate)",
        backend="previz_3d",
        width=640,
        height=360,
        spp=1,
        film="rgb",
        denoise=False,
        est_sec_per_frame_3090ti=0.05,
    ),
    "pbrt_draft_360p": QualityLadder(
        id="pbrt_draft_360p",
        label="PBRT Draft (640x360, 32 spp, PNG)",
        backend="pbrt",
        width=640,
        height=360,
        spp=32,
        film="rgb",
        denoise=False,
        est_sec_per_frame_3090ti=1.2,
    ),
    "pbrt_review_720p": QualityLadder(
        id="pbrt_review_720p",
        label="PBRT Review (1280x720, 256 spp, GBuffer + OptiX Denoise)",
        backend="pbrt",
        width=1280,
        height=720,
        spp=256,
        film="gbuffer",
        denoise=True,
        est_sec_per_frame_3090ti=9.5,
    ),
    "pbrt_prod_1080p": QualityLadder(
        id="pbrt_prod_1080p",
        label="PBRT Production (1920x1080, 1024 spp, GBuffer + OptiX Denoise)",
        backend="pbrt",
        width=1920,
        height=1080,
        spp=1024,
        film="gbuffer",
        denoise=True,
        est_sec_per_frame_3090ti=67.0,
    ),
    "pbrt_insane_1080p": QualityLadder(
        id="pbrt_insane_1080p",
        label="PBRT Insane (1920x1080, 4096 spp, GBuffer + OptiX Denoise)",
        backend="pbrt",
        width=1920,
        height=1080,
        spp=4096,
        film="gbuffer",
        denoise=True,
        est_sec_per_frame_3090ti=232.0,
    ),
}


def estimate_render_budget(total_frames: int, ladder_id: str) -> Dict[str, Any]:
    ladder = QUALITY_LADDERS.get(ladder_id, QUALITY_LADDERS["pbrt_prod_1080p"])
    sec = round(total_frames * ladder.est_sec_per_frame_3090ti, 1)
    return {
        "ladder_id": ladder.id,
        "total_frames": total_frames,
        "est_seconds_3090ti": sec,
        "est_minutes_3090ti": round(sec / 60.0, 1),
        "est_hours_3090ti": round(sec / 3600.0, 2),
    }


# ---- Fast zero-dependency 3D software previz renderer (PPM -> FFmpeg MP4) ----


def _vec_sub(a: List[float], b: List[float]) -> Tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vec_cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _vec_dot(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_norm(a: Tuple[float, float, float]) -> Tuple[float, float, float]:
    mag = math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]) or 1.0
    return (a[0] / mag, a[1] / mag, a[2] / mag)


def _apply_simple_transform(v: List[float], tf: Optional[Dict[str, Any]]) -> List[float]:
    if not tf:
        return v
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    if "scale" in tf:
        sx, sy, sz = tf["scale"]
        x, y, z = x * sx, y * sy, z * sz
    if "rotate" in tf:
        rot = tf["rotate"]
        rots = [rot] if isinstance(rot[0], (int, float)) else rot
        for r in rots:
            ang = math.radians(float(r[0]))
            if abs(r[2]) > 0.5:  # Y-axis rotation
                c, s = math.cos(ang), math.sin(ang)
                x, z = x * c + z * s, -x * s + z * c
    if "translate" in tf:
        tx, ty, tz = tf["translate"]
        x, y, z = x + tx, y + ty, z + tz
    return [x, y, z]


def _render_previz_frame_ppm(scene: Dict[str, Any], bg_rgb: List[int], width: int, height: int) -> bytes:
    """Render a camera-accurate shaded 3D previz frame as binary PPM (P6)."""
    cam = scene["camera"]
    pos = cam["position"]
    look = cam["lookAt"]
    up = cam.get("up", [0.0, 1.0, 0.0])
    fov = float(cam.get("fov", 45.0))

    fwd = _vec_norm(_vec_sub(look, pos))
    right = _vec_norm(_vec_cross(fwd, (up[0], up[1], up[2])))
    cam_up = _vec_cross(right, fwd)
    f_len = 0.5 * height / math.tan(math.radians(fov) * 0.5)
    cx, cy = width * 0.5, height * 0.5

    # Vertical gradient backdrop matching lighting mood
    buf = bytearray(width * height * 3)
    for y in range(height):
        t = y / float(max(1, height - 1))
        r = min(255, int(bg_rgb[0] * (1.2 - 0.5 * t) + 10 * (1.0 - t)))
        g = min(255, int(bg_rgb[1] * (1.2 - 0.5 * t) + 8 * (1.0 - t)))
        b = min(255, int(bg_rgb[2] * (1.2 - 0.5 * t) + 14 * (1.0 - t)))
        row_start = y * width * 3
        row_bytes = bytes((r, g, b)) * width
        buf[row_start : row_start + width * 3] = row_bytes

    light_dir = _vec_norm((-0.45, 0.78, -0.42))
    tris: List[Tuple[float, List[Tuple[float, float]], Tuple[int, int, int]]] = []
    mats = scene.get("materials", {})

    for mesh in scene.get("meshes", []):
        positions = mesh.get("positions")
        indices = mesh.get("indices")
        if (not positions or not indices) and mesh.get("kind") == "ply" and mesh.get("file"):
            try:
                ply_data = load_ascii_ply(Path(mesh["file"]), max_triangles=1200)
                positions = ply_data["positions"]
                indices = ply_data["indices"]
            except Exception:
                continue
        if not positions or not indices:
            continue
        tf = mesh.get("transform") or mesh.get("transformStart")
        mat = mats.get(mesh.get("material", ""), {})
        col = mat.get("reflectance", mat.get("color", [0.7, 0.7, 0.7]))
        base_rgb = (
            int(max(0.0, min(1.0, float(col[0]))) * 255),
            int(max(0.0, min(1.0, float(col[1]))) * 255),
            int(max(0.0, min(1.0, float(col[2]))) * 255),
        )
        world_pts = [_apply_simple_transform(v, tf) for v in positions]
        for i in range(0, len(indices), 3):
            p0, p1, p2 = world_pts[indices[i]], world_pts[indices[i + 1]], world_pts[indices[i + 2]]
            e1 = _vec_sub(p1, p0)
            e2 = _vec_sub(p2, p0)
            normal = _vec_norm(_vec_cross(e1, e2))
            ndotl = max(0.18, abs(_vec_dot(normal, light_dir)))
            shaded = (
                min(255, int(base_rgb[0] * ndotl + 14)),
                min(255, int(base_rgb[1] * ndotl + 12)),
                min(255, int(base_rgb[2] * ndotl + 16)),
            )
            proj: List[Tuple[float, float]] = []
            z_sum = 0.0
            clipped = False
            for wp in (p0, p1, p2):
                rel = _vec_sub(wp, pos)
                cz = _vec_dot(rel, fwd)
                if cz <= 0.15:
                    clipped = True
                    break
                sx = cx + (_vec_dot(rel, right) / cz) * f_len
                sy = cy - (_vec_dot(rel, cam_up) / cz) * f_len
                proj.append((sx, sy))
                z_sum += cz
            if not clipped:
                tris.append((z_sum / 3.0, proj, shaded))

    # Painter's algorithm (back to front)
    tris.sort(key=lambda item: item[0], reverse=True)
    for _, pts, rgb in tris:
        x0, y0 = pts[0]
        x1, y1 = pts[1]
        x2, y2 = pts[2]
        min_x = max(0, int(math.floor(min(x0, x1, x2))))
        max_x = min(width - 1, int(math.ceil(max(x0, x1, x2))))
        min_y = max(0, int(math.floor(min(y0, y1, y2))))
        max_y = min(height - 1, int(math.ceil(max(y0, y1, y2))))
        if min_x >= max_x or min_y >= max_y:
            continue
        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-6:
            continue
        inv_d = 1.0 / denom
        rr, gg, bb = rgb
        for py in range(min_y, max_y + 1):
            py_f = py + 0.5
            row_off = py * width * 3
            for px in range(min_x, max_x + 1):
                px_f = px + 0.5
                w0 = ((y1 - y2) * (px_f - x2) + (x2 - x1) * (py_f - y2)) * inv_d
                w1 = ((y2 - y0) * (px_f - x2) + (x0 - x2) * (py_f - y2)) * inv_d
                w2 = 1.0 - w0 - w1
                if w0 >= 0.0 and w1 >= 0.0 and w2 >= 0.0:
                    idx = row_off + px * 3
                    buf[idx] = rr
                    buf[idx + 1] = gg
                    buf[idx + 2] = bb

    header = f"P6\n{width} {height}\n255\n".encode("ascii")
    return header + bytes(buf)


def qc_video_file(video_path: Path) -> Dict[str, Any]:
    """Automated Phase 7 QC check: stream probe + audio RMS/clipping status."""
    meta = probe_media(video_path)
    rms = compute_rms_table(video_path) if meta.get("has_audio") else []
    peak_rms = max((r["rms_db"] for r in rms), default=-99.0)
    warnings: List[str] = []
    if meta["duration"] <= 0.05:
        warnings.append("Zero or near-zero duration")
    if not meta.get("has_video"):
        warnings.append("Missing video stream")
    if peak_rms > -1.0:
        warnings.append(f"High audio RMS ({peak_rms} dB) — check for clipping")
    return {
        "status": "WARN" if warnings else "PASS",
        "warnings": warnings,
        "width": meta["width"],
        "height": meta["height"],
        "duration": meta["duration"],
        "has_audio": meta["has_audio"],
        "peak_rms_db": peak_rms,
    }


def render_shot_clip(
    cfg: StudioConfig,
    shot: Dict[str, Any],
    output_mp4: Path,
    ladder_id: str = "previz_3d_fast",
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """Compile and render a shot using either Instant 3D Previz or PBRT-v4 (+OptiX denoise)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")

    ladder = QUALITY_LADDERS.get(ladder_id, QUALITY_LADDERS["previz_3d_fast"])
    fps = int(shot.get("fps") or 24)
    shot_work = cfg.jobs_dir / f"shot_{shot['id']}_{ladder.id}"
    scenes_dir = shot_work / "scenes"
    frames_dir = shot_work / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    def _emit(pct: float, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    _emit(0.08, f"Compiling & validating PBRT-v4 sequence for {shot['name']}")
    compiled = compile_shot_sequence(
        cfg,
        shot,
        scenes_dir,
        width=ladder.width,
        height=ladder.height,
        spp=ladder.spp,
        film=ladder.film,
    )
    total_frames = compiled["total_frames"]
    rig = LIGHTING_RIGS.get(shot.get("lighting_rig", ""), LIGHTING_RIGS["chiaroscuro_ramen_shop"])

    if ladder.backend == "previz_3d":
        # Render camera-accurate 3D previz frames (subsampled at 2x speed if long, upsampled to target fps)
        step = 2 if total_frames > 36 else 1
        render_indices = list(range(0, total_frames, step))
        ppm_files: List[Path] = []
        for k, f_idx in enumerate(render_indices):
            if k % 6 == 0 or k == len(render_indices) - 1:
                _emit(0.15 + 0.65 * ((k + 1) / max(1, len(render_indices))), f"Previz 3D frame {f_idx + 1}/{total_frames}")
            scene_data = json.loads((scenes_dir / f"frame_{f_idx:04d}.json").read_text(encoding="utf-8"))
            ppm_bytes = _render_previz_frame_ppm(scene_data, rig["bg_rgb"], ladder.width, ladder.height)
            ppm_path = frames_dir / f"previz_{k:04d}.ppm"
            ppm_path.write_bytes(ppm_bytes)
            ppm_files.append(ppm_path)

        _emit(0.85, "Encoding 3D previz MP4")
        output_mp4.parent.mkdir(parents=True, exist_ok=True)
        partial = output_mp4.with_suffix(".partial.mp4")
        in_fps = max(1.0, fps / float(step))
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-framerate",
                f"{in_fps:.4f}",
                "-i",
                str(frames_dir / "previz_%04d.ppm"),
                "-vf",
                f"fps={fps},format=yuv420p",
                "-c:v",
                "libx264",
                "-crf",
                "20",
                "-preset",
                "veryfast",
                "-movflags",
                "+faststart",
                str(partial),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg previz encode failed: {proc.stderr.strip()}")
        partial.replace(output_mp4)
        qc = qc_video_file(output_mp4)
        _emit(1.0, "3D previz ready")
        return {
            "shot_id": shot["id"],
            "ladder": ladder.id,
            "backend_used": "previz_3d",
            "file_name": output_mp4.name,
            "output_path": str(output_mp4),
            "total_frames": total_frames,
            "pbrt_validated": True,
            "qc": qc,
        }

    # PBRT-v4 production/review/draft path
    tc = probe_toolchain(cfg)
    pbrt_bin = tc["pbrt"]["path"]
    if not pbrt_bin:
        raise RuntimeError(
            "Local pbrt binary not found. Run this job on your RTX 3090 Ti machine with PBRT_BIN set, "
            "or use 'Instant 3D Previz' first to lock framing and timing."
        )

    use_gpu = bool(tc["pbrt"]["gpu_support"] and tc["gpu"]["available"])
    imgtool_bin = tc["imgtool"]["path"]
    do_denoise = bool(ladder.denoise and imgtool_bin and tc["imgtool"]["optix_denoise"])
    ext = "exr" if ladder.film == "gbuffer" else "png"

    png_dir = shot_work / "png_frames"
    png_dir.mkdir(parents=True, exist_ok=True)
    converter = str(cfg.renderer_dir / "scene_to_pbrt.py")

    for f_idx in range(total_frames):
        raw_out = frames_dir / f"frame_{f_idx:04d}.{ext}"
        final_png = png_dir / f"frame_{f_idx:04d}.png"
        if final_png.is_file() and final_png.stat().st_size > 0:
            continue
        _emit(0.12 + 0.75 * (f_idx / max(1, total_frames)), f"PBRT rendering frame {f_idx + 1}/{total_frames}")
        scene_json = scenes_dir / f"frame_{f_idx:04d}.json"
        pbrt_file = scenes_dir / f"frame_{f_idx:04d}.pbrt"
        partial_raw = frames_dir / f"frame_{f_idx:04d}.partial.{ext}"

        subprocess.run(
            [sys.executable, converter, str(scene_json), str(pbrt_file), "--output-image", str(partial_raw), "--asset-root", str(cfg.renderer_dir / "scenes" / "hero_frame" / "parts")],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        pbrt_cmd = [pbrt_bin, "--seed", str(f_idx)]
        if use_gpu:
            pbrt_cmd.append("--gpu")
        pbrt_cmd.extend(["--outfile", str(partial_raw), str(pbrt_file)])
        rproc = subprocess.run(pbrt_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if rproc.returncode != 0 or not partial_raw.is_file():
            raise RuntimeError(f"PBRT failed on frame {f_idx}: {(rproc.stderr or rproc.stdout).strip()}")
        partial_raw.replace(raw_out)

        if ext == "exr" and imgtool_bin:
            src_exr = raw_out
            if do_denoise:
                dn_exr = frames_dir / f"frame_{f_idx:04d}_denoised.exr"
                subprocess.run([imgtool_bin, "denoise-optix", "--outfile", str(dn_exr), str(raw_out)], check=True)
                src_exr = dn_exr
            partial_png = png_dir / f"frame_{f_idx:04d}.partial.png"
            subprocess.run([imgtool_bin, "convert", "--aces-filmic", "--outfile", str(partial_png), str(src_exr)], check=True)
            partial_png.replace(final_png)
        else:
            shutil.copy2(raw_out, final_png)

    _emit(0.90, "Stitching PBRT frames to MP4")
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    partial = output_mp4.with_suffix(".partial.mp4")
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-framerate",
            str(fps),
            "-i",
            str(png_dir / "frame_%04d.png"),
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(partial),
        ],
        check=True,
    )
    partial.replace(output_mp4)
    qc = qc_video_file(output_mp4)
    _emit(1.0, "PBRT shot render complete")
    return {
        "shot_id": shot["id"],
        "ladder": ladder.id,
        "backend_used": "pbrt_gpu" if use_gpu else "pbrt_cpu",
        "optix_denoised": do_denoise,
        "file_name": output_mp4.name,
        "output_path": str(output_mp4),
        "total_frames": total_frames,
        "qc": qc,
    }


def render_single_lookdev_frame(
    cfg: StudioConfig,
    shot: Dict[str, Any],
    frame_index: int,
    output_png: Path,
    spp: int = 32,
) -> Dict[str, Any]:
    """Render one exact scrubbed frame for A/B look-dev (PBRT GPU/CPU if available, else 3D software previz PNG)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")

    work_dir = cfg.jobs_dir / f"lookdev_{shot.get('id', 'shot')}"
    compiled = compile_shot_sequence(cfg, shot, work_dir / "scenes", width=640, height=360, spp=spp, film="rgb")
    clamped_idx = max(0, min(compiled["total_frames"] - 1, int(frame_index)))
    scene_json = work_dir / "scenes" / f"frame_{clamped_idx:04d}.json"
    output_png.parent.mkdir(parents=True, exist_ok=True)

    tc = probe_toolchain(cfg)
    pbrt_bin = tc["pbrt"]["path"]
    if pbrt_bin:
        use_gpu = bool(tc["pbrt"]["gpu_support"] and tc["gpu"]["available"])
        pbrt_file = work_dir / f"lookdev_{clamped_idx:04d}.pbrt"
        partial = output_png.with_suffix(".partial.png")
        parts_root = cfg.renderer_dir / "scenes" / "hero_frame" / "parts"
        cmd = [sys.executable, str(cfg.renderer_dir / "scene_to_pbrt.py"), str(scene_json), str(pbrt_file), "--output-image", str(partial)]
        if parts_root.is_dir():
            cmd.extend(["--asset-root", str(parts_root)])
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        pbrt_cmd = [pbrt_bin, "--seed", str(clamped_idx), "--spp", str(int(spp))]
        if use_gpu:
            pbrt_cmd.append("--gpu")
        pbrt_cmd.extend(["--outfile", str(partial), str(pbrt_file)])
        subprocess.run(pbrt_cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        partial.replace(output_png)
        return {"frame": clamped_idx, "backend": "pbrt_gpu" if use_gpu else "pbrt_cpu", "file_name": output_png.name, "spp": spp}

    # Software 3D previz PNG fallback (works immediately without local PBRT)
    rig = LIGHTING_RIGS.get(shot.get("lighting_rig", ""), LIGHTING_RIGS["chiaroscuro_ramen_shop"])
    scene_data = json.loads(scene_json.read_text(encoding="utf-8"))
    ppm_bytes = _render_previz_frame_ppm(scene_data, rig["bg_rgb"], 640, 360)
    tmp_ppm = work_dir / f"lookdev_{clamped_idx:04d}.ppm"
    tmp_ppm.write_bytes(ppm_bytes)
    subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(tmp_ppm), str(output_png)], check=True)
    return {"frame": clamped_idx, "backend": "previz_3d", "file_name": output_png.name, "spp": 1}
