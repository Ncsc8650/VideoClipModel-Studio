"""FlowForge (04) Drop-in Ecosystem Plugin Bundle (05 VideoClipModel + 01/02/03 Connectors).

Copy this file into `D:\\aigemini\\autobotNAVYH\\plugins\\videoclipmodel_plugin.py`
(FlowForge auto-discovers `*_plugin.py` files exposing `register(registry)`).
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict

import httpx

from node_registry.base import BaseNodeExecutor, NodeExecutionContext, NodeExecutionResult
from node_registry.registry import NodeRegistry
from node_registry.schemas import ConfigFieldSchema, NodeDefinition, PortSchema


def _headers(api_key: str = "") -> Dict[str, str]:
    key = (api_key or "").strip()
    return {"X-API-Key": key, "Authorization": f"Bearer {key}"} if key else {}


class VideoClipModelNode(BaseNodeExecutor):
    """05 VideoClipModel Studio Node (supports Assemble Video, Full Pipeline & AI Video Adapter)."""

    definition = NodeDefinition(
        type_key="videoclipmodel_studio",
        name="05 VideoClipModel Studio",
        category="AI Content Ecosystem",
        description="Assemble MP4 videos with FFmpeg Ken Burns, Thai ASS subtitles, Auto-Ducking (-14 LUFS), or run 01->05 Full Pipeline.",
        icon="film",
        color="#6366f1",
        version="1.0.0",
        availability="ready",
        inputs=[
            PortSchema(name="scenes", label="Scenes Array", data_type="array", required=False),
            PortSchema(name="script", label="Script Text", data_type="text", required=False),
        ],
        outputs=[
            PortSchema(name="video", label="Rendered Video", data_type="video"),
            PortSchema(name="output", label="Render Result JSON", data_type="json"),
        ],
        config_schema=[
            ConfigFieldSchema(key="base_url", label="VideoClipModel URL", widget="text", default="http://127.0.0.1:8795", required=True),
            ConfigFieldSchema(key="api_key", label="API Key (optional)", widget="text", default=""),
            ConfigFieldSchema(
                key="action",
                label="Action",
                widget="select",
                default="render_video",
                options=[
                    {"label": "Assemble Video (Scenes -> MP4)", "value": "render_video"},
                    {"label": "Full Pipeline (Script -> 01+02+03 -> MP4)", "value": "full_pipeline"},
                    {"label": "Render Existing Project ID", "value": "render_project"},
                ],
            ),
            ConfigFieldSchema(key="title", label="Video Title", widget="text", default="FlowForge Video"),
            ConfigFieldSchema(
                key="aspect_ratio",
                label="Aspect Ratio",
                widget="select",
                default="9:16",
                options=[
                    {"label": "16:9 YouTube", "value": "16:9"},
                    {"label": "9:16 TikTok / Reels", "value": "9:16"},
                    {"label": "1:1 Square", "value": "1:1"},
                    {"label": "4:5 Portrait", "value": "4:5"},
                ],
            ),
            ConfigFieldSchema(
                key="subtitle_style",
                label="Thai Subtitle Style",
                widget="select",
                default="tiktok_bold_box",
                options=[
                    {"label": "YouTube Clean", "value": "youtube_clean"},
                    {"label": "TikTok Bold Box", "value": "tiktok_bold_box"},
                    {"label": "Minimal", "value": "minimal"},
                    {"label": "None", "value": "none"},
                ],
            ),
            ConfigFieldSchema(key="ducking_enabled", label="BGM Auto-Ducking", widget="toggle", default=True),
            ConfigFieldSchema(key="script", label="Script (for Full Pipeline)", widget="textarea", default=""),
            ConfigFieldSchema(key="poll_interval_sec", label="Poll Interval (s)", widget="number", default=2),
        ],
    )

    async def execute(self, ctx: NodeExecutionContext) -> NodeExecutionResult:
        base_url = str(ctx.config.get("base_url") or "http://127.0.0.1:8795").rstrip("/")
        headers = _headers(str(ctx.config.get("api_key") or ""))
        action = str(ctx.config.get("action") or "render_video")
        poll_sec = max(1, int(ctx.config.get("poll_interval_sec") or 2))

        input_payload: Dict[str, Any] = {
            "action": action,
            "title": ctx.config.get("title") or "FlowForge Video",
            "aspect_ratio": ctx.config.get("aspect_ratio") or "9:16",
            "subtitle_style": ctx.config.get("subtitle_style") or "tiktok_bold_box",
            "ducking_enabled": bool(ctx.config.get("ducking_enabled", True)),
            "async_mode": True,
        }
        if ctx.inputs.get("scenes"):
            input_payload["scenes"] = ctx.inputs["scenes"]
        if ctx.inputs.get("script") or ctx.config.get("script"):
            input_payload["script"] = ctx.inputs.get("script") or ctx.config.get("script")

        ctx.log(f"Submitting {action} job to VideoClipModel at {base_url}")
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{base_url}/execute",
                headers=headers,
                json={"execution_id": ctx.execution_id, "node_id": ctx.node_id, "input": input_payload},
            )
            resp.raise_for_status()
            job = resp.json()
            job_id = job["job_id"]

            while True:
                if ctx.is_cancelled():
                    await client.post(f"{base_url}/jobs/{job_id}/cancel", headers=headers)
                    raise asyncio.CancelledError("Cancelled by FlowForge")
                st = (await client.get(f"{base_url}/jobs/{job_id}", headers=headers)).json()
                ctx.report_progress(float(st.get("progress") or 0.0), str(st.get("stage") or st.get("status")))
                if st["status"] == "completed":
                    break
                if st["status"] in ("failed", "cancelled"):
                    raise RuntimeError(f"VideoClipModel job {st['status']}: {st.get('error_message')}")
                await asyncio.sleep(poll_sec)

            result = (await client.get(f"{base_url}/jobs/{job_id}/result", headers=headers)).json()
            return NodeExecutionResult(output={"output": result, "video": result.get("output_data", {})})


class VoiceStudioNode(BaseNodeExecutor):
    """01 VoiceStudio TTS Node for FlowForge."""

    definition = NodeDefinition(
        type_key="voicestudio_tts",
        name="01 VoiceStudio TTS",
        category="AI Content Ecosystem",
        description="Generate Thai/English MP3 voiceover with Copyright Provenance Certificate from 01 VoiceStudio.",
        icon="mic",
        color="#10b981",
        version="1.0.0",
        availability="ready",
        inputs=[PortSchema(name="text", label="Narration Text", data_type="text", required=True)],
        outputs=[PortSchema(name="audio", label="Voice Audio + Cert", data_type="audio")],
        config_schema=[
            ConfigFieldSchema(key="base_url", label="VoiceStudio URL", widget="text", default="http://127.0.0.1:8765"),
            ConfigFieldSchema(key="api_key", label="API Key", widget="text", default=""),
            ConfigFieldSchema(key="voice", label="Voice ID", widget="text", default="1"),
            ConfigFieldSchema(key="mode", label="Mode", widget="text", default="edge"),
        ],
    )

    async def execute(self, ctx: NodeExecutionContext) -> NodeExecutionResult:
        base_url = str(ctx.config.get("base_url") or "http://127.0.0.1:8765").rstrip("/")
        headers = _headers(str(ctx.config.get("api_key") or ""))
        text = str(ctx.inputs.get("text") or ctx.config.get("text") or "")
        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(
                f"{base_url}/api/v1/tts/json",
                headers=headers,
                json={"text": text, "voice": ctx.config.get("voice", "1"), "mode": ctx.config.get("mode", "edge")},
            )
            r.raise_for_status()
            return NodeExecutionResult(output={"audio": r.json()})


class PicModelNode(BaseNodeExecutor):
    """02 PicModel Studio Node for FlowForge."""

    definition = NodeDefinition(
        type_key="picmodel_generate",
        name="02 PicModel Studio",
        category="AI Content Ecosystem",
        description="Generate AI image or storyboard scenes via 02 PicModel Studio.",
        icon="image",
        color="#f59e0b",
        version="1.0.0",
        availability="ready",
        inputs=[PortSchema(name="prompt", label="Image Prompt", data_type="text", required=True)],
        outputs=[PortSchema(name="image", label="Generated Image", data_type="image")],
        config_schema=[
            ConfigFieldSchema(key="base_url", label="PicModel URL", widget="text", default="http://127.0.0.1:8785"),
            ConfigFieldSchema(key="api_key", label="API Key", widget="text", default=""),
            ConfigFieldSchema(key="aspect_ratio", label="Aspect Ratio", widget="text", default="16:9"),
            ConfigFieldSchema(key="style", label="Style", widget="text", default="cinematic"),
        ],
    )

    async def execute(self, ctx: NodeExecutionContext) -> NodeExecutionResult:
        base_url = str(ctx.config.get("base_url") or "http://127.0.0.1:8785").rstrip("/")
        headers = _headers(str(ctx.config.get("api_key") or ""))
        prompt = str(ctx.inputs.get("prompt") or ctx.config.get("prompt") or "")
        async with httpx.AsyncClient(timeout=180.0) as client:
            r = await client.post(
                f"{base_url}/api/v1/n8n/generate",
                headers=headers,
                json={"prompt": prompt, "aspect_ratio": ctx.config.get("aspect_ratio", "16:9"), "style": ctx.config.get("style", "cinematic")},
            )
            r.raise_for_status()
            return NodeExecutionResult(output={"image": r.json()})


class MusicForgeNode(BaseNodeExecutor):
    """03 MusicForge AI Studio Node for FlowForge."""

    definition = NodeDefinition(
        type_key="musicforge_bgm",
        name="03 MusicForge BGM",
        category="AI Content Ecosystem",
        description="List or fetch BGM tracks from 03 MusicForge AI Studio.",
        icon="music",
        color="#ec4899",
        version="1.0.0",
        availability="ready",
        inputs=[PortSchema(name="track_id", label="Track ID (optional)", data_type="string", required=False)],
        outputs=[PortSchema(name="bgm", label="Music Track Info", data_type="json")],
        config_schema=[
            ConfigFieldSchema(key="base_url", label="MusicForge URL", widget="text", default="http://127.0.0.1:8790"),
            ConfigFieldSchema(key="api_key", label="API Key / Bearer Token", widget="text", default=""),
        ],
    )

    async def execute(self, ctx: NodeExecutionContext) -> NodeExecutionResult:
        base_url = str(ctx.config.get("base_url") or "http://127.0.0.1:8790").rstrip("/")
        headers = _headers(str(ctx.config.get("api_key") or ""))
        track_id = ctx.inputs.get("track_id")
        endpoint = f"{base_url}/api/v1/tracks/{track_id}" if track_id else f"{base_url}/api/v1/tracks"
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(endpoint, headers=headers)
            r.raise_for_status()
            return NodeExecutionResult(output={"bgm": r.json()})


def register(registry: NodeRegistry) -> None:
    """Entrypoint called automatically by FlowForge plugins/loader.py."""
    registry.register_executor(VideoClipModelNode())
    registry.register_executor(VoiceStudioNode())
    registry.register_executor(PicModelNode())
    registry.register_executor(MusicForgeNode())
