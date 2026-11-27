# Agent-SDK Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the gaps that stop FlexKit from being a usable SDK for LLM agents: stale docs, wheel contents, undocumented API tiers, no machine-readable action manifest, no agent tool adapter, no scaffold, no agent-facing entry docs, and an undocumented secrets threat model (plus one real auth bypass found while checking it).

**Architecture:** Keep the single-process DI design. Add one read-only manifest function over `SimpleService`, a thin agent adapter built on it, and docs/tests that pin the contract. Secrets model is documented, not restructured.

**Tech Stack:** Python 3.10+, pydantic v2, FastAPI, pytest, ruff (E,F,I), setuptools. Optional `mcp` extra.

**Spec:** none written; scope comes from the SDK-gap analysis in this session and `docs/superpowers/plans/2026-07-10-flexkit-docs-todo.md` (Task 1 implements its items 1–2).

## Global Constraints

- Distribution name `flex-templates`; import root `flexkit`; source `src/flexkit/`; version attr `flexkit.__version__`.
- CI matrix: ubuntu+windows x py3.10-3.13; `ruff check .` and `pytest tests/ -q` must pass.
- Never add `lib/__init__.py`; never touch `docs/superpowers/` historical files except adding this plan.
- Vault never auto-unlocks; views/agents never read vault secrets directly. No task moves `JWT_SECRET_KEY` into the vault.
- Do not export `flexkit.auth` from `flexkit/__init__.py` (`jwt_handler` calls `sys.exit(1)` at import under strict mode).
- `mount_service` exposes every public callable of a `SimpleService` as `POST /{action}`; new helpers must NOT be methods on `SimpleService`.
- Default `session_enforcement=True` (`src/flexkit/factory/config.py:64`) must stay.
- Use `RedisAdapter` dict-API conventions; no new runtime dependencies in core.

## Secrets threat model (decision, from user)

The system is designed so that **two independent failures are needed for disaster**: the vault file alone is useless without the vault key, and the key alone is useless without the vault. `JWT_SECRET_KEY` in plaintext `.secrets/.env` (written by `src/flexkit/security/bootstrap.py:22` and `src/flexkit/services/setup_service.py:90`) is an accepted exception *only if* a leaked JWT secret still needs a second failure to be exploited. That second factor is server-side session enforcement (`caller.py:99`, unknown/revoked `jti` is rejected by `SessionRepository.is_revoked`, which returns True for unknown jti). **Verified gap:** `_build_caller` only enforces when `jti` is present, so a token forged with a leaked secret and *no* `jti` skips the check. Task 8 closes it (superseded: the fix now lives in Task 3 of `2026-11-27-auth-hardening.md`; execute that plan first and keep only the SECURITY.md threat-model section here).

## Review Focus

- Token with valid signature but no `jti` while `session_enforcement=True` -> expected 401, not accepted.
- Token with no `jti` while `session_enforcement=False` -> still accepted (enforcement opt-out preserved).
- Service with a handler lacking a pydantic-annotated param -> manifest lists it with `input_schema=None`, does not raise.
- Service method named like a skipped action (`execute`, `stage`, `confirm`, `cancel`) or underscore-prefixed -> absent from manifest and from agent tools.
- Agent calling a tool with bad args -> returns `ActionResult(success=False, ...)`-shaped error, never an unhandled exception.

---

### Task 1: Docs sweep `lib.` -> `flexkit.` and CLAUDE.md rewrite

**Files:**
- Modify: `CLAUDE.md`; `docs/core/{ARCHITECTURE,CONTRACTS_GUIDE,CONVENTIONS}.md`; `docs/guides/{ADDING_STUFF,API_DEVELOPMENT,DOCKER_INTEGRATION,EMAIL,EXTENDING_BACKEND,ONBOARDING_DEPLOYMENT,SECURITY,SETUP_WIZARD,VIEW_DEVELOPMENT,WRAPPERS}.md`; `docs/reference/{DECISION_TREES,MIGRATIONS,VAULT_USAGE}.md`; `docs/examples/{API_PATTERN_TEMPLATE,PONG_EXAMPLE}.md`; `docs/troubleshooting/ANTI_PATTERNS.md`
- Test: `tests/test_docs_no_stale_paths.py`

