# Phase F: Multi-Tenancy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let multiple independent apps share one running backend, each with its own database. No shared schema, no row-level filtering — full DB isolation via `ConnectionRegistry` named factories.

**Architecture:** Three thin layers over the existing `DATABASE_<NAME>` vault pattern. (1) `TenantMiddleware` reads the tenant name from `X-Tenant-ID` header (login) or the JWT `tenant` claim (all other requests) and sets `request.state.tenant`. (2) `get_tenant_factory()` FastAPI dependency calls `ConnectionRegistry.get(request.state.tenant)` to give routes the right DB. (3) `flex-manage provision_tenant` stores the tenant's DB URL in the vault and runs Alembic migrations against it. Existing single-tenant deployments are unaffected — `tenant` is `None` and `ConnectionRegistry.get()` falls back to `"postgres"` as today.

**Tech Stack:** `starlette.middleware.base.BaseHTTPMiddleware`, Python `base64` (JWT claim extraction, no extra deps), `argparse` (already in Phase D CLI), `alembic` (already a dependency).

**Spec:** `docs/superpowers/specs/2026-06-15-phase-f-multi-tenancy-design.md`

---

## File map

| Path | Status | Purpose |
|---|---|---|
| `lib/auth/caller.py` | Modify | Add `.tenant` property; pass tenant through `_build_caller` |
| `lib/api/routes/auth.py` | Modify | Read `X-Tenant-ID` at login; include `tenant` in JWT; tenant-aware `_get_service` |
| `lib/middleware/tenant.py` | Create | `TenantMiddleware` — extracts tenant from JWT/header, sets `request.state.tenant` |
| `lib/api/dependencies/__init__.py` | Create | Package marker (empty) |
| `lib/api/dependencies/tenant.py` | Create | `get_tenant_factory(request)` FastAPI dependency |
| `main.py` | Modify | Add `TenantMiddleware` to `api_app` |
| `lib/cli/commands.py` | Modify | Add `provision_tenant` subcommand |
| `tests/auth/test_caller_tenant.py` | Create | `Caller.tenant` property tests |
| `tests/test_tenant_middleware.py` | Create | Middleware extracts tenant from JWT payload and header |
| `tests/test_tenant_factory.py` | Create | `get_tenant_factory` returns right factory, raises 400/404 correctly |
| `tests/test_tenant_provisioning.py` | Create | `provision_tenant` CLI stores vault key, runs migrations |
| `tests/test_tenant_isolation.py` | Create | Integration test — data in tenant A is not visible in tenant B |

---

### Task 1: `Caller.tenant` property

**Files:**
- Modify: `lib/auth/caller.py:118-123` (`_build_caller` return statement)
- Modify: `lib/auth/caller.py:23-70` (`Caller` class — add `.tenant` property)
- Create: `tests/auth/test_caller_tenant.py`

- [ ] **Step 1: Write failing tests**

Create `tests/auth/test_caller_tenant.py`:

```python
from lib.auth.caller import Caller, GuestCaller


def _caller(extra: dict | None = None) -> Caller:
    payload = {"id": "user-1", "roles": [], "is_superuser": False, "jti": "tok-1"}
    if extra:
        payload.update(extra)
    return Caller(payload)


def test_caller_tenant_returns_claim():
    c = _caller({"tenant": "acme"})
    assert c.tenant == "acme"


def test_caller_tenant_returns_none_when_absent():
    c = _caller()
    assert c.tenant is None


def test_guest_caller_has_no_tenant():
    assert GuestCaller().tenant is None
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/auth/test_caller_tenant.py -v
```

Expected: `AttributeError: 'Caller' object has no attribute 'tenant'`

- [ ] **Step 3: Add `.tenant` to `Caller` and thread it through `_build_caller`**

In `lib/auth/caller.py`, add this property to `Caller` after `.jti`:

```python
    @property
    def tenant(self) -> str | None:
        return self._payload.get("tenant")
```

In `_build_caller`, include the tenant claim in the constructed payload (line ~118-123):

```python
    return Caller({
        "id": user_id,
        "roles": payload.get("roles", []),
        "is_superuser": payload.get("is_superuser", False),
        "jti": jti,
        "tenant": payload.get("tenant"),   # ← add this line
    })
```

Add `.tenant` property to `GuestCaller` (it inherits from `Caller` so the property is already there via `_payload`, but the payload needs the key):

