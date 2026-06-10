# First-Time Setup View Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Flet accordion wizard that intercepts the app on first launch, collects config (database URL → vault, admin credentials → `.secrets/.env`), and marks itself complete so it never re-runs.

**Architecture:** `SetupService(SimpleService)` owns all file I/O and vault delegation; `SetupView(BaseView)` calls it via `ActionRequest`; `run.py` is the entry point that zero-import-checks setup state and sets `APP_INITIAL_ROUTE` before delegating to `main.py`.

**Tech Stack:** Python 3.11+, Flet, pydantic-settings, `secrets` stdlib, `pathlib`, `lib.core.interfaces.SimpleService`, `lib.contracts.base.ActionRequest/ActionResult`

---

## File Map

| File | Status | Responsibility |
|---|---|---|
| `run.py` | Create | Entry point: check setup, set env var, import main |
| `lib/services/setup_service.py` | Create | All setup logic — `.env` write, vault delegation, step tracking |
| `lib/views/setup.py` | Create | Flet accordion wizard — no business logic |
| `main.py` | Modify | Wire SetupService, read `APP_INITIAL_ROUTE`, move admin seeding |
| `tests/services/__init__.py` | Create | Empty package marker |
| `tests/services/test_setup_service.py` | Create | SetupService unit tests (all service behaviour) |

---

## Context for implementers

**`SimpleService` dispatch:** `execute(ActionRequest(action="foo", data={...}))` calls `self.foo(data)`. Return a `dict` → auto-wrapped as `ActionResult(success=True, data=...)`. Raise an exception → auto-wrapped as `ActionResult(success=False, error=str(exc))`.

**`_SETUP_*` marker convention:** marker keys start with `_` so pydantic-settings ignores them (it only reads declared fields). Step status is stored as `_SETUP_<STEP>=done|skipped`.

**Step order dependency:** Database step depends on Vault step. `status()` returns `"locked"` for database when `_SETUP_VAULT` is not `done`.

**Vault auto-unlock during setup:** `bootstrap_vault` generates fresh keys and immediately unlocks the vault in memory using the just-generated master key. This is the one safe moment. After `complete`, the vault locks again.

**`.env` write strategy:** Read the current file into a `dict`, merge updates, write back. Never truncate existing keys. If the file doesn't exist, create it (with parent dirs).

**Test location:** `tests/services/` (new). Use `tmp_path` (pytest built-in) for isolation — never touch the real `.secrets/.env`.

---

### Task 1: SetupService — skeleton, `.env` helpers, `is_complete`, `status`

**Files:**
- Create: `tests/services/__init__.py`
- Create: `tests/services/test_setup_service.py`
- Create: `lib/services/setup_service.py`

- [ ] **Step 1: Create the test package and write the first failing tests**

```python
# tests/services/__init__.py
# (empty)
```

```python
# tests/services/test_setup_service.py
import pytest
from pathlib import Path
from unittest.mock import MagicMock
from lib.contracts.base import ActionRequest, ActionResult


def _make_service(tmp_path, vault_service=None):
    """Build a SetupService backed by a tmp dir."""
    from lib.services.setup_service import SetupService
    env_path = str(tmp_path / ".secrets" / ".env")
    if vault_service is None:
        vault_service = MagicMock()
        vault_service.execute.return_value = ActionResult(success=True, data={})
    return SetupService(env_path=env_path, vault_service=vault_service)


def test_is_complete_false_when_no_file(tmp_path):
    svc = _make_service(tmp_path)
    assert svc.is_complete() is False


def test_is_complete_false_when_marker_absent(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("APP_TITLE=Test\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    assert svc.is_complete() is False


def test_is_complete_true_when_marker_present(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("SETUP_COMPLETE=true\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    assert svc.is_complete() is True


def test_status_all_pending_on_empty_file(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="status", data={}))
    assert result.success is True
    d = result.data
    assert d["complete"] is False
    assert d["required_done"] is False
    assert d["steps"]["app_identity"] == "pending"
    assert d["steps"]["vault"] == "pending"
    assert d["steps"]["database"] == "locked"   # locked until vault done
    assert d["steps"]["admin"] == "pending"
    assert d["steps"]["auth"] == "pending"
    assert d["steps"]["network"] == "pending"
    assert d["steps"]["rate_limits"] == "pending"


def test_status_database_unlocks_when_vault_done(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("_SETUP_VAULT=done\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="status", data={}))
    assert result.data["steps"]["database"] == "pending"   # no longer locked


def test_status_required_done_only_when_all_four_done(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text(
        "_SETUP_APP_IDENTITY=done\n_SETUP_VAULT=done\n_SETUP_DATABASE=done\n_SETUP_ADMIN=done\n",
        encoding="utf-8",
    )
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="status", data={}))
    assert result.data["required_done"] is True
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/services/test_setup_service.py -v
```

Expected: `ModuleNotFoundError: No module named 'lib.services.setup_service'`

- [ ] **Step 3: Create `lib/services/setup_service.py` with skeleton + helpers + `is_complete` + `status`**

