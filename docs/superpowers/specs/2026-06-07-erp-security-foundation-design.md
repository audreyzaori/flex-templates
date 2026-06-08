# ERP Security Foundation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rework flex-templates into a personal ERP/dashboard framework with a self-contained security foundation: six new DB templates, a PermissionResolver middleware, a config-object App Factory, and an environment-driven bootstrap that handles dev/prod lifecycle automatically.

**Architecture:** Config-object factory pattern — `FrameworkConfig` (Pydantic BaseSettings) drives everything; `create_app(config)` returns a fully-wired FastAPI app; `create_flet_app(config, page_fn)` wraps it for desktop. All security logic lives in `lib/security/`; permission resolution in `lib/auth/permissions.py`; factory in `lib/factory/`.

**Tech Stack:** FastAPI, SQLAlchemy 2.0, Alembic, Pydantic Settings v2, bcrypt, python-jose, Redis (optional), Flet 0.84+

---

## Section 1 — Architecture & Structure

### New modules

```
lib/
  security/
    vault.py            (exists)
    vault_service.py    (exists)
    vault_store.py      (exists)
    crypto.py           (exists)
    password.py         (exists)
    bootstrap.py        NEW — .secrets/.env generation, admin seeding, prod gate
    headers.py          NEW — SecurityHeadersMiddleware

  factory/
    __init__.py
    config.py           NEW — FrameworkConfig (BaseSettings)
    app_factory.py      NEW — create_app(config) → FastAPI
    flet_factory.py     NEW — create_flet_app(config, page_fn)

  auth/
    jwt_handler.py      (exists)
    dependencies.py     (exists — add get_flet_user)
    permissions.py      NEW — PermissionResolver + requires()

  models/
    mixins.py           NEW — AuditMixin (created_at, updated_at)
    client.py           NEW
    permission.py       NEW
    role_permission.py  NEW (junction Table only, no ORM class)
    user_permission.py  NEW (per-user overrides)
    session.py          NEW (JWT revocation)
    api_key.py          NEW
    user.py             MODIFY — add is_superuser, client_id FK

  repositories/
    client_repository.py      NEW
    permission_repository.py  NEW (includes get_effective_permissions)
    session_repository.py     NEW
    api_key_repository.py     NEW

  ui/
    api_client.py       NEW — ApiClient (httpx wrapper for Flet views)

  api/
    server.py           MODIFY — CORS mount moves here from main.py
```

### Consumer main.py after this work (~20 lines)

```python
from lib.factory.app_factory import create_app
from lib.factory.config import FrameworkConfig

config = FrameworkConfig()
app = create_app(config)
```

---

## Section 2 — Security DB Templates

### AuditMixin (`lib/models/mixins.py`)

```python
class AuditMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
```

### Client (`lib/models/client.py`)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | uuid4 default |
| name | String unique | display name |
| slug | String unique | url-safe identifier |
| is_active | Boolean | default True |
| plan_tier | String | "free" \| "pro" \| "enterprise", default "free" |
| created_at | DateTime | via AuditMixin |
| updated_at | DateTime | via AuditMixin |

### Permission (`lib/models/permission.py`)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| name | String unique | e.g. "read:reports" |
| resource | String | e.g. "reports" |
| action | String | e.g. "read" |
| description | String nullable | |
| created_at | DateTime | via AuditMixin |

### role_permissions (`lib/models/role_permission.py`)

Junction `Table` only (no ORM class):
```python
role_permissions = Table(
    "role_permissions", Base.metadata,
    Column("role_id", Uuid, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_id", Uuid, ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
)
```

Role model gains: `permissions: Mapped[List[Permission]]` relationship via `role_permissions`.

### UserPermission (`lib/models/user_permission.py`)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK → users.id CASCADE | |
| permission_id | UUID FK → permissions.id CASCADE | |
| granted | Boolean | True = explicit grant, False = explicit revoke |

Unique constraint on `(user_id, permission_id)`.

### Session (`lib/models/session.py`)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK → users.id CASCADE | |
| jti | String unique | JWT ID claim (uuid4) |
| expires_at | DateTime | |
| is_revoked | Boolean | default False |
| client_ip | String nullable | audit trail |
| created_at | DateTime | via AuditMixin |

