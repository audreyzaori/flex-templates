# FlexTemplates 2.0

[![Tests](https://github.com/audreyzaori/flex-templates/actions/workflows/test.yml/badge.svg)](https://github.com/audreyzaori/flex-templates/actions/workflows/test.yml)

A LEGO-style Python framework combining **Flet** (UI), **FastAPI** (REST + WebSocket), and **SQLAlchemy** (ORM) in a single process. Every layer communicates through three Pydantic contracts — `ActionRequest`, `ActionResult`, `Event` — so any component is swappable without touching the rest.

The framework itself is the `flexkit` package (`src/flexkit/`); this repo also ships a runnable demo app (`main.py`, `run.py`) that consumes it, so you can boot something working before you build your own.

**Use it as a starting point** for desktop apps, browser-served apps, real-time multiplayer games, dashboards, or any project that needs auth, a database, and a UI out of the box.

---

## Quick Start

```bash
pip install -e .              # base install (SQLite + console email — no extras)
python run.py                 # desktop window + API on localhost:8080
pytest tests/ -q               # run the test suite
```

First launch routes to `/setup` and runs the setup wizard; every launch after that goes to `/`.
Run `python scripts/seed_dev.py` once to get a sample admin user (`admin` / `admin123`) and six
sample products to explore. Always run `run.py`, not `main.py` directly — `main.py` has no
setup-check logic.

### Extras

The base install only needs SQLite and the console email sender. Enable optional backends as needed:

| Extra | Adds | Install |
|---|---|---|
| `redis` | `RedisAdapter` cache backend | `pip install -e ".[redis]"` |
| `files` | `FileAdapter` (pandas-backed CSV/Excel import-export) | `pip install -e ".[files]"` |
| `scheduler` | `TaskScheduler` (APScheduler-backed background jobs) | `pip install -e ".[scheduler]"` |
| `mcp` | `serve_mcp` agent tool server (pinned `mcp>=1.0,<2`; 2.x changed the server API) | `pip install -e ".[mcp]"` |
| `all` | all of the above | `pip install -e ".[all]"` |
| `dev` | pytest, ruff, fakeredis, build — everything needed to run this repo's own test suite | `pip install -e ".[dev,all]"` |

Importing a module that needs an extra you didn't install raises an `ImportError` naming the
missing extra — nothing crashes silently at package-import time.

---

## What's Included

| Feature | Location |
|---|---|
| Flet UI (desktop or web browser) | `src/flexkit/views/`, `src/flexkit/ui/` |
| FastAPI REST backend (auto-discovered routes) | `src/flexkit/api/routes/` |
| WebSocket rooms with JWT auth | `src/flexkit/api/routes/ws.py`, `src/flexkit/api/websocket/` |
| SQLAlchemy ORM + Alembic migrations | `src/flexkit/database/`, `src/flexkit/models/` |
| User & role management | `src/flexkit/services/user_service.py` |
| JWT auth (login, protected routes, WS handshake) | `src/flexkit/auth/` |
| Encrypted secrets vault (two-key design) | `src/flexkit/security/` |
| Email (console or SMTP, swappable) | `src/flexkit/services/email_service.py` |
| Unit of Work (preview → confirm flows) | `src/flexkit/database/uow.py` |
| EventBus (pub/sub, in-process) | `src/flexkit/core/events.py` |
| HTTP backend adapter (Flet → FastAPI) | `src/flexkit/adapters/http_backend_adapter.py` |
| AppConfig (env vars + `.secrets/.env`) | `src/flexkit/config/settings.py` |

---

## Demo: Pong (the LEGO proof)

`games/` is a tiny Flet app that shows the plug idea: a pure `PongEngine` steps the game, an adapter
supplies input, and the view renders state. Swap `KeyboardAdapter()` for `MockNeuralAdapter()` in
`games/view.py` and the AI plays; the engine and view never change.

```bash
PYTHONPATH=. python games/view.py     # use `set PYTHONPATH=.` on Windows cmd
```

![Pong running](docs/images/pong-1.png)
![Pong a moment later](docs/images/pong-2.png)

---

## Architecture

```
main.py                    ← only file that names concrete classes; wires everything
  │
  ├── src/flexkit/views/   ← Flet pages; receive services via props dict
  ├── src/flexkit/api/     ← FastAPI routes (REST) + WebSocket endpoint
  │
  ├── src/flexkit/services/     ← business logic (SimpleService / StagingService)
  ├── src/flexkit/repositories/ ← CRUD on ORM models
  ├── src/flexkit/models/       ← SQLAlchemy tables
  ├── src/flexkit/database/     ← SessionFactory, ConnectionRegistry, UnitOfWork
  │
  ├── src/flexkit/auth/     ← JWT encode/decode, login route
  ├── src/flexkit/security/ ← Vault (Fernet-encrypted secrets)
  ├── src/flexkit/config/   ← AppConfig (pydantic-settings)
  └── src/flexkit/core/     ← IService, SimpleService, StagingService, EventBus
```

**One rule:** `main.py` is the only file allowed to name concrete implementations. Everything else depends on interfaces. There is no DI container class — `main.py` constructs services directly and hands them to the router via a `props` dict (Flet views) or FastAPI `Depends` (API routes).

---

## Three Contracts (The LEGO Plugs)

```python
# src/flexkit/contracts/base.py

ActionRequest(action="create_user", data={"username": "alice", "email": "..."})
ActionResult(success=True, data={"id": "abc", "username": "alice"})
Event(type="user.created", payload={"id": "abc"})
```

Services receive `ActionRequest`, return `ActionResult`. Events flow through `EventBus`. Nothing else crosses layers.

---

## API Endpoint Types

Every route is one of two patterns — pick before writing:

| Type | When | Example |
|---|---|---|
| **Immediate** | Simple CRUD, low risk | `GET /users`, `DELETE /users/{id}` |
| **Staged** | Multi-step, has side effects | `POST /users/with-roles/stage` → `{"token"}` → `/confirm` with that token |

Approval-required (second-person approval) is not provided until a real design exists.

See `docs/reference/DECISION_TREES.md` for the full decision logic.

---

## WebSocket Rooms

Auth: JWT via `Sec-WebSocket-Protocol`, or as a first `{"type":"auth","payload":{"token":...}}` message. Revoked sessions are closed within 30s; override room access with `set_room_policy(fn)`. See `docs/guides/SECURITY.md`.

Any route module that defines `ws_router` gets auto-mounted at `/ws`:

```python
# src/flexkit/api/routes/my_game.py
ws_router = APIRouter()

@ws_router.websocket("/{room_id}")
async def game_endpoint(room_id: str, ws: WebSocket):
    # Browsers can't send Authorization on WS upgrade, so the client offers the JWT as
    # `Sec-WebSocket-Protocol: bearer, <jwt>` (?token=<jwt> still works but is deprecated).
    # flexkit/api/routes/ws.py shows the full validation (close 4001 on a bad token).
    _, token = [p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",")]
    claims = decode_token(token)
    await ws.accept(subprotocol="bearer")  # echo the subprotocol or browsers drop the socket
    await manager.connect(room_id, ws)
    ...
```

The `ConnectionManager` is domain-agnostic — it knows rooms, connections, and broadcast. Game logic lives in the route handler.

```python
# Any service or view can inspect room state via props["ws_manager"]
manager.room_size("lobby-1")   # → 3
manager.rooms()                # → ["lobby-1", "game-42"]
```

---

## Running as a Web App

Set `APP_VIEW=web` in `.secrets/.env` to serve the Flet UI to browsers instead of opening a desktop window:

```ini
# .secrets/.env
APP_VIEW=web
FLET_PORT=8550
```

Friends connect to `http://your-server:8550`. The FastAPI backend runs separately on `API_PORT` (default 8080).

---

## Key Files

| File | Read when |
|---|---|
| `main.py` | Understanding startup / changing DI wiring |
| `src/flexkit/contracts/base.py` | Writing any new service or route |
| `src/flexkit/core/interfaces.py` | Implementing a new service or repository |
| `src/flexkit/services/user_service.py` | Reference: immediate + staged operations |
| `src/flexkit/repositories/user_repository.py` | Reference: CRUD + relationship loading |
| `src/flexkit/api/routes/users.py` | Reference: immediate + staged endpoints |
| `src/flexkit/api/websocket/manager.py` | Reference: WebSocket room management |
| `tests/conftest.py` | Test fixtures — in-memory SQLite, HTTP adapters |

---

## Adding a New Feature

### REST endpoint (30 seconds)
Drop a file in `src/flexkit/api/routes/` — it's auto-discovered. No registration needed.

```python
# src/flexkit/api/routes/products.py
router = APIRouter(prefix="/products", tags=["products"])

@router.get("/{id}")
def get_product(id: uuid.UUID):
    ...
```

### Flet view (30 seconds)
Drop a file in `src/flexkit/views/` — navigating to `/products` routes there automatically.

```python
# src/flexkit/views/products.py
def view(page: ft.Page, props: dict):
    service = props["product_service"]  # injected by router
    ...
    return ft.Column([...])
```

### WebSocket endpoint
Drop a file in `src/flexkit/api/routes/` with a `ws_router`:

```python
# src/flexkit/api/routes/game_ws.py
ws_router = APIRouter()

@ws_router.websocket("/{room_id}")
async def game_ws(room_id: str, ws: WebSocket, token: str = Query(...)):
    ...
```

### New entity (model → repo → service → route)
See `docs/examples/API_PATTERN_TEMPLATE.md` for the full step-by-step.

### Discovering routes/views from your own package

Both `mount_routes()` and `FletRouter` accept a `packages` list, later entries winning on a
same-named module collision. The demo app in this repo only ever passes `flexkit`'s own packages
(`main.py`), but a consuming app can add its own:

```python
mount_routes(api_app, config, packages=["flexkit.api.routes", "myapp.api.routes"])
FletRouter(nav_service, views_packages=["flexkit.views", "myapp.views"])
```

---

## Configuration

Config is read from `.env` then `.secrets/.env` (later wins); keep secrets in `.secrets/.env`:

```ini
# .secrets/.env

# API
API_HOST=0.0.0.0
API_PORT=8080

# UI
APP_VIEW=desktop          # desktop | web | headless
FLET_PORT=8550            # used when APP_VIEW=web

# Database (name derives from key: DATABASE_POSTGRES → registered as "postgres")
DATABASE_POSTGRES=postgresql://user:pass@localhost/myapp

# Auth
JWT_SECRET_KEY=<python -c "import secrets; print(secrets.token_hex(32))">  # >= 32 bytes, required

# Email
EMAIL_SENDER=smtp         # console | smtp
SMTP_HOST=smtp.example.com
SMTP_PASSWORD=secret

# Vault
VAULT_MASTER_KEY=...
VAULT_CONFIRM_KEY=...
```

---

## Testing

```bash
pytest tests/ -q                              # full suite
pytest tests/test_websocket.py -v             # WebSocket tests
pytest tests/test_api_routes.py -v            # API route tests
pytest tests/test_http_adapters.py -v         # HTTP adapter tests
pytest --cov=flexkit --cov-report=term-missing  # with coverage
```

Tests use in-memory SQLite — no external database needed. WebSocket tests use FastAPI's `TestClient` — no server needed.

---

## Documentation

| Folder | Read when |
|---|---|
| `docs/core/` | Before writing any code — ARCHITECTURE → CONVENTIONS → CONTRACTS_GUIDE |
| `docs/guides/` | Building a specific feature — API_DEVELOPMENT, VIEW_DEVELOPMENT |
| `docs/reference/` | Looking up a pattern — DECISION_TREES, VAULT_USAGE, TESTING |
| `docs/troubleshooting/` | Something broke — TROUBLESHOOTING, ANTI_PATTERNS |
| `docs/examples/` | Complete worked examples — API_PATTERN_TEMPLATE, PONG_EXAMPLE |
| `docs/api-docs/` | Interactive HTML docs portal (open `index.html` in browser) |

---

## Design Principles

1. **LEGO architecture** — each component has one job and clean interfaces; swap parts without touching the rest
2. **`main.py` is the only wiring file** — all concrete class names live there; everything else depends on interfaces
3. **Contracts, not direct calls** — services speak `ActionRequest`/`ActionResult`; WebSocket messages use `{"type": "...", "payload": {...}}`
4. **Auto-discovery** — drop a file in `src/flexkit/api/routes/` or `src/flexkit/views/` and it appears; no registration
5. **Testability first** — in-memory SQLite, no mocking required; the whole suite runs without external dependencies
6. **Secrets stay in `.secrets/.env`** — never the project root; `AppConfig` reads from there automatically

---

## License

Part of the FlexTemplates project.
