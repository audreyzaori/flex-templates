---
title: "Security Guide"
category: guide
audience: [developer, agent]
related:
  - ../core/ARCHITECTURE.md
  - ../reference/VAULT_USAGE.md
agent_priority: high
---

# Security Guide

FlexTemplates 2.0 ships with five security layers active by default. This guide explains what
each one does, how to configure it, and how to extend it.

---

## How routes are protected

Every `/v1/` route passes through one of two sub-routers built by `make_v1_router(config)` in
`src/flexkit/api/v1.py`:

| Sub-router | Who uses it | Enforces |
|---|---|---|
| `public` | `src/flexkit/api/routes/auth.py` only | Login rate limit |
| `protected` | Every other route module | General rate limit + Bearer JWT |

**The default is protected.** A new file dropped in `src/flexkit/api/routes/` is automatically in the
`protected` sub-router — no `Depends(get_current_user)` required. The only way to opt out is
to add `_PUBLIC_ROUTER = True` at the top of the module.

### Making a route public

```python
# src/flexkit/api/routes/webhooks.py

_PUBLIC_ROUTER = True          # ← this one line moves the whole module to the public router
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

@router.post("/stripe")
def stripe_webhook(payload: dict):
    ...
```

Only do this for endpoints that genuinely need no authentication (webhooks with their own
signature verification, health checks, etc.).

---

## Environment variables

All security variables live in `.secrets/.env` — `AppConfig` and `FrameworkConfig` both read `[".env", ".secrets/.env"]` (later wins), but keep secrets in `.secrets/.env`, not the project root.

| Variable | Default | Effect |
|---|---|---|
| `JWT_SECRET_KEY` | *(none — required)* | Signs and verifies all JWTs. Read from the environment or `.secrets/.env` |
| `APP_ENV` | `development` | `production` → dev fallbacks (SQLite `dev.db`, `create_tables`) raise at startup instead of warning |
| `DEV_NAV` | `false` | `true` → show the orange dev-navigation FAB |
| `ALLOW_DEV_SECRET` | `false` | `true` → permit the public dev secret (developer machine only; warns) |
| `JWT_EXPIRE_MINUTES` | `30` | Access token lifetime |
| `JWT_REFRESH_ENABLED` | `false` | `true` → login returns a refresh token (needs `SESSION_ENFORCEMENT=true`); `/refresh` endpoint active |
| `JWT_REFRESH_EXPIRE_MINUTES` | `10080` | Refresh token lifetime (7 days) |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:8080` | Comma-separated allowed origins |
| `RATE_LIMIT_PER_MINUTE` | `60` | Max requests/min per IP on protected routes |
| `RATE_LIMIT_LOGIN_PER_MINUTE` | `5` | Max login attempts/min per IP, and separately per username (so rotating IPs does not help) |
| `TRUSTED_PROXY` | `false` | Key rate limits on the last `X-Forwarded-For` hop (only behind your own proxy) |
| `SESSION_ENFORCEMENT` | `true` | `false` → skip revocation check on every request (dev/migration only) |
| `SINGLE_SESSION_MODE` | `false` | `true` → each login revokes all prior sessions for that user |
| `SESSION_IDLE_TIMEOUT_MINUTES` | `30` | How long a session can be idle before `/refresh` rejects it |
| `SESSION_CLEANUP_HOUR` | `3` | Hour of day (UTC) the nightly expired-session cleanup runs |

### Minimal `.secrets/.env` for beta deployment

```bash
JWT_SECRET_KEY=<generate with: python -c "import secrets; print(secrets.token_hex(32))">
CORS_ORIGINS=https://app.example.com
RATE_LIMIT_PER_MINUTE=60
RATE_LIMIT_LOGIN_PER_MINUTE=5
SESSION_ENFORCEMENT=true
```

---

## JWT configuration

`src/flexkit/auth/jwt_handler.py` resolves the secret once per process through `AppConfig`
(environment variable first, then `.secrets/.env`). `main.py` and
`flexkit.factory.app_factory.create_app` call `get_secret()` before mounting routes, so a missing or
weak key (empty, shorter than 32 bytes, containing `change-me`, or the public dev default
`dev-secret-change-me`) raises `RuntimeError` **at startup**, not on the first login — unless
`ALLOW_DEV_SECRET=true`, which only warns and is itself fatal when `APP_ENV=production`. There is no strict/non-strict switch any more;
`JWT_STRICT` is ignored if still present in an old `.env`.

### Generating a production secret

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Paste the output as `JWT_SECRET_KEY` in `.secrets/.env`.

---

## CORS

`CORSMiddleware` is added in `main.py` using `config.cors_origins`. The middleware reads the
comma-separated string and converts it to a list at startup.

```bash
# .secrets/.env
CORS_ORIGINS=https://app.example.com,https://admin.example.com
```

For local development the defaults (`http://localhost:3000,http://localhost:8080`) cover the
most common dev server ports. Add any port you run a frontend on.

