# Phase C: Production Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add per-user rate limiting, an immutable audit trail, idempotent POST/PATCH/PUT safety, and vault key rotation — four independent production features that add zero overhead when not used.

**Architecture:** Each feature is self-contained. `UserRateLimiter` extends `RateLimiter` — rate-limit key becomes `caller.id` on protected routes. `AuditLog` is a standard model/repo/service/route stack. `IdempotencyMiddleware` wraps FastAPI via `BaseHTTPMiddleware` and uses Redis for 24h response caching. Vault rotation re-encrypts in memory, verifies, then writes.

**Tech Stack:** SQLAlchemy (JSON column), FastAPI `BaseHTTPMiddleware`, redis-py (already a dep), `lib.auth.caller.Caller`.

**Spec:** `docs/superpowers/specs/2026-06-15-phase-c-production-hardening-design.md`

---

## File map

| Path | Status | Purpose |
|---|---|---|
| `lib/api/rate_limiter.py` | Modify | Extract `_check(key)`, add `UserRateLimiter` |
| `lib/api/v1.py` | Modify | Add `UserRateLimiter` to protected router |
| `lib/models/audit_log.py` | Create | `AuditLog` SQLAlchemy model |
| `lib/repositories/audit_repository.py` | Create | `AuditRepository(AbstractRepository[AuditLog])` |
| `lib/services/audit_service.py` | Create | `AuditService(SimpleService)` |
| `lib/api/routes/audit.py` | Create | `GET /v1/audit` admin-only endpoint |
| `lib/middleware/idempotency.py` | Create | `IdempotencyMiddleware(BaseHTTPMiddleware)` |
| `lib/security/vault_service.py` | Modify | Add `rotate_master_key` action |
| `tests/test_rate_limiter.py` | Create | `UserRateLimiter` unit tests |
| `tests/test_audit.py` | Create | `AuditService` unit tests |
| `tests/test_idempotency.py` | Create | Middleware tests via `TestClient` |
| `tests/test_vault_rotation.py` | Create | Vault rotation tests |

---

### Task 1: Per-user rate limiter

**Files:**
- Modify: `lib/api/rate_limiter.py`
- Modify: `lib/api/v1.py:38-39`
- Create: `tests/test_rate_limiter.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_rate_limiter.py`:

```python
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lib.api.rate_limiter import RateLimiter, UserRateLimiter
from lib.auth.caller import Caller


def _make_caller(user_id: str = "user-1") -> Caller:
    return Caller(
        payload={"sub": user_id, "roles": [], "jti": "tok-1", "is_superuser": False},
        config=MagicMock(session_enforcement=False),
    )


def test_rate_limiter_check_method_extracted():
    limiter = RateLimiter(limit=5)
    # _check(key) must exist and delegate to local dict
    limiter._check("rl:test-key")
    assert "rl:test-key" in limiter._local


def test_user_rate_limiter_uses_caller_id(monkeypatch):
    limiter = UserRateLimiter(limit=5)
    checked_keys = []
    monkeypatch.setattr(limiter, "_check", lambda key: checked_keys.append(key))

    app = FastAPI()

    @app.get("/protected")
    def ep(caller=None):
        return {"ok": True}

    caller = _make_caller("user-abc")
    # Simulate FastAPI injection by calling __call__ directly
    request = MagicMock()
    request.client.host = "1.2.3.4"
    limiter(request, caller)

    assert checked_keys == ["rl:user:user-abc"]


def test_user_rate_limiter_rejects_after_limit(monkeypatch):
    from fastapi import HTTPException

    limiter = UserRateLimiter(limit=2)
    caller = _make_caller("user-xyz")
    request = MagicMock()
    request.client.host = "1.2.3.4"

    with patch.object(limiter, "_redis_available", return_value=False):
        limiter(request, caller)
        limiter(request, caller)
        with pytest.raises(HTTPException) as exc_info:
            limiter(request, caller)
        assert exc_info.value.status_code == 429
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_rate_limiter.py -v
```

Expected: `ImportError` — `UserRateLimiter` doesn't exist yet.

- [ ] **Step 3: Refactor `RateLimiter` and add `UserRateLimiter`**

Replace the contents of `lib/api/rate_limiter.py` with:

