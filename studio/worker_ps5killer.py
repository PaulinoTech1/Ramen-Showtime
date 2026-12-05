"""PBRT-v4 scene validator and PS5Killer (RTX 3090 Ti) render worker adapter.

Implements the fail-closed scene conversion check using renderer/scene_to_pbrt.py
and encapsulates the Windows/SSH rules documented in renderer/README.md
(CRLF .cmd wrappers, status marker files, atomic .partial outputs, --skip-existing).
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import PS5KillerConfig, StudioConfig
from .toolchain import probe_toolchain


def validate_scene_json(
    cfg: StudioConfig,
    scene_json_path: Path,
    output_image_name: str = "frame_0000.exr",
    film: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate a JSON scene via renderer/scene_to_pbrt.py without rendering."""
    converter = cfg.renderer_dir / "scene_to_pbrt.py"
    if not converter.is_file():
        raise RuntimeError(f"scene_to_pbrt.py not found at {converter}")
    if not scene_json_path.is_file():
        raise RuntimeError(f"Scene JSON not found: {scene_json_path}")

    with tempfile.TemporaryDirectory(prefix="ramen_pbrt_val_") as tmp:
        out_pbrt = Path(tmp) / "validated.pbrt"
        cmd = [
            sys.executable,
            str(converter),
            str(scene_json_path),
            str(out_pbrt),
            "--output-image",
            output_image_name,
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if proc.returncode != 0:
            return {
                "valid": False,
                "scene": str(scene_json_path),
                "error": (proc.stderr or proc.stdout).strip(),
                "pbrt_bytes": 0,
            }
        pbrt_text = out_pbrt.read_text(encoding="utf-8")
        return {
            "valid": True,
            "scene": str(scene_json_path),
            "pbrt_bytes": len(pbrt_text.encode("utf-8")),
            "pbrt_lines": len(pbrt_text.splitlines()),
            "output_image": output_image_name,
        }


def build_windows_render_cmd(
    pbrt_exe: str,
    scene_pbrt: str,
    outfile: str,
    status_file: str,
    log_file: str,
    *,
    use_gpu: bool = True,
    spp: Optional[int] = None,
    seed: int = 0,
    nthreads: int = 24,
) -> str:
    """Generate a CRLF Windows .cmd wrapper following renderer/README.md gotchas G4-G6.

    - Uses cmd.exe redirection (> log 2>&1 < NUL) to prevent PowerShell Start-Process hangs.
    - Captures ERRORLEVEL immediately on the next line (no intervening echo/rem).
    - Writes a status marker file so SSH disconnects never lose job completion state.
    """
    args = [f'"{pbrt_exe}"']
    if use_gpu:
        args.append("--gpu")
    else:
        args.extend(["--nthreads", str(nthreads)])
    args.extend(["--seed", str(seed)])
    if spp is not None:
        args.extend(["--spp", str(int(spp))])
    args.extend(["--outfile", f'"{outfile}"', f'"{scene_pbrt}"'])
    pbrt_line = " ".join(args)

    lines = [
        "@echo off",
        f'echo RENDER_START=%DATE% %TIME% > "{status_file}"',
        f'{pbrt_line} < NUL > "{log_file}" 2>&1',
        "set RENDER_EXIT=%ERRORLEVEL%",
        f'echo RENDER_END=%DATE% %TIME% >> "{status_file}"',
        f'echo RENDER_EXIT=%RENDER_EXIT% >> "{status_file}"',
        "exit /b %RENDER_EXIT%",
        "",
    ]
    return "\r\n".join(lines)


def build_ssh_base_args(ps5: PS5KillerConfig) -> List[str]:
    """Construct SSH command arguments without bypassing host-key verification."""
    args = ["ssh"]
    if ps5.ssh_key:
        args.extend(["-i", ps5.ssh_key])
    if ps5.known_hosts:
        args.extend(["-o", f"UserKnownHostsFile={ps5.known_hosts}"])
    if ps5.proxy_command:
        args.extend(["-o", f"ProxyCommand={ps5.proxy_command}"])
    args.append(f"{ps5.user}@{ps5.host}")
    return args


def run_pbrt_proof_check(
    cfg: StudioConfig,
    scene_name: str = "cornell.json",
    spp: int = 16,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """Validate a PBRT scene and (if local pbrt is installed) render a proof frame."""
    def _emit(pct: float, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    scene_path = cfg.renderer_dir / "scenes" / scene_name
    _emit(0.15, f"Validating {scene_name} via scene_to_pbrt.py")
    val = validate_scene_json(cfg, scene_path, output_image_name="proof.png")
    if not val["valid"]:
        raise RuntimeError(f"Scene validation failed: {val['error']}")

    tc = probe_toolchain(cfg)
    pbrt_bin = tc["pbrt"]["path"]
    if not pbrt_bin:
        _emit(1.0, "Scene JSON validated (no local pbrt binary; ready for PS5Killer 3090 Ti)")
        return {
            "mode": tc["render_mode"],
            "validated": True,
            "rendered": False,
            "scene": scene_name,
            "pbrt_lines": val["pbrt_lines"],
            "note": (
                "PBRT binary not present on this host. Set PBRT_BIN on the RTX 3090 Ti machine "
                "or configure PS5KILLER_HOST in studio_data/studio_config.json to render frames."
            ),
        }

    # Local PBRT binary is present: render a real proof frame!
    out_png = cfg.renders_dir / f"proof_{scene_path.stem}.png"
    partial_png = out_png.with_suffix(".partial.png")
    use_gpu = bool(tc["pbrt"]["gpu_support"] and tc["gpu"]["available"])
    device_label = "gpu" if use_gpu else "cpu"

    _emit(0.35, f"Rendering {scene_name} proof frame on {device_label.upper()} ({spp} spp)")
    with tempfile.TemporaryDirectory(prefix="ramen_pbrt_run_") as tmp:
        pbrt_file = Path(tmp) / f"{scene_path.stem}.pbrt"
        conv_cmd = [
            sys.executable,
            str(cfg.renderer_dir / "scene_to_pbrt.py"),
            str(scene_path),
            str(pbrt_file),
            "--output-image",
            str(partial_png),
            "--spp",
            str(int(spp)),
        ]
        cproc = subprocess.run(conv_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if cproc.returncode != 0:
            raise RuntimeError(f"Converter failed: {(cproc.stderr or cproc.stdout).strip()}")

        pbrt_cmd = [pbrt_bin, "--seed", "0"]
        if use_gpu:
            pbrt_cmd.append("--gpu")
        pbrt_cmd.extend(["--outfile", str(partial_png), str(pbrt_file)])
        rproc = subprocess.run(pbrt_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if rproc.returncode != 0 or not partial_png.is_file():
            raise RuntimeError(f"pbrt render failed: {(rproc.stderr or rproc.stdout).strip()}")
        partial_png.replace(out_png)

    _emit(1.0, f"Proof frame rendered ({device_label.upper()})")
    return {
        "mode": tc["render_mode"],
        "validated": True,
        "rendered": True,
        "device": device_label,
        "scene": scene_name,
        "file_name": out_png.name,
        "size_bytes": out_png.stat().st_size,
    }
