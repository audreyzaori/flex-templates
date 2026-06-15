# Phase D: Extension Layer Design

**Goal:** Make the framework composable: pip-installable extensions, CLI management commands, and API version coexistence.

## What we're building

Three architectural additions: (1) plugin discovery via entry points so third-party packages can register routes/models/views, (2) `flex-manage` CLI for admin operations, (3) versioned router support so `/v1/` and `/v2/` routes can coexist.

## Architecture

**Plugin system:** `FlexExtension` ABC defines what a plugin can contribute: `register_routes(app)`, `register_models()`, `register_commands(cli)`. `load_extensions(app, config)` discovers extensions via `importlib.metadata.entry_points(group="flex.plugins")` and calls each one's hooks before `mount_routes` in `main.py`. The `lib/` namespace package convention (no `__init__.py`) means plugins just ship their own `lib/` subtree — it merges automatically.

**CLI:** `lib/cli/commands.py` provides a `flex-manage` entry point using Python's `argparse`. Commands connect to the database and vault directly via `ConnectionRegistry` and `VaultService`. No FastAPI server required — the CLI starts a minimal context. Commands: `create_user`, `list_users`, `create_role`, `vault_set`, `vault_get`.

**API versioning:** `lib/api/router_registry.py` currently mounts all routes under a prefix from the `RouterConfig`. The versioning extension adds version-aware mounting: route modules can declare `_API_VERSION = 2` to land under `/v2/` instead of `/v1/`. Modules with no `_API_VERSION` stay on `/v1/` — zero behavior change for existing routes.

## Components

- `lib/core/extension.py` — `FlexExtension` ABC with three hook methods
- `lib/core/extension_registry.py` — `load_extensions(app, config)` using `importlib.metadata`
- Modify `main.py` — call `load_extensions(app, config)` before `mount_routes()`
- Modify `pyproject.toml` — document `[project.entry-points."flex.plugins"]` section in comments; no actual plugins shipped in core
- `lib/cli/__init__.py` — empty
- `lib/cli/commands.py` — `main()` entry point; argparse subcommands
- Modify `pyproject.toml` — add `flex-manage = "lib.cli.commands:main"` to `[project.scripts]`
- Modify `lib/api/router_registry.py` — read `_API_VERSION` attribute from route modules; mount under versioned prefix
- `tests/test_extension_registry.py` — unit tests with a stub `FlexExtension`
- `tests/test_cli.py` — CLI command tests via `subprocess.run`

## FlexExtension interface

```python
class FlexExtension(ABC):
    @abstractmethod
    def register_routes(self, app: FastAPI) -> None: ...

    def register_models(self) -> None:
        pass  # optional — import ORM models to register with Alembic metadata

    def register_commands(self, cli: argparse.ArgumentParser) -> None:
        pass  # optional — add CLI subcommands
```

## CLI commands

| Command | What it does |
|---|---|
| `flex-manage create_user --email E --password P [--role R]` | Creates user, optionally assigns role |
| `flex-manage list_users` | Prints all users as JSON |
| `flex-manage create_role --name N [--description D]` | Creates role |
| `flex-manage vault_set --key K --value V` | Writes encrypted value to vault |
| `flex-manage vault_get --key K` | Reads and decrypts value from vault |

## Design decisions

- Extension discovery is at startup, not at import time — no import-side-effects, no global registries.
- CLI commands bypass FastAPI entirely — they use `SessionFactory` + `ConnectionRegistry` directly. This means the app server does not need to be running for admin operations.
- API versioning is opt-in — modules without `_API_VERSION` mount on `/v1/` exactly as today.
- `flex-manage vault_*` commands require the vault master key as a CLI argument (`--master-key`) or env var `VAULT_MASTER_KEY`. They never read it from `.secrets/.env` — that would be circular.
- `load_extensions` catches `ImportError` per extension and logs a warning rather than crashing the whole app.

## Out of scope

Extension hot-reload, extension dependency ordering, extension-provided Flet views, SDK client generation.