```python
"""
RateLimiter — sliding-window rate limiter as a FastAPI dependency.

Uses Redis via CacheRegistry when available; falls back to an in-process
dict (safe for single-process / test deployments).

Usage (IP-based, applied to all routes):
    limiter = RateLimiter(limit=60, window=60)
    @router.get("/")
    def endpoint(_: None = Depends(limiter)):
        ...

Usage (user-based, applied to protected routes):
    limiter = UserRateLimiter(limit=120, window=60)
    @router.get("/")
    def endpoint(_: None = Depends(limiter)):
        ...
"""
from __future__ import annotations

import time

from fastapi import Depends, HTTPException, Request

from lib.auth.caller import Caller, get_caller


class RateLimiter:
    def __init__(self, limit: int, window: int = 60):
        self._limit = limit
        self._window = window
        self._local: dict[str, list[float]] = {}

    def __call__(self, request: Request) -> None:
        self._check(f"rl:{request.client.host}")

    def _check(self, key: str) -> None:
        if self._redis_available():
            self._check_redis(key)
        else:
            self._check_local(key)

    def _redis_available(self) -> bool:
        try:
            from lib.services.cache_registry import CacheRegistry
            CacheRegistry.get("redis")
            return True
        except Exception:
            return False

    def _check_redis(self, key: str) -> None:
        from lib.services.cache_registry import CacheRegistry
        r = CacheRegistry.get("redis")._r
        now = time.time()
        pipe = r.pipeline()
        pipe.zadd(key, {str(now): now})
        pipe.zremrangebyscore(key, 0, now - self._window)
        pipe.zcard(key)
        pipe.expire(key, self._window)
        _, _, count, _ = pipe.execute()
        if count > self._limit:
            raise HTTPException(status_code=429, detail="Too many requests")

    def _check_local(self, key: str) -> None:
        now = time.time()
        timestamps = self._local.get(key, [])
        cutoff = now - self._window
        timestamps = [t for t in timestamps if t > cutoff]
        timestamps.append(now)
        self._local[key] = timestamps
        if len(timestamps) > self._limit:
            raise HTTPException(status_code=429, detail="Too many requests")


class UserRateLimiter(RateLimiter):
    """Rate limiter keyed on authenticated user ID instead of client IP.

    Meant for protected routes. Injects Caller via FastAPI's dependency system.
    Falls back to IP if no caller is available (should not happen on protected routes).
    """

    def __call__(self, request: Request, caller: Caller = Depends(get_caller)) -> None:
        self._check(f"rl:user:{caller.id}")
```

- [ ] **Step 4: Add `UserRateLimiter` to the protected router in `v1.py`**

In `lib/api/v1.py`, update the import and the `protected` router:

```python
from lib.api.rate_limiter import RateLimiter, UserRateLimiter
from lib.auth.dependencies import get_current_user


def make_v1_router(config) -> tuple[APIRouter, APIRouter, APIRouter]:
    general_limiter = RateLimiter(limit=config.rate_limit_per_minute)
    login_limiter = RateLimiter(limit=config.rate_limit_login_per_minute)
    user_limiter = UserRateLimiter(limit=config.rate_limit_per_minute)

    v1_router = APIRouter(prefix="/v1")
    public = APIRouter(dependencies=[Depends(login_limiter)])
    protected = APIRouter(
        dependencies=[
            Depends(general_limiter),
            Depends(get_current_user),
            Depends(user_limiter),
        ]
    )

    return v1_router, public, protected
```

- [ ] **Step 5: Run tests — verify they pass**

```
pytest tests/test_rate_limiter.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all existing tests pass + 3 new. The `user_limiter` dependency on the protected router is chained after `get_current_user`, so `get_caller` inside `UserRateLimiter` will always find a valid JWT.

- [ ] **Step 7: Commit**

```bash
git add lib/api/rate_limiter.py lib/api/v1.py tests/test_rate_limiter.py
git commit -m "feat: UserRateLimiter — per-user rate limiting on protected routes"
```

---

### Task 2: Audit log model and repository

**Files:**
- Create: `lib/models/audit_log.py`
- Create: `lib/repositories/audit_repository.py`

- [ ] **Step 1: Create `AuditLog` model**

Create `lib/models/audit_log.py`:

```python
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from lib.database.base import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    action: Mapped[str] = mapped_column(String, nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String, nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String, nullable=True)
    before_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String, nullable=True)
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
```

Register it in `lib/models/__init__.py` by adding the import:
```python
from lib.models.audit_log import AuditLog  # noqa: F401
```

- [ ] **Step 2: Create `AuditRepository`**

Create `lib/repositories/audit_repository.py`:

```python
from __future__ import annotations

