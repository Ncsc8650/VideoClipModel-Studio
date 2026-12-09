"""Studio REST API: Projects, Scenes, Media Upload, Render Jobs, Video Library, and SSE Events."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Project, RenderJob, RenderedVideo, Scene
from app.schemas import (
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    RenderRequest,
    RenderedVideoRead,
    SceneCreate,
    SceneRead,
    SceneUpdate,
    VideoCategoryUpdate,
)
from app.security import AuthActor, ensure_within_dir, require_auth, sanitize_filename
from app.services.ffmpeg_utils import ASPECT_DIMENSIONS, get_ffmpeg_info, get_media_duration
from app.services.job_manager import job_manager
from app.services.pipeline_runner import execute_project_render


router = APIRouter(prefix="/api/v1", tags=["Studio"])


@router.get("/system")
def system_info() -> Dict[str, Any]:
    s = get_settings()
    return {
        "service": s.app_name,
        "version": s.app_version,
        "port": s.app_port,
        "database_backend": "sqlite" if s.database_url.startswith("sqlite") else "postgresql",
        "ffmpeg": get_ffmpeg_info(),
        "aspect_presets": ASPECT_DIMENSIONS,
    }


@router.get("/events")
async def sse_events() -> StreamingResponse:
    return StreamingResponse(
        job_manager.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _ensure_project_access(proj: Optional[Project], actor: AuthActor) -> Project:
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    if not actor.is_admin and proj.owner_id != actor.user_id:
        raise HTTPException(status_code=403, detail={"error_code": "FORBIDDEN", "error_message": "You do not have access to this project."})
    return proj


def _ensure_video_access(vid: Optional[RenderedVideo], actor: AuthActor) -> RenderedVideo:
    if not vid:
        raise HTTPException(status_code=404, detail="Video not found.")
    if not actor.is_admin and vid.owner_id != actor.user_id:
        raise HTTPException(status_code=403, detail={"error_code": "FORBIDDEN", "error_message": "You do not have access to this video."})
    return vid


# -------------------- Media Upload --------------------
@router.post("/media/upload")
async def upload_media(
    file: UploadFile = File(...),
    kind: str = Form(default="general"),  # image | video | voice | sfx | bgm | watermark | intro | outro
    _actor: AuthActor = Depends(require_auth),
) -> Dict[str, Any]:
    settings = get_settings()
    safe_kind = sanitize_filename(kind, fallback="general")
    target_dir = settings.media_path / safe_kind
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_filename(file.filename or "upload.bin")
    unique_name = f"{uuid.uuid4().hex[:8]}_{safe_name}"
    dest = ensure_within_dir(target_dir / unique_name, settings.media_path)

    content = await file.read()
    dest.write_bytes(content)

    duration: Optional[float] = None
    if safe_kind in ("voice", "sfx", "bgm", "video", "intro", "outro"):
        try:
            duration = round(get_media_duration(dest), 3)
        except Exception:
            duration = None

    rel_url = f"/media/{safe_kind}/{unique_name}"
    return {
        "filename": unique_name,
        "kind": safe_kind,
        "path": str(dest),
        "url": rel_url,
        "size_bytes": len(content),
        "duration_sec": duration,
    }


# -------------------- Projects CRUD --------------------
@router.get("/projects", response_model=List[ProjectRead])
def list_projects(
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> List[Project]:
    q = db.query(Project)
    if not actor.is_admin:
        q = q.filter(Project.owner_id == actor.user_id)
    return q.order_by(Project.updated_at.desc()).all()


@router.post("/projects", response_model=ProjectRead, status_code=201)
def create_project(
    payload: ProjectCreate,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Project:
    proj = Project(
        owner_id=actor.user_id,
        title=payload.title,
        description=payload.description,
        aspect_ratio=payload.aspect_ratio,
        resolution=payload.resolution,
        fps=payload.fps,
        image_fit_mode=payload.image_fit_mode,
        subtitle_style=payload.subtitle_style,
        subtitle_config=payload.subtitle_config.model_dump(),
        bgm_path=payload.bgm_path,
        bgm_metadata=payload.bgm_metadata,
        audio_config=payload.audio_config.model_dump(),
        watermark_path=payload.watermark_path,
        watermark_config=payload.watermark_config.model_dump(),
        intro_path=payload.intro_path,
        outro_path=payload.outro_path,
    )
    db.add(proj)
    db.flush()

    for idx, sc_in in enumerate(payload.scenes):
        sc = Scene(
            project_id=proj.id,
            scene_order=sc_in.scene_order if sc_in.scene_order is not None else idx + 1,
            title=sc_in.title or f"Scene {idx + 1}",
            narration_text=sc_in.narration_text,
            subtitle_text=sc_in.subtitle_text or sc_in.narration_text,
            visual_type=sc_in.visual_type,
            visual_path=sc_in.visual_path,
            visual_prompt=sc_in.visual_prompt,
            ai_video_adapter=sc_in.ai_video_adapter,
            voice_audio_path=sc_in.voice_audio_path,
            voice_provenance=sc_in.voice_provenance,
            sfx_audio_path=sc_in.sfx_audio_path,
            sfx_volume_db=sc_in.sfx_volume_db,
            duration_sec=sc_in.duration_sec,
            motion_effect=sc_in.motion_effect,
            motion_intensity=sc_in.motion_intensity,
            transition_type=sc_in.transition_type,
            transition_duration=sc_in.transition_duration,
        )
        db.add(sc)

    db.commit()
    db.refresh(proj)
    return proj


@router.get("/projects/{project_id}", response_model=ProjectRead)
def get_project(
    project_id: str,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Project:
    return _ensure_project_access(db.get(Project, project_id), actor)


@router.put("/projects/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Project:
    proj = _ensure_project_access(db.get(Project, project_id), actor)
    for field, val in payload.model_dump(exclude_unset=True).items():
        setattr(proj, field, val)
    db.commit()
    db.refresh(proj)
    return proj


@router.delete("/projects/{project_id}")
def delete_project(
    project_id: str,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    proj = _ensure_project_access(db.get(Project, project_id), actor)
    db.delete(proj)
    db.commit()
    return {"deleted": True, "project_id": project_id}


# -------------------- Scenes CRUD --------------------
@router.post("/projects/{project_id}/scenes", response_model=SceneRead, status_code=201)
def add_scene(
    project_id: str,
    payload: SceneCreate,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Scene:
    proj = _ensure_project_access(db.get(Project, project_id), actor)
    next_order = payload.scene_order
    if next_order is None:
        max_order = max((s.scene_order for s in proj.scenes), default=0)
        next_order = max_order + 1

    sc = Scene(
        project_id=project_id,
        scene_order=next_order,
        title=payload.title or f"Scene {next_order}",
        narration_text=payload.narration_text,
        subtitle_text=payload.subtitle_text or payload.narration_text,
        visual_type=payload.visual_type,
        visual_path=payload.visual_path,
        visual_prompt=payload.visual_prompt,
        ai_video_adapter=payload.ai_video_adapter,
        voice_audio_path=payload.voice_audio_path,
        voice_provenance=payload.voice_provenance,
        sfx_audio_path=payload.sfx_audio_path,
        sfx_volume_db=payload.sfx_volume_db,
        duration_sec=payload.duration_sec,
        motion_effect=payload.motion_effect,
        motion_intensity=payload.motion_intensity,
        transition_type=payload.transition_type,
        transition_duration=payload.transition_duration,
    )
    db.add(sc)
    db.commit()
    db.refresh(sc)
    return sc


@router.put("/scenes/{scene_id}", response_model=SceneRead)
def update_scene(
    scene_id: str,
    payload: SceneUpdate,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Scene:
    sc = db.get(Scene, scene_id)
    if not sc:
        raise HTTPException(status_code=404, detail="Scene not found.")
    _ensure_project_access(db.get(Project, sc.project_id), actor)
    for field, val in payload.model_dump(exclude_unset=True).items():
        setattr(sc, field, val)
    db.commit()
    db.refresh(sc)
    return sc


@router.delete("/scenes/{scene_id}")
def delete_scene(
    scene_id: str,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    sc = db.get(Scene, scene_id)
    if not sc:
        raise HTTPException(status_code=404, detail="Scene not found.")
    _ensure_project_access(db.get(Project, sc.project_id), actor)
    db.delete(sc)
    db.commit()
    return {"deleted": True, "scene_id": scene_id}


VIDEO_UPLOAD_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


@router.post("/projects/{project_id}/scenes/batch-upload", status_code=201)
async def batch_upload_scenes(
    project_id: str,
    files: List[UploadFile] = File(...),
    motion_effect: str = Form(default="zoom_in"),
    transition_type: str = Form(default="crossfade"),
    duration_sec: Optional[float] = Form(default=None),
    replace_empty_first: bool = Form(default=True),
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Upload multiple images or video clips at once and auto-create ordered storyboard scenes."""
    proj = _ensure_project_access(db.get(Project, project_id), actor)
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    settings = get_settings()
    existing_scenes = (
        db.query(Scene)
        .filter(Scene.project_id == project_id)
        .order_by(Scene.scene_order.asc())
        .all()
    )

    reusable_empty: Optional[Scene] = None
    if replace_empty_first and len(existing_scenes) == 1:
        s0 = existing_scenes[0]
        if not s0.visual_path and not s0.voice_audio_path and not (s0.narration_text or "").strip():
            reusable_empty = s0

    next_order = max((s.scene_order for s in existing_scenes), default=0) + 1
    created: List[Scene] = []

    for idx, up_file in enumerate(files):
        orig_name = up_file.filename or f"scene_{idx + 1}.png"
        ext = Path(orig_name).suffix.lower()
        is_video = (up_file.content_type or "").startswith("video/") or ext in VIDEO_UPLOAD_EXTS
        kind = "video" if is_video else "images"

        target_dir = settings.media_path / kind
        target_dir.mkdir(parents=True, exist_ok=True)
        safe_name = sanitize_filename(orig_name, fallback=f"upload_{idx + 1}.png")
        unique_name = f"{uuid.uuid4().hex[:8]}_{safe_name}"
        dest = ensure_within_dir(target_dir / unique_name, settings.media_path)
        dest.write_bytes(await up_file.read())

        scene_title = Path(orig_name).stem[:80] or f"Scene {idx + 1}"

        if idx == 0 and reusable_empty is not None:
            reusable_empty.title = scene_title
            reusable_empty.visual_type = "video" if is_video else "image"
            reusable_empty.visual_path = str(dest)
            reusable_empty.motion_effect = motion_effect
            reusable_empty.transition_type = transition_type
            if duration_sec is not None and duration_sec > 0.1:
                reusable_empty.duration_sec = duration_sec
            created.append(reusable_empty)
            continue

        sc = Scene(
            project_id=project_id,
            scene_order=next_order,
            title=scene_title,
            visual_type="video" if is_video else "image",
            visual_path=str(dest),
            motion_effect=motion_effect,
            transition_type=transition_type,
            duration_sec=duration_sec if (duration_sec is not None and duration_sec > 0.1) else None,
        )
        db.add(sc)
        created.append(sc)
        next_order += 1

    db.commit()
    for sc in created:
        db.refresh(sc)

    return {
        "created_count": len(created),
        "project_id": project_id,
        "scenes": [SceneRead.model_validate(sc).model_dump() for sc in created],
    }


