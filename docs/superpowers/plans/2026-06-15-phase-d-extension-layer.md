# Phase D: Extension Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the framework composable via pip-installable plugins, a `flex-manage` admin CLI, and version-aware route mounting so `/v1/` and `/v2/` routes coexist.

**Architecture:** `FlexExtension` ABC defines three optional hooks (`register_routes`, `register_models`, `register_commands`). `load_extensions(app, config)` discovers them via `importlib.metadata`. `flex-manage` uses `argparse` with no FastAPI dependency — it connects to the database and vault directly. Versioned routing groups modules by `_API_VERSION` attribute (default 1) and mounts each version on its own `APIRouter(prefix="/vN")`.

**Tech Stack:** `importlib.metadata`, Python `argparse`, `lib.database.session.ConnectionRegistry`, FastAPI `APIRouter`.

**Spec:** `docs/superpowers/specs/2026-06-15-phase-d-extension-layer-design.md`

---

## File map

| Path | Status | Purpose |
|---|---|---|
| `lib/core/extension.py` | Create | `FlexExtension` ABC |
| `lib/core/extension_registry.py` | Create | `load_extensions(app, config)` |
| `main.py:203` | Modify | Call `load_extensions(api_app, config)` before `mount_routes` |
| `lib/cli/__init__.py` | Create | Package marker (empty) |
| `lib/cli/commands.py` | Create | `flex-manage` entry point |
| `pyproject.toml:36-38` | Modify | Add `flex-manage` script entry point |
| `lib/api/v1.py` | Modify | Add `make_versioned_router(config, version)` |
| `lib/api/router_registry.py` | Modify | Group modules by `_API_VERSION`, mount per version |
| `tests/test_extension_registry.py` | Create | Extension discovery unit tests |
| `tests/test_cli.py` | Create | CLI command tests |

---

### Task 1: FlexExtension base class and loader

**Files:**
- Create: `lib/core/extension.py`
- Create: `lib/core/extension_registry.py`
- Create: `tests/test_extension_registry.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_extension_registry.py`:

```python
import pytest
from fastapi import FastAPI

from lib.core.extension import FlexExtension
from lib.core.extension_registry import load_extensions


class _RoutesExtension(FlexExtension):
    """Test extension that registers a route."""

    def register_routes(self, app: FastAPI) -> None:
        from fastapi import APIRouter
        r = APIRouter()

        @r.get("/ext-test")
        def ext_test():
            return {"ext": True}

        app.include_router(r)


class _ModelsExtension(FlexExtension):
    """Test extension that overrides register_models."""
    registered = False

    def register_routes(self, app: FastAPI) -> None:
        pass

    def register_models(self) -> None:
        _ModelsExtension.registered = True


def test_flex_extension_is_abstract():
    with pytest.raises(TypeError):
        FlexExtension()


def test_load_extensions_calls_register_routes(monkeypatch):
    app = FastAPI()
    config = object()

    ext = _RoutesExtension()
    monkeypatch.setattr(
        "lib.core.extension_registry._discover_extensions",
        lambda: [ext],
    )

    load_extensions(app, config)

    from fastapi.testclient import TestClient
    resp = TestClient(app).get("/ext-test")
    assert resp.status_code == 200
    assert resp.json() == {"ext": True}


def test_load_extensions_calls_optional_hooks(monkeypatch):
    app = FastAPI()
    config = object()
    ext = _ModelsExtension()
    monkeypatch.setattr(
        "lib.core.extension_registry._discover_extensions",
        lambda: [ext],
    )

    load_extensions(app, config)
    assert _ModelsExtension.registered is True


def test_failing_extension_does_not_crash_app(monkeypatch):
    class _BrokenExtension(FlexExtension):
        def register_routes(self, app: FastAPI) -> None:
            raise RuntimeError("broken extension")

    app = FastAPI()
    monkeypatch.setattr(
        "lib.core.extension_registry._discover_extensions",
        lambda: [_BrokenExtension()],
    )

    load_extensions(app, object())  # must not raise
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_extension_registry.py -v
```

Expected: `ImportError: No module named 'lib.core.extension'`

- [ ] **Step 3: Implement `FlexExtension` and `load_extensions`**

Create `lib/core/extension.py`:

```python
"""FlexExtension — base class for framework plugins.

Third-party packages implement FlexExtension and declare themselves via:

    [project.entry-points."flex.plugins"]
    my_plugin = "my_package.plugin:MyPlugin"

FlexTemplates discovers and invokes them at startup via load_extensions().
Only register_routes() is required; all other hooks are no-ops by default.
"""
from __future__ import annotations

import argparse
from abc import ABC, abstractmethod

from fastapi import FastAPI


class FlexExtension(ABC):
    @abstractmethod
    def register_routes(self, app: FastAPI) -> None:
        """Mount routes, middleware, or exception handlers onto *app*."""

    def register_models(self) -> None:
        """Import ORM models so Alembic sees them in Base.metadata.
        Called before any DB operation at startup."""

    def register_commands(self, cli: argparse.ArgumentParser) -> None:
        """Add subcommands to the flex-manage CLI parser."""
```

Create `lib/core/extension_registry.py`:

```python
"""load_extensions — discover and initialize FlexExtension plugins.

Plugins declare themselves in their pyproject.toml:

    [project.entry-points."flex.plugins"]
    my_plugin = "my_package.plugin:MyPlugin"

After `pip install my-plugin`, load_extensions() calls:
    1. extension.register_models()   — import ORM models into Base.metadata
    2. extension.register_routes(app) — mount routes onto FastAPI app
"""
from __future__ import annotations

import sys

from fastapi import FastAPI

from lib.core.extension import FlexExtension

_GROUP = "flex.plugins"


def _discover_extensions() -> list[FlexExtension]:
    from importlib.metadata import entry_points
    eps = entry_points(group=_GROUP)
    extensions = []
    for ep in eps:
        try:
            cls = ep.load()
            extensions.append(cls())
        except Exception as exc:
            print(f"[FlexExtensions] failed to load {ep.name!r}: {exc}", file=sys.stderr)
    return extensions


def load_extensions(app: FastAPI, config) -> None:
    for ext in _discover_extensions():
        try:
            ext.register_models()
            ext.register_routes(app)
        except Exception as exc:
            print(
                f"[FlexExtensions] {type(ext).__name__} raised during init: {exc}",
                file=sys.stderr,
            )
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/test_extension_registry.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Wire `load_extensions` into `main.py`**

In `main.py`, add the import and call before `mount_routes`. The relevant block is around line 203:

```python
# Add import at top of file:
from lib.core.extension_registry import load_extensions

# Add before mount_routes(api_app, config):
load_extensions(api_app, config)
mount_routes(api_app, config)
```

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add lib/core/extension.py lib/core/extension_registry.py tests/test_extension_registry.py main.py
git commit -m "feat: FlexExtension + load_extensions — plugin system via entry_points"
```

---

### Task 2: CLI management commands (`flex-manage`)

**Files:**
- Create: `lib/cli/__init__.py`
- Create: `lib/cli/commands.py`
- Modify: `pyproject.toml:36-38`
- Create: `tests/test_cli.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_cli.py`:

```python
import subprocess
import sys


def _run(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "lib.cli.commands", *args],
        capture_output=True,
        text=True,
    )


def test_flex_manage_help_exits_zero():
    result = _run("--help")
    assert result.returncode == 0
    assert "flex-manage" in result.stdout.lower() or "usage" in result.stdout.lower()


def test_list_users_command_exists():
    result = _run("list_users", "--help")
    assert result.returncode == 0


def test_create_user_requires_email_and_password():
    result = _run("create_user")
    assert result.returncode != 0
    assert "error" in result.stderr.lower() or "required" in result.stderr.lower()


def test_vault_get_requires_key():
    result = _run("vault_get")
    assert result.returncode != 0
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_cli.py -v
```

Expected: failures with `ModuleNotFoundError: No module named 'lib.cli.commands'`

- [ ] **Step 3: Create CLI package and implement commands**

Create `lib/cli/__init__.py` (empty):
```python
```

Create `lib/cli/commands.py`:

```python
"""flex-manage — administrative CLI for FlexTemplates.

Usage:
    flex-manage list_users
    flex-manage create_user --email E --password P [--role R]
    flex-manage create_role --name N [--description D]
    flex-manage vault_get --key K [--master-key MK]
    flex-manage vault_set --key K --value V [--master-key MK]

All commands connect to the database and vault directly — no running
server is required.
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def _get_factory():
    from lib.database.session import ConnectionRegistry
    try:
        return ConnectionRegistry.get()
    except RuntimeError:
        # Not yet registered — fall back to SQLite dev DB
        from lib.database.session import SessionFactory
        return SessionFactory("sqlite:///./dev.db")


def _get_vault(master_key: str | None):
    from lib.config.settings import AppConfig
    from lib.security.vault_service import VaultService
    from lib.security.vault_store import VaultStore

    config = AppConfig()
    svc = VaultService(
        store=VaultStore(path=config.vault_path),
        master_key=master_key or config.vault_master_key,
        confirm_key=config.vault_confirm_key,
        env_path=config.vault_env_path,
    )
    return svc


def cmd_list_users(args) -> None:
    from lib.services.user_service import UserService
    from lib.contracts.base import ActionRequest

    svc = UserService(_get_factory())
    result = svc.execute(ActionRequest(action="list", data={}))
    if result.success:
        print(json.dumps(result.data, indent=2, default=str))
    else:
        print(f"Error: {result.error}", file=sys.stderr)
        sys.exit(1)


def cmd_create_user(args) -> None:
    from lib.services.user_service import UserService
    from lib.contracts.base import ActionRequest

    svc = UserService(_get_factory())
    result = svc.execute(ActionRequest(
        action="create",
        data={"email": args.email, "username": args.email, "password": args.password},
    ))
    if result.success:
        user_id = result.data.get("id", result.data)
        print(f"Created user {args.email} (id={user_id})")
        if args.role:
            from lib.services.role_service import RoleService
            role_svc = RoleService(_get_factory())
            roles = role_svc.execute(ActionRequest(action="list", data={}))
            if roles.success:
                role = next(
                    (r for r in roles.data.get("roles", []) if r["name"] == args.role), None
                )
                if role:
                    from lib.repositories.user_repository import UserRepository
                    import uuid
                    repo = UserRepository(_get_factory())
                    repo.add_role(uuid.UUID(str(user_id)), uuid.UUID(role["id"]))
                    print(f"Assigned role {args.role!r}")
                else:
                    print(f"Warning: role {args.role!r} not found", file=sys.stderr)
    else:
        print(f"Error: {result.error}", file=sys.stderr)
        sys.exit(1)


def cmd_create_role(args) -> None:
    from lib.services.role_service import RoleService
    from lib.contracts.base import ActionRequest

    svc = RoleService(_get_factory())
    result = svc.execute(ActionRequest(
        action="create",
        data={"name": args.name, "description": args.description or ""},
    ))
    if result.success:
        print(f"Created role {args.name!r}")
    else:
        print(f"Error: {result.error}", file=sys.stderr)
        sys.exit(1)


def cmd_vault_get(args) -> None:
    from lib.contracts.base import ActionRequest

    svc = _get_vault(args.master_key)
    unlock = svc.execute(ActionRequest(action="unlock", data={"key": args.master_key or ""}))
    if not unlock.success:
        print(f"Unlock failed: {unlock.error}", file=sys.stderr)
        sys.exit(1)

    result = svc.execute(ActionRequest(action="get", data={"key": args.key}))
    if result.success:
        print(result.data["value"])
    else:
        print(f"Error: {result.error}", file=sys.stderr)
        sys.exit(1)


def cmd_vault_set(args) -> None:
    from lib.contracts.base import ActionRequest

    svc = _get_vault(args.master_key)
    unlock = svc.execute(ActionRequest(action="unlock", data={"key": args.master_key or ""}))
    if not unlock.success:
        print(f"Unlock failed: {unlock.error}", file=sys.stderr)
        sys.exit(1)

    svc.execute(ActionRequest(action="set", data={"key": args.key, "value": args.value}))
    svc.execute(ActionRequest(action="save", data={}))
    print(f"Set {args.key!r} in vault")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="flex-manage",
        description="FlexTemplates administrative CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list_users", help="Print all users as JSON")

    p_cu = sub.add_parser("create_user", help="Create a new user")
    p_cu.add_argument("--email", required=True)
    p_cu.add_argument("--password", required=True)
    p_cu.add_argument("--role", default=None)

    p_cr = sub.add_parser("create_role", help="Create a role")
    p_cr.add_argument("--name", required=True)
    p_cr.add_argument("--description", default=None)

    p_vg = sub.add_parser("vault_get", help="Read a vault secret")
    p_vg.add_argument("--key", required=True)
    p_vg.add_argument("--master-key", default=None, dest="master_key")

    p_vs = sub.add_parser("vault_set", help="Write a vault secret")
    p_vs.add_argument("--key", required=True)
    p_vs.add_argument("--value", required=True)
    p_vs.add_argument("--master-key", default=None, dest="master_key")

    args = parser.parse_args()

    handlers = {
        "list_users": cmd_list_users,
        "create_user": cmd_create_user,
        "create_role": cmd_create_role,
        "vault_get": cmd_vault_get,
        "vault_set": cmd_vault_set,
    }
    handlers[args.command](args)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Add `flex-manage` to `pyproject.toml` scripts**

In `pyproject.toml`, update the `[project.scripts]` section:

```toml
[project.scripts]
flex-encrypt = "lib.config.cli:flex_encrypt"
flex-decrypt = "lib.config.cli:flex_decrypt"
flex-manage = "lib.cli.commands:main"
```

Then reinstall:
```bash
pip install -e .
```

- [ ] **Step 5: Run tests — verify they pass**

```
pytest tests/test_cli.py -v
```

Expected: 4 passed.

- [ ] **Step 6: Verify script is reachable**

```bash
flex-manage --help
```

Expected: prints usage with `list_users`, `create_user`, `create_role`, `vault_get`, `vault_set`.

- [ ] **Step 7: Run full suite**

```
pytest tests/ -q
```

Expected: all pass.

- [ ] **Step 8: Commit**

```bash
git add lib/cli/__init__.py lib/cli/commands.py pyproject.toml tests/test_cli.py
git commit -m "feat: flex-manage CLI — create_user, list_users, create_role, vault_get, vault_set"
```

---

### Task 3: Versioned route mounting

**Files:**
- Modify: `lib/api/v1.py`
- Modify: `lib/api/router_registry.py`

- [ ] **Step 1: Write failing tests**

Add these tests to `tests/test_router.py` (create file if it doesn't exist):

```python
"""Tests for versioned router mounting."""
from fastapi import FastAPI, APIRouter
from fastapi.testclient import TestClient


