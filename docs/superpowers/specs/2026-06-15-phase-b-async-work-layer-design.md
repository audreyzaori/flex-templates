# Phase B: Async Work Layer Design

**Goal:** Enable user-triggered background tasks with retry, persistence, and cross-process event delivery without blocking the FastAPI request cycle.

## What we're building

Two components that share Redis (already a dependency): (1) an ARQ task queue for ad-hoc background jobs, (2) a Redis Streams-backed EventBus for reliable event delivery that survives process restarts.

## Architecture

`TaskQueue` is a `SimpleService` added to `main.py` props — views and services enqueue jobs by calling `execute(ActionRequest(action="enqueue", data={"job": "send_email", "payload": {...}}))`. Jobs live in `lib/tasks/jobs/` and are loaded by the ARQ worker process. `TaskQueue.enqueue()` is synchronous (uses `asyncio.run()`) so it works from any sync service method.

`RedisStreamEventBus` extends the existing `EventBus` and overrides `publish(event: Event)`. It first calls `super().publish(event)` (keeping all local in-process subscribers working), then writes to `flex:events:{event.type}` Redis Stream with `xadd`. If Redis is unreachable the `xadd` is silently swallowed — local delivery never breaks.

`RedisStreamEventBus` is a drop-in replacement in `main.py`. All existing event subscribers require zero changes.

## Components

- Modify `pyproject.toml` — add `arq>=0.25` to `[project.dependencies]`
- `lib/tasks/queue.py` — `TaskQueue(SimpleService)`: `enqueue` + `job_status` actions
- `lib/tasks/jobs/__init__.py` — empty, marks as package
- `lib/tasks/jobs/email_job.py` — `send_email(ctx, payload)` ARQ job function (built-in example)
- `worker.py` — top-level ARQ `WorkerSettings` class; discovers all jobs from `lib/tasks/jobs/`
- `lib/core/redis_events.py` — `RedisStreamEventBus(EventBus)`: overrides `publish(event: Event)`
- Modify `main.py` — optional: swap `EventBus` for `RedisStreamEventBus` when Redis is configured
- `tests/test_task_queue.py` — unit tests for `TaskQueue` using `arq.testing`

## Design decisions

- ARQ is asyncio-native. `TaskQueue.enqueue()` bridges to sync via `asyncio.get_event_loop().run_until_complete()` with a new loop created if none exists. This is safe because FastAPI's async event loop never reaches `TaskQueue` — `TaskQueue` is called from sync service methods.
- `RedisStreamEventBus.publish()` signature: `def publish(self, event: Event) -> None` — exactly matches `EventBus.publish`. No signature change.
- Stream key: `flex:events:{event.type}`, `maxlen=10_000` per stream (XADD MAXLEN option).
- Worker auto-discovers jobs by importing all modules in `lib/tasks/jobs/` and collecting callables marked with `@arq_task` decorator.
- `worker.py` is standalone — it connects to Redis itself using the `REDIS_URL` env var.
- ARQ `WorkerSettings.on_startup` / `on_shutdown` hooks are no-ops for now but documented as the place to open DB connections if jobs need them.

## Out of scope

Task progress websocket, task admin UI, dead-letter queue reprocessing, ARQ cron jobs.