**Interfaces:** Produces: nothing code-level. Follow items 1-2 of `2026-07-10-flexkit-docs-todo.md`.

- [ ] **Step 1: Write failing test** `test_no_legacy_lib_references`: for every `*.md` in `CLAUDE.md` + `docs/{core,guides,reference,examples,troubleshooting}`, assert none matches `from lib\.|import lib\.|\blib/` (exclude `docs/superpowers`). Include a second test asserting no occurrence of "namespace package" teaching in CLAUDE.md "Forking" section (the PEP 420 model is dead).
- [ ] **Step 2: Run** `pytest tests/test_docs_no_stale_paths.py -q`. Expected: FAIL listing ~20 files.
- [ ] **Step 3: Sweep** the listed files: `lib.` -> `flexkit.`, `lib/` -> `src/flexkit/`. Rewrite CLAUDE.md "Forking This Template" to the pip-install model (`pip install flex-templates`, consumer imports `flexkit.*`); keep the Top-5 conventions and Key Files table with updated paths.
- [ ] **Step 4: Run** the test. Expected: PASS.
- [ ] **Step 5: Commit** `docs: sweep lib->flexkit, rewrite CLAUDE.md for package model`.

### Task 2: Ship assets in the wheel

**Files:** Modify `pyproject.toml` (`[tool.setuptools.package-data]`), `.github/workflows/test.yml` (package-smoke-test job). Test: `tests/test_package_data.py`.

**Interfaces:** Produces: `flexkit/assets/**` present in wheels.

- [ ] **Step 1: Failing test** `test_assets_listed_in_package_data`: parse `pyproject.toml` with `tomllib` (py3.11+; skip on 3.10 or use `tomli` if already in dev extra), assert `"assets/**"` in `tool.setuptools.package-data.flexkit`.
- [ ] **Step 2: Run** -> FAIL.
- [ ] **Step 3:** Set `flexkit = ["py.typed", "assets/**/*"]`. In the smoke-test job add a step: `python -c "import importlib.resources as r; assert r.files('flexkit').joinpath('assets').is_dir()"`.
- [ ] **Step 4: Run** test -> PASS; confirm with `python -m build` locally that `unzip -l dist/*.whl | grep assets` lists files.
- [ ] **Step 5: Commit** `build: ship assets in wheel`.

### Task 3: Public API tiers doc + import test

**Files:** Create `docs/core/PUBLIC_API.md`; Test `tests/test_public_api.py`.

**Interfaces:** Consumes `flexkit.__all__`. Produces: a three-tier list (Tier 1 = top-level `flexkit` names; Tier 2 = stable submodule paths such as `flexkit.api.mount_service.mount_service`, `flexkit.auth.requires`, `flexkit.repositories.*`; Tier 3 = internal).

- [ ] **Step 1: Failing test** `test_documented_paths_import`: read PUBLIC_API.md, extract backticked dotted paths from the Tier 1/2 tables, set `JWT_SECRET_KEY` via monkeypatch, `importlib.import_module` + `getattr` each; assert all resolve. Also `test_top_level_all_resolves`: every name in `flexkit.__all__` is an attribute.
- [ ] **Step 2: Run** -> FAIL (file missing).
- [ ] **Step 3:** Write the doc; state explicitly that `flexkit.auth` is Tier 2 only (import-time secret check) and link to SECURITY.md.
- [ ] **Step 4: Run** -> PASS. **Step 5: Commit** `docs: public API tiers with import test`.

### Task 4: Service action manifest

