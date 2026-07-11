# FlexKit Package Migration Design (v3.0)

**Goal:** Turn flex-templates from a fork-me template into a pip-installable SDK. The framework
becomes the `flexkit` package (src-layout, regular package, curated public API); the repo becomes
its own first consumer; CI and a tag-driven release workflow gate every change.

## What we're building

One breaking release (3.0.0) with two halves:

1. **Package migration** — `lib/` (PEP 420 namespace package) moves to `src/flexkit/` (regular
   package with `__init__.py`). All imports rewrite `lib.*` → `flexkit.*`. Packaging metadata is
   fixed (readme path, `py.typed`, single-sourced `__version__`, dependency extras). Route/view
   auto-discovery becomes parameterized by package list so consumers no longer rely on the
   namespace-merge trick.
2. **CI + release pipeline** — GitHub Actions running ruff + pytest on a Python 3.10–3.13 matrix
   (Ubuntu + Windows), and a release workflow that builds sdist/wheel on `v*` tags and attaches
   them to a GitHub Release. PyPI publishing is a later spec; release artifacts prove the package
   builds.

## Why breaking

The template distributes itself by merging the consumer's `lib/` tree with the framework's `lib/`
tree on `sys.path`. That trick is what makes pip distribution impossible: the installed package
would claim the generic top-level name `lib`, and the merge semantics are the source of the
CLAUDE.md "forking gotchas" section (shadowed `__init__.py`, silently invisible repositories).
Killing the merge is the point, and it cannot be done compatibly.

## Architecture

### Repo layout after migration

```
flex-templates/
├── src/flexkit/          <- the SDK: all 21 subpackages formerly under lib/
│   ├── __init__.py       <- __version__ + curated public re-exports
│   ├── py.typed
│   ├── adapters/ api/ auth/ config/ contracts/ core/ database/
│   ├── email/ factory/ middleware/ models/ repositories/
│   ├── security/ services/ tasks/ ui/ views/ assets/
├── main.py               <- demo app: imports flexkit like any downstream project
├── games/                <- demo content, stays at root
├── tests/                <- imports rewritten to flexkit.*
├── docs/
└── pyproject.toml
```

The demo app at the repo root is deliberate dogfooding: `main.py` consumes `flexkit` through the
same import path and discovery API a downstream project would, so consumer-facing breakage
surfaces in daily use, not in a bug report.

### What moves, what doesn't

Everything under `lib/` moves wholesale — no curation pass during the move. The reference domain
(User/Role/Product models, repositories, services, routes, admin views) ships inside `flexkit` as
the batteries-included domain, the way Django ships `django.contrib.auth`. Extracting it is a
separate future project.

`flexkit` is a **regular package**. Consumers never create a `flexkit/` directory of their own;
their code lives in their own package (`myapp/`) and plugs in via the discovery API below.

## Components

- `src/flexkit/__init__.py` — `__version__ = "3.0.0"` plus curated re-exports (see Public API)
- `src/flexkit/py.typed` — empty marker file
- `src/flexkit/**` — moved from `lib/**`, imports rewritten
- Modify `pyproject.toml` — src-layout package discovery, `dynamic = ["version"]` reading
  `flexkit.__version__`, `readme = "README.md"`, extras split, ruff config, entry points
  repointed (`flex-encrypt = "flexkit.config.cli:flex_encrypt"`, same for `flex-decrypt`)
- Modify `src/flexkit/api/router_registry.py` (`mount_routes`) and `src/flexkit/ui/router.py`
  (`FletRouter`) — accept a package list, defaulting to flexkit's own
- Modify `alembic.ini` + `src/flexkit/database/migrations/env.py` — script location and model
  import paths updated for the new package
- Modify `main.py`, `run.py`, `tests/**` — imports rewritten
- `.github/workflows/test.yml` — ruff + pytest matrix
- `.github/workflows/release.yml` — tag-driven build + GitHub Release
- Modify `.gitignore` — add `*.db`, `graphify-out/`, `*.egg-info/`, `__pycache__/`; untrack
  `dev.db` and `graphify-out/`
- `docs/reference/PUBLIC_API.md` — the declared stable surface (documentation agent; see the
  companion to-do list)

## Public API

`flexkit/__init__.py` re-exports exactly this surface, declared stable under semver:

| Export | Source |
|---|---|
| `ActionRequest`, `ActionResult`, `Event` | `flexkit.contracts.base` |
| `IService`, `SimpleService`, `StagingService` | `flexkit.core.interfaces` |
| `EventBus` | `flexkit.core.events` |
| `SessionFactory`, `ConnectionRegistry` | `flexkit.database.session` |
| `UnitOfWork` | `flexkit.database.uow` |
| `AbstractRepository` | `flexkit.repositories.base` |
| `AppConfig` | `flexkit.config.settings` |
| `__version__` | `flexkit` |

