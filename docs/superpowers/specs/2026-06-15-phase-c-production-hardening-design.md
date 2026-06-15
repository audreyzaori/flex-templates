# Phase C: Production Hardening Design

**Goal:** Close four production gaps: per-user rate limits, immutable audit trail, idempotent POST safety, and vault key rotation.

## What we're building

Four independent additive features. None change existing behavior when not used.

## Architecture

**Per-user rate limiting:** `UserRateLimiter(RateLimiter)` subclass that keys on `caller.id` instead of IP. The existing `RateLimiter` gets a `_check(key: str)` method extracted from its Redis/local dispatch logic. `UserRateLimiter` overrides `__call__(self, request, caller)` — it adds `caller: Caller = Depends(get_caller)` to the signature so FastAPI injects it. Slots into `v1.py`'s protected router as an additional dependency.

**Audit log:** `AuditLog` SQLAlchemy model → `AuditRepository` → `AuditService(SimpleService)` → `GET /v1/audit` endpoint (admin-only). Services that want audit trails call `audit_service.log(user_id, action, resource_type, resource_id, before, after, client_ip)` directly — no decorator magic, fully explicit and testable.

**Idempotency:** `IdempotencyMiddleware(BaseHTTPMiddleware)` reads the `Idempotency-Key` header, checks Redis for a cached response, returns it if found, else processes and caches the response (24h TTL). Applied globally to `POST/PATCH/PUT`. Skipped for unauthenticated requests and when Redis is unavailable.

**Vault rotation:** New `rotate_master_key` action on `VaultService`. Takes `old_key` + `new_key`, re-encrypts all vault contents with the new key, writes `vault.json`, then updates `VAULT_MASTER_KEY` in `.secrets/.env`.

## Components

- Modify `lib/api/rate_limiter.py` — extract `_check(key)` method; add `UserRateLimiter` subclass
- Modify `lib/api/v1.py` — add `UserRateLimiter` as dependency on protected router
- `lib/models/audit_log.py` — `AuditLog` ORM model
- `lib/repositories/audit_repository.py` — `AuditRepository(AbstractRepository[AuditLog])`
- `lib/services/audit_service.py` — `AuditService(SimpleService)`: `log` + `query` actions
- `lib/api/routes/audit.py` — `GET /audit` with `?user_id=&from=&to=` filters, admin-only
- Modify `main.py` — wire `AuditService` into props, add `IdempotencyMiddleware` after other middleware
- `lib/middleware/idempotency.py` — `IdempotencyMiddleware(BaseHTTPMiddleware)`
- Modify `lib/security/vault_service.py` — add `rotate_master_key` action
- `tests/test_rate_limiter.py` — unit tests for `UserRateLimiter` (caller.id as key)
- `tests/test_audit.py` — unit tests for `AuditService` log + query
- `tests/test_idempotency.py` — middleware tests via TestClient

## Audit log schema

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | auto |
| `user_id` | str | caller.id at time of action |
| `action` | str | e.g. `"user.create"`, `"role.delete"` |
| `resource_type` | str | e.g. `"user"`, `"role"` |
| `resource_id` | str | nullable |
| `before_state` | JSON | nullable — snapshot before change |
| `after_state` | JSON | nullable — snapshot after change |
| `client_ip` | str | from `request.client.host` |
| `ts` | datetime | UTC, server-set |

## Design decisions

- `UserRateLimiter.__call__` signature adds `caller: Caller = Depends(get_caller)` alongside `request: Request`. FastAPI resolves both — this is a valid dependency pattern.
- Audit log is append-only by convention. The `AuditRepository` has no `update` or `delete` method.
- `IdempotencyMiddleware` only caches responses with status 2xx. 4xx/5xx responses are not cached so clients can retry on error.
- Vault rotation re-encrypts all values in memory first, verifies the round-trip, then writes. If verification fails it does not touch the file.
- `GET /audit` requires `admin` or `superuser` role — uses `@roles("admin")` decorator on the route.

## Out of scope

Audit log retention policy/cleanup job, per-endpoint idempotency opt-in, idempotency for non-Redis fallback (just skips caching when Redis is down).
