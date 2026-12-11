"""Password policy, login timing, reset and logout correctness (auth-hardening Task 7)."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

GOOD = "longenough1"


@pytest.fixture
def service(http_factory):
    from flexkit.services.user_service import UserService
    return UserService(http_factory)


@pytest.fixture
def client(http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    import flexkit.models  # noqa: F401
    from flexkit.api.router_registry import mount_routes
    from flexkit.config.settings import AppConfig
    app = FastAPI()
    mount_routes(app, AppConfig(rate_limit_per_minute=10000, rate_limit_login_per_minute=10000))
    return TestClient(app)


def _user_id(service, name="pw"):
    return service.create_user(name, f"{name}@t.com", GOOD)["id"]


def _token(http_factory, user_id):
    from flexkit.repositories.password_reset_token_repository import (
        PasswordResetTokenRepository,
    )
    return PasswordResetTokenRepository(http_factory).create_for_user(uuid.UUID(user_id))


def _reset(service, token, password):
    from flexkit.contracts.base import ActionRequest
    return service.execute(ActionRequest(
        action="reset_password", data={"token": token, "new_password": password},
    ))


def _can_login(service, name, password):
    from flexkit.contracts.base import ActionRequest
    return service.execute(ActionRequest(
        action="authenticate", data={"username": name, "password": password},
    )).success


@pytest.mark.parametrize("password", ["", "short", "x" * 9])
def test_short_password_rejected(service, http_factory, password):
    from flexkit.contracts.base import ActionRequest
    created = service.execute(ActionRequest(
        action="create", data={"username": "u", "email": "u@t.com", "password": password},
    ))
    assert not created.success
    assert "at least 10" in created.error

    staged = service.execute(ActionRequest(
        action="stage", data={"username": "s", "email": "s@t.com", "password": password},
    ))
    assert not staged.success
    assert "at least 10" in staged.error

    uid = _user_id(service)
    assert not _reset(service, _token(http_factory, uid), password).success
    assert _can_login(service, "pw", GOOD)


def test_ten_char_password_accepted(service, http_factory):
    uid = _user_id(service)  # GOOD is 11; also check the exact boundary
    assert service.create_user("b", "b@t.com", "x" * 10)["username"] == "b"
    assert _reset(service, _token(http_factory, uid), "y" * 10).success


def test_password_over_72_bytes_rejected(service, http_factory):
    from flexkit.contracts.base import ActionRequest
    long_pw = "é" * 37  # 37 chars, 74 bytes: bcrypt's 72-byte limit is in bytes
    for action in ("create", "stage"):
        r = service.execute(ActionRequest(
            action=action, data={"username": action, "email": f"{action}@t.com", "password": long_pw},
        ))
        assert not r.success
        assert "at most 72 bytes" in r.error
    uid = _user_id(service)
    assert not _reset(service, _token(http_factory, uid), long_pw).success


def test_unknown_user_login_runs_hash(service, monkeypatch):
    import flexkit.services.user_service as us
    calls = []
    monkeypatch.setattr(us, "verify_password", lambda p, h: calls.append(h) or False)
    assert not _can_login(service, "nobody", "whatever123")
    assert calls == [us._DUMMY_HASH]


def test_reset_revokes_sessions(service, http_factory):
    from flexkit.repositories.session_repository import SessionRepository
    uid = _user_id(service)
    sessions = SessionRepository(http_factory)
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    for jti in ("a", "b"):
        sessions.create_session(uuid.UUID(uid), jti, expires)

    assert _reset(service, _token(http_factory, uid), "brandnewpass").success
    assert sessions.is_revoked("a") and sessions.is_revoked("b")
    assert _can_login(service, "pw", "brandnewpass")


def test_reset_token_single_use_under_double_submit(service, http_factory, monkeypatch):
    from flexkit.repositories.password_reset_token_repository import (
        PasswordResetTokenRepository,
    )
    uid = _user_id(service)
    token = _token(http_factory, uid)
    # Both submits pass any read-then-check: freeze find_valid's answer before either consumes.
    stale = PasswordResetTokenRepository(http_factory).find_valid(token)
    monkeypatch.setattr(PasswordResetTokenRepository, "find_valid", lambda self, t: stale)

    assert _reset(service, token, "firstpass12").success
    assert not _reset(service, token, "secondpass12").success
    assert _can_login(service, "pw", "firstpass12")


def test_logout_db_failure_returns_500(client, service, monkeypatch):
    from flexkit.repositories.session_repository import SessionRepository
    _user_id(service)
    access = client.post("/v1/auth/login", data={"username": "pw", "password": GOOD}).json()[
        "access_token"
    ]

    def boom(self, jti):
        raise SQLAlchemyError("db down")

    monkeypatch.setattr(SessionRepository, "revoke", boom)
    r = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {access}"})
    assert r.status_code == 500


def test_forgot_password_sender_error_same_response(client, service, http_factory, monkeypatch):
    from flexkit.api.routes import auth as auth_routes
    from flexkit.database.session import ConnectionRegistry

    class Boom:
        def send(self, **kw):
            raise RuntimeError("smtp down")

    monkeypatch.setattr(ConnectionRegistry, "_factories", {"postgres": http_factory})
    monkeypatch.setattr(auth_routes, "_email_sender", Boom())
    _user_id(service)
    known = client.post("/v1/auth/forgot-password", json={"email": "pw@t.com"})
    unknown = client.post("/v1/auth/forgot-password", json={"email": "nobody@t.com"})
    assert known.status_code == unknown.status_code
    assert known.json() == unknown.json()
