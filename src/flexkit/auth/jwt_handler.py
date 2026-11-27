import os
import uuid as _uuid
import warnings
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from jose import (
    JWTError,  # noqa: F401 — re-exported so callers only import from here
    jwt,
)

from flexkit.config.settings import AppConfig as _AppConfig

_DEV_SECRET = "dev-secret-change-me"
_ALGORITHM = "HS256"
_EXPIRY_MINUTES = int(os.environ.get("JWT_EXPIRY_MINUTES", "60"))


@lru_cache(maxsize=1)
def get_secret() -> str:
    """Return the signing secret from AppConfig (env > .secrets/.env).

    The public dev default is refused unless ALLOW_DEV_SECRET=true, so a
    deployment whose key never got read cannot silently sign with a known key.
    Resolved once per process; tests call get_secret.cache_clear().
    """
    config = _AppConfig()
    key = config.jwt_secret_key
    if key and key != _DEV_SECRET:
        return key
    if config.allow_dev_secret:
        warnings.warn(
            "JWT is signed with the insecure dev secret (ALLOW_DEV_SECRET=true). "
            "Never use this outside a developer machine.",
            stacklevel=2,
        )
        return _DEV_SECRET
    raise RuntimeError(
        "JWT_SECRET_KEY is not set (or is the public dev default). Set it in "
        ".secrets/.env or the environment; for local development only, set "
        "ALLOW_DEV_SECRET=true."
    )


def create_token(payload: dict, expire_minutes: int = _EXPIRY_MINUTES) -> str:
    """Return a signed JWT. payload must include 'sub' (user id string)."""
    data = {
        **payload,
        "jti": payload.get("jti", str(_uuid.uuid4())),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=expire_minutes),
    }
    return jwt.encode(data, get_secret(), algorithm=_ALGORITHM)


def decode_token(token: str) -> dict:
    """Decode and validate a JWT. Raises jose.JWTError if invalid or expired."""
    return jwt.decode(token, get_secret(), algorithms=[_ALGORITHM])
