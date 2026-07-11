"""
Tests for the session_enforcement gate in get_current_user.
Each test explicitly controls SESSION_ENFORCEMENT via monkeypatch.setenv.
"""
import uuid
import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from flexkit.auth.jwt_handler import create_token


def _token(user_id=None, jti=None):
    uid = user_id or str(uuid.uuid4())
    return create_token({
        "sub": uid,
        "roles": [],
        "is_superuser": False,
        "jti": jti or str(uuid.uuid4()),
    })


def _app_with_protected_route():
    from flexkit.auth.dependencies import get_current_user
    from fastapi import Depends
    app = FastAPI()

    @app.get("/protected")
    def protected(user=Depends(get_current_user)):
        return {"id": user["id"]}

    return app


def test_enforcement_true_revoked_jti_returns_401(http_factory, monkeypatch):
    """A revoked session token must return 401 when session_enforcement=True."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from flexkit.models.user import User
    from flexkit.repositories.session_repository import SessionRepository
    from flexkit.security.password import hash_password
    from datetime import datetime, timedelta, timezone

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="enfuser", email="enf@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    jti = str(uuid.uuid4())
    repo = SessionRepository(http_factory)
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, jti, expires)
    repo.revoke(jti)  # revoke it

    token = _token(user_id=str(user_id), jti=jti)
    app = _app_with_protected_route()
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
    assert "revoked" in r.json()["detail"].lower()


def test_enforcement_true_valid_jti_passes(http_factory, monkeypatch):
    """An active (non-revoked) session token passes when session_enforcement=True."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from flexkit.models.user import User
    from flexkit.repositories.session_repository import SessionRepository
    from flexkit.security.password import hash_password
    from datetime import datetime, timedelta, timezone

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="validenf", email="validenf@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    jti = str(uuid.uuid4())
    repo = SessionRepository(http_factory)
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, jti, expires)  # active session

    token = _token(user_id=str(user_id), jti=jti)
    app = _app_with_protected_route()
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_enforcement_false_skips_revocation_check(http_factory, monkeypatch):
    """With session_enforcement=False, a revoked session jti still passes."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from flexkit.models.user import User
    from flexkit.repositories.session_repository import SessionRepository
    from flexkit.security.password import hash_password
    from datetime import datetime, timedelta, timezone

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="noenfuser", email="noenf2@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    jti = str(uuid.uuid4())
    repo = SessionRepository(http_factory)
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, jti, expires)
    repo.revoke(jti)

    token = _token(user_id=str(user_id), jti=jti)
    app = _app_with_protected_route()
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_enforcement_true_token_without_jti_passes(http_factory, monkeypatch):
    """Legacy token (no jti claim) is accepted even when enforcement=True."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from jose import jwt as _jwt
    from datetime import datetime, timedelta, timezone
    from flexkit.factory.config import FrameworkConfig

    config = FrameworkConfig()
    payload = {
        "sub": str(uuid.uuid4()),
        "roles": [],
        "is_superuser": False,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
    }
    # No jti in payload — simulate legacy token issued before session enforcement
    no_jti_token = _jwt.encode(payload, config.jwt_secret_key, algorithm="HS256")

    app = _app_with_protected_route()
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected", headers={"Authorization": f"Bearer {no_jti_token}"})
    assert r.status_code == 200