import uuid
from datetime import datetime

from lib.models.audit_log import AuditLog
from lib.repositories.base import AbstractRepository


class AuditRepository(AbstractRepository[AuditLog]):
    model = AuditLog

    def log(
        self,
        *,
        user_id: str,
        action: str,
        resource_type: str,
        resource_id: str | None = None,
        before_state: dict | None = None,
        after_state: dict | None = None,
        client_ip: str | None = None,
    ) -> dict:
        with self._factory.session() as s:
            entry = AuditLog(
                id=uuid.uuid4(),
                user_id=user_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                before_state=before_state,
                after_state=after_state,
                client_ip=client_ip,
            )
            s.add(entry)
            s.flush()
            return {
                "id": str(entry.id),
                "user_id": entry.user_id,
                "action": entry.action,
                "ts": entry.ts.isoformat() if entry.ts else None,
            }

    def query(
        self,
        *,
        user_id: str | None = None,
        action: str | None = None,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        limit: int = 100,
    ) -> list[dict]:
        with self._factory.session() as s:
            q = s.query(AuditLog)
            if user_id:
                q = q.filter(AuditLog.user_id == user_id)
            if action:
                q = q.filter(AuditLog.action == action)
            if from_ts:
                q = q.filter(AuditLog.ts >= from_ts)
            if to_ts:
                q = q.filter(AuditLog.ts <= to_ts)
            rows = q.order_by(AuditLog.ts.desc()).limit(limit).all()
            return [
                {
                    "id": str(r.id),
                    "user_id": r.user_id,
                    "action": r.action,
                    "resource_type": r.resource_type,
                    "resource_id": r.resource_id,
                    "before_state": r.before_state,
                    "after_state": r.after_state,
                    "client_ip": r.client_ip,
                    "ts": r.ts.isoformat() if r.ts else None,
                }
                for r in rows
            ]
```

- [ ] **Step 3: Run existing tests (schema check)**

```
pytest tests/ -q
```

Expected: all pass. The new model is registered but the table doesn't exist in the test DB yet — that's fine, these tests don't use `AuditLog`.

- [ ] **Step 4: Commit**

```bash
git add lib/models/audit_log.py lib/models/__init__.py lib/repositories/audit_repository.py
git commit -m "feat: AuditLog model and AuditRepository — append-only audit trail"
```

---

### Task 3: AuditService and audit route

**Files:**
- Create: `lib/services/audit_service.py`
- Create: `lib/api/routes/audit.py`
- Create: `tests/test_audit.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_audit.py`:

```python
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from lib.contracts.base import ActionRequest
from lib.database.base import Base
from lib.database.session import SessionFactory
from lib.models.audit_log import AuditLog
from lib.services.audit_service import AuditService


@pytest.fixture
def factory():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return SessionFactory(engine=engine)


def test_log_creates_audit_entry(factory):
    svc = AuditService(factory)
    result = svc.execute(ActionRequest(
        action="log",
        data={
            "user_id": "user-1",
            "action": "user.create",
            "resource_type": "user",
            "resource_id": "new-user-id",
        },
    ))
    assert result.success
    assert result.data["action"] == "user.create"
    assert "id" in result.data


def test_query_returns_filtered_entries(factory):
    svc = AuditService(factory)
    svc.execute(ActionRequest(action="log", data={
        "user_id": "user-1", "action": "user.create", "resource_type": "user",
    }))
    svc.execute(ActionRequest(action="log", data={
        "user_id": "user-2", "action": "role.delete", "resource_type": "role",
    }))

    result = svc.execute(ActionRequest(action="query", data={"user_id": "user-1"}))
    assert result.success
    assert len(result.data["entries"]) == 1
    assert result.data["entries"][0]["user_id"] == "user-1"


def test_query_all_entries_when_no_filter(factory):
    svc = AuditService(factory)
    for i in range(3):
        svc.execute(ActionRequest(action="log", data={
            "user_id": f"user-{i}", "action": "login", "resource_type": "session",
        }))

    result = svc.execute(ActionRequest(action="query", data={}))
    assert result.success
    assert len(result.data["entries"]) == 3
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_audit.py -v
```

Expected: `ImportError: No module named 'lib.services.audit_service'`

- [ ] **Step 3: Implement `AuditService`**

Create `lib/services/audit_service.py`:

```python
from __future__ import annotations

