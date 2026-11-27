# AGENTS.md — flexkit for coding agents

Python framework: Flet UI + FastAPI + SQLAlchemy, one process, shared DI container.
Read `CLAUDE.md` first, then `docs/core/PUBLIC_API.md` (the supported import surface).

## Rules

- Layering: views -> (props) services -> repositories -> models. Views never import services;
  services arrive via the `props` dict. Repositories return dicts/Pydantic, never raw ORM objects.
- DI only in `main.py`: it is the single file that names concrete classes. Everything else
  depends on interfaces (`IService`, `IRepository`, `SimpleService`).
- Layers talk through three contracts only: `ActionRequest`, `ActionResult`, `Event`
  (`src/flexkit/contracts/base.py`).
- Endpoint types (see `CLAUDE.md`, "Endpoint Types"): Immediate (simple CRUD, low risk) or
  Staged (`stage` returns a per-caller `token`; `confirm`/`cancel` with that token, TTL 300s).
- Route and view files are auto-discovered by filename; renaming one changes its URL.

## Add an entity

```
flex new entity Widget --out .
```

Scaffolds model, repository, service, route and test (imports rooted at `--out`). The route
builds its own service from `ConnectionRegistry`, so there is nothing to wire in DI: register
your routes package with `mount_routes(app, config, packages=["flexkit.api.routes", "api.routes"])`
and import the model before tables are created. Writes carry an explicit admin dependency, so
the gate holds even if the router is included directly. Details: `docs/guides/ADDING_STUFF.md`, `docs/examples/API_PATTERN_TEMPLATE.md`.

## Using services from an agent

- Discovery: `GET /{prefix}/_manifest` lists a service's actions with input schemas.
- In-process: `flexkit.agents.tools` (`src/flexkit/agents/tools.py`) turns `SimpleService`
  actions into Anthropic-format tool specs (`to_tool_specs`) and dispatches them (`call_tool`).
  It is trusted and in-process: no JWT, no caller identity. Pass only services you trust the
  agent with; anything needing per-user authorization goes through the HTTP API instead.
  `input_schema` is advisory (what the model is told); handlers receive the raw args dict and
  must validate it themselves. Tool names must match `^[a-zA-Z0-9_-]{1,64}$`.

## Security — non-negotiable

- The running app never auto-unlocks the vault; it starts locked and only the security view
  unlocks it. Do not write code that unlocks it or reads secrets from views. `open_vault()`
  (auto-unlocks from `.secrets/.env`) exists only for standalone scripts and must never be called
  from views, services or agent tools.
- Never read, print, copy or commit the `.secrets` directory (vault file and key live there).
- `JWT_SECRET_KEY` is required: at least 32 bytes, no placeholders. `ALLOW_DEV_SECRET=true`
  is for local dev only and is forbidden when `APP_ENV=production`.
- Threat model: `docs/guides/SECURITY.md`.

## Verify

```
python -m pytest tests -q
python -m ruff check .
```
