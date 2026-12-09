---
name: videoclipmodel-studio
description: Architecture guide, runbook, ecosystem integration map, and portable migration steps for VideoClipModel Studio (05) at D:\aigemini\videoclipmodel (Port 8795). Use when extending Phase 2-3 features, connecting to 01 VoiceStudio / 02 PicModel / 03 MusicForge / 04 NavyFlowForge / n8n, deploying to Ubuntu VPS Docker, or running portable backups.
---

# VideoClipModel Studio (05) — Runbook & Architecture Skill

## 1. Project Identity & Ecosystem Ports
- **Workspace:** `D:\aigemini\videoclipmodel`
- **GitHub Repository:** `https://github.com/Ncsc8650/VideoClipModel-Studio` (`main`, Public)
- **Default URL / Port:** `http://127.0.0.1:8795`
- **Ecosystem Neighbors:**
  - `01 VoiceStudio TTS` (`D:\aigemini\texttalkNAVYH`, `:8765`) — `/api/health`, `/api/v1/voices`, `/api/v1/tts/mp3` (with `X-TTS-Cert-Id` provenance headers), `/api/v1/tts/json`
  - `02 PicModel Studio` (`D:\aigemini\picmodel`, `:8785`) — `/api/v1/health`, `/api/v1/storyboards`, `/api/v1/n8n/generate`, `/api/v1/n8n/storyboard`
  - `03 MusicForge AI Studio` (`D:\aigemini\musicautobot`, `:8790` configurable) — `/health`, `/api/v1/tracks`, `/api/v1/tracks/{id}/stream`, `/api/v1/tracks/{id}/export`
  - `04 NavyFlowForge` (`D:\aigemini\autobotNAVYH`, `:8000`) — App Registry & drop-in `plugins/*_plugin.py`

## 2. Core Architecture (v1.1.0 — Phase 1 + Multi-User Auth & RBAC)
- **Backend:** FastAPI + SQLAlchemy 2.0 (`sqlite:///./data/videoclipmodel.db` locally; PostgreSQL via `DATABASE_URL` on VPS) + Async `JobManager` + SSE Event Bus (`/api/v1/events`).
- **Multi-User Auth & RBAC (`app/services/auth_service.py`, `app/routers/auth.py`, `app/security.py`):**
  - PBKDF2-SHA256 password hashing + HS256 JWT (`HttpOnly` cookie `vcm_session` + `Authorization: Bearer`) + per-user `personal_api_key` (`vcm_...`) + service-level `VIDEOCLIP_API_KEY` (for 04 NavyFlowForge & n8n).
  - Controlled via `.env` (`AUTH_ENABLED=true`, `ALLOW_SELF_REGISTRATION=true`, optional `DEFAULT_ADMIN_USERNAME`/`DEFAULT_ADMIN_PASSWORD`; when 0 users exist, Web UI shows First-Time Admin Setup).
  - Roles: `admin` (full control, global Ecosystem Settings, Users & Roles management tab) and `user` (isolated `owner_id` projects & videos, self password change, personal API key rotation).
- **Mode 1 FFmpeg Smart Assembler (`app/services/`):**
  - `ffmpeg_utils.py`: Auto-detects `ffmpeg`/`ffprobe` (`PATH`, WinGet, `C:\ffmpeg\bin`, `.env`), probes durations, selects Thai font (`Leelawadee UI`/`Tahoma` on Windows, `Noto Sans Thai` on Ubuntu Docker).
  - `subtitles.py`: Generates Thai-safe `.srt` and `.ass` (`libass`/HarfBuzz, zero floating vowels) with `youtube_clean`, `tiktok_bold_box`, `minimal` styles and `9:16` safe-zone margins.
  - `audio_mixer.py`: 3-track mixing (Voiceover + SFX + BGM), FFmpeg `sidechaincompress` Auto-Ducking, `afade`, and `loudnorm=I=-14:TP=-1.5:LRA=11`.
  - `ffmpeg_assembler.py`: Storyboard-to-Timeline voice auto-sync, Ken Burns (`zoom_in`, `zoom_out`, `pan_left`, `pan_right`, `static`), `image_fit_mode` (`contain_blur` default so portrait/vertical images render 100% uncropped over blurred BG, `contain_black`, `cover`), `xfade` transitions, Watermark overlay, Intro/Outro concat.
  - Batch Scene Upload (`POST /api/v1/projects/{project_id}/scenes/batch-upload`): Upload multiple images/videos in one call + UI Drag & Drop dropzone + full-image `object-fit: contain` portrait preview & lightbox.
  - `provenance.py`: Exports `provenance_{video_id}.json` + `.txt` YouTube Proof report combining VoiceStudio Cert IDs & MusicForge metadata.
- **Mode 2 Pluggable AI Video Adapters (`app/services/video_adapters/`):**
  - `gemini_veo`, `fal_ai`, `runway`, `local_gpu`.
  - **Zero Fake Outputs Policy:** Never fabricates placeholder videos; raises `AdapterError` (`ADAPTER_NOT_CONFIGURED`, `ADAPTER_OFFLINE`, etc.) with `recommended_fallback="ffmpeg_motion"`.
- **NavyFlowForge Native Contract (`app/routers/flowforge.py`):**
  - `GET /health`, `GET /manifest`, `POST /execute` (sync/async + `X-Idempotency-Key`), `GET /jobs/{job_id}`, `GET /jobs/{job_id}/result`, `POST /jobs/{job_id}/cancel`, `GET /artifacts/{artifact_id}`.
  - Drop-in NavyFlowForge ecosystem plugin at `integrations/flowforge/videoclipmodel_plugin.py` (copy to `D:\aigemini\autobotNAVYH\plugins\`).
- **n8n API (`app/routers/n8n.py`):**
  - `POST /api/v1/n8n/render`, `POST /api/v1/n8n/full-pipeline`, `GET /api/v1/n8n/jobs/{job_id}`, `GET /api/v1/n8n/workflow-template` (`X-API-Key` via `VIDEOCLIP_API_KEY` or Personal API Key `vcm_...`).
- **Auto-Synced External Integration JSONs (`app/services/json_sync.py`, `sync_integration_json.py`):**
  - Always kept up to date (on server startup, settings update, `POST /api/v1/ecosystem/sync-json`, and `backup_portable.py`) with zero leaked secrets:
    - `integrations/n8n/videoclipmodel_n8n_workflow.json`
    - `integrations/flowforge/videoclipmodel_manifest.json`
    - `integrations/ecosystem_manifest.json` (also served live at `GET /api/v1/ecosystem/manifest.json`)
    - `integrations/openapi.json`

## 3. Daily Commands
- **Start Local Server (Windows):** `start_videoclipmodel.bat` or `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8795`
- **Sync All Integration JSON Files:** `.\.venv\Scripts\python.exe sync_integration_json.py`
- **Run Automated Tests:** `.\.venv\Scripts\python.exe -m pytest -v`
- **Portable Backup (only when user requests):** `.\.venv\Scripts\python.exe backup_portable.py`
- **New PC Restore:** Run `setup_new_pc.bat`
- **Ubuntu VPS Docker:** See `DEPLOY_VPS_ECOSYSTEM.md` (`docker compose up -d --build` on shared `ai_ecosystem` network).

## 4. Phase 2–3 Roadmap Reminders
- **Phase 2:** Live cloud Veo/Fal.ai webhook testing, dedicated `worker/` GPU service for Wan2.1/LTX-Video, and Whisper word-level Thai karaoke captions.
- **Phase 3:** Celery + Redis distributed render workers on VPS, Brand Kits per channel, and auto-publish connectors via NavyFlowForge/n8n.
