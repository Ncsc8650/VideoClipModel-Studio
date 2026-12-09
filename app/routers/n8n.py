"""n8n Automation API endpoints + downloadable n8n workflow JSON template."""

from __future__ import annotations

import json
from typing import Any, Dict

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import RenderJob
from app.routers.flowforge import _create_project_from_input, _run_bg_pipeline, _run_bg_render
from app.schemas import FullPipelineRequest, N8nRenderRequest
from app.security import verify_api_key
from app.services.job_manager import job_manager
from app.services.pipeline_runner import execute_full_pipeline, execute_project_render


router = APIRouter(prefix="/api/v1/n8n", tags=["n8n Integration"])


@router.post("/render", dependencies=[Depends(verify_api_key)])
async def n8n_render(
    req: N8nRenderRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Receive scenes (local paths, URLs, or base64 media) + BGM and render an MP4 for n8n."""
    proj = await _create_project_from_input(db, req.model_dump())
    job = job_manager.create_job(
        db,
        job_type="n8n_render",
        project_id=proj.id,
        total_scenes=len(proj.scenes),
        input_payload={"title": req.title, "aspect_ratio": req.aspect_ratio, "scene_count": len(proj.scenes)},
        callback_url=req.callback_url,
        callback_secret=req.callback_secret,
    )

    if req.async_mode:
        background_tasks.add_task(_run_bg_render, job.id, proj.id, req.category)
        return job_manager.serialize_job(job)

    try:
        await execute_project_render(job_id=job.id, project_id=proj.id, category=req.category)
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail={"job_id": job.id, "status": "failed", "error_message": str(exc)},
        ) from exc

    db.expire_all()
    done = db.get(RenderJob, job.id)
    return job_manager.serialize_job(done) if done else {"job_id": job.id, "status": "completed"}


@router.post("/full-pipeline", dependencies=[Depends(verify_api_key)])
async def n8n_full_pipeline(
    req: FullPipelineRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Receive a single script and orchestrate 01 VoiceStudio + 02 PicModel + 03 MusicForge + 05 Video."""
    job = job_manager.create_job(
        db,
        job_type="n8n_full_pipeline",
        input_payload=req.model_dump(),
        callback_url=req.callback_url,
        callback_secret=req.callback_secret,
    )
    if req.async_mode:
        background_tasks.add_task(_run_bg_pipeline, job.id, req)
        return job_manager.serialize_job(job)

    try:
        await execute_full_pipeline(job.id, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail={"job_id": job.id, "status": "failed", "error_message": str(exc)}) from exc

    db.expire_all()
    done = db.get(RenderJob, job.id)
    return job_manager.serialize_job(done) if done else {"job_id": job.id, "status": "completed"}


@router.get("/jobs/{job_id}", dependencies=[Depends(verify_api_key)])
def n8n_get_job(job_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    job = db.get(RenderJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"error_code": "JOB_NOT_FOUND", "error_message": "Job not found."})
    return job_manager.serialize_job(job)


def build_n8n_workflow_template() -> Dict[str, Any]:
    from app.config import get_settings

    s = get_settings()
    base_url = f"http://{s.app_host}:{s.app_port}"
    return {
        "name": "VideoClipModel Studio (05) - AI Content Pipeline",
        "nodes": [
            {
                "parameters": {},
                "id": "trigger-manual",
                "name": "Manual Trigger",
                "type": "n8n-nodes-base.manualTrigger",
                "typeVersion": 1,
                "position": [220, 300],
            },
            {
                "parameters": {
                    "method": "POST",
                    "url": f"{base_url}/api/v1/n8n/full-pipeline",
                    "sendHeaders": True,
                    "headerParameters": {
                        "parameters": [
                            {
                                "name": "X-API-Key",
                                "value": "={{$env.VIDEOCLIP_API_KEY || ''}}",
                            },
                            {"name": "Content-Type", "value": "application/json"},
                        ]
                    },
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": (
                        '{\n'
                        '  "title": "AI Short Clip",\n'
                        '  "script": "สวัสดีครับ ยินดีต้อนรับสู่โลกของ AI Content\\n\\nวันนี้เราจะสร้างคลิปอัตโนมัติครบวงจรในคลิกเดียว",\n'
                        '  "aspect_ratio": "9:16",\n'
                        '  "subtitle_style": "tiktok_bold_box",\n'
                        '  "use_voicestudio": true,\n'
                        '  "use_picmodel": true,\n'
                        '  "use_musicforge": false,\n'
                        '  "async_mode": true\n'
                        '}'
                    ),
                },
                "id": "vcm-pipeline",
                "name": "05 VideoClipModel Full Pipeline",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [480, 300],
                "notes": "Set X-API-Key to either VIDEOCLIP_API_KEY (.env) or your Personal API Key (vcm_...) from Profile.",
            },
            {
                "parameters": {"amount": 5, "unit": "seconds"},
                "id": "wait-render",
                "name": "Wait 5s",
                "type": "n8n-nodes-base.wait",
                "typeVersion": 1.1,
                "position": [720, 300],
            },
            {
                "parameters": {
                    "method": "GET",
                    "url": f"={base_url}/api/v1/n8n/jobs/{{{{$json.job_id}}}}",
                    "sendHeaders": True,
                    "headerParameters": {
                        "parameters": [{"name": "X-API-Key", "value": "={{$env.VIDEOCLIP_API_KEY || ''}}"}]
                    },
                },
                "id": "poll-job",
                "name": "Check Render Job Status",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [940, 300],
            },
        ],
        "connections": {
            "Manual Trigger": {"main": [[{"node": "05 VideoClipModel Full Pipeline", "type": "main", "index": 0}]]},
            "05 VideoClipModel Full Pipeline": {"main": [[{"node": "Wait 5s", "type": "main", "index": 0}]]},
            "Wait 5s": {"main": [[{"node": "Check Render Job Status", "type": "main", "index": 0}]]},
        },
        "active": False,
        "settings": {"executionOrder": "v1"},
        "meta": {
            "templateCredsSetupCompleted": False,
            "service_version": s.app_version,
            "auth_enabled": bool(s.auth_enabled),
        },
    }


@router.get("/workflow-template")
def n8n_workflow_template() -> Response:
    payload = json.dumps(build_n8n_workflow_template(), ensure_ascii=False, indent=2)
    return Response(
        content=payload,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="videoclipmodel_n8n_workflow.json"'},
    )
