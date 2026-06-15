# Phase E: Storage & Observability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add blob file storage (upload/download/delete) with local and S3/MinIO backends, plus optional OpenTelemetry tracing for FastAPI and SQLAlchemy.

**Architecture:** `StorageAdapter(SimpleService)` ABC backed by `LocalStorageAdapter` and optionally `S3StorageAdapter`. `StorageRegistry` mirrors `CacheRegistry`. Vault keys matching `STORAGE_URL[_<ID>]` auto-register adapters at vault-unlock time. OTel setup lives in `lib/middleware/tracing.py` and is called in `main.py` only when `OTEL_ENDPOINT` is configured — the import is guarded so the app runs fine without the optional packages.

**Note:** `lib/adapters/file_adapter.py` reads tabular data (CSV/parquet). This is a separate blob adapter for upload/download of arbitrary files.

**Tech Stack:** Python `pathlib`, `boto3>=1.34` (optional), `opentelemetry-*` (optional extras).

**Spec:** `docs/superpowers/specs/2026-06-15-phase-e-storage-and-observability-design.md`

---

## File map

| Path | Status | Purpose |
|---|---|---|
| `lib/adapters/storage_adapter.py` | Create | `StorageAdapter` ABC + `LocalStorageAdapter` |
| `lib/adapters/s3_storage_adapter.py` | Create | `S3StorageAdapter` (boto3) |
| `lib/services/storage_registry.py` | Create | `StorageRegistry` class-level dict |
| `lib/config/settings.py` | Modify | Add `otel_endpoint` + `otel_service_name` |
| `lib/middleware/tracing.py` | Create | `configure_tracing(config)` — no-op without deps |
| `pyproject.toml` | Modify | Add `storage` and `otel` optional extras |
| `main.py` | Modify | Call `configure_tracing(config)` + register storage from vault |
| `tests/test_storage.py` | Create | Storage adapter unit tests (LocalStorage + mock S3) |

---

### Task 1: Local storage adapter and registry

**Files:**
- Create: `lib/adapters/storage_adapter.py`
- Create: `lib/services/storage_registry.py`
- Create: `tests/test_storage.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_storage.py`:

```python
import pytest
from pathlib import Path

from lib.adapters.storage_adapter import LocalStorageAdapter
from lib.contracts.base import ActionRequest
from lib.services.storage_registry import StorageRegistry


@pytest.fixture
def local(tmp_path):
    return LocalStorageAdapter(base_dir=str(tmp_path))


def test_upload_and_download(local):
    upload = local.execute(ActionRequest(
        action="upload",
        data={"key": "images/test.png", "content": b"PNG_BYTES", "content_type": "image/png"},
    ))
    assert upload.success
    assert upload.data["key"] == "images/test.png"
    assert upload.data["size"] == 9

    download = local.execute(ActionRequest(action="download", data={"key": "images/test.png"}))
    assert download.success
    assert download.data["content"] == b"PNG_BYTES"
    assert download.data["content_type"] == "image/png"


def test_delete(local):
    local.execute(ActionRequest(action="upload", data={"key": "f.txt", "content": b"x"}))
    result = local.execute(ActionRequest(action="delete", data={"key": "f.txt"}))
    assert result.success
    assert result.data["deleted"] is True

    download = local.execute(ActionRequest(action="download", data={"key": "f.txt"}))
    assert not download.success


def test_list_by_prefix(local):
    local.execute(ActionRequest(action="upload", data={"key": "a/1.txt", "content": b"1"}))
    local.execute(ActionRequest(action="upload", data={"key": "a/2.txt", "content": b"2"}))
    local.execute(ActionRequest(action="upload", data={"key": "b/3.txt", "content": b"3"}))

    result = local.execute(ActionRequest(action="list", data={"prefix": "a/"}))
    assert result.success
    assert set(result.data["keys"]) == {"a/1.txt", "a/2.txt"}


def test_path_traversal_rejected(local):
    result = local.execute(ActionRequest(
        action="upload",
        data={"key": "../../etc/passwd", "content": b"evil"},
    ))
    assert not result.success
    assert "traversal" in result.error.lower()


def test_storage_registry_register_and_get(tmp_path):
    adapter = LocalStorageAdapter(base_dir=str(tmp_path))
    StorageRegistry.register("files", adapter)
    assert StorageRegistry.get("files") is adapter


def test_storage_registry_raises_for_unknown():
    with pytest.raises(RuntimeError, match="not registered"):
        StorageRegistry.get("nonexistent-adapter-xyz")
```

