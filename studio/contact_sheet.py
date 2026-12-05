"""5-frame contact-sheet filmstrip generator & portable RTX 3090 Ti render bundle exporter."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from .config import StudioConfig
from .director import compile_shot_sequence
from .render_pipeline import QUALITY_LADDERS, render_single_lookdev_frame


def generate_contact_sheet(
    cfg: StudioConfig,
    shot: Dict[str, Any],
    output_png: Path,
    spp: int = 16,
) -> Dict[str, Any]:
    """Render 5 key frames (0%, 25%, 50%, 75%, 100%) and tile them into a horizontal filmstrip."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")

    work_dir = cfg.jobs_dir / f"sheet_{shot.get('id', 'shot')}"
    compiled = compile_shot_sequence(cfg, shot, work_dir / "scenes", width=640, height=360, spp=spp, film="rgb")
    total = compiled["total_frames"]
    indices = [
        0,
        max(0, int(round((total - 1) * 0.25))),
        max(0, int(round((total - 1) * 0.50))),
        max(0, int(round((total - 1) * 0.75))),
        max(0, total - 1),
    ]

    tile_dir = work_dir / "tiles"
    tile_dir.mkdir(parents=True, exist_ok=True)
    backend_used = "previz_3d"
    for k, f_idx in enumerate(indices):
        tile_png = tile_dir / f"tile_{k:02d}.png"
        res = render_single_lookdev_frame(cfg, shot, f_idx, tile_png, spp=spp)
        backend_used = res["backend"]

    output_png.parent.mkdir(parents=True, exist_ok=True)
    partial = output_png.with_suffix(".partial.png")
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(tile_dir / "tile_%02d.png"),
            "-vf",
            "scale=320:180,tile=5x1:padding=4:color=0x16171c",
            str(partial),
        ],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    partial.replace(output_png)
    return {
        "file_name": output_png.name,
        "frames": indices,
        "total_frames": total,
        "backend": backend_used,
        "size_bytes": output_png.stat().st_size,
    }


