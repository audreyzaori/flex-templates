# First-Time Setup View — Design Spec

**Date:** 2026-06-09
**Status:** Approved

---

## Goal

A Flet view (`lib/views/setup.py`) that intercepts the app on first launch and guides the user through initial configuration. It writes secrets to the right place (vault vs `.secrets/.env`), marks itself complete, and never re-appears.

---

## Trigger Condition

`run.py` is the application entry point. Before importing `main.py` (which pulls in the full app stack), it reads `.secrets/.env` directly — a zero-import check — and sets `APP_INITIAL_ROUTE=/setup` in the environment if setup is not complete. `main.py` reads this env var inside `flet_main` to decide the first route.

```
python run.py
    │
    ├── .secrets/.env has SETUP_COMPLETE=true?
    │       YES → import main; main()            # normal app
    │       NO  → os.environ["APP_INITIAL_ROUTE"] = "/setup"
    │             import main; main()            # same app, routed to /setup
    └──
```

Deleting `.secrets/.env` resets setup. No other trigger exists — the view is not in the sidebar.

---

## Architecture

**Approach:** New `SetupService(SimpleService)` + `SetupView(BaseView)`. All file I/O lives in the service. The view only calls `setup_service.execute(ActionRequest(...))`.

**Files:**
| File | Change |
|---|---|
| `run.py` | **New** — entry point; checks setup state before starting the full app |
| `lib/services/setup_service.py` | **New** — SetupService |
| `lib/views/setup.py` | **New** — SetupView |
| `main.py` | **Modify** — wire service, read initial route from env, move admin seeding to `_on_vault_unlocked` |

---

## Step Definitions

### Required steps (all 4 must be done before "Complete Setup" enables)

| # | Name | Action | Written to |
|---|---|---|---|
| 1 | App Identity | `save_app_identity` | `.secrets/.env` |
| 2 | Security Vault | `bootstrap_vault` | `.secrets/.env` (vault keys) |
| 3 | Database | `save_database` | **vault** (encrypted) |
| 4 | Admin Account | `save_admin` | `.secrets/.env` |

### Optional steps (can be configured or skipped)

| # | Name | Action | Written to |
|---|---|---|---|
| 5 | Auth & Sessions | `save_auth` | `.secrets/.env` |
| 6 | Network | `save_network` | `.secrets/.env` |
| 7 | Rate Limiting | `save_rate_limits` | `.secrets/.env` |

**Step 3 (Database) depends on Step 2 (Vault).** The database card shows a LOCKED badge and disabled Configure button until `_SETUP_VAULT=done` is present.

---

## SetupService Contract

### `is_complete() -> bool`

Reads `.secrets/.env` and returns `True` if `SETUP_COMPLETE=true` is present. Used at startup before service is in scope.

### `execute(ActionRequest) -> ActionResult`

| Action | Behaviour |
|---|---|
| `status` | Returns step status dict and `complete`/`required_done` flags |
| `save_app_identity` | Writes `APP_TITLE`, `APP_VERSION`, `APP_ENV`, auto-generates `JWT_SECRET_KEY` with `secrets.token_hex(32)` **only if not already present**, writes `_SETUP_APP_IDENTITY=done` |
| `bootstrap_vault` | Delegates to `vault_service.execute(ActionRequest(action="bootstrap"))`. On success: auto-unlocks vault in memory (key was just generated — safe), writes `_SETUP_VAULT=done`. Returns `{"master_key": ..., "confirm_key": ...}` for display |
| `save_database` | Requires vault unlocked. Calls `vault_service.set(DATABASE_POSTGRES=...)` then `vault_service.save()` (no confirm_key required during setup). Writes `_SETUP_DATABASE=done` |
| `save_admin` | Writes `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `_SETUP_ADMIN=done` to `.secrets/.env` |
| `save_auth` | Writes `JWT_EXPIRE_MINUTES`, `JWT_REFRESH_ENABLED`, `SESSION_IDLE_TIMEOUT_MINUTES`, `SESSION_ENFORCEMENT`, `_SETUP_AUTH=done` |
| `save_network` | Writes `HOST`, `PORT`, `CORS_ORIGINS`, `_SETUP_NETWORK=done` |
| `save_rate_limits` | Writes `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_LOGIN_PER_MINUTE`, `_SETUP_RATE_LIMITS=done` |
| `skip_auth` / `skip_network` / `skip_rate_limits` | Writes `_SETUP_<STEP>=skipped` (optional steps only) |
| `complete` | Validates all 4 required steps done → writes `SETUP_COMPLETE=true` → emits `setup.complete` event → locks vault |

### `status` response shape

```json
{
  "complete": false,
  "required_done": false,
  "steps": {
    "app_identity": "done",
    "vault": "done",
    "database": "pending",
    "admin": "pending",
    "auth": "skipped",
    "network": "pending",
    "rate_limits": "pending"
  }
}
```

Step values: `"pending"` | `"done"` | `"skipped"` | `"locked"` (database when vault not done).

### `_SETUP_*` markers

All markers are prefixed with `_` so pydantic-settings ignores them (only declared fields are read). They live in `.secrets/.env` alongside real config values.

### `.env` write strategy

The service reads the current file, updates/inserts lines by key, and rewrites — it never truncates existing values. If `.secrets/.env` does not exist, it is created with parent dirs.

---

## Data Stored per Location

| Key | Location |
|---|---|
| `APP_TITLE`, `APP_VERSION`, `APP_ENV` | `.secrets/.env` |
| `JWT_SECRET_KEY` (auto-generated) | `.secrets/.env` |
| `VAULT_MASTER_KEY`, `VAULT_CONFIRM_KEY` | `.secrets/.env` (written by VaultService.bootstrap) |
| `DATABASE_POSTGRES` | **vault** (encrypted) |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | `.secrets/.env` |
| `JWT_EXPIRE_MINUTES`, `JWT_REFRESH_ENABLED`, etc. | `.secrets/.env` |
| `HOST`, `PORT`, `CORS_ORIGINS` | `.secrets/.env` |
| `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_LOGIN_PER_MINUTE` | `.secrets/.env` |
| `_SETUP_*` markers | `.secrets/.env` |
| `SETUP_COMPLETE=true` | `.secrets/.env` |

---

## View Structure

**`SetupView(BaseView)`**

```
show_sidebar = False        # no nav distractions during setup
show_appbar  = True         # shows app title
```

**Landing screen layout:**
- Progress bar: "N of 4 required steps complete"
- Required steps: 2×2 card grid, each card shows step number, title, destination tag, status badge (PENDING / DONE / LOCKED), Configure button
- Optional steps: compact list rows with Configure + Skip buttons
- "Complete Setup" button (disabled until `required_done=True`)

**Step interaction:** Accordion expand — clicking Configure expands the card inline; one step open at a time. Opening a new step collapses the current one. "Save & Continue" collapses the current step and refreshes status badges.

**Status badges:**
- `PENDING` — grey, Configure enabled
- `DONE` — green, button changes to "Edit"
- `LOCKED` — dark grey, Configure disabled (database before vault)
- `SKIPPED` — muted orange, button changes to "Configure"

**Vault step special case:**

Expanding the vault card immediately calls `bootstrap_vault`. On success the expanded section shows:
- Master Key field (read-only) + copy button
- Confirmation Key field (read-only) + copy button
- Warning: "Save these — you'll need the Master Key to unlock the vault."
- "I've saved them — Mark Done" button

This mirrors `SecurityView._build_show_keys()` exactly.

**Completion flow:**
1. User clicks "Complete Setup"
2. View calls `setup_service.execute(ActionRequest(action="complete"))`
3. Service writes `SETUP_COMPLETE=true`, emits `setup.complete`, locks vault
4. `main.py` event subscriber calls `nav_service.execute(ActionRequest(action="visit", data={"url": "/"}))`
5. Normal app routing resumes

---

## `run.py`

```python
"""Application entry point — routes to /setup on first launch."""
import os
from pathlib import Path


