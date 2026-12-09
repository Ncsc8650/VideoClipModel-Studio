"""Comprehensive Multi-User Authentication, RBAC Isolation, and Admin Management Tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import database
from app.config import get_settings
from app.database import init_db, reconfigure_database


@pytest.fixture()
def auth_app(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "auth_test.db"
    for sub in ("data", "media", "outputs"):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("OUTPUTS_DIR", str(tmp_path / "outputs"))
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("ALLOW_SELF_REGISTRATION", "true")
    monkeypatch.setenv("VIDEOCLIP_API_KEY", "svc-master-key")
    monkeypatch.setenv("DISABLE_AUTO_JSON_SYNC", "true")
    monkeypatch.setenv("DEFAULT_ADMIN_PASSWORD", "")

    get_settings.cache_clear()
    reconfigure_database(f"sqlite:///{db_file.as_posix()}")
    init_db()

    from app.main import create_app

    app = create_app()
    yield app
    database.engine.dispose()


def test_multiuser_setup_login_rbac_and_admin_controls(auth_app):
    with TestClient(auth_app) as anon:
        # Unauthenticated status & protected route check
        st = anon.get("/api/v1/auth/status").json()
        assert st["auth_enabled"] is True
        assert st["initialized"] is False
        assert st["authenticated"] is False
        assert anon.get("/api/v1/projects").status_code == 401

        # 1. First-time Admin setup
        setup_r = anon.post(
            "/api/v1/auth/setup",
            json={"username": "bossadmin", "password": "AdminPassword123", "display_name": "Boss Admin"},
        )
        assert setup_r.status_code == 201, setup_r.text
        admin_data = setup_r.json()
        assert admin_data["user"]["role"] == "admin"
        admin_token = admin_data["access_token"]
        admin_api_key = admin_data["user"]["personal_api_key"]
        assert admin_api_key.startswith("vcm_")

        # Second /setup must fail with 409
        assert (
            anon.post("/api/v1/auth/setup", json={"username": "hacker", "password": "password123"}).status_code == 409
        )

    # 2. Self-register User A and User B using fresh clients (independent cookies)
    with TestClient(auth_app) as user_a, TestClient(auth_app) as user_b, TestClient(auth_app) as admin:
        admin.headers.update({"Authorization": f"Bearer {admin_token}"})

        ra = user_a.post(
            "/api/v1/auth/register",
            json={"username": "alice", "password": "AlicePassword1", "display_name": "Alice"},
        )
        assert ra.status_code == 201
        assert ra.json()["user"]["role"] == "user"
        alice_api_key = ra.json()["user"]["personal_api_key"]

        rb = user_b.post(
            "/api/v1/auth/register",
            json={"username": "bob", "password": "BobPassword1", "display_name": "Bob"},
        )
        assert rb.status_code == 201
        bob_id = rb.json()["user"]["id"]

        # 3. Project Ownership Isolation (RBAC)
        pa = user_a.post("/api/v1/projects", json={"title": "Alice Secret Video"})
        assert pa.status_code == 201
        alice_proj_id = pa.json()["id"]

        pb = user_b.post("/api/v1/projects", json={"title": "Bob Public Video"})
        assert pb.status_code == 201

        # Alice sees only her project; Bob sees only his; Admin sees all 2
        assert [p["title"] for p in user_a.get("/api/v1/projects").json()] == ["Alice Secret Video"]
        assert [p["title"] for p in user_b.get("/api/v1/projects").json()] == ["Bob Public Video"]
        assert len(admin.get("/api/v1/projects").json()) == 2

        # Bob cannot view or delete Alice's project
        assert user_b.get(f"/api/v1/projects/{alice_proj_id}").status_code == 403
        assert user_b.delete(f"/api/v1/projects/{alice_proj_id}").status_code == 403

        # Regular users cannot access Admin endpoints or global Ecosystem Settings
        assert user_a.get("/api/v1/auth/users").status_code == 403
        assert user_a.get("/api/v1/ecosystem/settings").status_code == 403
        assert admin.get("/api/v1/ecosystem/settings").status_code == 200

        # 4. Personal API Key works for FlowForge / n8n / Studio API
        with TestClient(auth_app) as key_client:
            r_key = key_client.get("/api/v1/projects", headers={"X-API-Key": alice_api_key})
            assert r_key.status_code == 200
            assert [p["title"] for p in r_key.json()] == ["Alice Secret Video"]

            # Service VIDEOCLIP_API_KEY sees all projects (for FlowForge / n8n)
            r_svc = key_client.get("/api/v1/projects", headers={"X-API-Key": "svc-master-key"})
            assert r_svc.status_code == 200
            assert len(r_svc.json()) == 2

        # 5. User changes password and rotates Personal API Key
        assert (
            user_a.post(
                "/api/v1/auth/change-password",
                json={"current_password": "AlicePassword1", "new_password": "AliceNewPass99"},
            ).status_code
            == 200
        )
        regen = user_a.post("/api/v1/auth/api-key/regenerate")
        assert regen.status_code == 200
        assert regen.json()["personal_api_key"] != alice_api_key

        # Verify login with new password works and old password fails
        with TestClient(auth_app) as login_check:
            assert login_check.post("/api/v1/auth/login", json={"username": "alice", "password": "AlicePassword1"}).status_code == 401
            assert login_check.post("/api/v1/auth/login", json={"username": "alice", "password": "AliceNewPass99"}).status_code == 200

        # 6. Admin disables self-registration, disables Bob, and deletes Bob
        assert admin.put("/api/v1/auth/registration-policy", json={"allow_registration": False}).status_code == 200
        with TestClient(auth_app) as new_user:
            assert (
                new_user.post("/api/v1/auth/register", json={"username": "charlie", "password": "Password123"}).status_code
                == 403
            )

        # Admin disables Bob -> Bob can no longer login
        assert admin.patch(f"/api/v1/auth/users/{bob_id}", json={"is_active": False}).status_code == 200
        with TestClient(auth_app) as bob_login:
            assert bob_login.post("/api/v1/auth/login", json={"username": "bob", "password": "BobPassword1"}).status_code == 403

        # Admin cannot demote/delete self (last active admin)
        admin_id = admin_data["user"]["id"]
        assert admin.patch(f"/api/v1/auth/users/{admin_id}", json={"role": "user"}).status_code == 400
        assert admin.delete(f"/api/v1/auth/users/{admin_id}").status_code == 400

        # Admin deletes Bob
        assert admin.delete(f"/api/v1/auth/users/{bob_id}").status_code == 200