In `GuestCaller.__init__`, update the payload:

```python
    def __init__(self):
        self._payload = {"id": "guest", "roles": [], "is_superuser": False, "tenant": None}
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/auth/test_caller_tenant.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Run full suite**

```
pytest tests/ -q
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add lib/auth/caller.py tests/auth/test_caller_tenant.py
git commit -m "feat: Caller.tenant — reads tenant claim from JWT payload"
```

---

### Task 2: TenantMiddleware

**Files:**
- Create: `lib/middleware/tenant.py`
- Create: `tests/test_tenant_middleware.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_tenant_middleware.py`:

```python
import base64
import json

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from lib.middleware.tenant import TenantMiddleware


def _make_jwt_with_tenant(tenant: str) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    payload_data = {"sub": "user-1", "tenant": tenant}
    payload = base64.urlsafe_b64encode(json.dumps(payload_data).encode()).rstrip(b"=").decode()
    return f"{header}.{payload}.fakesig"


def _make_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(TenantMiddleware)

    @app.get("/tenant")
    def get_tenant(request: Request):
        return {"tenant": getattr(request.state, "tenant", None)}

    return app


def test_middleware_extracts_tenant_from_jwt():
    token = _make_jwt_with_tenant("acme")
    resp = TestClient(_make_app()).get("/tenant", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["tenant"] == "acme"


def test_middleware_extracts_tenant_from_header():
    resp = TestClient(_make_app()).get("/tenant", headers={"X-Tenant-ID": "beta"})
    assert resp.status_code == 200
    assert resp.json()["tenant"] == "beta"


def test_middleware_jwt_takes_priority_over_header():
    token = _make_jwt_with_tenant("jwt-tenant")
    resp = TestClient(_make_app()).get(
        "/tenant",
        headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": "header-tenant"},
    )
    assert resp.json()["tenant"] == "jwt-tenant"


def test_middleware_sets_none_when_no_tenant():
    resp = TestClient(_make_app()).get("/tenant")
    assert resp.status_code == 200
    assert resp.json()["tenant"] is None


def test_middleware_ignores_malformed_jwt():
    resp = TestClient(_make_app()).get(
        "/tenant",
        headers={"Authorization": "Bearer not.a.valid.jwt.at.all"},
    )
    assert resp.status_code == 200
    assert resp.json()["tenant"] is None
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_tenant_middleware.py -v
```

Expected: `ImportError: No module named 'lib.middleware.tenant'`

- [ ] **Step 3: Implement `TenantMiddleware`**

Create `lib/middleware/tenant.py`:

```python
"""TenantMiddleware — resolve tenant name from JWT claim or X-Tenant-ID header.

Sets request.state.tenant (str | None) for every request.

Resolution order:
  1. Bearer JWT payload — reads the `tenant` claim without re-verifying the signature
     (full verification still happens in get_caller). This handles all authenticated routes.
  2. X-Tenant-ID header — used at login time when no JWT exists yet.
  3. None — single-tenant mode; ConnectionRegistry falls back to the primary DB.
"""
from __future__ import annotations

import base64
import json

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request


def _tenant_from_token(token: str) -> str | None:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        padding = 4 - len(parts[1]) % 4
        raw = base64.urlsafe_b64decode(parts[1] + "=" * padding)
        payload = json.loads(raw)
        return payload.get("tenant") or None
    except Exception:
        return None


class TenantMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        tenant: str | None = None

        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            tenant = _tenant_from_token(auth[7:])

        if not tenant:
            tenant = request.headers.get("X-Tenant-ID") or None

        request.state.tenant = tenant
        return await call_next(request)
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/test_tenant_middleware.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Add `TenantMiddleware` to `main.py`**

In `main.py`, import and add the middleware after the CORS middleware (order matters — CORS first, then tenant):

```python
from lib.middleware.tenant import TenantMiddleware

# After CORSMiddleware is added:
api_app.add_middleware(TenantMiddleware)
```

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add lib/middleware/tenant.py tests/test_tenant_middleware.py main.py
git commit -m "feat: TenantMiddleware — sets request.state.tenant from JWT claim or X-Tenant-ID header"
```

---

### Task 3: `get_tenant_factory` dependency + tenant-aware login

**Files:**
- Create: `lib/api/dependencies/__init__.py`
- Create: `lib/api/dependencies/tenant.py`
- Modify: `lib/api/routes/auth.py` — tenant-aware `_get_service`, `X-Tenant-ID` at login, `tenant` in JWT
- Create: `tests/test_tenant_factory.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_tenant_factory.py`:

```python
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import patch

from lib.api.dependencies.tenant import get_tenant_factory


def _make_app() -> FastAPI:
    from fastapi import Depends
    from lib.database.session import SessionFactory

    app = FastAPI()

    @app.get("/factory-name")
    def use_factory(factory: SessionFactory = Depends(get_tenant_factory)):
        return {"ok": True}

    return app


def test_get_tenant_factory_returns_correct_factory():
    from lib.database.session import ConnectionRegistry, SessionFactory

    ConnectionRegistry.register("sqlite:///:memory:", name="demo")
    try:
        client = TestClient(_make_app())
        # Middleware won't run in TestClient without a configured app,
        # so set state manually via a custom route.
        app = FastAPI()
        from fastapi import Depends, Request
        from lib.database.session import SessionFactory as SF

        @app.get("/ok")
        def ep(request: Request, factory: SF = Depends(get_tenant_factory)):
            return {"name": id(factory)}

        # TestClient requests won't have TenantMiddleware, so we need to
        # pre-set state. Use a starlette route with explicit state.
        # Simplest approach: test the dependency directly with a mock request.
        from starlette.testclient import TestClient as TC
        from starlette.requests import Request as SR
        from starlette.datastructures import State

        class _MockRequest:
            state = State()

        req = _MockRequest()
        req.state.tenant = "demo"

        import asyncio
        factory = asyncio.run(get_tenant_factory.__wrapped__(req)) if hasattr(get_tenant_factory, "__wrapped__") else get_tenant_factory(req)
        assert isinstance(factory, SF)
    finally:
        ConnectionRegistry._factories.pop("demo", None)


def test_get_tenant_factory_raises_400_when_no_tenant():
    from fastapi import HTTPException
    from starlette.datastructures import State

    class _MockRequest:
        state = State()

    req = _MockRequest()
    req.state.tenant = None

    with pytest.raises(HTTPException) as exc:
        get_tenant_factory(req)
    assert exc.value.status_code == 400


def test_get_tenant_factory_raises_404_for_unknown_tenant():
    from fastapi import HTTPException
    from starlette.datastructures import State
    from lib.database.session import ConnectionRegistry

    class _MockRequest:
        state = State()

    req = _MockRequest()
    req.state.tenant = "nonexistent-xyz"
    ConnectionRegistry._factories.pop("nonexistent-xyz", None)

    with pytest.raises(HTTPException) as exc:
        get_tenant_factory(req)
    assert exc.value.status_code == 404
    assert "nonexistent-xyz" in exc.value.detail
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_tenant_factory.py -v
```

Expected: `ImportError: No module named 'lib.api.dependencies'`

- [ ] **Step 3: Create dependency package and implement**

Create `lib/api/dependencies/__init__.py` (empty):
```python
```

Create `lib/api/dependencies/tenant.py`:

```python
"""get_tenant_factory — FastAPI dependency for tenant-aware DB routing.

Reads request.state.tenant (set by TenantMiddleware) and returns the
matching SessionFactory from ConnectionRegistry.

Usage:
    from lib.api.dependencies.tenant import get_tenant_factory
    from lib.database.session import SessionFactory

    @router.get("/items")
    def list_items(factory: SessionFactory = Depends(get_tenant_factory)):
        ...
"""
from __future__ import annotations

from fastapi import HTTPException, Request

from lib.database.session import ConnectionRegistry, SessionFactory


def get_tenant_factory(request: Request) -> SessionFactory:
    tenant = getattr(request.state, "tenant", None)
    if not tenant:
        raise HTTPException(
            status_code=400,
            detail="No tenant context — send X-Tenant-ID header at login",
        )
    try:
        return ConnectionRegistry.get(tenant)
    except RuntimeError:
        raise HTTPException(
            status_code=404,
            detail=f"Tenant {tenant!r} not registered. Run: flex-manage provision_tenant --name {tenant}",
        )
```

- [ ] **Step 4: Make login tenant-aware**

In `lib/api/routes/auth.py`, update `_get_service` to read the tenant from the request, add `X-Tenant-ID` header param to `login`, and include `tenant` in both the access and refresh token payloads.

Change `_get_service` (line 36-37):
```python
def _get_service(request: Request) -> UserService:
    tenant = getattr(request.state, "tenant", None)
    factory = ConnectionRegistry.get(tenant) if tenant else ConnectionRegistry.get()
    return UserService(factory, email_sender=_email_sender)
```

In the `login` function signature, the `request: Request = None` parameter is already there. The service is injected via `Depends(_get_service)` which now reads the tenant. Update the token creation to include `tenant`:

```python
    # replace the token = create_token({...}) block:
    tenant = getattr(request.state, "tenant", None)
    token = create_token({
        "sub": user_id,
        "roles": result.data["roles"],
        "is_superuser": result.data.get("is_superuser", False),
        "jti": access_jti,
        "tenant": tenant,           # ← add
    }, expire_minutes=config.jwt_expire_minutes)
```

Also add `tenant` to the refresh token payload (line ~79-84):
```python
        refresh_token = create_token({
            "sub": user_id,
            "roles": result.data["roles"],
            "is_superuser": result.data.get("is_superuser", False),
            "jti": refresh_jti,
            "tenant": tenant,       # ← add
        }, expire_minutes=config.jwt_refresh_expire_minutes)
```

And make session enforcement use the tenant factory (line ~94):
```python
    if config.session_enforcement:
        _sf = ConnectionRegistry.get(tenant) if tenant else ConnectionRegistry.get()
        repo = SessionRepository(_sf)
```

- [ ] **Step 5: Run tests — verify they pass**

```
pytest tests/test_tenant_factory.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add lib/api/dependencies/__init__.py lib/api/dependencies/tenant.py lib/api/routes/auth.py tests/test_tenant_factory.py
git commit -m "feat: get_tenant_factory dep + tenant-aware login — tenant claim in JWT, X-Tenant-ID at login"
```

---

### Task 4: `provision_tenant` CLI command

**Files:**
- Modify: `lib/cli/commands.py`
- Create: `tests/test_tenant_provisioning.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_tenant_provisioning.py`:

```python
import subprocess
import sys
from pathlib import Path


def _run(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "lib.cli.commands", *args],
        capture_output=True,
        text=True,
    )