### ApiKey (`lib/models/api_key.py`)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK → users.id CASCADE | owner |
| client_id | UUID FK → clients.id nullable | scope (None = global) |
| key_hash | String unique | bcrypt hash of raw key |
| name | String | human label |
| is_active | Boolean | default True |
| expires_at | DateTime nullable | None = no expiry |
| last_used_at | DateTime nullable | updated on each use |
| created_at | DateTime | via AuditMixin |

### User model changes (`lib/models/user.py`)

Add two columns:
```python
is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
client_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("clients.id", ondelete="SET NULL"), nullable=True)
```

---

## Section 3 — Bootstrap & Environment Lifecycle

### File split

| File | Purpose |
|---|---|
| `.env` | Non-sensitive runtime config — committed to git (template only, values gitignored) |
| `.secrets/.env` | Sensitive credentials — never committed |

### `.env` template (generated by bootstrap, safe to commit structure)

```env
# ── Environment ───────────────────────────────────────────────────────────
APP_ENV=development        # development | production | test

# ── App ───────────────────────────────────────────────────────────────────
APP_TITLE=My App
APP_VERSION=1.0.0
FRONTEND=html              # html | flet

# ── Network ───────────────────────────────────────────────────────────────
HOST=127.0.0.1
PORT=8080
CORS_ORIGINS=["http://localhost:3000"]

# ── Rate Limiting ─────────────────────────────────────────────────────────
RATE_LIMIT_PER_MINUTE=60
RATE_LIMIT_LOGIN_PER_MINUTE=10

# ── Dev Superuser (development only — silently ignored in production) ─────
DEV_SUPERUSER_EMAIL=dev@localhost
DEV_SUPERUSER_PASSWORD=devpassword123
```

### `.secrets/.env` template (generated with random values, never committed)

```env
# ── JWT ───────────────────────────────────────────────────────────────────
# REPLACE — auto-generated dev secret
# Regenerate: python -c "import secrets; print(secrets.token_hex(32))"
JWT_SECRET_KEY=<auto-generated 64-char hex>

JWT_ALGORITHM=HS256
JWT_EXPIRE_MINUTES=30
JWT_REFRESH_ENABLED=false
JWT_REFRESH_EXPIRE_MINUTES=10080

# ── Database ──────────────────────────────────────────────────────────────
# REPLACE — set your PostgreSQL connection string
DATABASE_POSTGRES=postgresql://user:CHANGE_ME@localhost:5432/myapp

# ── Master Admin Account ──────────────────────────────────────────────────
# Leave BOTH empty to disable (safe default)
# Set both to create/update master admin on next startup
# Password is cleared from this file after first boot (replaced with hash comment)
ADMIN_EMAIL=
ADMIN_PASSWORD=
```

### Bootstrap startup sequence (`lib/security/bootstrap.py`)

```python
def run(config: FrameworkConfig, db_session) -> None:
    check_secrets_file(config)       # create .secrets/.env if missing
    warn_placeholders(config)        # warn on CHANGE_ME values
    confirm_production(config)       # y/N gate if APP_ENV=production
    seed_admin(config, db_session)   # upsert master admin if credentials set
    seed_dev_superuser(config, db_session)  # dev mode only
```

### Bootstrap rules

**`check_secrets_file()`**
- If `.secrets/.env` missing → generate it with random `JWT_SECRET_KEY`, placeholder DB URL, empty admin fields → log instructions → **exit(1)** so dev configures before running.

**`confirm_production()`**
- Only runs if `APP_ENV=production`
- Prints banner with app title, host, admin email
- Prompts `"Continue? (y/N) "` — reads from stdin
- Any input other than `y` or `Y` → `exit(0)`

**`seed_admin()`**
- Both `ADMIN_EMAIL` + `ADMIN_PASSWORD` set → upsert `User(is_superuser=True, client_id=None)`
- After upsert, if `ADMIN_PASSWORD` was non-empty this boot → overwrite it in `.secrets/.env` with `# password set on <date>` comment so plaintext never persists after first read
- If already replaced (field starts with `#`) → skip the file rewrite
- Only one set → raise `RuntimeError` — refuse to start

**`seed_dev_superuser()`**
- Only runs if `APP_ENV=development`
- Both `DEV_SUPERUSER_EMAIL` + `DEV_SUPERUSER_PASSWORD` set → idempotent upsert
- If `APP_ENV=production` and dev superuser set → `logger.warning("DEV_SUPERUSER ignored in production")` → skip

---

## Section 4 — App Factory

### FrameworkConfig (`lib/factory/config.py`)