def _setup_complete() -> bool:
    env = Path(".secrets/.env")
    return env.exists() and "SETUP_COMPLETE=true" in env.read_text(encoding="utf-8")


if __name__ == "__main__":
    if not _setup_complete():
        os.environ.setdefault("APP_INITIAL_ROUTE", "/setup")
    from main import main
    main()
```

No `SetupService` import here — just a direct file read so the check costs zero import overhead.

---

## `main.py` Changes

### 1. Wire SetupService

```python
setup_service = SetupService(
    env_path=".secrets/.env",
    vault_service=vault_service,
    events=event_bus,
)
```

Add `"setup_service": setup_service` to the props factory.

### 2. Read initial route from environment

```python
import os

# Resolved once at startup — set by run.py when setup is incomplete.
_initial_route = os.environ.get("APP_INITIAL_ROUTE", "/")

def flet_main(page: ft.Page):
    page.title = config.app_title
    page.theme_mode = ft.ThemeMode.DARK
    nav_adapter.bind_page(page)
    error_adapter.bind_page(page)
    page.on_route_change = lambda e: router.route_change(page)
    page.on_view_pop = lambda e: router.view_pop(page)

    if _initial_route != "/":
        page.go(_initial_route)
    else:
        router.route_change(page)
```

### 3. Move admin seeding to `_on_vault_unlocked`

Since `DATABASE_POSTGRES` is now in the vault (not `.env`), `FrameworkConfig.database_postgres` is empty at startup and `bootstrap.run()` won't seed the admin. After vault unlock registers the DB, seeding must run:

```python
def _on_vault_unlocked(_event):
    # ... existing DB/cache registration ...
    try:
        pf = ConnectionRegistry.get(config.primary_database)
        _ctx["backend"] = _make_backend(pf)
        _ctx["product_service"] = ProductService(pf)
        # Seed admin now that DB is available
        from lib.security.bootstrap import seed_admin
        seed_admin(config, pf)
    except RuntimeError:
        pass
```

---

## Vault Safety

- The vault **never auto-unlocks** under normal operation.
- The setup wizard auto-unlocks **once**, immediately after bootstrap, using the just-generated key. This is safe: the key is in memory, the vault is brand-new and empty, and it re-locks when setup completes.
- The view never reads vault secrets directly — all vault interaction goes through `vault_service.execute(ActionRequest(...))`.
- After setup completes, the user must use `SecurityView` to unlock the vault before the app can connect to the database.

---

## Testing

- `SetupService` is testable in isolation with a tmp `.secrets/.env` path and a mock `VaultService`.
- `SetupView` is not unit-tested (Flet UI convention in this codebase).
- Integration test: full setup flow using a tmp dir, asserting `.secrets/.env` contents and vault state after each step.
- `is_complete()` is tested with a file that has `SETUP_COMPLETE=true` and one that doesn't.
- Database step rejects if vault is not unlocked (service-level guard).

---

## Out of Scope

- Re-running setup after `SETUP_COMPLETE=true` (delete the file to reset)
- Multi-database setup (only primary `DATABASE_POSTGRES`)
- Email/SMTP configuration (not in `FrameworkConfig`)
- Updating config after first setup (that's `SecurityView` + `.env` editing)
