"""
Authentication endpoints — OAuth2 password flow.

POST /v1/auth/login  accepts application/x-www-form-urlencoded (OAuth2PasswordRequestForm).
GET  /v1/auth/me     returns the authenticated user's profile (requires Bearer JWT).
"""
import time
import uuid as _uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from lib.auth.dependencies import get_current_user
from lib.auth.jwt_handler import JWTError, create_token, decode_token
from lib.contracts.base import ActionRequest
from lib.database.session import ConnectionRegistry
from lib.factory.config import FrameworkConfig
from lib.repositories.session_repository import SessionRepository
from lib.services.user_service import UserService

_PUBLIC_ROUTER = True  # mount into public sub-router — login needs no Bearer
router = APIRouter(prefix="/auth", tags=["auth"])

# Module-level — set at startup by main.py
_email_sender = None


def set_email_sender(sender) -> None:
    """Called once at startup to inject the configured email sender."""
    global _email_sender
    _email_sender = sender


def _get_service() -> UserService:
    return UserService(ConnectionRegistry.get(), email_sender=_email_sender)


def _get_config() -> FrameworkConfig:
    return FrameworkConfig()


@router.post("/login")
def login(
    form: OAuth2PasswordRequestForm = Depends(),
    service: UserService = Depends(_get_service),
    config: FrameworkConfig = Depends(_get_config),
    request: Request = None,
):
    """Authenticate with username/email + password. Returns Bearer JWT (+ refresh token when enabled)."""
    result = service.execute(ActionRequest(
        action="authenticate",
        data={"username": form.username, "password": form.password},
    ))
    if not result.success:
        time.sleep(0.5)
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = result.data["id"]
    access_jti = str(_uuid.uuid4())
    access_expires = datetime.now(timezone.utc) + timedelta(minutes=config.jwt_expire_minutes)

    token = create_token({
        "sub": user_id,
        "roles": result.data["roles"],
        "is_superuser": result.data.get("is_superuser", False),
        "jti": access_jti,
    }, expire_minutes=config.jwt_expire_minutes)

    refresh_token = None
    session_meta = None
    if config.jwt_refresh_enabled:
        refresh_jti = str(_uuid.uuid4())
        refresh_token = create_token({
            "sub": user_id,
            "roles": result.data["roles"],
            "is_superuser": result.data.get("is_superuser", False),
            "jti": refresh_jti,
        }, expire_minutes=config.jwt_refresh_expire_minutes)
        session_meta = {
            "refresh_jti": refresh_jti,
            "refresh_expires_at": (
                datetime.now(timezone.utc) + timedelta(minutes=config.jwt_refresh_expire_minutes)
            ).isoformat(),
            "last_activity_at": datetime.now(timezone.utc).isoformat(),
        }

    if config.session_enforcement:
        repo = SessionRepository(ConnectionRegistry.get())
        if config.single_session_mode:
            repo.revoke_all_for_user(_uuid.UUID(user_id))
        client_ip = request.client.host if request and request.client else None
        repo.create_session(
            user_id=_uuid.UUID(user_id),
            jti=access_jti,
            expires_at=access_expires,
            client_ip=client_ip,
            meta=session_meta,
        )

    response = {"access_token": token, "token_type": "bearer"}
    if refresh_token:
        response["refresh_token"] = refresh_token
    return response


@router.get("/me")
def me(
    current: dict = Depends(get_current_user),
    service: UserService = Depends(_get_service),
):
    """Return the authenticated user's full profile (id, username, email, roles)."""
    result = service.execute(ActionRequest(action="get", data={"id": current["id"]}))
    if not result.success:
        raise HTTPException(status_code=404, detail="User not found")
    return result.data


# ── Registration ──────────────────────────────────────────────────────────────

class _RegisterBody(BaseModel):
    username: str
    email: str
    password: str


