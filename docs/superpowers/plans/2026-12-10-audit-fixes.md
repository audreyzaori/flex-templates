# Audit Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the nine findings of the 2026-12-10 ponytail audit (one public-endpoint hole, three load problems, one enumeration leak, four small cleanups) without adding layers or dependencies.

**Architecture:** Each finding is a small, local change in the file the audit names. Every behavior change gets one failing test first. No new modules.

**Tech Stack:** Python, FastAPI, SQLAlchemy, pytest (1002 tests pass at HEAD 6eec834).

**Spec:** The audit report from this session (findings 1-9). No separate spec file. Finding numbers below match the report.

## Global Constraints

- `lib`-style imports are gone: use `flexkit.*` imports only.
- No new dependencies.
- Views never import services; `main.py` is the only file naming concrete classes (CLAUDE.md).
- Full suite must stay green: `python -m pytest -q` (expect 1002+ passed).
- Commit message ends with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

- `GET /v1/products?page_size=0` and `page_size=-5`: expect 422, not an empty or crashing page.
- `GET /v1/products?page=1&page_size=200`: still works (the upper bound is inclusive).
- Forgot-password for a registered email whose mail sender raises: expect the same 200 body as an unknown email.
- WebSocket frame larger than the limit: expect the socket closed with code 1009, and the room not broadcast to.
- PATCH `/v1/products/{id}` with body `{"id": "<other>"}`: expect the path id wins.

---

### Task 1: Bound public product pagination (finding 1)

**Files:**
- Modify: `src/flexkit/api/routes/products.py:34` (and the `fastapi` import at line 15)
- Test: `tests/test_product_api.py`

**Interfaces:**
- Produces: `list_products(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200))`

- [ ] **Step 1: Write the failing tests** in `tests/test_product_api.py`, using the client fixture the file already uses: `test_list_products_rejects_page_size_over_200` (`page_size=201` → 422), `test_list_products_rejects_page_zero` (`page=0` → 422), `test_list_products_accepts_page_size_200` (`page_size=200` → 200).
- [ ] **Step 2: Run** `python -m pytest tests/test_product_api.py -q`. Expected: the first two FAIL (got 200).
- [ ] **Step 3: Implement** the signature above, copying the `Query(...)` style from `src/flexkit/api/routes/users.py`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `fix(products): bound public list pagination`.

### Task 2: Product update and cleanup (findings 6, 9)

**Files:**
- Modify: `src/flexkit/api/routes/products.py:17,60,70,75,83`
- Modify: `src/flexkit/services/product_service.py:49-58`
- Test: `tests/test_product_api.py`

**Interfaces:**
- Produces: `_UPDATABLE = frozenset({"name", "price", "stock_qty", "is_active"})` in `product_service.py`; `update()` keeps only those keys plus `id`.

- [ ] **Step 1: Write the failing tests:** `test_patch_product_ignores_body_id` (create two products, PATCH product A with body `{"id": "<B id>", "name": "x"}`, assert B's name unchanged and A's changed) and `test_patch_product_ignores_unknown_columns` (body `{"created_at": "2000-01-01"}` leaves the column unchanged).
- [ ] **Step 2: Run** `python -m pytest tests/test_product_api.py -q`. Expected: FAIL on the body-id test.
- [ ] **Step 3: Implement:** in the route build data as `{**data, "id": str(product_id)}`; in `ProductService.update` filter `update_data` by `_UPDATABLE`. Remove the three `_user=Depends(get_current_user)` parameters and the `get_current_user` import. The protected router and `_REQUIRED_ROLES` already enforce admin (`src/flexkit/api/v1.py:40`).
- [ ] **Step 4: Run** the full file. Expected: PASS. Also run `python -m pytest tests/test_rbac.py -q` to confirm the admin gate still holds.
- [ ] **Step 5: Commit** `fix(products): path id wins on update, allow-list columns, drop redundant dep`.

### Task 3: Same forgot-password response for all emails (finding 5)

**Files:**
- Modify: `src/flexkit/services/user_service.py:225-247`
- Test: `tests/test_password_flows.py`

**Interfaces:**
- Consumes: the existing `self._email_sender.send(...)` call in `request_password_reset`.

- [ ] **Step 1: Write the failing test** `test_forgot_password_sender_error_same_response`: register a user, install an email sender whose `send` raises `RuntimeError`, POST `/v1/auth/forgot-password` for the registered email and for an unknown email; assert both return the same status and body.
- [ ] **Step 2: Run** `python -m pytest tests/test_password_flows.py -q`. Expected: FAIL (500 for the known email).
- [ ] **Step 3: Implement:** wrap the `send` call in `try/except Exception` and log with `logging.getLogger(__name__).exception(...)`. Do not add sleep or padding; the DB-write timing difference is accepted and noted in a `shortcut:` comment.
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit** `fix(auth): forgot-password does not reveal registered emails via errors`.

### Task 4: Session cleanup on every database, indexed refresh id (finding 4)

**Files:**
- Modify: `src/flexkit/factory/app_factory.py:37-49`
- Modify: `src/flexkit/repositories/session_repository.py:179-189` (`_live_by_refresh`)
- Modify: `src/flexkit/models/` (the `UserSession` model) and add an Alembic migration under `migrations/versions/`
- Test: `tests/repositories/test_session_repository_extended.py`, `tests/factory/`

**Interfaces:**
- Produces: `UserSession.refresh_jti: str | None` (indexed column); `SessionRepository.find_by_refresh_jti(jti)` queries it directly.

