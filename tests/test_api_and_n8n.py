"""Tests for Mode 2 Zero Fake Outputs, n8n API, Ecosystem Settings, and Studio Media Upload."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Dict


def test_zero_fake_outputs_for_unconfigured_ai_video_adapters(client):
    for adapter_name in ("gemini_veo", "fal_ai", "runway", "local_gpu"):
        resp = client.post(
            "/api/v1/ecosystem/ai-video/generate",
            json={"adapter": adapter_name, "prompt": "A cinematic drone shot over Bangkok", "aspect_ratio": "16:9"},
        )
        assert resp.status_code == 422, f"Adapter {adapter_name} must refuse fake output"
        detail = resp.json()["detail"]
        assert detail["status"] == "failed"
        assert detail["error_code"] == "ADAPTER_NOT_CONFIGURED"
        assert detail["recommended_fallback"] == "ffmpeg_motion"


def test_ecosystem_settings_and_health_endpoint(client):
    upd = client.put(
        "/api/v1/ecosystem/settings",
        json={"musicforge_url": "http://127.0.0.1:8790", "voicestudio_url": "http://127.0.0.1:8765"},
    )
    assert upd.status_code == 200
    assert upd.json()["musicforge_url"] == "http://127.0.0.1:8790"

    adapters = client.get("/api/v1/ecosystem/adapters")
    assert adapters.status_code == 200
    names = {a["name"] for a in adapters.json()["adapters"]}
    assert {"gemini_veo", "fal_ai", "runway", "local_gpu"}.issubset(names)


def test_n8n_render_with_base64_and_workflow_template(client, sample_assets: Dict[str, Path]):
    # Download n8n workflow template
    tpl = client.get("/api/v1/n8n/workflow-template")
    assert tpl.status_code == 200
    tpl_json = tpl.json()
    assert "nodes" in tpl_json and len(tpl_json["nodes"]) >= 3

    img_b64 = base64.b64encode(sample_assets["img1"].read_bytes()).decode("ascii")
    vo_b64 = base64.b64encode(sample_assets["vo1"].read_bytes()).decode("ascii")

    resp = client.post(
        "/api/v1/n8n/render",
        json={
            "title": "n8n Base64 Clip",
            "aspect_ratio": "1:1",
            "resolution": "720p",
            "fps": 24,
            "subtitle_style": "minimal",
            "async_mode": False,
            "scenes": [
                {
                    "title": "n8n Scene 1",
                    "narration_text": "สร้างคลิปจาก n8n API ได้ทันที",
                    "visual_base64": img_b64,
                    "voice_audio_base64": vo_b64,
                    "motion_effect": "static",
                    "transition_type": "cut",
                }
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    job = resp.json()
    assert job["status"] == "completed"
    assert job["output_data"]["width"] == 720
    assert job["output_data"]["height"] == 720

    # Query n8n job status endpoint
    j_resp = client.get(f"/api/v1/n8n/jobs/{job['job_id']}")
    assert j_resp.status_code == 200
    assert j_resp.json()["status"] == "completed"


def test_media_upload_and_studio_ui_and_swagger(client, sample_assets: Dict[str, Path]):
    with sample_assets["img1"].open("rb") as f:
        up = client.post(
            "/api/v1/media/upload",
            data={"kind": "images"},
            files={"file": ("thumb.png", f, "image/png")},
        )
    assert up.status_code == 200
    assert up.json()["url"].startswith("/media/images/")

    # Studio UI HTML & Swagger OpenAPI /docs
    home = client.get("/")
    assert home.status_code == 200
    assert "VideoClipModel Studio" in home.text

    docs = client.get("/docs")
    assert docs.status_code == 200
    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    for required_path in (
        "/health",
        "/manifest",
        "/execute",
        "/jobs/{job_id}",
        "/jobs/{job_id}/result",
        "/jobs/{job_id}/cancel",
        "/artifacts/{artifact_id}",
        "/api/v1/n8n/render",
        "/api/v1/n8n/full-pipeline",
        "/api/v1/n8n/jobs/{job_id}",
        "/api/v1/n8n/workflow-template",
    ):
        assert required_path in paths, f"Missing OpenAPI path: {required_path}"
