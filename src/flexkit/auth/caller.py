"""Authenticated caller — typed auth object wrapping the JWT payload."""
from __future__ import annotations

import os
from functools import lru_cache

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from flexkit.auth.jwt_handler import JWTError, decode_token

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl=os.getenv("AUTH_LOGIN_URL", "/v1/auth/login"))
_optional_oauth2 = OAuth2PasswordBearer(
    tokenUrl=os.getenv("AUTH_LOGIN_URL", "/v1/auth/login"),
    auto_error=False,
)


@lru_cache(maxsize=1)
def _get_config():
    from flexkit.factory.config import FrameworkConfig
    return FrameworkConfig()


class Caller:
    """Typed wrapper around the decoded JWT payload with auth-check methods."""

    def __init__(self, payload: dict):
        self._payload = payload

    @property
    def id(self) -> str:
        return self._payload["id"]

    @property
    def roles(self) -> list[str]:
        return self._payload.get("roles", [])

    @property
    def is_superuser(self) -> bool:
        return self._payload.get("is_superuser", False)

    @property
    def is_guest(self) -> bool:
        return False

    @property
    def jti(self) -> str | None:
        return self._payload.get("jti")

    def has_role(self, *roles: str) -> bool:
        return bool(set(roles) & set(self.roles))

    def require(self, *roles: str) -> None:
        """Raise 403 unless caller holds at least one of the listed roles (superuser always passes)."""
        if self.is_superuser:
            return
        if not self.has_role(*roles):
            raise HTTPException(
                status_code=403,
                detail=f"Requires one of: {', '.join(roles)}",
            )

    def guard(self, owner_id: str, bypass_roles: list[str] | tuple[str, ...] = ()) -> None:
        """Raise 403 unless caller is the resource owner, superuser, or holds a bypass role."""
        if self.is_superuser:
            return
        if bypass_roles and self.has_role(*bypass_roles):
            return
        if str(self.id) != str(owner_id):
            raise HTTPException(status_code=403, detail="Access denied")


class GuestCaller(Caller):
    """Unauthenticated caller — id is 'guest', all auth checks raise 403."""

    def __init__(self):
        self._payload = {"id": "guest", "roles": [], "is_superuser": False}

    @property
    def is_guest(self) -> bool:
        return True

    def require(self, *roles: str) -> None:
        raise HTTPException(status_code=403, detail="Authentication required")

    def guard(self, owner_id: str, bypass_roles: list[str] | tuple[str, ...] = ()) -> None:
        raise HTTPException(status_code=403, detail="Authentication required")


def _build_caller(payload: dict, config) -> Caller:
    """Validate JWT payload (with optional session revocation) and return Caller."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=401,
            detail="Invalid token: missing subject",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # Untyped (pre-typed-token) tokens are rejected: every issuer now sets "type".
    if payload.get("type") != "access":
        raise HTTPException(
            status_code=401,
            detail="Invalid token type",
            headers={"WWW-Authenticate": "Bearer"},
        )
    jti = payload.get("jti")
    if config.session_enforcement and not jti:
        raise HTTPException(
            status_code=401,
            detail="Invalid token: missing session id",
            headers={"WWW-Authenticate": "Bearer"},
        )
    roles, is_superuser = payload.get("roles", []), payload.get("is_superuser", False)
    if config.session_enforcement:
        try:
            from flexkit.database.session import ConnectionRegistry
            from flexkit.repositories.session_repository import SessionRepository
            repo = SessionRepository(ConnectionRegistry.get())
            # Bind the token to its session's owner: a valid jti alone must not let sub name another user.
            if repo.live_user_id(jti) != str(user_id):
                raise HTTPException(
                    status_code=401,
                    detail="Session revoked or expired",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            # Authorization comes from the DB, not the token: a leaked secret can't mint admin claims.
            from flexkit.repositories.user_repository import UserRepository
            state = UserRepository(ConnectionRegistry.get()).auth_state(user_id)
            if state is None or not state["is_active"]:
                raise HTTPException(
                    status_code=401,
                    detail="User inactive or not found",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            roles, is_superuser = state["roles"], state["is_superuser"]
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                status_code=503,
                detail="Auth service temporarily unavailable",
                headers={"WWW-Authenticate": "Bearer"},
            )
    return Caller({
        "id": user_id,
        "roles": roles,
        "is_superuser": is_superuser,
        "jti": jti,
    })


def get_caller(
    token: str = Depends(_oauth2_scheme),
    config=Depends(_get_config),
) -> Caller:
    """Decode Bearer JWT; return authenticated Caller. Raises 401 if missing or invalid."""
    try:
        payload = decode_token(token)
        return _build_caller(payload, config)
    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_optional_caller(
    token: str | None = Depends(_optional_oauth2),
    config=Depends(_get_config),
) -> Caller:
    """Return authenticated Caller when token is present, GuestCaller otherwise."""
    if not token:
        return GuestCaller()
    try:
        payload = decode_token(token)
        return _build_caller(payload, config)
    except (JWTError, HTTPException):
        return GuestCaller()
