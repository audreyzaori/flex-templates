"""
End-to-end session lifecycle tests.
Uses http_factory (in-memory SQLite as 'postgres') + session_enforcement=True.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _auth_app(http_factory):
    """Minimal app with all v1 routes mounted."""
    import lib.models  # noqa: F401 — register ORM metadata
    from lib.config.settings import AppConfig
    from lib.api.router_registry import mount_routes
    app = FastAPI()
    config = AppConfig(rate_limit_per_minute=10000, rate_limit_login_per_minute=10000)
    mount_routes(app, config)
    return app


# ── Task 4 tests ──────────────────────────────────────────────────────────────

def test_login_creates_session_row(http_factory, monkeypatch):
    """With session_enforcement=True, a successful login writes a UserSession row."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from lib.models.session import UserSession
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="lifecycleuser", email="lifecycle@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/login", data={"username": "lifecycleuser", "password": "pass123"})
    assert r.status_code == 200
    token_data = r.json()
    assert "access_token" in token_data

    with http_factory.session() as s:
        count = s.query(UserSession).count()
    assert count == 1, "Login must create exactly one UserSession row"


def test_login_with_enforcement_false_does_not_create_session(http_factory, monkeypatch):
    """With session_enforcement=False (default in tests), login creates no UserSession row."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from lib.models.session import UserSession
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="noenf", email="noenf@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/login", data={"username": "noenf", "password": "pass123"})
    assert r.status_code == 200

    with http_factory.session() as s:
        count = s.query(UserSession).count()
    assert count == 0


@pytest.mark.skip(reason="requires Task 5 get_current_user enforcement")
def test_single_session_mode_evicts_prior_session(http_factory, monkeypatch):
    """Second login with single_session_mode=True revokes the first session's token."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("SINGLE_SESSION_MODE", "true")
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="singleuser", email="single@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)

    r1 = client.post("/v1/auth/login", data={"username": "singleuser", "password": "pass123"})
    assert r1.status_code == 200
    token1 = r1.json()["access_token"]

    r2 = client.post("/v1/auth/login", data={"username": "singleuser", "password": "pass123"})
    assert r2.status_code == 200

    # First token must now be revoked
    r_me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token1}"})
    assert r_me.status_code == 401, "First token must be rejected after single_session_mode eviction"
