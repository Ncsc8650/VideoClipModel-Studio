"""Tests for all 6+1 FlowForge (04) Application Registry endpoints + Idempotency + Cancel + Auth."""

from __future__ import annotations

import py_compile
from pathlib import Path
from typing import Dict

from app.config import get_settings


def test_flowforge_6_plus_1_contract(client, sample_assets: Dict[str, Path]):
    # 1. GET /health
    h = client.get("/health")
    assert h.status_code == 200
    h_json = h.json()
    assert h_json["status"] == "healthy"
    assert h_json["ready"] is True
    assert h_json["ffmpeg_available"] is True

    # 2. GET /manifest
    m = client.get("/manifest")
    assert m.status_code == 200
    m_json = m.json()
    assert m_json["health_check_endpoint"] == "/health"
    assert any(ep["path"] == "/execute" for ep in m_json["endpoints"])

    # 3. POST /execute (sync mode + X-Idempotency-Key)
    exec_payload = {
        "execution_id": "exec_ff_001",
        "node_id": "node_vcm_1",
        "input": {
            "action": "render_video",
            "title": "FlowForge Vertical Short",
            "aspect_ratio": "9:16",
            "resolution": "720p",
            "fps": 24,
            "subtitle_style": "tiktok_bold_box",
            "async_mode": False,
            "scenes": [
                {
                    "title": "Hook",
                    "narration_text": "ทดสอบการเชื่อมต่อ FlowForge แบบอัตโนมัติ",
                    "visual_path": str(sample_assets["img1"]),
                    "voice_audio_path": str(sample_assets["vo1"]),
                    "motion_effect": "zoom_out",
                    "transition_type": "cut",
                }
            ],
        },
    }
    r1 = client.post("/execute", json=exec_payload, headers={"X-Idempotency-Key": "idem-key-123"})
    assert r1.status_code == 200, r1.text
    j1 = r1.json()
    assert j1["status"] == "completed"
    job_id = j1["job_id"]

    # Idempotency check returns exact same job_id
    r_dup = client.post("/execute", json=exec_payload, headers={"X-Idempotency-Key": "idem-key-123"})
    assert r_dup.status_code == 200
    assert r_dup.json()["job_id"] == job_id

    # 4. GET /jobs/{job_id}
    st = client.get(f"/jobs/{job_id}")
    assert st.status_code == 200
    assert st.json()["status"] == "completed"
    assert st.json()["progress"] == 100.0

    # 5. GET /jobs/{job_id}/result
    res = client.get(f"/jobs/{job_id}/result")
    assert res.status_code == 200
    res_json = res.json()
    assert res_json["status"] == "completed"
    assert res_json["output_data"]["width"] == 720
    assert res_json["output_data"]["height"] == 1280
    assert len(res_json["artifact_references"]) >= 2

    # 7. GET /artifacts/{artifact_id}
    mp4_art = res_json["artifact_references"][0]
    art_dl = client.get(mp4_art["download_url"])
    assert art_dl.status_code == 200
    assert len(art_dl.content) > 5000

    # 6. POST /jobs/{job_id}/cancel (test on a queued async job)
    async_payload = {
        "input": {
            "action": "render_video",
            "title": "Async Cancel Test",
            "aspect_ratio": "16:9",
            "resolution": "720p",
            "async_mode": True,
            "scenes": [
                {
                    "title": "S1",
                    "visual_path": str(sample_assets["img1"]),
                    "duration_sec": 1.2,
                }
            ],
        }
    }
    r_async = client.post("/execute", json=async_payload)
    assert r_async.status_code == 200
    async_job_id = r_async.json()["job_id"]
    c_resp = client.post(f"/jobs/{async_job_id}/cancel")
    assert c_resp.status_code == 200
    assert c_resp.json()["job_id"] == async_job_id


def test_api_key_enforcement(client, monkeypatch):
    monkeypatch.setenv("VIDEOCLIP_API_KEY", "secret-vcm-key")
    get_settings.cache_clear()

    # /health stays open for liveness probes
    assert client.get("/health").status_code == 200
    # /manifest requires X-API-Key or Bearer
    assert client.get("/manifest").status_code == 401
    assert client.get("/manifest", headers={"X-API-Key": "secret-vcm-key"}).status_code == 200
    assert client.get("/manifest", headers={"Authorization": "Bearer secret-vcm-key"}).status_code == 200


def test_flowforge_plugin_compiles_cleanly():
    plugin_path = Path(__file__).resolve().parent.parent / "integrations" / "flowforge" / "videoclipmodel_plugin.py"
    assert plugin_path.exists()
    py_compile.compile(str(plugin_path), doraise=True)
