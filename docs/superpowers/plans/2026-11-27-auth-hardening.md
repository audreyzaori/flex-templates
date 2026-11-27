# Auth Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the authorization, token and session defects from the external audit so a non-admin cannot escalate, forged tokens are impossible with a configured secret, and refresh/revocation actually work.

**Architecture:** No new layers. Router-level `@roles`/dependencies, one config-backed JWT secret, a typed-token + `refresh_expires_at` session model, and per-token staging. Each task is test-first against the public HTTP surface.

**Tech Stack:** FastAPI, SQLAlchemy, python-jose (swap to PyJWT is optional Task 9), pytest + TestClient.

**Spec:** External audit pasted 2026-11-27 (findings numbered below as A1..A15). Supersedes Task 8 of `2026-11-27-agent-sdk-readiness.md` (jti-less bypass is folded into Task 3 here). Secrets model from that plan still applies: JWT key may live in `.secrets/.env`, but only if the app actually reads it.

## Verified vs claimed

Confirmed in code this session: roles routes have no `@roles` (`api/routes/roles.py:35-83`); `with-roles` stage/confirm/cancel and user list/get have none (`users.py:62-84,99-125`); caches router has none (`caches.py:37-58`); `jwt_handler.py` reads `os.environ` while `config/settings.py:92-100` only reads `.env` for `DATABASE_*` (no `.env` -> `os.environ` injection anywhere); `find_by_refresh_jti` filters on `expires_at` which login sets to the *access* expiry, while `refresh_expires_at` is stored in `meta` and never checked. **Not yet verified (executor must confirm by a failing test before fixing):** A6 staging semantics, WebSocket, rate limiter, password/reset, logout, config duplication, Dockerfile.

## Global Constraints

- `session_enforcement` default stays `True`; vault never auto-unlocks; no `lib/` paths.
- 403 for authenticated-but-not-admin, 401 for unauthenticated. `ruff check .` and `pytest tests/ -q` green on py3.10-3.13, ubuntu+windows.
- Existing tests that encode the insecure behavior (legacy jti-less token accepted under enforcement) are updated, not deleted silently.
- Shared helper for all non-admin tests: fixture `user_token`/`admin_token` in `tests/conftest.py` (create if missing) returning Bearer headers.

## Review Focus

- Admin-only route called with a valid non-admin token -> 403 (roles, users stage, caches).
- `JWT_SECRET_KEY` only in `.env` file (not in `os.environ`) -> app signs with it; default dev secret + no explicit dev flag -> startup refuses.
- Refresh after access token expired but refresh token valid -> 200; after refresh expiry -> 401; after user disabled -> 401.
- Refresh token presented as access token -> 401 even with `session_enforcement=False`.
- Token without `jti` with enforcement on -> 401.

---

### Task 1 (A2): JWT secret from the config object; refuse the default

**Files:** Modify `src/flexkit/auth/jwt_handler.py:15,41`, `src/flexkit/config/settings.py` (add `jwt_secret_key: str | None`, `allow_dev_secret: bool = False`); Test `tests/test_jwt_secret_source.py`.

**Interfaces:** Produces `get_secret() -> str` in `jwt_handler.py` (config value, else env, else dev secret only when `allow_dev_secret`; otherwise `RuntimeError("JWT_SECRET_KEY not set; set it in .secrets/.env or ALLOW_DEV_SECRET=true")`). Resolution happens at call time of `create_token`/`decode_token` via cached `get_secret`, not at import (removes import-time `sys.exit` and the Public-API caveat).

- [ ] Failing tests: `test_secret_read_from_env_file` (write temp `.env` with `JWT_SECRET_KEY=abc`, ensure `os.environ` lacks it, token signed with `abc`), `test_default_secret_refused_without_flag`, `test_default_secret_allowed_with_flag_warns`, `test_forged_dev_secret_token_rejected_when_key_configured`.
- [ ] Run -> FAIL. Implement; update `tests/test_settings.py:97,114` that monkeypatch strict mode. Remove unused `FrameworkConfig.jwt_secret_key`/`jwt_expire_minutes` only after A12 decision (Task 8) to avoid two refactors; here just stop `jwt_handler` reading `JWT_EXPIRY_MINUTES` independently (use config `jwt_expire_minutes`).
- [ ] Run suite -> PASS. Commit `fix(auth): read JWT secret via config, refuse dev default`.

