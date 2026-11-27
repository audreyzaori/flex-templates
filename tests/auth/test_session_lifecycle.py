"""
End-to-end session lifecycle tests.
Uses http_factory (in-memory SQLite as 'postgres') + session_enforcement=True.
"""
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _auth_app(http_factory):
    """Minimal app with all v1 routes mounted."""
    import flexkit.models  # noqa: F401 — register ORM metadata
    from flexkit.api.router_registry import mount_routes
    from flexkit.config.settings import AppConfig
    app = FastAPI()
    config = AppConfig(rate_limit_per_minute=10000, rate_limit_login_per_minute=10000)
    mount_routes(app, config)
    return app


# ── Task 4 tests ──────────────────────────────────────────────────────────────

def test_login_creates_session_row(http_factory, monkeypatch):
    """With session_enforcement=True, a successful login writes a UserSession row."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from flexkit.models.session import UserSession
    from flexkit.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="lifecycleuser", email="lifecycle@test.com", password="pass123-longpass")

    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/login", data={"username": "lifecycleuser", "password": "pass123-longpass"})
    assert r.status_code == 200
    token_data = r.json()
    assert "access_token" in token_data

    with http_factory.session() as s:
        count = s.query(UserSession).count()
    assert count == 1, "Login must create exactly one UserSession row"


def test_login_with_enforcement_false_does_not_create_session(http_factory, monkeypatch):
    """With session_enforcement=False (default in tests), login creates no UserSession row."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from flexkit.models.session import UserSession
    from flexkit.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="noenf", email="noenf@test.com", password="pass123-longpass")

    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/login", data={"username": "noenf", "password": "pass123-longpass"})
    assert r.status_code == 200

    with http_factory.session() as s:
        count = s.query(UserSession).count()
    assert count == 0


def test_single_session_mode_evicts_prior_session(http_factory, monkeypatch):
    """Second login with single_session_mode=True revokes the first session's token."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("SINGLE_SESSION_MODE", "true")
    from flexkit.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="singleuser", email="single@test.com", password="pass123-longpass")

    app = _auth_app(http_factory)
    client = TestClient(app)

    r1 = client.post("/v1/auth/login", data={"username": "singleuser", "password": "pass123-longpass"})
    assert r1.status_code == 200
    token1 = r1.json()["access_token"]

    r2 = client.post("/v1/auth/login", data={"username": "singleuser", "password": "pass123-longpass"})
    assert r2.status_code == 200

    # First token must now be revoked
    r_me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token1}"})
    assert r_me.status_code == 401, "First token must be rejected after single_session_mode eviction"


# ── Task 6 tests ──────────────────────────────────────────────────────────────

def test_logout_revokes_session(http_factory, monkeypatch):
    """After logout, the same access token returns 401."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from flexkit.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="logoutuser", email="logout@test.com", password="pass123-longpass")

    app = _auth_app(http_factory)
    client = TestClient(app)

    # Login to get a token
    r_login = client.post("/v1/auth/login", data={"username": "logoutuser", "password": "pass123-longpass"})
    assert r_login.status_code == 200
    token = r_login.json()["access_token"]

    # Verify token works
    r_me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_me.status_code == 200

    # Logout
    r_logout = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert r_logout.status_code == 200
    assert r_logout.json()["detail"] == "Logged out"

    # Token must now be rejected
    r_after = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_after.status_code == 401


def test_logout_without_session_row_returns_200(http_factory, monkeypatch):
    """Logout with session_enforcement=False (no session row) still returns 200."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from flexkit.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="noenf_logout", email="noenf_logout@test.com", password="pass123-longpass")

    app = _auth_app(http_factory)
    client = TestClient(app)

    r_login = client.post("/v1/auth/login", data={"username": "noenf_logout", "password": "pass123-longpass"})
    token = r_login.json()["access_token"]

    r_logout = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert r_logout.status_code == 200


# ── Task 7 tests ──────────────────────────────────────────────────────────────

def test_refresh_returns_new_access_token(http_factory, monkeypatch):
    """POST /v1/auth/refresh returns a different access token using the refresh token."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    from flexkit.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="refreshuser", email="refresh@test.com", password="pass123-longpass")

    app = _auth_app(http_factory)
    client = TestClient(app)

    r_login = client.post("/v1/auth/login", data={"username": "refreshuser", "password": "pass123-longpass"})
    assert r_login.status_code == 200
    login_data = r_login.json()
    old_access = login_data["access_token"]
    refresh_token = login_data.get("refresh_token")
    assert refresh_token is not None, "refresh_token must be present when jwt_refresh_enabled=True"

    r_refresh = client.post("/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert r_refresh.status_code == 200
    new_access = r_refresh.json()["access_token"]
    assert new_access != old_access


def test_refresh_idle_timeout_returns_401(http_factory, monkeypatch):
    """Refresh is rejected if last_activity_at is older than session_idle_timeout_minutes."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    monkeypatch.setenv("SESSION_IDLE_TIMEOUT_MINUTES", "30")
    import uuid as _uuid

    from flexkit.auth.jwt_handler import create_token
    from flexkit.models.user import User
    from flexkit.repositories.session_repository import SessionRepository
    from flexkit.security.password import hash_password

    ph, salt = hash_password("pw-longpass")
    with http_factory.session() as s:
        user = User(username="idleuser", email="idle@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    rjti = str(_uuid.uuid4())
    access_jti = str(_uuid.uuid4())
    # last_activity_at = 31 minutes ago → exceeds 30-min idle timeout
    stale_time = (datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat()
    expires = datetime.now(timezone.utc) + timedelta(minutes=60)
    repo = SessionRepository(http_factory)
    repo.create_session(user_id, access_jti, expires,
                        meta={"refresh_jti": rjti, "last_activity_at": stale_time},
                        refresh_expires_at=datetime.now(timezone.utc) + timedelta(days=7))

    refresh_token = create_token({
        "sub": str(user_id),
        "roles": [],
        "is_superuser": False,
        "jti": rjti,
    }, expire_minutes=10080, token_type="refresh")

    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert r.status_code == 401
    assert "idle" in r.json()["detail"].lower()


def test_refresh_invalid_token_returns_401(http_factory, monkeypatch):
    """POST /v1/auth/refresh with a malformed token returns 401."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/refresh", json={"refresh_token": "not.a.jwt"})
    assert r.status_code == 401
