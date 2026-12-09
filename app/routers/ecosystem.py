"""Ecosystem Hub API: Live Health Monitor, Settings, One-Click Import (01-03), AI Video Adapters & Full Pipeline."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Project, Scene
from app.schemas import (
    AIVideoGenerateRequest,
    EcosystemConfigPayload,
    FullPipelineRequest,
    MusicImportRequest,
    PicTriggerRequest,
    VoiceTriggerRequest,
)
from app.security import AuthActor, require_admin, require_auth
from app.services.connectors import (
    check_all_ecosystem_health,
    download_musicforge_track,
    fetch_musicforge_tracks,
    fetch_picmodel_storyboards,
    fetch_voicestudio_voices,
    generate_image_from_picmodel,
    generate_voice_from_voicestudio,
    import_storyboard_from_picmodel,
)
from app.services.job_manager import job_manager
from app.services.pipeline_runner import execute_full_pipeline
from app.services.settings_store import load_ecosystem_config, mask_sensitive_config, save_ecosystem_config
from app.services.video_adapters.base import AdapterError, VideoGenRequest
from app.services.video_adapters.registry import get_adapter, get_adapters_status


router = APIRouter(prefix="/api/v1/ecosystem", tags=["Ecosystem & AI Adapters"])


@router.get("/settings", dependencies=[Depends(require_admin)])
def get_ecosystem_settings(db: Session = Depends(get_db)) -> Dict[str, Any]:
    cfg = load_ecosystem_config(db)
    return mask_sensitive_config(cfg)


@router.put("/settings", dependencies=[Depends(require_admin)])
def update_ecosystem_settings(
    payload: EcosystemConfigPayload,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    import os

    updated = save_ecosystem_config(db, payload.model_dump(exclude_unset=True))
    if os.getenv("DISABLE_AUTO_JSON_SYNC", "").lower() not in ("1", "true", "yes"):
        from app.services.json_sync import sync_all_integration_jsons

        sync_all_integration_jsons(app=request.app, db=db)
    return mask_sensitive_config(updated)


@router.get("/manifest.json")
def get_ecosystem_manifest_json(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Return live machine-readable Ecosystem Manifest JSON for external apps."""
    from app.services.json_sync import build_ecosystem_manifest

    return build_ecosystem_manifest(db)


