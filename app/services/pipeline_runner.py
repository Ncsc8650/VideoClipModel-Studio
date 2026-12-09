"""Render Execution & One-Click Full Pipeline Orchestrator (01 Voice + 02 Pic + 03 Music -> 05 Video)."""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app import database as db_mod
from app.config import get_settings
from app.models import Project, RenderJob, RenderedVideo, Scene
from app.schemas import FullPipelineRequest
from app.services.connectors import (
    download_musicforge_track,
    fetch_musicforge_tracks,
    generate_image_from_picmodel,
    generate_voice_from_voicestudio,
)
from app.services.ffmpeg_assembler import AssemblyScene, CancelledRenderError, assemble_video
from app.services.job_manager import job_manager
from app.services.settings_store import load_ecosystem_config


def split_script_into_scenes(script: str) -> List[str]:
    """Split a Thai/English script cleanly into scenes by blank lines or newline paragraphs."""
    raw = script.strip()
    if not raw:
        return []
    blocks = [b.strip() for b in re.split(r"\n\s*\n+", raw) if b.strip()]
    if len(blocks) > 1:
        return blocks
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    return lines if lines else [raw]


async def execute_project_render(
    job_id: str,
    project_id: str,
    category: str = "general",
) -> Dict[str, Any]:
    """Run Mode 1 FFmpeg assembly for an existing DB project and record RenderedVideo + Artifacts."""
    started = time.perf_counter()
    settings = get_settings()
    db = db_mod.SessionLocal()
    try:
        job = db.get(RenderJob, job_id)
        project = db.get(Project, project_id)
        if not job or not project:
            raise ValueError("PROJECT_OR_JOB_NOT_FOUND")

        scenes_db = (
            db.query(Scene)
            .filter(Scene.project_id == project_id)
            .order_by(Scene.scene_order.asc())
            .all()
        )
        if not scenes_db:
            raise ValueError("NO_SCENES: Project has no scenes to render.")

        job.status = "running"
        job.total_scenes = len(scenes_db)
        job.stage = "Preparing FFmpeg render pipeline..."
        db.commit()
        job_manager.emit_job_update(job_manager.serialize_job(job))

        assembly_scenes = [
            AssemblyScene(
                scene_order=sc.scene_order,
                title=sc.title or f"Scene {sc.scene_order}",
                narration_text=sc.narration_text or "",
                subtitle_text=sc.subtitle_text or sc.narration_text or "",
                visual_type=sc.visual_type or "image",
                visual_path=sc.visual_path,
                visual_prompt=sc.visual_prompt or "",
                ai_video_adapter=sc.ai_video_adapter or "none",
                voice_audio_path=sc.voice_audio_path,
                voice_provenance=sc.voice_provenance or {},
                sfx_audio_path=sc.sfx_audio_path,
                sfx_volume_db=sc.sfx_volume_db if sc.sfx_volume_db is not None else -6.0,
                duration_sec=sc.duration_sec,
                motion_effect=sc.motion_effect or "zoom_in",
                motion_intensity=sc.motion_intensity if sc.motion_intensity is not None else 0.12,
                transition_type=sc.transition_type or "crossfade",
                transition_duration=sc.transition_duration if sc.transition_duration is not None else 0.5,
            )
            for sc in scenes_db
        ]

        video_id = f"vid_{uuid.uuid4().hex[:12]}"
        output_dir = settings.outputs_path

        def _progress(pct: float, stage: str, cur_sc: int, tot_sc: int) -> None:
            job_manager.update_progress_sync(job_id, pct, stage, cur_sc, tot_sc, started_perf=started)

        def _log(msg: str) -> None:
            job_manager.emit_log(job_id, msg, "info")

        result = await asyncio.to_thread(
            assemble_video,
            video_id=video_id,
            project_id=project.id,
            title=project.title,
            scenes=assembly_scenes,
            aspect_ratio=project.aspect_ratio,
            resolution=project.resolution,
            fps=project.fps,
            image_fit_mode=getattr(project, "image_fit_mode", "contain_blur") or "contain_blur",
            subtitle_style=project.subtitle_style,
            subtitle_config=project.subtitle_config or {},
            audio_config=project.audio_config or {},
            bgm_path=project.bgm_path,
            bgm_metadata=project.bgm_metadata or {},
            watermark_path=project.watermark_path,
            watermark_config=project.watermark_config or {},
            intro_path=project.intro_path,
            outro_path=project.outro_path,
            output_dir=output_dir,
            progress_cb=_progress,
            log_cb=_log,
            is_cancelled=lambda: job_manager.is_cancelled(job_id),
        )

        video_rec = RenderedVideo(
            id=video_id,
            owner_id=project.owner_id,
            project_id=project.id,
            job_id=job.id,
            title=project.title,
            category=category,
            aspect_ratio=project.aspect_ratio,
            width=result.width,
            height=result.height,
            duration_sec=result.duration_sec,
            file_size_bytes=result.file_size_bytes,
            video_path=str(result.video_path),
            srt_path=str(result.srt_path) if result.srt_path else None,
            ass_path=str(result.ass_path) if result.ass_path else None,
            provenance_path=str(result.provenance_json_path),
            provenance_manifest=result.provenance_manifest,
        )
        db.add(video_rec)
        db.commit()

        # Register artifacts for FlowForge / n8n download
        artifacts: List[Dict[str, Any]] = [
            job_manager.register_artifact(db, disk_path=result.video_path, job_id=job.id, video_id=video_id)
        ]
        if result.srt_path and result.srt_path.exists():
            artifacts.append(
                job_manager.register_artifact(db, disk_path=result.srt_path, job_id=job.id, video_id=video_id)
            )
        if result.provenance_json_path.exists():
            artifacts.append(
                job_manager.register_artifact(
                    db, disk_path=result.provenance_json_path, job_id=job.id, video_id=video_id
                )
            )

        output_data = {
            "video_id": video_id,
            "project_id": project.id,
            "title": project.title,
            "aspect_ratio": project.aspect_ratio,
            "width": result.width,
            "height": result.height,
            "duration_sec": round(result.duration_sec, 3),
            "file_size_bytes": result.file_size_bytes,
            "video_url": f"/outputs/{result.video_path.name}",
            "download_url": f"/api/v1/videos/{video_id}/download",
            "srt_url": f"/api/v1/videos/{video_id}/srt" if result.srt_path else None,
            "provenance_url": f"/api/v1/videos/{video_id}/provenance",
            "provenance_manifest": result.provenance_manifest,
        }

        job = db.get(RenderJob, job_id)
        if job:
            job.status = "completed"
            job.progress = 100.0
            job.stage = "Completed"
            job.eta_seconds = 0.0
            job.output_data = output_data
            job.artifact_references = artifacts
            job.processing_time_ms = int((time.perf_counter() - started) * 1000)
            db.commit()
            db.refresh(job)
            job_manager.emit_log(job_id, f"Video ready: {result.video_path.name}", "success")
            job_manager.emit_job_update(job_manager.serialize_job(job))
            await job_manager.notify_callback(
                job.callback_url,
                job.callback_secret,
                {
                    "job_id": job.id,
                    "status": "completed",
                    "output_data": output_data,
                    "artifact_references": artifacts,
                },
            )
        return output_data

    except CancelledRenderError as exc:
        job = db.get(RenderJob, job_id)
        if job:
            job.status = "cancelled"
            job.error_code = "CANCELLED"
            job.error_message = str(exc)
            job.processing_time_ms = int((time.perf_counter() - started) * 1000)
            db.commit()
            job_manager.emit_job_update(job_manager.serialize_job(job))
        raise
    except Exception as exc:
        err_msg = str(exc)
        err_code = err_msg.split(":")[0].strip() if ":" in err_msg else exc.__class__.__name__.upper()
        job = db.get(RenderJob, job_id)
        if job:
            job.status = "failed"
            job.error_code = err_code[:60]
            job.error_message = err_msg
            job.stage = "Failed"
            job.processing_time_ms = int((time.perf_counter() - started) * 1000)
            db.commit()
            db.refresh(job)
            job_manager.emit_log(job_id, f"Render failed: {err_msg}", "error")
            job_manager.emit_job_update(job_manager.serialize_job(job))
            await job_manager.notify_callback(
                job.callback_url,
                job.callback_secret,
                {
                    "job_id": job.id,
                    "status": "failed",
                    "error_code": job.error_code,
                    "error_message": err_msg,
                },
            )
        raise
    finally:
        db.close()