- [ ] **Step 2: Run tests — verify they fail**

```
pytest tests/test_storage.py -v
```

Expected: `ImportError: No module named 'lib.adapters.storage_adapter'`

- [ ] **Step 3: Implement `StorageAdapter` ABC and `LocalStorageAdapter`**

Create `lib/adapters/storage_adapter.py`:

```python
"""Blob storage adapters — upload, download, delete, list.

Distinct from lib/adapters/file_adapter.py which reads tabular data.
These adapters handle arbitrary binary files (images, PDFs, exports).

LocalStorageAdapter writes to a filesystem directory.
S3StorageAdapter is in s3_storage_adapter.py (requires boto3).

All adapters follow the SimpleService contract:
    action="upload"   data={"key": "...", "content": bytes, "content_type": "..."}
    action="download" data={"key": "..."}
    action="delete"   data={"key": "..."}
    action="list"     data={"prefix": "..."}

Register adapters at startup via StorageRegistry.register(name, adapter).
"""
from __future__ import annotations

from abc import abstractmethod
from pathlib import Path

from lib.core.interfaces import SimpleService


class StorageAdapter(SimpleService):
    """Abstract base class for blob storage backends."""

    @abstractmethod
    def upload(self, data: dict) -> dict:
        """Store content under key. Returns {"key": ..., "size": N}."""

    @abstractmethod
    def download(self, data: dict) -> dict:
        """Retrieve content by key. Returns {"key": ..., "content": bytes, "content_type": ...}."""

    @abstractmethod
    def delete(self, data: dict) -> dict:
        """Remove key. Returns {"deleted": True}."""

    @abstractmethod
    def list(self, data: dict) -> dict:
        """List keys matching prefix. Returns {"keys": [...]}."""


class LocalStorageAdapter(StorageAdapter):
    """Stores blobs as files under a base directory.

    Paths are resolved relative to base_dir. Path traversal (../) raises ValueError.
    """

    def __init__(self, base_dir: str):
        self._base = Path(base_dir).resolve()

    def _resolve(self, key: str) -> Path:
        target = (self._base / key).resolve()
        try:
            target.relative_to(self._base)
        except ValueError:
            raise ValueError(f"Path traversal detected in key: {key!r}")
        return target

    def upload(self, data: dict) -> dict:
        key = data["key"]
        content: bytes = data["content"]
        content_type: str = data.get("content_type", "application/octet-stream")
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        # Store content_type in a companion sidecar file
        (path.parent / (path.name + ".ct")).write_text(content_type, encoding="utf-8")
        return {"key": key, "size": len(content)}

    def download(self, data: dict) -> dict:
        key = data["key"]
        path = self._resolve(key)
        if not path.exists():
            raise FileNotFoundError(f"Key not found: {key!r}")
        ct_path = path.parent / (path.name + ".ct")
        content_type = ct_path.read_text(encoding="utf-8") if ct_path.exists() else "application/octet-stream"
        return {"key": key, "content": path.read_bytes(), "content_type": content_type}

    def delete(self, data: dict) -> dict:
        key = data["key"]
        path = self._resolve(key)
        if not path.exists():
            raise FileNotFoundError(f"Key not found: {key!r}")
        path.unlink()
        ct_path = path.parent / (path.name + ".ct")
        if ct_path.exists():
            ct_path.unlink()
        return {"deleted": True}

    def list(self, data: dict) -> dict:
        prefix = data.get("prefix", "")
        base = self._resolve(prefix.rstrip("/")) if prefix else self._base
        if not base.exists():
            return {"keys": []}
        keys = []
        for p in base.rglob("*"):
            if p.is_file() and not p.name.endswith(".ct"):
                rel = p.relative_to(self._base).as_posix()
                keys.append(rel)
        return {"keys": sorted(keys)}
```

