# FlowForge (04) Integration Guide for VideoClipModel Studio (05)

## Option 1: Register via FlowForge Application Registry (Zero Code)
1. Start VideoClipModel Studio on port `8795` (`http://127.0.0.1:8795`).
2. In FlowForge (`http://127.0.0.1:8000`), open **Applications -> Register External App**.
3. Enter Base URL: `http://127.0.0.1:8795` (FlowForge auto-discovers `/health` and `/manifest`).
4. FlowForge natively executes `/execute`, polls `/jobs/{job_id}`, fetches `/jobs/{job_id}/result`, downloads `/artifacts/{artifact_id}`, and cancels via `/jobs/{job_id}/cancel`.

## Option 2: Drop-in Plugin Bundle (01 + 02 + 03 + 05 Nodes)
Copy `videoclipmodel_plugin.py` into `D:\aigemini\autobotNAVYH\plugins\videoclipmodel_plugin.py` and restart FlowForge.
Four nodes will automatically appear under the **AI Content Ecosystem** category:
- `01 VoiceStudio TTS`
- `02 PicModel Studio`
- `03 MusicForge BGM`
- `05 VideoClipModel Studio`
