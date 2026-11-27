from fastapi import Depends
from starlette.websockets import WebSocketDisconnect

from flexkit.auth.caller import Caller, get_caller
from flexkit.auth.jwt_handler import JWTError, decode_token


def get_current_user(caller: Caller = Depends(get_caller)) -> dict:
    """Backward-compat alias: return Caller fields as a plain dict."""
    return {
        "id": caller.id,
        "roles": caller.roles,
        "is_superuser": caller.is_superuser,
        "jti": caller.jti,
    }


def get_ws_user(token: str) -> dict:
    """Validate a JWT passed as ?token=<JWT> on WebSocket upgrade.

    Browsers cannot send Authorization headers during the WS handshake,
    so the token travels as a query parameter instead.

    Raises WebSocketDisconnect(code=4001) on missing subject or invalid token.
    """
    try:
        payload = decode_token(token)
        if not payload.get("sub") or payload.get("type", "access") != "access":
            raise WebSocketDisconnect(code=4001)
        return {
            "id": payload["sub"],
            "roles": payload.get("roles", []),
            "is_superuser": payload.get("is_superuser", False),
            "jti": payload.get("jti"),
        }
    except JWTError:
        raise WebSocketDisconnect(code=4001)
