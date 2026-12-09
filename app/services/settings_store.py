"""Persistent Ecosystem & Adapter Settings Store (DB overlaid on .env defaults)."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import EcosystemSetting

SETTINGS_KEY = "ecosystem_config"


def default_ecosystem_config() -> Dict[str, Any]:
    s = get_settings()
    return {
        "voicestudio_url": s.voicestudio_url,
        "voicestudio_api_key": s.voicestudio_api_key,
        "picmodel_url": s.picmodel_url,
        "picmodel_api_key": s.picmodel_api_key,
        "musicforge_url": s.musicforge_url,
        "musicforge_api_key": s.musicforge_api_key,
        "flowforge_url": s.flowforge_url,
        "flowforge_api_key": s.flowforge_api_key,
        "default_ai_video_adapter": "none",
        "gemini_api_key": s.gemini_api_key,
        "gemini_veo_model": s.gemini_veo_model,
        "fal_api_key": s.fal_api_key,
        "fal_video_model": s.fal_video_model,
        "runway_api_key": s.runway_api_key,
        "runway_video_model": s.runway_video_model,
        "local_gpu_worker_url": s.local_gpu_worker_url,
        "local_gpu_worker_api_key": s.local_gpu_worker_api_key,
    }


def load_ecosystem_config(db: Session) -> Dict[str, Any]:
    base = default_ecosystem_config()
    row = db.get(EcosystemSetting, SETTINGS_KEY)
    if row and isinstance(row.value_json, dict):
        for k, v in row.value_json.items():
            if v is not None:
                base[k] = v
    return base


def save_ecosystem_config(db: Session, updates: Dict[str, Any]) -> Dict[str, Any]:
    current = load_ecosystem_config(db)
    for k, v in updates.items():
        if v is not None and k in current:
            current[k] = v
    row = db.get(EcosystemSetting, SETTINGS_KEY)
    if row is None:
        row = EcosystemSetting(key=SETTINGS_KEY, value_json=current)
        db.add(row)
    else:
        row.value_json = dict(current)
    db.commit()
    return current


def mask_sensitive_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Return UI-safe config with boolean indicators and masked secrets where appropriate."""
    out = dict(cfg)
    secret_keys = (
        "voicestudio_api_key",
        "picmodel_api_key",
        "musicforge_api_key",
        "flowforge_api_key",
        "gemini_api_key",
        "fal_api_key",
        "runway_api_key",
        "local_gpu_worker_api_key",
    )
    for k in secret_keys:
        val = str(out.get(k) or "")
        out[f"{k}_set"] = bool(val.strip())
    return out
