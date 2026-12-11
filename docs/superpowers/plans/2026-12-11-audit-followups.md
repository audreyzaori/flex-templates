# Audit Follow-ups Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the 11 findings of the 2026-12-11 ponytail audit (7 should-fix, 4 nice-to-have) with a test for each.

**Architecture:** Small, local changes in existing files; no new layers. Self-contained, verifiable pieces are delegated to the `local-assistant` MCP models (`delegar`); security-sensitive and cross-file changes stay with the main agent.

**Tech Stack:** Python 3.10+, FastAPI, SQLAlchemy 2, pytest. Venv: `.venv/Scripts/python.exe -m pytest`.

**Spec:** The audit report in conversation (findings numbered 1-11 below as F1-F11); `docs/guides/SECURITY.md` for session/WS rules.

## Global Constraints

- Python 3.10 must keep working: `from __future__ import annotations` in any file that defines a method named `list`.
- No new dependencies.
- `main.py` is the only file naming concrete classes; views never import services.
- Migrations stay manual; no schema change in this plan.
- Full suite must stay green: `.venv/Scripts/python.exe -m pytest tests -q` (1020 passing at start).
- Commit trailer: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

- Staging cap hit while a stale entry is expiring: expired entries must be swept before the cap is checked (else a free slot is refused).
- Per-username login limit must not reveal whether the username exists (same 429 for unknown and known names).
- Username key must be normalised (case, whitespace) so `Admin` and `admin ` share one counter.
- Merged auth lookup must still reject: deleted user, deactivated user, revoked session, session owned by another user.
- WS message limit must count per socket, not per room, and must not close sockets that stay under the limit.

## Assignment

| Task | Findings | Owner | Why |
|---|---|---|---|
| 1 | F1 staging cap | main agent | concurrency + DB pool semantics |
| 2 | F2 per-username login limit | main agent | security |
| 3 | F3 one auth query | main agent | security, touches revocation |
| 4 | F4 limiter lock | **assistant** (`delegar`, tarea=codigo) | 3-line, self-contained, test provided |
| 5 | F5 bulk cleanup | **assistant** (`delegar`, tarea=codigo) | one query, test against SQLite |
| 6 | F6 WS message limit | **assistant** writes `MessageRate` helper; main agent wires it | helper is pure, wiring touches the relay loop |
| 7 | F7 refresh without sessions | main agent | auth config semantics |
| 8 | F8 stale docstring | **assistant** (`delegar`, tarea=redaccion) | one-line text |
| 9 | F9 duplicate `_get_config` | main agent | touches imports and an existing test |
| 10 | F10 drop `?token=` | main agent | breaking change, docs |
| 11 | F11 self-delete guard | main agent | authz rule |

Delegation protocol (from `Brain/projects/Claude's Assistant/uso-para-agentes.md`): self-contained prompt, "return only a code block", run the task's test yourself; on FAIL retry once with the error pasted, then do it yourself. Never accept without running the test.

---

### Task 1: Cap pending stages (F1)

**Files:**
- Modify: `src/flexkit/core/interfaces.py` (`StagingService.__init__`, `stage`)
- Test: `tests/test_staging.py`

**Interfaces:**
- Produces: `StagingService(factory, ttl_seconds=None, clock=time.monotonic, max_pending: int = 20)`; `stage()` raises `RuntimeError("Too many pending staged operations")` when full.

