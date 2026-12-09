"""Multi-User Authentication & Admin User Management Router."""

from __future__ import annotations

import re
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import User
from app.security import AuthActor, get_optional_actor, require_admin, require_auth
from app.services.auth_service import (
    SESSION_COOKIE_NAME,
    create_access_token,
    generate_personal_api_key,
    get_allow_registration,
    hash_password,
    serialize_user,
    set_allow_registration,
    touch_last_login,
    verify_password,
)


router = APIRouter(prefix="/api/v1/auth", tags=["Authentication & Users"])

USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,32}$")


class RegisterPayload(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(default="", max_length=128)
    email: str = Field(default="", max_length=255)


class LoginPayload(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    remember_me: bool = True


class ChangePasswordPayload(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=6, max_length=128)


class AdminCreateUserPayload(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(default="", max_length=128)
    email: str = Field(default="", max_length=255)
    role: Literal["admin", "user"] = "user"


class AdminUpdateUserPayload(BaseModel):
    display_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[Literal["admin", "user"]] = None
    is_active: Optional[bool] = None
    new_password: Optional[str] = Field(default=None, min_length=6, max_length=128)


class RegistrationPolicyPayload(BaseModel):
    allow_registration: bool


def _set_session_cookie(response: Response, token: str, remember_me: bool = True) -> None:
    max_age = int(get_settings().auth_token_expire_hours) * 3600 if remember_me else None
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=max_age,
        path="/",
    )


def _validate_username(username: str) -> str:
    clean = username.strip().lower()
    if not USERNAME_RE.match(clean):
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "INVALID_USERNAME",
                "error_message": "Username must be 3-32 characters (letters, digits, '.', '_', '-').",
            },
        )
    return clean


@router.get("/status")
def auth_status(
    actor: Optional[AuthActor] = Depends(get_optional_actor),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    settings = get_settings()
    user_count = db.query(User).count()
    return {
        "auth_enabled": bool(settings.auth_enabled),
        "initialized": user_count > 0,
        "user_count": user_count,
        "allow_registration": get_allow_registration(db),
        "authenticated": actor is not None or not settings.auth_enabled,
        "user": serialize_user(actor.user, include_api_key=True) if (actor and actor.user) else None,
    }


@router.post("/setup", status_code=201)
def setup_first_admin(
    payload: RegisterPayload,
    response: Response,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Create the initial Admin account (only allowed when database has 0 users)."""
    if db.query(User).count() > 0:
        raise HTTPException(
            status_code=409,
            detail={"error_code": "ALREADY_INITIALIZED", "error_message": "Admin account already exists. Please log in."},
        )
    username = _validate_username(payload.username)
    admin = User(
        username=username,
        display_name=payload.display_name.strip() or username,
        email=payload.email.strip(),
        password_hash=hash_password(payload.password),
        role="admin",
        is_active=True,
        personal_api_key=generate_personal_api_key(),
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    touch_last_login(db, admin)
    token = create_access_token(db, admin)
    _set_session_cookie(response, token, remember_me=True)
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(admin, include_api_key=True)}


@router.post("/register", status_code=201)
def register_user(
    payload: RegisterPayload,
    response: Response,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Self-register a new account (first user becomes admin; subsequent users get role 'user')."""
    user_count = db.query(User).count()
    if user_count > 0 and not get_allow_registration(db):
        raise HTTPException(
            status_code=403,
            detail={
                "error_code": "REGISTRATION_DISABLED",
                "error_message": "Self-registration is disabled by the administrator.",
            },
        )
    username = _validate_username(payload.username)
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(
            status_code=409,
            detail={"error_code": "USERNAME_TAKEN", "error_message": f"Username '{username}' is already taken."},
        )

    role = "admin" if user_count == 0 else "user"
    user = User(
        username=username,
        display_name=payload.display_name.strip() or username,
        email=payload.email.strip(),
        password_hash=hash_password(payload.password),
        role=role,
        is_active=True,
        personal_api_key=generate_personal_api_key(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    touch_last_login(db, user)
    token = create_access_token(db, user)
    _set_session_cookie(response, token, remember_me=True)
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user, include_api_key=True)}


@router.post("/login")
def login(
    payload: LoginPayload,
    response: Response,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    username = payload.username.strip().lower()
    user = db.query(User).filter(User.username == username).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=401,
            detail={"error_code": "INVALID_CREDENTIALS", "error_message": "Invalid username or password."},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail={"error_code": "ACCOUNT_DISABLED", "error_message": "This account has been disabled by an administrator."},
        )
    touch_last_login(db, user)
    token = create_access_token(db, user)
    _set_session_cookie(response, token, remember_me=payload.remember_me)
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user, include_api_key=True)}