Everything not in this table may change in minor versions. Deprecation policy: anything removed
from the stable surface emits a `DeprecationWarning` for at least one minor version first.

## Discovery API (the one real behavior change)

Today `mount_routes()` scans the merged `lib/api/routes/` and `FletRouter` scans `lib/views/`.
With no merge, both take an explicit package list:

```python
mount_routes(app, packages=["flexkit.api.routes", "myapp.routes"])
FletRouter(page, props, packages=["flexkit.views", "myapp.views"])
```

- Default is flexkit's own package — zero-config behavior for the demo app is unchanged.
- The filename-is-the-URL convention is unchanged *within* each package.
- Later packages win on route collision, so a consumer can override a flexkit view by shipping a
  module with the same name. Collisions are logged at startup.

## Dependency extras

Core stays: `fastapi`, `uvicorn`, `sqlalchemy`, `alembic`, `pydantic`, `pydantic-settings`,
`cryptography`, `bcrypt`, `python-jose`, `python-multipart`, `httpx` — **and `flet`**. The Flet
layer lives inside flexkit; making it optional is a real decoupling project, deferred.

| Extra | Pulls in | Gated modules |
|---|---|---|
| `redis` | `redis` | `flexkit.adapters.redis_adapter`, rate limiter's Redis path |
| `files` | `pandas` | `flexkit.adapters.file_adapter` |
| `scheduler` | `apscheduler` | `flexkit.tasks` |
| `all` | all of the above | — |

Gated modules use lazy imports: the third-party import happens inside the class/function, and a
missing dependency raises `ImportError("FileAdapter requires pandas — install
flex-templates[files]")`. Lazy imports are mandatory because auto-discovery and the smoke tests
import every module; a top-level import would make the extras fake.

## CI + release

**test.yml** — on push/PR to main:
- ruff check (config added to `pyproject.toml`; start minimal — `E`, `F`, `I` — and tighten later)
- pytest on {3.10, 3.11, 3.12, 3.13} × {ubuntu-latest, windows-latest}

**release.yml** — on `v*` tag: `python -m build`, then attach sdist + wheel to a GitHub Release.
A version-match check fails the build if the tag differs from `flexkit.__version__`.

## Migration recipe (CHANGELOG 3.0.0 entry)

For existing forks/consumers:
1. Remove the `PYTHONPATH` dual-root / submodule-merge setup and any consumer `lib/` shadow tree.
2. `pip install -e path/to/flex-templates` (or a released wheel).
3. Rewrite imports: `lib.` → `flexkit.` (mechanical find-and-replace).
4. Move your own routes/views into your app package and pass it to `mount_routes` / `FletRouter`.

No compatibility shim: the framework has one known consumer (its author). YAGNI.

## Design decisions

- **src-layout** so the package cannot be imported from the repo root by accident — the demo app
  exercises the installed (editable) package, the same path consumers use.
- **Regular package, not namespace** — kills the shadowing gotchas; extension for third parties is
  Phase D's entry-points mechanism, which survives unchanged. Only Phase D's "plugins ship their
  own `lib/` subtree" sentence is obsolete; plugins register via entry points instead.
- **Wholesale move, curation later** — one mechanical, verifiable change per release. Mixing the
  rename with reference-domain extraction would make failures ambiguous.
- **Flet stays core** — every current consumer uses the UI layer; an `[ui]` extra would gate the
  framework's main feature behind an install flag for no one's benefit today.
- **Single-sourced version** — `pyproject.toml` declares `dynamic = ["version"]` and reads
  `flexkit.__version__`; the release workflow enforces tag/version agreement.

## Testing

- The existing test suite (~631 tests) passing under `flexkit.*` imports is the primary gate.
- New: discovery tests — custom package list mounts consumer routes/views; collision logs; default
  behavior unchanged.
- New: lazy-import tests — with the extra absent (simulated via `sys.modules` masking), the gated
  module raises the helpful `ImportError`; with it present, behavior is unchanged.
- New: packaging smoke — CI job runs `python -m build` and `pip install dist/*.whl` into a clean
  venv, then `python -c "import flexkit; print(flexkit.__version__)"`.
- CI matrix green is the first real evidence of the claimed 3.10–3.13 support.

## Out of scope

`flex new` scaffolder (own spec). PyPI publishing (own spec). Splitting Flet into an extra.
Extracting the reference domain from flexkit. Phase D plugin redesign. Docs content rewrite —
tracked in the companion to-do list for the documentation agent
(`docs/superpowers/plans/2026-07-10-flexkit-docs-todo.md`).
