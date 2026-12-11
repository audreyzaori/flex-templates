# Minor Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the small gaps left after the audit and Docker work: scaffold docs, the one remaining unverified Docker path (MCP + Redis rate limiter), multi-Python local verification, README screenshot crop, and the leftover plan file.

**Architecture:** No new subsystems. One docs task, one verification task (no code unless it finds a bug), one asset task, one housekeeping task. A decision (migrate-on-startup for Postgres) is flagged, not planned.

**Tech Stack:** Python 3.10-3.13 (local interpreters: `py -3.11`, `py -3.13`), Docker Compose, pytest, Pillow (asset task only, run via `uv run --with pillow`, not added as a dependency).

**Spec:** none; scope comes from the "what is left" list in this session (issues #3/#5 context). Open user decision: see Task 5.

## Global Constraints

- `lib/`-style rule from CLAUDE.md: no new top-level package; docs live in `docs/guides/`.
- New dependencies: none added to `pyproject.toml`.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Push to `main` only after the full suite passes (`.venv/Scripts/python.exe -m pytest tests -q` => 1016+ passed).

## Review Focus

- Scaffold of an entity whose name already ends in `s`/`y` (`Category`, `Status`): plural must be `categories`/`statuses`; Task 1 doc must show this, test already exists in `tests/`.
- Scaffolded service `update` silently ignores columns not in the allow-list: doc must say so, or users will think PATCH works for new columns.
- MCP stdio server inside the container needs the `mcp` extra; Task 2 must show whether `.[mcp]` belongs in the image or the doc says "not included".
- Redis rate limiter when Redis is down: must fall back, not 500 (Task 2 checks).

---

### Task 1: Scaffold guide

**Files:**
- Create: `docs/guides/SCAFFOLDING.md`
- Modify: `docs/guides/ADDING_STUFF.md` (one link line), `CLAUDE.md` Documentation Map is NOT touched (guides row already covers it)
- Test: run the real CLI in a temp dir

**Interfaces:**
- Consumes: `flex new entity <Name> --out <dir>` (`src/flexkit/cli/new.py:main`), templates in `src/flexkit/cli/templates/*.tmpl`, `_plural(snake) -> str` (`new.py:28`).
- Produces: a guide other docs can link to.

- [ ] **Step 1: Generate a sample.** Run in a scratch dir: `flex new entity Category --out <tmp>` and note the files it prints.
- [ ] **Step 2: Write `docs/guides/SCAFFOLDING.md`** with: the command, the five generated files (model, repository, service, route, test), the plural rule (`s|x|z|ch|sh` -> `es`; consonant+`y` -> `ies`; else `s`), the update allow-list (`{"name","is_active"}` in `service.py.tmpl`, extend with your columns), "render-before-write: nothing is written if any template fails", and the manual follow-ups it does not do (import model in Alembic env, write the migration).
- [ ] **Step 3: Verify the claims.** Re-run step 1, confirm every file and rule named in the guide appears; `grep -n "allow-list" <tmp>/lib/services/category_service.py` matches the doc sentence.
- [ ] **Step 4: Link and commit.** Add one link line to `docs/guides/ADDING_STUFF.md`; `.venv/Scripts/python.exe -m pytest tests -q -k "cli or doc"` passes; commit `docs: add scaffolding guide`.

### Task 2: Verify MCP and Redis rate limiter in the container

**Files:**
- Modify (only if a bug is found): `Dockerfile`, `docker-compose.yml`, `docs/guides/ONBOARDING_DEPLOYMENT.md`

**Interfaces:**
- Consumes: `flexkit.agents.serve_mcp` (stdio), `tests/test_mcp_stdio.py` (shows the handshake), RedisAdapter `hit_window` used by `RateLimiter` (`src/flexkit/api/`).
- Produces: a verified yes/no per path, recorded in the deployment guide.

- [ ] **Step 1: Bring the stack up** (`$env:JWT_SECRET_KEY` set; `docker compose up -d --build`), run `alembic upgrade head` as in the deployment guide.
- [ ] **Step 2: MCP.** `docker compose exec app pip install "mcp>=1.0,<2"` then run the `tests/test_mcp_stdio.py` handshake against `python -m` entrypoint inside the container. Expected: tools list returned. Decide: add `mcp` to the image extras (`.[scheduler,redis,mcp]`) or document "install `.[mcp]` to use". Prefer documenting (YAGNI) unless the user wants MCP served from the container.
- [ ] **Step 3: Rate limiter.** With `SERVICE_URL`/vault pointing at `redis://redis:6379`, send 70 `POST /v1/auth/login` with bad creds in one minute; expected: 429 appears. Then `docker compose stop redis` and send one more; expected: 401 (fallback), not 500.
- [ ] **Step 4: Record and commit.** Add a "Verified paths" line to `ONBOARDING_DEPLOYMENT.md`; fix anything found with a failing test first; `docker compose down`; commit.

### Task 3: Python version matrix locally

**Files:** none (verification only)

- [ ] **Step 1:** For `py -3.11` and `py -3.13`: `py -3.X -m venv %TEMP%\v3X`, `pip install -e ".[dev]"`, run `pytest tests -q`. Expected: 1016+ passed on each.
- [ ] **Step 2:** Any failure that CI missed becomes its own commit with a test; otherwise nothing to commit. Report results.

### Task 4: README screenshot crop

**Files:**
- Modify: `docs/images/pong-1.png`, `docs/images/pong-2.png`

- [ ] **Step 1:** Open both images (Read tool), find the game window bounds by eye.
- [ ] **Step 2:** Crop with `uv run --with pillow python -c "from PIL import Image; ..."` to the window box; overwrite the files; Read them again to confirm no editor pixels at the edges.
- [ ] **Step 3:** Commit `docs: crop Pong screenshots`.

### Task 5: Housekeeping and one decision

**Files:**
- Delete or commit: `docs/superpowers/plans/2026-12-10-audit-fixes.md` (untracked, finished plan; recommend commit so history keeps it)
- Decision (NOT in this plan): run Alembic automatically at startup when the primary DB is Postgres. Changes production behaviour (a bad migration blocks boot, concurrent replicas race). Needs the user's yes/no.

- [ ] **Step 1:** `git add docs/superpowers/plans/2026-12-10-audit-fixes.md docs/superpowers/plans/2026-12-11-minor-fixes.md && git commit -m "docs: keep audit-fixes and minor-fixes plans"`.
- [ ] **Step 2:** `git push origin main`; `gh run list --limit 1` shows success.
