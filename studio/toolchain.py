"""Toolchain & GPU capability discovery for Ramen Showtime Studio."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from .config import StudioConfig


def _run_probe(cmd: list[str], timeout: float = 5.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, "", str(exc)


def _find_pbrt_binary(configured: Optional[str], repo_root: Path) -> Optional[str]:
    candidates: list[str] = []
    if configured:
        candidates.append(configured)
    for name in ("pbrt", "pbrt.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    # Standard repo-documented build locations
    home = Path.home()
    candidates.extend(
        [
            str(home / "workspace" / "pbrt-build" / "pbrt-v4" / "build" / "pbrt"),
            str(home / "hero-frame" / "pbrt-v4" / "build" / "Release" / "pbrt.exe"),
            str(repo_root.parent / "pbrt-v4" / "build" / "pbrt"),
            str(repo_root.parent / "pbrt-v4" / "build" / "Release" / "pbrt.exe"),
        ]
    )
    for cand in candidates:
        p = Path(cand)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def _find_imgtool_binary(configured: Optional[str], pbrt_path: Optional[str]) -> Optional[str]:
    candidates: list[str] = []
    if configured:
        candidates.append(configured)
    if pbrt_path:
        pdir = Path(pbrt_path).parent
        candidates.extend([str(pdir / "imgtool"), str(pdir / "imgtool.exe")])
    for name in ("imgtool", "imgtool.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for cand in candidates:
        p = Path(cand)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def probe_gpu() -> Dict[str, Any]:
    """Check for NVIDIA GPU via nvidia-smi (e.g., RTX 3090 Ti on PS5Killer)."""
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return {"available": False, "name": None, "vram_mb": None, "driver": None}
    rc, out, _ = _run_probe(
        [
            nvsmi,
            "--query-gpu=name,memory.total,driver_version",
            "--format=csv,noheader,nounits",
        ]
    )
    if rc != 0 or not out:
        return {"available": False, "name": None, "vram_mb": None, "driver": None}
    first = out.splitlines()[0]
    parts = [p.strip() for p in first.split(",")]
    name = parts[0] if len(parts) > 0 else None
    vram_mb = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    driver = parts[2] if len(parts) > 2 else None
    return {"available": True, "name": name, "vram_mb": vram_mb, "driver": driver}


def probe_toolchain(cfg: StudioConfig) -> Dict[str, Any]:
    """Probe local ffmpeg, ffprobe, python, GPU, PBRT-v4, imgtool, and PS5Killer config."""
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    ffmpeg_ver = None
    if ffmpeg:
        rc, out, _ = _run_probe([ffmpeg, "-version"])
        if rc == 0 and out:
            ffmpeg_ver = out.splitlines()[0]

    pbrt_path = _find_pbrt_binary(cfg.pbrt_bin, cfg.repo_root)
    pbrt_gpu = False
    if pbrt_path:
        # Note: pbrt --help prints usage to stderr (documented in renderer/README.md G9)
        _, out, err = _run_probe([pbrt_path, "--help"])
        combined = f"{out}\n{err}"
        pbrt_gpu = "--gpu" in combined

    imgtool_path = _find_imgtool_binary(cfg.imgtool_bin, pbrt_path)
    optix_denoise = False
    if imgtool_path:
        _, out, err = _run_probe([imgtool_path, "--help"])
        combined = f"{out}\n{err}"
        optix_denoise = "denoise-optix" in combined

    gpu = probe_gpu()
    converter = cfg.renderer_dir / "scene_to_pbrt.py"

    if pbrt_path and pbrt_gpu and gpu["available"]:
        render_mode = "LOCAL_GPU"
    elif pbrt_path:
        render_mode = "LOCAL_CPU"
    elif cfg.ps5killer.configured:
        render_mode = "REMOTE_PS5KILLER"
    else:
        render_mode = "VALIDATION_ONLY"

    return {
        "host": {
            "platform": platform.system(),
            "release": platform.release(),
            "cpu_count": os.cpu_count() or 1,
            "python": sys.version.split()[0],
        },
        "render_mode": render_mode,
        "ffmpeg": {"available": bool(ffmpeg), "path": ffmpeg, "version": ffmpeg_ver},
        "ffprobe": {"available": bool(ffprobe), "path": ffprobe},
        "gpu": gpu,
        "pbrt": {
            "available": bool(pbrt_path),
            "path": pbrt_path,
            "gpu_support": pbrt_gpu,
        },
        "imgtool": {
            "available": bool(imgtool_path),
            "path": imgtool_path,
            "optix_denoise": optix_denoise,
        },
        "scene_converter": {
            "available": converter.is_file(),
            "path": str(converter),
        },
        "ps5killer_remote": {
            "configured": cfg.ps5killer.configured,
            "host": cfg.ps5killer.host or None,
            "user": cfg.ps5killer.user if cfg.ps5killer.configured else None,
        },
    }