**Files:** Create `src/flexkit/core/manifest.py`; Modify `src/flexkit/api/mount_service.py` (use shared helper; add `GET /_manifest`); Test `tests/test_manifest.py`.

**Interfaces:**
- Produces: `@dataclass(frozen=True) class ActionSpec: name: str; summary: str; input_schema: dict | None`
- Produces: `service_actions(service: SimpleService) -> dict[str, Callable]` (public callables, excluding `{"execute","stage","confirm","cancel"}` and `_`-prefixed; the single source of truth, replaces the inline logic/`_SKIP` in `mount_service.py`)
- Produces: `describe_service(service: SimpleService) -> list[ActionSpec]` — `summary` = first docstring line (or `""`); `input_schema` = JSON schema from the handler's first pydantic-model-annotated parameter, else `None`.

- [ ] **Step 1: Failing tests:** `test_lists_public_actions_only` (skipped names and `_private` absent), `test_summary_from_docstring`, `test_input_schema_from_pydantic_param`, `test_input_schema_none_for_plain_dict`, `test_manifest_endpoint_matches` (TestClient on `mount_service(svc, "/x")` -> `GET /x/_manifest` equals `[asdict(s) ...]`), `test_mount_service_routes_unchanged` (same POST routes as before for `UserService`).
- [ ] **Step 2: Run** -> FAIL.
- [ ] **Step 3: Implement** as above; refactor `mount_service` to call `service_actions`. Use `typing.get_type_hints` guarded by try/except -> `None`.
- [ ] **Step 4: Run** `pytest tests/test_manifest.py tests -q -k "mount or manifest"` -> PASS. **Step 5: Commit** `feat: service action manifest + /_manifest endpoint`.

### Task 5: Agent tool adapter (+ optional MCP)

**Files:** Create `src/flexkit/agents/__init__.py`, `src/flexkit/agents/tools.py`, `src/flexkit/agents/mcp_server.py`; Modify `pyproject.toml` (extra `mcp = ["mcp>=1.0"]`, add to `all`); Test `tests/test_agent_tools.py`.

**Interfaces:**
- Consumes: `describe_service`, `service_actions`.
- Produces: `to_tool_specs(service: SimpleService, name: str) -> list[dict]` — Anthropic format `{"name": f"{name}__{action}", "description": summary, "input_schema": schema or {"type":"object"}}`.
- Produces: `call_tool(services: dict[str, SimpleService], tool_name: str, args: dict) -> ActionResult` — routes via `service.execute(ActionRequest(action=..., data=args))`; unknown tool -> `ActionResult(success=False, error="unknown tool")`.
- Produces: `serve_mcp(services: dict[str, SimpleService]) -> None` (stdio; imports `mcp` lazily, clear error if extra missing).

**Decision (accepted by user 2026-11-27):** the agent path is **in-process and trusted**: it exposes only services the host explicitly passes in, uses no JWT, and never receives vault handles. Anything needing user identity must go through the HTTP API instead. Recommended default; alternative is threading a `Caller` through `call_tool`.

- [ ] **Step 1: Failing tests:** `test_tool_specs_shape`, `test_call_tool_dispatches` (echo service), `test_call_tool_unknown_returns_error`, `test_call_tool_handler_exception_is_actionresult` (Review Focus), `test_skipped_actions_not_exposed`.
- [ ] **Step 2: Run** -> FAIL. **Step 3: Implement**; MCP server is a thin loop over `to_tool_specs`/`call_tool`, no own logic; guard with `pytest.importorskip("mcp")` in its one test.
- [ ] **Step 4: Run** -> PASS. **Step 5: Commit** `feat: agent tool adapter and optional MCP server`.

### Task 6: `flex new entity` scaffold

**Files:** Create `src/flexkit/cli/new.py`, templates under `src/flexkit/cli/templates/` (model, repository, service, route, test); Modify `pyproject.toml` (script `flex = "flexkit.cli.new:main"`; package-data `cli/templates/*`); Test `tests/test_scaffold.py`.