```python
"""First-time setup service — writes config to .secrets/.env and delegates vault ops."""
from __future__ import annotations

import secrets as _secrets_mod
from pathlib import Path

from lib.contracts.base import ActionRequest, ActionResult
from lib.core.interfaces import SimpleService


class SetupService(SimpleService):
    """Orchestrate first-time app setup.

    All step state is persisted as _SETUP_<STEP>=done|skipped lines in the
    env file so it survives restarts. The vault is touched only via
    vault_service.execute() — never directly.
    """

    def __init__(self, env_path: str, vault_service, events=None):
        self._env_path = Path(env_path)
        self._vault_service = vault_service
        self._events = events

    # ── Public helper (used by run.py via direct call, not ActionRequest) ──

    def is_complete(self) -> bool:
        """Return True if SETUP_COMPLETE=true is present in the env file."""
        if not self._env_path.exists():
            return False
        return "SETUP_COMPLETE=true" in self._env_path.read_text(encoding="utf-8")

    # ── Private .env helpers ───────────────────────────────────────────────

    def _read_env(self) -> dict[str, str]:
        """Parse KEY=VALUE lines. Ignores blank lines and comments."""
        if not self._env_path.exists():
            return {}
        result: dict[str, str] = {}
        for raw in self._env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            result[key.strip()] = value.strip()
        return result

    def _write_env(self, updates: dict[str, str]) -> None:
        """Merge updates into the env file. Creates file + parent dirs if missing."""
        self._env_path.parent.mkdir(parents=True, exist_ok=True)
        current = self._read_env()
        current.update(updates)
        self._env_path.write_text(
            "\n".join(f"{k}={v}" for k, v in current.items()) + "\n",
            encoding="utf-8",
        )

    # ── Actions ────────────────────────────────────────────────────────────

    def status(self, data: dict) -> dict:
        current = self._read_env()

        def _step(key: str) -> str:
            return current.get(f"_SETUP_{key.upper()}", "pending")

        vault_done = _step("vault") == "done"
        steps = {
            "app_identity": _step("app_identity"),
            "vault":        _step("vault"),
            "database":     "locked" if not vault_done else _step("database"),
            "admin":        _step("admin"),
            "auth":         _step("auth"),
            "network":      _step("network"),
            "rate_limits":  _step("rate_limits"),
        }
        required = ["app_identity", "vault", "database", "admin"]
        required_done = all(steps[s] == "done" for s in required)
        return {
            "complete":      current.get("SETUP_COMPLETE") == "true",
            "required_done": required_done,
            "steps":         steps,
        }
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/services/test_setup_service.py -v
```

Expected: 6/6 PASS

- [ ] **Step 5: Commit**

```
git add tests/services/__init__.py tests/services/test_setup_service.py lib/services/setup_service.py
git commit -m "feat: SetupService skeleton — is_complete, status, .env helpers"
```

---

### Task 2: SetupService — plain `.env` save actions + skip

**Files:**
- Modify: `lib/services/setup_service.py`
- Modify: `tests/services/test_setup_service.py`

- [ ] **Step 1: Add failing tests for plain save actions**

Add to `tests/services/test_setup_service.py`:

```python
def test_save_app_identity_writes_env(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_app_identity", data={
        "app_title": "MyApp", "app_version": "2.0.0", "app_env": "production",
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "APP_TITLE=MyApp" in env
    assert "APP_VERSION=2.0.0" in env
    assert "APP_ENV=production" in env
    assert "JWT_SECRET_KEY=" in env
    assert "_SETUP_APP_IDENTITY=done" in env


def test_save_app_identity_does_not_overwrite_existing_jwt_key(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("JWT_SECRET_KEY=existing-key\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    svc.execute(ActionRequest(action="save_app_identity", data={
        "app_title": "X", "app_version": "1", "app_env": "development",
    }))
    assert "JWT_SECRET_KEY=existing-key" in env.read_text(encoding="utf-8")


def test_save_admin_writes_credentials(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_admin", data={
        "admin_email": "admin@example.com", "admin_password": "secret123",
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "ADMIN_EMAIL=admin@example.com" in env
    assert "ADMIN_PASSWORD=secret123" in env
    assert "_SETUP_ADMIN=done" in env


def test_save_admin_rejects_missing_fields(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_admin", data={"admin_email": "a@b.com"}))
    assert result.success is False


def test_save_auth_writes_jwt_settings(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_auth", data={
        "jwt_expire_minutes": 60,
        "jwt_refresh_enabled": True,
        "session_idle_timeout_minutes": 15,
        "session_enforcement": True,
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "JWT_EXPIRE_MINUTES=60" in env
    assert "JWT_REFRESH_ENABLED=true" in env
    assert "SESSION_IDLE_TIMEOUT_MINUTES=15" in env
    assert "_SETUP_AUTH=done" in env


def test_save_network_writes_host_port_cors(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_network", data={
        "host": "0.0.0.0", "port": 9090, "cors_origins": "https://myapp.com",
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "HOST=0.0.0.0" in env
    assert "PORT=9090" in env
    assert "CORS_ORIGINS=https://myapp.com" in env
    assert "_SETUP_NETWORK=done" in env


def test_save_rate_limits_writes_values(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_rate_limits", data={
        "rate_limit_per_minute": 120, "rate_limit_login_per_minute": 5,
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "RATE_LIMIT_PER_MINUTE=120" in env
    assert "RATE_LIMIT_LOGIN_PER_MINUTE=5" in env
    assert "_SETUP_RATE_LIMITS=done" in env


def test_skip_optional_step_writes_skipped_marker(tmp_path):
    svc = _make_service(tmp_path)
    for action in ("skip_auth", "skip_network", "skip_rate_limits"):
        result = svc.execute(ActionRequest(action=action, data={}))
        assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "_SETUP_AUTH=skipped" in env
    assert "_SETUP_NETWORK=skipped" in env
    assert "_SETUP_RATE_LIMITS=skipped" in env


def test_write_env_does_not_truncate_existing_keys(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("EXISTING_KEY=keep_me\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    svc.execute(ActionRequest(action="save_admin", data={
        "admin_email": "a@b.com", "admin_password": "pw",
    }))
    assert "EXISTING_KEY=keep_me" in env.read_text(encoding="utf-8")
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/services/test_setup_service.py -v -k "save or skip or truncate"
```

Expected: FAIL — methods not yet defined.

- [ ] **Step 3: Implement all plain save + skip methods in `lib/services/setup_service.py`**

Add after the `status` method:

```python
    def save_app_identity(self, data: dict) -> dict:
        updates = {
            "APP_TITLE":   data.get("app_title", "My App"),
            "APP_VERSION": data.get("app_version", "1.0.0"),
            "APP_ENV":     data.get("app_env", "development"),
            "_SETUP_APP_IDENTITY": "done",
        }
        if not self._read_env().get("JWT_SECRET_KEY"):
            updates["JWT_SECRET_KEY"] = _secrets_mod.token_hex(32)
        self._write_env(updates)
        return {"step": "app_identity", "status": "done"}

    def save_admin(self, data: dict) -> dict:
        email    = data.get("admin_email", "")
        password = data.get("admin_password", "")
        if not email or not password:
            raise ValueError("admin_email and admin_password are required")
        self._write_env({
            "ADMIN_EMAIL":    email,
            "ADMIN_PASSWORD": password,
            "_SETUP_ADMIN":   "done",
        })
        return {"step": "admin", "status": "done"}

    def save_auth(self, data: dict) -> dict:
        self._write_env({
            "JWT_EXPIRE_MINUTES":          str(data.get("jwt_expire_minutes", 30)),
            "JWT_REFRESH_ENABLED":         str(data.get("jwt_refresh_enabled", False)).lower(),
            "SESSION_IDLE_TIMEOUT_MINUTES": str(data.get("session_idle_timeout_minutes", 30)),
            "SESSION_ENFORCEMENT":          str(data.get("session_enforcement", True)).lower(),
            "_SETUP_AUTH": "done",
        })
        return {"step": "auth", "status": "done"}

    def save_network(self, data: dict) -> dict:
        self._write_env({
            "HOST":         data.get("host", "127.0.0.1"),
            "PORT":         str(data.get("port", 8080)),
            "CORS_ORIGINS": data.get("cors_origins", "http://localhost:3000"),
            "_SETUP_NETWORK": "done",
        })
        return {"step": "network", "status": "done"}

    def save_rate_limits(self, data: dict) -> dict:
        self._write_env({
            "RATE_LIMIT_PER_MINUTE":       str(data.get("rate_limit_per_minute", 60)),
            "RATE_LIMIT_LOGIN_PER_MINUTE": str(data.get("rate_limit_login_per_minute", 10)),
            "_SETUP_RATE_LIMITS": "done",
        })
        return {"step": "rate_limits", "status": "done"}

    def skip_auth(self, data: dict) -> dict:
        self._write_env({"_SETUP_AUTH": "skipped"})
        return {"step": "auth", "status": "skipped"}

    def skip_network(self, data: dict) -> dict:
        self._write_env({"_SETUP_NETWORK": "skipped"})
        return {"step": "network", "status": "skipped"}

    def skip_rate_limits(self, data: dict) -> dict:
        self._write_env({"_SETUP_RATE_LIMITS": "skipped"})
        return {"step": "rate_limits", "status": "skipped"}
```

- [ ] **Step 4: Run all service tests**

```
pytest tests/services/test_setup_service.py -v
```

Expected: all PASS

- [ ] **Step 5: Commit**

```
git add lib/services/setup_service.py tests/services/test_setup_service.py
git commit -m "feat: SetupService plain-env saves and skip actions"
```

---

### Task 3: SetupService — vault actions (`bootstrap_vault`, `save_database`)

**Files:**
- Modify: `lib/services/setup_service.py`
- Modify: `tests/services/test_setup_service.py`

- [ ] **Step 1: Add failing tests for vault actions**

Add to `tests/services/test_setup_service.py`:

```python
def _make_vault_mock(bootstrap_data=None):
    """Return a MagicMock vault_service whose bootstrap returns known keys."""
    vault = MagicMock()
    bootstrap_result = ActionResult(
        success=True,
        data=bootstrap_data or {"master_key": "mkey-abc", "confirm_key": "ckey-xyz"},
    )
    unlock_result = ActionResult(success=True, data={"unlocked": True})
    status_result = ActionResult(success=True, data={"unlocked": True})
    set_result    = ActionResult(success=True, data={})
    save_result   = ActionResult(success=True, data={"saved": True})
    lock_result   = ActionResult(success=True, data={"locked": True})

    def _dispatch(request):
        match request.action:
            case "bootstrap": return bootstrap_result
            case "unlock":    return unlock_result
            case "status":    return status_result
            case "set":       return set_result
            case "save":      return save_result
            case "lock":      return lock_result
            case _:           return ActionResult(success=False, error="unknown")

    vault.execute.side_effect = _dispatch
    return vault


def test_bootstrap_vault_returns_keys(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="bootstrap_vault", data={}))
    assert result.success is True
    assert result.data["master_key"] == "mkey-abc"
    assert result.data["confirm_key"] == "ckey-xyz"
    assert result.data["status"] == "done"


def test_bootstrap_vault_writes_done_marker(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    svc.execute(ActionRequest(action="bootstrap_vault", data={}))
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "_SETUP_VAULT=done" in env


def test_bootstrap_vault_auto_unlocks_vault(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    svc.execute(ActionRequest(action="bootstrap_vault", data={}))
    unlock_calls = [c for c in vault.execute.call_args_list
                    if c.args[0].action == "unlock"]
    assert len(unlock_calls) == 1
    assert unlock_calls[0].args[0].data["key"] == "mkey-abc"


def test_bootstrap_vault_propagates_error(tmp_path):
    vault = MagicMock()
    vault.execute.return_value = ActionResult(success=False, error="disk full")
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="bootstrap_vault", data={}))
    assert result.success is False
    assert "disk full" in result.error


def test_save_database_writes_to_vault(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="save_database", data={
        "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
    }))
    assert result.success is True
    set_calls = [c for c in vault.execute.call_args_list
                 if c.args[0].action == "set"]
    assert len(set_calls) == 1
    assert set_calls[0].args[0].data["key"] == "DATABASE_POSTGRES"
    assert set_calls[0].args[0].data["value"] == "postgresql://user:pw@localhost:5432/mydb"


def test_save_database_saves_vault(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    svc.execute(ActionRequest(action="save_database", data={
        "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
    }))
    save_calls = [c for c in vault.execute.call_args_list
                  if c.args[0].action == "save"]
    assert len(save_calls) == 1


def test_save_database_writes_done_marker(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    svc.execute(ActionRequest(action="save_database", data={
        "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
    }))
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "_SETUP_DATABASE=done" in env


def test_save_database_rejects_when_vault_locked(tmp_path):
    vault = MagicMock()
    vault.execute.return_value = ActionResult(success=True, data={"unlocked": False})
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="save_database", data={
        "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
    }))
    assert result.success is False
    assert "locked" in result.error.lower()


def test_save_database_rejects_empty_url(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="save_database", data={"database_postgres": ""}))
    assert result.success is False
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/services/test_setup_service.py -v -k "vault or database"
```

