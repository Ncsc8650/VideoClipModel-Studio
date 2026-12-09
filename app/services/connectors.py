"""Ecosystem Connectors for 01 VoiceStudio, 02 PicModel, 03 MusicForge, and 04 FlowForge."""

from __future__ import annotations

import base64
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx


def _auth_headers(api_key: str) -> Dict[str, str]:
    key = (api_key or "").strip()
    if not key:
        return {}
    return {"X-API-Key": key, "Authorization": f"Bearer {key}"}


async def check_service_health(
    name: str,
    label: str,
    base_url: str,
    health_paths: List[str],
    api_key: str = "",
) -> Dict[str, Any]:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return {"id": name, "label": label, "url": "", "online": False, "status": "unconfigured", "latency_ms": None}

    headers = _auth_headers(api_key)
    t0 = time.perf_counter()
    last_err = ""
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            for path in health_paths:
                try:
                    resp = await client.get(f"{url}{path}", headers=headers)
                    if resp.status_code < 400:
                        latency = int((time.perf_counter() - t0) * 1000)
                        details: Any = None
                        if "application/json" in resp.headers.get("content-type", ""):
                            details = resp.json()
                        return {
                            "id": name,
                            "label": label,
                            "url": url,
                            "online": True,
                            "status": "online",
                            "latency_ms": latency,
                            "health_endpoint": path,
                            "details": details,
                        }
                    last_err = f"HTTP {resp.status_code}"
                except httpx.HTTPError as exc:
                    last_err = str(exc)
    except Exception as exc:
        last_err = str(exc)

    return {
        "id": name,
        "label": label,
        "url": url,
        "online": False,
        "status": "offline",
        "latency_ms": None,
        "error": last_err,
    }