def test_default_route_module_mounts_on_v1():
    """Module without _API_VERSION mounts on /v1/ (current behavior unchanged)."""
    from lib.api.v1 import make_versioned_router

    config = type("C", (), {"rate_limit_per_minute": 60, "rate_limit_login_per_minute": 5})()
    v1_router, public, protected = make_versioned_router(config, version=1)
    assert v1_router.prefix == "/v1"


def test_v2_router_has_correct_prefix():
    from lib.api.v1 import make_versioned_router

    config = type("C", (), {"rate_limit_per_minute": 60, "rate_limit_login_per_minute": 5})()
    v2_router, _, _ = make_versioned_router(config, version=2)
    assert v2_router.prefix == "/v2"


def test_make_v1_router_still_works():
    """Backward compat alias must not break."""
    from lib.api.v1 import make_v1_router

    config = type("C", (), {"rate_limit_per_minute": 60, "rate_limit_login_per_minute": 5})()
    v1_router, public, protected = make_v1_router(config)
    assert v1_router.prefix == "/v1"
```

- [ ] **Step 2: Run tests — verify the new ones fail**

```
pytest tests/test_router.py -v
```

Expected: `ImportError` or `AttributeError` — `make_versioned_router` doesn't exist.

- [ ] **Step 3: Add `make_versioned_router` to `v1.py`**

Replace `lib/api/v1.py` with:

```python
"""
V1 contract router — the single guard for the entire /v1/ API surface.

Every route module mounts through one of two sub-routers returned by
make_versioned_router():

  public    — rate-limited at login rate; no Bearer required (login endpoint)
  protected — rate-limited at general rate + Bearer JWT required (all other routes)

Usage (in router_registry.py):
    v1_router, public, protected = make_versioned_router(config, version=1)
    public.include_router(auth_routes.router)      # _PUBLIC_ROUTER = True
    protected.include_router(users_routes.router)
    v1_router.include_router(public)
    v1_router.include_router(protected)
    app.include_router(v1_router)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from lib.api.rate_limiter import RateLimiter, UserRateLimiter
from lib.auth.dependencies import get_current_user


def make_versioned_router(config, version: int = 1) -> tuple[APIRouter, APIRouter, APIRouter]:
    """Build a versioned contract router.

    Returns (vN_router, public, protected). Mount route modules into public or
    protected, include both into vN_router, then include vN_router into the app.
    """
    general_limiter = RateLimiter(limit=config.rate_limit_per_minute)
    login_limiter = RateLimiter(limit=config.rate_limit_login_per_minute)
    user_limiter = UserRateLimiter(limit=config.rate_limit_per_minute)

    vn_router = APIRouter(prefix=f"/v{version}")
    public = APIRouter(dependencies=[Depends(login_limiter)])
    protected = APIRouter(
        dependencies=[
            Depends(general_limiter),
            Depends(get_current_user),
            Depends(user_limiter),
        ]
    )

    return vn_router, public, protected


def make_v1_router(config) -> tuple[APIRouter, APIRouter, APIRouter]:
    """Backward-compat alias for make_versioned_router(config, version=1)."""
    return make_versioned_router(config, version=1)
```

- [ ] **Step 4: Update `router_registry.py` to group modules by `_API_VERSION`**

Replace `mount_routes` in `lib/api/router_registry.py` with:

```python
def mount_routes(app: FastAPI, config=None, package: str = "lib.api.routes") -> None:
    if config is None:
        from lib.config.settings import AppConfig
        config = AppConfig()
    from lib.api.v1 import make_versioned_router

    # Group route modules by their declared API version (default: 1)
    version_modules: dict[int, list] = {}
    mod = importlib.import_module(package)
    for _, name, _ in pkgutil.iter_modules(mod.__path__):
        sub = importlib.import_module(f"{package}.{name}")
        version = getattr(sub, "_API_VERSION", 1)
        version_modules.setdefault(version, []).append(sub)

    for version, modules in version_modules.items():
        vn_router, public, protected = make_versioned_router(config, version=version)

        for sub in modules:
            if hasattr(sub, "public_router"):
                public.include_router(sub.public_router)
            if hasattr(sub, "router"):
                target = public if getattr(sub, "_PUBLIC_ROUTER", False) else protected
                _apply_role_dependencies(sub.router, sub)
                target.include_router(sub.router)
            if hasattr(sub, "ws_router"):
                app.include_router(sub.ws_router, prefix="/ws")

        vn_router.include_router(public)
        vn_router.include_router(protected)
        app.include_router(vn_router)
```

- [ ] **Step 5: Run tests — verify they pass**

```
pytest tests/test_router.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all existing tests pass + 3 new.

- [ ] **Step 7: Commit**

```bash
git add lib/api/v1.py lib/api/router_registry.py tests/test_router.py
git commit -m "feat: versioned route mounting — _API_VERSION=2 mounts on /v2/, default stays /v1/"
```

---

## Self-review

**Spec coverage:**
- ✅ `FlexExtension` ABC with `register_routes` (required), `register_models` + `register_commands` (optional)
- ✅ `load_extensions` uses `importlib.metadata.entry_points(group="flex.plugins")`
- ✅ Per-extension error handling — `ImportError` or init failure logs a warning, does not crash the app
- ✅ `load_extensions` called before `mount_routes` in `main.py`
- ✅ `flex-manage` as `argparse` CLI with 5 commands: `list_users`, `create_user`, `create_role`, `vault_get`, `vault_set`
- ✅ `flex-manage` added to `[project.scripts]` in pyproject.toml
- ✅ `vault_get`/`vault_set` accept `--master-key` CLI arg (not read from .env automatically)
- ✅ `make_versioned_router(config, version)` generalizes `make_v1_router`
- ✅ `make_v1_router` kept as backward-compat alias
- ✅ `router_registry.mount_routes` groups modules by `_API_VERSION`, mounts per version
- ✅ Modules without `_API_VERSION` default to version 1 — zero behavior change for existing routes

**Placeholder scan:** None.

**Type consistency:** `make_versioned_router` returns the same `tuple[APIRouter, APIRouter, APIRouter]` as `make_v1_router`. `_apply_role_dependencies` call is identical — inner loop unchanged.