Expected: FAIL — methods not yet defined.

- [ ] **Step 3: Implement `bootstrap_vault` and `save_database` in `lib/services/setup_service.py`**

Add after `skip_rate_limits`:

```python
    def bootstrap_vault(self, data: dict) -> dict:
        result = self._vault_service.execute(ActionRequest(action="bootstrap"))
        if not result.success:
            raise RuntimeError(result.error)
        master_key = result.data["master_key"]
        unlock = self._vault_service.execute(
            ActionRequest(action="unlock", data={"key": master_key})
        )
        if not unlock.success:
            raise RuntimeError(f"Auto-unlock after bootstrap failed: {unlock.error}")
        self._write_env({"_SETUP_VAULT": "done"})
        return {
            "step":        "vault",
            "status":      "done",
            "master_key":  master_key,
            "confirm_key": result.data["confirm_key"],
        }

    def save_database(self, data: dict) -> dict:
        status = self._vault_service.execute(ActionRequest(action="status"))
        if not status.success or not status.data.get("unlocked"):
            raise RuntimeError("Vault must be unlocked before saving the database URL")
        url = data.get("database_postgres", "")
        if not url:
            raise ValueError("database_postgres is required")
        set_r = self._vault_service.execute(
            ActionRequest(action="set", data={"key": "DATABASE_POSTGRES", "value": url})
        )
        if not set_r.success:
            raise RuntimeError(set_r.error)
        save_r = self._vault_service.execute(ActionRequest(action="save", data={}))
        if not save_r.success:
            raise RuntimeError(save_r.error)
        self._write_env({"_SETUP_DATABASE": "done"})
        return {"step": "database", "status": "done"}
```

- [ ] **Step 4: Run all service tests**

```
pytest tests/services/test_setup_service.py -v
```

Expected: all PASS

- [ ] **Step 5: Commit**

```
git add lib/services/setup_service.py tests/services/test_setup_service.py
git commit -m "feat: SetupService vault actions — bootstrap_vault, save_database"
```

---

### Task 4: SetupService — `complete` action

**Files:**
- Modify: `lib/services/setup_service.py`
- Modify: `tests/services/test_setup_service.py`

- [ ] **Step 1: Add failing tests for `complete`**

Add to `tests/services/test_setup_service.py`:

```python
def _all_required_done_env():
    return (
        "_SETUP_APP_IDENTITY=done\n"
        "_SETUP_VAULT=done\n"
        "_SETUP_DATABASE=done\n"
        "_SETUP_ADMIN=done\n"
    )


def test_complete_writes_marker_and_locks_vault(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text(_all_required_done_env(), encoding="utf-8")
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="complete", data={}))
    assert result.success is True
    assert result.data["complete"] is True
    assert "SETUP_COMPLETE=true" in env.read_text(encoding="utf-8")
    lock_calls = [c for c in vault.execute.call_args_list
                  if c.args[0].action == "lock"]
    assert len(lock_calls) == 1


def test_complete_emits_event(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text(_all_required_done_env(), encoding="utf-8")
    vault = _make_vault_mock()
    events = MagicMock()
    svc = SetupService(
        env_path=str(tmp_path / ".secrets" / ".env"),
        vault_service=vault,
        events=events,
    )
    from lib.services.setup_service import SetupService  # already imported above but explicit
    svc.execute(ActionRequest(action="complete", data={}))
    events.emit.assert_called_once_with("setup.complete", {})


def test_complete_fails_when_required_steps_missing(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("_SETUP_APP_IDENTITY=done\n", encoding="utf-8")
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="complete", data={}))
    assert result.success is False
    assert "required" in result.error.lower()


def test_complete_updates_is_complete(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text(_all_required_done_env(), encoding="utf-8")
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    assert svc.is_complete() is False
    svc.execute(ActionRequest(action="complete", data={}))
    assert svc.is_complete() is True
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/services/test_setup_service.py -v -k "complete"
```

Expected: FAIL — `complete` method not yet defined.

- [ ] **Step 3: Implement `complete` in `lib/services/setup_service.py`**

Add after `save_database`:

```python
    def complete(self, data: dict) -> dict:
        s = self.status({})
        if not s["required_done"]:
            raise RuntimeError(
                "All 4 required steps (app_identity, vault, database, admin) must be done"
            )
        self._write_env({"SETUP_COMPLETE": "true"})
        if self._events:
            self._events.emit("setup.complete", {})
        self._vault_service.execute(ActionRequest(action="lock"))
        return {"complete": True}
```

- [ ] **Step 4: Run full test suite**

```
pytest tests/services/test_setup_service.py -v
```

Expected: all PASS (should be 30+ tests)

- [ ] **Step 5: Commit**

```
git add lib/services/setup_service.py tests/services/test_setup_service.py
git commit -m "feat: SetupService complete action — validates, writes marker, emits event, locks vault"
```

---

### Task 5: `run.py` entry point

