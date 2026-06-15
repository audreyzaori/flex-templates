# Phase E: Storage & Observability Design

**Goal:** Add blob file storage (upload/download/delete) with local and S3/MinIO backends, plus optional OpenTelemetry distributed tracing for FastAPI and SQLAlchemy.

## What we're building

Two independent additions: (1) `StorageAdapter` interface behind a `StorageRegistry` (mirrors `CacheRegistry`), (2) OTel tracing as an optional extra (`pip install flex-templates[otel]`).

Note: `lib/adapters/file_adapter.py` already exists and reads tabular data (CSV/JSON/parquet). This is a *separate* blob storage adapter — it handles upload/download of arbitrary files, not tabular data querying.

## Architecture

**Storage:** `StorageAdapter(SimpleService)` ABC with four actions: `upload`, `download`, `delete`, `list`. `LocalStorageAdapter` writes to a filesystem `Path`. `S3StorageAdapter` wraps boto3's S3 client — it works for both AWS S3 and MinIO (same API). `StorageRegistry` mirrors `CacheRegistry` — class-level dict, `register(name, adapter)` / `get(name)`. Vault keys follow `STORAGE_URL[_<ID>]` (no `_ID` suffix → name `"default"`). `main.py` reads vault keys matching `STORAGE_*` at startup and auto-registers adapters. Route files and services call `StorageRegistry.get("default")` or `StorageRegistry.get("cdn")`.

**Tracing:** `configure_tracing(config)` in `lib/middleware/tracing.py` sets up OTel with FastAPI and SQLAlchemy auto-instrumentation. Called in `main.py` when `OTEL_ENDPOINT` is set in config. Everything is guarded with `try/import` so missing optional deps are a silent no-op. Flet UI is not traced — only FastAPI routes and SQLAlchemy queries.

## Components

- `lib/adapters/storage_adapter.py` — `StorageAdapter(SimpleService)` ABC + `LocalStorageAdapter`
- `lib/adapters/s3_storage_adapter.py` — `S3StorageAdapter` (boto3, optional dep)
- `lib/services/storage_registry.py` — `StorageRegistry` class-level dict
- Modify `main.py` — `_register_storage_from_vault()` called inside `_on_vault_unlocked`
- Modify `lib/config/settings.py` — add `OTEL_ENDPOINT: str = ""` and `OTEL_SERVICE_NAME: str = "flex-templates"`
- `lib/middleware/tracing.py` — `configure_tracing(config: AppConfig)`, no-op when deps missing
- Modify `pyproject.toml` — add `[project.optional-dependencies]`: `storage = ["boto3>=1.34"]`, `otel = ["opentelemetry-sdk", "opentelemetry-instrumentation-fastapi", "opentelemetry-instrumentation-sqlalchemy", "opentelemetry-exporter-otlp-proto-http"]`
- Modify `main.py` — call `configure_tracing(config)` early in startup
- `tests/test_storage.py` — LocalStorageAdapter tests using `tmp_path`; S3 adapter tested with moto mock

## Storage action contract

| Action | Input `data` | Output `data` |
|---|---|---|
| `upload` | `{"key": "uploads/img.png", "content": bytes, "content_type": "image/png"}` | `{"key": "uploads/img.png", "size": N}` |
| `download` | `{"key": "uploads/img.png"}` | `{"key": "...", "content": bytes, "content_type": "..."}` |
| `delete` | `{"key": "uploads/img.png"}` | `{"deleted": True}` |
| `list` | `{"prefix": "uploads/"}` | `{"keys": ["uploads/img.png", ...]}` |

## Vault key convention for storage

| Vault key | Registry name | Backend |
|---|---|---|
| `STORAGE_URL` | `"default"` | local path if starts with `/` or `./`, else S3 URL |
| `STORAGE_URL_CDN` | `"cdn"` | same detection logic |
| `STORAGE_URL_ARCHIVE` | `"archive"` | same |

URL format: `file:///data/uploads` (local) or `s3://bucket/prefix?endpoint_url=http://minio:9000` (S3/MinIO).

## Design decisions

- `LocalStorageAdapter` resolves all paths relative to its `base_dir` and raises `ValueError` for path traversal attempts (`../`).
- `S3StorageAdapter.upload()` sets `ContentType` from `content_type` if provided, falling back to `application/octet-stream`.
- `boto3` is an optional dep — `S3StorageAdapter` raises `ImportError` with a helpful message if boto3 is not installed.
- OTel exporter format: OTLP over HTTP (not gRPC) — simpler for Proxmox self-hosted collectors (Jaeger, Tempo).
- `configure_tracing()` is idempotent — safe to call multiple times, only initializes once via a module-level `_initialized` flag.
- No tracing on Flet events — Flet is a desktop GUI, not an HTTP stack. Tracing the FastAPI routes is enough.

## Out of scope

Signed URLs, streaming (chunked) uploads, storage migration utilities, Prometheus `/metrics` endpoint.
