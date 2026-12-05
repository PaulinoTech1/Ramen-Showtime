"""Configuration and directory layout for Ramen Showtime Studio."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class PS5KillerConfig:
    """Optional remote SSH/Tailscale render worker configuration."""

    host: str = ""
    user: str = "muse-build"
    ssh_key: str = ""
    known_hosts: str = ""
    proxy_command: str = ""
    remote_work_dir: str = r"C:\Users\muse-build.PS5KILLER\hero-frame"
    remote_pbrt_bin: str = r"C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\pbrt.exe"
    remote_imgtool_bin: str = r"C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\imgtool.exe"

    @property
    def configured(self) -> bool:
        return bool(self.host.strip())


@dataclass(frozen=True)
class StudioConfig:
    """Paths and runtime settings for the local Studio server."""

    repo_root: Path
    app_dir: Path
    renderer_dir: Path
    audio_dir: Path
    data_dir: Path
    db_path: Path
    assets_dir: Path
    renders_dir: Path
    jobs_dir: Path
    pbrt_bin: Optional[str]
    imgtool_bin: Optional[str]
    ps5killer: PS5KillerConfig


def load_config(
    repo_root: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> StudioConfig:
    """Resolve repo paths, studio_data directories, and optional worker config."""
    root = (repo_root or Path(__file__).resolve().parent.parent).resolve()
    d_dir = (
        Path(data_dir).resolve()
        if data_dir is not None
        else Path(os.environ.get("RAMEN_STUDIO_DATA", str(root / "studio_data"))).resolve()
    )

    assets_dir = d_dir / "assets"
    renders_dir = d_dir / "renders"
    jobs_dir = d_dir / "jobs"
    for path in (d_dir, assets_dir, renders_dir, jobs_dir):
        path.mkdir(parents=True, exist_ok=True)

    # Optional JSON overrides in studio_data/studio_config.json
    file_cfg: dict = {}
    cfg_file = d_dir / "studio_config.json"
    if cfg_file.is_file():
        try:
            file_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            file_cfg = {}

    ps5_raw = file_cfg.get("ps5killer", {}) if isinstance(file_cfg.get("ps5killer"), dict) else {}
    ps5 = PS5KillerConfig(
        host=os.environ.get("PS5KILLER_HOST", ps5_raw.get("host", "")),
        user=os.environ.get("PS5KILLER_USER", ps5_raw.get("user", "muse-build")),
        ssh_key=os.environ.get("PS5KILLER_SSH_KEY", ps5_raw.get("ssh_key", "")),
        known_hosts=os.environ.get("PS5KILLER_KNOWN_HOSTS", ps5_raw.get("known_hosts", "")),
        proxy_command=os.environ.get("PS5KILLER_PROXY_COMMAND", ps5_raw.get("proxy_command", "")),
        remote_work_dir=os.environ.get(
            "PS5KILLER_WORK_DIR",
            ps5_raw.get("remote_work_dir", r"C:\Users\muse-build.PS5KILLER\hero-frame"),
        ),
        remote_pbrt_bin=os.environ.get(
            "PS5KILLER_PBRT_BIN",
            ps5_raw.get(
                "remote_pbrt_bin",
                r"C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\pbrt.exe",
            ),
        ),
        remote_imgtool_bin=os.environ.get(
            "PS5KILLER_IMGTOOL_BIN",
            ps5_raw.get(
                "remote_imgtool_bin",
                r"C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\imgtool.exe",
            ),
        ),
    )

    pbrt_bin = os.environ.get("PBRT_BIN") or file_cfg.get("pbrt_bin") or None
    imgtool_bin = os.environ.get("IMGTOOL") or file_cfg.get("imgtool_bin") or None

    return StudioConfig(
        repo_root=root,
        app_dir=root / "app",
        renderer_dir=root / "renderer",
        audio_dir=root / "audio",
        data_dir=d_dir,
        db_path=d_dir / "studio.db",
        assets_dir=assets_dir,
        renders_dir=renders_dir,
        jobs_dir=jobs_dir,
        pbrt_bin=pbrt_bin,
        imgtool_bin=imgtool_bin,
        ps5killer=ps5,
    )
