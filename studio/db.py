"""SQLite persistence layer for projects, assets, and render jobs."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class StudioDB:
    """Thread-safe SQLite store for Ramen Showtime Studio."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(str(self.db_path), check_same_thread=False)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            yield conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    fps INTEGER NOT NULL DEFAULT 30,
                    project_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    duration REAL NOT NULL DEFAULT 0,
                    width INTEGER,
                    height INTEGER,
                    has_audio INTEGER NOT NULL DEFAULT 0,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress REAL NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    params_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS custom_materials (
                    name TEXT PRIMARY KEY,
                    material_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS render_frames (
                    job_id TEXT NOT NULL,
                    frame_index INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    elapsed_sec REAL NOT NULL DEFAULT 0,
                    device TEXT NOT NULL DEFAULT 'cpu',
                    denoised INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (job_id, frame_index)
                );

                CREATE TABLE IF NOT EXISTS saved_storyboards (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    storyboard_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    # ---- projects ----

    def list_projects(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, fps, created_at, updated_at FROM projects ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not row:
                return None
            out = dict(row)
            out["data"] = json.loads(out.pop("project_json"))
            return out

    def create_project(
        self,
        title: str,
        fps: int,
        data: Dict[str, Any],
        project_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        pid = project_id or f"proj-{uuid.uuid4().hex[:10]}"
        now = _utc_now()
        payload = json.dumps(data)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (id, title, fps, project_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pid, title, int(fps), payload, now, now),
            )
        return self.get_project(pid)  # type: ignore[return-value]

    def update_project(
        self,
        project_id: str,
        title: str,
        fps: int,
        data: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        now = _utc_now()
        payload = json.dumps(data)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE projects
                SET title = ?, fps = ?, project_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (title, int(fps), payload, now, project_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            return cur.rowcount > 0

    # ---- assets ----

    def list_assets(self, project_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM assets WHERE project_id = ? ORDER BY created_at ASC",
                (project_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["has_audio"] = bool(d["has_audio"])
                out.append(d)
            return out

    def get_asset(self, asset_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["has_audio"] = bool(d["has_audio"])
            return d

    def add_asset(
        self,
        project_id: str,
        file_name: str,
        kind: str,
        stored_path: str,
        duration: float,
        width: Optional[int],
        height: Optional[int],
        has_audio: bool,
        size_bytes: int,
        asset_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        aid = asset_id or f"asset-{uuid.uuid4().hex[:10]}"
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO assets (
                    id, project_id, file_name, kind, stored_path,
                    duration, width, height, has_audio, size_bytes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    aid,
                    project_id,
                    file_name,
                    kind,
                    stored_path,
                    float(duration),
                    width,
                    height,
                    1 if has_audio else 0,
                    int(size_bytes),
                    now,
                ),
            )
        return self.get_asset(aid)  # type: ignore[return-value]

    # ---- jobs ----

    def create_job(
        self,
        kind: str,
        project_id: Optional[str],
        params: Dict[str, Any],
        message: str = "Queued",
    ) -> Dict[str, Any]:
        jid = f"job-{uuid.uuid4().hex[:10]}"
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, project_id, kind, status, progress, message,
                    params_json, result_json, error, created_at, updated_at
                ) VALUES (?, ?, ?, 'queued', 0.0, ?, ?, NULL, NULL, ?, ?)
                """,
                (jid, project_id, kind, message, json.dumps(params), now, now),
            )
        return self.get_job(jid)  # type: ignore[return-value]

    def update_job(
        self,
        job_id: str,
        *,
        status: Optional[str] = None,
        progress: Optional[float] = None,
        message: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        now = _utc_now()
        fields: List[str] = ["updated_at = ?"]
        values: List[Any] = [now]
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if progress is not None:
            fields.append("progress = ?")
            values.append(max(0.0, min(1.0, float(progress))))
        if message is not None:
            fields.append("message = ?")
            values.append(message)
        if result is not None:
            fields.append("result_json = ?")
            values.append(json.dumps(result))
        if error is not None:
            fields.append("error = ?")
            values.append(error)
        values.append(job_id)
        with self._lock, self._connect() as conn:
            cur = conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", values)
            if cur.rowcount == 0:
                return None
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return None
            return self._row_to_job(row)

    def list_jobs(self, project_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if project_id:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
                    (project_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [self._row_to_job(r) for r in rows]

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["params"] = json.loads(d.pop("params_json") or "{}")
        raw_res = d.pop("result_json")
        d["result"] = json.loads(raw_res) if raw_res else None
        return d

    # ---- custom materials ----

    def list_custom_materials(self) -> Dict[str, Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT name, material_json FROM custom_materials ORDER BY name ASC").fetchall()
            return {r["name"]: json.loads(r["material_json"]) for r in rows}

    def upsert_custom_material(self, name: str, material: Dict[str, Any]) -> Dict[str, Any]:
        now = _utc_now()
        payload = json.dumps(material)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO custom_materials (name, material_json, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET material_json = excluded.material_json, updated_at = excluded.updated_at
                """,
                (name, payload, now, now),
            )
        return {"name": name, "material": material}

    def delete_custom_material(self, name: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_materials WHERE name = ?", (name,))
            return cur.rowcount > 0

    # ---- saved storyboards ----

    def list_storyboards(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, prompt, created_at, updated_at FROM saved_storyboards ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_storyboard(self, sb_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM saved_storyboards WHERE id = ?", (sb_id,)).fetchone()
            if not row:
                return None
            out = dict(row)
            out["storyboard"] = json.loads(out.pop("storyboard_json"))
            return out

    def save_storyboard(self, title: str, prompt: str, storyboard: Dict[str, Any], sb_id: Optional[str] = None) -> Dict[str, Any]:
        sid = sb_id or storyboard.get("id") or f"sb-{uuid.uuid4().hex[:10]}"
        now = _utc_now()
        payload = json.dumps(storyboard)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO saved_storyboards (id, title, prompt, storyboard_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET title = excluded.title, prompt = excluded.prompt,
                    storyboard_json = excluded.storyboard_json, updated_at = excluded.updated_at
                """,
                (sid, title, prompt, payload, now, now),
            )
        return self.get_storyboard(sid)  # type: ignore[return-value]

    def delete_storyboard(self, sb_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM saved_storyboards WHERE id = ?", (sb_id,))
            return cur.rowcount > 0

    # ---- asset management & mesh lookup ----

    def delete_asset(self, asset_id: str) -> Optional[Dict[str, Any]]:
        asset = self.get_asset(asset_id)
        if not asset:
            return None
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
        return asset

    def list_mesh_assets(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM assets WHERE kind = 'mesh' ORDER BY created_at DESC"
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["has_audio"] = bool(d["has_audio"])
                out.append(d)
            return out

    # ---- frame-level render telemetry ----

    def record_frame(
        self,
        job_id: str,
        frame_index: int,
        status: str,
        elapsed_sec: float = 0.0,
        device: str = "cpu",
        denoised: bool = False,
    ) -> None:
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO render_frames (job_id, frame_index, status, elapsed_sec, device, denoised, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, frame_index) DO UPDATE SET
                    status = excluded.status,
                    elapsed_sec = excluded.elapsed_sec,
                    device = excluded.device,
                    denoised = excluded.denoised,
                    updated_at = excluded.updated_at
                """,
                (job_id, int(frame_index), status, float(elapsed_sec), device, 1 if denoised else 0, now),
            )

    def list_job_frames(self, job_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM render_frames WHERE job_id = ? ORDER BY frame_index ASC",
                (job_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["denoised"] = bool(d["denoised"])
                out.append(d)
            return out