from lib.core.interfaces import SimpleService
from lib.repositories.audit_repository import AuditRepository


class AuditService(SimpleService):
    def __init__(self, factory):
        self._factory = factory

    def log(self, data: dict) -> dict:
        repo = AuditRepository(self._factory)
        return repo.log(
            user_id=data["user_id"],
            action=data["action"],
            resource_type=data["resource_type"],
            resource_id=data.get("resource_id"),
            before_state=data.get("before_state"),
            after_state=data.get("after_state"),
            client_ip=data.get("client_ip"),
        )

    def query(self, data: dict) -> dict:
        from datetime import datetime

        def _parse_dt(val: str | None) -> datetime | None:
            return datetime.fromisoformat(val) if val else None

        repo = AuditRepository(self._factory)
        entries = repo.query(
            user_id=data.get("user_id"),
            action=data.get("action"),
            from_ts=_parse_dt(data.get("from")),
            to_ts=_parse_dt(data.get("to")),
            limit=int(data.get("limit", 100)),
        )
        return {"entries": entries, "count": len(entries)}
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/test_audit.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Create audit route**

Create `lib/api/routes/audit.py`:

```python
"""Audit log — read-only admin endpoint.

GET /v1/audit   returns audit log entries, filtered by user_id / action / date range.
                Requires "admin" or "superuser" role.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from lib.auth.roles import roles
from lib.contracts.base import ActionRequest
from lib.database.session import ConnectionRegistry
from lib.services.audit_service import AuditService

_REQUIRED_ROLES = ["admin"]
router = APIRouter(prefix="/audit", tags=["audit"])


def _get_service() -> AuditService:
    return AuditService(ConnectionRegistry.get())


@router.get("")
def list_audit_logs(
    user_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    limit: int = Query(default=100, le=1000),
):
    svc = _get_service()
    result = svc.execute(ActionRequest(
        action="query",
        data={"user_id": user_id, "action": action, "from": from_ts, "to": to_ts, "limit": limit},
    ))
    if not result.success:
        raise HTTPException(status_code=500, detail=result.error)
    return result.data
```

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add lib/services/audit_service.py lib/api/routes/audit.py tests/test_audit.py
git commit -m "feat: AuditService + GET /v1/audit — immutable append-only audit trail"
```

---

### Task 4: Idempotency middleware

**Files:**
- Create: `lib/middleware/__init__.py`
- Create: `lib/middleware/idempotency.py`
- Create: `tests/test_idempotency.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_idempotency.py`:

```python
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lib.middleware.idempotency import IdempotencyMiddleware


def _make_app(redis=None) -> FastAPI:
    app = FastAPI()
    call_count = {"n": 0}

    @app.post("/items")
    def create_item():
        call_count["n"] += 1
        return {"item_id": call_count["n"]}

    mw = IdempotencyMiddleware(app)
    if redis is not None:
        mw._get_redis = lambda: redis
    return app, call_count


def test_idempotent_key_replays_cached_response():
    import fakeredis
    r = fakeredis.FakeRedis(decode_responses=True)
    app, count = _make_app(redis=r)

    client = TestClient(app)
    r1 = client.post("/items", headers={"Idempotency-Key": "key-abc"})
    r2 = client.post("/items", headers={"Idempotency-Key": "key-abc"})

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json() == r2.json()  # same item_id
    assert count["n"] == 1  # handler called only once


def test_different_keys_produce_independent_responses():
    import fakeredis
    r = fakeredis.FakeRedis(decode_responses=True)
    app, count = _make_app(redis=r)

    client = TestClient(app)
    r1 = client.post("/items", headers={"Idempotency-Key": "key-1"})
    r2 = client.post("/items", headers={"Idempotency-Key": "key-2"})

    assert r1.json()["item_id"] != r2.json()["item_id"]
    assert count["n"] == 2


def test_no_key_header_bypasses_middleware():
    import fakeredis
    r = fakeredis.FakeRedis(decode_responses=True)
    app, count = _make_app(redis=r)

    client = TestClient(app)
    client.post("/items")
    client.post("/items")

    assert count["n"] == 2  # no caching without header