@router.post("/logout")
def logout(response: Response) -> Dict[str, Any]:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"logged_out": True}


@router.get("/me")
def get_me(actor: AuthActor = Depends(require_auth)) -> Dict[str, Any]:
    if actor.user:
        return {"user": serialize_user(actor.user, include_api_key=True)}
    return {
        "user": {
            "id": None,
            "username": actor.username,
            "display_name": actor.username,
            "role": actor.role,
            "is_active": True,
            "auth_method": actor.auth_method,
        }
    }


@router.post("/change-password")
def change_password(
    payload: ChangePasswordPayload,
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if not actor.user:
        raise HTTPException(status_code=400, detail={"error_code": "NO_USER_ACCOUNT", "error_message": "Not logged in as a user account."})
    if not verify_password(payload.current_password, actor.user.password_hash):
        raise HTTPException(status_code=400, detail={"error_code": "WRONG_PASSWORD", "error_message": "Current password is incorrect."})
    actor.user.password_hash = hash_password(payload.new_password)
    db.commit()
    return {"updated": True}


@router.post("/api-key/regenerate")
def regenerate_api_key(
    actor: AuthActor = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if not actor.user:
        raise HTTPException(status_code=400, detail={"error_code": "NO_USER_ACCOUNT", "error_message": "Not logged in as a user account."})
    actor.user.personal_api_key = generate_personal_api_key()
    db.commit()
    db.refresh(actor.user)
    return {"personal_api_key": actor.user.personal_api_key}


# -------------------- Admin User Management --------------------
@router.get("/users")
def admin_list_users(
    _admin: AuthActor = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    users = db.query(User).order_by(User.created_at.asc()).all()
    return {
        "allow_registration": get_allow_registration(db),
        "users": [serialize_user(u, include_api_key=False) for u in users],
    }


@router.post("/users", status_code=201)
def admin_create_user(
    payload: AdminCreateUserPayload,
    _admin: AuthActor = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    username = _validate_username(payload.username)
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(status_code=409, detail={"error_code": "USERNAME_TAKEN", "error_message": "Username already exists."})
    user = User(
        username=username,
        display_name=payload.display_name.strip() or username,
        email=payload.email.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
        personal_api_key=generate_personal_api_key(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"user": serialize_user(user, include_api_key=False)}


@router.patch("/users/{user_id}")
def admin_update_user(
    user_id: str,
    payload: AdminUpdateUserPayload,
    admin: AuthActor = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail={"error_code": "USER_NOT_FOUND", "error_message": "User not found."})

    # Guard against locking out the last active admin
    if target.role == "admin":
        active_admins = db.query(User).filter(User.role == "admin", User.is_active == True).count()  # noqa: E712
        demoting = payload.role == "user"
        disabling = payload.is_active is False
        if active_admins <= 1 and (demoting or disabling):
            raise HTTPException(
                status_code=400,
                detail={"error_code": "LAST_ADMIN", "error_message": "Cannot disable or demote the last active administrator."},
            )

    if payload.display_name is not None:
        target.display_name = payload.display_name.strip() or target.username
    if payload.email is not None:
        target.email = payload.email.strip()
    if payload.role is not None:
        target.role = payload.role
    if payload.is_active is not None:
        target.is_active = payload.is_active
    if payload.new_password:
        target.password_hash = hash_password(payload.new_password)

    db.commit()
    db.refresh(target)
    return {"user": serialize_user(target, include_api_key=False), "updated_by": admin.username}


@router.delete("/users/{user_id}")
def admin_delete_user(
    user_id: str,
    admin: AuthActor = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail={"error_code": "USER_NOT_FOUND", "error_message": "User not found."})
    if admin.user_id and target.id == admin.user_id:
        raise HTTPException(status_code=400, detail={"error_code": "CANNOT_DELETE_SELF", "error_message": "You cannot delete your own account."})
    if target.role == "admin":
        active_admins = db.query(User).filter(User.role == "admin", User.is_active == True).count()  # noqa: E712
        if active_admins <= 1:
            raise HTTPException(status_code=400, detail={"error_code": "LAST_ADMIN", "error_message": "Cannot delete the last active administrator."})
    db.delete(target)
    db.commit()
    return {"deleted": True, "user_id": user_id}


@router.put("/registration-policy")
def admin_set_registration_policy(
    payload: RegistrationPolicyPayload,
    _admin: AuthActor = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    val = set_allow_registration(db, payload.allow_registration)
    return {"allow_registration": val}
