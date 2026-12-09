"""Application configuration with .env support and cross-platform path resolution."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "VideoClipModel Studio"
    app_version: str = "1.0.0"
    app_host: str = "127.0.0.1"
    app_port: int = 8795

    videoclip_api_key: str = ""
    auth_enabled: bool = True
    auth_secret_key: str = ""
    auth_token_expire_hours: int = 168
    allow_self_registration: bool = True
    default_admin_username: str = "admin"
    default_admin_password: str = ""
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'videoclipmodel.db').as_posix()}"

    ffmpeg_bin: str = ""
    ffprobe_bin: str = ""

    # Ecosystem default URLs & API keys
    voicestudio_url: str = "http://127.0.0.1:8765"
    voicestudio_api_key: str = ""
    picmodel_url: str = "http://127.0.0.1:8785"
    picmodel_api_key: str = ""
    musicforge_url: str = "http://127.0.0.1:8790"
    musicforge_api_key: str = ""
    flowforge_url: str = "http://127.0.0.1:8000"
    flowforge_api_key: str = ""

    # Mode 2 AI Video Adapter defaults
    gemini_api_key: str = ""
    gemini_veo_model: str = "veo-2.0-generate-001"
    fal_api_key: str = ""
    fal_video_model: str = "fal-ai/kling-video/v1.6/standard/image-to-video"
    runway_api_key: str = ""
    runway_video_model: str = "gen3a_turbo"
    local_gpu_worker_url: str = ""
    local_gpu_worker_api_key: str = ""

    # Directories (overridable for testing)
    data_dir: Optional[str] = None
    media_dir: Optional[str] = None
    outputs_dir: Optional[str] = None

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir).resolve() if self.data_dir else (BASE_DIR / "data").resolve()

    @property
    def media_path(self) -> Path:
        return Path(self.media_dir).resolve() if self.media_dir else (BASE_DIR / "media").resolve()

    @property
    def outputs_path(self) -> Path:
        return Path(self.outputs_dir).resolve() if self.outputs_dir else (BASE_DIR / "outputs").resolve()

    @property
    def static_path(self) -> Path:
        return (BASE_DIR / "static").resolve()

    def ensure_dirs(self) -> None:
        for d in (self.data_path, self.media_path, self.outputs_path, self.outputs_path / "artifacts"):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s
