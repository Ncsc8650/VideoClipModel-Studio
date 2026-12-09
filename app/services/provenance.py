"""Provenance & Copyright Manifest generator combining 01 VoiceStudio and 03 MusicForge credits."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_provenance_manifest(
    *,
    video_id: str,
    project_id: str,
    title: str,
    video_path: Path,
    duration_sec: float,
    aspect_ratio: str,
    width: int,
    height: int,
    scenes_meta: List[Dict[str, Any]],
    bgm_metadata: Dict[str, Any],
    output_dir: Path,
) -> tuple[Path, Path, Dict[str, Any]]:
    """Build JSON Provenance Manifest and human-readable YouTube Proof TXT."""
    now_iso = datetime.now(timezone.utc).isoformat()
    video_hash = sha256_file(video_path) if video_path.exists() else ""

    voice_certs: List[Dict[str, Any]] = []
    visual_sources: List[Dict[str, Any]] = []
    for sc in scenes_meta:
        vp = sc.get("voice_provenance") or {}
        if vp:
            voice_certs.append(
                {
                    "scene_order": sc.get("scene_order"),
                    "scene_title": sc.get("title", ""),
                    "source": vp.get("source", "VoiceStudio TTS (01)"),
                    "cert_id": vp.get("cert_id", ""),
                    "verify_url": vp.get("verify_url", ""),
                    "signature": vp.get("signature", ""),
                    "owner_name": vp.get("owner_name", ""),
                    "website_url": vp.get("website_url", ""),
                    "channel_handle": vp.get("channel_handle", ""),
                    "youtube_proof_text": vp.get("youtube_proof_text", ""),
                }
            )
        visual_sources.append(
            {
                "scene_order": sc.get("scene_order"),
                "visual_type": sc.get("visual_type", "image"),
                "motion_effect": sc.get("motion_effect", "static"),
                "ai_video_adapter": sc.get("ai_video_adapter", "none"),
                "visual_prompt": sc.get("visual_prompt", ""),
            }
        )

    manifest: Dict[str, Any] = {
        "schema_version": "1.0",
        "generator": "VideoClipModel Studio (05)",
        "generated_at_utc": now_iso,
        "video": {
            "video_id": video_id,
            "project_id": project_id,
            "title": title,
            "filename": video_path.name,
            "sha256": video_hash,
            "duration_sec": round(duration_sec, 3),
            "aspect_ratio": aspect_ratio,
            "resolution": f"{width}x{height}",
        },
        "voice_provenance": voice_certs,
        "music_provenance": bgm_metadata or {},
        "visual_provenance": visual_sources,
    }

    json_path = output_dir / f"provenance_{video_id}.json"
    json_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Build YouTube/Social License & Provenance Proof Report (.txt)
    lines = [
        "============================================================",
        "VIDEOCLIPMODEL STUDIO (05) - COPYRIGHT & PROVENANCE REPORT",
        "============================================================",
        f"Title          : {title}",
        f"Video ID       : {video_id}",
        f"Generated UTC  : {now_iso}",
        f"Resolution     : {width}x{height} ({aspect_ratio}) | Duration: {duration_sec:.2f}s",
        f"MP4 SHA-256    : {video_hash}",
        "",
        "--- Voiceover Certificates (01 VoiceStudio TTS) ---",
    ]
    if voice_certs:
        for vc in voice_certs:
            lines.append(
                f"Scene {vc['scene_order']}: Cert ID={vc['cert_id'] or 'N/A'} | "
                f"Owner={vc['owner_name'] or 'N/A'} | Verify={vc['verify_url'] or 'N/A'}"
            )
            if vc.get("youtube_proof_text"):
                lines.append(f"  Proof: {vc['youtube_proof_text']}")
    else:
        lines.append("No external VoiceStudio certificate metadata attached.")

    lines.append("")
    lines.append("--- Background Music Credits (03 MusicForge AI Studio) ---")
    if bgm_metadata:
        for k, v in bgm_metadata.items():
            lines.append(f"{k}: {v}")
    else:
        lines.append("No BGM metadata attached.")

    txt_path = output_dir / f"provenance_{video_id}.txt"
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return json_path, txt_path, manifest