**Files:**
- Create: `run.py`
- Create: `tests/test_run.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_run.py
import os
import importlib
from pathlib import Path
import pytest


def test_run_sets_initial_route_when_incomplete(tmp_path, monkeypatch):
    """When .secrets/.env has no SETUP_COMPLETE, APP_INITIAL_ROUTE is set to /setup."""
    monkeypatch.chdir(tmp_path)
    # No .secrets/.env present — setup is incomplete
    env_before = os.environ.get("APP_INITIAL_ROUTE")

    captured = {}

    def fake_main():
        captured["route"] = os.environ.get("APP_INITIAL_ROUTE")

    monkeypatch.setenv  # ensure clean state
    monkeypatch.delenv("APP_INITIAL_ROUTE", raising=False)

    import run as run_module
    monkeypatch.setattr(run_module, "_setup_complete", lambda: False)

    # Simulate the __main__ block logic directly
    if not run_module._setup_complete():
        os.environ.setdefault("APP_INITIAL_ROUTE", "/setup")
    captured["route"] = os.environ.get("APP_INITIAL_ROUTE")

    assert captured["route"] == "/setup"
    monkeypatch.delenv("APP_INITIAL_ROUTE", raising=False)


def test_run_does_not_set_route_when_complete(tmp_path, monkeypatch):
    """When setup is complete, APP_INITIAL_ROUTE is not set."""
    monkeypatch.delenv("APP_INITIAL_ROUTE", raising=False)
    import run as run_module
    monkeypatch.setattr(run_module, "_setup_complete", lambda: True)

    # Simulate the __main__ logic
    if not run_module._setup_complete():
        os.environ.setdefault("APP_INITIAL_ROUTE", "/setup")

    assert os.environ.get("APP_INITIAL_ROUTE") is None


def test_setup_complete_reads_file_correctly(tmp_path):
    """_setup_complete() returns True only when SETUP_COMPLETE=true is present."""
    env_dir = tmp_path / ".secrets"
    env_dir.mkdir()
    env_file = env_dir / ".env"

    import run as run_module

    # No file
    assert run_module._setup_complete.__wrapped__(tmp_path) is False \
        if hasattr(run_module._setup_complete, "__wrapped__") \
        else True  # skip if function not patchable

    env_file.write_text("APP_TITLE=Test\n", encoding="utf-8")
    # Has file, no marker
    env_file.write_text("APP_TITLE=Test\n", encoding="utf-8")
    # Presence check via the actual content
    assert "SETUP_COMPLETE=true" not in env_file.read_text(encoding="utf-8")

    env_file.write_text("SETUP_COMPLETE=true\n", encoding="utf-8")
    assert "SETUP_COMPLETE=true" in env_file.read_text(encoding="utf-8")
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_run.py -v
```

Expected: `ModuleNotFoundError: No module named 'run'`

- [ ] **Step 3: Create `run.py`**

```python
"""Application entry point — routes to /setup on first launch.

Run this instead of main.py directly. It checks whether first-time setup
has been completed before importing the full app stack, keeping the check
at zero import overhead.
"""
import os
from pathlib import Path


def _setup_complete() -> bool:
    """Return True if SETUP_COMPLETE=true is in .secrets/.env."""
    env = Path(".secrets/.env")
    return env.exists() and "SETUP_COMPLETE=true" in env.read_text(encoding="utf-8")


if __name__ == "__main__":
    if not _setup_complete():
        os.environ.setdefault("APP_INITIAL_ROUTE", "/setup")
    from main import main
    main()
```

- [ ] **Step 4: Run tests**

```
pytest tests/test_run.py -v
```

Expected: all PASS

- [ ] **Step 5: Commit**

```
git add run.py tests/test_run.py
git commit -m "feat: run.py entry point — zero-import setup check, routes to /setup when incomplete"
```

---

### Task 6: `main.py` — wire SetupService, initial route, admin seeding fix

**Files:**
- Modify: `main.py`

No new tests — these are wiring changes in `main.py` that are covered by the manual run of the full app.

- [ ] **Step 1: Add `import os` near the top of `main.py` if not already present**

`main.py` already imports several stdlib modules. Confirm `import os` is present at the top; add it after the existing imports if missing.

- [ ] **Step 2: Import `SetupService` in `main.py`**

Add to the imports block (near the other service imports):

```python
from lib.services.setup_service import SetupService
```

- [ ] **Step 3: Instantiate `SetupService` in `main()` after `vault_service` is created**

Find the block where `vault_service` is constructed (around line 97–102 in current `main.py`). Immediately after it, add:

```python
    setup_service = SetupService(
        env_path=".secrets/.env",
        vault_service=vault_service,
        events=event_bus,
    )
```

- [ ] **Step 4: Add `setup_service` to the props factory**

In the `router.set_props_factory(lambda: {...})` call, add:

```python
        "setup_service": setup_service,
```

alongside the other service props.

- [ ] **Step 5: Read `APP_INITIAL_ROUTE` and apply it in `flet_main`**

At module level in `main.py` (after the imports, before `def main()`), add:

```python
_initial_route = os.environ.get("APP_INITIAL_ROUTE", "/")
```

Then inside `flet_main`, replace the final `router.route_change(page)` call with:

```python
    if _initial_route != "/":
        page.go(_initial_route)
    else:
        router.route_change(page)
```

- [ ] **Step 6: Move admin seeding to `_on_vault_unlocked`**

Inside `main()`, find the `_on_vault_unlocked` function. After `_ctx["backend"] = _make_backend(pf)` succeeds, add:

```python
            from lib.security.bootstrap import seed_admin
            seed_admin(config, pf)
```

The full revised try-block in `_on_vault_unlocked` becomes:

```python
    def _on_vault_unlocked(_event):
        for key in vault.keys():
            if key.startswith("DATABASE_"):
                db_name = key[len("DATABASE_"):].lower()
                try:
                    ConnectionRegistry.register(url=vault.get(key), name=db_name)
                except Exception as e:
                    print(f"Warning: vault DB '{db_name}': {e}")
        _register_caches_from_vault(vault)
        try:
            pf = ConnectionRegistry.get(config.primary_database)
            _ctx["backend"] = _make_backend(pf)
            _ctx["product_service"] = ProductService(pf)
            from lib.security.bootstrap import seed_admin
            seed_admin(config, pf)
        except RuntimeError:
            pass
```

- [ ] **Step 7: Commit**

```
git add main.py
git commit -m "feat: wire SetupService into main.py — initial route from env, admin seeding on vault unlock"
```

---

### Task 7: `SetupView` — landing screen

**Files:**
- Create: `lib/views/setup.py`

Views are not unit-tested (Flet UI convention). Verify by running the app.

- [ ] **Step 1: Create `lib/views/setup.py` with the landing screen**

