"""NavyFlowForge (04) Native Application Registry Contract (all 6+1 standard endpoints).

Contract verified against D:\\aigemini\\autobotNAVYH\\applications\\sdk_template\\app.py:
1. GET  /health
2. GET  /manifest
3. POST /execute
4. GET  /jobs/{job_id}
5. GET  /jobs/{job_id}/result
6. POST /jobs/{job_id}/cancel
7. GET  /artifacts/{artifact_id}
"""

from __future__ import annotations

import base64
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import ArtifactRecord, Project, RenderJob, Scene
from app.schemas import FlowForgeExecuteRequest, FullPipelineRequest
from app.security import ensure_within_dir, verify_api_key
from app.services.ffmpeg_utils import get_ffmpeg_info
from app.services.job_manager import job_manager
from app.services.pipeline_runner import execute_full_pipeline, execute_project_render
from app.services.settings_store import load_ecosystem_config
from app.services.video_adapters.base import AdapterError, VideoGenRequest
from app.services.video_adapters.registry import get_adapter


STARTED_AT = time.time()
router = APIRouter(tags=["NavyFlowForge Native Contract"])


# 1. GET /health (no auth required by FlowForge)
@router.get("/health")
def flowforge_health(db: Session = Depends(get_db)) -> Dict[str, Any]:
    s = get_settings()
    active = db.query(RenderJob).filter(RenderJob.status.in_(["queued", "running"])).count()
    ff = get_ffmpeg_info()
    return {
        "status": "healthy",
        "service": s.app_name,
        "version": s.app_version,
        "port": s.app_port,
        "ready": ff["ffmpeg_available"] and ff["ffprobe_available"],
        "active_jobs": active,
        "uptime_seconds": int(time.time() - STARTED_AT),
        "ffmpeg_available": ff["ffmpeg_available"],
        "ffprobe_available": ff["ffprobe_available"],
    }


# 2. GET /manifest
@router.get("/manifest", dependencies=[Depends(verify_api_key)])
def flowforge_manifest() -> Dict[str, Any]:
    s = get_settings()
    return {
        "name": s.app_name,
        "service_id": "videoclipmodel-studio-05",
        "version": s.app_version,
        "category": "AI Video Production",
        "icon": "film",
        "description": (
            "Hybrid AI Video & FFmpeg Assembly Studio (05) with Ken Burns, Thai ASS Subtitles, "
            "3-Track Auto-Ducking (-14 LUFS), Pluggable AI Video Adapters, and 01-04 Ecosystem Pipeline."
        ),
        "auth_type": "api_key" if s.videoclip_api_key.strip() else "none",
        "health_check_endpoint": "/health",
        "endpoints": [
            {
                "name": "Assemble Video (FFmpeg Studio)",
                "path": "/execute",
                "http_method": "POST",
                "is_async_job": True,
                "input_schema": [
                    {"name": "scenes", "label": "Scenes List", "data_type": "array", "required": False},
                    {"name": "script", "label": "Full Pipeline Script", "data_type": "text", "required": False},
                ],
                "output_schema": [
                    {"name": "video", "label": "Rendered MP4", "data_type": "video", "required": False},
                    {"name": "output", "label": "Result JSON", "data_type": "json", "required": False},
                ],
                "config_schema": [
                    {
                        "key": "action",
                        "label": "Action",
                        "widget": "select",
                        "default": "render_video",
                        "options": [
                            {"label": "Assemble Video (Scenes -> MP4)", "value": "render_video"},
                            {"label": "Render Existing Project ID", "value": "render_project"},
                            {"label": "Full Pipeline (Script -> 01+02+03 -> MP4)", "value": "full_pipeline"},
                            {"label": "Generate AI Video Clip (Mode 2 Adapter)", "value": "generate_ai_video"},
                        ],
                    },
                    {"key": "title", "label": "Video Title", "widget": "text", "default": "NavyFlowForge Video"},
                    {
                        "key": "aspect_ratio",
                        "label": "Aspect Ratio",
                        "widget": "select",
                        "default": "16:9",
                        "options": [
                            {"label": "16:9 YouTube", "value": "16:9"},
                            {"label": "9:16 TikTok / Reels", "value": "9:16"},
                            {"label": "1:1 Square", "value": "1:1"},
                            {"label": "4:5 Portrait", "value": "4:5"},
                        ],
                    },
                    {
                        "key": "subtitle_style",
                        "label": "Thai Subtitle Style",
                        "widget": "select",
                        "default": "youtube_clean",
                        "options": [
                            {"label": "YouTube Clean", "value": "youtube_clean"},
                            {"label": "TikTok Bold Box", "value": "tiktok_bold_box"},
                            {"label": "Minimal", "value": "minimal"},
                            {"label": "None", "value": "none"},
                        ],
                    },
                    {"key": "ducking_enabled", "label": "BGM Auto-Ducking", "widget": "toggle", "default": True},
                    {"key": "async_mode", "label": "Async Background Job", "widget": "toggle", "default": True},
                ],
            }
        ],
    }