```python
class FrameworkConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[".env", ".secrets/.env"],
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # Runtime
    app_env: Literal["development", "production", "test"] = "development"
    app_title: str = "My App"
    app_version: str = "1.0.0"
    frontend: Literal["html", "flet"] = "html"

    # Network
    host: str = "127.0.0.1"
    port: int = 8080
    cors_origins: list[str] = ["http://localhost:3000"]

    # Auth
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 30
    jwt_refresh_enabled: bool = False       # reserved — refresh endpoint is a future spec
    jwt_refresh_expire_minutes: int = 10080  # only used when jwt_refresh_enabled=True

    # Database
    database_postgres: str

    # Admin
    admin_email: str = ""
    admin_password: str = ""

    # Dev superuser
    dev_superuser_email: str = ""
    dev_superuser_password: str = ""

    # Rate limiting
    rate_limit_per_minute: int = 60
    rate_limit_login_per_minute: int = 10
```

### create_app() sequence (`lib/factory/app_factory.py`)

```
1. bootstrap.run(config, session)     # secrets check, prod gate, admin seeding
2. app = FastAPI(
       title=config.app_title,
       version=config.app_version,
       docs_url="/docs" if frontend=="html" else None,
       redoc_url="/redoc" if frontend=="html" else None,
   )
3. app.add_middleware(SecurityHeadersMiddleware)   # always
4. if frontend == "html":
       app.add_middleware(CORSMiddleware, allow_origins=config.cors_origins, ...)
5. mount_routes(app)                  # auto-discovers lib/api/routes/
6. return app
```

### create_flet_app() (`lib/factory/flet_factory.py`)

```python
def create_flet_app(config: FrameworkConfig, page_fn: Callable) -> None:
    app = create_app(config)
    server = BackendServer(app, host=config.host, port=config.port)
    server.start()
    ft.app(target=page_fn)
    server.stop()
```

---

## Section 5 — Auth Flow

### HTML mode

- JWT returned by `POST /v1/auth/login` as `{"access_token": "...", "token_type": "bearer"}`
- Client stores in `localStorage`; sends as `Authorization: Bearer <token>` on every request
- `get_current_user` reads from `OAuth2PasswordBearer` scheme (exists, unchanged)
- Swagger UI at `/docs` with OAuth2 login button

### Flet mode

- LoginView calls `POST /v1/auth/login` via `ApiClient` (httpx wrapper)
- Token stored in `page.client_storage.set("access_token", token)`
- All API calls inject token via `ApiClient._headers()`:

```python
class ApiClient:
    def __init__(self, page: ft.Page, base_url: str = "http://127.0.0.1:8080"):
        self._page = page
        self._base = base_url

    def _headers(self) -> dict:
        token = self._page.client_storage.get("access_token")
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def get(self, path: str, **kwargs) -> dict:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()
```

`ApiClient` lives in `lib/ui/api_client.py` and is injected via `props["api"]` in Flet views.

### Session revocation flow

```
Login  → create Session(jti=uuid4(), expires_at=now+expire_minutes)
Request → get_current_user decodes JWT → checks SessionRepository.is_revoked(jti)
           revoked=True → HTTP 401
           revoked=False → allow, pass user dict downstream
Logout → SessionRepository.revoke(jti) → token dead on next request
```

### PermissionResolver (`lib/auth/permissions.py`)

```python
def requires(permission: str) -> Depends:
    async def check(
        current_user: dict = Depends(get_current_user),
        repo: PermissionRepository = Depends(get_permission_repo),
    ):
        if current_user.get("is_superuser"):
            return current_user
        effective = repo.get_effective_permissions(current_user["id"])
        if permission not in effective:
            raise HTTPException(403, f"Requires permission: {permission}")
        return current_user
    return Depends(check)
```

Resolution order:
1. `is_superuser=True` → allow immediately, no DB hit
2. Collect all permissions from user's roles via `role_permissions`
3. Apply `UserPermission` overrides: `granted=True` adds, `granted=False` removes
4. Cache effective set in Redis (TTL=60s) keyed by `user_id`

Usage:
```python
@router.get("/reports", dependencies=[requires("read:reports")])
def get_reports(): ...
```

---

## Scope boundary

This spec covers the framework layer only. Consumer-specific ERP domain models (inventory, invoices, contracts) are out of scope — they build on top of these security primitives in their own `lib/` namespace.
