"""Registry for Pluggable AI Video Adapters."""

from __future__ import annotations

from typing import Any, Dict, List

from app.services.video_adapters.base import AdapterError, BaseVideoAdapter
from app.services.video_adapters.fal_ai import FalAiVideoAdapter
from app.services.video_adapters.gemini_veo import GeminiVeoAdapter
from app.services.video_adapters.local_gpu import LocalGpuWorkerAdapter
from app.services.video_adapters.runway import RunwayVideoAdapter


_ADAPTERS: Dict[str, BaseVideoAdapter] = {
    "gemini_veo": GeminiVeoAdapter(),
    "fal_ai": FalAiVideoAdapter(),
    "runway": RunwayVideoAdapter(),
    "local_gpu": LocalGpuWorkerAdapter(),
}


def get_adapter(name: str) -> BaseVideoAdapter:
    adapter = _ADAPTERS.get(name)
    if not adapter:
        raise AdapterError(
            error_code="UNKNOWN_ADAPTER",
            message=f"Unknown AI Video adapter '{name}'. Available: {', '.join(_ADAPTERS.keys())}.",
            adapter_name=name,
        )
    return adapter


def list_adapters() -> List[BaseVideoAdapter]:
    return list(_ADAPTERS.values())


async def get_adapters_status(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for adapter in _ADAPTERS.values():
        results.append(await adapter.health(config))
    return results
