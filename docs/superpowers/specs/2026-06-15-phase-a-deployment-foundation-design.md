# Phase A: Deployment Foundation Design

**Goal:** Make the app deployable as a Docker container on Proxmox with proper health endpoints for reverse-proxy integration.

## What we're building

Three health-check HTTP endpoints and Docker artifacts (Dockerfile + docker-compose). These unblock deployment behind Traefik, Nginx, or Caddy on Proxmox and give container orchestrators a way to probe liveness and readiness.

## Architecture

Health endpoints live in `lib/api/routes/health.py` with `_PUBLIC_ROUTER = True` — mounted in the public sub-router so no Bearer token is required. Docker artifacts live at the project root. The Dockerfile defaults to `API_ONLY=true` since Flet's desktop window cannot run in a container.

## Components

- `lib/api/routes/health.py` — three endpoints: liveness, readiness (DB probe), uptime
- `Dockerfile` — single-stage Python 3.12-slim build, `API_ONLY=true` default
- `docker-compose.yml` — app + postgres + redis with healthchecks and volume mounts
- `.dockerignore` — excludes `.secrets/`, `__pycache__/`, `.git/`, `dev.db`, test artifacts
- `tests/test_health.py` — four unit tests via TestClient + one monkeypatch for 503

## Endpoint contract

| Path | Purpose | Success | Failure |
|---|---|---|---|
| `GET /v1/health` | Liveness — process alive? | 200 `{"status":"ok","ts":"..."}` | Never fails |
| `GET /v1/health/live` | Liveness + uptime seconds | 200 `{"status":"ok","uptime_seconds":N}` | Never fails |
| `GET /v1/health/ready` | Readiness — DB reachable? | 200 `{"status":"ready","db":"ok"}` | 503 with detail |

## Design decisions

- `/health` and `/health/live` are pure liveness — they always return 200 while the process is running. Only `/health/ready` can return 503.
- `_START_TIME` is a module-level `time.time()` so uptime survives across requests.
- The Docker workflow for Proxmox: run the setup wizard on a workstation, copy `.secrets/` to the server, mount it as a read-only volume. The container starts with `SETUP_COMPLETE=true` already present.
- `API_ONLY=true` is set in the Dockerfile ENV — Flet's display is not available in containers.

## Out of scope

Prometheus `/metrics` endpoint (Phase E). Kubernetes-specific probes (same endpoints work).
