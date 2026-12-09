# Ubuntu VPS Docker Deployment Guide — AI Content Ecosystem (01–05 + n8n)

## 1. Create Shared Docker Network
Create one shared network so all 5 apps and `n8n` communicate over internal DNS without exposing private ports publicly:

```bash
docker network create ai_ecosystem
```

## 2. Standard Port Map
| Service | Container Hostname | Default Port | Role |
|---|---|---|---|
| 01 VoiceStudio TTS | `voicestudio` | `8765` | Thai/EN TTS, Voice Clone, SFX, Provenance Cert |
| 02 PicModel Studio | `picmodel` | `8785` | AI Image & Storyboard Generator |
| 03 MusicForge AI Studio | `musicforge` | `8790` | ACE-Step 1.5 BGM Generator & Export |
| 04 FlowForge | `flowforge` | `8000` | Node Workflow Automation Engine |
| 05 VideoClipModel Studio | `videoclipmodel` | `8795` | Hybrid AI Video & FFmpeg Assembly Studio |
| n8n | `n8n` | `5678` | External Workflow Automation |

## 3. Configure `.env` on Ubuntu VPS
```bash
cp .env.example .env
nano .env
```

Recommended VPS values:
```env
VIDEOCLIP_API_KEY=replace-with-strong-random-key
VOICESTUDIO_URL=http://voicestudio:8765
PICMODEL_URL=http://picmodel:8785
MUSICFORGE_URL=http://musicforge:8790
FLOWFORGE_URL=http://flowforge:8000

# Optional PostgreSQL (when starting with --profile postgres):
# DATABASE_URL=postgresql+psycopg://videoclip:changeme_strong_password@postgres:5432/videoclipmodel
```

## 4. Launch Container
```bash
# SQLite mode (fastest single-node VPS setup)
docker compose up -d --build

# Or PostgreSQL mode (multi-user / high concurrency)
docker compose --profile postgres up -d --build
```

Verify health & Thai fonts inside the container:
```bash
curl http://127.0.0.1:8795/health
docker exec videoclipmodel-studio-05 fc-list :lang=th
```

## 5. Connecting 04 FlowForge & n8n
- **FlowForge:** Register external application URL `http://videoclipmodel:8795` with header `X-API-Key: <VIDEOCLIP_API_KEY>`, OR drop `integrations/flowforge/videoclipmodel_plugin.py` into FlowForge's `plugins/` folder.
- **n8n:** Import `integrations/n8n/videoclipmodel_n8n_workflow.json` and update the URL to `http://videoclipmodel:8795/api/v1/n8n/full-pipeline`.
