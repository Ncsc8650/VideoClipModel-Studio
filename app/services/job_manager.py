"""Async Job Manager, Artifact Registry, Webhook Callback, and Real-time SSE Event Bus."""

from __future__ import annotations

import asyncio
import json
import mimetypes
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator, Callable, Deque, Dict, List, Optional

import httpx
from sqlalchemy.orm import Session

from app import database as db_mod
from app.config import get_settings
from app.models import ArtifactRecord, RenderJob
from app.services.provenance import sha256_file


class JobManager:
    """Manages async render/pipeline jobs, cooperative cancellation, and live SSE logs."""

    def __init__(self) -> None:
        self._cancel_flags: Dict[str, bool] = {}
        self._subscribers: List[asyncio.Queue[Dict[str, Any]]] = []
        self._recent_logs: Deque[Dict[str, Any]] = deque(maxlen=250)
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def _emit_sync(self, event: Dict[str, Any]) -> None:
        """Thread-safe event emission into async SSE queues."""
        if event.get("type") == "log":
            self._recent_logs.append(event)
        if self._loop and self._loop.is_running():
            for q in list(self._subscribers):
                self._loop.call_soon_threadsafe(self._safe_put, q, event)
        else:
            for q in list(self._subscribers):
                self._safe_put(q, event)

    @staticmethod
    def _safe_put(q: asyncio.Queue[Dict[str, Any]], item: Dict[str, Any]) -> None:
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def emit_log(self, job_id: str, message: str, level: str = "info") -> None:
        self._emit_sync(
            {
                "type": "log",
                "job_id": job_id,
                "level": level,
                "message": message,
                "ts": datetime.now(timezone.utc).strftime("%H:%M:%S"),
            }
        )

    def emit_job_update(self, job_data: Dict[str, Any]) -> None:
        self._emit_sync({"type": "job_update", "job": job_data})

    async def subscribe(self) -> AsyncGenerator[str, None]:
        q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._subscribers.append(q)
        try:
            # Send initial snapshot of recent logs + active jobs
            yield f"data: {json.dumps({'type': 'init', 'logs': list(self._recent_logs)}, ensure_ascii=False)}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def request_cancel(self, db: Session, job_id: str) -> Optional[RenderJob]:
        job = db.get(RenderJob, job_id)
        if not job:
            return None
        self._cancel_flags[job_id] = True
        if job.status in ("queued", "running"):
            job.status = "cancelled"
            job.stage = "Cancellation requested"
            job.error_code = "CANCELLED"
            job.error_message = "Job cancelled by user."
            db.commit()
            db.refresh(job)
            self.emit_log(job_id, "Cancellation requested by user.", "warn")
            self.emit_job_update(self.serialize_job(job))
        return job

    def is_cancelled(self, job_id: str) -> bool:
        return bool(self._cancel_flags.get(job_id, False))

    def create_job(
        self,
        db: Session,
        *,
        job_type: str,
        project_id: Optional[str] = None,
        total_scenes: int = 0,
        input_payload: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        callback_url: Optional[str] = None,
        callback_secret: Optional[str] = None,
    ) -> RenderJob:
        if idempotency_key:
            existing = db.query(RenderJob).filter(RenderJob.idempotency_key == idempotency_key).first()
            if existing:
                return existing

        job = RenderJob(
            id=f"job_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            job_type=job_type,
            status="queued",
            progress=0.0,
            stage="Queued",
            current_scene=0,
            total_scenes=total_scenes,
            input_payload=input_payload or {},
            artifact_references=[],
            idempotency_key=idempotency_key,
            callback_url=callback_url,
            callback_secret=callback_secret,
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        self._cancel_flags[job.id] = False
        self.emit_job_update(self.serialize_job(job))
        return job

    def register_artifact(
        self,
        db: Session,
        *,
        disk_path: Path,
        job_id: Optional[str] = None,
        video_id: Optional[str] = None,
        filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        resolved = disk_path.resolve()
        fname = filename or resolved.name
        mime_type, _ = mimetypes.guess_type(fname)
        size = resolved.stat().st_size if resolved.exists() else 0
        digest = sha256_file(resolved) if resolved.exists() else ""
        art = ArtifactRecord(
            artifact_id=f"art_{uuid.uuid4().hex[:12]}",
            job_id=job_id,
            video_id=video_id,
            filename=fname,
            mime_type=mime_type or "application/octet-stream",
            size_bytes=size,
            sha256=digest,
            disk_path=str(resolved),
        )
        db.add(art)
        db.commit()
        return {
            "artifact_id": art.artifact_id,
            "filename": art.filename,
            "mime_type": art.mime_type,
            "size_bytes": art.size_bytes,
            "sha256": art.sha256,
            "download_url": f"/artifacts/{art.artifact_id}",
        }

    def update_progress_sync(
        self,
        job_id: str,
        progress: float,
        stage: str,
        current_scene: int = 0,
        total_scenes: int = 0,
        started_perf: Optional[float] = None,
    ) -> None:
        eta: Optional[float] = None
        if started_perf is not None and 2.0 < progress < 100.0:
            elapsed = time.perf_counter() - started_perf
            eta = round(elapsed * ((100.0 - progress) / progress), 1)
        db = db_mod.SessionLocal()
        try:
            job = db.get(RenderJob, job_id)
            if not job or job.status == "cancelled":
                return
            job.status = "running"
            job.progress = round(max(0.0, min(100.0, progress)), 1)
            job.stage = stage
            job.current_scene = current_scene
            if total_scenes:
                job.total_scenes = total_scenes
            job.eta_seconds = eta
            db.commit()
            db.refresh(job)
            self.emit_job_update(self.serialize_job(job))
        finally:
            db.close()

    async def notify_callback(self, callback_url: Optional[str], secret: Optional[str], payload: Dict[str, Any]) -> None:
        if not callback_url:
            return
        headers = {"Content-Type": "application/json"}
        if secret:
            headers["X-Webhook-Secret"] = secret
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                await client.post(callback_url, json=payload, headers=headers)
        except Exception as exc:
            self.emit_log(str(payload.get("job_id", "")), f"Webhook callback failed: {exc}", "warn")

    @staticmethod
    def serialize_job(job: RenderJob) -> Dict[str, Any]:
        return {
            "job_id": job.id,
            "project_id": job.project_id,
            "job_type": job.job_type,
            "status": job.status,
            "progress": job.progress,
            "stage": job.stage,
            "current_scene": job.current_scene,
            "total_scenes": job.total_scenes,
            "eta_seconds": job.eta_seconds,
            "processing_time_ms": job.processing_time_ms,
            "error_code": job.error_code,
            "error_message": job.error_message,
            "output_data": job.output_data,
            "artifact_references": job.artifact_references or [],
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "updated_at": job.updated_at.isoformat() if job.updated_at else None,
        }


job_manager = JobManager()
