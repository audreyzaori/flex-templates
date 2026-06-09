import os

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from starlette.websockets import WebSocketDisconnect

from lib.auth.jwt_handler import JWTError, decode_token

# AUTH_LOGIN_URL lets forked projects move the login endpoint without breaking Swagger UI.
_oauth2_scheme = OAuth2PasswordBearer(tokenUrl=os.getenv("AUTH_LOGIN_URL", "/v1/auth/login"))


def _get_config():
    from lib.factory.config import FrameworkConfig
    return FrameworkConfig()


def get_current_user(
    token: str = Depends(_oauth2_scheme),
    config=Depends(_get_config),
) -> dict:
    """Decode Bearer JWT; check session revocation when session_enforcement=True."""
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(
                status_code=401,
                detail="Invalid token: missing subject",
                headers={"WWW-Authenticate": "Bearer"},
            )
        jti = payload.get("jti")
        # Tokens without jti (issued before session enforcement) are allowed through for
        # backwards compatibility — they can't be revoked individually.
        if config.session_enforcement and jti:
            try:
                from lib.database.session import ConnectionRegistry
                from lib.repositories.session_repository import SessionRepository
                repo = SessionRepository(ConnectionRegistry.get())
                if repo.is_revoked(jti):
                    raise HTTPException(
                        status_code=401,
                        detail="Session revoked or expired",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
            except HTTPException:
                # Re-raise auth errors; the outer except must not convert them to 503.
                raise
            except Exception:
                raise HTTPException(
                    status_code=503,
                    detail="Auth service temporarily unavailable",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return {
            "id": user_id,
            "roles": payload.get("roles", []),
            "is_superuser": payload.get("is_superuser", False),
            "jti": jti,
        }
    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_ws_user(token: str) -> dict:
    """Validate a JWT passed as ?token=<JWT> on WebSocket upgrade.

    Browsers cannot send Authorization headers during the WS handshake,
    so the token travels as a query parameter instead.

    Raises WebSocketDisconnect(code=4001) on missing subject or invalid token.
    """
    try:
        payload = decode_token(token)
        if not payload.get("sub"):
            raise WebSocketDisconnect(code=4001)
        return {
            "id": payload["sub"],
            "roles": payload.get("roles", []),
            "is_superuser": payload.get("is_superuser", False),
            "jti": payload.get("jti"),
        }
    except JWTError:
        raise WebSocketDisconnect(code=4001)


def require_roles(*role_names: str):
    """Dependency factory: require the authenticated user to hold at least one role.

    Usage:
        @router.get("/admin")
        def admin_page(user=Depends(require_roles("admin", "superadmin"))):
            ...
    """
    if not role_names:
        raise ValueError("require_roles() requires at least one role name")

    def _check(user: dict = Depends(get_current_user)) -> dict:
        if not set(role_names).intersection(user.get("roles", [])):
            raise HTTPException(
                status_code=403,
                detail=f"Requires one of: {', '.join(role_names)}",
            )
        return user

    return _check
