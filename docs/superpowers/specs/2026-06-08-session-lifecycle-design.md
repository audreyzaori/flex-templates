# Session Lifecycle Enforcement Design

**Date:** 2026-06-08
**Status:** Approved
**Relates to:** `docs/superpowers/specs/2026-06-07-erp-security-foundation-design.md`

---

## Problem Statement

The ERP security foundation (Tasks 1–9) added `SessionRepository` with `is_revoked()`, but the
revocation check is never wired into the auth path. A token can be revoked in the database yet
continue authenticating successfully until it naturally expires. This spec closes that gap.

### Gap Summary

| What exists | What is missing |
|---|---|
| `SessionRepository.is_revoked(jti)` | `get_current_user` never calls it |
| `UserSession` model with `jti`, `is_revoked`, `expires_at` | Login never creates `UserSession` rows |
| `SessionRepository.revoke(jti)` | No logout endpoint |
| JWT tokens carry `jti` claim | No refresh endpoint |

---

## Section 1 — Data Model + Config

### `UserSession` — additive `meta` column

Add a nullable JSONB column to `user_sessions`. Existing rows (currently zero in production —
this is a new feature) keep `meta = NULL`, which is treated as an absent refresh block.

```python
# lib/models/session.py — add this column
from sqlalchemy import JSON
meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
```

**`meta` schema (set at login, updated on refresh):**

```json
{
  "refresh_jti": "uuid4-string",
  "refresh_expires_at": "2026-06-15T03:00:00+00:00",
  "last_activity_at": "2026-06-08T14:22:00+00:00"
}
```

`meta` is `NULL` when `jwt_refresh_enabled = False` — the idle check is skipped if `meta` is absent.

### Alembic migration

```python
# alembic/versions/xxxx_add_user_session_meta.py
op.add_column("user_sessions", sa.Column("meta", postgresql.JSONB, nullable=True))
```

For SQLite (test environment), use `sa.JSON` instead of `postgresql.JSONB`. The migration detects
dialect: `if op.get_context().dialect.name == "postgresql": use JSONB else use JSON`.

### New `FrameworkConfig` fields

```python
# lib/factory/config.py — add to Auth section
session_enforcement: bool = True
single_session_mode: bool = False
session_idle_timeout_minutes: int = 30
```

| Field | Default | Effect when False/0 |
|---|---|---|
| `session_enforcement` | `True` | Skips `is_revoked()` in `get_current_user` — backwards-compatible |
| `single_session_mode` | `False` | Allows multiple concurrent sessions per user |
| `session_idle_timeout_minutes` | `30` | Configures the idle window; only active when `jwt_refresh_enabled=True` |

---

## Section 2 — Auth Flow Changes

### Login (`POST /v1/auth/login`)

Current flow: authenticate user → create access token → return `{"access_token": ..., "token_type": "bearer"}`.

New flow when `session_enforcement=True`:

1. Authenticate user (unchanged).
2. If `single_session_mode=True`: call `SessionRepository.revoke_all_for_user(user_id)`.
3. Generate access token with `jti = uuid4()`.
4. If `jwt_refresh_enabled=True`: generate refresh token with its own `jti`.
5. Call `SessionRepository.create_session(user_id, jti=access_jti, expires_at=..., meta=...)`.
   - `meta` is set only when `jwt_refresh_enabled=True`; otherwise `NULL`.
6. Return `{"access_token": ..., "refresh_token": ..., "token_type": "bearer"}`.
   - `refresh_token` key is omitted when `jwt_refresh_enabled=False`.

When `session_enforcement=False`: skip steps 2–5; behaviour is identical to the current baseline.

### `get_current_user` (`lib/auth/dependencies.py`)

Add revocation check after token decode, gated on config:

```python
def get_current_user(
    token: str = Depends(_oauth2_scheme),
    config: FrameworkConfig = Depends(get_config),
) -> dict:
    payload = decode_token(token)          # raises JWTError → 401 (unchanged)
    user_id = payload.get("sub")
    jti = payload.get("jti")

    if config.session_enforcement and jti:
        repo = SessionRepository(ConnectionRegistry.get())
        if repo.is_revoked(jti):
            raise HTTPException(401, "Session revoked or expired",
                                headers={"WWW-Authenticate": "Bearer"})

    return {"id": user_id, "roles": ..., "is_superuser": ..., "jti": jti}
```

**Performance note:** `is_revoked()` is a single indexed lookup on `user_sessions.jti` (already indexed). The cost is one DB round-trip per authenticated request. Acceptable for the target workload; a Redis cache layer can be added later without changing this interface.

**When `session_enforcement=False`:** the `if` block is skipped entirely — no DB hit, identical behaviour to the current implementation.

**When token has no `jti`:** the `if` block is also skipped (tokens minted before this change remain valid until they expire naturally).

### `POST /v1/auth/refresh` (new endpoint)

Only registered when `jwt_refresh_enabled=True`.

```
POST /v1/auth/refresh
Body: {"refresh_token": "<jwt>"}
Response 200: {"access_token": "...", "token_type": "bearer"}
Response 401: session revoked / expired / idle timeout exceeded
```

Flow:
1. Decode and validate refresh token → extract `sub`, `jti` (this is the refresh_jti).
2. Call `SessionRepository.find_by_refresh_jti(refresh_jti)` → 401 if not found or `is_revoked`.
3. Check `meta.last_activity_at + session_idle_timeout_minutes < now` → 401 "Session idle timeout" if true.
4. Generate new access token with new `jti`.
5. Call `SessionRepository.update_access(refresh_jti, new_jti, new_expires_at)` — updates `jti` + `meta.last_activity_at` in place; `refresh_jti` stays the same (no refresh rotation).
6. Return new access token.

### `POST /v1/auth/logout` (new endpoint)

```
POST /v1/auth/logout
Headers: Authorization: Bearer <access_token>
Response 200: {"detail": "Logged out"}
Response 401: invalid or missing token
```

Flow:
1. `get_current_user` runs normally (validates + checks revocation).
2. Extract `jti` from `current_user`.
3. Call `SessionRepository.revoke(jti)` → sets `is_revoked=True`.
4. Return 200.

If the session row is not found (e.g., `session_enforcement=False` — no row was ever created),
`revoke()` returns `False` and the endpoint still returns 200 (idempotent by design; token expires naturally).

---

## Section 3 — Repository Changes

### New `SessionRepository` methods

```python
def revoke_all_for_user(self, user_id: uuid.UUID) -> int:
    """Set is_revoked=True on all active (non-revoked, non-expired) sessions for user.
    Returns count of sessions revoked. Used by single_session_mode."""

def find_by_refresh_jti(self, refresh_jti: str) -> dict | None:
    """Find active session by meta->>'refresh_jti'. Returns None if not found or revoked."""

def update_access(self, refresh_jti: str, new_jti: str, new_expires_at: datetime) -> bool:
    """Rotate access token within existing session row:
    - Set jti = new_jti
    - Set expires_at = new_expires_at
    - Set meta['last_activity_at'] = now UTC
    Returns False if session not found."""
```

**JSONB query note:** On PostgreSQL, `find_by_refresh_jti` uses:

```python
s.query(UserSession).filter(
    UserSession.meta["refresh_jti"].astext == refresh_jti
)
```

On SQLite (test environment), `JSON` columns support the same `.astext` operator via SQLAlchemy's
cross-dialect JSON type — no separate code path needed.

### Session cleanup

Expired and revoked rows accumulate. Add a nightly cleanup job to the existing `Scheduler`
(no new infrastructure):