**`allow_credentials=True` is set** — cookies and `Authorization` headers work cross-origin.
If you set `CORS_ORIGINS=*` (all origins) you cannot use credentials; browsers will reject
the preflight. Specify explicit origins instead.

---

## Rate limiting

`src/flexkit/api/rate_limiter.py` implements a sliding-window rate limiter keyed by client IP.

- **Redis backend** — used automatically when `CacheRegistry` has a `"redis"` adapter
  registered. Uses a sorted-set pipeline (atomic, safe for multi-process deployments).
- **In-memory fallback** — used when Redis is not available. Safe for single-process
  deployments and all test runs.

The two limiters created by `make_v1_router`:

```python
# src/flexkit/api/v1.py
trusted = config.trusted_proxy
general_limiter = RateLimiter(limit=config.rate_limit_per_minute, trusted_proxy=trusted)        # protected routes
login_limiter   = RateLimiter(limit=config.rate_limit_login_per_minute, trusted_proxy=trusted)  # login only
```

When the limit is exceeded the response is `HTTP 429 Too many requests`.

Clients are keyed by `client_key(request)`: the socket peer address (`"unknown"` if
absent). `X-Forwarded-For` is client-controlled, so it is ignored unless
`TRUSTED_PROXY=true`; then the right-most hop (the one your proxy appended) is used.
Enable it only when every request passes through exactly one proxy you control.

### Known limits

- **Open WebSockets close within `SESSION_RECHECK_SECONDS` (30s) of revocation, not instantly.**
  A watchdog re-validates the token and closes the socket with code 4001 after logout,
  password reset, expiry or deactivation. A revoked client can still send for up to that long.
- **Non-`user:` WebSocket rooms are open to any authenticated user by default.** Only
  `user:<id>[:...]` rooms are restricted (owner, superuser or admin). Replace the rule with
  `flexkit.api.routes.ws.set_room_policy(fn)` where `fn(room_id, caller) -> bool`.
- **WebSocket token delivery.** Send the JWT in the `Sec-WebSocket-Protocol` header (the
  `?token=` query form was removed: URLs end up in logs). Without it, the socket is accepted and the first message
  must be `{"type": "auth", "payload": {"token": "<JWT>"}}` within `FIRST_MESSAGE_AUTH_SECONDS`
  (5s); anything else closes it with 4001.
- **Limits.** At most 20 staged operations may be pending at once (`StagingService(max_pending=20)`);
  a WebSocket may send at most 20 messages/second (`MAX_MESSAGES_PER_SECOND`), else it is closed with 1008.
- **A stage holds a database write transaction.** SQLite allows one writer, so the default TTL is
  30s there (300s on other databases) and a timer releases abandoned stages; confirm or cancel promptly.
- **WebSocket frames over 64 KiB** (`MAX_FRAME_BYTES`) close the socket with code 1009. Token checks
  run in a worker thread so they never block the event loop.
- **Forgot-password never reveals whether an email is registered.** A failing mail sender is logged,
  not returned. DB-write timing still differs for known emails.
- **Staged operations are in-process only.** Staging tokens and their units of work live in
  the `StagingService` instance, so they are lost on restart and not shared across workers.
Idle clients are pruned from the in-memory store once per window.

### Using RateLimiter on a custom endpoint

```python
from fastapi import Depends
from flexkit.api.rate_limiter import RateLimiter

_strict_limiter = RateLimiter(limit=10, window=60)  # 10 req/min

@router.post("/expensive-operation")
def expensive(_, __=Depends(_strict_limiter)):
    ...
```

The `window` parameter (default 60 seconds) sets the sliding window size. Timestamps older
than `window` seconds are evicted before each check.

---

## Auth flow reference

### Basic (access token only)

```
POST /v1/auth/login
  form: username=alice&password=correct-horse
  → 200 {"access_token": "eyJ...", "token_type": "bearer"}

GET /v1/users
  header: Authorization: Bearer eyJ...
  → 200 [...]

POST /v1/auth/logout
  header: Authorization: Bearer eyJ...
  → 200 {"detail": "Logged out"}

GET /v1/users
  header: Authorization: Bearer eyJ...  (same token)
  → 401 {"detail": "Session revoked or expired"}
```

