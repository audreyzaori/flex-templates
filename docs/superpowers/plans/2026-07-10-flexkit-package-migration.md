# FlexKit Package Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn flex-templates from a fork-me template into the pip-installable `flexkit` SDK — move `lib/` to `src/flexkit/` as a regular package, fix packaging metadata, parameterize route/view discovery, gate optional dependencies behind extras, and add CI + a tag-driven release workflow.

**Architecture:** One breaking release (3.0.0). The framework moves wholesale to `src/flexkit/` with every `lib.` import mechanically rewritten to `flexkit.`; the repo root (`main.py`, `games/`) becomes the first consumer of the installed package. `mount_routes()` and `FletRouter` gain a `packages`/`views_packages` list so a consumer can add routes/views without a namespace merge. GitHub Actions runs ruff + pytest on a 3.10–3.13 × {ubuntu, windows} matrix, and a tag-triggered workflow builds and releases the wheel.

**Tech Stack:** Python 3.10+, setuptools (src-layout), pytest, ruff, GitHub Actions, FastAPI, SQLAlchemy/Alembic, Flet.

## Global Constraints

- Requires-python floor stays `>=3.10` (`pyproject.toml`).
- No backward-compatibility shim for the old `lib.` import path — one known consumer (this repo), YAGNI per project convention.
- `flet` stays a **core** dependency, not an extra — every current consumer uses the UI layer.
- PyPI/distribution name stays `flex-templates`; the Python import name becomes `flexkit`.
- Docs content (`docs/`, `README.md`, `CLAUDE.md`, `CHANGELOG.md`) is **out of scope** for this plan — tracked separately in `docs/superpowers/plans/2026-07-10-flexkit-docs-todo.md` for the documentation agent. Do not edit those files here except where a task explicitly says to (there are none).
- Every task must leave `pytest tests/ -q` green before its commit. This is a refactor of a working system — no task should merge with the suite red.

## Model Assignment

Tasks are labeled **Haiku**, **Sonnet**, or **Fable** for dispatch. Every step in this plan already has exact code, exact commands, and exact expected output — the design work happened when the plan was written, not when it's executed. That means most tasks are transcription plus bounded, grep/test-guided verification, which Sonnet handles well; Task 1 is trivial enough for Haiku. Only Task 5 stays at Fable: it's the one genuine behavior change in the plan, and it lands in the two most widely-used core files in the framework (`router_registry.py`, `ui/router.py`) — a subtle mistake there has the broadest blast radius of anything here, which justifies the premium tier as risk mitigation even though the code to write is fully specified. If dispatching via subagent-driven-development, pass the label as the requested model for that task's agent.

---

### Task 1: Repo hygiene — untrack build artifacts

**Model:** Haiku

**Files:**
- Modify: `.gitignore`
- Delete (git-tracked, from index only): `dev.db`, `graphify-out/` (208 tracked files)

**Interfaces:**
- Consumes: nothing
- Produces: a clean `git status` baseline for every later task's diffs

- [ ] **Step 1: Add missing ignore rules**

Add these two lines to `.gitignore` (it already has `*.db` and `*.egg-info/`, but `dev.db` and `graphify-out/` were tracked *before* those rules existed, so the rules never took effect on them):

```
graphify-out/
```

