# Redis Wiring Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the four findings from the ponytail review of commit 3ec05b4 (Redis wired into compose): open Redis port, dropped URL password, missing tests, 5s probe stall.

**Architecture:** Small edits to `docker-compose.yml`, `main.py`, `src/flexkit/adapters/redis_adapter.py`, plus two tests. No new files in `src/`, no new dependencies.

**Tech Stack:** Python 3.10+, redis-py, pytest, Docker Compose.

**Spec:** The review report of commit 3ec05b4 in this conversation (findings 1-4). No spec file.

## Global Constraints

- `flexkit.*` imports only; no new dependencies.
- Full suite stays green (baseline 1016 passed) and `ruff check src tests` clean.
- Source files use CRLF line endings: edit with a tool that preserves them.
- Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

- `REDIS_URL=redis://:secret@host:6379` must authenticate (finding 2); a separate `REDIS_PASSWORD` must still win when both are set.
- `REDIS_URL` with no port must still register on 6379.
- Env keys that are not cache URLs (e.g. `DATABASE_URL`) must not register anything or crash the scan.

---

### Task 1: Close the Redis port and speed up the outage probe

**Files:**
- Modify: `docker-compose.yml:42-46` (remove `ports:` from the `redis` service)
- Modify: `src/flexkit/adapters/redis_adapter.py:49` (`socket_connect_timeout=5` -> `2`)
- Test: `tests/test_adapters.py`

**Interfaces:**
- Consumes: `RedisAdapter(host, port=6379, password="", db=0)` with `_r` the redis-py client.
- Produces: nothing for later tasks.

- [ ] **Step 1: Write the failing test** in `tests/test_adapters.py`:

```python
def test_redis_adapter_fails_fast_on_outage():
    pytest.importorskip("redis")
    adapter = RedisAdapter(host="127.0.0.1", port=6379)
    kwargs = adapter._r.connection_pool.connection_kwargs
    assert kwargs["socket_connect_timeout"] == 2
    assert adapter._r.get_retry().get_retries() == 0
```

- [ ] **Step 2: Run** `pytest tests/test_adapters.py -k fails_fast -v`. Expected: FAIL (timeout is 5).
- [ ] **Step 3: Implement.** Set `socket_connect_timeout=2` in `RedisAdapter.__init__`. Delete the `ports:` block of the `redis` service. Add a one-line YAML comment: `# internal only: the app reaches it as redis:6379; publishing it would expose an unauthenticated store`.
- [ ] **Step 4: Run** `pytest tests/test_adapters.py -k fails_fast -v`. Expected: PASS. If `get_retry` does not exist in the installed redis-py, assert via `adapter._r.connection_pool.connection_kwargs["retry"].get_retries() == 0`.
- [ ] **Step 5: Commit** `fix(compose): do not publish unauthenticated Redis; shorter connect timeout`.

### Task 2: Honour the password inside REDIS_URL and test env registration

**Files:**
- Modify: `main.py:65-66` (`_register_caches_from_vault`)
- Test: `tests/test_main_cache_env.py` (create)

**Interfaces:**
- Consumes: `_register_caches_from_vault(vault)` where `vault` is any mapping with `.keys()` and `.get(key, default)` (`os.environ` qualifies); `CacheRegistry.register(name, adapter)` / `CacheRegistry.get(name)`; `_CACHE_BUILDERS["REDIS"]` builder `(host, port, password)`.
- Produces: nothing for later tasks.

- [ ] **Step 1: Write failing tests** in `tests/test_main_cache_env.py`. Import with `import main` (repo root is on `sys.path` because `tests/__init__.py` exists; if the import fails, add `pythonpath = ["."]` to `[tool.pytest.ini_options]` in `pyproject.toml`). Monkeypatch `main._CACHE_BUILDERS["REDIS"]` to a recording lambda `(host, port, password) -> adapter` and `CacheRegistry.register` to a recorder. Tests:
  - `test_url_password_is_used`: vault `{"REDIS_URL": "redis://:secret@cache:6380"}` -> builder called with `("cache", 6380, "secret")`.
  - `test_explicit_password_key_wins`: vault `{"REDIS_URL": "redis://:urlpw@cache:6379", "REDIS_PASSWORD": "explicit"}` -> password `"explicit"`.
  - `test_url_without_port_or_password`: `{"REDIS_URL": "redis://cache"}` -> builder called with `("cache", None, "")`, registered as `"redis"`.
  - `test_unrelated_url_keys_ignored`: `{"DATABASE_URL": "postgresql://x", "REDIS_URL_B": "redis://b:6379"}` -> only `"redis_b"` registered.
- [ ] **Step 2: Run** `pytest tests/test_main_cache_env.py -v`. Expected: `test_url_password_is_used` FAILS (password `""`); the others pass or fail only on import.
- [ ] **Step 3: Implement.** In `_register_caches_from_vault`, pass `vault.get(password_key, "") or parsed.password or ""` as the password.
- [ ] **Step 4: Run** `pytest tests/test_main_cache_env.py -v` then the full suite and `ruff check src tests`. Expected: all pass.
- [ ] **Step 5: Commit** `fix(main): use the password embedded in REDIS_URL; test env cache registration`.