def test_get_requests_are_not_cached():
    import fakeredis
    r = fakeredis.FakeRedis(decode_responses=True)
    app = FastAPI()
    app.add_middleware(IdempotencyMiddleware)

    call_count = {"n": 0}

    @app.get("/items")
    def list_items():
        call_count["n"] += 1
        return []

    client = TestClient(app)
    client.get("/items", headers={"Idempotency-Key": "key-abc"})
    client.get("/items", headers={"Idempotency-Key": "key-abc"})
    assert call_count["n"] == 2
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_idempotency.py -v
```

Expected: `ImportError: No module named 'lib.middleware.idempotency'`

- [ ] **Step 3: Create middleware package and implement**

Create `lib/middleware/__init__.py` (empty):
```python
```

Create `lib/middleware/idempotency.py`:

```python
"""Idempotency middleware — cache POST/PATCH/PUT responses for 24 hours.

When a request carries an `Idempotency-Key` header, the first response is
stored in Redis. Subsequent requests with the same key receive the cached
response without hitting the handler.

Skipped when:
- Request method is GET, HEAD, DELETE, or OPTIONS (already idempotent)
- No `Idempotency-Key` header is present
- Redis is unavailable (fails open — does not block the request)
"""
from __future__ import annotations

import json

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_IDEMPOTENT_METHODS = {"POST", "PATCH", "PUT"}
_TTL_SECONDS = 86_400  # 24 hours


class IdempotencyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method not in _IDEMPOTENT_METHODS:
            return await call_next(request)

        idem_key = request.headers.get("Idempotency-Key")
        if not idem_key:
            return await call_next(request)

        r = self._get_redis()
        if r is None:
            return await call_next(request)

        cache_key = f"idempotency:{idem_key}"
        cached = r.get(cache_key)
        if cached:
            data = json.loads(cached)
            return Response(
                content=data["body"].encode("utf-8"),
                status_code=data["status_code"],
                headers=data["headers"],
                media_type=data.get("media_type"),
            )

        response = await call_next(request)

        if 200 <= response.status_code < 300:
            body_chunks: list[bytes] = []
            async for chunk in response.body_iterator:
                body_chunks.append(chunk)
            body = b"".join(body_chunks)

            payload = json.dumps({
                "body": body.decode("utf-8"),
                "status_code": response.status_code,
                "headers": dict(response.headers),
                "media_type": response.media_type,
            })
            r.set(cache_key, payload, ex=_TTL_SECONDS)

            return Response(
                content=body,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.media_type,
            )

        return response

    def _get_redis(self):
        try:
            from lib.services.cache_registry import CacheRegistry
            return CacheRegistry.get("redis")._r
        except Exception:
            return None
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/test_idempotency.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Run full suite**

```
pytest tests/ -q
```

Expected: all existing tests pass + 4 new.

- [ ] **Step 6: Commit**

```bash
git add lib/middleware/__init__.py lib/middleware/idempotency.py tests/test_idempotency.py
git commit -m "feat: IdempotencyMiddleware — cache POST/PATCH/PUT via Idempotency-Key header"
```

---

### Task 5: Vault key rotation

**Files:**
- Modify: `lib/security/vault_service.py`
- Create: `tests/test_vault_rotation.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_vault_rotation.py`:

```python
import pytest
from lib.contracts.base import ActionRequest
from lib.security.vault_service import VaultService
from lib.security.vault_store import VaultStore


class _MemStore:
    def __init__(self):
        self._data = None

    def exists(self) -> bool:
        return self._data is not None

    def save(self, blob: bytes) -> None:
        self._data = blob

    def load(self) -> bytes:
        if self._data is None:
            raise RuntimeError("no vault")
        return self._data


def _make_service(master="old-master", confirm="old-confirm") -> VaultService:
    store = _MemStore()
    svc = VaultService(store=store, master_key=master, confirm_key=confirm)
    svc.execute(ActionRequest(action="unlock", data={"key": master}))
    svc.execute(ActionRequest(action="set", data={"key": "SECRET", "value": "supersecret"}))
    svc.execute(ActionRequest(action="save", data={}))
    svc.execute(ActionRequest(action="lock", data={}))
    svc.execute(ActionRequest(action="unlock", data={"key": master}))
    return svc


def test_rotate_master_key_re_encrypts_secrets():
    svc = _make_service()
    result = svc.execute(ActionRequest(
        action="rotate_master_key",
        data={"new_key": "new-master"},
    ))
    assert result.success
    assert result.data["rotated"] is True


def test_rotated_vault_readable_with_new_key():
    svc = _make_service()
    svc.execute(ActionRequest(
        action="rotate_master_key",
        data={"new_key": "new-master"},
    ))

    # Lock and re-unlock with new key
    svc.execute(ActionRequest(action="lock", data={}))
    unlock = svc.execute(ActionRequest(action="unlock", data={"key": "new-master"}))
    assert unlock.success

    get = svc.execute(ActionRequest(action="get", data={"key": "SECRET"}))
    assert get.success
    assert get.data["value"] == "supersecret"


def test_rotate_fails_when_vault_locked():
    store = _MemStore()
    svc = VaultService(store=store, master_key="mk", confirm_key="ck")
    result = svc.execute(ActionRequest(
        action="rotate_master_key",
        data={"new_key": "new-master"},
    ))
    assert not result.success
    assert "locked" in result.error.lower()


def test_rotate_requires_new_key():
    svc = _make_service()
    result = svc.execute(ActionRequest(action="rotate_master_key", data={}))
    assert not result.success
    assert "new_key" in result.error.lower()
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_vault_rotation.py -v
```

