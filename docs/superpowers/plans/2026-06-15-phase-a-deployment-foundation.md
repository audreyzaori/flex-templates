# Phase A: Deployment Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add health-check endpoints and Docker artifacts so the app can be deployed on Proxmox behind a reverse proxy with zero additional wiring.

**Architecture:** Health routes live in `lib/api/routes/health.py` with `_PUBLIC_ROUTER = True` — the auto-discovery in `router_registry.py` mounts them under `/v1/health` with no auth. Docker artifacts live at the project root. The setup wizard runs on a workstation; the completed `.secrets/` directory is copied to the server and mounted as a read-only volume.

**Tech Stack:** FastAPI, Python 3.12-slim Docker image, docker-compose v3.9, pytest + monkeypatch.

**Spec:** `docs/superpowers/specs/2026-06-15-phase-a-deployment-foundation-design.md`

---

## File map

| Path | Status | Purpose |
|---|---|---|
| `lib/api/routes/health.py` | Create | Three health-check endpoints |
| `tests/test_health.py` | Create | Unit tests via TestClient |
| `Dockerfile` | Create | Single-stage Python 3.12 image |
| `docker-compose.yml` | Create | App + postgres + redis with healthchecks |
| `.dockerignore` | Create | Exclude secrets and build artifacts |

---

### Task 1: Health check endpoints

**Files:**
- Create: `lib/api/routes/health.py`
- Create: `tests/test_health.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_health.py`:

```python
import time
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _make_app():
    import lib.api.routes.health as h
    app = FastAPI()
    app.include_router(h.router)
    return app


def test_health_liveness_always_200():
    resp = TestClient(_make_app()).get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "ts" in body


def test_live_includes_uptime():
    resp = TestClient(_make_app()).get("/health/live")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert isinstance(body["uptime_seconds"], float)
    assert body["uptime_seconds"] >= 0


def test_ready_ok_when_db_available():
    import lib.api.routes.health as h

    class _MockSession:
        def execute(self, *a):
            return None
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return None

    class _MockFactory:
        def session(self):
            return _MockSession()

    app = FastAPI()
    app.include_router(h.router)
    with patch.object(h.ConnectionRegistry, "get", return_value=_MockFactory()):
        resp = TestClient(app).get("/health/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"


def test_ready_503_when_db_unavailable():
    import lib.api.routes.health as h

    app = FastAPI()
    app.include_router(h.router)
    with patch.object(h.ConnectionRegistry, "get", side_effect=RuntimeError("db down")):
        resp = TestClient(app).get("/health/ready")
    assert resp.status_code == 503
    assert "db down" in resp.json()["detail"]
```

- [ ] **Step 2: Run tests — verify all four fail**

```
pytest tests/test_health.py -v
```

Expected: 4 errors — `ModuleNotFoundError: No module named 'lib.api.routes.health'`

- [ ] **Step 3: Write the health route module**

Create `lib/api/routes/health.py`:

```python
from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from lib.database.session import ConnectionRegistry

_PUBLIC_ROUTER = True
router = APIRouter(prefix="/health", tags=["health"])

_START_TIME = time.monotonic()


@router.get("")
def liveness():
    return {"status": "ok", "ts": datetime.now(timezone.utc).isoformat()}


@router.get("/live")
def live():
    return {
        "status": "ok",
        "uptime_seconds": round(time.monotonic() - _START_TIME, 2),
    }


@router.get("/ready")
def ready():
    try:
        factory = ConnectionRegistry.get()
        with factory.session() as s:
            s.execute(text("SELECT 1"))
        return {"status": "ready", "db": "ok"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))
```

- [ ] **Step 4: Run tests — verify all four pass**

```
pytest tests/test_health.py -v
```

Expected output:
```
test_health_liveness_always_200 PASSED
test_live_includes_uptime PASSED
test_ready_ok_when_db_available PASSED
test_ready_503_when_db_unavailable PASSED
4 passed
```