- [ ] **Step 4: Create `StorageRegistry`**

Create `lib/services/storage_registry.py`:

```python
"""StorageRegistry — named store for StorageAdapter instances.

Mirrors CacheRegistry but for blob storage backends.
Vault keys matching STORAGE_URL[_<ID>] are auto-registered at vault-unlock time.

Convention:
    STORAGE_URL           → registered as "default"
    STORAGE_URL_CDN       → registered as "cdn"
    STORAGE_URL_ARCHIVE   → registered as "archive"
"""
from lib.adapters.storage_adapter import StorageAdapter


class StorageRegistry:
    _adapters: dict[str, StorageAdapter] = {}

    @classmethod
    def register(cls, name: str, adapter: StorageAdapter) -> None:
        cls._adapters[name] = adapter

    @classmethod
    def get(cls, name: str) -> StorageAdapter:
        if name not in cls._adapters:
            raise RuntimeError(f"Storage adapter {name!r} not registered")
        return cls._adapters[name]

    @classmethod
    def list(cls) -> list[str]:
        return list(cls._adapters.keys())
```

- [ ] **Step 5: Run tests — verify they pass**

```
pytest tests/test_storage.py -v
```

Expected: 7 passed.

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all previous tests pass + 7 new.

- [ ] **Step 7: Commit**

```bash
git add lib/adapters/storage_adapter.py lib/services/storage_registry.py tests/test_storage.py
git commit -m "feat: LocalStorageAdapter + StorageRegistry — blob upload/download/delete/list"
```

---

### Task 2: S3 storage adapter and vault auto-registration

**Files:**
- Create: `lib/adapters/s3_storage_adapter.py`
- Modify: `pyproject.toml` — add `storage` optional extra
- Modify: `main.py` — `_register_storage_from_vault()` inside `_on_vault_unlocked`

- [ ] **Step 1: Add `storage` optional extra to `pyproject.toml`**

In `pyproject.toml`, add to `[project.optional-dependencies]`:

```toml
[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "fakeredis>=2.20",
    "anyio[trio]>=4.0",
]
storage = [
    "boto3>=1.34",
]
otel = [
    "opentelemetry-sdk>=1.25",
    "opentelemetry-instrumentation-fastapi>=0.46b0",
    "opentelemetry-instrumentation-sqlalchemy>=0.46b0",
    "opentelemetry-exporter-otlp-proto-http>=1.25",
]
```

- [ ] **Step 2: Implement `S3StorageAdapter`**

Create `lib/adapters/s3_storage_adapter.py`:

```python
"""S3StorageAdapter — boto3-backed blob storage (AWS S3 or MinIO).

Requires: pip install flex-templates[storage]

Vault key convention:
    STORAGE_URL          → s3://bucket/prefix?endpoint_url=http://minio:9000
    STORAGE_URL_CDN      → s3://cdn-bucket/

The endpoint_url query param is optional — omit for real AWS S3.
"""
from __future__ import annotations

from lib.adapters.storage_adapter import StorageAdapter


class S3StorageAdapter(StorageAdapter):
    def __init__(self, bucket: str, prefix: str = "", endpoint_url: str | None = None):
        try:
            import boto3
        except ImportError as exc:
            raise ImportError(
                "S3StorageAdapter requires boto3: pip install flex-templates[storage]"
            ) from exc

        import boto3 as _boto3
        kwargs = {}
        if endpoint_url:
            kwargs["endpoint_url"] = endpoint_url
        self._s3 = _boto3.client("s3", **kwargs)
        self._bucket = bucket
        self._prefix = prefix.rstrip("/")

    def _key(self, user_key: str) -> str:
        return f"{self._prefix}/{user_key}" if self._prefix else user_key

    def upload(self, data: dict) -> dict:
        key = data["key"]
        content: bytes = data["content"]
        content_type: str = data.get("content_type", "application/octet-stream")
        s3_key = self._key(key)
        self._s3.put_object(
            Bucket=self._bucket,
            Key=s3_key,
            Body=content,
            ContentType=content_type,
        )
        return {"key": key, "size": len(content)}

    def download(self, data: dict) -> dict:
        key = data["key"]
        s3_key = self._key(key)
        resp = self._s3.get_object(Bucket=self._bucket, Key=s3_key)
        content = resp["Body"].read()
        content_type = resp.get("ContentType", "application/octet-stream")
        return {"key": key, "content": content, "content_type": content_type}

    def delete(self, data: dict) -> dict:
        key = data["key"]
        self._s3.delete_object(Bucket=self._bucket, Key=self._key(key))
        return {"deleted": True}

    def list(self, data: dict) -> dict:
        prefix = data.get("prefix", "")
        s3_prefix = self._key(prefix) if prefix else (self._prefix + "/" if self._prefix else "")
        paginator = self._s3.get_paginator("list_objects_v2")
        keys = []
        for page in paginator.paginate(Bucket=self._bucket, Prefix=s3_prefix):
            for obj in page.get("Contents", []):
                rel = obj["Key"]
                if self._prefix:
                    rel = rel[len(self._prefix) + 1:]
                keys.append(rel)
        return {"keys": keys}

    @classmethod
    def from_url(cls, url: str) -> "S3StorageAdapter":
        """Parse s3://bucket/prefix?endpoint_url=... and construct adapter."""
        from urllib.parse import urlparse, parse_qs
        parsed = urlparse(url)
        bucket = parsed.netloc
        prefix = parsed.path.lstrip("/")
        qs = parse_qs(parsed.query)
        endpoint_url = qs.get("endpoint_url", [None])[0]
        return cls(bucket=bucket, prefix=prefix, endpoint_url=endpoint_url)
```

- [ ] **Step 3: Add `_register_storage_from_vault` to `main.py`**

In `main.py`, add the helper function near the existing `_register_caches_from_vault`:

```python
def _register_storage_from_vault(vault) -> None:
    """Scan vault keys for STORAGE_URL[_ID] and register storage adapters."""
    from lib.services.storage_registry import StorageRegistry

    for key in vault.keys():
        if not key.startswith("STORAGE_URL"):
            continue
        id_suffix = key[len("STORAGE_URL"):]
        id_part = id_suffix.lstrip("_").lower()
        registry_name = id_part or "default"
        url = vault.get(key)
        try:
            if url.startswith("s3://"):
                from lib.adapters.s3_storage_adapter import S3StorageAdapter
                adapter = S3StorageAdapter.from_url(url)
            else:
                from lib.adapters.storage_adapter import LocalStorageAdapter
                adapter = LocalStorageAdapter(base_dir=url)
            StorageRegistry.register(registry_name, adapter)
        except Exception as e:
            print(f"Warning: Failed to register storage {registry_name!r}: {e}")
```

Then call it inside `_on_vault_unlocked`:

```python
    def _on_vault_unlocked(_event):
        # ... existing code ...
        _register_caches_from_vault(vault)
        _register_storage_from_vault(vault)  # ← add this line
```

- [ ] **Step 4: Run full suite**

```
pytest tests/ -q
```

