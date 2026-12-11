"""WebSocket hardening: revocation, room authorization, cleanup, token transport."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from flexkit.auth.jwt_handler import create_token


@pytest.fixture
def ws_manager():
    import flexkit.api.routes.ws as ws_module
    from flexkit.api.websocket.manager import ConnectionManager

    manager = ConnectionManager()
    ws_module.set_manager(manager)
    return manager


@pytest.fixture
def client(ws_manager):
    import flexkit.api.routes.ws as ws_module

    app = FastAPI()
    app.include_router(ws_module.ws_router, prefix="/ws")
    return TestClient(app)


def test_revoked_token_rejected(client, http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from flexkit.models.user import User
    from flexkit.repositories.session_repository import SessionRepository
    from flexkit.security.password import hash_password

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="wsuser", email="ws@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        uid = user.id
    jti = str(uuid.uuid4())
    repo = SessionRepository(http_factory)
    repo.create_session(uid, jti, datetime.now(timezone.utc) + timedelta(minutes=30))
    token = create_token({"sub": str(uid), "roles": [], "jti": jti})

    with client.websocket_connect(f"/ws/user:{uid}", subprotocols=["bearer", token]) as ws:
        assert ws.receive_json()["type"] == "room.joined"  # live session passes

    repo.revoke(jti)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws/user:{uid}", subprotocols=["bearer", token]) as ws:
            ws.receive_json()
    assert exc.value.code == 4001


def test_non_dict_payload_closes_and_cleans_up(client, ws_manager):
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/user:u1", subprotocols=["bearer", token]) as ws:
        ws.receive_json()
        ws.send_json([1, 2, 3])
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1003
    assert ws_manager.room_size("user:u1") == 0


def test_cannot_join_foreign_room(client):
    token = create_token({"sub": "u1", "roles": []})
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/user:u2", subprotocols=["bearer", token]) as ws:
            ws.receive_json()
    assert exc.value.code == 4003


def test_can_join_own_room(client):
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/user:u1", subprotocols=["bearer", token]) as ws:
        assert ws.receive_json()["type"] == "room.joined"


def test_admin_can_join_any_user_room(client):
    token = create_token({"sub": "a1", "roles": ["admin"]})
    with client.websocket_connect("/ws/user:u2", subprotocols=["bearer", token]) as ws:
        assert ws.receive_json()["type"] == "room.joined"


def test_token_via_subprotocol(client):
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/lobby", subprotocols=["bearer", token]) as ws:
        assert ws.receive_json()["payload"]["user"]["id"] == "u1"
        assert ws.accepted_subprotocol == "bearer"


def test_query_token_no_longer_authenticates(client, monkeypatch):
    import flexkit.api.routes.ws as ws_module
    monkeypatch.setattr(ws_module, "FIRST_MESSAGE_AUTH_SECONDS", 0.1)
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect(f"/ws/lobby?token={token}") as ws:
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4001


@pytest.mark.parametrize("inner", [[1], None, "str"])
def test_non_dict_inner_payload_closes_1003(client, ws_manager, inner):
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/user:u1", subprotocols=["bearer", token]) as ws:
        ws.receive_json()
        ws.send_json({"type": "x", "payload": inner})
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1003
    assert ws_manager.room_size("user:u1") == 0


def test_custom_room_policy_denies(client):
    import flexkit.api.routes.ws as ws_module
    ws_module.set_room_policy(lambda room, caller: room == "lobby")
    try:
        token = create_token({"sub": "u1", "roles": []})
        with client.websocket_connect("/ws/lobby", subprotocols=["bearer", token]) as ws:
            assert ws.receive_json()["type"] == "room.joined"
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws/secret", subprotocols=["bearer", token]) as ws:
                ws.receive_json()
        assert exc.value.code == 4003
    finally:
        ws_module.set_room_policy(ws_module._may_join)


def test_open_socket_closed_after_revocation(client, http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    import flexkit.api.routes.ws as ws_module
    monkeypatch.setattr(ws_module, "SESSION_RECHECK_SECONDS", 0.05)
    from flexkit.models.user import User
    from flexkit.repositories.session_repository import SessionRepository
    from flexkit.security.password import hash_password

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="wsrev", email="wsrev@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        uid = user.id
    jti = str(uuid.uuid4())
    repo = SessionRepository(http_factory)
    repo.create_session(uid, jti, datetime.now(timezone.utc) + timedelta(minutes=30))
    token = create_token({"sub": str(uid), "roles": [], "jti": jti})

    with client.websocket_connect(f"/ws/user:{uid}", subprotocols=["bearer", token]) as ws:
        assert ws.receive_json()["type"] == "room.joined"
        repo.revoke(jti)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4001


def test_first_message_auth_ok(client):
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/user:u1") as ws:
        ws.send_json({"type": "auth", "payload": {"token": token}})
        assert ws.receive_json()["type"] == "room.joined"


@pytest.mark.parametrize("frame", [{"type": "auth", "payload": {"token": "garbage"}},
                                   {"type": "hello", "payload": {}}, {"type": "auth"}])
def test_first_message_auth_bad_closes_4001(client, frame):
    with client.websocket_connect("/ws/lobby") as ws:
        ws.send_json(frame)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4001


def test_first_message_auth_timeout(client, monkeypatch):
    import flexkit.api.routes.ws as ws_module
    monkeypatch.setattr(ws_module, "FIRST_MESSAGE_AUTH_SECONDS", 0.05)
    with client.websocket_connect("/ws/lobby") as ws:
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4001


def test_oversized_frame_closes_1009(client):
    import flexkit.api.routes.ws as ws_module
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/room1", subprotocols=["bearer", token]) as a, \
            client.websocket_connect("/ws/room1", subprotocols=["bearer", token]) as b:
        assert a.receive_json()["type"] == "room.joined"
        assert a.receive_json()["type"] == "room.joined"  # b's join
        assert b.receive_json()["type"] == "room.joined"
        a.send_text("x" * (ws_module.MAX_FRAME_BYTES + 1))
        with pytest.raises(WebSocketDisconnect) as exc:
            a.receive_json()
        assert exc.value.code == 1009
        assert b.receive_json()["type"] == "room.left"  # nothing was relayed


def test_auth_check_runs_off_event_loop(client, monkeypatch):
    import threading

    import flexkit.api.routes.ws as ws_module
    real = ws_module._build_caller
    seen = {}

    def spy(*a, **k):
        seen["check"] = threading.get_ident()
        return real(*a, **k)

    real_broadcast = ws_module._manager.broadcast

    async def loop_spy(*a, **k):
        seen["loop"] = threading.get_ident()
        return await real_broadcast(*a, **k)

    monkeypatch.setattr(ws_module, "_build_caller", spy)
    monkeypatch.setattr(ws_module._manager, "broadcast", loop_spy)
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/room1", subprotocols=["bearer", token]) as ws:
        ws.receive_json()
    assert seen["check"] != seen["loop"]


def test_message_flood_closes_1008(client, monkeypatch):
    import flexkit.api.routes.ws as ws_module
    monkeypatch.setattr(ws_module, "MAX_MESSAGES_PER_SECOND", 5)
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/flood", subprotocols=["bearer", token]) as ws:
        ws.receive_json()
        for _ in range(30):
            ws.send_json({"type": "m", "payload": {}})
        with pytest.raises(WebSocketDisconnect) as exc:
            while True:
                ws.receive_json()
        assert exc.value.code == 1008


def test_message_under_limit_not_closed(client):
    token = create_token({"sub": "u1", "roles": []})
    with client.websocket_connect("/ws/calm", subprotocols=["bearer", token]) as ws:
        ws.receive_json()
        for _ in range(5):
            ws.send_json({"type": "m", "payload": {}})
        assert ws.receive_json()["type"] == "m"