**Interfaces:** Produces `main(argv: list[str] | None = None) -> int`; `flex new entity <Name> [--out DIR]` writes `<name>` files following the Product reference (model -> repository returning dicts -> `SimpleService` -> route). Refuses to overwrite existing files (non-zero exit).

- [ ] **Step 1: Failing tests:** `test_scaffold_generates_importable_files` (tmp dir, `compileall`, import each generated module), `test_scaffold_refuses_overwrite`, `test_invalid_name_rejected` (`"1bad"`, `"a-b"`).
- [ ] **Step 2-4:** implement with `string.Template` (no new dependency), run -> PASS. **Step 5: Commit** `feat: flex new entity scaffold`. Skip `flex new project` (YAGNI).

### Task 7: AGENTS.md and llms.txt

**Files:** Create `AGENTS.md`, `llms.txt` (repo root); Test `tests/test_agent_docs.py`.

- [ ] **Step 1: Failing test:** every repo path mentioned in backticks in both files exists; both mention `docs/core/PUBLIC_API.md` and `/_manifest`.
- [ ] **Step 2-3:** Write AGENTS.md (<80 lines: layering rule, DI via `main.py`, three endpoint types, how to add an entity with `flex new entity`, vault never auto-unlocks, never read `.secrets/`); `llms.txt` = index of doc links with one-line descriptions.
- [ ] **Step 4: Run** -> PASS. **Step 5: Commit** `docs: AGENTS.md and llms.txt`.

### Task 8: Secrets threat model doc + close jti-less bypass

**Files:** Modify `src/flexkit/auth/caller.py:99`, `docs/guides/SECURITY.md`; Test `tests/test_session.py` (and the existing legacy-token test, if any, in `tests/test_http_session.py`).

**Interfaces:** Behavior change in `_build_caller(payload: dict, config) -> Caller`: when `config.session_enforcement` is true, a token with no `jti` -> `HTTPException(401, "Invalid token: missing session")` with `WWW-Authenticate: Bearer`. When false, unchanged. Check that `create_token` always emits `jti` (grep callers) and that no first-party flow issues jti-less tokens.

- [ ] **Step 1: Failing tests:** `test_jtiless_token_rejected_when_enforced` (valid signature, `sub` set, no jti, enforcement True -> 401), `test_jtiless_token_accepted_when_not_enforced`, `test_unknown_jti_rejected` (regression pin). Update any existing test asserting legacy-token acceptance under enforcement.
- [ ] **Step 2: Run** -> first test FAILS.
- [ ] **Step 3:** Change the condition so enforcement applies to all tokens (`if config.session_enforcement:` -> reject when `not jti`, else existing revocation lookup).
- [ ] **Step 4: Docs:** add "Threat model" section to `docs/guides/SECURITY.md`: two-independent-failures principle; table of what each single leak (vault file, vault key, JWT secret, DB) gives an attacker; why `JWT_SECRET_KEY` lives in `.secrets/.env` (JWT secret alone is insufficient because forged tokens still need a live server-side session); note the `session_enforcement=False` caveat (JWT secret alone then suffices — do not disable in production).
- [ ] **Step 5: Run** `pytest tests/test_session.py tests/test_http_session.py -q` -> PASS. **Step 6: Commit** `fix(auth): enforce session on jti-less tokens; document threat model`.

---

## Self-Review

- Coverage: docs staleness (1), wheel assets (2), API surface (3), manifest (4), agent adapter (5), scaffold (6), agent docs (7), secrets (8). Deliberately skipped: moving JWT key into vault, `flex new project`, separate orders example, new top-level exports.
- Type consistency: `service_actions`/`describe_service`/`ActionSpec` defined in Task 4 and consumed unchanged in Task 5.
- Ordering: 4 before 5; 3 before 7; others independent. Task 8 is the only behavior change and is the best first commit if you want the risk closed early.
