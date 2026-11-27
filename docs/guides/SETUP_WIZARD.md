---
title: "First-Time Setup Wizard"
category: guide
audience: [developer, agent]
related:
  - GETTING_STARTED.md
  - ../reference/VAULT_USAGE.md
  - SECURITY.md
agent_priority: high
---

# First-Time Setup Wizard

FlexTemplates includes a built-in first-time setup wizard that intercepts the app on first launch,
walks you through configuring it, and marks itself complete so it never runs again.

---

## Entry point

Always start the app with `run.py`, not `main.py`:

```bash
python run.py
```

`run.py` reads `.secrets/.env` directly (zero library imports) and routes to `/setup` when setup
is incomplete. `main.py` has no setup-check logic — running it directly skips the wizard entirely.

---

## The 7 steps

| Step | Required | What it configures |
|---|---|---|
| App Identity | Yes | `APP_TITLE`, `APP_VERSION`, `APP_ENV`, auto-generates `JWT_SECRET_KEY` |
| Vault | Yes | Generates master + confirm keys, creates `.secrets/vault.json` |
| Database | Yes | Stores `DATABASE_POSTGRES` URL encrypted in the vault |
| Admin | Yes | `ADMIN_EMAIL`, `ADMIN_PASSWORD` in `.secrets/.env` |
| Auth | No | `JWT_EXPIRE_MINUTES`, `JWT_REFRESH_ENABLED`, `SESSION_ENFORCEMENT` |
| Network | No | `HOST`, `PORT`, `CORS_ORIGINS` |
| Rate Limits | No | `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_LOGIN_PER_MINUTE` |

All four required steps must be completed before the wizard can mark itself done. Optional steps
can be skipped — they stay at framework defaults.

---

## Step states

| State | Meaning |
|---|---|
| `pending` | Not started |
| `locked` | Prerequisite not met — Database is locked until Vault is done |
| `done` | Completed |
| `skipped` | Explicitly skipped (optional steps only) |

States are stored as `_SETUP_<STEP>=done|skipped` in `.secrets/.env`. The underscore prefix tells
pydantic-settings to ignore these markers — they are tracking flags, not config fields.

---

## Why DATABASE_POSTGRES goes to the vault

Postgres connection URLs contain credentials. `.secrets/.env` is a plaintext file readable by
any process with filesystem access and is intentionally not encrypted. The vault encrypts at
rest — without the master key, `vault.json` is cryptographically useless.

The wizard enforces this ordering: the Database step shows as `locked` until the Vault step is
`done`. After vault bootstrap, the wizard auto-unlocks it using the just-generated key (the one
safe moment to do so), lets you enter the URL, stores it, then relocks the vault when setup
completes.

---

## SetupService actions

`SetupService` follows the `SimpleService` contract. It is available in `props["setup_service"]`.

### `status`

Returns the current state of all steps.

```python
result = setup_service.execute(ActionRequest(action="status", data={}))
# result.data = {
#     "complete": False,
#     "required_done": False,
#     "steps": {
#         "app_identity": "pending",
#         "vault": "done",
#         "database": "pending",   # "locked" if vault not done yet
#         "admin": "pending",
#         "auth": "pending",
#         "network": "pending",
#         "rate_limits": "pending",
#     }
# }
```

### `save_app_identity`

```python
result = setup_service.execute(ActionRequest(action="save_app_identity", data={
    "app_title": "MyApp",
    "app_version": "1.0.0",
    "app_env": "production",   # "development" | "production"
}))
```

Writes `APP_TITLE`, `APP_VERSION`, `APP_ENV` to `.secrets/.env`. Auto-generates
`JWT_SECRET_KEY` if one is not already present. Marks `_SETUP_APP_IDENTITY=done`.

### `bootstrap_vault`

```python
result = setup_service.execute(ActionRequest(action="bootstrap_vault", data={}))
# result.data = {
#     "master_key": "flexvault-mk-...",
#     "confirm_key": "flexvault-ck-...",
#     "status": "done",
# }
```

Generates fresh master + confirm keys, initialises the vault. The keys are shown to the user
once — they must save them somewhere safe. The vault is auto-unlocked immediately after bootstrap
so the Database step can proceed without the user re-entering the key. Marks `_SETUP_VAULT=done`.

