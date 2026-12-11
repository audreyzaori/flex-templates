"""WebSocket endpoint — JWT auth + room lifecycle + generic relay.

Authentication: JWT is sent via `Sec-WebSocket-Protocol: bearer, <JWT>` (browsers cannot
send Authorization headers on upgrade). ?token=<JWT> still works but is deprecated.
If neither is sent, the socket is accepted and the first message must be
{"type": "auth", "payload": {"token": "<JWT>"}} within FIRST_MESSAGE_AUTH_SECONDS.
Invalid or missing tokens are rejected with close code 4001 before the
connection is accepted into any room.

Message contract: all messages (both directions) use the Event shape:
    {"type": "domain.event", "payload": {...}}

The relay loop re-broadcasts every inbound client message to the whole room,
injecting "from": user_id into the payload. Application routes that need
custom dispatch (e.g. a game engine) replace or wrap this loop.
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, Query, WebSocket
from starlette.websockets import WebSocketDisconnect

from flexkit.api.websocket.manager import ConnectionManager
from flexkit.api.websocket.message_rate import MessageRate
from flexkit.auth.caller import Caller, _build_caller, _get_config
from flexkit.auth.jwt_handler import JWTError, decode_token

logger = logging.getLogger(__name__)
_manager: ConnectionManager | None = None
FIRST_MESSAGE_AUTH_SECONDS = 5
MAX_FRAME_BYTES = 64 * 1024  # larger client frames close the socket with 1009
MAX_MESSAGES_PER_SECOND = 20  # per socket; more closes it with 1008
SESSION_RECHECK_SECONDS = 30  # how soon a logout/revocation closes an open socket


def _token_from_subprotocol(ws: WebSocket) -> tuple[str | None, str | None]:
    """Parse `Sec-WebSocket-Protocol: bearer, <jwt>`; returns (token, subprotocol to echo)."""
    parts = [p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",")]
    if len(parts) == 2 and parts[0] == "bearer" and parts[1]:
        return parts[1], "bearer"
    return None, None


def _may_join(room_id: str, caller: Caller) -> bool:
    if not room_id.startswith("user:"):
        return True
    own = f"user:{caller.id}"
    return room_id == own or room_id.startswith(own + ":") or caller.is_superuser or caller.has_role("admin")


_room_policy = _may_join


def set_room_policy(fn) -> None:
    """Replace the room authorization rule: fn(room_id, caller) -> bool. Default keeps `user:` rooms private."""
    global _room_policy
    _room_policy = fn


async def _close_when_revoked(ws: WebSocket, token: str) -> None:
    """Close the socket (4001) once the token's session is revoked, expired or the user deactivated."""
    while True:
        await asyncio.sleep(SESSION_RECHECK_SECONDS)
        try:
            await asyncio.to_thread(_build_caller, decode_token(token), _get_config())
        except (JWTError, HTTPException):
            await ws.close(code=4001)
            return


def set_manager(m: ConnectionManager) -> None:
    """Called once at startup from main.py — injects the shared ConnectionManager."""
    global _manager
    _manager = m


ws_router = APIRouter()


@ws_router.websocket("/{room_id}")
async def ws_endpoint(
    room_id: str,
    ws: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    # 0. Guard — ensure manager is initialized
    if _manager is None:
        await ws.close(code=1011)  # 1011 = Internal Error
        return

    # 1. Authenticate — reject before accepting to avoid unnecessary resource use
    subprotocol = None
    if not token:
        token, subprotocol = _token_from_subprotocol(ws)
    else:
        logger.warning("WebSocket ?token= query auth is deprecated; use Sec-WebSocket-Protocol: bearer, <jwt>")
    accepted = False
    if not token:
        # First-message auth: accept, then require an auth frame before joining any room.
        await ws.accept()
        accepted = True
        try:
            first = await asyncio.wait_for(ws.receive_json(), FIRST_MESSAGE_AUTH_SECONDS)
            token = first["payload"]["token"] if first.get("type") == "auth" else None
        except (asyncio.TimeoutError, json.JSONDecodeError, KeyError, TypeError, AttributeError, WebSocketDisconnect):
            token = None
    if not token:
        await ws.close(code=4001)
        return
    try:
        # sync DB lookup (jti, revocation): keep it off the event loop
        caller = await asyncio.to_thread(_build_caller, decode_token(token), _get_config())
    except (JWTError, HTTPException):
        await ws.close(code=4001)
        return

    # 2. Authorize — `user:<id>[:...]` rooms are private; other rooms follow set_room_policy()
    if not _room_policy(room_id, caller):
        await ws.close(code=4003)
        return

    user = {"id": caller.id, "roles": caller.roles}

    # 3. Join room — accept() happens inside manager.connect()
    await _manager.connect(room_id, ws, subprotocol, accepted=accepted)
    watchdog = asyncio.create_task(_close_when_revoked(ws, token))
    rate = MessageRate(MAX_MESSAGES_PER_SECOND)
    try:
        await _manager.broadcast(room_id, {"type": "room.joined", "payload": {"user": user}})
        # 4. Relay loop — re-broadcasts every client message to the room with sender identity
        while True:
            raw = await ws.receive_text()
            if not rate.allow():
                await ws.close(code=1008)  # 1008 = policy violation
                return
            if len(raw) > MAX_FRAME_BYTES:
                await ws.close(code=1009)  # 1009 = message too big
                return
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue  # ignore malformed frames, keep connection alive
            inner = data.get("payload", {}) if isinstance(data, dict) else None
            if not isinstance(data, dict) or not isinstance(inner, dict):
                await ws.close(code=1003)  # 1003 = unsupported data
                return
            await _manager.broadcast(room_id, {
                "type": data.get("type", "message"),
                "payload": {**inner, "from": user["id"]},
            })
    except WebSocketDisconnect:
        pass
    finally:
        watchdog.cancel()
        _manager.disconnect(room_id, ws)
        await _manager.broadcast(room_id, {"type": "room.left", "payload": {"user": user}})
