import os
import uuid as _uuid
import warnings
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import jwt
from jwt import (
    PyJWTError as JWTError,  # noqa: F401 — re-exported so callers only import from here
)

from flexkit.config.settings import AppConfig as _AppConfig

_DEV_SECRET = "dev-secret-change-me"
_ALGORITHM = "HS256"
_EXPIRY_MINUTES = int(os.environ.get("JWT_EXPIRY_MINUTES", "60"))


def _is_weak(key: str) -> bool:
    """Too short for HS256, or a placeholder copied from .env.example / compose."""
    return len(key.encode()) < 32 or "change-me" in key.lower()


@lru_cache(maxsize=1)
def get_secret() -> str:
    """Return the signing secret from AppConfig (env > .secrets/.env).

    Missing or weak keys (< 32 bytes, "change-me" placeholders, the public dev
    default) are refused unless ALLOW_DEV_SECRET=true, so a deployment whose
    key never got read cannot silently sign with a guessable key.
    Resolved once per process; tests call get_secret.cache_clear().
    """
    config = _AppConfig()
    if config.allow_dev_secret and config.app_env == "production":
        raise RuntimeError("ALLOW_DEV_SECRET=true is not allowed when APP_ENV=production.")
    key = config.jwt_secret_key
    if key and not _is_weak(key):
        return key
    if config.allow_dev_secret:
        warnings.warn(
            "JWT is signed with an insecure secret (ALLOW_DEV_SECRET=true). "
            "Never use this outside a developer machine.",
            stacklevel=2,
        )
        return key or _DEV_SECRET
    raise RuntimeError(
        "JWT_SECRET_KEY is not set or is weak (< 32 bytes or a 'change-me' "
        "placeholder). Set it in .secrets/.env or the environment "
        "(python -c \"import secrets; print(secrets.token_hex(32))\"); for "
        "local development only, set ALLOW_DEV_SECRET=true."
    )


def create_token(data: dict, expire_minutes: int = _EXPIRY_MINUTES, token_type: str = "access") -> str:
    """Return a signed JWT. data must include 'sub' (user id string).

    token_type ("access" | "refresh") lands in the "type" claim so a refresh
    token can never be presented as an access token.
    """
    claims = {
        **data,
        "jti": data.get("jti", str(_uuid.uuid4())),
        "type": token_type,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=expire_minutes),
    }
    return jwt.encode(claims, get_secret(), algorithm=_ALGORITHM)


def decode_token(token: str) -> dict:
    """Decode and validate a JWT. Raises JWTError if invalid or expired."""
    return jwt.decode(token, get_secret(), algorithms=[_ALGORITHM], options={"require": ["exp"]})