### `save_database`

```python
result = setup_service.execute(ActionRequest(action="save_database", data={
    "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
}))
```

Requires the vault to be unlocked (returns `success=False` with `"locked"` in the error if not).
Stores `DATABASE_POSTGRES` in the vault, saves the vault to disk, marks `_SETUP_DATABASE=done`.

### `save_admin`

```python
result = setup_service.execute(ActionRequest(action="save_admin", data={
    "admin_email": "admin@example.com",
    "admin_password": "strongpassword",
}))
```

Writes `ADMIN_EMAIL` and `ADMIN_PASSWORD` to `.secrets/.env`. Marks `_SETUP_ADMIN=done`.

### `save_auth` / `skip_auth`

```python
# Configure auth settings
result = setup_service.execute(ActionRequest(action="save_auth", data={
    "jwt_expire_minutes": 60,
    "jwt_refresh_enabled": True,
    "session_idle_timeout_minutes": 30,
    "session_enforcement": True,
}))

# Or skip (keeps framework defaults)
result = setup_service.execute(ActionRequest(action="skip_auth", data={}))
```

### `save_network` / `skip_network`

```python
result = setup_service.execute(ActionRequest(action="save_network", data={
    "host": "0.0.0.0",
    "port": 8080,
    "cors_origins": "https://myapp.com",
}))
```

### `save_rate_limits` / `skip_rate_limits`

```python
result = setup_service.execute(ActionRequest(action="save_rate_limits", data={
    "rate_limit_per_minute": 120,
    "rate_limit_login_per_minute": 5,
}))
```

### `complete`

```python
result = setup_service.execute(ActionRequest(action="complete", data={}))
# result.data = {"complete": True}
```

Validates that all 4 required steps are `done`. Writes `SETUP_COMPLETE=true` to `.secrets/.env`.
Emits a `setup.complete` event. Locks the vault. After this, `run.py` routes to `/` on every
subsequent launch.

Returns `success=False` with a `"required"` error if any required step is still pending.

---

## What happens after completion

1. `complete` writes `SETUP_COMPLETE=true` and emits `setup.complete`
2. The UI redirects to `/security` so the user can unlock the vault with their master key
3. On next launch `run.py` sees `SETUP_COMPLETE=true` and routes to `/` (normal startup)
4. `main.py` registers databases from env vars — but `DATABASE_POSTGRES` is in the vault,
   not env. It registers inside `_on_vault_unlocked` after the user unlocks SecurityView
5. Admin seeding (`seed_admin`) runs inside `_on_vault_unlocked` after the primary DB
   registers, so it always has a live connection

---

## Completion marker format

`run.py` uses a minimal check with no library imports:

```python
def _setup_complete() -> bool:
    env = Path(".secrets/.env")
    return env.exists() and "SETUP_COMPLETE=true" in env.read_text(encoding="utf-8")
```

To reset the wizard in development, delete the `SETUP_COMPLETE=true` line from `.secrets/.env`
(or delete the file entirely and restart).

---

## Testing SetupService

`SetupService` is testable without any FastAPI or Flet context. See
`tests/services/test_setup_service.py` for the full suite.

```python
from flexkit.services.setup_service import SetupService

def test_save_admin(tmp_path):
    svc = SetupService(env_path=str(tmp_path / ".secrets/.env"))
    result = svc.execute(ActionRequest(action="save_admin", data={
        "admin_email": "admin@example.com",
        "admin_password": "secret",
    }))
    assert result.success
    env = (tmp_path / ".secrets" / ".env").read_text()
    assert "ADMIN_EMAIL=admin@example.com" in env
```

For vault actions, pass a mock `vault_service`:

```python
from unittest.mock import MagicMock
from flexkit.contracts.base import ActionResult

vault_mock = MagicMock()
vault_mock.execute.return_value = ActionResult(
    success=True,
    data={"master_key": "mk-abc", "confirm_key": "ck-xyz"},
)
svc = SetupService(env_path=str(tmp_path / ".secrets/.env"), vault_service=vault_mock)
result = svc.execute(ActionRequest(action="bootstrap_vault", data={}))
assert result.data["master_key"] == "mk-abc"
```