```python
# Registered in main.py / create_app alongside other scheduled jobs
@scheduler.scheduled_job("cron", hour=3, minute=0)
def cleanup_expired_sessions():
    repo = SessionRepository(ConnectionRegistry.get())
    repo.cleanup_expired(
        expired_grace_days=1,   # keep expired rows 1 day after expiry
        revoked_grace_days=7,   # keep revoked rows 7 days for audit
    )
```

New `SessionRepository` method:

```python
def cleanup_expired(self, expired_grace_days: int = 1, revoked_grace_days: int = 7) -> int:
    """Delete rows that are safe to remove. Returns count deleted."""
```

Cleanup cron is opt-in — only registered when `database_postgres` is set (skipped in Flet desktop mode).

---

## Section 4 — Error Handling

### DB unavailable during revocation check

`is_revoked()` opens a session; if the DB is unreachable, `SessionFactory.session()` raises.
The exception propagates up to `get_current_user`, where it becomes an unhandled 500.

**Chosen behaviour:** fail closed (return 401, not 500):

```python
try:
    if repo.is_revoked(jti):
        raise HTTPException(401, ...)
except HTTPException:
    raise          # re-raise 401 as-is
except Exception:
    raise HTTPException(503, "Auth service temporarily unavailable",
                        headers={"WWW-Authenticate": "Bearer"})
```

503 is preferable to 500 because it signals a transient condition to clients and proxies.

### Refresh token not present in DB

Refresh endpoint returns 401 "Session not found" — indistinguishable from "session revoked"
to avoid leaking whether a jti ever existed.

### `cleanup_expired` failure

Scheduler jobs catch all exceptions and log them; a failed cleanup is non-fatal. The job will
retry on the next scheduled run.

---

## Section 5 — Testing

### `tests/auth/test_session_lifecycle.py`

End-to-end flow tests using `TestClient` + `http_factory`:

- `test_login_creates_session_row` — after login, `UserSession` row exists in DB
- `test_valid_token_accesses_protected_route` — access token works on protected endpoint
- `test_refresh_rotates_access_token` — refresh returns a different access token
- `test_logout_revokes_session` — after logout, old access token returns 401
- `test_single_session_mode_evicts_prior_session` — second login with `single_session_mode=True` revokes first session's token
- `test_idle_timeout_blocks_refresh` — `last_activity_at` set 31+ minutes in the past → refresh returns 401

### `tests/auth/test_session_enforcement.py`

Config-gate tests:

- `test_enforcement_false_skips_revocation` — revoke session row manually, token still authenticates when `session_enforcement=False`
- `test_revoked_jti_returns_401` — revoke via `SessionRepository.revoke()`, next request returns 401
- `test_token_without_jti_passes_enforcement` — legacy token (no `jti` claim) passes even when `session_enforcement=True`
- `test_db_unavailable_returns_503` — mock `is_revoked` to raise, expect 503 not 500

### `tests/repositories/test_session_repository_extended.py`

Repo-level unit tests:

- `test_revoke_all_for_user_returns_count` — creates 3 sessions, `revoke_all_for_user` returns 3
- `test_revoke_all_does_not_touch_other_users` — user B's sessions untouched
- `test_find_by_refresh_jti_returns_none_for_revoked` — revoked session not returned
- `test_update_access_rotates_jti_and_last_activity` — new jti written; `last_activity_at` updated; refresh_jti unchanged
- `test_cleanup_expired_respects_grace_days` — rows outside grace window deleted; recent rows preserved

---

## Implementation Order

Tasks are sequentially dependent:

1. Alembic migration (`meta` column)
2. `FrameworkConfig` new fields
3. `SessionRepository` new methods (`revoke_all_for_user`, `find_by_refresh_jti`, `update_access`, `cleanup_expired`)
4. Login endpoint — create session row + single_session_mode
5. `get_current_user` — revocation check
6. Logout endpoint
7. Refresh endpoint (only when `jwt_refresh_enabled=True`)
8. Cleanup scheduler job
9. Tests (all three test files)
