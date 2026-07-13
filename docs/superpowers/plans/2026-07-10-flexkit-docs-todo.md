# Documentation To-Do — FlexKit Package Migration (v3.0)

Companion to `docs/superpowers/specs/2026-07-10-flexkit-package-migration-design.md`.
Audience: the documentation agent. Each item is independent unless marked otherwise.

**Timing:** items marked ⏳ depend on the code migration landing (imports, paths, and APIs they
document don't exist yet). Items marked ✅-anytime can be done now.

**Global rule for all items:** the framework import root changes `lib.` → `flexkit.`, the source
tree changes `lib/` → `src/flexkit/`, and the PEP 420 namespace-merge distribution model is dead.
Any sentence that teaches the old model is wrong, not just stale.

---

## 1. ⏳ Sweep every `lib.` / `lib/` reference across docs/

Mechanical pass over all of `docs/` (core, guides, reference, troubleshooting, examples,
api-docs): rewrite import examples to `flexkit.*` and path references to `src/flexkit/`.
Highest-traffic files first:

- `docs/core/ARCHITECTURE.md`, `docs/core/CONVENTIONS.md`, `docs/core/CONTRACTS_GUIDE.md`
- `docs/guides/API_DEVELOPMENT.md`, `docs/guides/VIEW_DEVELOPMENT.md`, `docs/guides/QUICKSTART.md`,
  `docs/guides/GETTING_STARTED.md`, `docs/guides/ADDING_STUFF.md`, `docs/guides/EXTENDING_BACKEND.md`
- `docs/examples/API_PATTERN_TEMPLATE.md`, `docs/examples/PONG_EXAMPLE.md`
- `docs/reference/*` and `docs/troubleshooting/*`

Do NOT touch `docs/superpowers/` (historical specs/plans stay as written).

## 2. ⏳ Rewrite CLAUDE.md

- Architecture diagram: `lib/` → `src/flexkit/`; note `main.py` + `games/` are the demo app.
- **Delete the entire "Forking This Template — Known Gotchas" section** — namespace packages,
  `lib/repositories/__init__.py` shadowing, and `PYTHONPATH` dual-root are all obsolete. Replace
  with a short "Consuming FlexKit" section: `pip install`, own app package, discovery API
  (`mount_routes(app, packages=[...])`, `FletRouter(..., packages=[...])`).
- Update "auto-discovered by filename" convention bullet to mention the package-list parameter.
- Keep the vault-key, props-dict, and main.py-wires-concretes conventions — unchanged.

## 3. ⏳ Rewrite `docs/guides/DOCKER_INTEGRATION.md`

The whole document teaches the namespace-merge + `PYTHONPATH="$PWD:$PWD/flex-templates"` pattern.
Replace with: multi-stage Dockerfile that `pip install`s flexkit (editable path or wheel), consumer
app package, discovery registration. Coordinate with `Dockerfile`/`docker-compose.yml` as updated
by the migration.

- **Code fix required, found in final branch review 2026-07-12** — this is no longer just stale
  docs: the root `Dockerfile` is BROKEN as code. `COPY pyproject.toml .` followed by
  `RUN pip install --no-cache-dir .` fails because `dynamic = ["version"]` in `pyproject.toml`
  reads `attr: flexkit.__version__` from `src/flexkit/__init__.py`, and `src/` hasn't been copied
  into the build context yet at that step. Separately, `ENV PYTHONPATH=/app` no longer does
  anything useful: `flexkit` now lives under `/app/src`, not `/app`, so the namespace-merge trick
  it supported is gone — and once flexkit is `pip install`ed properly, no `PYTHONPATH` is needed
  at all. Both the source-copy ordering and the stale `PYTHONPATH` line need an actual Dockerfile
  fix, not just a docs rewrite; track that fix alongside (or ahead of) this doc item.

## 4. ⏳ New `docs/reference/PUBLIC_API.md`

The declared stable surface — copy the export table from the spec's "Public API" section, add the
semver + `DeprecationWarning` policy, and one usage example per export group (contracts, services,
database, config). State explicitly: anything not listed may change in minor versions.

## 5. ⏳ README.md overhaul

- Quick Start: `pip install -e .` still works but reframe — the repo root demo consumes the
  installed package; consumers install flexkit into their own project.
- Remove the hardcoded "631 tests, ~80% coverage" line; add the CI badge once `test.yml` exists.
- Architecture diagram: new tree (`src/flexkit/`, demo at root).
- Add an "Extras" table (`redis`, `files`, `scheduler`, `all`) with one-line install examples.

## 6. ⏳ CHANGELOG.md — 3.0.0 entry

Breaking section: package rename, namespace model removed, discovery API signature, extras split
(pandas/redis/apscheduler no longer installed by default). Include the 4-step migration recipe
from the spec verbatim. Added section: `py.typed`, `__version__`, CI, release workflow.

## 7. ⏳ `pyrightconfig.json.template`

The template exists to resolve `lib.*` across two roots. With a real installed package, Pylance
resolves `flexkit` automatically — either delete the template (and its CHANGELOG 2.1.0 mention
in docs) or reduce it to a plain venv-pointing config. Decide based on what the migrated demo
actually needs; document the decision in the CHANGELOG entry.

## 8. ✅-anytime Amend Phase D spec forward-reference

`docs/superpowers/specs/2026-06-15-phase-d-extension-layer-design.md` says plugins "just ship
their own `lib/` subtree — it merges automatically." Don't edit the historical spec; instead add
a dated addendum note at its top: extension distribution is entry-points only post-v3.0 (the
mechanism Phase D already specifies); the lib/-subtree sentence is superseded.

## 9. ✅-anytime `docs/guides/ONBOARDING_DEPLOYMENT.md` + `docs/guides/SETUP_WIZARD.md` audit

Check for `PYTHONPATH`, `lib/` paths, or fork-the-repo onboarding steps; flag (don't rewrite yet)
any sections that assume the template model, so the ⏳ sweep in item 1 doesn't miss prose that
teaches the old workflow without containing a literal `lib.` string.

## 10. ⏳ Docs map + reading paths

CLAUDE.md's "Documentation Map" and README's doc links must include `PUBLIC_API.md` (item 4) and
drop anything deleted (item 7). Verify every relative link in CLAUDE.md/README resolves after the
tree moves.

---

## Definition of done

- `grep -rE "\blib\." docs/ --include="*.md"` returns matches only under `docs/superpowers/`.
- A newcomer following QUICKSTART + GETTING_STARTED alone can install flexkit, add one route and
  one view in their own package, and see both discovered — without ever creating a `lib/` folder.
- CLAUDE.md contains zero references to namespace packages, `PYTHONPATH` merging, or `__init__.py`
  shadowing.
