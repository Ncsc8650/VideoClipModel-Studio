"""SQLAlchemy ORM models for VideoClipModel Studio (05)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: _uid("usr"))
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(24), default="user", index=True)  # admin | user
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    personal_api_key: Mapped[Optional[str]] = mapped_column(String(96), unique=True, index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: _uid("proj"))
    owner_id: Mapped[Optional[str]] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    aspect_ratio: Mapped[str] = mapped_column(String(16), default="16:9")  # 16:9, 9:16, 1:1, 4:5
    resolution: Mapped[str] = mapped_column(String(16), default="1080p")  # 720p, 1080p, 4k
    fps: Mapped[int] = mapped_column(Integer, default=30)
    image_fit_mode: Mapped[str] = mapped_column(String(24), default="contain_blur")  # contain_blur | contain_black | cover

    subtitle_style: Mapped[str] = mapped_column(String(32), default="youtube_clean")
    subtitle_config: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)

    bgm_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    bgm_metadata: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    audio_config: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)

    watermark_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    watermark_config: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    intro_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    outro_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    scenes: Mapped[List["Scene"]] = relationship(
        "Scene",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="Scene.scene_order",
    )
    render_jobs: Mapped[List["RenderJob"]] = relationship(
        "RenderJob",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    rendered_videos: Mapped[List["RenderedVideo"]] = relationship(
        "RenderedVideo",
        back_populates="project",
        cascade="all, delete-orphan",
    )


class Scene(Base):
    __tablename__ = "scenes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: _uid("scn"))
    project_id: Mapped[str] = mapped_column(String(40), ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    scene_order: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(255), default="")

    narration_text: Mapped[str] = mapped_column(Text, default="")
    subtitle_text: Mapped[str] = mapped_column(Text, default="")

    visual_type: Mapped[str] = mapped_column(String(24), default="image")  # image | video | ai_video
    visual_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    visual_prompt: Mapped[str] = mapped_column(Text, default="")
    ai_video_adapter: Mapped[str] = mapped_column(String(32), default="none")

    voice_audio_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    voice_provenance: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    sfx_audio_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sfx_volume_db: Mapped[float] = mapped_column(Float, default=-6.0)

    duration_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    motion_effect: Mapped[str] = mapped_column(String(32), default="zoom_in")
    motion_intensity: Mapped[float] = mapped_column(Float, default=0.12)
    transition_type: Mapped[str] = mapped_column(String(32), default="crossfade")
    transition_duration: Mapped[float] = mapped_column(Float, default=0.5)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="scenes")


class RenderJob(Base):
    __tablename__ = "render_jobs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: _uid("job"))
    project_id: Mapped[Optional[str]] = mapped_column(
        String(40), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_type: Mapped[str] = mapped_column(String(32), default="render")  # render | full_pipeline | ai_video | flowforge
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    stage: Mapped[str] = mapped_column(String(255), default="Queued")
    current_scene: Mapped[int] = mapped_column(Integer, default=0)
    total_scenes: Mapped[int] = mapped_column(Integer, default=0)
    eta_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    input_payload: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    output_data: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    artifact_references: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list)

    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, unique=True, index=True)
    callback_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    callback_secret: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    processing_time_ms: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    project: Mapped[Optional["Project"]] = relationship("Project", back_populates="render_jobs")
    rendered_video: Mapped[Optional["RenderedVideo"]] = relationship("RenderedVideo", back_populates="job", uselist=False)


class RenderedVideo(Base):
    __tablename__ = "rendered_videos"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: _uid("vid"))
    owner_id: Mapped[Optional[str]] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    project_id: Mapped[Optional[str]] = mapped_column(
        String(40), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_id: Mapped[Optional[str]] = mapped_column(
        String(40), ForeignKey("render_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="general")
    aspect_ratio: Mapped[str] = mapped_column(String(16), default="16:9")
    width: Mapped[int] = mapped_column(Integer, default=1920)
    height: Mapped[int] = mapped_column(Integer, default=1080)
    duration_sec: Mapped[float] = mapped_column(Float, default=0.0)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)

    video_path: Mapped[str] = mapped_column(Text, nullable=False)
    srt_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ass_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    provenance_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    provenance_manifest: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    project: Mapped[Optional["Project"]] = relationship("Project", back_populates="rendered_videos")
    job: Mapped[Optional["RenderJob"]] = relationship("RenderJob", back_populates="rendered_video")


class ArtifactRecord(Base):
    __tablename__ = "artifacts"

    artifact_id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: _uid("art"))
    job_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)
    video_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    disk_path: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EcosystemSetting(Base):
    __tablename__ = "ecosystem_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