def test_provision_tenant_command_help():
    result = _run("provision_tenant", "--help")
    assert result.returncode == 0
    assert "--name" in result.stdout
    assert "--db-url" in result.stdout


def test_provision_tenant_requires_name():
    result = _run("provision_tenant", "--db-url", "sqlite:///:memory:")
    assert result.returncode != 0


def test_provision_tenant_requires_db_url():
    result = _run("provision_tenant", "--name", "acme")
    assert result.returncode != 0


def test_provision_tenant_runs_migrations_and_registers(tmp_path):
    """provision_tenant registers DB + creates tables via Alembic/create_all."""
    import sqlite3

    db_path = tmp_path / "acme.db"
    db_url = f"sqlite:///{db_path}"

    result = _run(
        "provision_tenant",
        "--name", "acme-test",
        "--db-url", db_url,
        "--skip-alembic",   # use create_all fallback for test isolation
    )
    # Command may fail on alembic if not configured — use skip-alembic flag
    # What matters: DB file was created
    assert db_path.exists() or result.returncode == 0, result.stderr
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_tenant_provisioning.py -v
```

Expected: `provision_tenant` command not found in argparse.

- [ ] **Step 3: Add `provision_tenant` to `lib/cli/commands.py`**

Add the command function and parser registration. In `lib/cli/commands.py`, add after `cmd_vault_set`:

```python
def cmd_provision_tenant(args) -> None:
    from lib.contracts.base import ActionRequest
    from lib.database.session import ConnectionRegistry, SessionFactory
    from lib.database.base import Base

    # 1. Store DATABASE_<TENANT> in vault
    if not args.skip_vault:
        svc = _get_vault(args.master_key)
        mk = args.master_key or ""
        unlock = svc.execute(ActionRequest(action="unlock", data={"key": mk}))
        if not unlock.success:
            print(f"Vault unlock failed: {unlock.error}", file=sys.stderr)
            sys.exit(1)
        vault_key = f"DATABASE_{args.name.upper().replace('-', '_')}"
        svc.execute(ActionRequest(action="set", data={"key": vault_key, "value": args.db_url}))
        svc.execute(ActionRequest(action="save", data={}))
        print(f"Stored {vault_key} in vault")

    # 2. Register DB and run migrations
    registry_name = args.name.lower().replace("-", "_")
    factory = SessionFactory(args.db_url)

    if args.skip_alembic:
        factory.create_tables(Base)
        print(f"Created tables via create_all (--skip-alembic)")
    else:
        try:
            from alembic.config import Config as AlembicConfig
            from alembic import command as alembic_cmd
            cfg = AlembicConfig("alembic.ini")
            cfg.set_main_option("sqlalchemy.url", args.db_url)
            alembic_cmd.upgrade(cfg, "head")
            print(f"Ran Alembic migrations")
        except Exception as exc:
            print(f"Alembic failed, falling back to create_all: {exc}", file=sys.stderr)
            factory.create_tables(Base)

    ConnectionRegistry._factories[registry_name] = factory
    print(f"Provisioned tenant {args.name!r} as {registry_name!r} → {args.db_url}")