- [ ] **Step 1: Failing tests** in `tests/test_staging.py`: `test_stage_refused_when_pending_cap_reached` (max_pending=2, third `stage` raises `RuntimeError`, first two tokens still confirmable); `test_expired_stage_frees_slot_for_cap` (fake clock; after TTL a new stage succeeds with max_pending=1); `test_refused_stage_holds_no_uow` (after refusal, `len(service._pending) == max_pending`).
- [ ] **Step 2: Run** `pytest tests/test_staging.py -q`, expect the 3 new tests FAIL.
- [ ] **Step 3: Implement.** Check the cap inside the existing `with self._lock:` in `stage`, after `_pop_expired`, before inserting; release the new `uow` and raise if `len(self._pending) >= self._max_pending`. Do the check before `_stage_impl` if cheap to avoid opening a transaction: pre-check under the lock, re-check on insert.
- [ ] **Step 4: Map the error.** In `src/flexkit/api/routes/users.py::_staged`, `RuntimeError` already becomes `ActionResult(success=False)` -> 400; add `error_code="busy"` in `SimpleService.execute` mapping only if it is a one-line change, and map `busy` to 429 in `_staged`. Test: POST `/v1/users/with-roles/stage` past the cap returns 429.
- [ ] **Step 5: Run** full suite, expect PASS. **Commit** `fix: cap pending staged operations`.

### Task 2: Per-username login limit (F2)

**Files:**
- Modify: `src/flexkit/api/routes/auth.py` (login handler), `src/flexkit/api/v1.py` (expose the login limiter instance to the route)
- Test: `tests/test_auth_api.py`

**Interfaces:**
- Produces: `RateLimiter.hit(key: str) -> None` (public; `__call__` uses it) raising 429 like `__call__`.

- [ ] **Step 1: Failing tests:** `test_login_limit_counts_per_username_across_ips` (6 failed logins for `alice` from 6 different client IPs -> 6th is 429); `test_login_limit_normalises_username` (`Alice` and ` alice ` share a counter); `test_unknown_and_known_username_both_429` (same status and body).
- [ ] **Step 2: Run**, expect FAIL.
- [ ] **Step 3: Implement.** Split `RateLimiter.__call__` so the key-building stays and the count+raise lives in `hit(key)`. In the login route call `login_limiter.hit(f"login:{username.strip().casefold()}")` after reading the body, before the password check. Pass the limiter in via `request.app.state` or a module-level setter, whichever `v1.py` already uses for other shared objects.
- [ ] **Step 4: Run** `tests/test_auth_api.py tests/test_rate_limiter.py`, then full suite. **Commit** `feat: limit login attempts per username as well as per IP`.

### Task 3: One query for the auth check (F3)

**Files:**
- Modify: `src/flexkit/repositories/session_repository.py` (new method), `src/flexkit/auth/caller.py:~115-140`
- Test: `tests/test_session_binding.py`

**Interfaces:**
- Produces: `SessionRepository.live_auth_state(jti: str, user_id: str) -> dict | None` returning `{"is_active", "is_superuser", "roles"}`; `None` if the session is unknown, revoked, expired or owned by another user, or the user is missing.

- [ ] **Step 1: Failing tests** (one per Review Focus line): deleted user, deactivated user, revoked session, other user's jti, expired session each -> `None`; live -> dict with role names. Plus `test_build_caller_runs_one_session_scope` using a counting wrapper on `factory.session` (expect 1 call).
- [ ] **Step 2: Run**, expect FAIL.
- [ ] **Step 3: Implement** in one `factory.session()`: join `UserSession` to `User` on `user_id`, `selectinload(User.roles)`, same expiry normalisation as `live_user_id`. Replace the two calls in `_build_caller`; keep the same 401 texts ("Session revoked or expired" for session problems; deactivated user keeps its current message — split on `is_active` after the call).
- [ ] **Step 4: Run** `tests/test_session_binding.py tests/test_ws_auth.py tests/test_auth_gaps.py`, then full suite. **Commit** `perf: single query for session + user auth state`.

### Task 4: Lock the local rate limiter (F4) — ASSISTANT

**Files:**
- Modify: `src/flexkit/api/rate_limiter.py` (`RateLimiter.__init__`, `_check_local`)
- Test: `tests/test_rate_limiter.py`