async def execute_full_pipeline(
    job_id: str,
    req: FullPipelineRequest,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    """One-Click Full Pipeline: Script -> 01 VoiceStudio + 02 PicModel + 03 MusicForge -> 05 Video."""
    started = time.perf_counter()
    settings = get_settings()
    db = db_mod.SessionLocal()
    try:
        cfg = load_ecosystem_config(db)
        lines = split_script_into_scenes(req.script)
        if not lines:
            raise ValueError("EMPTY_SCRIPT: Script must contain at least one scene paragraph.")

        job_manager.emit_log(job_id, f"Full Pipeline started: {len(lines)} scenes parsed from script.", "info")
        job_manager.update_progress_sync(job_id, 5.0, f"Parsed {len(lines)} scenes from script", 0, len(lines), started)

        project = Project(
            owner_id=owner_id,
            title=req.title,
            description="Generated via One-Click Full Pipeline (01 -> 02 -> 03 -> 05)",
            aspect_ratio=req.aspect_ratio,
            resolution=req.resolution,
            fps=30,
            subtitle_style=req.subtitle_style,
            subtitle_config={"burn_in": True},
            audio_config={"ducking_enabled": req.ducking_enabled, "normalize_lufs": True, "target_lufs": -14.0},
            bgm_path=req.bgm_path,
        )
        db.add(project)
        db.commit()
        db.refresh(project)

        # Link job to project
        job = db.get(RenderJob, job_id)
        if job:
            job.project_id = project.id
            job.total_scenes = len(lines)
            db.commit()

        # Optional BGM from 03 MusicForge
        if req.use_musicforge and not project.bgm_path:
            job_manager.update_progress_sync(job_id, 10.0, "Fetching BGM from 03 MusicForge...", 0, len(lines), started)
            track_id = req.bgm_track_id
            if not track_id:
                tracks = await fetch_musicforge_tracks(cfg)
                if tracks:
                    track_id = str(tracks[0].get("id") or tracks[0].get("track_id"))
            if track_id:
                bgm_file, bgm_meta = await download_musicforge_track(cfg, track_id, settings.media_path / "bgm")
                project.bgm_path = str(bgm_file)
                project.bgm_metadata = bgm_meta
                db.commit()
                job_manager.emit_log(job_id, f"Imported BGM track '{bgm_meta.get('title') or track_id}' from 03 MusicForge.", "success")

        # Per-scene generation from 01 VoiceStudio & 02 PicModel
        for idx, text in enumerate(lines):
            if job_manager.is_cancelled(job_id):
                raise CancelledRenderError("Pipeline cancelled by user.")

            scene_num = idx + 1
            base_pct = 15.0 + (idx / max(1, len(lines))) * 40.0
            voice_path: Optional[str] = None
            voice_prov: Dict[str, Any] = {}
            visual_path: Optional[str] = None

            if req.use_voicestudio:
                job_manager.update_progress_sync(
                    job_id, base_pct, f"Scene {scene_num}/{len(lines)}: Generating voice via 01 VoiceStudio...", scene_num, len(lines), started
                )
                vo_file, voice_prov = await generate_voice_from_voicestudio(
                    cfg,
                    text=text,
                    voice=req.voice,
                    mode=req.voice_mode,
                    dest_dir=settings.media_path / "voice",
                )
                voice_path = str(vo_file)
                job_manager.emit_log(job_id, f"Scene {scene_num}: Voice generated (Cert: {voice_prov.get('cert_id') or 'none'})", "success")

            if req.use_picmodel:
                job_manager.update_progress_sync(
                    job_id, base_pct + 5.0, f"Scene {scene_num}/{len(lines)}: Generating image via 02 PicModel...", scene_num, len(lines), started
                )
                img_file = await generate_image_from_picmodel(
                    cfg,
                    prompt=text,
                    aspect_ratio=req.aspect_ratio,
                    style=req.image_style,
                    dest_dir=settings.media_path / "images",
                )
                visual_path = str(img_file)
                job_manager.emit_log(job_id, f"Scene {scene_num}: Image generated via 02 PicModel.", "success")

            sc = Scene(
                project_id=project.id,
                scene_order=scene_num,
                title=f"Scene {scene_num}",
                narration_text=text,
                subtitle_text=text,
                visual_type="image",
                visual_path=visual_path,
                visual_prompt=text,
                voice_audio_path=voice_path,
                voice_provenance=voice_prov,
                motion_effect=req.motion_effect,
                transition_type=req.transition_type,
            )
            db.add(sc)
            db.commit()

        project_id = project.id
    except Exception as exc:
        err_msg = str(exc)
        job = db.get(RenderJob, job_id)
        if job and job.status not in ("cancelled",):
            job.status = "failed"
            job.error_code = err_msg.split(":")[0].strip()[:60] if ":" in err_msg else "PIPELINE_FAILED"
            job.error_message = err_msg
            job.stage = "Pipeline failed"
            job.processing_time_ms = int((time.perf_counter() - started) * 1000)
            db.commit()
            job_manager.emit_log(job_id, f"Full Pipeline failed: {err_msg}", "error")
            job_manager.emit_job_update(job_manager.serialize_job(job))
        raise
    finally:
        db.close()

    # Hand off to FFmpeg Assembler
    return await execute_project_render(job_id=job_id, project_id=project_id, category=req.category)