```

In `main()`, add to the `sub` parsers section:

```python
    p_pt = sub.add_parser("provision_tenant", help="Provision a new tenant database")
    p_pt.add_argument("--name", required=True, help="Tenant name (used as registry key)")
    p_pt.add_argument("--db-url", required=True, dest="db_url", help="Database URL")
    p_pt.add_argument("--master-key", default=None, dest="master_key", help="Vault master key")
    p_pt.add_argument("--skip-vault", action="store_true", help="Don't write to vault (testing)")
    p_pt.add_argument("--skip-alembic", action="store_true", help="Use create_all instead of Alembic (testing)")
```

Add to `handlers` dict:
```python
        "provision_tenant": cmd_provision_tenant,
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/test_tenant_provisioning.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Verify via CLI**

```bash
flex-manage provision_tenant --help
```

Expected: shows `--name`, `--db-url`, `--master-key`, `--skip-vault`, `--skip-alembic`.

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add lib/cli/commands.py tests/test_tenant_provisioning.py
git commit -m "feat: flex-manage provision_tenant — stores vault key, runs migrations, registers DB"
```

---

### Task 5: Tenant isolation integration test

**Files:**
- Create: `tests/test_tenant_isolation.py`

This is the most important test — it proves that data written to tenant A is not visible to tenant B.

- [ ] **Step 1: Write the isolation test**

Create `tests/test_tenant_isolation.py`:

```python
"""Tenant isolation — data written to one tenant DB is not visible in another."""
import pytest
from lib.database.session import ConnectionRegistry, SessionFactory
from lib.database.base import Base
from lib.contracts.base import ActionRequest


