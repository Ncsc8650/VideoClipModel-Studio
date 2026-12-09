"""Fal.ai Cloud Video Adapter (Kling / Wan / LTX-Video)."""

from __future__ import annotations

import asyncio
import base64
import uuid
from pathlib import Path
from typing import Any, Dict

import httpx

from app.services.video_adapters.base import AdapterError, BaseVideoAdapter, VideoGenRequest, VideoGenResult


class FalAiVideoAdapter(BaseVideoAdapter):
    name = "fal_ai"
    display_name = "Fal.ai (Kling / Wan / LTX)"
    provider_type = "cloud"
    description = "Fal.ai queue API supporting Kling, Wan 2.1, and LTX-Video models."

    def is_configured(self, config: Dict[str, Any]) -> bool:
        return bool(str(config.get("fal_api_key") or "").strip())

    async def health(self, config: Dict[str, Any]) -> Dict[str, Any]:
        configured = self.is_configured(config)
        return {
            "name": self.name,
            "display_name": self.display_name,
            "provider_type": self.provider_type,
            "configured": configured,
            "status": "ready" if configured else "not_configured",
            "model": config.get("fal_video_model") or "fal-ai/kling-video/v1.6/standard/image-to-video",
            "message": "API key configured." if configured else "Set FAL_API_KEY in Settings or .env.",
        }

    async def generate(self, req: VideoGenRequest, config: Dict[str, Any]) -> VideoGenResult:
        api_key = str(config.get("fal_api_key") or "").strip()
        model = str(config.get("fal_video_model") or "fal-ai/kling-video/v1.6/standard/image-to-video").strip()
        if not api_key:
            raise AdapterError(
                error_code="ADAPTER_NOT_CONFIGURED",
                message="Fal.ai adapter requires FAL_API_KEY. Configure it in Settings or switch scene to FFmpeg Motion.",
                adapter_name=self.name,
            )

        payload: Dict[str, Any] = {
            "prompt": req.prompt,
            "aspect_ratio": req.aspect_ratio,
            "duration": "5" if req.duration_sec <= 6 else "10",
        }
        if req.image_path and Path(req.image_path).exists():
            raw = Path(req.image_path).read_bytes()
            mime = "image/png" if req.image_path.lower().endswith(".png") else "image/jpeg"
            payload["image_url"] = f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"

        headers = {"Authorization": f"Key {api_key}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                submit = await client.post(f"https://queue.fal.run/{model}", headers=headers, json=payload)
                if submit.status_code >= 400:
                    raise AdapterError("UPSTREAM_API_ERROR", f"Fal.ai HTTP {submit.status_code}: {submit.text[:300]}", self.name)
                sub_data = submit.json()
                status_url = sub_data.get("status_url")
                response_url = sub_data.get("response_url")
                req_id = sub_data.get("request_id")
                if not status_url or not response_url:
                    raise AdapterError("UPSTREAM_INVALID_RESPONSE", "Fal.ai missing status/response URL.", self.name)

                for _ in range(90):
                    await asyncio.sleep(3)
                    st = (await client.get(status_url, headers=headers)).json()
                    if st.get("status") == "COMPLETED":
                        res = (await client.get(response_url, headers=headers)).json()
                        video_url = (res.get("video") or {}).get("url")
                        if not video_url:
                            raise AdapterError("EMPTY_VIDEO_URL", "Fal.ai response missing video.url.", self.name)
                        dl = await client.get(video_url, follow_redirects=True)
                        dl.raise_for_status()
                        out_path = req.output_dir / f"fal_{uuid.uuid4().hex[:10]}.mp4"
                        out_path.write_bytes(dl.content)
                        return VideoGenResult(
                            video_path=out_path,
                            adapter_name=self.name,
                            model_name=model,
                            duration_sec=req.duration_sec,
                            provider_job_id=req_id,
                        )
                    if st.get("status") in ("FAILED", "CANCELLED"):
                        raise AdapterError("UPSTREAM_JOB_FAILED", f"Fal.ai job {st.get('status')}", self.name)
                raise AdapterError("UPSTREAM_TIMEOUT", "Timed out waiting for Fal.ai video.", self.name)
        except AdapterError:
            raise
        except httpx.HTTPError as exc:
            raise AdapterError("ADAPTER_NETWORK_ERROR", f"Fal.ai network error: {exc}", self.name) from exc
