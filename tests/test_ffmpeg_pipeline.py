"""End-to-end FFmpeg Smart Video Assembler test verified with ffprobe."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

from app.services.ffmpeg_utils import get_ffmpeg_info, probe_media


def test_ffmpeg_and_ffprobe_installed():
    info = get_ffmpeg_info()
    assert info["ffmpeg_available"] is True, f"ffmpeg missing: {info}"
    assert info["ffprobe_available"] is True, f"ffprobe missing: {info}"


def test_full_ffmpeg_render_with_thai_subtitles_ducking_watermark_and_provenance(client, sample_assets: Dict[str, Path]):
    # Create project with 2 scenes (voice auto-sync, Ken Burns, xfade, Thai ASS burn-in, BGM ducking, Watermark, Provenance)
    payload = {
        "title": "Thai Demo VideoClipModel",
        "aspect_ratio": "16:9",
        "resolution": "720p",
        "fps": 24,
        "subtitle_style": "youtube_clean",
        "subtitle_config": {"burn_in": True, "font_size": 42, "position": "bottom"},
        "bgm_path": str(sample_assets["bgm"]),
        "bgm_metadata": {
            "source": "03 MusicForge AI Studio",
            "track_id": "trk_demo_001",
            "title": "Chill Corporate Synth",
            "bpm": 110,
        },
        "audio_config": {
            "ducking_enabled": True,
            "bgm_volume_db": -14.0,
            "normalize_lufs": True,
            "target_lufs": -14.0,
            "fade_in_sec": 0.2,
            "fade_out_sec": 0.4,
            "scene_padding_sec": 0.2,
        },
        "watermark_path": str(sample_assets["watermark"]),
        "watermark_config": {"position": "top_right", "opacity": 0.8, "scale_percent": 12},
        "scenes": [
            {
                "title": "Opening",
                "narration_text": "สวัสดีครับ ยินดีต้อนรับสู่ VideoClipModel Studio ซับไทยคมชัดไม่สระลอย",
                "visual_type": "image",
                "visual_path": str(sample_assets["img1"]),
                "voice_audio_path": str(sample_assets["vo1"]),
                "voice_provenance": {
                    "source": "01 VoiceStudio TTS",
                    "cert_id": "CERT-VS-2026-0001",
                    "verify_url": "http://127.0.0.1:8765/verify/CERT-VS-2026-0001",
                    "owner_name": "NAVYH Studio",
                    "youtube_proof_text": "Verified voiceover certificate CERT-VS-2026-0001",
                },
                "sfx_audio_path": str(sample_assets["sfx1"]),
                "motion_effect": "zoom_in",
                "transition_type": "crossfade",
                "transition_duration": 0.4,
            },
            {
                "title": "Closing",
                "narration_text": "เชื่อมต่อครบทั้งสี่ระบบอัตโนมัติ พร้อมมิกซ์เสียงและ Auto-Ducking",
                "visual_type": "image",
                "visual_path": str(sample_assets["img2"]),
                "voice_audio_path": str(sample_assets["vo2"]),
                "motion_effect": "pan_right",
                "transition_type": "fade",
                "transition_duration": 0.4,
            },
        ],
    }

    create_resp = client.post("/api/v1/projects", json=payload)
    assert create_resp.status_code == 201, create_resp.text
    project_id = create_resp.json()["id"]

    # Synchronous render so test waits for completion
    render_resp = client.post(
        f"/api/v1/projects/{project_id}/render",
        json={"async_mode": False, "category": "test_suite"},
    )
    assert render_resp.status_code == 200, render_resp.text
    job = render_resp.json()
    assert job["status"] == "completed"
    assert job["progress"] == 100.0
    out = job["output_data"]
    assert out["width"] == 1280
    assert out["height"] == 720
    assert out["duration_sec"] >= 2.2

    # Verify video library record & real MP4 via ffprobe
    lib_resp = client.get("/api/v1/videos")
    assert lib_resp.status_code == 200
    videos = lib_resp.json()
    assert len(videos) == 1
    vid = videos[0]
    mp4_path = Path(vid["video_path"])
    assert mp4_path.exists() and mp4_path.stat().st_size > 10_000

    probed = probe_media(mp4_path)
    streams = probed["streams"]
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]
    assert len(v_streams) == 1
    assert len(a_streams) == 1
    assert v_streams[0]["codec_name"] == "h264"
    assert v_streams[0]["width"] == 1280
    assert v_streams[0]["height"] == 720
    assert a_streams[0]["codec_name"] == "aac"

    # Verify SRT, ASS, and Provenance endpoints
    assert Path(vid["srt_path"]).exists()
    assert "สวัสดีครับ" in Path(vid["srt_path"]).read_text(encoding="utf-8-sig")
    assert Path(vid["ass_path"]).exists()

    srt_dl = client.get(f"/api/v1/videos/{vid['id']}/srt")
    assert srt_dl.status_code == 200
    prov_json = client.get(f"/api/v1/videos/{vid['id']}/provenance?format=json")
    assert prov_json.status_code == 200
    manifest = prov_json.json()
    assert manifest["voice_provenance"][0]["cert_id"] == "CERT-VS-2026-0001"
    assert manifest["music_provenance"]["track_id"] == "trk_demo_001"

    prov_txt = client.get(f"/api/v1/videos/{vid['id']}/provenance?format=txt")
    assert prov_txt.status_code == 200
    assert "CERT-VS-2026-0001" in prov_txt.text


def test_batch_upload_and_portrait_full_image_render(client, tmp_path: Path):
    """Verify batch multi-image scene upload + portrait image rendered completely without cropping."""
    from PIL import Image, ImageDraw
    import subprocess
    from app.services.ffmpeg_utils import find_ffmpeg_bin

    # Create 2 vertical/portrait images (540x960) with bright yellow top/bottom border bands
    p1 = tmp_path / "portrait_01.png"
    p2 = tmp_path / "portrait_02.png"
    for idx, p in enumerate((p1, p2)):
        im = Image.new("RGB", (540, 960), (20, 40, 120) if idx == 0 else (20, 110, 80))
        dr = ImageDraw.Draw(im)
        dr.rectangle([0, 0, 539, 45], fill=(255, 220, 0))
        dr.rectangle([0, 914, 539, 959], fill=(255, 220, 0))
        im.save(p, format="PNG")

    # Create project with 1 empty scene and image_fit_mode=contain_blur in 16:9
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "title": "Portrait Full Fit Batch Demo",
            "aspect_ratio": "16:9",
            "resolution": "720p",
            "fps": 24,
            "image_fit_mode": "contain_blur",
            "scenes": [{"title": "Empty Scene 1"}],
        },
    )
    assert proj_resp.status_code == 201
    proj_id = proj_resp.json()["id"]

    # Batch upload both portrait images at once
    with p1.open("rb") as f1, p2.open("rb") as f2:
        batch_resp = client.post(
            f"/api/v1/projects/{proj_id}/scenes/batch-upload",
            data={"duration_sec": "1.2", "transition_type": "cut"},
            files=[
                ("files", ("portrait_01.png", f1, "image/png")),
                ("files", ("portrait_02.png", f2, "image/png")),
            ],
        )
    assert batch_resp.status_code == 201, batch_resp.text
    bdata = batch_resp.json()
    assert bdata["created_count"] == 2

    proj_after = client.get(f"/api/v1/projects/{proj_id}").json()
    assert len(proj_after["scenes"]) == 2
    assert proj_after["scenes"][0]["title"] == "portrait_01"
    assert proj_after["scenes"][1]["title"] == "portrait_02"

    # Render 16:9 video and confirm top/bottom yellow bars of portrait image remain intact (not cropped!)
    render_resp = client.post(
        f"/api/v1/projects/{proj_id}/render",
        json={"async_mode": False, "category": "portrait_test"},
    )
    assert render_resp.status_code == 200, render_resp.text
    out = render_resp.json()["output_data"]
    assert out["width"] == 1280
    assert out["height"] == 720

    vid_rec = client.get("/api/v1/videos?category=portrait_test").json()[0]
    mp4_path = Path(vid_rec["video_path"])
    assert mp4_path.exists()

    frame_out = tmp_path / "check_frame.png"
    subprocess.run(
        [find_ffmpeg_bin(), "-y", "-i", str(mp4_path), "-frames:v", "1", str(frame_out)],
        check=True,
        capture_output=True,
    )
    with Image.open(frame_out) as fr:
        # Center column at top (y=12) and bottom (y=708) must show the bright yellow markers
        top_px = fr.getpixel((640, 12))
        bot_px = fr.getpixel((640, 708))
        assert top_px[0] > 200 and top_px[1] > 170 and top_px[2] < 80, f"Top of portrait cropped! got {top_px}"
        assert bot_px[0] > 200 and bot_px[1] > 170 and bot_px[2] < 80, f"Bottom of portrait cropped! got {bot_px}"