@router.post("/sync-json", dependencies=[Depends(require_admin)])
def trigger_sync_integration_jsons(request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Manually regenerate all integration JSON files (n8n, FlowForge, Ecosystem, OpenAPI)."""
    from app.services.json_sync import sync_all_integration_jsons

    written = sync_all_integration_jsons(app=request.app, db=db)
    return {"synced": True, "files": written}


@router.get("/health", dependencies=[Depends(require_auth)])
async def ecosystem_health(db: Session = Depends(get_db)) -> Dict[str, Any]:
    cfg = load_ecosystem_config(db)
    services = await check_all_ecosystem_health(cfg)
    adapters = await get_adapters_status(cfg)
    return {
        "services": services,
        "video_adapters": adapters,
    }


@router.get("/adapters", dependencies=[Depends(require_auth)])
async def list_video_adapters(db: Session = Depends(get_db)) -> Dict[str, Any]:
    cfg = load_ecosystem_config(db)
    return {"adapters": await get_adapters_status(cfg)}


# -------------------- Mode 2: Pluggable AI Video Generation (Zero Fake Outputs) --------------------
@router.post("/ai-video/generate", dependencies=[Depends(require_auth)])
async def trigger_ai_video_generation(req: AIVideoGenerateRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cfg = load_ecosystem_config(db)
    settings = get_settings()
    try:
        adapter = get_adapter(req.adapter)
        res = await adapter.generate(
            VideoGenRequest(
                prompt=req.prompt,
                image_path=req.image_path,
                duration_sec=req.duration_sec,
                aspect_ratio=req.aspect_ratio,
                output_dir=settings.media_path / "ai_video",
            ),
            cfg,
        )
    except AdapterError as exc:
        # Zero Fake Outputs: return explicit failed status & error_code
        raise HTTPException(status_code=422, detail=exc.to_dict()) from exc

    if req.scene_id:
        sc = db.get(Scene, req.scene_id)
        if sc:
            sc.visual_type = "ai_video"
            sc.visual_path = str(res.video_path)
            sc.ai_video_adapter = res.adapter_name
            db.commit()

    return {
        "status": "completed",
        "adapter": res.adapter_name,
        "model": res.model_name,
        "video_path": str(res.video_path),
        "video_url": f"/media/ai_video/{res.video_path.name}",
        "duration_sec": res.duration_sec,
        "provider_job_id": res.provider_job_id,
    }


# -------------------- 01 VoiceStudio Connectors --------------------
@router.get("/voicestudio/voices")
async def proxy_voicestudio_voices(db: Session = Depends(get_db)) -> Any:
    cfg = load_ecosystem_config(db)
    try:
        return await fetch_voicestudio_voices(cfg)
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"error_code": "VOICESTUDIO_UNAVAILABLE", "error_message": str(exc)}) from exc


@router.post("/voicestudio/generate", dependencies=[Depends(require_auth)])
async def trigger_voicestudio_tts(req: VoiceTriggerRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cfg = load_ecosystem_config(db)
    settings = get_settings()
    try:
        audio_path, provenance = await generate_voice_from_voicestudio(
            cfg,
            text=req.text,
            voice=req.voice,
            mode=req.mode,
            rate=req.rate,
            dest_dir=settings.media_path / "voice",
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"error_code": "VOICESTUDIO_ERROR", "error_message": str(exc)}) from exc

    if req.scene_id:
        sc = db.get(Scene, req.scene_id)
        if sc:
            sc.voice_audio_path = str(audio_path)
            sc.voice_provenance = provenance
            db.commit()

    return {
        "status": "completed",
        "audio_path": str(audio_path),
        "audio_url": f"/media/voice/{audio_path.name}",
        "provenance": provenance,
    }


# -------------------- 02 PicModel Connectors --------------------
@router.get("/picmodel/storyboards")
async def proxy_picmodel_storyboards(db: Session = Depends(get_db)) -> Any:
    cfg = load_ecosystem_config(db)
    try:
        return await fetch_picmodel_storyboards(cfg)
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"error_code": "PICMODEL_UNAVAILABLE", "error_message": str(exc)}) from exc


@router.post("/picmodel/generate", dependencies=[Depends(require_auth)])
async def trigger_picmodel_image(req: PicTriggerRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cfg = load_ecosystem_config(db)
    settings = get_settings()
    try:
        img_path = await generate_image_from_picmodel(
            cfg,
            prompt=req.prompt,
            aspect_ratio=req.aspect_ratio,
            style=req.style,
            dest_dir=settings.media_path / "images",
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"error_code": "PICMODEL_ERROR", "error_message": str(exc)}) from exc

    if req.scene_id:
        sc = db.get(Scene, req.scene_id)
        if sc:
            sc.visual_type = "image"
            sc.visual_path = str(img_path)
            sc.visual_prompt = req.prompt
            db.commit()

    return {
        "status": "completed",
        "image_path": str(img_path),
        "image_url": f"/media/images/{img_path.name}",
    }


@router.post("/picmodel/import-storyboard/{storyboard_id}")
async def import_picmodel_storyboard(
    storyboard_id: str,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cfg = load_ecosystem_config(db)
    settings = get_settings()
    try:
        imported = await import_storyboard_from_picmodel(cfg, storyboard_id, settings.media_path / "images")
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"error_code": "PICMODEL_IMPORT_ERROR", "error_message": str(exc)}) from exc

    proj = Project(
        owner_id=actor.user_id,
        title=imported["title"],
        description=f"Imported from 02 PicModel storyboard {storyboard_id}",
    )
    db.add(proj)
    db.flush()
    for sc in imported["scenes"]:
        db.add(
            Scene(
                project_id=proj.id,
                scene_order=sc["scene_order"],
                title=sc["title"],
                narration_text=sc["narration_text"],
                subtitle_text=sc["narration_text"],
                visual_prompt=sc["visual_prompt"],
                visual_path=sc["visual_path"],
                visual_type="image",
            )
        )
    db.commit()
    return {"status": "imported", "project_id": proj.id, "scene_count": len(imported["scenes"])}


# -------------------- 03 MusicForge Connectors --------------------
@router.get("/musicforge/tracks")
async def proxy_musicforge_tracks(db: Session = Depends(get_db)) -> Any:
    cfg = load_ecosystem_config(db)
    try:
        return {"tracks": await fetch_musicforge_tracks(cfg)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"error_code": "MUSICFORGE_UNAVAILABLE", "error_message": str(exc)}) from exc


@router.post("/musicforge/import", dependencies=[Depends(require_auth)])
async def import_musicforge_track(req: MusicImportRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cfg = load_ecosystem_config(db)
    settings = get_settings()
    try:
        bgm_path, meta = await download_musicforge_track(cfg, req.track_id, settings.media_path / "bgm")
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"error_code": "MUSICFORGE_ERROR", "error_message": str(exc)}) from exc

    if req.project_id:
        proj = db.get(Project, req.project_id)
        if proj:
            proj.bgm_path = str(bgm_path)
            proj.bgm_metadata = meta
            db.commit()

    return {
        "status": "completed",
        "bgm_path": str(bgm_path),
        "bgm_url": f"/media/bgm/{bgm_path.name}",
        "metadata": meta,
    }


# -------------------- One-Click Full Pipeline (01 -> 02 -> 03 -> 05) --------------------
@router.post("/full-pipeline")
async def run_full_pipeline(
    req: FullPipelineRequest,
    background_tasks: BackgroundTasks,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    job = job_manager.create_job(
        db,
        job_type="full_pipeline",
        input_payload={**req.model_dump(), "_owner_id": actor.user_id},
        callback_url=req.callback_url,
        callback_secret=req.callback_secret,
    )
    if req.async_mode:
        background_tasks.add_task(_safe_full_pipeline, job.id, req, actor.user_id)
        return job_manager.serialize_job(job)

    try:
        await execute_full_pipeline(job.id, req, owner_id=actor.user_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail={"job_id": job.id, "status": "failed", "error_message": str(exc)}) from exc

    db.expire_all()
    from app.models import RenderJob

    done = db.get(RenderJob, job.id)
    return job_manager.serialize_job(done) if done else {"job_id": job.id, "status": "completed"}


async def _safe_full_pipeline(job_id: str, req: FullPipelineRequest, owner_id: str | None = None) -> None:
    try:
        await execute_full_pipeline(job_id, req, owner_id=owner_id)
    except Exception:
        pass