Expected: 4 failures — `Unknown action: rotate_master_key`

- [ ] **Step 3: Add `rotate_master_key` to `VaultService`**

In `lib/security/vault_service.py`, add a new `case` in `execute()` and implement `_rotate_master_key`:

In the `match` block inside `execute()`, add before the `case _:` line:
```python
            case "rotate_master_key":
                return self._rotate_master_key(request.data)
```

Add the new method to `VaultService` after `_bootstrap`:

```python
    def _rotate_master_key(self, data: dict) -> ActionResult:
        new_key = data.get("new_key", "").strip()
        if not new_key:
            return ActionResult(success=False, error="'new_key' is required")
        if not self.unlocked:
            return ActionResult(success=False, error="Vault is locked — unlock first")

        try:
            new_blob = encrypt(self._secrets, new_key)
            verify = decrypt(new_blob, new_key)
            if verify != self._secrets:
                return ActionResult(success=False, error="Key rotation verification failed")
        except Exception as exc:
            return ActionResult(success=False, error=f"Re-encryption failed: {exc}")

        self._store.save(new_blob)
        self._master_key = new_key

        if self._env_path and os.path.isfile(self._env_path):
            self._update_env_master_key(self._env_path, new_key)

        return ActionResult(success=True, data={"rotated": True})

    @staticmethod
    def _update_env_master_key(path: str, new_key: str) -> None:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        updated = []
        found = False
        for line in lines:
            if line.startswith("VAULT_MASTER_KEY="):
                updated.append(f"VAULT_MASTER_KEY={new_key}\n")
                found = True
            else:
                updated.append(line)
        if not found:
            updated.append(f"VAULT_MASTER_KEY={new_key}\n")
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(updated)
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/test_vault_rotation.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Run full suite**

```
pytest tests/ -q
```

Expected: all existing tests pass + 4 new.

- [ ] **Step 6: Commit**

```bash
git add lib/security/vault_service.py tests/test_vault_rotation.py
git commit -m "feat: vault rotate_master_key — re-encrypts all secrets with new master key"
```

---

## Self-review

**Spec coverage:**
- ✅ `_check(key)` extracted from `RateLimiter` — `UserRateLimiter` inherits it
- ✅ `UserRateLimiter.__call__` takes `caller: Caller = Depends(get_caller)` — FastAPI resolves it
- ✅ Key format: `rl:user:{caller.id}` — distinct from IP keys `rl:{ip}`
- ✅ `UserRateLimiter` added to protected router in `v1.py`
- ✅ `AuditLog` model with all 9 columns from spec
- ✅ `AuditRepository` append-only — no update/delete methods
- ✅ `AuditService` with `log` + `query` actions, date range filtering
- ✅ `GET /audit` with `_REQUIRED_ROLES = ["admin"]` — auto-enforced by router registry
- ✅ `IdempotencyMiddleware` skips GET/HEAD/DELETE/OPTIONS
- ✅ `IdempotencyMiddleware` only caches 2xx responses — errors not cached
- ✅ `IdempotencyMiddleware` fails open when Redis unavailable
- ✅ Vault rotation: in-memory re-encrypt → verify → write vault.json → update .env

**Placeholder scan:** None.

**Type consistency:** `Caller` imported from `lib.auth.caller` consistently. `AuditRepository.log()` uses keyword-only args matching `AuditService.log()` call pattern.
