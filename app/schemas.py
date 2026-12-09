"""Pydantic schemas for Studio, Ecosystem, FlowForge, and n8n APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


AspectRatio = Literal["16:9", "9:16", "1:1", "4:5"]
ResolutionPreset = Literal["720p", "1080p", "4k"]
ImageFitMode = Literal["contain_blur", "contain_black", "cover"]
SubtitleStyle = Literal["youtube_clean", "tiktok_bold_box", "minimal", "none"]
MotionEffect = Literal["zoom_in", "zoom_out", "pan_left", "pan_right", "static"]
TransitionType = Literal["fade", "crossfade", "slide_left", "wipe_left", "cut"]
VisualType = Literal["image", "video", "ai_video"]


class SubtitleConfig(BaseModel):
    burn_in: bool = True
    font_name: str = ""
    font_size: int = 44
    position: Literal["bottom", "middle", "top"] = "bottom"
    margin_v: int = 70
    outline: float = 2.5
    shadow: float = 1.5
    max_chars_per_line: int = 34


class AudioConfig(BaseModel):
    ducking_enabled: bool = True
    bgm_volume_db: float = -14.0
    duck_threshold: float = 0.03
    duck_ratio: float = 6.0
    duck_attack_ms: int = 40
    duck_release_ms: int = 450
    normalize_lufs: bool = True
    target_lufs: float = -14.0
    fade_in_sec: float = 0.5
    fade_out_sec: float = 1.5
    scene_padding_sec: float = 0.25


class WatermarkConfig(BaseModel):
    position: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_right"
    opacity: float = 0.75
    scale_percent: int = 12
    margin: int = 28


# -------------------- Scenes --------------------
class SceneCreate(BaseModel):
    scene_order: Optional[int] = None
    title: str = ""
    narration_text: str = ""
    subtitle_text: str = ""
    visual_type: VisualType = "image"
    visual_path: Optional[str] = None
    visual_prompt: str = ""
    ai_video_adapter: str = "none"
    voice_audio_path: Optional[str] = None
    voice_provenance: Dict[str, Any] = Field(default_factory=dict)
    sfx_audio_path: Optional[str] = None
    sfx_volume_db: float = -6.0
    duration_sec: Optional[float] = Field(default=None, gt=0.1, le=600.0)
    motion_effect: MotionEffect = "zoom_in"
    motion_intensity: float = Field(default=0.12, ge=0.0, le=0.5)
    transition_type: TransitionType = "crossfade"
    transition_duration: float = Field(default=0.5, ge=0.0, le=3.0)


class SceneUpdate(BaseModel):
    scene_order: Optional[int] = None
    title: Optional[str] = None
    narration_text: Optional[str] = None
    subtitle_text: Optional[str] = None
    visual_type: Optional[VisualType] = None
    visual_path: Optional[str] = None
    visual_prompt: Optional[str] = None
    ai_video_adapter: Optional[str] = None
    voice_audio_path: Optional[str] = None
    voice_provenance: Optional[Dict[str, Any]] = None
    sfx_audio_path: Optional[str] = None
    sfx_volume_db: Optional[float] = None
    duration_sec: Optional[float] = Field(default=None, gt=0.1, le=600.0)
    motion_effect: Optional[MotionEffect] = None
    motion_intensity: Optional[float] = Field(default=None, ge=0.0, le=0.5)
    transition_type: Optional[TransitionType] = None
    transition_duration: Optional[float] = Field(default=None, ge=0.0, le=3.0)


class SceneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    scene_order: int
    title: str
    narration_text: str
    subtitle_text: str
    visual_type: str
    visual_path: Optional[str]
    visual_prompt: str
    ai_video_adapter: str
    voice_audio_path: Optional[str]
    voice_provenance: Dict[str, Any]
    sfx_audio_path: Optional[str]
    sfx_volume_db: float
    duration_sec: Optional[float]
    motion_effect: str
    motion_intensity: float
    transition_type: str
    transition_duration: float
    created_at: datetime


# -------------------- Projects --------------------
class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = ""
    aspect_ratio: AspectRatio = "16:9"
    resolution: ResolutionPreset = "1080p"
    fps: int = Field(default=30, ge=15, le=60)
    image_fit_mode: ImageFitMode = "contain_blur"
    subtitle_style: SubtitleStyle = "youtube_clean"
    subtitle_config: SubtitleConfig = Field(default_factory=SubtitleConfig)
    bgm_path: Optional[str] = None
    bgm_metadata: Dict[str, Any] = Field(default_factory=dict)
    audio_config: AudioConfig = Field(default_factory=AudioConfig)
    watermark_path: Optional[str] = None
    watermark_config: WatermarkConfig = Field(default_factory=WatermarkConfig)
    intro_path: Optional[str] = None
    outro_path: Optional[str] = None
    scenes: List[SceneCreate] = Field(default_factory=list)


class ProjectUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    aspect_ratio: Optional[AspectRatio] = None
    resolution: Optional[ResolutionPreset] = None
    fps: Optional[int] = Field(default=None, ge=15, le=60)
    image_fit_mode: Optional[ImageFitMode] = None
    subtitle_style: Optional[SubtitleStyle] = None
    subtitle_config: Optional[Dict[str, Any]] = None
    bgm_path: Optional[str] = None
    bgm_metadata: Optional[Dict[str, Any]] = None
    audio_config: Optional[Dict[str, Any]] = None
    watermark_path: Optional[str] = None
    watermark_config: Optional[Dict[str, Any]] = None
    intro_path: Optional[str] = None
    outro_path: Optional[str] = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: str
    aspect_ratio: str
    resolution: str
    fps: int
    image_fit_mode: str = "contain_blur"
    subtitle_style: str
    subtitle_config: Dict[str, Any]
    bgm_path: Optional[str]
    bgm_metadata: Dict[str, Any]
    audio_config: Dict[str, Any]
    watermark_path: Optional[str]
    watermark_config: Dict[str, Any]
    intro_path: Optional[str]
    outro_path: Optional[str]
    created_at: datetime
    updated_at: datetime
    scenes: List[SceneRead] = Field(default_factory=list)


# -------------------- Render & Videos --------------------
class RenderRequest(BaseModel):
    category: str = "general"
    async_mode: bool = True
    callback_url: Optional[str] = None
    callback_secret: Optional[str] = None


class RenderedVideoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: Optional[str]
    job_id: Optional[str]
    title: str
    category: str
    aspect_ratio: str
    width: int
    height: int
    duration_sec: float
    file_size_bytes: int
    video_path: str
    srt_path: Optional[str]
    ass_path: Optional[str]
    provenance_path: Optional[str]
    provenance_manifest: Dict[str, Any]
    created_at: datetime


class VideoCategoryUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None


# -------------------- Ecosystem & Full Pipeline --------------------
class EcosystemConfigPayload(BaseModel):
    voicestudio_url: Optional[str] = None
    voicestudio_api_key: Optional[str] = None
    picmodel_url: Optional[str] = None
    picmodel_api_key: Optional[str] = None
    musicforge_url: Optional[str] = None
    musicforge_api_key: Optional[str] = None
    flowforge_url: Optional[str] = None
    flowforge_api_key: Optional[str] = None
    default_ai_video_adapter: Optional[str] = None
    gemini_api_key: Optional[str] = None
    gemini_veo_model: Optional[str] = None
    fal_api_key: Optional[str] = None
    fal_video_model: Optional[str] = None
    runway_api_key: Optional[str] = None
    runway_video_model: Optional[str] = None
    local_gpu_worker_url: Optional[str] = None
    local_gpu_worker_api_key: Optional[str] = None


class VoiceTriggerRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str = "1"
    mode: str = "edge"
    rate: str = "+0%"
    scene_id: Optional[str] = None


class PicTriggerRequest(BaseModel):
    prompt: str = Field(min_length=1)
    aspect_ratio: AspectRatio = "16:9"
    style: str = "cinematic"
    scene_id: Optional[str] = None


class MusicImportRequest(BaseModel):
    track_id: str
    project_id: Optional[str] = None


class AIVideoGenerateRequest(BaseModel):
    adapter: str
    prompt: str = Field(min_length=1)
    image_path: Optional[str] = None
    duration_sec: float = Field(default=5.0, ge=2.0, le=15.0)
    aspect_ratio: AspectRatio = "16:9"
    scene_id: Optional[str] = None


class FullPipelineRequest(BaseModel):
    title: str = "AI Auto Video"
    script: str = Field(min_length=1)
    aspect_ratio: AspectRatio = "9:16"
    resolution: ResolutionPreset = "1080p"
    subtitle_style: SubtitleStyle = "tiktok_bold_box"
    voice: str = "1"
    voice_mode: str = "edge"
    image_style: str = "cinematic"
    bgm_track_id: Optional[str] = None
    bgm_path: Optional[str] = None
    ducking_enabled: bool = True
    motion_effect: MotionEffect = "zoom_in"
    transition_type: TransitionType = "crossfade"
    use_voicestudio: bool = True
    use_picmodel: bool = True
    use_musicforge: bool = False
    category: str = "pipeline"
    async_mode: bool = True
    callback_url: Optional[str] = None
    callback_secret: Optional[str] = None


# -------------------- FlowForge Native Contract --------------------
class FlowForgeExecuteRequest(BaseModel):
    execution_id: Optional[str] = None
    node_id: Optional[str] = None
    input: Dict[str, Any] = Field(default_factory=dict)
    callback_url: Optional[str] = None
    callback_secret: Optional[str] = None


# -------------------- n8n API --------------------
class N8nSceneInput(BaseModel):
    title: str = ""
    narration_text: str = ""
    subtitle_text: str = ""
    visual_path: Optional[str] = None
    visual_url: Optional[str] = None
    visual_base64: Optional[str] = None
    visual_type: VisualType = "image"
    voice_audio_path: Optional[str] = None
    voice_audio_url: Optional[str] = None
    voice_audio_base64: Optional[str] = None
    voice_provenance: Dict[str, Any] = Field(default_factory=dict)
    sfx_audio_path: Optional[str] = None
    sfx_volume_db: float = -6.0
    duration_sec: Optional[float] = None
    motion_effect: MotionEffect = "zoom_in"
    transition_type: TransitionType = "crossfade"
    transition_duration: float = 0.5


class N8nRenderRequest(BaseModel):
    title: str = "n8n Video Render"
    aspect_ratio: AspectRatio = "16:9"
    resolution: ResolutionPreset = "1080p"
    fps: int = 30
    image_fit_mode: ImageFitMode = "contain_blur"
    subtitle_style: SubtitleStyle = "youtube_clean"
    subtitle_config: SubtitleConfig = Field(default_factory=SubtitleConfig)
    audio_config: AudioConfig = Field(default_factory=AudioConfig)
    bgm_path: Optional[str] = None
    bgm_url: Optional[str] = None
    bgm_metadata: Dict[str, Any] = Field(default_factory=dict)
    watermark_path: Optional[str] = None
    watermark_config: WatermarkConfig = Field(default_factory=WatermarkConfig)
    intro_path: Optional[str] = None
    outro_path: Optional[str] = None
    scenes: List[N8nSceneInput] = Field(min_length=1)
    category: str = "n8n"
    async_mode: bool = False
    callback_url: Optional[str] = None
    callback_secret: Optional[str] = None