### With refresh tokens (`JWT_REFRESH_ENABLED=true`)

```
POST /v1/auth/login
  → 200 {"access_token": "eyJ...", "refresh_token": "eyJ...", "token_type": "bearer"}

POST /v1/auth/refresh
  body: {"refresh_token": "eyJ..."}
  → 200 {"access_token": "eyJ_new...", "token_type": "bearer"}
    (new access token, same refresh token, idle timer reset)
  → 401 {"detail": "Session idle timeout — please log in again"}
    (if idle for longer than SESSION_IDLE_TIMEOUT_MINUTES)
```

The JWT payload contains `sub` (user UUID), `roles`, `is_superuser`, and `jti` (session ID).
`get_caller` in `src/flexkit/auth/caller.py` decodes the token, checks revocation when
`session_enforcement=True`, and returns a typed `Caller` object.

---

### Passwords and reset

- Passwords must be at least `MIN_PASSWORD_LENGTH` (10) characters and at most 72 bytes (bcrypt limit) — enforced on create, staged create,
  register and reset (`flexkit/services/user_service.py`). Empty passwords are rejected.
- Login runs a bcrypt check even for unknown usernames (against a dummy hash), so response
  time does not reveal whether an account exists.
- A reset token is consumed by one conditional `UPDATE` — a double submit succeeds once.
  The new password, the token consume and revoking **all** the user's sessions commit in one
  transaction.
- `POST /v1/auth/logout` returns 500 if the session row cannot be revoked (DB error), instead
  of pretending success.

---

## The Caller object

`Caller` is the typed auth object returned by `get_caller`. It replaces the old
`get_current_user` dict dependency and the removed `require_roles` factory.

```python
from flexkit.auth.caller import Caller, get_caller, get_optional_caller
```

### Properties

| Property | Type | Description |
|---|---|---|
| `.id` | `str` | User UUID from the JWT `sub` claim |
| `.roles` | `list[str]` | Role names |
| `.is_superuser` | `bool` | True → bypasses all role checks automatically |
| `.is_guest` | `bool` | True for `GuestCaller` (unauthenticated requests) |
| `.jti` | `str \| None` | Session ID from the JWT |

### Role checks — `.require()`

Raises HTTP 403 if the caller lacks all listed roles. Superusers always pass.

```python
@router.post("/admin/users")
def create_user(caller: Caller = Depends(get_caller)):
    caller.require("admin")          # 403 if missing; superuser skips the check
    ...
```

Pass multiple roles — caller needs at least one:

```python
caller.require("admin", "superadmin")
```

### Ownership guard — `.guard()`

Raises HTTP 403 unless the caller owns the resource, is a superuser, or holds a bypass role.

```python
@router.delete("/posts/{post_id}")
def delete_post(post_id: str, post=Depends(get_post), caller: Caller = Depends(get_caller)):
    caller.guard(post["owner_id"])   # 403 unless caller.id == owner_id or is_superuser
    ...
```

Add `bypass_roles` for roles that should have cross-user access (e.g. moderators):

```python
caller.guard(post["owner_id"], bypass_roles=["moderator"])
```

### Public / demo routes — `get_optional_caller`

Returns an authenticated `Caller` when a token is present; returns `GuestCaller` when not.

```python
@router.get("/products")
def list_products(caller: Caller = Depends(get_optional_caller)):
    if caller.is_guest:
        return repo.list_public()
    return repo.list_all()
```

### GuestCaller sentinel

`GuestCaller.id` is always the string `"guest"` and `is_guest` is `True`. Services can check
this to block unauthenticated access from within business logic:

```python
def list_orders(self, caller):
    if caller.is_guest:
        raise PermissionError("Login required")
    ...
```

`GuestCaller.require()` and `.guard()` always raise 403 — guests can never pass an auth check.

### Backward compat: `get_current_user`

`get_current_user` in `src/flexkit/auth/dependencies.py` remains as a thin alias. It delegates to
`get_caller` and returns the same dict it always did:

```python
{"id": "...", "roles": [...], "is_superuser": False, "jti": "..."}
```

Existing code using `Depends(get_current_user)` keeps working. New endpoints should use
`get_caller` directly. `require_roles` is removed — use `caller.require()` instead.

---

## Session lifecycle enforcement

Every login writes a `UserSession` row to the database. On every authenticated request,
`get_caller` calls `SessionRepository.is_revoked(jti)` and returns 401 if the session
has been revoked. This means logout and forced-revocation actually work — a revoked token is
rejected before it would naturally expire.