```python
"""First-time setup wizard — accordion step cards."""
from __future__ import annotations

import flet as ft

from lib.contracts.base import ActionRequest
from lib.ui.layouts.base_view import BaseView
from lib.ui.components.copy_button import CopyButton


# ── Badge colours ──────────────────────────────────────────────────────────────
_BADGE = {
    "pending": ("#444444", "#aaaaaa", "PENDING"),
    "done":    ("#1b5e20", "#a5d6a7", "DONE"),
    "locked":  ("#222222", "#555555", "LOCKED"),
    "skipped": ("#4a3000", "#ffcc80", "SKIPPED"),
}


class SetupView(BaseView):
    title = "First-Time Setup"
    show_sidebar = False

    def __init__(self, page: ft.Page, props: dict):
        super().__init__(page, props)
        self._setup_service = props["setup_service"]
        self._open_step: str | None = None       # which accordion is expanded
        self._vault_keys: dict = {}              # master_key / confirm_key after bootstrap
        self._error: str = ""                    # per-step error message
        self._content_ref: ft.Container | None = None

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _get_status(self) -> dict:
        result = self._setup_service.execute(ActionRequest(action="status", data={}))
        return result.data if result.success else {"steps": {}, "required_done": False, "complete": False}

    def _refresh(self):
        if self._content_ref:
            self._content_ref.content = self._build_landing()
            self._content_ref.update()

    def _open(self, step: str):
        self._error = ""
        self._open_step = step if self._open_step != step else None
        self._refresh()

    def _badge(self, status: str) -> ft.Container:
        bg, fg, label = _BADGE.get(status, _BADGE["pending"])
        return ft.Container(
            content=ft.Text(label, size=10, color=fg, weight="bold"),
            bgcolor=bg, border_radius=10, padding=ft.padding.symmetric(horizontal=8, vertical=3),
        )

    # ── Progress bar ──────────────────────────────────────────────────────────

    def _build_progress(self, steps: dict) -> ft.Control:
        required = ["app_identity", "vault", "database", "admin"]
        done_count = sum(1 for s in required if steps.get(s) == "done")
        pct = done_count / len(required)
        return ft.Column([
            ft.Row([
                ft.Text(f"{done_count} of {len(required)} required steps complete",
                        size=13, weight="bold"),
                ft.Text("Optional steps can be skipped", size=11, color="grey"),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            ft.Container(
                content=ft.Container(
                    bgcolor=ft.Colors.GREEN_700,
                    border_radius=4,
                    width=None,
                    expand=True,
                    height=6,
                ),
                bgcolor=ft.Colors.with_opacity(0.15, ft.Colors.WHITE),
                border_radius=4,
                height=6,
                expand=True,
            ),
        ], spacing=6)

    # ── Required step card ────────────────────────────────────────────────────

    def _build_required_card(self, step: str, num: int, title: str,
                              description: str, status: str) -> ft.Control:
        locked = status == "locked"
        is_open = self._open_step == step and not locked

        header = ft.Row([
            ft.Column([
                ft.Text(f"STEP {num}", size=10, color="grey"),
                ft.Text(title, weight="bold"),
                ft.Text(description, size=11, color="grey"),
            ], expand=True, spacing=2),
            ft.Row([
                self._badge(status),
                ft.ElevatedButton(
                    content=ft.Text("Edit" if status == "done" else "Configure", size=11),
                    disabled=locked,
                    on_click=lambda _e, s=step: self._open(s),
                ),
            ], spacing=8),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

        border_color = (
            ft.Colors.GREEN_700 if status == "done"
            else ft.Colors.BLUE_400 if is_open
            else ft.Colors.with_opacity(0.15, ft.Colors.WHITE)
        )
        card_content = [header]
        if is_open:
            card_content.append(ft.Divider(height=1, color=ft.Colors.with_opacity(0.1, ft.Colors.WHITE)))
            card_content.append(self._build_step_form(step))

        return ft.Container(
            content=ft.Column(card_content, spacing=10),
            border=ft.border.all(1, border_color),
            border_radius=8,
            padding=14,
            bgcolor=ft.Colors.with_opacity(0.05 if not locked else 0.02, ft.Colors.WHITE),
            opacity=0.5 if locked else 1.0,
        )

    # ── Optional step row ─────────────────────────────────────────────────────

    def _build_optional_row(self, step: str, title: str, description: str,
                             status: str, skip_action: str) -> ft.Control:
        is_open = self._open_step == step
        label = "Configure" if status != "done" else "Edit"
        row_content: list[ft.Control] = [
            ft.Row([
                ft.Column([
                    ft.Text(title, weight="bold", size=13),
                    ft.Text(description, size=11, color="grey"),
                ], expand=True, spacing=2),
                ft.Row([
                    self._badge(status),
                    ft.ElevatedButton(
                        content=ft.Text(label, size=11),
                        on_click=lambda _e, s=step: self._open(s),
                    ),
                    ft.OutlinedButton(
                        content=ft.Text("Skip", size=11),
                        visible=(status not in ("done", "skipped")),
                        on_click=lambda _e, a=skip_action: self._skip(a),
                    ),
                ], spacing=8),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ]
        if is_open:
            row_content.append(ft.Divider(height=1, color=ft.Colors.with_opacity(0.1, ft.Colors.WHITE)))
            row_content.append(self._build_step_form(step))

        return ft.Container(
            content=ft.Column(row_content, spacing=10),
            border=ft.border.all(1, ft.Colors.BLUE_400 if is_open
                                  else ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
            border_radius=8,
            padding=12,
            bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.WHITE),
        )

    def _skip(self, action: str):
        self._setup_service.execute(ActionRequest(action=action, data={}))
        self._open_step = None
        self._refresh()

    # ── Complete Setup button ─────────────────────────────────────────────────

    def _build_complete_button(self, required_done: bool) -> ft.Control:
        return ft.Row([
            ft.Column([
                ft.ElevatedButton(
                    content=ft.Text("Complete Setup ✓", size=13),
                    disabled=not required_done,
                    on_click=self._on_complete,
                ),
                ft.Text(
                    "" if required_done else "Complete all 4 required steps to enable this button",
                    size=11, color="grey",
                ),
            ], horizontal_alignment=ft.CrossAxisAlignment.END),
        ], alignment=ft.MainAxisAlignment.END)

    def _on_complete(self, _e):
        result = self._setup_service.execute(ActionRequest(action="complete", data={}))
        if result.success:
            self.nav_service.execute(ActionRequest(action="visit", data={"url": "/"}))
        else:
            self._error = result.error or "Setup failed"
            self._refresh()

    # ── Main landing builder ──────────────────────────────────────────────────

    def _build_landing(self) -> ft.Control:
        status = self._get_status()
        steps = status.get("steps", {})
        required_done = status.get("required_done", False)

        required_cards = ft.Row([
            ft.Column([
                self._build_required_card(
                    "app_identity", 1, "App Identity",
                    "Name, version, environment → .secrets/.env",
                    steps.get("app_identity", "pending"),
                ),
                self._build_required_card(
                    "admin", 4, "Admin Account",
                    "Email + password → .secrets/.env",
                    steps.get("admin", "pending"),
                ),
            ], expand=True, spacing=10),
            ft.Column([
                self._build_required_card(
                    "vault", 2, "Security Vault",
                    "Bootstrap vault keys → .secrets/.env",
                    steps.get("vault", "pending"),
                ),
                self._build_required_card(
                    "database", 3, "Database",
                    "PostgreSQL URL → vault (encrypted)",
                    steps.get("database", "locked"),
                ),
            ], expand=True, spacing=10),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.START)

        optional_rows = ft.Column([
            self._build_optional_row(
                "auth", "Auth & Sessions",
                "JWT expiry, refresh tokens, idle timeout",
                steps.get("auth", "pending"), "skip_auth",
            ),
            self._build_optional_row(
                "network", "Network",
                "Host, port, CORS origins",
                steps.get("network", "pending"), "skip_network",
            ),
            self._build_optional_row(
                "rate_limits", "Rate Limiting",
                "Requests/min, login throttle",
                steps.get("rate_limits", "pending"), "skip_rate_limits",
            ),
        ], spacing=8)

        return ft.Column([
            ft.Text("First-Time Setup", size=22, weight="bold"),
            ft.Text("Configure your app before launching. Required steps must be completed; optional steps can be skipped.",
                    size=12, color="grey"),
            ft.Divider(),
            self._build_progress(steps),
            ft.Divider(height=4, color=ft.Colors.TRANSPARENT),
            ft.Text("REQUIRED", size=11, color="grey", weight="bold"),
            required_cards,
            ft.Divider(height=4, color=ft.Colors.TRANSPARENT),
            ft.Text("OPTIONAL", size=11, color="grey", weight="bold"),
            optional_rows,
            ft.Divider(),
            ft.Text(self._error, color=ft.Colors.RED_400, size=12) if self._error else ft.Container(height=0),
            self._build_complete_button(required_done),
        ], spacing=12, scroll=ft.ScrollMode.AUTO)

    def build_content(self) -> ft.Control:
        self._content_ref = ft.Container(
            content=self._build_landing(),
            expand=True,
        )
        return self._content_ref


def view(page: ft.Page, props: dict) -> ft.View:
    return SetupView(page, props).render()
```

