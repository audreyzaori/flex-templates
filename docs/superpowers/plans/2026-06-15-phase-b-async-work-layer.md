# Phase B: Async Work Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add ARQ task queue for background jobs and Redis Streams-backed event bus for reliable event delivery — both using the existing Redis dependency.

**Architecture:** `TaskQueue(SimpleService)` enqueues jobs by spawning a dedicated thread with its own asyncio loop (avoids conflicting with FastAPI's loop). `RedisStreamEventBus(EventBus)` overrides `publish(event: Event)` — calls `super().publish(event)` first to preserve all local subscribers, then writes to Redis Streams via `xadd`. Redis errors in `xadd` are swallowed so local delivery never breaks.

**Tech Stack:** `arq>=0.25`, Python `threading` + `asyncio`, `redis-py>=5.0` (already a dependency), `fakeredis[aioredis]` for tests.

**Spec:** `docs/superpowers/specs/2026-06-15-phase-b-async-work-layer-design.md`

---

## File map

| Path | Status | Purpose |
|---|---|---|
| `pyproject.toml` | Modify | Add `arq>=0.25` dependency |
| `lib/tasks/__init__.py` | Create | Package marker (empty) |
| `lib/tasks/queue.py` | Create | `TaskQueue(SimpleService)` |
| `lib/tasks/jobs/__init__.py` | Create | Package marker (empty) |
| `lib/tasks/jobs/email_job.py` | Create | `send_email` ARQ job (example) |
| `worker.py` | Create | ARQ `WorkerSettings` — runs as separate process |
| `lib/core/redis_events.py` | Create | `RedisStreamEventBus(EventBus)` |
| `tests/test_task_queue.py` | Create | `TaskQueue` unit tests |
| `tests/test_redis_events.py` | Create | `RedisStreamEventBus` unit tests |

---

### Task 1: Add ARQ dependency

**Files:**
- Modify: `pyproject.toml:10-26`

- [ ] **Step 1: Add `arq>=0.25` to dependencies**

In `pyproject.toml`, add `arq>=0.25` to the `dependencies` list:

```toml
dependencies = [
    "flet>=0.84",
    "pydantic>=2.0",
    "pydantic-settings>=2.0",
    "cryptography>=42.0",
    "sqlalchemy>=2.0",
    "alembic>=1.12",
    "arq>=0.25",
    "redis>=5.0",
    "pandas>=2.0",
    "fastapi>=0.110",
    "uvicorn[standard]>=0.27",
    "bcrypt>=4.0",
    "python-jose[cryptography]>=3.3",
    "python-multipart>=0.0.12",
    "apscheduler>=3.10",
    "httpx>=0.27",
]
```

- [ ] **Step 2: Install and verify**

```bash
pip install -e .
python -c "import arq; print('arq', arq.VERSION)"
```

Expected: prints arq version (e.g. `arq 0.25.0`).

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml
git commit -m "feat(deps): add arq>=0.25 for background task queue"
```

---

### Task 2: TaskQueue service

**Files:**
- Create: `lib/tasks/__init__.py`
- Create: `lib/tasks/queue.py`
- Create: `tests/test_task_queue.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_task_queue.py`:

```python
from lib.contracts.base import ActionRequest
from lib.tasks.queue import TaskQueue


def test_enqueue_returns_job_metadata(monkeypatch):
    svc = TaskQueue(redis_url="redis://localhost:6379")
    monkeypatch.setattr(svc, "_enqueue", lambda job_name, payload: "abc-job-id")

    result = svc.execute(ActionRequest(
        action="enqueue",
        data={"job": "send_email", "payload": {"to": "x@example.com"}},
    ))

    assert result.success
    assert result.data["job"] == "send_email"
    assert result.data["job_id"] == "abc-job-id"


def test_enqueue_missing_job_name_returns_error(monkeypatch):
    svc = TaskQueue(redis_url="redis://localhost:6379")
    result = svc.execute(ActionRequest(action="enqueue", data={}))
    assert not result.success
    assert result.error


def test_job_status_returns_metadata(monkeypatch):
    svc = TaskQueue(redis_url="redis://localhost:6379")
    monkeypatch.setattr(svc, "_job_status", lambda job_id: {"status": "queued", "job_id": job_id})

    result = svc.execute(ActionRequest(action="job_status", data={"job_id": "abc-123"}))
    assert result.success
    assert result.data["status"] == "queued"
    assert result.data["job_id"] == "abc-123"
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_task_queue.py -v
```

Expected: `ImportError: No module named 'lib.tasks.queue'`

- [ ] **Step 3: Create package markers and implement TaskQueue**

Create `lib/tasks/__init__.py` (empty):
```python
```

Create `lib/tasks/queue.py`:

```python
from __future__ import annotations

import asyncio
import threading

from lib.core.interfaces import SimpleService


class TaskQueue(SimpleService):
    """Enqueue ARQ background jobs from synchronous service code.

    Bridges sync callers to async ARQ without touching the FastAPI event loop:
    each enqueue spawns a short-lived daemon thread with its own asyncio.run().
    """

    def __init__(self, redis_url: str):
        self._redis_url = redis_url

    def enqueue(self, data: dict) -> dict:
        job_name = data.get("job")
        if not job_name:
            raise ValueError("'job' is required in data")
        payload = data.get("payload", {})
        job_id = self._enqueue(job_name, payload)
        return {"job_id": job_id, "job": job_name}

    def job_status(self, data: dict) -> dict:
        job_id = data.get("job_id")
        if not job_id:
            raise ValueError("'job_id' is required in data")
        return self._job_status(job_id)

    def _enqueue(self, job_name: str, payload: dict) -> str | None:
        result: dict = {}

        async def _run():
            from arq import create_pool
            from arq.connections import RedisSettings
            pool = await create_pool(RedisSettings.from_dsn(self._redis_url))
            job = await pool.enqueue_job(job_name, payload)
            await pool.aclose()
            result["job_id"] = job.job_id if job else None

        t = threading.Thread(target=lambda: asyncio.run(_run()), daemon=True)
        t.start()
        t.join(timeout=10)
        return result.get("job_id")

    def _job_status(self, job_id: str) -> dict:
        result: dict = {}

        async def _run():
            from arq import create_pool
            from arq.connections import RedisSettings
            pool = await create_pool(RedisSettings.from_dsn(self._redis_url))
            job = await pool.fetch_job_result(job_id)
            await pool.aclose()
            result.update({"job_id": job_id, "status": job.status if job else "not_found"})

        t = threading.Thread(target=lambda: asyncio.run(_run()), daemon=True)
        t.start()
        t.join(timeout=10)
        return result
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/test_task_queue.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add lib/tasks/__init__.py lib/tasks/queue.py tests/test_task_queue.py
git commit -m "feat: TaskQueue(SimpleService) — enqueue and job_status actions"
```

---

### Task 3: ARQ job definitions and worker

**Files:**
- Create: `lib/tasks/jobs/__init__.py`
- Create: `lib/tasks/jobs/email_job.py`
- Create: `worker.py`

- [ ] **Step 1: Create job package and email job**

Create `lib/tasks/jobs/__init__.py` (empty):
```python
```

Create `lib/tasks/jobs/email_job.py`:

```python
"""send_email — ARQ background job.

Receives the job context (ctx) and a payload dict. Sends an email using
whatever sender is wired at startup. In dev, prints to console.

Usage:
    task_queue.execute(ActionRequest(action="enqueue", data={
        "job": "send_email",
        "payload": {"to": "user@example.com", "subject": "Hi", "body": "Hello"},
    }))
"""
from __future__ import annotations


async def send_email(ctx: dict, payload: dict) -> dict:
    to = payload["to"]
    subject = payload.get("subject", "(no subject)")
    body = payload.get("body", "")

    sender = ctx.get("email_sender")
    if sender is None:
        import sys
        print(f"[send_email] no sender configured — would send to {to!r}", file=sys.stderr)
        return {"status": "skipped", "to": to}

    sender.send(to=to, subject=subject, body=body)
    return {"status": "sent", "to": to}
```

- [ ] **Step 2: Create `worker.py` at the project root**

Create `worker.py`:

```python
"""ARQ worker process.

Run with:
    python worker.py

Or in production:
    arq worker.WorkerSettings

The worker connects to Redis using REDIS_URL from the environment.
Add new jobs to lib/tasks/jobs/ and import them in `functions` below.
"""
from __future__ import annotations

import os

from arq.connections import RedisSettings

from lib.tasks.jobs.email_job import send_email


class WorkerSettings:
    functions = [send_email]
    redis_settings = RedisSettings.from_dsn(os.environ.get("REDIS_URL", "redis://localhost:6379"))
    max_jobs = 10
    job_timeout = 300  # seconds

    @staticmethod
    async def on_startup(ctx: dict) -> None:
        """Initialise shared resources available to all jobs via ctx."""

    @staticmethod
    async def on_shutdown(ctx: dict) -> None:
        """Clean up shared resources."""


if __name__ == "__main__":
    import asyncio
    from arq import run_worker
    asyncio.run(run_worker(WorkerSettings))
```

- [ ] **Step 3: Verify worker imports cleanly**

```bash
python -c "import worker; print('WorkerSettings:', worker.WorkerSettings.functions)"
```

Expected: `WorkerSettings: [<function send_email at 0x...>]`

- [ ] **Step 4: Commit**

```bash
git add lib/tasks/jobs/__init__.py lib/tasks/jobs/email_job.py worker.py
git commit -m "feat: ARQ worker — send_email job, WorkerSettings, on_startup/on_shutdown hooks"
```

---

### Task 4: Redis Streams event bus

**Files:**
- Create: `lib/core/redis_events.py`
- Create: `tests/test_redis_events.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_redis_events.py`:

```python
from lib.contracts.base import Event
from lib.core.redis_events import RedisStreamEventBus


def test_local_subscribers_still_receive_events():
    """Local pub/sub must work even when Redis is unavailable."""
    received = []
    bus = RedisStreamEventBus(redis_url="redis://localhost:6379")
    bus._publish_to_stream = lambda event: None  # stub out Redis

    bus.subscribe("order.placed", lambda e: received.append(e))
    bus.publish(Event(type="order.placed", payload={"order_id": 42}))

    assert len(received) == 1
    assert received[0].payload == {"order_id": 42}


def test_redis_error_does_not_prevent_local_delivery():
    """xadd failure must be swallowed — local delivery must still happen."""
    received = []
    bus = RedisStreamEventBus(redis_url="redis://bad-host:9999")

    def _explode(event: Event) -> None:
        raise ConnectionError("redis unreachable")

    bus._publish_to_stream = _explode
    bus.subscribe("user.created", lambda e: received.append(e))
    bus.publish(Event(type="user.created", payload={"user_id": "1"}))

    assert len(received) == 1  # local subscriber was called despite Redis error


def test_unsubscribed_callbacks_not_called():
    received = []
    bus = RedisStreamEventBus(redis_url="redis://localhost:6379")
    bus._publish_to_stream = lambda e: None

    cb = lambda e: received.append(e)
    bus.subscribe("foo", cb)
    bus.unsubscribe("foo", cb)
    bus.publish(Event(type="foo", payload={}))

    assert received == []
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_redis_events.py -v
```

Expected: `ImportError: No module named 'lib.core.redis_events'`

- [ ] **Step 3: Implement RedisStreamEventBus**

Create `lib/core/redis_events.py`:

```python
"""RedisStreamEventBus — EventBus that also writes to Redis Streams.

Drop-in replacement for EventBus in main.py. All local pub/sub continues
to work unchanged. Every published event is also written to a Redis Stream
(`flex:events:{event.type}`) for cross-process or persistent consumers.

Redis errors are swallowed so local delivery never breaks.

Usage in main.py:
    from lib.core.redis_events import RedisStreamEventBus
    bus = RedisStreamEventBus(redis_url=config.redis_url)
    events = Events(bus)
"""
from __future__ import annotations

import json
import sys

from lib.contracts.base import Event
from lib.core.events import EventBus


class RedisStreamEventBus(EventBus):
    def __init__(self, redis_url: str, max_stream_len: int = 10_000):
        super().__init__()
        self._redis_url = redis_url
        self._max_len = max_stream_len

    def publish(self, event: Event) -> None:
        super().publish(event)  # local subscribers first
        try:
            self._publish_to_stream(event)
        except Exception as exc:
            print(f"[RedisStreamEventBus] stream write failed for {event.type!r}: {exc}", file=sys.stderr)

    def _publish_to_stream(self, event: Event) -> None:
        import redis as redis_lib
        r = redis_lib.from_url(self._redis_url, decode_responses=True)
        stream_key = f"flex:events:{event.type}"
        r.xadd(
            stream_key,
            {"event": event.type, "data": json.dumps(event.payload)},
            maxlen=self._max_len,
            approximate=True,
        )
        r.close()
```

- [ ] **Step 4: Run tests — verify they pass**

```
pytest tests/test_redis_events.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Run full suite**

```
pytest tests/ -q
```

Expected: all previous tests pass + 3 new.

- [ ] **Step 6: Commit**

```bash
git add lib/core/redis_events.py tests/test_redis_events.py
git commit -m "feat: RedisStreamEventBus — writes events to Redis Streams, local delivery preserved"
```

---

## Self-review

**Spec coverage:**
- ✅ `arq>=0.25` added to pyproject.toml
- ✅ `TaskQueue(SimpleService)` with `enqueue` + `job_status` actions
- ✅ `_enqueue` uses dedicated thread + `asyncio.run()` — no conflict with FastAPI loop
- ✅ `lib/tasks/jobs/email_job.py` — built-in example job with `send_email`
- ✅ `worker.py` at project root with `WorkerSettings`, `on_startup`/`on_shutdown` hooks
- ✅ `RedisStreamEventBus(EventBus)` overrides `publish(event: Event)` (correct override point — not `emit`)
- ✅ `super().publish(event)` called first — local subscribers never skipped
- ✅ `_publish_to_stream` swallows exceptions — local delivery never blocked by Redis failure
- ✅ Stream key: `flex:events:{event.type}` with `maxlen=10_000`

**Placeholder scan:** None. `on_startup`/`on_shutdown` are intentionally no-ops with a comment explaining they're the right hook point.

**Type consistency:** `publish(event: Event)` matches `EventBus.publish` signature exactly.

**Missing from plan (intentional defers):** main.py wiring (`RedisStreamEventBus` swap) and `TaskQueue` DI registration are simple one-liners the developer adds when they activate Phase B features. Documenting it here would duplicate what belongs in `main.py` comments.
