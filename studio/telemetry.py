"""Live RTX 3090 Ti GPU telemetry, disk/CPU stats, and 1-frame PBRT auto-benchmark."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict

from .config import StudioConfig
from .worker_ps5killer import run_pbrt_proof_check


def get_live_telemetry(cfg: StudioConfig) -> Dict[str, Any]:
    """Return live GPU (utilization, VRAM, temp, power), CPU, and disk free telemetry."""
    disk = shutil.disk_usage(str(cfg.data_dir))
    gpu: Dict[str, Any] = {
        "available": False,
        "name": None,
        "utilization_pct": None,
        "vram_used_mb": None,
        "vram_total_mb": None,
        "temp_c": None,
        "power_w": None,
    }
    nvsmi = shutil.which("nvidia-smi")
    if nvsmi:
        try:
            proc = subprocess.run(
                [
                    nvsmi,
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                    "--format=csv,noheader,nounits",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=4,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
                if len(parts) >= 6:
                    def _num(s: str):
                        try:
                            return float(s)
                        except ValueError:
                            return None

                    gpu = {
                        "available": True,
                        "name": parts[0],
                        "utilization_pct": _num(parts[1]),
                        "vram_used_mb": _num(parts[2]),
                        "vram_total_mb": _num(parts[3]),
                        "temp_c": _num(parts[4]),
                        "power_w": _num(parts[5]),
                    }
        except (OSError, subprocess.TimeoutExpired):
            pass

    return {
        "timestamp": time.time(),
        "cpu_count": os.cpu_count() or 1,
        "disk_free_gb": round(disk.free / (1024 ** 3), 2),
        "disk_total_gb": round(disk.total / (1024 ** 3), 2),
        "gpu": gpu,
    }


def run_hardware_benchmark(cfg: StudioConfig) -> Dict[str, Any]:
    """Run a calibrated 1-frame Cornell benchmark to scale ETA estimates to this machine."""
    t0 = time.perf_counter()
    res = run_pbrt_proof_check(cfg=cfg, scene_name="cornell.json", spp=16)
    elapsed = round(max(0.01, time.perf_counter() - t0), 3)

    # Naive pixel-scaling reference from renderer/README.md (256x256 @ 16 spp -> 1920x1080 @ 1024 spp)
    # 256x256 = 65,536 px; 1920x1080 = 2,073,600 px (~31.64x pixels) * 64x spp = ~2025x scale factor
    if res.get("rendered"):
        est_1080p_1024spp = round(elapsed * 31.64 * 2.5, 1) if res.get("device") == "gpu" else round(elapsed * 2025.0, 1)
    else:
        est_1080p_1024spp = 67.0  # Measured RTX 3090 Ti baseline from renderer/REMAKE-PLAN.md

    return {
        "elapsed_sec": elapsed,
        "rendered_locally": bool(res.get("rendered")),
        "device": res.get("device", "validation_only"),
        "est_1080p_1024spp_sec": est_1080p_1024spp,
        "note": res.get("note") or f"Calibrated on local {res.get('device', 'cpu').upper()} in {elapsed}s",
    }
