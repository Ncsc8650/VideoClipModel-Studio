"""Base contract for Pluggable AI Video Generator Adapters (Zero Fake Outputs policy)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional


class AdapterError(RuntimeError):
    """Structured error raised whenever an AI video engine is unconfigured, offline, or fails.

    Zero Fake Outputs Policy: Adapters MUST raise AdapterError instead of returning
    fake, placeholder, or silent fallback clips.
    """

    def __init__(
        self,
        error_code: str,
        message: str,
        adapter_name: str,
        recommended_fallback: str = "ffmpeg_motion",
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.adapter_name = adapter_name
        self.recommended_fallback = recommended_fallback

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": "failed",
            "adapter": self.adapter_name,
            "error_code": self.error_code,
            "error_message": self.message,
            "recommended_fallback": self.recommended_fallback,
        }


@dataclass
class VideoGenRequest:
    prompt: str
    output_dir: Path
    image_path: Optional[str] = None
    duration_sec: float = 5.0
    aspect_ratio: str = "16:9"


@dataclass
class VideoGenResult:
    video_path: Path
    adapter_name: str
    model_name: str
    duration_sec: float
    provider_job_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class BaseVideoAdapter(ABC):
    name: str = "base"
    display_name: str = "Base Video Adapter"
    provider_type: str = "cloud"  # cloud | local_gpu
    description: str = ""

    @abstractmethod
    def is_configured(self, config: Dict[str, Any]) -> bool:
        """Return True only when required credentials or worker URL are present."""

    @abstractmethod
    async def health(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Return honest readiness status for the Settings / Ecosystem UI."""

    @abstractmethod
    async def generate(self, req: VideoGenRequest, config: Dict[str, Any]) -> VideoGenResult:
        """Generate a real AI video clip or raise AdapterError (Zero Fake Outputs)."""