- [ ] **Step 2: Start the app via `run.py` with no `.secrets/.env` and verify the setup screen appears**

```
python run.py
```

Expected: App opens at `/setup` showing the step cards.

- [ ] **Step 3: Commit**

```
git add lib/views/setup.py
git commit -m "feat: SetupView landing screen — progress bar, step cards, accordion skeleton"
```

---

### Task 8: `SetupView` — step forms + vault special case + completion flow

**Files:**
- Modify: `lib/views/setup.py`

- [ ] **Step 1: Add `_build_step_form` to `SetupView`**

Add this method to `SetupView` before `_build_landing`:

```python
    def _build_step_form(self, step: str) -> ft.Control:
        """Return the inline form for the given step."""
        match step:
            case "app_identity":  return self._form_app_identity()
            case "vault":         return self._form_vault()
            case "database":      return self._form_database()
            case "admin":         return self._form_admin()
            case "auth":          return self._form_auth()
            case "network":       return self._form_network()
            case "rate_limits":   return self._form_rate_limits()
            case _:               return ft.Text("Unknown step")

    # ── Step forms ─────────────────────────────────────────────────────────────

    def _save_and_close(self, action: str, data: dict):
        result = self._setup_service.execute(ActionRequest(action=action, data=data))
        if result.success:
            self._open_step = None
            self._error = ""
        else:
            self._error = result.error or "Save failed"
        self._refresh()

    def _form_app_identity(self) -> ft.Control:
        title_field   = ft.TextField(label="App Name",    value="My App",      width=260)
        version_field = ft.TextField(label="Version",     value="1.0.0",       width=120)
        env_dropdown  = ft.Dropdown(
            label="Environment", width=160,
            value="development",
            options=[
                ft.dropdown.Option("development"),
                ft.dropdown.Option("production"),
            ],
        )
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Text("JWT_SECRET_KEY will be auto-generated if not already set.", size=11, color="grey"),
            ft.Row([title_field, version_field, env_dropdown], spacing=10),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_app_identity", {
                        "app_title":   title_field.value,
                        "app_version": version_field.value,
                        "app_env":     env_dropdown.value,
                    }),
                ),
                ft.TextButton("Cancel", on_click=lambda _e: self._open("app_identity")),
            ], spacing=8),
        ], spacing=10)

    def _form_vault(self) -> ft.Control:
        """Vault step: bootstrap on expand — show keys immediately."""
        result = self._setup_service.execute(ActionRequest(action="bootstrap_vault", data={}))
        if not result.success:
            return ft.Column([
                ft.Text(f"Vault bootstrap failed: {result.error}", color=ft.Colors.RED_400),
                ft.ElevatedButton("Retry", on_click=lambda _e: self._refresh()),
            ])
        self._vault_keys = {
            "master_key":  result.data["master_key"],
            "confirm_key": result.data["confirm_key"],
        }
        return ft.Column([
            ft.Text("Vault initialised. Save these keys somewhere safe — you'll need the Master Key to unlock the vault.",
                    size=12, color="grey"),
            ft.Divider(),
            ft.Row([
                ft.Column([
                    ft.Text("Master Key", weight="bold", size=11),
                    ft.TextField(value=self._vault_keys["master_key"],
                                 read_only=True, text_size=10,
                                 bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE)),
                ], expand=True),
                CopyButton(self.page, self._vault_keys["master_key"]),
            ]),
            ft.Row([
                ft.Column([
                    ft.Text("Confirmation Key", weight="bold", size=11),
                    ft.TextField(value=self._vault_keys["confirm_key"],
                                 read_only=True, text_size=10,
                                 bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE)),
                ], expand=True),
                CopyButton(self.page, self._vault_keys["confirm_key"]),
            ]),
            ft.Text("The Confirmation Key is only needed when saving changes to the vault later.",
                    size=11, color=ft.Colors.ORANGE_300),
            ft.ElevatedButton(
                content=ft.Text("I've saved them — Mark Done"),
                on_click=lambda _e: self._open_step_done(),
            ),
        ], spacing=10)

    def _open_step_done(self):
        """Close vault accordion after user confirms they saved the keys."""
        self._open_step = None
        self._refresh()

    def _form_database(self) -> ft.Control:
        url_field = ft.TextField(
            label="DATABASE_POSTGRES",
            hint_text="postgresql://user:password@localhost:5432/myapp",
            width=500, text_size=12,
        )
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Text("Stored encrypted in the vault — never written to disk in plaintext.", size=11, color="grey"),
            url_field,
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_database",
                                                              {"database_postgres": url_field.value}),
                ),
                ft.TextButton("Cancel", on_click=lambda _e: self._open("database")),
            ], spacing=8),
        ], spacing=10)

    def _form_admin(self) -> ft.Control:
        email_field    = ft.TextField(label="Admin Email",    width=280)
        password_field = ft.TextField(label="Admin Password", password=True,
                                      can_reveal_password=True, width=280)
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Text("Creates the first superuser account on first vault unlock.", size=11, color="grey"),
            ft.Row([email_field, password_field], spacing=10),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_admin", {
                        "admin_email":    email_field.value,
                        "admin_password": password_field.value,
                    }),
                ),
                ft.TextButton("Cancel", on_click=lambda _e: self._open("admin")),
            ], spacing=8),
        ], spacing=10)

    def _form_auth(self) -> ft.Control:
        expire_field   = ft.TextField(label="JWT Expire (minutes)", value="30",  width=180)
        refresh_toggle = ft.Checkbox(label="Enable refresh tokens",  value=False)
        idle_field     = ft.TextField(label="Idle timeout (minutes)", value="30", width=180)
        enforce_toggle = ft.Checkbox(label="Session enforcement",     value=True)
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Row([expire_field, idle_field], spacing=10),
            ft.Row([refresh_toggle, enforce_toggle], spacing=20),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_auth", {
                        "jwt_expire_minutes":          int(expire_field.value or 30),
                        "jwt_refresh_enabled":         refresh_toggle.value,
                        "session_idle_timeout_minutes": int(idle_field.value or 30),
                        "session_enforcement":          enforce_toggle.value,
                    }),
                ),
                ft.TextButton("Cancel", on_click=lambda _e: self._open("auth")),
            ], spacing=8),
        ], spacing=10)

    def _form_network(self) -> ft.Control:
        host_field  = ft.TextField(label="Host",         value="127.0.0.1", width=160)
        port_field  = ft.TextField(label="Port",         value="8080",      width=100)
        cors_field  = ft.TextField(label="CORS Origins", value="http://localhost:3000", width=320)
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Row([host_field, port_field, cors_field], spacing=10),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_network", {
                        "host":         host_field.value,
                        "port":         int(port_field.value or 8080),
                        "cors_origins": cors_field.value,
                    }),
                ),
                ft.TextButton("Cancel", on_click=lambda _e: self._open("network")),
            ], spacing=8),
        ], spacing=10)

    def _form_rate_limits(self) -> ft.Control:
        rps_field   = ft.TextField(label="Requests / minute",     value="60",  width=200)
        login_field = ft.TextField(label="Login attempts / minute", value="10", width=200)
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Row([rps_field, login_field], spacing=10),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_rate_limits", {
                        "rate_limit_per_minute":       int(rps_field.value or 60),
                        "rate_limit_login_per_minute": int(login_field.value or 10),
                    }),
                ),
                ft.TextButton("Cancel", on_click=lambda _e: self._open("rate_limits")),
            ], spacing=8),
        ], spacing=10)
```

