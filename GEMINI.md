# Project Rules — VideoClipModel Studio (05)

1. **Auto-Sync Integration JSONs:** Every time any API endpoint, schema, auth flow, or ecosystem connector changes, run `.\.venv\Scripts\python.exe sync_integration_json.py` (or let server startup/settings sync run) to keep all 4 external-program JSON files updated and verified valid with zero secrets:
   - `integrations/n8n/videoclipmodel_n8n_workflow.json`
   - `integrations/flowforge/videoclipmodel_manifest.json`
   - `integrations/ecosystem_manifest.json`
   - `integrations/openapi.json`
2. **Sync Skills:** Keep `.agents/skills/videoclipmodel-studio/SKILL.md` and `~/.gemini/config/skills/videoclipmodel-studio/SKILL.md` identical.
3. **Zero Fake Outputs:** Mode 2 AI Video adapters must never fabricate placeholder clips when unconfigured or offline.