async def check_all_ecosystem_health(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    import asyncio

    checks = [
        check_service_health(
            "voicestudio",
            "01 VoiceStudio TTS",
            cfg.get("voicestudio_url", ""),
            ["/api/health", "/health"],
            cfg.get("voicestudio_api_key", ""),
        ),
        check_service_health(
            "picmodel",
            "02 PicModel Studio",
            cfg.get("picmodel_url", ""),
            ["/api/v1/health", "/docs"],
            cfg.get("picmodel_api_key", ""),
        ),
        check_service_health(
            "musicforge",
            "03 MusicForge AI Studio",
            cfg.get("musicforge_url", ""),
            ["/health", "/api/v1/system/status"],
            cfg.get("musicforge_api_key", ""),
        ),
        check_service_health(
            "flowforge",
            "04 NavyFlowForge",
            cfg.get("flowforge_url", ""),
            ["/api/v1/system/health", "/health", "/api/health", "/api/docs", "/docs"],
            cfg.get("flowforge_api_key", ""),
        ),
    ]
    return list(await asyncio.gather(*checks))


# -------------------- 01 VoiceStudio TTS --------------------
async def fetch_voicestudio_voices(cfg: Dict[str, Any]) -> Dict[str, Any]:
    url = str(cfg.get("voicestudio_url") or "").rstrip("/")
    headers = _auth_headers(cfg.get("voicestudio_api_key", ""))
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{url}/api/v1/voices", headers=headers)
        resp.raise_for_status()
        return resp.json()


async def generate_voice_from_voicestudio(
    cfg: Dict[str, Any],
    *,
    text: str,
    voice: str = "1",
    mode: str = "edge",
    rate: str = "+0%",
    dest_dir: Path,
) -> Tuple[Path, Dict[str, Any]]:
    """Call 01 VoiceStudio /api/v1/tts/mp3 (with JSON fallback) and preserve Provenance Certificate."""
    url = str(cfg.get("voicestudio_url") or "").rstrip("/")
    if not url:
        raise RuntimeError("VOICESTUDIO_URL_MISSING")
    headers = _auth_headers(cfg.get("voicestudio_api_key", ""))
    payload = {
        "text": text,
        "voice": voice,
        "mode": mode,
        "rate": rate,
    }
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_file = dest_dir / f"vo_{uuid.uuid4().hex[:10]}.mp3"

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(f"{url}/api/v1/tts/mp3", headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"VOICESTUDIO_ERROR ({resp.status_code}): {resp.text[:300]}")
        out_file.write_bytes(resp.content)
        provenance: Dict[str, Any] = {
            "source": "01 VoiceStudio TTS",
            "service_url": url,
            "voice": voice,
            "mode": mode,
            "cert_id": resp.headers.get("X-TTS-Cert-Id", ""),
            "verify_url": resp.headers.get("X-TTS-Verify-Url", ""),
            "signature": resp.headers.get("X-TTS-Signature", ""),
        }
        # Optionally enrich with full certificate metadata if cert_id was returned
        if provenance["cert_id"]:
            try:
                v_resp = await client.get(f"{url}/api/v1/verify/{provenance['cert_id']}", headers=headers, timeout=5.0)
                if v_resp.status_code == 200:
                    v_data = v_resp.json()
                    cert = v_data.get("certificate") or v_data
                    if isinstance(cert, dict):
                        for field in ("owner_name", "website_url", "channel_handle", "youtube_proof_text", "created_at_utc"):
                            if cert.get(field):
                                provenance[field] = cert[field]
            except Exception:
                pass
        return out_file, provenance


# -------------------- 02 PicModel Studio --------------------
async def fetch_picmodel_storyboards(cfg: Dict[str, Any]) -> Any:
    url = str(cfg.get("picmodel_url") or "").rstrip("/")
    headers = _auth_headers(cfg.get("picmodel_api_key", ""))
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{url}/api/v1/storyboards", headers=headers)
        resp.raise_for_status()
        return resp.json()


async def generate_image_from_picmodel(
    cfg: Dict[str, Any],
    *,
    prompt: str,
    aspect_ratio: str = "16:9",
    style: str = "cinematic",
    dest_dir: Path,
) -> Path:
    """Call 02 PicModel POST /api/v1/n8n/generate and save image locally."""
    url = str(cfg.get("picmodel_url") or "").rstrip("/")
    if not url:
        raise RuntimeError("PICMODEL_URL_MISSING")
    headers = _auth_headers(cfg.get("picmodel_api_key", ""))
    payload = {
        "prompt": prompt,
        "aspect_ratio": aspect_ratio,
        "style": style,
        "include_base64": True,
    }
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_file = dest_dir / f"pic_{uuid.uuid4().hex[:10]}.png"

    async with httpx.AsyncClient(timeout=180.0) as client:
        resp = await client.post(f"{url}/api/v1/n8n/generate", headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"PICMODEL_ERROR ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()

        # Support both single item response and items[] list response
        item = data
        if isinstance(data.get("items"), list) and data["items"]:
            item = data["items"][0]
        elif isinstance(data.get("images"), list) and data["images"]:
            item = data["images"][0]

        if item.get("image_base64"):
            out_file.write_bytes(base64.b64decode(item["image_base64"]))
            return out_file

        img_url = item.get("image_url") or item.get("url")
        if not img_url and item.get("filename"):
            img_url = f"{url}/outputs/{item['filename']}"
        if img_url:
            if img_url.startswith("/"):
                img_url = f"{url}{img_url}"
            dl = await client.get(img_url, headers=headers, follow_redirects=True)
            dl.raise_for_status()
            out_file.write_bytes(dl.content)
            return out_file

        local_fp = item.get("file_path")
        if local_fp and Path(local_fp).exists():
            out_file.write_bytes(Path(local_fp).read_bytes())
            return out_file

        raise RuntimeError("PICMODEL_EMPTY_IMAGE: PicModel response did not contain image_base64, url, or file_path.")


async def import_storyboard_from_picmodel(
    cfg: Dict[str, Any],
    storyboard_id: str,
    dest_dir: Path,
) -> Dict[str, Any]:
    """Fetch a PicModel storyboard and download its scene images into local media/."""
    url = str(cfg.get("picmodel_url") or "").rstrip("/")
    headers = _auth_headers(cfg.get("picmodel_api_key", ""))
    dest_dir.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.get(f"{url}/api/v1/storyboards/{storyboard_id}", headers=headers)
        resp.raise_for_status()
        sb = resp.json()
        imported_scenes: List[Dict[str, Any]] = []
        for idx, sc in enumerate(sb.get("scenes") or []):
            local_img: Optional[str] = None
            fname = sc.get("filename") or sc.get("image_filename")
            fp = sc.get("file_path") or sc.get("image_path")
            img_url = sc.get("image_url") or (f"{url}/outputs/{fname}" if fname else None)
            if img_url:
                if img_url.startswith("/"):
                    img_url = f"{url}{img_url}"
                dl = await client.get(img_url, headers=headers, follow_redirects=True)
                if dl.status_code == 200:
                    target = dest_dir / f"sb_{storyboard_id}_{idx + 1}.png"
                    target.write_bytes(dl.content)
                    local_img = str(target)
            elif fp and Path(fp).exists():
                target = dest_dir / f"sb_{storyboard_id}_{idx + 1}{Path(fp).suffix or '.png'}"
                target.write_bytes(Path(fp).read_bytes())
                local_img = str(target)
            imported_scenes.append(
                {
                    "scene_order": idx + 1,
                    "title": sc.get("title") or f"Scene {idx + 1}",
                    "narration_text": sc.get("narration") or sc.get("script") or sc.get("text") or "",
                    "visual_prompt": sc.get("prompt") or sc.get("image_prompt") or "",
                    "visual_path": local_img,
                }
            )
        return {"title": sb.get("title") or f"PicModel Storyboard {storyboard_id}", "scenes": imported_scenes}


# -------------------- 03 MusicForge AI Studio --------------------
async def fetch_musicforge_tracks(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    url = str(cfg.get("musicforge_url") or "").rstrip("/")
    headers = _auth_headers(cfg.get("musicforge_api_key", ""))
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{url}/api/v1/tracks", headers=headers)
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, list) else data.get("tracks", [])


async def download_musicforge_track(
    cfg: Dict[str, Any],
    track_id: str,
    dest_dir: Path,
) -> Tuple[Path, Dict[str, Any]]:
    url = str(cfg.get("musicforge_url") or "").rstrip("/")
    headers = _auth_headers(cfg.get("musicforge_api_key", ""))
    dest_dir.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=60.0) as client:
        meta: Dict[str, Any] = {"source": "03 MusicForge AI Studio", "track_id": track_id, "service_url": url}
        try:
            m_resp = await client.get(f"{url}/api/v1/tracks/{track_id}", headers=headers)
            if m_resp.status_code == 200 and isinstance(m_resp.json(), dict):
                t_info = m_resp.json()
                meta.update(
                    {
                        "title": t_info.get("title", ""),
                        "bpm": t_info.get("bpm"),
                        "musical_key": t_info.get("musical_key"),
                        "duration_sec": t_info.get("duration_sec"),
                        "model_name": t_info.get("model_name", "ACE-Step 1.5"),
                    }
                )
        except Exception:
            pass

        stream_resp = await client.get(f"{url}/api/v1/tracks/{track_id}/stream", headers=headers, follow_redirects=True)
        if stream_resp.status_code >= 400:
            raise RuntimeError(f"MUSICFORGE_DOWNLOAD_ERROR ({stream_resp.status_code}): {stream_resp.text[:250]}")
        ctype = stream_resp.headers.get("content-type", "")
        ext = ".wav" if "wav" in ctype else (".ogg" if "ogg" in ctype else ".mp3")
        out_file = dest_dir / f"bgm_mf_{track_id[:12]}_{uuid.uuid4().hex[:6]}{ext}"
        out_file.write_bytes(stream_resp.content)
        return out_file, meta
