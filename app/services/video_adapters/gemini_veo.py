"""Google Gemini Veo Cloud Video Adapter (Image-to-Video / Text-to-Video)."""

from __future__ import annotations

import asyncio
import base64
import uuid
from pathlib import Path
from typing import Any, Dict

import httpx

from app.services.video_adapters.base import AdapterError, BaseVideoAdapter, VideoGenRequest, VideoGenResult


class GeminiVeoAdapter(BaseVideoAdapter):
    name = "gemini_veo"
    display_name = "Google Gemini Veo"
    provider_type = "cloud"
    description = "Google Gemini Veo API for cinematic Text-to-Video and Image-to-Video generation."

    def is_configured(self, config: Dict[str, Any]) -> bool:
        return bool(str(config.get("gemini_api_key") or "").strip())

    async def health(self, config: Dict[str, Any]) -> Dict[str, Any]:
        configured = self.is_configured(config)
        return {
            "name": self.name,
            "display_name": self.display_name,
            "provider_type": self.provider_type,
            "configured": configured,
            "status": "ready" if configured else "not_configured",
            "model": config.get("gemini_veo_model") or "veo-2.0-generate-001",
            "message": "API key configured." if configured else "Set GEMINI_API_KEY in Settings or .env.",
        }

    async def generate(self, req: VideoGenRequest, config: Dict[str, Any]) -> VideoGenResult:
        api_key = str(config.get("gemini_api_key") or "").strip()
        model = str(config.get("gemini_veo_model") or "veo-2.0-generate-001").strip()
        if not api_key:
            raise AdapterError(
                error_code="ADAPTER_NOT_CONFIGURED",
                message="Google Gemini Veo requires GEMINI_API_KEY. Switch scene to FFmpeg Motion (Ken Burns) or configure the key in Settings.",
                adapter_name=self.name,
            )

        instance: Dict[str, Any] = {"prompt": req.prompt}
        if req.image_path and Path(req.image_path).exists():
            raw = Path(req.image_path).read_bytes()
            instance["image"] = {
                "bytesBase64Encoded": base64.b64encode(raw).decode("ascii"),
                "mimeType": "image/png" if req.image_path.lower().endswith(".png") else "image/jpeg",
            }

        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:predictLongRunning"
        payload = {
            "instances": [instance],
            "parameters": {
                "aspectRatio": req.aspect_ratio if req.aspect_ratio in ("16:9", "9:16") else "16:9",
                "durationSeconds": max(5, min(8, int(round(req.duration_sec)))),
            },
        }
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(endpoint, params={"key": api_key}, json=payload)
                if resp.status_code >= 400:
                    raise AdapterError(
                        error_code="UPSTREAM_API_ERROR",
                        message=f"Gemini Veo HTTP {resp.status_code}: {resp.text[:300]}",
                        adapter_name=self.name,
                    )
                op_data = resp.json()
                op_name = op_data.get("name")
                if not op_name:
                    raise AdapterError("UPSTREAM_INVALID_RESPONSE", "Missing operation name from Gemini Veo.", self.name)

                poll_url = f"https://generativelanguage.googleapis.com/v1beta/{op_name}"
                for _ in range(90):
                    await asyncio.sleep(4)
                    poll_resp = await client.get(poll_url, params={"key": api_key})
                    poll_json = poll_resp.json()
                    if poll_json.get("done"):
                        if poll_json.get("error"):
                            raise AdapterError("UPSTREAM_JOB_FAILED", str(poll_json["error"]), self.name)
                        samples = (
                            poll_json.get("response", {})
                            .get("generateVideoResponse", {})
                            .get("generatedSamples", [])
                        )
                        if not samples:
                            raise AdapterError("EMPTY_VIDEO_RESULT", "Gemini Veo returned no video samples.", self.name)
                        video_uri = samples[0].get("video", {}).get("uri")
                        if not video_uri:
                            raise AdapterError("EMPTY_VIDEO_URI", "Gemini Veo sample missing video URI.", self.name)
                        dl = await client.get(video_uri, params={"key": api_key}, follow_redirects=True)
                        dl.raise_for_status()
                        out_path = req.output_dir / f"veo_{uuid.uuid4().hex[:10]}.mp4"
                        out_path.write_bytes(dl.content)
                        return VideoGenResult(
                            video_path=out_path,
                            adapter_name=self.name,
                            model_name=model,
                            duration_sec=req.duration_sec,
                            provider_job_id=op_name,
                        )
                raise AdapterError("UPSTREAM_TIMEOUT", "Timed out waiting for Gemini Veo video.", self.name)
        except AdapterError:
            raise
        except httpx.HTTPError as exc:
            raise AdapterError("ADAPTER_NETWORK_ERROR", f"Gemini Veo network error: {exc}", self.name) from exc