@router.post("/register", status_code=201)
def register(body: _RegisterBody, service: UserService = Depends(_get_service)):
    """Create a new user account. Returns user_id, username, is_active."""
    result = service.execute(ActionRequest(action="register", data={
        "username": body.username,
        "email": body.email,
        "password": body.password,
    }))
    if not result.success:
        if result.error and "already registered" in result.error:
            raise HTTPException(status_code=409, detail=result.error)
        raise HTTPException(status_code=400, detail=result.error)
    return {
        "user_id": result.data["id"],
        "username": result.data["username"],
        "is_active": result.data["is_active"],
    }


@router.post("/logout")
def logout(current: dict = Depends(get_current_user)):
    """Revoke the current session. Returns 200 even if no session row exists."""
    jti = current.get("jti")
    if jti:
        try:
            repo = SessionRepository(ConnectionRegistry.get())
            repo.revoke(jti)
        except Exception:
            pass  # Best-effort — token expires naturally if DB is unavailable
    return {"detail": "Logged out"}


# ── Token refresh ─────────────────────────────────────────────────────────────

class _RefreshBody(BaseModel):
    refresh_token: str


@router.post("/refresh")
def refresh(
    body: _RefreshBody,
    config: FrameworkConfig = Depends(_get_config),
):
    """Exchange a valid refresh token for a new access token.

    Only available when jwt_refresh_enabled=True.
    Returns 401 if the refresh token is invalid, the session was revoked,
    or the session has been idle longer than session_idle_timeout_minutes.
    """
    if not config.jwt_refresh_enabled:
        raise HTTPException(status_code=404, detail="Refresh not enabled")

    try:
        payload = decode_token(body.refresh_token)
    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    refresh_jti = payload.get("jti")
    if not refresh_jti:
        raise HTTPException(
            status_code=401,
            detail="Invalid refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    repo = SessionRepository(ConnectionRegistry.get())
    session = repo.find_by_refresh_jti(refresh_jti)
    if session is None:
        raise HTTPException(
            status_code=401,
            detail="Session not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    meta = session.get("meta") or {}
    last_activity_str = meta.get("last_activity_at")
    if last_activity_str:
        last_activity = datetime.fromisoformat(last_activity_str)
        if last_activity.tzinfo is None:
            last_activity = last_activity.replace(tzinfo=timezone.utc)
        idle_cutoff = last_activity + timedelta(minutes=config.session_idle_timeout_minutes)
        if datetime.now(timezone.utc) > idle_cutoff:
            raise HTTPException(
                status_code=401,
                detail="Session idle timeout — please log in again",
                headers={"WWW-Authenticate": "Bearer"},
            )

    new_jti = str(_uuid.uuid4())
    new_expires_at = datetime.now(timezone.utc) + timedelta(minutes=config.jwt_expire_minutes)
    new_token = create_token({
        "sub": str(session["user_id"]),
        "roles": payload.get("roles", []),
        "is_superuser": payload.get("is_superuser", False),
        "jti": new_jti,
    }, expire_minutes=config.jwt_expire_minutes)

    repo.update_access(refresh_jti, new_jti, new_expires_at)
    return {"access_token": new_token, "token_type": "bearer"}


# ── Password reset ────────────────────────────────────────────────────────────

class _ForgotPasswordBody(BaseModel):
    email: str


class _ResetPasswordBody(BaseModel):
    token: str
    new_password: str


@router.post("/forgot-password")
def forgot_password(body: _ForgotPasswordBody, service: UserService = Depends(_get_service)):
    """Request a password reset token. Always 200 — token in body (no email service in dev)."""
    result = service.execute(ActionRequest(
        action="request_reset",
        data={"email": body.email},
    ))
    return result.data


@router.post("/reset-password")
def reset_password(body: _ResetPasswordBody, service: UserService = Depends(_get_service)):
    """Reset password using a valid token. Returns 400 for invalid/expired tokens."""
    result = service.execute(ActionRequest(
        action="reset_password",
        data={"token": body.token, "new_password": body.new_password},
    ))
    if not result.success:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    return result.data
