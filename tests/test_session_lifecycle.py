"""Session lifetimes, typed tokens and refresh rotation (auth-hardening Task 3).

Time is simulated by writing past expiry values straight into user_sessions.
"""
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _past(**kw):
    return datetime.now(timezone.utc) - timedelta(**kw)


@pytest.fixture
def client(http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    import flexkit.models  # noqa: F401
    from flexkit.api.router_registry import mount_routes
    from flexkit.config.settings import AppConfig
    app = FastAPI()
    mount_routes(app, AppConfig(rate_limit_per_minute=10000, rate_limit_login_per_minute=10000))
    return TestClient(app)


def _user(factory, name="lc", superuser=False, role=None):
    from flexkit.models.role import Role
    from flexkit.models.user import User
    from flexkit.security.password import hash_password
    ph, salt = hash_password("pass123")
    with factory.session() as s:
        user = User(username=name, email=f"{name}@t.com", password_hash=ph, salt=salt,
                    is_superuser=superuser)
        if role:
            user.roles.append(Role(name=role))
        s.add(user)
        s.flush()
        return user.id


def _login(client, name="lc"):
    r = client.post("/v1/auth/login", data={"username": name, "password": "pass123"})
    assert r.status_code == 200
    return r.json()


def _refresh(client, rt):
    return client.post("/v1/auth/refresh", json={"refresh_token": rt})


def _me(client, access):
    return client.get("/v1/auth/me", headers={"Authorization": f"Bearer {access}"})


def _set_session(factory, **values):
    from flexkit.models.session import UserSession
    with factory.session() as s:
        for row in s.query(UserSession).all():
            for k, v in values.items():
                setattr(row, k, v)


def test_refresh_after_access_expired(client, http_factory):
    _user(http_factory)
    tokens = _login(client)
    _set_session(http_factory, expires_at=_past(minutes=1))
    assert _me(client, tokens["access_token"]).status_code == 401
    r = _refresh(client, tokens["refresh_token"])
    assert r.status_code == 200
    assert _me(client, r.json()["access_token"]).status_code == 200


def test_refresh_after_refresh_expired_401(client, http_factory):
    _user(http_factory)
    tokens = _login(client)
    _set_session(http_factory, refresh_expires_at=_past(minutes=1))
    assert _refresh(client, tokens["refresh_token"]).status_code == 401


def test_refresh_rotates_and_old_refresh_rejected(client, http_factory):
    _user(http_factory)
    old_rt = _login(client)["refresh_token"]
    r1 = _refresh(client, old_rt)
    assert r1.status_code == 200
    new_rt = r1.json()["refresh_token"]
    assert new_rt != old_rt
    r2 = _refresh(client, new_rt)
    assert r2.status_code == 200
    assert _refresh(client, old_rt).status_code == 401


def test_reuse_of_rotated_refresh_revokes_session(client, http_factory):
    _user(http_factory)
    old_rt = _login(client)["refresh_token"]
    r1 = _refresh(client, old_rt)
    new_access, new_rt = r1.json()["access_token"], r1.json()["refresh_token"]
    assert _me(client, new_access).status_code == 200
    assert _refresh(client, old_rt).status_code == 401  # theft signal
    assert _refresh(client, new_rt).status_code == 401
    assert _me(client, new_access).status_code == 401


def test_refresh_token_rejected_as_access_token_enforcement_off(client, http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from flexkit.auth.jwt_handler import create_token
    uid = _user(http_factory)
    rt = create_token({"sub": str(uid), "roles": []}, 60, token_type="refresh")
    assert _me(client, rt).status_code == 401
    access = create_token({"sub": str(uid), "roles": []}, 60)
    assert _me(client, access).status_code == 200


def test_refresh_disabled_user_401(client, http_factory):
    from flexkit.models.user import User
    uid = _user(http_factory)
    tokens = _login(client)
    with http_factory.session() as s:
        s.get(User, uid).is_active = False
    assert _refresh(client, tokens["refresh_token"]).status_code == 401


def test_refresh_picks_up_demoted_roles(client, http_factory):
    from flexkit.auth.jwt_handler import decode_token
    from flexkit.models.user import User
    uid = _user(http_factory, superuser=True, role="admin")
    tokens = _login(client)
    assert decode_token(tokens["access_token"])["roles"] == ["admin"]
    with http_factory.session() as s:
        user = s.get(User, uid)
        user.roles = []
        user.is_superuser = False
    claims = decode_token(_refresh(client, tokens["refresh_token"]).json()["access_token"])
    assert claims["roles"] == []
    assert claims["is_superuser"] is False
    assert claims["type"] == "access"


def _jtiless(uid):
    from flexkit.auth.jwt_handler import get_secret
    return jwt.encode({"sub": str(uid), "roles": [], "type": "access", "exp": datetime.now(timezone.utc)
                       + timedelta(minutes=30)}, get_secret(), algorithm="HS256")


def test_jtiless_token_rejected_when_enforced(client, http_factory):
    uid = _user(http_factory)
    assert _me(client, _jtiless(uid)).status_code == 401


def test_jtiless_accepted_when_not_enforced(client, http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    uid = _user(http_factory)
    assert _me(client, _jtiless(uid)).status_code == 200


def test_cleanup_keeps_live_refresh_sessions(http_factory):
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(http_factory)
    uid = _user(http_factory)
    live = str(uuid.uuid4())
    repo.create_session(uid, live, _past(days=2),
                        refresh_expires_at=datetime.now(timezone.utc) + timedelta(days=5))
    repo.create_session(uid, str(uuid.uuid4()), _past(days=3), refresh_expires_at=_past(days=2))
    repo.create_session(uid, str(uuid.uuid4()), _past(days=2))  # legacy row, no refresh expiry
    assert repo.cleanup_expired() == 2
    from flexkit.models.session import UserSession
    with http_factory.session() as s:
        assert [r.jti for r in s.query(UserSession).all()] == [live]


def _rotation_fixture(factory):
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(factory)
    uid = _user(factory)
    access, rjti = str(uuid.uuid4()), str(uuid.uuid4())
    later = datetime.now(timezone.utc) + timedelta(days=1)
    repo.create_session(uid, access, later, meta={"refresh_jti": rjti}, refresh_expires_at=later)
    return repo, access, rjti, later


def test_update_access_twice_with_same_old_jti_revokes(http_factory):
    repo, access, rjti, later = _rotation_fixture(http_factory)
    new1, new2 = str(uuid.uuid4()), str(uuid.uuid4())
    assert repo.update_access(rjti, new1, later, str(uuid.uuid4()), later) is True
    assert repo.update_access(rjti, new2, later, str(uuid.uuid4()), later) is False
    assert repo.is_revoked(new1)  # whole session revoked


def test_update_access_lost_race_revokes(http_factory, monkeypatch):
    """A concurrent rotation landing between read and write makes the CAS fail."""
    from flexkit.models.session import UserSession
    from flexkit.repositories.session_repository import SessionRepository
    repo, access, rjti, later = _rotation_fixture(http_factory)
    winner = str(uuid.uuid4())
    real = SessionRepository._live_by_refresh

    def read_then_race(s, jti):
        row = real(s, jti)
        with http_factory.session() as other:  # simulated concurrent winner commits first
            other.query(UserSession).filter(UserSession.jti == access).update({"jti": winner})
        return row

    monkeypatch.setattr(SessionRepository, "_live_by_refresh", staticmethod(read_then_race))
    assert repo.update_access(rjti, str(uuid.uuid4()), later, str(uuid.uuid4()), later) is False
    assert repo.is_revoked(winner)


def test_refresh_past_absolute_cap_401(client, http_factory):
    _user(http_factory)
    tokens = _login(client)
    _set_session(http_factory, created_at=_past(days=31))
    r = _refresh(client, tokens["refresh_token"])
    assert r.status_code == 401
    assert "too old" in r.json()["detail"]


def test_rotated_list_stays_bounded(client, http_factory):
    from flexkit.models.session import UserSession
    _user(http_factory)
    rt = _login(client)["refresh_token"]
    for _ in range(8):
        rt = _refresh(client, rt).json()["refresh_token"]
    with http_factory.session() as s:
        assert len(s.query(UserSession).one().meta["rotated_refresh_jtis"]) == 5


def test_untyped_token_rejected(client, http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from flexkit.auth.jwt_handler import get_secret
    uid = _user(http_factory)
    tok = jwt.encode({"sub": str(uid), "roles": [], "exp": datetime.now(timezone.utc)
                      + timedelta(minutes=30)}, get_secret(), algorithm="HS256")
    assert _me(client, tok).status_code == 401
