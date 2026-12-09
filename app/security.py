"""Authentication (Multi-User JWT Cookie / Bearer + Service & Personal X-API-Key), RBAC, and Path Guards."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import User
from app.services.auth_service import SESSION_COOKIE_NAME, decode_access_token


@dataclass
class AuthActor:
    """Resolved caller identity (User account, Service API Key, or Anonymous when auth disabled)."""

    user_id: Optional[str]
    username: str
    role: str  # admin | user | service
    auth_method: str  # jwt | personal_api_key | service_api_key | disabled
    user: Optional[User] = None

    @property
    def is_admin(self) -> bool:
        return self.role in ("admin", "service")


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def resolve_actor(
    db: Session,
    *,
    x_api_key: Optional[str] = None,
    authorization: Optional[str] = None,
    session_cookie: Optional[str] = None,
) -> Optional[AuthActor]:
    settings = get_settings()
    service_key = settings.videoclip_api_key.strip()
    bearer = _extract_bearer(authorization)

    # 1. Service-level VIDEOCLIP_API_KEY (for 04 FlowForge & n8n)
    if service_key and (x_api_key == service_key or bearer == service_key):
        return AuthActor(user_id=None, username="service", role="service", auth_method="service_api_key")

    # 2. Personal User API Key (vcm_...)
    candidate_key = (x_api_key or "").strip() or (bearer if bearer and bearer.startswith("vcm_") else "")
    if candidate_key:
        u = db.query(User).filter(User.personal_api_key == candidate_key).first()
        if u and u.is_active:
            return AuthActor(user_id=u.id, username=u.username, role=u.role, auth_method="personal_api_key", user=u)

    # 3. JWT Session Token (Authorization: Bearer <jwt> or HttpOnly Cookie)
    token = (bearer if bearer and not bearer.startswith("vcm_") else None) or session_cookie
    if token:
        payload = decode_access_token(db, token)
        if payload and payload.get("sub"):
            u = db.get(User, str(payload["sub"]))
            if u and u.is_active:
                return AuthActor(user_id=u.id, username=u.username, role=u.role, auth_method="jwt", user=u)

    return None


def get_optional_actor(
    x_api_key: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    vcm_session: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
) -> Optional[AuthActor]:
    return resolve_actor(db, x_api_key=x_api_key, authorization=authorization, session_cookie=vcm_session)


def require_auth(
    x_api_key: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    vcm_session: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
) -> AuthActor:
    """Require authenticated user or valid API key when AUTH_ENABLED=true (or VIDEOCLIP_API_KEY is set)."""
    settings = get_settings()
    actor = resolve_actor(db, x_api_key=x_api_key, authorization=authorization, session_cookie=vcm_session)
    if actor:
        return actor

    if not settings.auth_enabled and not settings.videoclip_api_key.strip():
        return AuthActor(user_id=None, username="local", role="admin", auth_method="disabled")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "error_code": "UNAUTHORIZED",
            "error_message": "Authentication required. Please log in or provide a valid X-API-Key / Bearer token.",
        },
    )


def require_admin(actor: AuthActor = Depends(require_auth)) -> AuthActor:
    if not actor.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "FORBIDDEN",
                "error_message": "Administrator privileges are required for this action.",
            },
        )
    return actor


def verify_api_key(
    x_api_key: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    vcm_session: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
) -> Optional[AuthActor]:
    """Verify FlowForge / n8n / Studio API calls (supports VIDEOCLIP_API_KEY, Personal API Key, or JWT Cookie)."""
    settings = get_settings()
    expected = settings.videoclip_api_key.strip()
    actor = resolve_actor(db, x_api_key=x_api_key, authorization=authorization, session_cookie=vcm_session)
    if actor:
        return actor
    if not expected:
        return None
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "error_code": "UNAUTHORIZED",
            "error_message": "Invalid or missing X-API-Key / Bearer token.",
        },
    )


def sanitize_filename(name: str, fallback: str = "file.bin") -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return clean or fallback


def ensure_within_dir(target: Path, allowed_root: Path) -> Path:
    resolved_root = allowed_root.resolve()
    resolved_target = target.resolve()
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "INVALID_PATH", "error_message": "Path traversal blocked."},
        ) from exc
    return resolved_target
