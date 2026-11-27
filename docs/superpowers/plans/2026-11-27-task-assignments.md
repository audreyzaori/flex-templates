# Task Assignments — Auth Hardening + Agent-SDK Readiness

Companion to `2026-11-27-auth-hardening.md` (plan **H**) and `2026-11-27-agent-sdk-readiness.md` (plan **S**).
Rules come from `E:\QuantumWolf\Brain\projects\Claude's Assistant\uso-para-agentes.md`: delegate only
self-contained work that can be verified by a command; keep security-critical code, architecture and the final
review with the main agent. Prompts to assistants are written in English.

## Decisions accepted (user, 2026-11-27)

- H4 staging: per-token staging; **delete** `bulk-delete/request` and `approve` routes.
- H8 config: keep both config classes; delete unused JWT fields and align defaults only.
- S5 agent path: in-process, trusted, explicit services only, no JWT, no vault handles.
- Execution order: **H before S**.

## Owners

- **MAIN** = Claude (main model). Security-critical, cross-file, or needs judgment.
- **ASSIST** = `mcp__local-assistant__delegar` (free models), then MAIN runs the verification command and reads the diff before committing. One retry with the error pasted in; second failure -> MAIN does it.
- **LOCAL** = `delegar(backend="local")`; use when the payload contains anything private (none planned here).

| Task | Owner | Delegation (`tarea`) | Verification gate (MAIN runs) |
|---|---|---|---|
| H1 JWT secret via config | MAIN | n/a (auth core) | `pytest tests/test_jwt_secret_source.py tests/test_settings.py -q` |
| H2 admin gates | MAIN implements; ASSIST drafts tests | `codigo`: parametrized 403/401/200 test over a route table I paste | `pytest tests/test_route_authorization.py -q` fails before fix, passes after |
| H3 refresh/session/migration | MAIN | n/a (auth + migration) | `pytest tests/test_session_lifecycle.py tests/test_session.py tests/test_http_session.py -q`; migration up/down on a scratch SQLite |
| H4 staging | MAIN | n/a (core interface change) | `pytest tests/test_staging.py -q`; grep shows no `bulk-delete` route |
| H5 WebSocket | MAIN | n/a | `pytest tests/test_ws_auth.py -q` |
| H6 rate limiter | ASSIST drafts tests only; MAIN implements | `codigo` for the 3 tests | `pytest tests/test_rate_limiter.py -q` |
| H7 passwords/logout | MAIN implements; ASSIST drafts tests | `codigo` | `pytest tests/test_password_flows.py -q` |
| H8 config fallbacks | MAIN | n/a | `pytest tests/test_config_fallbacks.py -q` |
| H9 PyJWT swap, UserService lifetime, Dockerfile | MAIN (swap), verify Dockerfile by building | n/a | full suite; `docker build .` |
| S1 docs sweep `lib.`->`flexkit.` | **ASSIST** (mechanical), batches of 3-4 files | `redaccion`: "rewrite imports/paths, change nothing else, return full file" | `pytest tests/test_docs_no_stale_paths.py -q` + `git diff --stat` shows only expected lines; MAIN rewrites CLAUDE.md |
| S2 assets package-data | MAIN (5 lines) | n/a | `pytest tests/test_package_data.py -q`; wheel listing |
| S3 PUBLIC_API.md | ASSIST drafts doc from the `__all__` + path list I give; MAIN writes the test | `redaccion` | `pytest tests/test_public_api.py -q` |
| S4 manifest + `/_manifest` | MAIN (touches `mount_service`) | n/a | `pytest tests/test_manifest.py -k "mount or manifest" -q` |
| S5 agent adapter / MCP | MAIN | n/a | `pytest tests/test_agent_tools.py -q` |
| S6 `flex new entity` templates | **ASSIST** drafts the 5 `string.Template` files from the Product reference; MAIN writes CLI + tests | `codigo` | `pytest tests/test_scaffold.py -q` (compile + import generated files) |
| S7 AGENTS.md, llms.txt | **ASSIST** drafts; MAIN edits for accuracy | `redaccion` | `pytest tests/test_agent_docs.py -q` (all referenced paths exist) |
| S8 SECURITY.md threat model | ASSIST drafts prose; MAIN fixes facts (it contradicts code easily) | `redaccion` | MAIN checks every claim against `src/` |

## Delegation prompt contract (copy for every ASSIST call)

1. Task one-liner and the exact output form ("return only one python code block" / "return only the full file").
2. Paste inputs inline (the route table, the reference file text, the plan task text). The model sees nothing else.
3. State the constraints: py3.10 compatible, ruff E,F,I, no new dependencies, no behavior beyond the spec.
4. State the test it will be judged by (the verification gate above).
5. After the reply: run the gate, read the diff, check literal quotes against files, commit as MAIN.

## Sequencing

1. H1, H2, H3 (serial, MAIN; ASSIST drafts H2 tests in parallel while MAIN does H1).
2. H4-H8 (independent; ASSIST test drafts can run in parallel, MAIN integrates one at a time).
3. S1 in parallel with H work (touches only docs; but do **after** H4 so docs describe per-token staging once).
4. S2-S8 after H3. S4 before S5; S3 before S7.
5. H9 last. Final: one fresh reviewer over the whole branch; `graphify --update`.

## Cross-project impact (record in Brain)

CardsAgainstHumanity depends on this framework. Breaking changes it must know: roles/users/caches routes now
require admin; JWT secret must be configured (default refused unless `ALLOW_DEV_SECRET`); refresh tokens rotate;
staging requires a token; `bulk-delete` routes removed. Brain note: `Brain/projects/flex-templates/workflow.md`.