### How a session is born and dies

```
login                → UserSession row created (jti = access token ID)
  └─ refresh         → jti rotated in place, last_activity_at updated
  └─ logout          → is_revoked = True
  └─ token expires   → cleanup_expired() removes the row after a grace period
```

`UserSession` lives in `src/flexkit/models/session.py`. Its `meta` JSON column holds refresh state:
`{"refresh_jti": "...", "refresh_expires_at": "...", "last_activity_at": "..."}`.

### Configuration

```bash
# .secrets/.env

# Enforcement (default: on — turn off only for zero-downtime migration of old tokens)
SESSION_ENFORCEMENT=true

# One active session per user — new login kicks all other devices
SINGLE_SESSION_MODE=false

# Refresh token idle timeout — reject refresh if user hasn't touched the app in N minutes
SESSION_IDLE_TIMEOUT_MINUTES=30

# Refresh tokens (off by default — turn on for mobile/SPA clients)
JWT_REFRESH_ENABLED=true
JWT_REFRESH_EXPIRE_MINUTES=10080   # 7 days

# Absolute session age cap — refresh cannot extend a session past this (default 720 = 30 days)
SESSION_ABSOLUTE_MAX_HOURS=720

# Nightly cleanup (UTC hour — 3 AM default)
SESSION_CLEANUP_HOUR=3
```

### Turning enforcement off temporarily

Set `SESSION_ENFORCEMENT=false` to stop the revocation check without touching the database.
Useful during a zero-downtime migration where old tokens lack a `jti` claim. Tokens without
`jti` also bypass the check automatically even when enforcement is on — they can't be
individually revoked, but they will expire naturally.

### Single session mode

```bash
SINGLE_SESSION_MODE=true
```

When this is on, every successful login calls `revoke_all_for_user(user_id)` before creating
the new session. All other devices are immediately locked out. The user's next request on any
other device gets 401 and must log in again.

### Token claims and legacy tokens

Roles, `is_superuser` and `is_active` are read from the database on every request, never from
the token. Access tokens without a `"type": "access"` claim (minted before typed tokens
existed) are rejected with 401, so users holding one must log in again. `/auth/refresh` also
requires the refresh token's `sub` to match the session's user and rejects sessions older than
`SESSION_ABSOLUTE_MAX_HOURS`.

### Refresh tokens and idle timeout

Refresh tokens let short-lived access tokens be renewed without re-entering credentials.
The idle gate on `/v1/auth/refresh` is the enforcement point:

```
last_activity_at + SESSION_IDLE_TIMEOUT_MINUTES < now  →  401 "idle timeout"
```

`last_activity_at` is updated on every successful `/refresh` call. It is **not** updated on
regular API calls — only on explicit token refresh. If you need activity-based session
extension, call `/refresh` from your client whenever the user does something meaningful.

### Customising the cleanup job

The nightly cleanup runs inside `create_app` via `TaskScheduler` (APScheduler). It calls
`SessionRepository.cleanup_expired()` with two grace windows:

| Grace | Default | Deletes rows where |
|---|---|---|
| `expired_grace_days` | 1 | `expires_at < now - 1 day` |
| `revoked_grace_days` | 7 | `is_revoked=True AND updated_at < now - 7 days` |

To tighten or loosen these, override `_register_cleanup_scheduler` in `src/flexkit/factory/app_factory.py`
or pass different arguments when calling `repo.cleanup_expired()`:

```python
# Aggressive cleanup: expired rows gone same day, revoked within 24 hours
def _cleanup_job():
    from flexkit.database.session import ConnectionRegistry
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(ConnectionRegistry.get())
    repo.cleanup_expired(expired_grace_days=0, revoked_grace_days=1)
```

The cleanup only runs when `database_postgres` is set. It does not run in Flet desktop mode
or test environments.

### Adding session data to tokens

The `meta` column is yours to extend. `create_session` accepts any dict as `meta`:

```python
repo.create_session(
    user_id=user_id,
    jti=access_jti,
    expires_at=access_expires,
    client_ip=request.client.host,
    meta={
        "refresh_jti": refresh_jti,
        "refresh_expires_at": ...,
        "last_activity_at": ...,
        "device": request.headers.get("User-Agent"),   # your addition
        "tenant_id": user_data["tenant_id"],           # your addition
    },
)
```

Anything you store in `meta` is readable via `SessionRepository.find_by_refresh_jti` (returns
the full serialised row including `meta`).

---

## Threat model