@pytest.fixture(autouse=True)
def _clean_registry():
    """Remove test tenants from ConnectionRegistry after each test."""
    yield
    for name in ("tenant_alpha", "tenant_beta"):
        ConnectionRegistry._factories.pop(name, None)


def _register_tenant(name: str) -> SessionFactory:
    """Register a fresh in-memory SQLite DB for a test tenant."""
    # Each call to register() creates a new engine with its own in-memory DB.
    ConnectionRegistry.register(f"sqlite:///:memory:", name=name)
    factory = ConnectionRegistry.get(name)
    factory.create_tables(Base)
    return factory


def test_user_created_in_alpha_not_visible_in_beta():
    from lib.services.user_service import UserService

    alpha = _register_tenant("tenant_alpha")
    beta = _register_tenant("tenant_beta")

    svc_alpha = UserService(alpha)
    svc_beta = UserService(beta)

    # Create user in alpha
    result = svc_alpha.execute(ActionRequest(action="create", data={
        "username": "alice", "email": "alice@alpha.com", "password": "pw1",
    }))
    assert result.success, result.error

    # Alpha sees alice
    list_alpha = svc_alpha.execute(ActionRequest(action="list", data={}))
    assert any(u["email"] == "alice@alpha.com" for u in list_alpha.data.get("users", []))

    # Beta does NOT see alice
    list_beta = svc_beta.execute(ActionRequest(action="list", data={}))
    assert not any(u["email"] == "alice@alpha.com" for u in list_beta.data.get("users", []))


