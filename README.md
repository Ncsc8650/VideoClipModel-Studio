# VideoClipModel Studio (05)

**Hybrid AI Video & FFmpeg Assembly Studio** — จิ๊กซอว์ตัวสุดท้ายของระบบนิเวศ AI Content Pipeline (01–05) สำหรับสร้างและประกอบคลิปวิดีโออัตโนมัติทั้งบน Windows Local (CPU 100%) และ Ubuntu VPS (Docker)

## Ecosystem Port Map
- `01 VoiceStudio TTS`: `http://127.0.0.1:8765`
- `02 PicModel Studio`: `http://127.0.0.1:8785`
- `03 MusicForge AI Studio`: `http://127.0.0.1:8790`
- `04 NavyFlowForge`: `http://127.0.0.1:8000`
- `05 VideoClipModel Studio`: `http://127.0.0.1:8795`

## Key Features (Phase 1)
- **Mode 1 FFmpeg Smart Video Assembler (100% CPU):** Multi-aspect (`16:9`, `9:16`, `1:1`, `4:5`) + Safe-Zone preview, Storyboard-to-Timeline voice auto-sync, Ken Burns motion, `xfade` transitions, Thai `.srt`/`.ass` burn-in (`libass`/HarfBuzz), 3-track Audio Mixing (Voice + SFX + BGM) with `sidechaincompress` Auto-Ducking and `-14 LUFS` normalization, Watermark overlay, Intro/Outro concat, and Copyright Provenance Manifest export.
- **Mode 2 Pluggable AI Video Adapters (Zero Fake Outputs):** Gemini Veo, Fal.ai (Kling/Wan/LTX), Runway, and Local/Remote GPU Worker (Wan2.1/LTX-Video). Always returns explicit `failed` + `error_code` if unconfigured or offline.
- **Ecosystem Hub & Full Pipeline:** Live health monitor for 01–04, One-Click import/generation from 01/02/03, and One-Click Full Pipeline (`Script -> MP4`).
- **NavyFlowForge Native Contract (6+1 Endpoints) & Plugin:** `/health`, `/manifest`, `/execute`, `/jobs/{id}`, `/jobs/{id}/result`, `/jobs/{id}/cancel`, `/artifacts/{id}`, plus drop-in plugin `integrations/flowforge/videoclipmodel_plugin.py`.
- **n8n API:** `/api/v1/n8n/render`, `/api/v1/n8n/full-pipeline`, `/api/v1/n8n/jobs/{id}`, `/api/v1/n8n/workflow-template`.

## Quick Start (Windows)
Double-click `start_videoclipmodel.bat` or run:
```powershell
cd D:\aigemini\videoclipmodel
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8795
```
Open `http://127.0.0.1:8795` (Studio UI) or `http://127.0.0.1:8795/docs` (Swagger OpenAPI).

## Running Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