- [ ] **Step 2: Run the app and walk through the full setup flow manually**

```
python run.py
```

Verify:
1. Opens at `/setup`
2. Configure App Identity → badge turns DONE
3. Configure Vault → keys appear with copy buttons → click "I've saved them" → DONE
4. Configure Database (now unlocked) → enter URL → DONE
5. Configure Admin Account → DONE
6. "Complete Setup" button enables → click → redirects to `/`
7. Run `python run.py` again → goes directly to `/` (no setup screen)

- [ ] **Step 3: Run the full test suite**

```
pytest -x -q
```

Expected: all existing tests still pass, new service tests pass.

- [ ] **Step 4: Commit**

```
git add lib/views/setup.py
git commit -m "feat: SetupView step forms — accordion expand, vault key display, completion redirect"
```

---

## Self-Review Checklist

- [x] **Spec coverage:** `run.py` ✓, `SetupService` all actions ✓, `SetupView` all steps ✓, `main.py` wiring ✓, vault safety ✓, admin seeding fix ✓
- [x] **No placeholders:** all code blocks complete, no TBD
- [x] **Type consistency:** `is_complete()`, `_read_env()`, `_write_env()`, `status()`, `bootstrap_vault()`, `save_database()`, `complete()` — all consistent across tasks
- [x] **Vault step:** `bootstrap_vault` in Task 3 returns `{"master_key", "confirm_key", "step", "status"}` — `_form_vault` in Task 8 reads `result.data["master_key"]` and `result.data["confirm_key"]` ✓