**Principle: two independent failures.** The vault (`.secrets/vault.json`) is Fernet-encrypted
(`security/crypto.py`); the key (`VAULT_MASTER_KEY`) is read from `.secrets/.env` or the
environment. The file alone is ciphertext and the key alone decrypts nothing, so an attacker
needs both. Caveat: both default to the same `.secrets/` directory, so a leak of the whole
directory is a leak of both. Keep the key in the environment, or on a different volume or host,
when that matters.

| What leaks (alone) | What the attacker gets |
|---|---|
| Vault file | Ciphertext only. Useless without the vault key. |
| Vault key (`VAULT_MASTER_KEY`) | Nothing without the vault file. |
| `JWT_SECRET_KEY` | Can sign tokens, but each access token must carry a `jti` matching a live, unrevoked server-side session row (`session_enforcement`, default on) whose `user_id` equals the token's `sub`. A forged token therefore needs a live session **and** the same user id as that session. Roles and `is_superuser` are re-read from the database on every request (when `session_enforcement` is on), so the token cannot claim them. |
| DB dump | User rows with bcrypt password hashes (offline cracking only) and session rows (`jti` values, not signed tokens). Cannot mint a usable token without the JWT secret. |
| Refresh token | One session, until its next rotation. Replaying an already-rotated refresh token revokes the whole session (`SessionRepository`, reuse detection). |

### Why `JWT_SECRET_KEY` is plaintext in `.secrets/.env`

`get_secret()` reads the key from `AppConfig` (env, then `.secrets/.env`) at startup, with no
vault involved. The exception is
acceptable (project decision) because the secret is not sufficient on its own: `_build_caller`
rejects tokens without a `jti`, tokens whose session is revoked or expired, and tokens whose `sub`
differs from the session's `user_id`, so an attacker also needs a live session row of the user they
impersonate. Roles, `is_superuser` and `is_active` are loaded from the database per request, so a forged token cannot escalate privileges. Rotating the key is still advisable after a leak.
`get_secret()` additionally refuses weak or placeholder keys
(under 32 bytes) unless `ALLOW_DEV_SECRET=true`, which is forbidden when `APP_ENV=production`.

### `session_enforcement=False`

With enforcement off, no session lookup happens and a jti-less token is accepted. The JWT secret
alone then suffices to forge any user's token, including an admin's. Do not disable it in
production; it exists only for migrating old tokens.

### Agents and MCP

The agent/MCP path (`flexkit.agents`) is in-process and trusted. It uses no JWT; it can reach only the services the host explicitly passes in. Run it only in a process you
trust. Agents and LLMs must never read `.secrets/` (neither `.env` nor `vault.json`); give them
service handles, never credentials.

---

## Security test coverage

Three core test files ship with the framework and run on every `pytest` invocation:

| File | What it verifies |
|---|---|
| `tests/test_security_contract.py` | All routes are under `/v1/`; login is reachable without Bearer; every other endpoint returns 401 without Bearer |
| `tests/test_security_behaviour.py` | Full auth flow; 401 on no/bad token; 429 on rate-limit breach |
| `tests/test_security_cors.py` | Allowed origin gets CORS headers; blocked origin doesn't; credentials header present |

`test_security_contract.py` is a living regression guard — if a developer adds an
unprotected route, `test_protected_endpoints_require_bearer_token` fails immediately.

Session-specific tests:

| File | What it verifies |
|---|---|
| `tests/auth/test_session_lifecycle.py` | Full login → refresh → logout → 401 flow |
| `tests/auth/test_session_enforcement.py` | Revoked jti → 401; enforcement=false skips check; legacy tokens (no jti) pass |
| `tests/repositories/test_session_repository_extended.py` | `revoke_all_for_user`, `find_by_refresh_jti`, `update_access`, `cleanup_expired` |

### Testing your own code with enforcement

The test suite sets `SESSION_ENFORCEMENT=false` by default (`tests/conftest.py`) so existing
tests that don't create session rows are unaffected. To write a test that exercises enforcement,
opt in explicitly:

```python
def test_my_protected_flow(http_factory, monkeypatch):
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    # ... create a UserSession row or go through /login first ...
    # ... then call your endpoint ...
```

If you call a protected endpoint with `session_enforcement=True` and the token has no
matching `UserSession` row (e.g. a token minted directly with `create_token`), the request
gets 401. Either go through the login endpoint or create the row directly:

```python
from flexkit.repositories.session_repository import SessionRepository
from datetime import datetime, timedelta, timezone

repo = SessionRepository(http_factory)
repo.create_session(
    user_id=user_id,
    jti=jti,
    expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
)
```
