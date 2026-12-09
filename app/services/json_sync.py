"""Automatic Integration JSON Generator & Syncer for External Programs (01-04, FlowForge, n8n, OpenAPI).

Keeps all machine-readable JSON files inside `integrations/` always up to date whenever
endpoints, auth policies, or ecosystem URLs change.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI
from sqlalchemy.orm import Session

from app.config import BASE_DIR, get_settings
from app.routers.flowforge import flowforge_manifest
from app.routers.n8n import build_n8n_workflow_template
from app.services.ffmpeg_utils import ASPECT_DIMENSIONS
from app.services.settings_store import default_ecosystem_config, load_ecosystem_config
from app.services.video_adapters.registry import list_adapters


INTEGRATIONS_DIR = (BASE_DIR / "integrations").resolve()


def _write_json(path: Path, data: Dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def build_ecosystem_manifest(db: Optional[Session] = None) -> Dict[str, Any]:
    s = get_settings()
    cfg = load_ecosystem_config(db) if db is not None else default_ecosystem_config()
    base_url = f"http://{s.app_host}:{s.app_port}"

    return {
        "schema_version": "1.1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "service": {
            "id": "videoclipmodel-studio-05",
            "order": "05",
            "name": s.app_name,
            "version": s.app_version,
            "base_url": base_url,
            "port": s.app_port,
            "swagger_docs_url": f"{base_url}/docs",
            "openapi_url": f"{base_url}/openapi.json",
        },
        "auth": {
            "auth_enabled": bool(s.auth_enabled),
            "multi_user_rbac": True,
            "roles": ["admin", "user"],
            "methods": [
                {
                    "type": "service_api_key",
                    "header": "X-API-Key",
                    "alt_header": "Authorization: Bearer <VIDEOCLIP_API_KEY>",
                    "scope": "Full service access for 04 FlowForge & n8n",
                },
                {
                    "type": "personal_api_key",
                    "header": "X-API-Key",
                    "prefix": "vcm_",
                    "scope": "Scoped to individual user projects & videos",
                },
                {
                    "type": "jwt_session",
                    "header": "Authorization: Bearer <jwt>",
                    "cookie": "vcm_session",
                    "login_endpoint": "/api/v1/auth/login",
                },
            ],
            "endpoints": {
                "status": "GET /api/v1/auth/status",
                "setup_first_admin": "POST /api/v1/auth/setup",
                "register": "POST /api/v1/auth/register",
                "login": "POST /api/v1/auth/login",
                "logout": "POST /api/v1/auth/logout",
                "me": "GET /api/v1/auth/me",
                "regenerate_api_key": "POST /api/v1/auth/api-key/regenerate",
                "admin_users": "GET|POST /api/v1/auth/users",
            },
        },
        "ecosystem_connectors": {
            "01_voicestudio": {"url": cfg.get("voicestudio_url", "http://127.0.0.1:8765")},
            "02_picmodel": {"url": cfg.get("picmodel_url", "http://127.0.0.1:8785")},
            "03_musicforge": {"url": cfg.get("musicforge_url", "http://127.0.0.1:8790")},
            "04_flowforge": {"url": cfg.get("flowforge_url", "http://127.0.0.1:8000")},
        },
        "capabilities": {
            "aspect_presets": ASPECT_DIMENSIONS,
            "image_fit_modes": ["contain_blur", "contain_black", "cover"],
            "subtitle_styles": ["youtube_clean", "tiktok_bold_box", "minimal", "none"],
            "motion_effects": ["zoom_in", "zoom_out", "pan_left", "pan_right", "static"],
            "transitions": ["crossfade", "fade", "slide_left", "wipe_left", "cut"],
            "audio_features": ["3_track_mix", "sidechaincompress_auto_ducking", "loudnorm_-14_lufs", "fade_in_out"],
            "provenance_export": ["json", "txt"],
            "ai_video_adapters": [
                {
                    "name": a.name,
                    "display_name": a.display_name,
                    "provider_type": a.provider_type,
                    "zero_fake_outputs": True,
                }
                for a in list_adapters()
            ],
        },
        "integrations": {
            "flowforge": {
                "manifest_file": "integrations/flowforge/videoclipmodel_manifest.json",
                "plugin_file": "integrations/flowforge/videoclipmodel_plugin.py",
                "endpoints": {
                    "health": "GET /health",
                    "manifest": "GET /manifest",
                    "execute": "POST /execute",
                    "job_status": "GET /jobs/{job_id}",
                    "job_result": "GET /jobs/{job_id}/result",
                    "job_cancel": "POST /jobs/{job_id}/cancel",
                    "artifact_download": "GET /artifacts/{artifact_id}",
                },
            },
            "n8n": {
                "workflow_template_file": "integrations/n8n/videoclipmodel_n8n_workflow.json",
                "endpoints": {
                    "render": "POST /api/v1/n8n/render",
                    "full_pipeline": "POST /api/v1/n8n/full-pipeline",
                    "job_status": "GET /api/v1/n8n/jobs/{job_id}",
                    "workflow_template": "GET /api/v1/n8n/workflow-template",
                },
            },
            "studio_api": {
                "projects": "GET|POST /api/v1/projects",
                "batch_upload_scenes": "POST /api/v1/projects/{project_id}/scenes/batch-upload",
                "render_project": "POST /api/v1/projects/{project_id}/render",
                "videos": "GET /api/v1/videos",
                "full_pipeline": "POST /api/v1/ecosystem/full-pipeline",
                "sse_events": "GET /api/v1/events",
            },
            "openapi_spec_file": "integrations/openapi.json",
        },
    }


def sync_all_integration_jsons(
    app: Optional[FastAPI] = None,
    db: Optional[Session] = None,
    target_dir: Optional[Path] = None,
) -> Dict[str, str]:
    """Generate and overwrite all integration JSON files so external apps always have current schemas."""
    root = (target_dir or INTEGRATIONS_DIR).resolve()
    written: Dict[str, str] = {}

    # 1. n8n Workflow JSON (ready to import directly into n8n)
    n8n_path = _write_json(root / "n8n" / "videoclipmodel_n8n_workflow.json", build_n8n_workflow_template())
    written["n8n_workflow"] = str(n8n_path)

    # 2. FlowForge Manifest JSON (matches live GET /manifest + auth details)
    ff_manifest = flowforge_manifest()
    ff_manifest["base_url"] = f"http://{get_settings().app_host}:{get_settings().app_port}"
    ff_manifest["auth_headers"] = ["X-API-Key", "Authorization: Bearer <token-or-vcm_-key>"]
    ff_path = _write_json(root / "flowforge" / "videoclipmodel_manifest.json", ff_manifest)
    written["flowforge_manifest"] = str(ff_path)

    # 3. Master Ecosystem Manifest JSON (for 01-04 & any external scripts/apps)
    eco_path = _write_json(root / "ecosystem_manifest.json", build_ecosystem_manifest(db))
    written["ecosystem_manifest"] = str(eco_path)

    # 4. Full FastAPI OpenAPI Spec JSON (for Postman, SDK generators, n8n, AI agents)
    if app is not None:
        openapi_path = _write_json(root / "openapi.json", app.openapi())
        written["openapi_spec"] = str(openapi_path)

    return written