def export_portable_3090ti_bundle(
    cfg: StudioConfig,
    storyboard: Dict[str, Any],
    ladder_id: str,
    out_zip: Path,
) -> Dict[str, Any]:
    """Export a self-contained ZIP of validated per-frame PBRT scenes + unattended 3090 Ti PowerShell runner."""
    ladder = QUALITY_LADDERS.get(ladder_id, QUALITY_LADDERS["pbrt_prod_1080p"])
    shots = list(storyboard.get("shots") or [])
    if not shots:
        raise RuntimeError("Storyboard has no shots to export")

    converter = str(cfg.renderer_dir / "scene_to_pbrt.py")
    parts_root = cfg.renderer_dir / "scenes" / "hero_frame" / "parts"
    ext = "exr" if ladder.film == "gbuffer" else "png"

    with tempfile.TemporaryDirectory(prefix="ramen_bundle_") as tmp:
        bundle_root = Path(tmp) / "ramen_3090ti_bundle"
        bundle_root.mkdir(parents=True)
        (bundle_root / "storyboard.json").write_text(json.dumps(storyboard, indent=2), encoding="utf-8")

        manifest_shots: List[Dict[str, Any]] = []
        total_frames = 0
        for idx, shot in enumerate(shots):
            shot_slug = f"shot_{idx + 1:02d}"
            shot_dir = bundle_root / shot_slug
            scenes_dir = shot_dir / "scenes"
            compiled = compile_shot_sequence(
                cfg,
                shot,
                scenes_dir,
                width=ladder.width,
                height=ladder.height,
                spp=ladder.spp,
                film=ladder.film,
            )
            # Also pre-convert frame 0 as a quick verification sample
            pbrt_sample = shot_dir / "frame_0000.pbrt"
            cmd = [
                sys.executable,
                converter,
                str(scenes_dir / "frame_0000.json"),
                str(pbrt_sample),
                "--output-image",
                f"frame_0000.{ext}",
            ]
            if parts_root.is_dir():
                cmd.extend(["--asset-root", str(parts_root)])
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            total_frames += compiled["total_frames"]
            manifest_shots.append(
                {
                    "slug": shot_slug,
                    "name": shot.get("name", shot_slug),
                    "fps": int(shot.get("fps") or 24),
                    "total_frames": compiled["total_frames"],
                    "film": ladder.film,
                    "ext": ext,
                }
            )

        manifest = {
            "ladder": ladder.id,
            "width": ladder.width,
            "height": ladder.height,
            "spp": ladder.spp,
            "film": ladder.film,
            "denoise": ladder.denoise,
            "total_frames": total_frames,
            "shots": manifest_shots,
        }
        (bundle_root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        # Unattended PowerShell 3090 Ti batch render script with --skip-existing resume
        ps1 = f"""# Unattended RTX 3090 Ti PBRT-v4 + OptiX Denoise Batch Render Runner
# Generated by Ramen Showtime Studio ({ladder.label})
param(
    [string]$PbrtExe = $env:PBRT_BIN,
    [string]$ImgtoolExe = $env:IMGTOOL,
    [string]$RepoRoot = ".."
)
$ErrorActionPreference = "Stop"
if (-not $PbrtExe) {{ $PbrtExe = "C:\\Users\\muse-build.PS5KILLER\\hero-frame\\pbrt-v4\\build\\Release\\pbrt.exe" }}
if (-not $ImgtoolExe) {{ $ImgtoolExe = Join-Path (Split-Path $PbrtExe -Parent) "imgtool.exe" }}
$Converter = Join-Path $RepoRoot "renderer\\scene_to_pbrt.py"
$PartsRoot = Join-Path $RepoRoot "renderer\\scenes\\hero_frame\\parts"
$Manifest = Get-Content (Join-Path $PSScriptRoot "manifest.json") | ConvertFrom-Json

foreach ($shot in $Manifest.shots) {{
    $shotDir = Join-Path $PSScriptRoot $shot.slug
    $framesDir = Join-Path $shotDir "frames"
    $pngDir = Join-Path $shotDir "png"
    New-Item -ItemType Directory -Force -Path $framesDir, $pngDir | Out-Null
    Write-Host "=== Rendering $($shot.slug) ($($shot.total_frames) frames @ $($Manifest.spp) spp) ===" -ForegroundColor Cyan

    for ($f = 0; $f -lt $shot.total_frames; $f++) {{
        $pad = $f.ToString("0000")
        $finalPng = Join-Path $pngDir "frame_$pad.png"
        if ((Test-Path $finalPng) -and ((Get-Item $finalPng).Length -gt 0)) {{
            continue
        }}
        $jsonPath = Join-Path $shotDir "scenes\\frame_$pad.json"
        $pbrtPath = Join-Path $shotDir "scenes\\frame_$pad.pbrt"
        $rawOut = Join-Path $framesDir "frame_$pad.$($shot.ext)"
        $partial = Join-Path $framesDir "frame_$pad.partial.$($shot.ext)"

        & python $Converter $jsonPath $pbrtPath --output-image $partial --asset-root $PartsRoot
        & $PbrtExe --gpu --seed $f --spp $Manifest.spp --outfile $partial $pbrtPath
        Move-Item -Force $partial $rawOut

        if ($shot.ext -eq "exr") {{
            $dnOut = Join-Path $framesDir "frame_$pad.denoised.exr"
            & $ImgtoolExe denoise-optix --outfile $dnOut $rawOut
            & $ImgtoolExe convert --aces-filmic --outfile $finalPng $dnOut
        }} else {{
            Copy-Item -Force $rawOut $finalPng
        }}
    }}

    $outMp4 = Join-Path $PSScriptRoot "$($shot.slug)_$($Manifest.ladder).mp4"
    & ffmpeg -y -v error -framerate $shot.fps -i (Join-Path $pngDir "frame_%04d.png") -c:v libx264 -crf 16 -pix_fmt yuv420p -movflags +faststart $outMp4
    Write-Host "Wrote $outMp4" -ForegroundColor Green
}}
"""
        (bundle_root / "render-all-3090ti.ps1").write_text(ps1, encoding="utf-8")

        out_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(bundle_root.rglob("*")):
                if item.is_file():
                    zf.write(item, item.relative_to(bundle_root.parent))

    return {
        "file_name": out_zip.name,
        "ladder": ladder.id,
        "shots": len(manifest_shots),
        "total_frames": total_frames,
        "size_bytes": out_zip.stat().st_size,
    }