(`*.db` already covers `dev.db` once it's untracked — no separate line needed for it.)

- [ ] **Step 2: Untrack the files**

```bash
git rm --cached dev.db
git rm -r --cached graphify-out
```

- [ ] **Step 3: Verify**

```bash
git status --short | head -5
```
Expected: `dev.db` and `graphify-out/` files show as untracked (`??`) or simply vanish from `git status` if `.gitignore` now matches them — no longer show as `M` or staged deletions of tracked content once committed.

- [ ] **Step 4: Commit**

```bash
git add .gitignore
git commit -m "chore: untrack dev.db and graphify-out build artifacts"
```

---

### Task 2: Move lib/ to src/flexkit/ and rewrite imports

**Model:** Sonnet

**Files:**
- Move: `lib/**` → `src/flexkit/**` (git mv, preserves history)
- Modify: every `.py` file under `src/flexkit/`, `tests/`, `main.py`, `run.py` (mechanical text rewrite)

**Interfaces:**
- Consumes: nothing
- Produces: `flexkit.*` as the import root everywhere in code; **no function signatures change in this task** — `mount_routes(package="lib.api.routes")` becomes `mount_routes(package="flexkit.api.routes")` (same parameter name, new default string). This task is a pure rename — the full test suite must stay green throughout.

- [ ] **Step 1: Move the tree**

```bash
mkdir -p src
git mv lib src/flexkit
```

- [ ] **Step 2: Run the mechanical import rewrite**

```bash
python - <<'EOF'
import re
from pathlib import Path

targets = []
targets += list(Path("src/flexkit").rglob("*.py"))
targets += list(Path("tests").rglob("*.py"))
targets += [Path("main.py"), Path("run.py")]

dot_pattern = re.compile(r"\blib\.")
slash_pattern = re.compile(r"\blib/")

changed = 0
for path in targets:
    if not path.exists():
        continue
    text = path.read_text(encoding="utf-8")
    new_text = dot_pattern.sub("flexkit.", text)
    new_text = slash_pattern.sub("flexkit/", new_text)
    if new_text != text:
        path.write_text(new_text, encoding="utf-8")
        changed += 1

print(f"Rewrote {changed} files")
EOF
```

Expected: prints `Rewrote N files` with N in the low-to-mid hundreds (258 files were detected in the original corpus scan; not all contain a `lib.`/`lib/` reference).

- [ ] **Step 3: Verify no leftover references**

```bash
grep -rnE '\blib\.' src/flexkit tests main.py run.py
echo "exit code: $?"
```
Expected: no output lines, `exit code: 1` (grep found nothing). The word-boundary regex does not touch `pathlib.`/`matplotlib.` — those have a word character (`h`) immediately before `lib`, so `\b` never matches there.

- [ ] **Step 4: Fix alembic.ini script_location**

Change `alembic.ini` line 2 from:
```ini
script_location = lib/database/migrations
```
to:
```ini
script_location = src/flexkit/database/migrations
```
(This file is `.ini`, not `.py`, so it was outside the rewrite script's target list — fix it by hand.)

- [ ] **Step 5: Reinstall in editable mode and run the full test suite**

```bash
pip install -e ".[dev]"
pytest tests/ -q
```
Expected: all tests pass (same count as before the move — this task changes zero behavior, only import paths). If pytest reports import errors, they will be `ModuleNotFoundError: No module named 'lib'` from a file the script's target list missed — search for it with `grep -rn "^from lib\.\|^import lib\." .` outside the already-covered directories and fix by hand.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "refactor: move lib/ to src/flexkit/, rewrite all imports

Pure rename — no behavior change. mount_routes()/FletRouter still
take single package strings; their defaults now point at flexkit.*."
```

---

### Task 3: Packaging metadata — src-layout, versioning, public API, py.typed

**Model:** Sonnet

**Files:**
- Modify: `pyproject.toml`
- Create: `src/flexkit/py.typed`
- Modify: `src/flexkit/__init__.py`
- Delete: `pyrightconfig.json.template`
- Test: `tests/test_public_api.py` (new)

**Interfaces:**
- Consumes: `flexkit.contracts.base.{ActionRequest, ActionResult, Event}`, `flexkit.core.interfaces.{IService, SimpleService, StagingService}`, `flexkit.core.events.EventBus`, `flexkit.database.session.{SessionFactory, ConnectionRegistry}`, `flexkit.database.uow.UnitOfWork`, `flexkit.repositories.base.AbstractRepository`, `flexkit.config.settings.AppConfig` — all confirmed to exist at these exact paths with these exact class names after Task 2's move.
- Produces: `flexkit.__version__` (string) and the curated re-export surface other tasks and consumers import from `flexkit` directly.

- [ ] **Step 1: Write the failing public-API test**

Create `tests/test_public_api.py`:
```python
"""flexkit/__init__.py — the curated public re-export surface stays importable.

This is the one file in the migration with no other test touching it:
tests exercise flexkit.core.interfaces.SimpleService etc. directly via
submodule imports, so a typo in the top-level __init__.py re-export list
would otherwise pass the whole suite and only break for an actual consumer.
"""
import flexkit


def test_all_declared_exports_are_present():
    for name in flexkit.__all__:
        assert hasattr(flexkit, name), f"flexkit.{name} is in __all__ but missing"


def test_version_is_the_expected_string():
    assert flexkit.__version__ == "3.0.0"


def test_contracts_are_exported():
    from flexkit.contracts.base import ActionRequest, ActionResult, Event
    assert flexkit.ActionRequest is ActionRequest
    assert flexkit.ActionResult is ActionResult
    assert flexkit.Event is Event


def test_core_service_types_are_exported():
    from flexkit.core.interfaces import IService, SimpleService, StagingService
    assert flexkit.IService is IService
    assert flexkit.SimpleService is SimpleService
    assert flexkit.StagingService is StagingService


def test_event_bus_is_exported():
    from flexkit.core.events import EventBus
    assert flexkit.EventBus is EventBus


def test_database_and_repository_types_are_exported():
    from flexkit.database.session import ConnectionRegistry, SessionFactory
    from flexkit.database.uow import UnitOfWork
    from flexkit.repositories.base import AbstractRepository
    assert flexkit.ConnectionRegistry is ConnectionRegistry
    assert flexkit.SessionFactory is SessionFactory
    assert flexkit.UnitOfWork is UnitOfWork
    assert flexkit.AbstractRepository is AbstractRepository


def test_app_config_is_exported():
    from flexkit.config.settings import AppConfig
    assert flexkit.AppConfig is AppConfig
```

- [ ] **Step 2: Run it to verify it fails**

```bash
pytest tests/test_public_api.py -v
```
Expected: every test FAILS with `AttributeError: module 'flexkit' has no attribute 'ActionRequest'` (or similar) — `src/flexkit/__init__.py` doesn't export any of this yet.

- [ ] **Step 3: Write the curated public API**

Replace the contents of `src/flexkit/__init__.py` (currently empty or near-empty — this repo removed its `lib/__init__.py` for the namespace-package model; this task reintroduces a real one) with:

```python
"""FlexKit — Flet + FastAPI SDK with standardized contracts and DI."""
from flexkit.contracts.base import ActionRequest, ActionResult, Event
from flexkit.core.interfaces import IService, SimpleService, StagingService
from flexkit.core.events import EventBus
from flexkit.database.session import ConnectionRegistry, SessionFactory
from flexkit.database.uow import UnitOfWork
from flexkit.repositories.base import AbstractRepository
from flexkit.config.settings import AppConfig

__version__ = "3.0.0"

__all__ = [
    "__version__",
    "ActionRequest",
    "ActionResult",
    "Event",
    "IService",
    "SimpleService",
    "StagingService",
    "EventBus",
    "ConnectionRegistry",
    "SessionFactory",
    "UnitOfWork",
    "AbstractRepository",
    "AppConfig",
]
```

- [ ] **Step 4: Run it to verify it passes**

```bash
pytest tests/test_public_api.py -v
```
Expected: 7 passed.

- [ ] **Step 5: Add the py.typed marker**

Create an empty file `src/flexkit/py.typed` (zero bytes — its presence is the entire signal to type checkers).

- [ ] **Step 6: Rewrite pyproject.toml**

Replace the full contents of `pyproject.toml` with:

```toml
[project]
name = "flex-templates"
dynamic = ["version"]
description = "Modular Flet + FastAPI SDK with standardized contracts and DI"
readme = "README.md"
requires-python = ">=3.10"
license = { text = "MIT" }

# Runtime dependencies — what the app needs to run.
dependencies = [
    "flet>=0.84",
    "pydantic>=2.0",
    "pydantic-settings>=2.0",
    "cryptography>=42.0",
    "sqlalchemy>=2.0",
    "alembic>=1.12",
    "fastapi>=0.110",
    "uvicorn[standard]>=0.27",
    "bcrypt>=4.0",
    "python-jose[cryptography]>=3.3",
    "python-multipart>=0.0.12",
    "httpx>=0.27",
]

# Optional dependencies — install only what you use:
#   pip install "flex-templates[redis]"      — RedisAdapter, Redis-backed rate limiting
#   pip install "flex-templates[files]"      — FileAdapter (pandas-backed CSV/JSON/Parquet/Excel)
#   pip install "flex-templates[scheduler]"  — TaskScheduler (APScheduler-backed)
#   pip install "flex-templates[all]"        — all of the above
#   pip install "flex-templates[dev]"        — test tooling for contributing to flex-templates itself
[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "fakeredis>=2.20",
    "anyio[trio]>=4.0",
    "ruff>=0.6",
    "build>=1.0",
]
redis = ["redis>=5.0"]
files = ["pandas>=2.0"]
scheduler = ["apscheduler>=3.10"]
all = ["flex-templates[redis,files,scheduler]"]

[project.scripts]
flex-encrypt = "flexkit.config.cli:flex_encrypt"
flex-decrypt = "flexkit.config.cli:flex_decrypt"

[build-system]
requires = ["setuptools>=61.0"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]
include = ["flexkit*"]

[tool.setuptools.package-data]
flexkit = ["py.typed"]

[tool.setuptools.dynamic]
version = { attr = "flexkit.__version__" }

[tool.pytest.ini_options]
testpaths = ["tests"]
filterwarnings = [
    "ignore::DeprecationWarning",
]

[tool.ruff]
target-version = "py310"
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E", "F", "I"]
```

Note what changed from the pre-migration file: `version = "2.1.0"` → `dynamic = ["version"]` (single-sourced from `flexkit.__version__`); `readme` fixed to point at the file that actually exists; `redis`/`pandas`/`apscheduler` moved from `dependencies` into named extras; `ruff`/`build` added to `dev`; entry points repointed to `flexkit.config.cli`; `[tool.setuptools.packages.find]` switched from namespace scanning (`namespaces = true`) to src-layout package discovery; added `package-data` for `py.typed` and `dynamic` version config; added a `[tool.ruff]` section (there was none before); dropped `pythonpath = ["."]` from pytest config (no longer needed — the package is a real editable install, not a `sys.path` hack).

- [ ] **Step 7: Remove the now-obsolete pyright template**

```bash
rm pyrightconfig.json.template
```
It existed solely to help Pylance resolve `lib.*` across the two-root namespace merge. A regular installed package resolves automatically in any standard venv — there is nothing left for it to configure. (The documentation agent's to-do list already flags this file for a decision; this task makes that decision by removing it.)

- [ ] **Step 8: Clean stale build metadata and reinstall**

```bash
rm -rf flex_templates.egg-info build
pip uninstall -y flex-templates
pip install -e ".[dev,all]"
python -c "import flexkit; print(flexkit.__version__)"
```
Expected: prints `3.0.0`.

- [ ] **Step 9: Run the full test suite**

```bash
pytest tests/ -q
```
Expected: all tests pass, including the 7 new `tests/test_public_api.py` tests from Step 1 — this task changes packaging metadata and the public re-export surface, not any internal behavior.

- [ ] **Step 10: Commit**

```bash
git add -A
git commit -m "build: src-layout packaging, single-sourced version, py.typed, public API

flexkit/__init__.py now re-exports the stable surface (contracts,
SimpleService/StagingService, EventBus, SessionFactory/ConnectionRegistry,
UnitOfWork, AbstractRepository, AppConfig). redis/pandas/apscheduler
move to optional extras. pyrightconfig.json.template removed — no
longer needed without the namespace-merge model."
```

---

### Task 4: Lazy-import guards for extras-gated modules

**Model:** Sonnet

**Files:**
- Modify: `src/flexkit/adapters/redis_adapter.py`
- Modify: `src/flexkit/adapters/file_adapter.py`
- Modify: `src/flexkit/tasks/scheduler.py`
- Test: `tests/test_extras_guards.py` (new)

**Interfaces:**
- Consumes: nothing new — same classes, same public methods (`RedisAdapter.__init__`, `FileAdapter.read`, `TaskScheduler.__init__`), signatures unchanged.
- Produces: each raises `ImportError` with a message naming the extra to install, instead of the raw `ModuleNotFoundError` from the third-party package, when that extra isn't installed.

Context: `RedisAdapter.__init__` and `FileAdapter.read` already do their third-party import *inside* the method (lazy by accident, not by design) — only `TaskScheduler` imports `apscheduler` at module level (line 2 of `scheduler.py`), which would break merely *importing* `flexkit.tasks.scheduler` if apscheduler isn't installed. This task makes all three consistently lazy with a clear error, since `flexkit`'s auto-discovery imports every module in a routes/views package at startup regardless of which extras happen to be installed.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_extras_guards.py`:

```python
"""Extras-gated adapters raise a clear ImportError naming the extra, not a bare
ModuleNotFoundError, when their third-party dependency is missing."""
import builtins
import sys

import pytest


def _block_import(monkeypatch, blocked_name: str):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == blocked_name or name.startswith(blocked_name + "."):
            raise ImportError(f"No module named '{blocked_name}'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.delitem(sys.modules, blocked_name, raising=False)


def test_redis_adapter_missing_redis_raises_helpful_error(monkeypatch):
    _block_import(monkeypatch, "redis")
    from flexkit.adapters.redis_adapter import RedisAdapter

    with pytest.raises(ImportError, match=r"flex-templates\[redis\]"):
        RedisAdapter(host="localhost")


def test_file_adapter_missing_pandas_raises_helpful_error(monkeypatch, tmp_path):
    _block_import(monkeypatch, "pandas")
    from flexkit.adapters.file_adapter import FileAdapter

    (tmp_path / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    adapter = FileAdapter(base_path=str(tmp_path))

    with pytest.raises(ImportError, match=r"flex-templates\[files\]"):
        adapter.read({"path": "data.csv"})


def test_scheduler_missing_apscheduler_raises_helpful_error(monkeypatch):
    _block_import(monkeypatch, "apscheduler")
    from flexkit.tasks.scheduler import TaskScheduler

    with pytest.raises(ImportError, match=r"flex-templates\[scheduler\]"):
        TaskScheduler()
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
pytest tests/test_extras_guards.py -v
```
Expected: `test_scheduler_missing_apscheduler_raises_helpful_error` FAILS at import time (module-level `from apscheduler...` blows up before the test body runs, and even if it didn't, the raw error wouldn't match `flex-templates\[scheduler\]`). The redis/file tests FAIL because the current code lets the bare `ModuleNotFoundError` propagate unmodified.

- [ ] **Step 3: Guard RedisAdapter**

In `src/flexkit/adapters/redis_adapter.py`, change:
```python
    def __init__(self, host: str, port: int = 6379, password: str = "", db: int = 0):
        import redis
        self._r = redis.Redis(
```
to:
```python
    def __init__(self, host: str, port: int = 6379, password: str = "", db: int = 0):
        try:
            import redis
        except ImportError as exc:
            raise ImportError(
                "RedisAdapter requires redis-py — install flex-templates[redis]"
            ) from exc
        self._r = redis.Redis(
```

- [ ] **Step 4: Guard FileAdapter**

In `src/flexkit/adapters/file_adapter.py`, change:
```python
    def read(self, data: dict) -> dict:
        import pandas as pd
        path = self._resolve(data["path"])
```
to:
```python
    def read(self, data: dict) -> dict:
        try:
            import pandas as pd
        except ImportError as exc:
            raise ImportError(
                "FileAdapter requires pandas — install flex-templates[files]"
            ) from exc
        path = self._resolve(data["path"])
```

- [ ] **Step 5: Guard TaskScheduler**

In `src/flexkit/tasks/scheduler.py`, change:
```python
"""Background task scheduler powered by APScheduler."""
from apscheduler.schedulers.background import BackgroundScheduler


class TaskScheduler:
    ...
    def __init__(self):
        self._scheduler = BackgroundScheduler()
```
to:
```python
"""Background task scheduler powered by APScheduler."""


class TaskScheduler:
    ...
    def __init__(self):
        try:
            from apscheduler.schedulers.background import BackgroundScheduler
        except ImportError as exc:
            raise ImportError(
                "TaskScheduler requires APScheduler — install flex-templates[scheduler]"
            ) from exc
        self._scheduler = BackgroundScheduler()
```
(Keep the rest of the class docstring and `add_job`/`get_jobs`/`start`/`stop` methods unchanged — only the import moves from module level into `__init__`.)

- [ ] **Step 6: Run the tests to verify they pass**

```bash
pytest tests/test_extras_guards.py -v
```
Expected: 3 passed.

- [ ] **Step 7: Run the full suite**

```bash
pytest tests/ -q
```
Expected: all pass — with `[dev,all]` installed, every extra is present, so existing tests exercising `RedisAdapter`/`FileAdapter`/`TaskScheduler` see no behavior change; only the missing-dependency path is new.

- [ ] **Step 8: Commit**

```bash
git add src/flexkit/adapters/redis_adapter.py src/flexkit/adapters/file_adapter.py src/flexkit/tasks/scheduler.py tests/test_extras_guards.py
git commit -m "feat: helpful ImportError for extras-gated adapters

RedisAdapter, FileAdapter, and TaskScheduler each name their required
extra (flex-templates[redis|files|scheduler]) when the underlying
package is missing, instead of surfacing a bare ModuleNotFoundError.
TaskScheduler's apscheduler import moves from module level to __init__
so importing flexkit.tasks.scheduler no longer requires it installed."
```

---

### Task 5: Parameterized route and view discovery

**Model:** Fable

**Files:**
- Modify: `src/flexkit/api/router_registry.py`
- Modify: `src/flexkit/ui/router.py`
- Modify: `main.py:89` (FletRouter call site)
- Modify: `tests/conftest.py:70` (FletRouter fixture)
- Test: `tests/test_router_registry.py` (new)
- Test: `tests/test_router_multi_package.py` (new)
- Create fixtures: `tests/fixtures/routes_base/__init__.py`, `tests/fixtures/routes_base/ping.py`, `tests/fixtures/routes_override/__init__.py`, `tests/fixtures/routes_override/ping.py`, `tests/fixtures/views_base/__init__.py`, `tests/fixtures/views_base/dash.py`, `tests/fixtures/views_override/__init__.py`, `tests/fixtures/views_override/dash.py`

**Interfaces:**
- Consumes: `flexkit.auth.caller.{Caller, get_caller}`, `flexkit.api.v1.make_v1_router`, `flexkit.services.navigation_service.NavigationService`, `flexkit.contracts.base.ActionRequest` — all unchanged from Task 2.
- Produces: `mount_routes(app, config=None, packages: list[str] | None = None)` — was `package: str = "lib.api.routes"` (now `flexkit.api.routes` after Task 2), becomes a list defaulting to `["flexkit.api.routes"]`. `FletRouter.__init__(navigation_service, views_packages: list[str] | None = None)` — was `views_package: str = "flex_app.views"`, becomes a list defaulting to `["flexkit.views"]`. Both: **later entries in the list override earlier ones when the same module name appears in more than one package**, and a startup print logs which module was overridden by which package.

This is the one behavior change in the whole migration — everything else is a rename or a packaging fix.

- [ ] **Step 1: Write the failing router_registry tests**

Create `tests/fixtures/routes_base/__init__.py` (empty file).

Create `tests/fixtures/routes_base/ping.py`:
```python
"""Test-only route module for discovery tests — the 'base' package."""
from fastapi import APIRouter

_PUBLIC_ROUTER = True
router = APIRouter()


@router.get("/ping")
def ping():
    return {"source": "base"}
```

Create `tests/fixtures/routes_override/__init__.py` (empty file).

Create `tests/fixtures/routes_override/ping.py`:
```python
"""Test-only route module for discovery tests — the 'override' package.

Same module name (ping) as tests/fixtures/routes_base/ping.py — used to
prove that a later-listed package overrides an earlier one's same-named
route module.
"""
from fastapi import APIRouter

_PUBLIC_ROUTER = True
router = APIRouter()


@router.get("/ping")
def ping():
    return {"source": "override"}
```

Create `tests/test_router_registry.py`:
```python
"""mount_routes(packages=[...]) — multi-package discovery and override behavior."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from flexkit.api.router_registry import mount_routes
from flexkit.config.settings import AppConfig


def _client(packages):
    app = FastAPI()
    mount_routes(app, AppConfig(), packages=packages)
    return TestClient(app)


def test_default_packages_mounts_flexkit_own_routes():
    client = _client(None)
    resp = client.get("/v1/auth/me")
    assert resp.status_code == 401  # route exists and is reachable, just unauthenticated


def test_extra_package_routes_are_mounted():
    client = _client(["tests.fixtures.routes_base"])
    resp = client.get("/v1/ping")
    assert resp.status_code == 200
    assert resp.json() == {"source": "base"}


def test_later_package_overrides_earlier_same_named_module(capsys):
    client = _client(["tests.fixtures.routes_base", "tests.fixtures.routes_override"])
    resp = client.get("/v1/ping")
    assert resp.json() == {"source": "override"}
    assert "overridden by" in capsys.readouterr().out
```

- [ ] **Step 2: Run to verify it fails**

```bash
pytest tests/test_router_registry.py -v
```
Expected: `test_default_packages_mounts_flexkit_own_routes` and `test_extra_package_routes_are_mounted` FAIL with `TypeError: mount_routes() got an unexpected keyword argument 'packages'` (current signature is `package`, singular).

- [ ] **Step 3: Implement the packages list in mount_routes**

Replace `mount_routes` in `src/flexkit/api/router_registry.py`:
```python
def mount_routes(app: FastAPI, config=None, packages: list[str] | None = None) -> None:
    if config is None:
        from flexkit.config.settings import AppConfig
        config = AppConfig()
    if packages is None:
        packages = ["flexkit.api.routes"]
    from flexkit.api.v1 import make_v1_router
    v1_router, public, protected = make_v1_router(config)

    _owner: dict[str, str] = {}  # module basename -> package that claimed it
    for package in reversed(packages):
        mod = importlib.import_module(package)
        for _, name, _ in pkgutil.iter_modules(mod.__path__):
            existing_owner = _owner.get(name)
            if existing_owner is not None:
                print(
                    f"Route module '{name}' in '{package}' is overridden "
                    f"by '{existing_owner}' — skipping."
                )
                continue
            _owner[name] = package
            sub = importlib.import_module(f"{package}.{name}")
            if hasattr(sub, "public_router"):
                public.include_router(sub.public_router)
            if hasattr(sub, "router"):
                target = public if getattr(sub, "_PUBLIC_ROUTER", False) else protected
                _apply_role_dependencies(sub.router, sub)
                target.include_router(sub.router)
            if hasattr(sub, "ws_router"):
                app.include_router(sub.ws_router, prefix="/ws")

    v1_router.include_router(public)
    v1_router.include_router(protected)
    app.include_router(v1_router)
```

Note the iteration is `reversed(packages)`: the *last*-listed package is scanned *first*, so it claims any module name before an earlier-listed package reaches the same name — giving the documented "later packages win" behavior while keeping module resolution order-independent of import side effects. With a single-element list (the default), `reversed(...)` has no effect — zero behavior change for the zero-config path.

Also update the module docstring's first line from:
```
mount_routes — auto-discover and mount every router in flexkit/api/routes/.
```
(the mechanical rewrite already turned `lib/` into `flexkit/` here) to note the list:
```
mount_routes — auto-discover and mount every router in the given packages
(default: flexkit.api.routes). Pass packages=["flexkit.api.routes", "myapp.routes"]
to add your own; a later package's same-named module overrides an earlier one's.
```

- [ ] **Step 4: Run to verify it passes**

```bash
pytest tests/test_router_registry.py -v
```
Expected: 3 passed.

- [ ] **Step 5: Write the failing FletRouter tests**

Create `tests/fixtures/views_base/__init__.py` (empty file).

Create `tests/fixtures/views_base/dash.py`:
```python
"""Test-only view module for discovery tests — the 'base' package."""
import flet as ft


def view(page, props):
    return ft.View(route="/dash", controls=[ft.Text("base")])
```

Create `tests/fixtures/views_override/__init__.py` (empty file).

Create `tests/fixtures/views_override/dash.py`:
```python
"""Test-only view module for discovery tests — the 'override' package.

Same module name (dash) as tests/fixtures/views_base/dash.py — used to
prove that a later-listed package overrides an earlier one's same-named view.
"""
import flet as ft


def view(page, props):
    return ft.View(route="/dash", controls=[ft.Text("override")])
```

Create `tests/test_router_multi_package.py`:
```python
"""FletRouter(views_packages=[...]) — multi-package discovery and override behavior."""
from tests.conftest import FakePage
from flexkit.core.events import EventBus
from flexkit.services.navigation_service import NavigationService
from flexkit.ui.router import FletRouter


def _router(packages):
    r = FletRouter(NavigationService(EventBus()), views_packages=packages)
    r.set_props_factory(lambda: {})
    return r


def test_default_views_packages_resolves_flexkits_own_home():
    r = _router(None)
    page = FakePage("/")
    r.route_change(page)
    assert len(page.views) == 1


def test_extra_package_view_is_discovered():
    r = _router(["tests.fixtures.views_base"])
    page = FakePage("/dash")
    r.route_change(page)
    assert page.views[0].controls[0].value == "base"


def test_later_package_overrides_earlier_same_named_view():
    r = _router(["tests.fixtures.views_base", "tests.fixtures.views_override"])
    page = FakePage("/dash")
    r.route_change(page)
    assert page.views[0].controls[0].value == "override"


def test_missing_route_still_falls_back_to_not_found():
    r = _router(["tests.fixtures.views_base"])
    page = FakePage("/nope")
    r.route_change(page)
    assert len(page.views) == 1  # flexkit's not_found view renders, no crash
```

- [ ] **Step 6: Run to verify it fails**

```bash
pytest tests/test_router_multi_package.py -v
```
Expected: `TypeError: __init__() got an unexpected keyword argument 'views_packages'` (current param is `views_package`, singular, and single-string).

- [ ] **Step 7: Implement views_packages in FletRouter**

In `src/flexkit/ui/router.py`, change the constructor:
```python
    def __init__(
        self,
        navigation_service: NavigationService,
        views_packages: list[str] | None = None,
    ):
        self._nav_service = navigation_service
        self._views_packages = views_packages or ["flexkit.views"]
        self._cache: dict[str, ModuleType] = {}
        self._named_routes: list[tuple[re.Pattern, str]] = []
        self._props_factory: Callable[[], dict] = lambda: {}
```

Change `_resolve` to try each configured package (later-listed wins) before falling back to not_found:
```python
    def _resolve(self, path: str, page: ft.Page, query: dict) -> ft.View:
        try:
            # 1. Check named/parameterized routes first (most specific wins).
            for pattern, module_path in self._named_routes:
                match = pattern.match(path)
                if match:
                    return self._load_view(module_path, page, match.groupdict(), query)

            # 2. Convention-based: try each configured package, in reverse —
            #    a later-listed package's same-named module overrides an earlier one's.
            segment = "home" if path in ("/", "") else path.strip("/").replace("/", ".")
            for package in reversed(self._views_packages):
                module_path = f"{package}.{segment}"
                try:
                    return self._load_view(module_path, page, {}, query)
                except ModuleNotFoundError:
                    continue
            return self._load_view(
                f"{self._views_packages[0]}.not_found", page, {"url": path}, query
            )
        except Exception as exc:
            return self._error_view(page, str(exc))
```

Remove the now-unused `_url_to_module` method entirely (its logic — the `/` → `home` mapping and `.`-joining — is inlined above since it now needs to run once per candidate package).

Update the class docstring's `views_package`/`flex_app.views` references to match the new parameter and default:
```python
    """
    URL → view loader for Flet.

    Convention (zero config):
        /login       → flexkit.views.login.view(page, props)
        /            → flexkit.views.home.view(page, props)
        /not_found   → flexkit.views.not_found.view(page, props)  (404 fallback)

    Multiple packages (a consumer adding its own views):
        FletRouter(nav_service, views_packages=["flexkit.views", "myapp.views"])
        A later-listed package's same-named module overrides an earlier one's.

    Named routes (explicit, for parameterized URLs):
        router.register("/users/{id}", "myapp.views.user_detail")
        → /users/42  passes props["params"] = {"id": "42"}

    Props:
        Every view receives a props dict from set_props_factory().
        props["params"] is always present (empty dict if no URL params).
    """
```

- [ ] **Step 8: Run to verify it passes**

```bash
pytest tests/test_router_multi_package.py -v
```
Expected: 4 passed.

- [ ] **Step 9: Fix the two call sites broken by the parameter rename**

In `main.py`, change line 89 from:
```python
    router = FletRouter(nav_service, views_package="lib.views")
```
to:
```python
    router = FletRouter(nav_service, views_packages=["flexkit.views"])
```
(Task 2's mechanical rewrite already turned `lib.views` into `flexkit.views`; this step only renames the keyword argument to match the new plural signature.)

In `tests/conftest.py`, change line 70 from:
```python
    r = FletRouter(nav_service, views_package="lib.views")
```
to:
```python
    r = FletRouter(nav_service, views_packages=["flexkit.views"])
```

- [ ] **Step 10: Run the full suite**

```bash
pytest tests/ -q
```
Expected: all tests pass, including `tests/test_router.py` (its internal `router._cache["lib.views.home"]` references were already rewritten to `flexkit.views.home` by Task 2's mechanical pass, and its `router` fixture now comes from the updated `conftest.py`).

- [ ] **Step 11: Commit**

```bash
git add src/flexkit/api/router_registry.py src/flexkit/ui/router.py main.py tests/conftest.py tests/test_router_registry.py tests/test_router_multi_package.py tests/fixtures/routes_base tests/fixtures/routes_override tests/fixtures/views_base tests/fixtures/views_override
git commit -m "feat: parameterized route and view discovery

mount_routes(packages=[...]) and FletRouter(views_packages=[...])
replace the single-package-string signatures. A consumer appends
their own package; a later-listed package's same-named module
overrides an earlier one's, with the override logged at startup.
Default behavior (single flexkit package) is unchanged."
```

---

### Task 6: CI test workflow

**Model:** Sonnet

**Files:**
- Create: `.github/workflows/test.yml`

**Interfaces:**
- Consumes: `pyproject.toml`'s `dev`/`all` extras from Task 3 (`pip install -e ".[dev,all]"` needs both — `all` so the full suite's redis/pandas/apscheduler-backed tests run, `dev` for pytest/ruff/fakeredis).
- Produces: a required status check other tasks' PRs will show green/red on GitHub.

- [ ] **Step 1: Write the workflow**

Create `.github/workflows/test.yml`:
```yaml
name: Test

on:
  push:
    branches: [main]
  pull_request:

jobs:
  test:
    runs-on: ${{ matrix.os }}
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest]
        python-version: ["3.10", "3.11", "3.12", "3.13"]
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python-version }}

      - name: Install flexkit with dev and all extras
        run: pip install -e ".[dev,all]"

      - name: Ruff check
        run: ruff check .

      - name: Run tests
        run: pytest tests/ -q
```

- [ ] **Step 2: Verify locally that the two commands the workflow runs both succeed**

```bash
ruff check .
pytest tests/ -q
```
Expected: `ruff check .` reports either `All checks passed!` or a small, fixable list (see Step 3); `pytest` shows all tests passing.

- [ ] **Step 3: Fix any ruff findings**

If Step 2's `ruff check .` reported violations, fix them file by file (the `select = ["E", "F", "I"]` rule set from Task 3 only flags pyflakes errors, pycodestyle errors, and import-sort issues — no style opinions beyond that). Re-run `ruff check .` until it passes clean. If the number of pre-existing violations is large, this is expected on a first-ever lint pass of a codebase that's never had one — fix them as straightforward mechanical corrections (unused imports, unsorted imports, undefined names); do not change unrelated code while doing so.

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/test.yml
git commit -m "ci: add ruff + pytest matrix (Python 3.10-3.13, ubuntu/windows)"
```
(If Step 3 required fixes, commit those separately first with `git commit -m "style: fix ruff findings"` before the workflow commit, so the workflow-addition commit is purely additive.)

---

### Task 7: CI release workflow

**Model:** Sonnet

**Files:**
- Create: `.github/workflows/release.yml`

**Interfaces:**
- Consumes: `flexkit.__version__` from Task 3.
- Produces: a GitHub Release with `dist/*.whl` and `dist/*.tar.gz` attached whenever a `v*` tag is pushed.

- [ ] **Step 1: Write the workflow**

Create `.github/workflows/release.yml`:
```yaml
name: Release

on:
  push:
    tags:
      - "v*"

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install build tooling
        run: pip install build

      - name: Verify tag matches flexkit.__version__
        run: |
          TAG_VERSION="${GITHUB_REF_NAME#v}"
          PKG_VERSION=$(python -c "import sys; sys.path.insert(0, 'src'); import flexkit; print(flexkit.__version__)")
          if [ "$TAG_VERSION" != "$PKG_VERSION" ]; then
            echo "Tag v$TAG_VERSION does not match flexkit.__version__ ($PKG_VERSION)"
            exit 1
          fi

      - name: Build sdist and wheel
        run: python -m build

      - name: Create GitHub Release
        uses: softprops/action-gh-release@v2
        with:
          files: |
            dist/*.whl
            dist/*.tar.gz
```

- [ ] **Step 2: Verify the build step locally**

```bash
python -m build
ls dist/
```
Expected: `dist/` contains one `.whl` and one `.tar.gz`, both named `flex_templates-3.0.0*` (the distribution name from `pyproject.toml`'s `[project] name`, with the version resolved dynamically from `flexkit.__version__`).

- [ ] **Step 3: Verify the version-match logic**

```bash
TAG_VERSION="3.0.0"
PKG_VERSION=$(python -c "import sys; sys.path.insert(0, 'src'); import flexkit; print(flexkit.__version__)")
echo "tag=$TAG_VERSION pkg=$PKG_VERSION"
```
Expected: `tag=3.0.0 pkg=3.0.0` — matching, confirming the check in the workflow would pass for a `v3.0.0` tag.

- [ ] **Step 4: Clean up the local build artifacts**

```bash
rm -rf dist build
```
(`dist/` and `build/` are already covered by `.gitignore`'s existing `dist/`/`build/` rules — nothing to untrack.)

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/release.yml
git commit -m "ci: add tag-triggered release workflow (build + GitHub Release)"
```

---

### Task 8: Packaging smoke test — prove the wheel actually installs

**Model:** Sonnet

**Files:**
- Modify: `.github/workflows/test.yml` (add a job)

**Interfaces:**
- Consumes: the `build` step verified in Task 7, the editable-install workflow from Task 3, the `flex-encrypt`/`flex-decrypt` entry points repointed to `flexkit.config.cli:flex_encrypt`/`flex_decrypt` in Task 3.
- Produces: CI proof that `pip install dist/*.whl` into a bare venv actually imports `flexkit` and that its console-script entry points resolve — the first real end-to-end evidence the migration produced a working, distributable package, not just an editable-install-only one.

Note: `test_cli_vault.py` (existing) calls `flex_encrypt`/`flex_decrypt` as plain Python functions imported directly from the module — that path never touches `[project.scripts]`, so it wouldn't catch a typo in the entry-point target string Task 3 rewrote. This task's Step 1 closes that gap by resolving the entry points the same way a shell invocation of `flex-encrypt` would, from a wheel installed with no source tree in sight.

- [ ] **Step 1: Add the smoke-test job to test.yml**

Append a second job to `.github/workflows/test.yml` (after the existing `test:` job, same indentation level):
```yaml
  package-smoke-test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Build the wheel
        run: |
          pip install build
          python -m build

      - name: Install the built wheel into a clean venv
        run: |
          python -m venv /tmp/smoke-venv
          /tmp/smoke-venv/bin/pip install dist/*.whl

      - name: Import flexkit from the clean venv and print its version
        run: /tmp/smoke-venv/bin/python -c "import flexkit; print(flexkit.__version__)"

      - name: Verify flex-encrypt/flex-decrypt console scripts resolve
        run: |
          /tmp/smoke-venv/bin/python -c "
          from importlib.metadata import entry_points
          eps = {ep.name: ep for ep in entry_points(group='console_scripts')}
          missing = [n for n in ('flex-encrypt', 'flex-decrypt') if n not in eps]
          assert not missing, f'missing console scripts: {missing}'
          for name in ('flex-encrypt', 'flex-decrypt'):
              fn = eps[name].load()
              assert callable(fn), f'{name} did not resolve to a callable'
          print('console scripts resolve: flex-encrypt, flex-decrypt')
          "
```

- [ ] **Step 2: Verify locally (Linux/macOS/WSL — this job only runs on ubuntu-latest in CI, so local verification should use a matching venv flow)**

```bash
python -m build
python -m venv /tmp/smoke-venv
/tmp/smoke-venv/bin/pip install dist/*.whl
/tmp/smoke-venv/bin/python -c "import flexkit; print(flexkit.__version__)"
/tmp/smoke-venv/bin/python -c "
from importlib.metadata import entry_points
eps = {ep.name: ep for ep in entry_points(group='console_scripts')}
missing = [n for n in ('flex-encrypt', 'flex-decrypt') if n not in eps]
assert not missing, f'missing console scripts: {missing}'
for name in ('flex-encrypt', 'flex-decrypt'):
    fn = eps[name].load()
    assert callable(fn), f'{name} did not resolve to a callable'
print('console scripts resolve: flex-encrypt, flex-decrypt')
"
```
Expected: `3.0.0` printed with no import errors, then `console scripts resolve: flex-encrypt, flex-decrypt` — confirming both the wheel is self-contained (no reliance on the repo's editable install or `src/` on `sys.path`) and that Task 3's `[project.scripts]` rewrite actually resolves from an installed wheel, not just from source.

- [ ] **Step 3: Clean up**

```bash
rm -rf dist build
rm -rf /tmp/smoke-venv
```

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/test.yml
git commit -m "ci: add packaging smoke test — build wheel, install into clean venv, import

Also verifies flex-encrypt/flex-decrypt console scripts resolve from
the installed wheel, closing the one gap the existing test suite
can't see: test_cli_vault.py imports the functions directly and never
exercises the [project.scripts] entry-point wiring Task 3 rewrote."
```

---

## Final Verification

After all 8 tasks:

```bash
pip install -e ".[dev,all]"
ruff check .
pytest tests/ -q
python -m build && ls dist/
grep -rnE '\blib\.' src/flexkit tests main.py run.py  # expect: no matches
```

All four should succeed with no manual intervention. At this point `git log --oneline -10` should show the eight task commits, and pushing a `v3.0.0` tag would trigger `release.yml` to build and publish a GitHub Release.
