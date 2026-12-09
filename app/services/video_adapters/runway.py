"""Runway Cloud Video Adapter (Gen-3 Alpha / Gen-4)."""

from __future__ import annotations

import asyncio
import base64
import uuid
from pathlib import Path
from typing import Any, Dict

import httpx

from app.services.video_adapters.base import AdapterError, BaseVideoAdapter, VideoGenRequest, VideoGenResult


class RunwayVideoAdapter(BaseVideoAdapter):
    name = "runway"
    display_name = "Runway (Gen-3 / Gen-4)"
    provider_type = "cloud"
    description = "Runway ML Image-to-Video API adapter."

    def is_configured(self, config: Dict[str, Any]) -> bool:
        return bool(str(config.get("runway_api_key") or "").strip())

    async def health(self, config: Dict[str, Any]) -> Dict[str, Any]:
        configured = self.is_configured(config)
        return {
            "name": self.name,
            "display_name": self.display_name,
            "provider_type": self.provider_type,
            "configured": configured,
            "status": "ready" if configured else "not_configured",
            "model": config.get("runway_video_model") or "gen3a_turbo",
            "message": "API key configured." if configured else "Set RUNWAY_API_KEY in Settings or .env.",
        }

    async def generate(self, req: VideoGenRequest, config: Dict[str, Any]) -> VideoGenResult:
        api_key = str(config.get("runway_api_key") or "").strip()
        model = str(config.get("runway_video_model") or "gen3a_turbo").strip()
        if not api_key:
            raise AdapterError(
                error_code="ADAPTER_NOT_CONFIGURED",
                message="Runway adapter requires RUNWAY_API_KEY. Configure it in Settings or switch scene to FFmpeg Motion.",
                adapter_name=self.name,
            )

        if not req.image_path or not Path(req.image_path).exists():
            raise AdapterError(
                error_code="MISSING_REFERENCE_IMAGE",
                message="Runway image_to_video requires a source image file.",
                adapter_name=self.name,
            )

        raw = Path(req.image_path).read_bytes()
        mime = "image/png" if req.image_path.lower().endswith(".png") else "image/jpeg"
        ratio = "768:1280" if req.aspect_ratio == "9:16" else "1280:768"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "X-Runway-Version": "2024-11-06",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "promptImage": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}",
            "promptText": req.prompt,
            "duration": 5 if req.duration_sec <= 6 else 10,
            "ratio": ratio,
        }

        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post("https://api.dev.runwayml.com/v1/image_to_video", headers=headers, json=payload)
                if resp.status_code >= 400:
                    raise AdapterError("UPSTREAM_API_ERROR", f"Runway HTTP {resp.status_code}: {resp.text[:300]}", self.name)
                task_id = resp.json().get("id")
                if not task_id:
                    raise AdapterError("UPSTREAM_INVALID_RESPONSE", "Runway missing task id.", self.name)

                for _ in range(90):
                    await asyncio.sleep(4)
                    st = (await client.get(f"https://api.dev.runwayml.com/v1/tasks/{task_id}", headers=headers)).json()
                    if st.get("status") == "SUCCEEDED":
                        outputs = st.get("output") or []
                        if not outputs:
                            raise AdapterError("EMPTY_VIDEO_URL", "Runway task returned empty output.", self.name)
                        dl = await client.get(outputs[0], follow_redirects=True)
                        dl.raise_for_status()
                        out_path = req.output_dir / f"runway_{uuid.uuid4().hex[:10]}.mp4"
                        out_path.write_bytes(dl.content)
                        return VideoGenResult(
                            video_path=out_path,
                            adapter_name=self.name,
                            model_name=model,
                            duration_sec=req.duration_sec,
                            provider_job_id=task_id,
                        )
                    if st.get("status") in ("FAILED", "CANCELLED"):
                        raise AdapterError("UPSTREAM_JOB_FAILED", st.get("failure") or "Runway task failed.", self.name)
                raise AdapterError("UPSTREAM_TIMEOUT", "Timed out waiting for Runway video.", self.name)
        except AdapterError:
            raise
        except httpx.HTTPError as exc:
            raise AdapterError("ADAPTER_NETWORK_ERROR", f"Runway network error: {exc}", self.name) from exc