- [ ] **Step 5: Verify full test suite still passes**

```
pytest tests/ -q
```

Expected: all existing tests pass + 4 new.

- [ ] **Step 6: Commit**

```bash
git add lib/api/routes/health.py tests/test_health.py
git commit -m "feat: health check endpoints — liveness, readiness, uptime"
```

---

### Task 2: Docker deployment artifacts

**Files:**
- Create: `Dockerfile`
- Create: `docker-compose.yml`
- Create: `.dockerignore`

- [ ] **Step 1: Create `.dockerignore`**

Create `.dockerignore`:

```
.secrets/
__pycache__/
*.pyc
*.pyo
.git/
.gitignore
.pytest_cache/
htmlcov/
*.egg-info/
dev.db
.env
```

Note: `.secrets/` is intentionally excluded — it is mounted as a volume at runtime so secrets are not baked into the image.

- [ ] **Step 2: Create `Dockerfile`**

Create `Dockerfile`:

```dockerfile
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    API_ONLY=true

COPY pyproject.toml .
RUN pip install --no-cache-dir -e .

COPY . .

EXPOSE 8080

CMD ["python", "run.py"]
```

`libpq-dev gcc` is needed to compile psycopg2 from source. If you switch to `psycopg2-binary`, you can remove that `RUN apt-get` line to shrink the image.

- [ ] **Step 3: Create `docker-compose.yml`**

Create `docker-compose.yml`:

```yaml
version: "3.9"

services:
  app:
    build: .
    ports:
      - "${APP_PORT:-8080}:8080"
    environment:
      API_ONLY: "true"
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    volumes:
      - ./.secrets:/app/.secrets:ro
    restart: unless-stopped

  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-flex}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-flex}
      POSTGRES_DB: ${POSTGRES_DB:-flex}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-flex}"]
      interval: 5s
      timeout: 5s
      retries: 5
    restart: unless-stopped

  redis:
    image: redis:7-alpine
    volumes:
      - redis_data:/data
    command: redis-server --appendonly yes
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 3s
      retries: 5
    restart: unless-stopped

volumes:
  postgres_data:
  redis_data:
```

**Deployment workflow for Proxmox:**
1. Complete setup wizard on your local workstation (`python run.py`)
2. Copy `.secrets/` to the server: `scp -r .secrets/ user@proxmox-host:/app/.secrets/`
3. On the server: `docker-compose up -d`
4. The app starts with `SETUP_COMPLETE=true` already present in the mounted `.secrets/` — wizard is skipped

`DATABASE_POSTGRES` is encrypted in `.secrets/vault.json` and unlocked at runtime via SecurityView. It is never set as a plain docker-compose environment variable.

- [ ] **Step 4: Verify docker-compose config is valid**

```bash
docker-compose config
```

Expected: prints expanded YAML with no errors.

- [ ] **Step 5: Commit**

```bash
git add Dockerfile docker-compose.yml .dockerignore
git commit -m "feat: Docker deployment artifacts — Dockerfile, docker-compose, dockerignore"
```

---

## Self-review

**Spec coverage:**
- ✅ Three health endpoints: `/health` (liveness), `/health/live` (uptime), `/health/ready` (readiness probe)
- ✅ `_PUBLIC_ROUTER = True` — auto-mounted in public sub-router, no Bearer required
- ✅ `_START_TIME` module-level for uptime persistence
- ✅ `/health/ready` returns 503 with detail when DB unreachable
- ✅ Dockerfile with `API_ONLY=true` default
- ✅ docker-compose.yml with app + postgres + redis and healthchecks
- ✅ `.secrets/` mounted as read-only volume (not baked into image)
- ✅ `.dockerignore` excludes `.secrets/`, `.git/`, build artifacts
- ✅ Deployment workflow for Proxmox documented in plan

**Placeholder scan:** None found.

**Type consistency:** `ConnectionRegistry.get()` returns a `SessionFactory` which has `.session()` context manager — matches existing usage in codebase.
