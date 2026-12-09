"""Tests verifying automatic generation, schema validity, and zero-secret safety of all integration JSON files."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.json_sync import sync_all_integration_jsons


def test_sync_all_integration_jsons_valid_and_no_secrets(client, tmp_path: Path, monkeypatch):
    # Inject dummy secrets to guarantee NONE of them leak into any exported JSON
    secret_val = "SUPER_SECRET_SHOULD_NEVER_LEAK_999"
    monkeypatch.setenv("VIDEOCLIP_API_KEY", secret_val)
    monkeypatch.setenv("GEMINI_API_KEY", secret_val)

    from app.config import get_settings

    get_settings.cache_clear()
    out_dir = tmp_path / "integrations_out"
    written = sync_all_integration_jsons(app=client.app, target_dir=out_dir)

    assert set(written.keys()) == {"n8n_workflow", "flowforge_manifest", "ecosystem_manifest", "openapi_spec"}

    for key, file_path in written.items():
        p = Path(file_path)
        assert p.exists(), f"Missing generated JSON: {key}"
        raw = p.read_text(encoding="utf-8")
        assert secret_val not in raw, f"Secret leaked into {key}!"
        parsed = json.loads(raw)
        assert isinstance(parsed, dict)

    # Verify Ecosystem Manifest contents
    eco = json.loads(Path(written["ecosystem_manifest"]).read_text(encoding="utf-8"))
    assert eco["service"]["id"] == "videoclipmodel-studio-05"
    assert eco["auth"]["multi_user_rbac"] is True
    assert "01_voicestudio" in eco["ecosystem_connectors"]

    # Verify FlowForge Manifest contents
    ff = json.loads(Path(written["flowforge_manifest"]).read_text(encoding="utf-8"))
    assert ff["health_check_endpoint"] == "/health"
    assert any(ep["path"] == "/execute" for ep in ff["endpoints"])

    # Verify OpenAPI Spec includes Auth, FlowForge, and n8n routes
    oa = json.loads(Path(written["openapi_spec"]).read_text(encoding="utf-8"))
    for path in ("/health", "/manifest", "/execute", "/api/v1/auth/login", "/api/v1/n8n/render", "/api/v1/ecosystem/manifest.json"):
        assert path in oa["paths"], f"OpenAPI JSON missing {path}"

    # Verify live HTTP endpoint /api/v1/ecosystem/manifest.json
    r = client.get("/api/v1/ecosystem/manifest.json")
    assert r.status_code == 200
    assert r.json()["service"]["port"] == 8795