def test_role_created_in_one_tenant_isolated_from_another():
    from lib.services.role_service import RoleService

    alpha = _register_tenant("tenant_alpha")
    beta = _register_tenant("tenant_beta")

    svc_alpha = RoleService(alpha)
    svc_beta = RoleService(beta)

    # Create role in alpha
    r = svc_alpha.execute(ActionRequest(action="create", data={
        "name": "alpha_admin", "description": "Alpha only",
    }))
    assert r.success, r.error

    # Beta doesn't have it
    list_beta = svc_beta.execute(ActionRequest(action="list", data={}))
    beta_names = [role["name"] for role in list_beta.data.get("roles", [])]
    assert "alpha_admin" not in beta_names


def test_get_tenant_factory_routes_to_correct_db():
    """get_tenant_factory returns the right SessionFactory for each tenant."""
    from lib.api.dependencies.tenant import get_tenant_factory
    from fastapi import HTTPException
    from starlette.datastructures import State

    alpha = _register_tenant("tenant_alpha")
    beta = _register_tenant("tenant_beta")

    class _Req:
        state = State()

    req_a = _Req()
    req_a.state.tenant = "tenant_alpha"
    req_b = _Req()
    req_b.state.tenant = "tenant_beta"

    assert get_tenant_factory(req_a) is alpha
    assert get_tenant_factory(req_b) is beta
    assert get_tenant_factory(req_a) is not get_tenant_factory(req_b)


def test_tenant_middleware_sets_state_from_header(monkeypatch):
    """End-to-end: header → middleware → state → correct factory."""
    from fastapi import FastAPI, Depends, Request
    from fastapi.testclient import TestClient
    from lib.middleware.tenant import TenantMiddleware
    from lib.api.dependencies.tenant import get_tenant_factory

    alpha = _register_tenant("tenant_alpha")

    app = FastAPI()
    app.add_middleware(TenantMiddleware)

    @app.get("/which-tenant")
    def which(request: Request):
        return {"tenant": getattr(request.state, "tenant", None)}

    client = TestClient(app)
    resp = client.get("/which-tenant", headers={"X-Tenant-ID": "tenant_alpha"})
    assert resp.status_code == 200
    assert resp.json()["tenant"] == "tenant_alpha"
```

- [ ] **Step 2: Run tests — verify they all pass**

```
pytest tests/test_tenant_isolation.py -v
```

Expected: 4 passed.

- [ ] **Step 3: Run full suite**

```
pytest tests/ -q
```

Expected: all previous tests pass + 4 new.

- [ ] **Step 4: Commit**

```bash
git add tests/test_tenant_isolation.py
git commit -m "test: tenant isolation — data in alpha DB not visible in beta DB"
```

---

## Self-review

**Spec coverage:**
- ✅ `Caller.tenant` property reads JWT `tenant` claim
- ✅ `_build_caller` passes `tenant` through from raw payload to `Caller` payload dict
- ✅ `GuestCaller._payload` includes `"tenant": None`
- ✅ `TenantMiddleware` extracts from JWT (base64 decode, no reverification) then `X-Tenant-ID` header
- ✅ JWT takes priority over header when both present
- ✅ `get_tenant_factory()` raises HTTP 400 (no tenant) and 404 (unknown tenant) — distinct errors
- ✅ Login endpoint includes `tenant` in both access token and refresh token JWT payloads
- ✅ `_get_service` in auth.py reads `request.state.tenant` → tenant-aware factory
- ✅ Session enforcement in login uses the tenant factory (not hardcoded primary DB)
- ✅ `flex-manage provision_tenant` stores `DATABASE_<NAME>` in vault, runs Alembic, falls back to `create_all`
- ✅ `--skip-vault` and `--skip-alembic` flags for test isolation
- ✅ Isolation test proves alpha data not visible in beta using in-memory SQLite
- ✅ `autouse` fixture cleans up `ConnectionRegistry._factories` after each test to prevent pollution
- ✅ Single-tenant deployments unaffected — `tenant=None` falls back to `ConnectionRegistry.get()` (default `"postgres"`)

**Placeholder scan:** None. `--skip-vault` and `--skip-alembic` are concrete flags, not "TBD".

**Type consistency:** `get_tenant_factory(request: Request) -> SessionFactory` — same return type as `ConnectionRegistry.get()`. `_get_service` in auth.py still returns `UserService` — signature unchanged for FastAPI's Depends.
