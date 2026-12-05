"""Background job runner with cooperative cancellation and WebSocket broadcasting."""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional, Set

from fastapi import WebSocket

from .db import StudioDB


class JobCancelledError(Exception):
    """Raised by worker functions when a user cancels a running job."""


class JobManager:
    """Executes background render/validation jobs and notifies WebSocket listeners."""

    def __init__(self, db: StudioDB, max_workers: int = 2) -> None:
        self.db = db
        self.executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ramen-job")
        self._sockets: Set[WebSocket] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._cancel_flags: Dict[str, threading.Event] = {}

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._sockets.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._sockets.discard(ws)

    def cancel(self, job_id: str) -> Optional[Dict[str, Any]]:
        ev = self._cancel_flags.get(job_id)
        if ev:
            ev.set()
        job = self.db.get_job(job_id)
        if not job:
            return None
        if job["status"] in ("queued", "running"):
            updated = self.db.update_job(job_id, status="cancelled", message="Cancelled by user")
            if updated:
                self._broadcast_sync(updated)
            return updated
        return job

    def is_cancelled(self, job_id: str) -> bool:
        ev = self._cancel_flags.get(job_id)
        return bool(ev and ev.is_set())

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
        cancel_ev = threading.Event()
        self._cancel_flags[job_id] = cancel_ev
        self._broadcast_sync(job)

        def _runner() -> None:
            def _progress(pct: float, msg: str) -> None:
                if cancel_ev.is_set():
                    raise JobCancelledError("Cancelled by user")
                updated = self.db.update_job(job_id, status="running", progress=pct, message=msg)
                if updated:
                    self._broadcast_sync(updated)

            if cancel_ev.is_set():
                return
            started = self.db.update_job(job_id, status="running", progress=0.01, message="Starting")
            if started:
                self._broadcast_sync(started)
            try:
                result = fn(_progress)
                if cancel_ev.is_set():
                    raise JobCancelledError("Cancelled by user")
                done = self.db.update_job(
                    job_id,
                    status="done",
                    progress=1.0,
                    message="Complete",
                    result=result,
                )
                if done:
                    self._broadcast_sync(done)
            except JobCancelledError:
                cancelled = self.db.update_job(job_id, status="cancelled", message="Cancelled by user")
                if cancelled:
                    self._broadcast_sync(cancelled)
            except Exception as exc:
                failed = self.db.update_job(
                    job_id,
                    status="failed",
                    message="Failed",
                    error=str(exc),
                )
                if failed:
                    self._broadcast_sync(failed)
            finally:
                self._cancel_flags.pop(job_id, None)

        self.executor.submit(_runner)
        return job

    def shutdown(self) -> None:
        for ev in list(self._cancel_flags.values()):
            ev.set()
        self.executor.shutdown(wait=False)
