"""Multi-User Password Hashing (PBKDF2-SHA256) and HS256 JWT Session Token Service."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import EcosystemSetting, User

AUTH_POLICY_KEY = "auth_policy"
AUTH_SECRET_DB_KEY = "auth_jwt_secret"
SESSION_COOKIE_NAME = "vcm_session"
PBKDF2_ITERATIONS = 260_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iter_s, salt, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), int(iter_s))
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def get_jwt_secret(db: Session) -> str:
    cfg_secret = get_settings().auth_secret_key.strip()
    if cfg_secret:
        return cfg_secret
    row = db.get(EcosystemSetting, AUTH_SECRET_DB_KEY)
    if row and isinstance(row.value_json, dict) and row.value_json.get("secret"):
        return str(row.value_json["secret"])
    new_secret = secrets.token_urlsafe(48)
    db.add(EcosystemSetting(key=AUTH_SECRET_DB_KEY, value_json={"secret": new_secret}))
    db.commit()
    return new_secret


def create_access_token(db: Session, user: User) -> str:
    secret = get_jwt_secret(db)
    ttl_sec = max(300, int(get_settings().auth_token_expire_hours) * 3600)
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user.id,
        "username": user.username,
        "role": user.role,
        "iat": now,
        "exp": now + ttl_sec,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def decode_access_token(db: Session, token: str) -> Optional[Dict[str, Any]]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        h_b64, p_b64, sig_b64 = parts
        secret = get_jwt_secret(db)
        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def generate_personal_api_key() -> str:
    return f"vcm_{secrets.token_urlsafe(28)}"


def get_allow_registration(db: Session) -> bool:
    row = db.get(EcosystemSetting, AUTH_POLICY_KEY)
    if row and isinstance(row.value_json, dict) and "allow_registration" in row.value_json:
        return bool(row.value_json["allow_registration"])
    return bool(get_settings().allow_self_registration)


def set_allow_registration(db: Session, allow: bool) -> bool:
    row = db.get(EcosystemSetting, AUTH_POLICY_KEY)
    if row is None:
        db.add(EcosystemSetting(key=AUTH_POLICY_KEY, value_json={"allow_registration": bool(allow)}))
    else:
        data = dict(row.value_json or {})
        data["allow_registration"] = bool(allow)
        row.value_json = data
    db.commit()
    return bool(allow)


def seed_default_admin_if_configured(db: Session) -> None:
    """Seed an initial admin user only when DEFAULT_ADMIN_PASSWORD is set and DB has 0 users."""
    s = get_settings()
    if not s.default_admin_password.strip():
        return
    if db.query(User).count() > 0:
        return
    username = s.default_admin_username.strip().lower() or "admin"
    user = User(
        username=username,
        display_name="Administrator",
        password_hash=hash_password(s.default_admin_password.strip()),
        role="admin",
        is_active=True,
        personal_api_key=generate_personal_api_key(),
    )
    db.add(user)
    db.commit()


def serialize_user(user: User, include_api_key: bool = False) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name or user.username,
        "email": user.email or "",
        "role": user.role,
        "is_active": bool(user.is_active),
        "has_api_key": bool(user.personal_api_key),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }
    if include_api_key:
        data["personal_api_key"] = user.personal_api_key or ""
    return data


def touch_last_login(db: Session, user: User) -> None:
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