### Task 2 (A1, A5, A11-part): Admin gates on roles, users staging, caches

**Files:** Modify `api/routes/roles.py` (all routes), `api/routes/users.py` (list, get, with-roles stage/confirm/cancel), `api/routes/caches.py` (router-level); Test `tests/test_route_authorization.py`.

**Interfaces:** Consumes `@roles("admin")`. Decision: `GET /users/{id}` allowed for the user themself (`caller.id == user_id`) or admin; list is admin-only. Caches: router-level `dependencies=[Depends(requires_admin)]` (reuse the existing role-check dependency; do not invent a new one).

- [ ] Failing tests, parametrized over `(method, path, body)` for every route above: non-admin token -> 403; admin token -> not 403; no token -> 401. Plus `test_user_can_read_self_not_others`, `test_non_admin_cannot_assign_admin_role_to_self`.
- [ ] Run -> FAIL. Implement. Run -> PASS. Commit `fix(api): require admin on roles, user staging and cache routes`.

### Task 3 (A3, A4, jti-less): Session lifetimes, token types, refresh rotation

**Files:** Modify `models/` UserSession (+ Alembic migration adding `refresh_expires_at`, nullable, backfilled from `meta['refresh_expires_at']` else `expires_at`), `repositories/session_repository.py:72-149`, `api/routes/auth.py:69-104,169-235`, `auth/caller.py:99,126-139`; Test `tests/test_session_lifecycle.py`.

**Interfaces:**
- `create_token(data: dict, expire_minutes: int, token_type: str = "access") -> str` adds claim `"type"`.
- `SessionRepository.find_by_refresh_jti(refresh_jti: str) -> dict | None` filters on `refresh_expires_at > now`.
- `SessionRepository.update_access(old_refresh_jti: str, new_jti: str, new_expires_at: datetime, new_refresh_jti: str, new_refresh_expires_at: datetime) -> bool` (rotation). Reuse of an already-rotated refresh jti -> revoke the whole session (token theft signal).
- Cleanup job deletes by `refresh_expires_at` (fallback `expires_at`), not "older than a day".
- `_build_caller`: reject `type != "access"` always; with enforcement on, reject missing `jti`.
- Refresh route reloads user: inactive/missing -> 401; roles and `is_superuser` taken from DB, not the old token.

- [ ] Failing tests: `test_refresh_after_access_expired`, `test_refresh_after_refresh_expired_401`, `test_refresh_rotates_and_old_refresh_rejected`, `test_reuse_of_rotated_refresh_revokes_session`, `test_refresh_token_rejected_as_access_token_enforcement_off`, `test_refresh_disabled_user_401`, `test_refresh_picks_up_demoted_roles`, `test_jtiless_token_rejected_when_enforced`, `test_jtiless_accepted_when_not_enforced`, `test_cleanup_keeps_live_refresh_sessions`. Use time-freezing by writing past `expires_at` directly (no sleeps).
- [ ] Run -> FAIL. Implement; migration follows `docs/reference/MIGRATIONS.md` (use `batch_alter_table` for SQLite, as in the security-models fix). Update the legacy-token test.
- [ ] Run suite -> PASS. Commit `fix(auth): separate refresh lifetime, typed tokens, rotation`.

### Task 4 (A6): Staging per token; fix or remove "approval"

**Files:** Modify `core/interfaces.py:71-102` (`StagingService`), `api/routes/users.py:37-47,99-149`; Test `tests/test_staging.py`.

**DECISION (accepted by user 2026-11-27): option (a).** (a) make `stage(...) -> {"token": str, ...}` and `confirm/cancel` require that token (pending dict keyed by token, bound to the staging caller id, TTL), and **delete** `bulk-delete/request` + `approve` routes (they stage a create, not a delete, and approval has no approver check) until a real design exists; (b) build real approval (approver != requester, role `approver`). (a) is ~half the code and removes a false safety feature.

- [ ] Failing tests: `test_two_users_stage_independently`, `test_confirm_requires_token`, `test_other_user_cannot_confirm_my_token`, `test_stage_token_expires`. Under (a): `test_bulk_delete_routes_removed` (404).
- [ ] Implement; update `docs/guides/API_DEVELOPMENT.md` three-endpoint-types table and `CLAUDE.md` accordingly. Commit `fix(core): per-token staging; remove non-functional approval routes`.

### Task 5 (A7): WebSocket

