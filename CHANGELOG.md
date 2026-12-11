# Changelog

All notable changes to flex-templates. Follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Versioning: `MAJOR.MINOR.PATCH` — MAJOR for breaking changes, MINOR for additive, PATCH for fixes.

---

## [3.0.1] — 2026-12-11

First release meant for use: supersedes 3.0.0 (published before the changes below; same breaking-change list applies).


### Breaking
- **Admin gates** — `roles`, `users` (list/staging), `caches`, `products` writes
  (create/update/delete) and `scheduler` routes now require the `admin` role (403 otherwise).
- **Typed tokens** — JWTs carry a `type` claim; refresh tokens are rejected as access tokens.
  `POST /auth/refresh` now returns a new `refresh_token` (rotation): clients **must** store it
  and discard the old one.
- **Per-token staging** — `StagingService.stage()` returns a token that `confirm`/`cancel`
  require (bound to the staging caller, expires after a TTL); replaces the shared pending state.
  `UserService.confirm_staged(token)` / `cancel_staged(token)` take that token. The bulk-delete
  approval routes were removed.
- **WebSocket auth** — send the JWT as `Sec-WebSocket-Protocol: bearer, <jwt>`; `?token=` is
  deprecated. `user:<id>` rooms are restricted to their owner (or admin/superuser).
- **Password policy** — minimum 10 characters, maximum 72 bytes; `create_user` requires a password.
- **python-jose replaced by PyJWT.**
- **`JWT_SECRET_KEY` is read via config** (env, then `.secrets/.env`) and checked at startup:
  missing, < 32 bytes, `change-me` placeholders and the dev default are refused unless
  `ALLOW_DEV_SECRET=true`, which is fatal under `APP_ENV=production`. `docker-compose.yml`
  no longer has a default secret.

### Added
- `TRUSTED_PROXY` setting — honor the right-most `X-Forwarded-For` hop for rate limiting.
- `APP_ENV` setting — `production` makes dev fallbacks (SQLite, `ALLOW_DEV_SECRET`) fatal.
- `AUTO_MIGRATE` and `REDIS_RETRY_SECONDS` settings; Redis wired into `docker-compose.yml` via `REDIS_URL`.
- Login attempts are limited per username as well as per IP; WebSockets are limited to
  20 messages/second; at most 20 staged operations may be pending (`StagingService(max_pending)`).
- `docs/guides/SCAFFOLDING.md`; `docs/examples/PONG_EXAMPLE.md` rewritten against the real `games/` files.

### Fixed
- Python 3.10/3.11 collection error (`list[...]` annotations shadowed by a `list` method).
- Rate limiter falls back to a local, thread-safe store when Redis is down, and probes Redis again later.
- Docker image builds and the compose stack runs end to end.
- Refresh tokens are only issued when session enforcement is on; admins cannot delete themselves.
- Session checks use one query; expired sessions are deleted in bulk.

---

## [2.1.0] — 2026-06-05

### Breaking
- **`lib/` is now a namespace package** — `lib/__init__.py` removed. Consumer projects
  must also remove their `lib/__init__.py` to enable automatic namespace merging (PEP 420).
  Projects that keep `__init__.py` will see their `lib/` shadow the framework's `lib/`.
  See `docs/guides/DOCKER_INTEGRATION.md` for the canonical integration pattern.

### Added
- `BackendServer.wait()` — public method to block on the server thread; replaces
  direct `server._thread.join()` access in forked projects.
- `docs/guides/DOCKER_INTEGRATION.md` — canonical multi-stage Dockerfile, namespace
  merge explanation, local dev setup, git submodule pattern.
- `pyrightconfig.json.template` — drop-in Pylance/pyright config for consumer projects
  to resolve `lib.*` imports in VSCode without manual `extraPaths` discovery.
- `CLAUDE.md` forking gotchas — documents namespace package requirement,
  `BackendServer.wait()`, and `RedisAdapter` dict-based API.

### Changed
- `RedisAdapter` docstring now leads with an explicit warning that all ops take/return
  dicts, not bare string keys. `redis.get("key")` raises `KeyError`; use
  `redis.get({"key": "..."})`.
- `pyproject.toml` — `namespaces = true` added to `[tool.setuptools.packages.find]`.

### Fixed
- `AUTH_LOGIN_URL` env var now controls the Swagger UI `tokenUrl` — override the
  default `/v1/auth/login` without editing source.
- `ConnectionRegistry` default name changed from `"default"` to `"postgres"` to match
  vault key convention (`DATABASE_POSTGRES` → `"postgres"`).

---

## [2.0.0] — 2026-05-20

Initial 2.0 release. Complete rewrite from v1.

### Architecture
- Single-process model: Flet UI + FastAPI backend share one `ConnectionRegistry`.
- All inter-layer communication via `ActionRequest` / `ActionResult` / `Event` contracts.
- `SimpleService` auto-dispatches by method name; exceptions become `ActionResult(success=False)`.
- `StagingService` for preview/confirm transaction flows (wraps `UnitOfWork`).
- `BackendServer` runs Uvicorn in a daemon thread; `daemon=True` means clean exit
  when Flet (main thread) closes.

### Included
- `SessionFactory` + `ConnectionRegistry` (multi-DB, named registries).
- `UnitOfWork` + `_BoundSession` (long-lived session for staged transactions).
- `AbstractRepository[T]` generic CRUD base.
- `UserRepository`, `RoleRepository`, `ProductRepository` reference implementations.
- `RedisAdapter` (dict-based API, `from_url()` constructor).
- `FileAdapter` (CSV/JSON/Parquet/Excel, path-traversal blocked).
- `VaultService` (Fernet-encrypted secrets, two-key design).
- `NavigationService` (browser-history stack, no Flet dependency).
- `BackendServer` + `RouterRegistry` (auto-discovers routes by filename).
- `mount_service()` — auto-generates HTTP POST routes from a `SimpleService`.
- `RateLimiter` — sliding-window, Redis-backed with in-process fallback.
- `TaskScheduler` — APScheduler wrapper.
- `EventBus` — lightweight pub/sub.
- `FletRouter` + `BaseView` + `ProtectedView` UI primitives.
- `FletNavigationAdapter` + `FletErrorAdapter`.
- Alembic migrations wired and ready (`run_migrations()` helper).
- `AppConfig` via pydantic-settings (`.env` → env vars → defaults).
- JWT auth (`create_token`, `decode_token`, `get_current_user`, `get_ws_user`).
- WebSocket infrastructure (`ConnectionManager`, `ws_router`, room-based broadcast).
- 631 tests, all passing.
