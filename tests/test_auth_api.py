import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flexkit.contracts.base import ActionRequest
from flexkit.database.base import Base
from flexkit.database.session import ConnectionRegistry, SessionFactory
from tests.conftest import _v1_app


def _shared_memory_factory() -> SessionFactory:
    """In-memory SQLite with StaticPool — keeps one connection alive so the
    schema created in setup is visible to route handlers in the test request."""
    factory = SessionFactory.__new__(SessionFactory)
    factory._engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    factory._Session = sessionmaker(
        autocommit=False, autoflush=False, expire_on_commit=False, bind=factory._engine
    )
    return factory


@pytest.fixture
def auth_client(monkeypatch):
    """Auth-only TestClient backed by an in-memory DB with StaticPool."""
    import flexkit.models  # noqa: F401 — registers all ORM models in Base.metadata
    factory = _shared_memory_factory()
    factory.create_tables(Base)

    monkeypatch.setattr(ConnectionRegistry, "_factories", {"postgres": factory})

    from flexkit.api.routes.auth import router as auth_router
    app = _v1_app(auth_router)
    return TestClient(app), factory


def _create_user(factory, username, email, password):
    from flexkit.services.user_service import UserService
    service = UserService(factory)
    service.execute(ActionRequest(action="create", data={
        "username": username, "email": email, "password": password,
    }))


def test_login_returns_bearer_token(auth_client):
    client, factory = auth_client
    _create_user(factory, "loginuser", "loginuser@test.com", "pass123-longpass")
    # OAuth2 form data — not JSON
    response = client.post("/v1/auth/login", data={"username": "loginuser", "password": "pass123-longpass"})
    assert response.status_code == 200
    body = response.json()
    assert "access_token" in body
    assert body["token_type"] == "bearer"


def test_login_token_is_decodable(auth_client):
    client, factory = auth_client
    _create_user(factory, "decodeuser", "decodeuser@test.com", "pass456-longpass")
    response = client.post("/v1/auth/login", data={"username": "decodeuser", "password": "pass456-longpass"})
    token = response.json()["access_token"]
    from flexkit.auth.jwt_handler import decode_token
    payload = decode_token(token)
    assert "sub" in payload
    assert "roles" in payload


def test_login_wrong_password_returns_401(auth_client):
    client, factory = auth_client
    _create_user(factory, "wrongpwuser", "wrongpwuser@test.com", "correct-longpass")
    response = client.post("/v1/auth/login", data={"username": "wrongpwuser", "password": "wrong"})
    assert response.status_code == 401


def test_login_unknown_user_returns_401(auth_client):
    client, factory = auth_client
    response = client.post("/v1/auth/login", data={"username": "ghost", "password": "pw-longpass"})
    assert response.status_code == 401


def test_successful_login_is_not_delayed(auth_client):
    client, factory = auth_client
    _create_user(factory, "fastuser", "fast@test.com", "correct-longpass")
    start = time.monotonic()
    response = client.post("/v1/auth/login", data={"username": "fastuser", "password": "correct-longpass"})
    elapsed = time.monotonic() - start
    assert response.status_code == 200
    assert elapsed < 1.0, f"Successful login too slow: {elapsed:.3f}s"


def _limited_client(monkeypatch):
    import flexkit.models  # noqa: F401
    from fastapi import FastAPI

    from flexkit.api.routes.auth import router as auth_router
    from flexkit.api.v1 import make_v1_router
    from flexkit.factory.config import FrameworkConfig
    factory = _shared_memory_factory()
    factory.create_tables(Base)
    monkeypatch.setattr(ConnectionRegistry, "_factories", {"postgres": factory})
    v1, public, _ = make_v1_router(FrameworkConfig(trusted_proxy=True, rate_limit_login_per_minute=5))
    public.include_router(auth_router)
    v1.include_router(public)
    app = FastAPI()
    app.include_router(v1)
    return TestClient(app), factory


def _attempt(client, username, ip):
    return client.post("/v1/auth/login", data={"username": username, "password": "x"},
                       headers={"X-Forwarded-For": ip})


def test_login_limit_counts_per_username_across_ips(monkeypatch):
    client, _ = _limited_client(monkeypatch)
    codes = [_attempt(client, "alice", f"10.0.0.{i}").status_code for i in range(6)]
    assert codes == [401] * 5 + [429]


def test_login_limit_normalises_username(monkeypatch):
    client, _ = _limited_client(monkeypatch)
    names = ["Alice", " alice ", "ALICE", "alice", "aLiCe"]
    for i, n in enumerate(names):
        _attempt(client, n, f"10.0.1.{i}")
    assert _attempt(client, "alice", "10.0.1.99").status_code == 429


def test_unknown_and_known_username_both_429(monkeypatch):
    client, factory = _limited_client(monkeypatch)
    _create_user(factory, "bob", "bob@test.com", "correct-longpass")
    bodies = []
    for name in ("bob", "ghost"):
        for i in range(6):
            r = _attempt(client, name, f"10.0.2.{i}")
        bodies.append((r.status_code, r.json()))
    assert bodies[0] == bodies[1] and bodies[0][0] == 429


def test_no_refresh_token_when_session_enforcement_off(monkeypatch):
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from flexkit.api.routes import auth as auth_routes
    auth_routes._get_config.cache_clear()
    try:
        client, factory = _limited_client(monkeypatch)
        _create_user(factory, "norefresh", "nr@test.com", "correct-longpass")
        r = client.post("/v1/auth/login", data={"username": "norefresh", "password": "correct-longpass"})
        assert r.status_code == 200 and "refresh_token" not in r.json()
    finally:
        auth_routes._get_config.cache_clear()