async def _materialize_media(
    *,
    local_path: Optional[str] = None,
    url: Optional[str] = None,
    b64: Optional[str] = None,
    subfolder: str,
    default_ext: str,
) -> Optional[str]:
    settings = get_settings()
    if local_path and Path(local_path).exists():
        return str(Path(local_path).resolve())
    dest_dir = settings.media_path / subfolder
    dest_dir.mkdir(parents=True, exist_ok=True)
    if b64:
        raw = base64.b64decode(b64)
        out = dest_dir / f"ff_{uuid.uuid4().hex[:10]}{default_ext}"
        out.write_bytes(raw)
        return str(out)
    if url:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.get(url, follow_redirects=True)
            r.raise_for_status()
            out = dest_dir / f"ff_{uuid.uuid4().hex[:10]}{default_ext}"
            out.write_bytes(r.content)
            return str(out)
    return None


async def _create_project_from_input(db: Session, payload: Dict[str, Any]) -> Project:
    bgm_path = await _materialize_media(
        local_path=payload.get("bgm_path"),
        url=payload.get("bgm_url"),
        b64=payload.get("bgm_base64"),
        subfolder="bgm",
        default_ext=".mp3",
    )
    audio_cfg = dict(payload.get("audio_config") or {})
    if "ducking_enabled" in payload:
        audio_cfg["ducking_enabled"] = bool(payload["ducking_enabled"])
    proj = Project(
        title=str(payload.get("title") or "NavyFlowForge Render"),
        description="Created via NavyFlowForge /execute",
        aspect_ratio=str(payload.get("aspect_ratio") or "16:9"),
        resolution=str(payload.get("resolution") or "1080p"),
        fps=int(payload.get("fps") or 30),
        image_fit_mode=str(payload.get("image_fit_mode") or "contain_blur"),
        subtitle_style=str(payload.get("subtitle_style") or "youtube_clean"),
        subtitle_config=dict(payload.get("subtitle_config") or {"burn_in": True}),
        bgm_path=bgm_path,
        bgm_metadata=dict(payload.get("bgm_metadata") or {}),
        audio_config=audio_cfg,
        watermark_path=payload.get("watermark_path"),
        watermark_config=dict(payload.get("watermark_config") or {}),
        intro_path=payload.get("intro_path"),
        outro_path=payload.get("outro_path"),
    )
    db.add(proj)
    db.flush()

    scenes_raw: List[Dict[str, Any]] = payload.get("scenes") or []
    for idx, s_in in enumerate(scenes_raw, start=1):
        vis_path = await _materialize_media(
            local_path=s_in.get("visual_path"),
            url=s_in.get("visual_url"),
            b64=s_in.get("visual_base64"),
            subfolder="images",
            default_ext=".png",
        )
        vo_path = await _materialize_media(
            local_path=s_in.get("voice_audio_path"),
            url=s_in.get("voice_audio_url"),
            b64=s_in.get("voice_audio_base64"),
            subfolder="voice",
            default_ext=".mp3",
        )
        sfx_path = await _materialize_media(
            local_path=s_in.get("sfx_audio_path"),
            url=s_in.get("sfx_audio_url"),
            subfolder="sfx",
            default_ext=".wav",
        )
        db.add(
            Scene(
                project_id=proj.id,
                scene_order=int(s_in.get("scene_order") or idx),
                title=str(s_in.get("title") or f"Scene {idx}"),
                narration_text=str(s_in.get("narration_text") or ""),
                subtitle_text=str(s_in.get("subtitle_text") or s_in.get("narration_text") or ""),
                visual_type=str(s_in.get("visual_type") or "image"),
                visual_path=vis_path,
                visual_prompt=str(s_in.get("visual_prompt") or ""),
                voice_audio_path=vo_path,
                voice_provenance=dict(s_in.get("voice_provenance") or {}),
                sfx_audio_path=sfx_path,
                sfx_volume_db=float(s_in.get("sfx_volume_db", -6.0)),
                duration_sec=s_in.get("duration_sec"),
                motion_effect=str(s_in.get("motion_effect") or "zoom_in"),
                motion_intensity=float(s_in.get("motion_intensity", 0.12)),
                transition_type=str(s_in.get("transition_type") or "crossfade"),
                transition_duration=float(s_in.get("transition_duration", 0.5)),
            )
        )
    db.commit()
    db.refresh(proj)
    return proj


