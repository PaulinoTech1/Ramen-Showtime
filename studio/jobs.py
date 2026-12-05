"""Background job runner with WebSocket live status broadcasting."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional, Set

from fastapi import WebSocket

from .db import StudioDB


class JobManager:
    """Executes background render/validation jobs and notifies WebSocket listeners."""

    def __init__(self, db: StudioDB, max_workers: int = 2) -> None:
        self.db = db
        self.executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ramen-job")
        self._sockets: Set[WebSocket] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._sockets.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._sockets.discard(ws)

    def _broadcast_sync(self, job: Dict[str, Any]) -> None:
        if not self._loop or not self._sockets:
            return

        async def _send_all() -> None:
            dead = []
            payload = {"type": "job_update", "job": job}
            for ws in list(self._sockets):
                try:
                    await ws.send_json(payload)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self._sockets.discard(ws)

        try:
            asyncio.run_coroutine_threadsafe(_send_all(), self._loop)
        except RuntimeError:
            pass

    def submit(
        self,
        *,
        kind: str,
        project_id: Optional[str],
        params: Dict[str, Any],
        fn: Callable[[Callable[[float, str], None]], Dict[str, Any]],
    ) -> Dict[str, Any]:
        job = self.db.create_job(kind=kind, project_id=project_id, params=params, message="Queued")
        job_id = job["id"]
        self._broadcast_sync(job)

        def _runner() -> None:
            def _progress(pct: float, msg: str) -> None:
                updated = self.db.update_job(job_id, status="running", progress=pct, message=msg)
                if updated:
                    self._broadcast_sync(updated)

            started = self.db.update_job(job_id, status="running", progress=0.01, message="Starting")
            if started:
                self._broadcast_sync(started)
            try:
                result = fn(_progress)
                done = self.db.update_job(
                    job_id,
                    status="done",
                    progress=1.0,
                    message="Complete",
                    result=result,
                )
                if done:
                    self._broadcast_sync(done)
            except Exception as exc:
                failed = self.db.update_job(
                    job_id,
                    status="failed",
                    message="Failed",
                    error=str(exc),
                )
                if failed:
                    self._broadcast_sync(failed)

        self.executor.submit(_runner)
        return job

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False)