Expected: all pass (S3 adapter has no tests that hit real AWS — they're skipped without boto3+moto).

- [ ] **Step 5: Commit**

```bash
git add lib/adapters/s3_storage_adapter.py lib/services/storage_registry.py pyproject.toml main.py
git commit -m "feat: S3StorageAdapter + vault auto-registration — STORAGE_URL[_ID] convention"
```

---

### Task 3: Optional OpenTelemetry tracing

**Files:**
- Modify: `lib/config/settings.py`
- Create: `lib/middleware/tracing.py`
- Modify: `main.py` — call `configure_tracing(config)` at startup

- [ ] **Step 1: Add OTel settings to `AppConfig`**

In `lib/config/settings.py`, add two fields after the `# ── Deployment` block:

```python
    # ── Observability ──────────────────────────────────────────────────────
    otel_endpoint: str = ""         # e.g. http://tempo:4318/v1/traces
    otel_service_name: str = "flex-templates"
```

- [ ] **Step 2: Implement `configure_tracing`**

Create `lib/middleware/tracing.py`:

```python
"""OpenTelemetry tracing — optional. No-op when packages are not installed.

Install with:
    pip install flex-templates[otel]

Configure with environment variables:
    OTEL_ENDPOINT=http://tempo:4318/v1/traces
    OTEL_SERVICE_NAME=my-app

When OTEL_ENDPOINT is empty, this module does nothing.
Flet UI events are not traced — only FastAPI routes and SQLAlchemy queries.
"""
from __future__ import annotations

import sys

_initialized = False


def configure_tracing(config) -> None:
    """Set up OTel tracing if OTEL_ENDPOINT is configured and packages are installed.

    Idempotent — safe to call multiple times (only initializes on first call).
    """
    global _initialized
    if _initialized:
        return
    if not config.otel_endpoint:
        return

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    except ImportError:
        print(
            "[tracing] OpenTelemetry packages not installed — tracing disabled. "
            "Install with: pip install flex-templates[otel]",
            file=sys.stderr,
        )
        return

    resource = Resource.create({"service.name": config.otel_service_name})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=config.otel_endpoint)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    FastAPIInstrumentor().instrument()
    SQLAlchemyInstrumentor().instrument()

    _initialized = True
    print(f"[tracing] OpenTelemetry sending to {config.otel_endpoint!r}", file=sys.stderr)
```

- [ ] **Step 3: Call `configure_tracing` in `main.py`**

In `main.py`, add the import and call near the top of `main()`, after `setup_logging`:

```python
from lib.middleware.tracing import configure_tracing

def main():
    config = AppConfig()
    setup_logging("DEBUG" if config.debug else "INFO")
    configure_tracing(config)  # ← add this line (no-op when OTEL_ENDPOINT is empty)
    # ... rest of main() unchanged ...
```

- [ ] **Step 4: Write a smoke test for the no-OTel path**

Add to `tests/test_tracing.py`:

```python
def test_configure_tracing_is_noop_when_no_endpoint():
    from lib.middleware.tracing import configure_tracing

    class _Cfg:
        otel_endpoint = ""
        otel_service_name = "test"

    configure_tracing(_Cfg())  # must not raise even without otel packages installed
```

- [ ] **Step 5: Run tests**

```
pytest tests/test_tracing.py -v
```

Expected: 1 passed (no-op path, no OTel packages needed).

- [ ] **Step 6: Run full suite**

```
pytest tests/ -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add lib/config/settings.py lib/middleware/tracing.py tests/test_tracing.py main.py
git commit -m "feat: optional OTel tracing — no-op without packages, configures via OTEL_ENDPOINT"
```

---

## Self-review

**Spec coverage:**
- ✅ `StorageAdapter(SimpleService)` ABC with four actions: `upload`, `download`, `delete`, `list`
- ✅ `LocalStorageAdapter` resolves paths under `base_dir`, raises `ValueError` for `../` traversal
- ✅ `S3StorageAdapter` wraps boto3, works for both AWS S3 and MinIO (endpoint_url param)
- ✅ `StorageRegistry` mirrors `CacheRegistry` — `register`/`get`/`list` class methods
- ✅ `STORAGE_URL[_<ID>]` vault key convention: no suffix → `"default"`, `_CDN` → `"cdn"`
- ✅ URL format: `s3://bucket/prefix?endpoint_url=...` for S3, plain path for local
- ✅ `_register_storage_from_vault` called inside `_on_vault_unlocked`
- ✅ `otel_endpoint` + `otel_service_name` added to `AppConfig`
- ✅ `configure_tracing` is a no-op when `otel_endpoint` is empty
- ✅ Missing OTel packages produce a warning, not an exception
- ✅ `_initialized` guard prevents double-instrumentation
- ✅ FastAPI + SQLAlchemy auto-instrumented (not Flet)
- ✅ `[storage]` and `[otel]` extras added to `pyproject.toml`

**Placeholder scan:** None. Content-type stored in `.ct` sidecar for local adapter is a concrete decision, not placeholder.

**Type consistency:** `StorageAdapter` inherits `SimpleService` so `execute()` dispatch works automatically — `upload`, `download`, `delete`, `list` match action names.