- [ ] **Step 1: Write the failing tests:** `test_find_by_refresh_jti_uses_column` (create a session, assert lookup works with 500 other live sessions present and runs one query: count with a SQLAlchemy `before_cursor_execute` listener, expect 1) and `test_cleanup_job_scheduled_without_postgres` (config with no `database_postgres`; assert the scheduler gets the cleanup job).
- [ ] **Step 2: Run** both. Expected: FAIL.
- [ ] **Step 3: Implement:** add the column and migration (follow the latest migration in `migrations/versions/` for style, batch mode for SQLite per commit 9728997); backfill from the existing meta data inside the migration; write `refresh_jti` on create and on rotation; drop the early `return` on missing postgres but keep the scheduler guarded by whether any DB is registered; replace `except Exception: pass` in `_cleanup_job` with `logger.exception(...)`.
- [ ] **Step 4: Run** `python -m pytest tests/repositories tests/factory tests/auth tests/test_session_binding.py tests/test_session_lifecycle.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(auth): index refresh jti, run session cleanup on any DB, log cleanup errors`.

### Task 5: Non-blocking, bounded WebSockets (finding 2)

**Files:**
- Modify: `src/flexkit/api/routes/ws.py:65,111,129-141`
- Test: `tests/test_ws_auth.py`, `tests/test_websocket.py`

**Interfaces:**
- Produces: module constant `MAX_FRAME_BYTES = 64 * 1024`; frames over it close the socket with code 1009.

- [ ] **Step 1: Write the failing tests:** `test_oversized_frame_closes_1009` (send a frame of `MAX_FRAME_BYTES + 1` bytes after auth; expect close code 1009 and the other room member receives nothing) and `test_auth_check_runs_off_event_loop` (monkeypatch the blocking check to record `threading.current_thread()`; assert it is not the main/loop thread).
- [ ] **Step 2: Run** both files. Expected: FAIL.
- [ ] **Step 3: Implement:** call the sync caller check at connect and in the 30s watchdog through `await asyncio.to_thread(...)`; reject oversized frames before parsing. Skip a per-connection rate limit for now (YAGNI; revisit if a flood is seen).
- [ ] **Step 4: Run** `python -m pytest tests/test_websocket.py tests/test_ws_auth.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(ws): run auth checks off the event loop, cap frame size`.

### Task 6: Shorter staging lock on SQLite (finding 3)

**Files:**
- Modify: `src/flexkit/core/interfaces.py:126-137` (default TTL source)
- Modify: `src/flexkit/database/uow.py:81` (docstring only)
- Test: `tests/test_staging.py` (or the file holding the staging TTL tests; find with `grep -rn "ttl" tests`)

**Interfaces:**
- Produces: staging TTL default of 30 s when the bound engine dialect is `sqlite`, 300 s otherwise.

- [ ] **Step 1: Write the failing test** `test_staging_ttl_is_short_on_sqlite`: build a `StagingService` on the SQLite test factory, stage, and assert the entry expires at about 30 s (use the existing clock-patching style in the TTL tests).
- [ ] **Step 2: Run** it. Expected: FAIL (300).
- [ ] **Step 3: Implement** the dialect check where the TTL default is read. Leave the in-memory-staging redesign out; note it in a `shortcut:` comment: "stage still holds a write transaction; move to in-memory stage + write on confirm if Postgres lock contention appears".
- [ ] **Step 4: Run** `python -m pytest tests -q -k "stag"`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(staging): short TTL on SQLite so staged work cannot lock logins`.

### Task 7: Cache config and drop dead setting (findings 7, 8)

**Files:**
- Modify: `src/flexkit/auth/caller.py:18`, `src/flexkit/api/routes/auth.py:43` (`_get_config`)
- Modify: `src/flexkit/auth/jwt_handler.py:16,54`
- Test: `tests/test_jwt.py`, `tests/test_jwt_secret_source.py`, `tests/conftest.py`

**Interfaces:**
- Produces: `_get_config()` decorated with `@lru_cache(maxsize=1)` in both files; `create_token(..., expire_minutes: int)` with no default and no `_EXPIRY_MINUTES`.

- [ ] **Step 1: Write the failing test** `test_get_config_is_cached` (two calls return the same object) and update `tests/test_jwt.py` callers that rely on the default to pass `expire_minutes`.
- [ ] **Step 2: Run** `python -m pytest tests/test_jwt.py tests/auth -q`. Expected: FAIL on the cache test and on missing-argument calls.
- [ ] **Step 3: Implement** the cache; add an autouse fixture in `tests/conftest.py` that calls `cache_clear()` on both `_get_config` functions before each test (tests set env vars). Delete `_EXPIRY_MINUTES` and the env read, make `expire_minutes` required.
- [ ] **Step 4: Run** the full suite `python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `refactor(auth): cache request config, remove unused JWT_EXPIRY_MINUTES`.

---

## Self-Review

- **Spec coverage:** findings 1→T1, 6+9→T2, 5→T3, 4→T4, 2→T5, 3→T6, 7+8→T7. All nine covered.
- **Type consistency:** `MAX_FRAME_BYTES`, `_UPDATABLE` and `refresh_jti` are used under one name each.
- **Review Focus:** each of the five lines has its test in T1, T2, T3 or T5.
- **Proportion:** the plan holds names, signatures and assertions only. Bodies are left to the implementer.