async def _run_bg_render(job_id: str, project_id: str, category: str) -> None:
    try:
        await execute_project_render(job_id=job_id, project_id=project_id, category=category)
    except Exception:
        pass


async def _run_bg_pipeline(job_id: str, req: FullPipelineRequest) -> None:
    try:
        await execute_full_pipeline(job_id=job_id, req=req)
    except Exception:
        pass


# 3. POST /execute
@router.post("/execute", dependencies=[Depends(verify_api_key)])
async def flowforge_execute(
    req: FlowForgeExecuteRequest,
    background_tasks: BackgroundTasks,
    x_idempotency_key: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if x_idempotency_key:
        existing = db.query(RenderJob).filter(RenderJob.idempotency_key == x_idempotency_key).first()
        if existing:
            return job_manager.serialize_job(existing)

    inp = req.input or {}
    action = str(inp.get("action") or ("full_pipeline" if inp.get("script") and not inp.get("scenes") else "render_video"))
    async_mode = bool(inp.get("async_mode", True))
    category = str(inp.get("category") or "flowforge")

    # Action: Mode 2 AI Video Adapter
    if action == "generate_ai_video":
        cfg = load_ecosystem_config(db)
        adapter_name = str(inp.get("adapter") or cfg.get("default_ai_video_adapter") or "gemini_veo")
        prompt = str(inp.get("prompt") or "").strip()
        if not prompt:
            raise HTTPException(status_code=400, detail={"error_code": "MISSING_PROMPT", "error_message": "prompt is required."})
        try:
            adapter = get_adapter(adapter_name)
            res = await adapter.generate(
                VideoGenRequest(
                    prompt=prompt,
                    image_path=inp.get("image_path"),
                    duration_sec=float(inp.get("duration_sec", 5.0)),
                    aspect_ratio=str(inp.get("aspect_ratio") or "16:9"),
                    output_dir=get_settings().media_path / "ai_video",
                ),
                cfg,
            )
        except AdapterError as exc:
            raise HTTPException(status_code=422, detail=exc.to_dict()) from exc
        job = job_manager.create_job(db, job_type="ai_video", input_payload=inp, idempotency_key=x_idempotency_key)
        art = job_manager.register_artifact(db, disk_path=res.video_path, job_id=job.id)
        job.status = "completed"
        job.progress = 100.0
        job.stage = "Completed"
        job.output_data = {"adapter": res.adapter_name, "model": res.model_name, "video_path": str(res.video_path)}
        job.artifact_references = [art]
        db.commit()
        return job_manager.serialize_job(job)

    # Action: Full Pipeline (Script -> 01+02+03 -> 05)
    if action == "full_pipeline":
        pipe_req = FullPipelineRequest(
            title=str(inp.get("title") or "NavyFlowForge Pipeline Video"),
            script=str(inp.get("script") or ""),
            aspect_ratio=inp.get("aspect_ratio", "9:16"),
            resolution=inp.get("resolution", "1080p"),
            subtitle_style=inp.get("subtitle_style", "tiktok_bold_box"),
            voice=str(inp.get("voice") or "1"),
            voice_mode=str(inp.get("voice_mode") or "edge"),
            image_style=str(inp.get("image_style") or "cinematic"),
            bgm_track_id=inp.get("bgm_track_id"),
            bgm_path=inp.get("bgm_path"),
            ducking_enabled=bool(inp.get("ducking_enabled", True)),
            use_voicestudio=bool(inp.get("use_voicestudio", True)),
            use_picmodel=bool(inp.get("use_picmodel", True)),
            use_musicforge=bool(inp.get("use_musicforge", False)),
            category=category,
            async_mode=async_mode,
            callback_url=req.callback_url,
            callback_secret=req.callback_secret,
        )
        job = job_manager.create_job(
            db,
            job_type="full_pipeline",
            input_payload=inp,
            idempotency_key=x_idempotency_key,
            callback_url=req.callback_url,
            callback_secret=req.callback_secret,
        )
        if async_mode:
            background_tasks.add_task(_run_bg_pipeline, job.id, pipe_req)
            return job_manager.serialize_job(job)
        try:
            await execute_full_pipeline(job.id, pipe_req)
        except Exception as exc:
            raise HTTPException(status_code=400, detail={"job_id": job.id, "status": "failed", "error_message": str(exc)}) from exc
        db.expire_all()
        return job_manager.serialize_job(db.get(RenderJob, job.id))

    # Action: Render existing project_id OR ad-hoc scenes payload
    project_id = inp.get("project_id")
    if project_id:
        proj = db.get(Project, str(project_id))
        if not proj:
            raise HTTPException(status_code=404, detail={"error_code": "PROJECT_NOT_FOUND", "error_message": "Project not found."})
    else:
        if not inp.get("scenes"):
            raise HTTPException(
                status_code=400,
                detail={"error_code": "MISSING_SCENES", "error_message": "Provide either 'project_id', 'scenes', or 'script' in input."},
            )
        proj = await _create_project_from_input(db, inp)

    job = job_manager.create_job(
        db,
        job_type="flowforge_execute",
        project_id=proj.id,
        total_scenes=len(proj.scenes),
        input_payload=inp,
        idempotency_key=x_idempotency_key,
        callback_url=req.callback_url,
        callback_secret=req.callback_secret,
    )

    if async_mode:
        background_tasks.add_task(_run_bg_render, job.id, proj.id, category)
        return job_manager.serialize_job(job)

    try:
        await execute_project_render(job_id=job.id, project_id=proj.id, category=category)
    except Exception as exc:
        db.expire_all()
        j = db.get(RenderJob, job.id)
        raise HTTPException(
            status_code=400,
            detail={
                "job_id": job.id,
                "status": "failed",
                "error_code": j.error_code if j else "EXECUTE_FAILED",
                "error_message": str(exc),
            },
        ) from exc

    db.expire_all()
    done = db.get(RenderJob, job.id)
    serialized = job_manager.serialize_job(done)
    return {**serialized, **(done.output_data or {})}


# 4. GET /jobs/{job_id}
@router.get("/jobs/{job_id}", dependencies=[Depends(verify_api_key)])
def flowforge_get_job(job_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    job = db.get(RenderJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"error_code": "JOB_NOT_FOUND", "error_message": "Job not found."})
    return {
        "job_id": job.id,
        "status": job.status,
        "progress": job.progress,
        "stage": job.stage,
        "current_scene": job.current_scene,
        "total_scenes": job.total_scenes,
        "eta_seconds": job.eta_seconds,
        "processing_time_ms": job.processing_time_ms,
        "error_code": job.error_code,
        "error_message": job.error_message,
    }


# 5. GET /jobs/{job_id}/result
@router.get("/jobs/{job_id}/result", dependencies=[Depends(verify_api_key)])
def flowforge_get_job_result(job_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    job = db.get(RenderJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"error_code": "JOB_NOT_FOUND", "error_message": "Job not found."})
    if job.status != "completed":
        raise HTTPException(
            status_code=409,
            detail={"error_code": "JOB_NOT_READY", "error_message": f"Job status is '{job.status}'."},
        )
    return {
        "job_id": job.id,
        "status": "completed",
        "output_data": job.output_data or {},
        "artifact_references": job.artifact_references or [],
        "processing_time_ms": job.processing_time_ms,
    }


# 6. POST /jobs/{job_id}/cancel
@router.post("/jobs/{job_id}/cancel", dependencies=[Depends(verify_api_key)])
def flowforge_cancel_job(job_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    job = job_manager.request_cancel(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"error_code": "JOB_NOT_FOUND", "error_message": "Job not found."})
    return {"job_id": job.id, "status": job.status, "message": "Cancellation requested."}


# 7. GET /artifacts/{artifact_id}
@router.get("/artifacts/{artifact_id}", dependencies=[Depends(verify_api_key)])
def flowforge_download_artifact(artifact_id: str, db: Session = Depends(get_db)) -> FileResponse:
    art = db.get(ArtifactRecord, artifact_id)
    if not art:
        raise HTTPException(status_code=404, detail={"error_code": "ARTIFACT_NOT_FOUND", "error_message": "Artifact not found."})
    disk = Path(art.disk_path)
    if not disk.exists():
        raise HTTPException(status_code=404, detail={"error_code": "FILE_MISSING", "error_message": "Artifact missing on disk."})
    settings = get_settings()
    try:
        safe_path = ensure_within_dir(disk, settings.outputs_path)
    except HTTPException:
        safe_path = ensure_within_dir(disk, settings.media_path)
    return FileResponse(path=safe_path, filename=art.filename, media_type=art.mime_type)
