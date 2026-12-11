"""A token's `sub` must match the user id of the live session its jti points to."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from flexkit.auth.jwt_handler import create_token


@pytest.fixture
def client(http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    import flexkit.api.routes.ws as ws_module
    import flexkit.models  # noqa: F401
    from flexkit.api.router_registry import mount_routes
    from flexkit.api.websocket.manager import ConnectionManager
    from flexkit.config.settings import AppConfig
    ws_module.set_manager(ConnectionManager())
    app = FastAPI()
    mount_routes(app, AppConfig(rate_limit_per_minute=10000, rate_limit_login_per_minute=10000))
    app.include_router(ws_module.ws_router, prefix="/ws")
    return TestClient(app)


def _user(factory, name, superuser=False):
    from flexkit.models.user import User
    from flexkit.security.password import hash_password
    ph, salt = hash_password("pass123")
    with factory.session() as s:
        user = User(username=name, email=f"{name}@t.com", password_hash=ph, salt=salt,
                    is_superuser=superuser)
        s.add(user)
        s.flush()
        return str(user.id)


def _session_jti(client, name):
    r = client.post("/v1/auth/login", data={"username": name, "password": "pass123"})
    assert r.status_code == 200
    import jwt
    return jwt.decode(r.json()["access_token"], options={"verify_signature": False})["jti"]


def _me(client, token):
    return client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_forged_sub_with_foreign_live_jti_rejected(client, http_factory):
    _user(http_factory, "victim")
    admin_id = _user(http_factory, "boss", superuser=True)
    jti = _session_jti(client, "victim")
    forged = create_token({"sub": admin_id, "roles": ["admin"], "is_superuser": True, "jti": jti})
    r = _me(client, forged)
    assert r.status_code == 401
    assert r.json()["detail"] == "Session revoked or expired"


def test_matching_sub_and_session_accepted(client, http_factory):
    uid = _user(http_factory, "alice")
    jti = _session_jti(client, "alice")
    assert _me(client, create_token({"sub": uid, "roles": [], "jti": jti})).status_code == 200


def test_ws_forged_sub_rejected(client, http_factory):
    _user(http_factory, "victim")
    admin_id = _user(http_factory, "boss", superuser=True)
    jti = _session_jti(client, "victim")
    forged = create_token({"sub": admin_id, "roles": ["admin"], "jti": jti})
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws/user:{admin_id}", subprotocols=["bearer", forged]) as ws:
            ws.receive_json()
    assert exc.value.code == 4001


def test_token_role_claims_ignored_roles_come_from_db(client, http_factory):
    uid = _user(http_factory, "plain")
    jti = _session_jti(client, "plain")
    forged = create_token({"sub": uid, "roles": ["admin"], "is_superuser": True, "jti": jti})
    r = client.get("/v1/users", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 403


def test_deactivated_user_token_rejected(client, http_factory):
    from flexkit.models.user import User
    uid = _user(http_factory, "gone")
    jti = _session_jti(client, "gone")
    with http_factory.session() as s:
        s.get(User, __import__("uuid").UUID(uid)).is_active = False
    token = create_token({"sub": uid, "jti": jti})
    assert _me(client, token).status_code == 401


def _live_state(factory, user_id, jti):
    from flexkit.repositories.session_repository import SessionRepository
    return SessionRepository(factory).live_auth_state(jti, user_id)


def test_live_auth_state_cases(client, http_factory):
    from flexkit.models.user import User
    from flexkit.repositories.session_repository import SessionRepository
    uid, other = _user(http_factory, "carol"), _user(http_factory, "dave")
    jti = _session_jti(client, "carol")
    state = _live_state(http_factory, uid, jti)
    assert state["is_active"] and state["roles"] == [] and state["is_superuser"] is False
    assert _live_state(http_factory, other, jti) is None  # session owned by another user
    assert _live_state(http_factory, uid, "no-such-jti") is None
    with http_factory.session() as s:
        s.get(User, __import__("uuid").UUID(uid)).is_active = False
    assert _live_state(http_factory, uid, jti)["is_active"] is False
    SessionRepository(http_factory).revoke(jti)
    assert _live_state(http_factory, uid, jti) is None  # revoked


def test_build_caller_runs_one_session_scope(client, http_factory, monkeypatch):
    from flexkit.auth.caller import _build_caller
    from flexkit.factory.config import FrameworkConfig
    uid = _user(http_factory, "erin")
    jti = _session_jti(client, "erin")
    calls = []
    real = http_factory.session
    monkeypatch.setattr(http_factory, "session", lambda: (calls.append(1), real())[1])
    _build_caller({"sub": uid, "type": "access", "jti": jti}, FrameworkConfig(session_enforcement=True))
    assert len(calls) == 1
