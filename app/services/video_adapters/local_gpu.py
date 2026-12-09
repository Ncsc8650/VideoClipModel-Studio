"""Local / Remote Open-Source GPU Worker Adapter (Wan2.1 / LTX-Video)."""

from __future__ import annotations

import base64
import uuid
from pathlib import Path
from typing import Any, Dict

import httpx

from app.services.video_adapters.base import AdapterError, BaseVideoAdapter, VideoGenRequest, VideoGenResult


class LocalGpuWorkerAdapter(BaseVideoAdapter):
    name = "local_gpu"
    display_name = "Local / Remote GPU Worker (Wan2.1 / LTX-Video)"
    provider_type = "local_gpu"
    description = "Connects to a self-hosted GPU worker running Wan2.1 or LTX-Video over HTTP."

    def is_configured(self, config: Dict[str, Any]) -> bool:
        return bool(str(config.get("local_gpu_worker_url") or "").strip())

    async def health(self, config: Dict[str, Any]) -> Dict[str, Any]:
        url = str(config.get("local_gpu_worker_url") or "").strip().rstrip("/")
        if not url:
            return {
                "name": self.name,
                "display_name": self.display_name,
                "provider_type": self.provider_type,
                "configured": False,
                "status": "not_configured",
                "model": "wan2.1 / ltx-video",
                "message": "Set LOCAL_GPU_WORKER_URL in Settings or .env to enable.",
            }
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                r = await client.get(f"{url}/health")
                if r.status_code == 200:
                    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                    return {
                        "name": self.name,
                        "display_name": self.display_name,
                        "provider_type": self.provider_type,
                        "configured": True,
                        "status": "online",
                        "model": data.get("model", "wan2.1 / ltx-video"),
                        "message": "GPU Worker online.",
                    }
        except Exception as exc:
            return {
                "name": self.name,
                "display_name": self.display_name,
                "provider_type": self.provider_type,
                "configured": True,
                "status": "offline",
                "model": "wan2.1 / ltx-video",
                "message": f"GPU Worker unreachable: {exc}",
            }
        return {
            "name": self.name,
            "display_name": self.display_name,
            "provider_type": self.provider_type,
            "configured": True,
            "status": "offline",
            "model": "wan2.1 / ltx-video",
            "message": "GPU Worker returned non-200 health status.",
        }

    async def generate(self, req: VideoGenRequest, config: Dict[str, Any]) -> VideoGenResult:
        url = str(config.get("local_gpu_worker_url") or "").strip().rstrip("/")
        api_key = str(config.get("local_gpu_worker_api_key") or "").strip()
        if not url:
            raise AdapterError(
                error_code="ADAPTER_NOT_CONFIGURED",
                message="Local/Remote GPU Worker URL is not configured. Switch scene to FFmpeg Motion or set LOCAL_GPU_WORKER_URL.",
                adapter_name=self.name,
            )

        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["X-API-Key"] = api_key

        payload: Dict[str, Any] = {
            "prompt": req.prompt,
            "duration_sec": req.duration_sec,
            "aspect_ratio": req.aspect_ratio,
        }
        if req.image_path and Path(req.image_path).exists():
            payload["image_base64"] = base64.b64encode(Path(req.image_path).read_bytes()).decode("ascii")

        try:
            async with httpx.AsyncClient(timeout=300.0) as client:
                resp = await client.post(f"{url}/generate", headers=headers, json=payload)
                if resp.status_code >= 400:
                    raise AdapterError("ADAPTER_OFFLINE", f"GPU Worker HTTP {resp.status_code}: {resp.text[:300]}", self.name)
                ctype = resp.headers.get("content-type", "")
                out_path = req.output_dir / f"gpu_{uuid.uuid4().hex[:10]}.mp4"
                if "video/" in ctype or "application/octet-stream" in ctype:
                    out_path.write_bytes(resp.content)
                else:
                    data = resp.json()
                    if data.get("video_base64"):
                        out_path.write_bytes(base64.b64decode(data["video_base64"]))
                    elif data.get("video_url"):
                        dl = await client.get(data["video_url"], follow_redirects=True)
                        dl.raise_for_status()
                        out_path.write_bytes(dl.content)
                    else:
                        raise AdapterError("EMPTY_VIDEO_RESULT", "GPU Worker did not return video bytes or URL.", self.name)
                return VideoGenResult(
                    video_path=out_path,
                    adapter_name=self.name,
                    model_name="local_gpu_worker",
                    duration_sec=req.duration_sec,
                )
        except AdapterError:
            raise
        except httpx.HTTPError as exc:
            raise AdapterError(
                error_code="ADAPTER_OFFLINE",
                message=f"GPU Worker at {url} is offline or unreachable: {exc}",
                adapter_name=self.name,
            ) from exc