@router.post("/projects/{project_id}/scenes/reorder")
def reorder_scenes(
    project_id: str,
    scene_ids: List[str],
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    proj = _ensure_project_access(db.get(Project, project_id), actor)
    scene_map = {s.id: s for s in proj.scenes}
    for idx, sid in enumerate(scene_ids, start=1):
        if sid in scene_map:
            scene_map[sid].scene_order = idx
    db.commit()
    return {"reordered": True, "count": len(scene_ids)}


# -------------------- Render & Jobs --------------------
@router.post("/projects/{project_id}/render")
async def render_project(
    project_id: str,
    req: RenderRequest,
    background_tasks: BackgroundTasks,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    proj = _ensure_project_access(db.get(Project, project_id), actor)
    if not proj.scenes:
        raise HTTPException(status_code=400, detail={"error_code": "NO_SCENES", "error_message": "Add at least one scene before rendering."})

    job = job_manager.create_job(
        db,
        job_type="render",
        project_id=project_id,
        total_scenes=len(proj.scenes),
        input_payload=req.model_dump(),
        callback_url=req.callback_url,
        callback_secret=req.callback_secret,
    )

    if req.async_mode:
        background_tasks.add_task(_safe_run_render, job.id, project_id, req.category)
        return job_manager.serialize_job(job)

    try:
        await execute_project_render(job_id=job.id, project_id=project_id, category=req.category)
    except Exception as exc:
        db.expire_all()
        failed_job = db.get(RenderJob, job.id)
        raise HTTPException(
            status_code=400,
            detail={
                "job_id": job.id,
                "status": "failed",
                "error_code": failed_job.error_code if failed_job else "RENDER_FAILED",
                "error_message": str(exc),
            },
        ) from exc

    db.expire_all()
    done_job = db.get(RenderJob, job.id)
    return job_manager.serialize_job(done_job) if done_job else {"job_id": job.id, "status": "completed"}


async def _safe_run_render(job_id: str, project_id: str, category: str) -> None:
    try:
        await execute_project_render(job_id=job_id, project_id=project_id, category=category)
    except Exception:
        pass


@router.get("/jobs")
def list_jobs(
    limit: int = 30,
    _actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rows = db.query(RenderJob).order_by(RenderJob.created_at.desc()).limit(max(1, min(100, limit))).all()
    return [job_manager.serialize_job(j) for j in rows]


# -------------------- Video Library --------------------
@router.get("/videos", response_model=List[RenderedVideoRead])
def list_videos(
    category: Optional[str] = None,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> List[RenderedVideo]:
    q = db.query(RenderedVideo)
    if not actor.is_admin:
        q = q.filter(RenderedVideo.owner_id == actor.user_id)
    if category and category != "all":
        q = q.filter(RenderedVideo.category == category)
    return q.order_by(RenderedVideo.created_at.desc()).all()


@router.patch("/videos/{video_id}", response_model=RenderedVideoRead)
def update_video_meta(
    video_id: str,
    payload: VideoCategoryUpdate,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> RenderedVideo:
    vid = _ensure_video_access(db.get(RenderedVideo, video_id), actor)
    if payload.title is not None:
        vid.title = payload.title
    if payload.category is not None:
        vid.category = payload.category
    db.commit()
    db.refresh(vid)
    return vid


@router.get("/videos/{video_id}/download")
def download_video(
    video_id: str,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> FileResponse:
    vid = _ensure_video_access(db.get(RenderedVideo, video_id), actor)
    if not Path(vid.video_path).exists():
        raise HTTPException(status_code=404, detail="Video file not found.")
    p = ensure_within_dir(Path(vid.video_path), get_settings().outputs_path)
    return FileResponse(path=p, filename=f"{sanitize_filename(vid.title, vid.id)}.mp4", media_type="video/mp4")


@router.get("/videos/{video_id}/srt")
def download_video_srt(
    video_id: str,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> FileResponse:
    vid = _ensure_video_access(db.get(RenderedVideo, video_id), actor)
    if not vid.srt_path or not Path(vid.srt_path).exists():
        raise HTTPException(status_code=404, detail="SRT subtitle file not found.")
    p = ensure_within_dir(Path(vid.srt_path), get_settings().outputs_path)
    return FileResponse(path=p, filename=f"{sanitize_filename(vid.title, vid.id)}.srt", media_type="text/plain; charset=utf-8")


@router.get("/videos/{video_id}/provenance")
def download_video_provenance(
    video_id: str,
    format: str = "json",
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
):
    vid = _ensure_video_access(db.get(RenderedVideo, video_id), actor)
    if format == "txt":
        txt_path = get_settings().outputs_path / f"provenance_{vid.id}.txt"
        if txt_path.exists():
            p = ensure_within_dir(txt_path, get_settings().outputs_path)
            return FileResponse(path=p, filename=f"copyright_report_{vid.id}.txt", media_type="text/plain; charset=utf-8")
    if vid.provenance_path and Path(vid.provenance_path).exists():
        p = ensure_within_dir(Path(vid.provenance_path), get_settings().outputs_path)
        return FileResponse(path=p, filename=f"provenance_{vid.id}.json", media_type="application/json")
    return vid.provenance_manifest


@router.delete("/videos/{video_id}")
def delete_video(
    video_id: str,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    vid = _ensure_video_access(db.get(RenderedVideo, video_id), actor)
    for fpath in (vid.video_path, vid.srt_path, vid.ass_path, vid.provenance_path):
        if fpath:
            p = Path(fpath)
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
    txt_p = get_settings().outputs_path / f"provenance_{vid.id}.txt"
    if txt_p.exists():
        try:
            txt_p.unlink()
        except OSError:
            pass
    db.delete(vid)
    db.commit()
    return {"deleted": True, "video_id": video_id}