**Files:** Modify `api/routes/ws.py:52-79`, `auth/dependencies.py:18-37` (delete `get_ws_user`); Test `tests/test_ws_auth.py`.

**Interfaces:** Reuses `_build_caller` from `auth/caller.py` (extract nothing new). Room join allowed only for rooms prefixed by `user:{caller.id}` or where role check passes; payload non-dict -> close 1003; `finally: manager.disconnect(...)`. Token also accepted via first message / `Sec-WebSocket-Protocol` header (query-string token deprecated, keep for compat with a warning).

- [ ] Failing tests: `test_revoked_token_rejected`, `test_non_dict_payload_closes_and_cleans_up`, `test_cannot_join_foreign_room`. Implement. Commit `fix(ws): revocation check, room authz, cleanup`.

### Task 6 (A8): Rate limiter

**Files:** Modify `api/rate_limiter.py:25,28,61`; Test `tests/test_rate_limiter.py`.

**Interfaces:** `client_key(request) -> str` (`request.client.host` or `"unknown"`; `X-Forwarded-For` first hop only when `config.trusted_proxy` is true). In-process `_local` prunes expired keys on each hit. Redis path uses a public adapter method instead of `_r`.

- [ ] Failing tests: `test_no_client_host_does_not_500`, `test_local_store_prunes_old_keys`, `test_forwarded_ip_ignored_unless_trusted`. Implement. Commit `fix(api): harden rate limiter`.

### Task 7 (A9, A10): Passwords and logout

**Files:** Modify `services/user_service.py:60,83-99,235-254`, `api/routes/auth.py:44-62,126-148,158-159`; Test `tests/test_password_flows.py`.

**Interfaces:** `MIN_PASSWORD_LENGTH = 10` constant in `user_service.py`; login on unknown user runs `verify_password` against a module-level dummy hash; `reset_password` revokes all user sessions; reset token consumed via one `UPDATE ... WHERE used = false` (check `rowcount == 1`); drop `time.sleep(0.5)`; logout catches only the repository's expected error, logs, returns 500 on failure.

- [ ] Failing tests: `test_short_password_rejected` (incl. empty), `test_unknown_user_login_runs_hash` (assert the dummy verify is called, no timing asserts), `test_reset_revokes_sessions`, `test_reset_token_single_use_under_double_submit`, `test_logout_db_failure_returns_500`. Implement. Commit `fix(auth): password policy, reset and logout correctness`.

### Task 8 (A11, A12): Config fallbacks and duplication (needs a decision)

**Files:** Modify `config/settings.py:93-100`, `main.py:148-156,233`, `factory/config.py`; Test `tests/test_config_fallbacks.py`.

**DECISION (accepted 2026-11-27): the smaller option.** Collapse `AppConfig` and `FrameworkConfig` into one (larger diff, touches many imports) vs. keep both and delete only the unused JWT fields plus align defaults (login limit 5 vs 10). Recommended: the smaller option now; merge later.

- [ ] Replace bare `except: pass` with: missing `.env` -> debug log; `dotenv` import error -> warning. SQLite `dev.db` fallback and `create_tables` fallback log `WARNING` and, when `ENVIRONMENT=production`, raise. `dev_nav` reads config (default False). Tests assert warnings (`caplog`) and production failure. Commit `fix(config): loud fallbacks, remove unused JWT fields`.

### Task 9 (optional): Housekeeping

- [ ] Swap `python-jose` for `PyJWT` in `pyproject.toml` and `auth/jwt_handler.py` (keep `create_token`/`decode_token` signatures; existing tests are the safety net). Standardize `UserService` lifetime (one pattern in `auth.py`/`users.py`). Verify the Dockerfile with `docker build` before touching it (unconfirmed finding; `docs/guides/DOCKER_INTEGRATION.md` already notes a pending fix). Commit separately per item.

---

## Self-Review

- Coverage: A1,A5 -> T2; A2 -> T1; A3,A4 -> T3; A6 -> T4; A7 -> T5; A8 -> T6; A9,A10 -> T7; A11,A12 -> T8; A13 (missing tests) is satisfied by each task's tests; nice-to-haves -> T9.
- Order: T1 and T2 first (audit's verdict), then T3; T4-T8 independent after T3 (T5 reuses T3's `_build_caller` token-type check).
- Interface consistency: `create_token(..., token_type)` introduced in T3 and used by T5 tests; `get_secret()` from T1 used by all token tests.