- [ ] **Step 1: Test (write yourself, fixed):** `test_local_limiter_counts_exactly_under_threads` — `RateLimiter(limit=100)`, 8 threads x 50 calls with a MagicMock request `client.host="1.1.1.1"`; collect `HTTPException` count; assert exactly `400 - 100 = 300` raised.
- [ ] **Step 2: Run**, expect it may FAIL intermittently or not at all (race is timing-dependent); note result.
- [ ] **Step 3: Delegate** `delegar(tarea="codigo")` with the current `__init__` and `_check_local` pasted: "add `self._lock = threading.Lock()` and wrap the whole body of `_check_local` in `with self._lock:`; keep raising 429 after releasing the lock is NOT required; return only the two changed methods." Apply, then run the test 5 times.
- [ ] **Step 4: Run** full suite. **Commit** `fix: lock local rate limiter state`.

### Task 5: Bulk session cleanup (F5) — ASSISTANT

**Files:**
- Modify: `src/flexkit/repositories/session_repository.py:149-174` (`cleanup_expired`)
- Test: `tests/test_session_lifecycle.py`

- [ ] **Step 1: Test first** (existing cleanup tests must keep passing; add): `test_cleanup_returns_exact_count_and_keeps_live_rows` — 3 expired-past-grace, 2 old revoked, 2 live, 1 recently revoked; assert return `5` and 3 rows remain.
- [ ] **Step 2: Run** (passes already; it pins behaviour before the rewrite).
- [ ] **Step 3: Delegate** (`tarea=codigo`): paste the method; ask to replace the `.all()` + loop with `.filter(...).delete(synchronize_session=False)` returning the int, same filter expression, same signature. Apply.
- [ ] **Step 4: Run** `tests/test_session_lifecycle.py`, full suite. **Commit** `perf: bulk-delete expired sessions`.

### Task 6: WS per-socket message rate (F6) — ASSISTANT helper, main wires

**Files:**
- Create: `src/flexkit/api/websocket/message_rate.py`
- Modify: `src/flexkit/api/routes/ws.py` (relay loop, new constant `MAX_MESSAGES_PER_SECOND = 20`)
- Test: `tests/test_ws_auth.py` (wiring), `tests/test_message_rate.py` (helper)

**Interfaces:**
- Produces: `class MessageRate: def __init__(self, limit: int, window: float = 1.0, clock=time.monotonic)`; `def allow(self) -> bool` (sliding window; `True` while under `limit` in the last `window` seconds).

- [ ] **Step 1: Test first** `tests/test_message_rate.py` with a fake clock: 20 calls at t=0 -> all True; 21st False; at t=1.01 -> True again; two instances are independent.
- [ ] **Step 2: Delegate** (`tarea=codigo`): "write class `MessageRate` with exactly this signature, using `collections.deque`, return only the file." Apply; run test.
- [ ] **Step 3: Wire (main agent).** In the relay loop create `rate = MessageRate(MAX_MESSAGES_PER_SECOND)` per socket; if `not rate.allow()`, `await ws.close(code=1008)` and return. Failing-first test in `tests/test_ws_auth.py`: a client sending 30 frames in a tight loop is closed with 1008; a client sending 5 is not.
- [ ] **Step 4: Run** `tests/test_websocket.py tests/test_ws_auth.py`, full suite. **Commit** `feat: per-socket WebSocket message rate limit`.

### Task 7: Refresh token only when sessions exist (F7)

**Files:**
- Modify: `src/flexkit/api/routes/auth.py:79-111` (login)
- Test: `tests/test_auth_api.py`

- [ ] **Step 1: Failing test** `test_no_refresh_token_when_session_enforcement_off`: config `session_enforcement=False, jwt_refresh_enabled=True`; login response has no `refresh_token`.
- [ ] **Step 2: Run**, expect FAIL.
- [ ] **Step 3: Implement:** issue the refresh token only when `config.jwt_refresh_enabled and config.session_enforcement`. Add one line to `docs/guides/SECURITY.md` ("refresh needs session enforcement").
- [ ] **Step 4: Run** full suite. **Commit** `fix: no refresh token without a session row`.

### Task 8: Fix stale docstring (F8) — ASSISTANT

**Files:** Modify `src/flexkit/api/routes/auth.py:299`.

- [ ] **Step 1: Delegate** (`tarea=redaccion`): "rewrite this one-line docstring: endpoint always returns 200 and never reveals whether the email exists; the reset token is sent by email, not returned. Return only the line."
- [ ] **Step 2: Verify** by reading the diff (docstring only), run `tests/test_password_flows.py`. **Commit** `docs: fix forgot-password docstring`.

### Task 9: One `_get_config` (F9)

**Files:**
- Modify: `src/flexkit/api/routes/auth.py:44-50` (delete local copy, `from flexkit.auth.caller import _get_config`), `tests/test_auth_config_cache.py` (if it clears both caches)

- [ ] **Step 1: Read** `tests/test_auth_config_cache.py` and any `conftest.py` that calls `_get_config.cache_clear()`.
- [ ] **Step 2: Failing test** `test_login_and_caller_share_one_config` asserting `auth_routes._get_config is caller._get_config`.
- [ ] **Step 3: Implement** the import; update cache-clearing helpers to the single function.
- [ ] **Step 4: Run** full suite. **Commit** `refactor: single cached FrameworkConfig for auth`.

### Task 10: Remove `?token=` WebSocket auth (F10)

**Files:**
- Modify: `src/flexkit/api/routes/ws.py` (drop `token` Query param and the deprecation branch), `docs/guides/SECURITY.md`, `README.md` if it mentions it, `tests/test_websocket.py`, `tests/test_ws_auth.py`, `tests/test_session_binding.py`, `tests/ui/test_api_client.py` (any `?token=` use)
- Breaking: note in the commit body; clients must use `Sec-WebSocket-Protocol: bearer, <jwt>` or first-message auth.

- [ ] **Step 1: `grep -rn "token=" tests src docs README.md`** to list every user of the query form; list them in the commit body.
- [ ] **Step 2: Failing test** `test_query_token_no_longer_authenticates`: connect with `?token=<valid>` and no subprotocol -> falls to first-message auth and closes 4001 after `FIRST_MESSAGE_AUTH_SECONDS` (patch to 0.1).
- [ ] **Step 3: Implement** removal; convert existing tests to the subprotocol form.
- [ ] **Step 4: Run** full suite. **Commit** `feat!: remove deprecated ?token= WebSocket auth`.

### Task 11: Refuse self-delete (F11)

**Files:**
- Modify: `src/flexkit/api/routes/users.py:96-103` (`delete_user`, add `caller: Caller = Depends(get_caller)`)
- Test: `tests/test_route_authorization.py`

- [ ] **Step 1: Failing tests:** `test_admin_cannot_delete_self` -> 400 `"Cannot delete your own account"`, user still exists; `test_admin_can_delete_other_user` -> 200.
- [ ] **Step 2: Run**, expect first FAIL.
- [ ] **Step 3: Implement** the guard before the service call. (Last-admin protection is not added: self-delete refusal covers the single-admin case; another admin can still delete an admin.)
- [ ] **Step 4: Run** full suite. **Commit** `fix: admins cannot delete their own account`.

### Task 12: Close out

- [ ] **Step 1:** Run `.venv/Scripts/python.exe -m pytest tests -q`, and `ruff check src tests` if configured; expect all green.
- [ ] **Step 2:** Add a "Rate limits" line for the per-username login limit and `MAX_MESSAGES_PER_SECOND`, and the staging cap, to `docs/guides/SECURITY.md` and `docs/api-docs/security.html`.
- [ ] **Step 3:** `git push`, then `gh run list --workflow test.yml --limit 1` until green on 3.10-3.13, ubuntu and windows.
