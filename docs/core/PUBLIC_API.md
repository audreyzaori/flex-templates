# Public API Tiers

What you may depend on when using FlexKit as a library.

- **Tier 1** — top-level `flexkit` names. Stable.
- **Tier 2** — documented submodule paths. Stable; changes are called out in the CHANGELOG.
- **Tier 3** — everything else. Internal, no stability promise.

Every path in the Tier 1 and Tier 2 tables is checked by `tests/test_public_api.py`.

## Tier 1 — top level

| Path | What |
|---|---|
| `flexkit.ActionRequest` | Request contract |
| `flexkit.ActionResult` | Result contract |
| `flexkit.Event` | Event contract |
| `flexkit.IService` | Service interface |
| `flexkit.SimpleService` | Auto-dispatching service base |
| `flexkit.StagingService` | Stage/confirm/cancel service base |
| `flexkit.EventBus` | In-process event bus |
| `flexkit.ConnectionRegistry` | Named DB connections |
| `flexkit.SessionFactory` | SQLAlchemy session factory |
| `flexkit.UnitOfWork` | Transaction boundary |
| `flexkit.AbstractRepository` | Repository base class |
| `flexkit.AppConfig` | Settings (reads `.env`) |

## Tier 2 — stable submodule paths

`flexkit.auth` is **Tier 2 only**: it is not re-exported from top-level `flexkit`.
`get_secret()` requires `JWT_SECRET_KEY` (at least 32 bytes, not containing
"change-me"); `ALLOW_DEV_SECRET=true` is for development only. See
[../guides/SECURITY.md](../guides/SECURITY.md).

| Path | What |
|---|---|
| `flexkit.api.mount_service.mount_service` | Expose a `SimpleService` as an `APIRouter` |
| `flexkit.api.router_registry.mount_routes` | Auto-discover and mount route files |
| `flexkit.core.manifest.describe_service` | List a service's actions as `ActionSpec`s |
| `flexkit.core.manifest.service_actions` | Public action handlers by name |
| `flexkit.core.manifest.ActionSpec` | Action name, summary, input schema |
| `flexkit.agents.tools.to_tool_specs` | Service actions as Anthropic tool specs (in-process, trusted) |
| `flexkit.agents.tools.call_tool` | Dispatch a `<service>__<action>` tool call to an `ActionResult` |
| `flexkit.agents.mcp_server.serve_mcp` | MCP stdio server over those tools (extra `[mcp]`) |
| `flexkit.cli.new.main` | `flex new entity <Name>` scaffold (model, repo, service, route, test) |
| `flexkit.auth.permissions.requires` | Permission dependency |
| `flexkit.auth.roles.roles` | Role dependency |
| `flexkit.auth.caller.get_caller` | Resolve the authenticated caller |
| `flexkit.auth.caller.get_optional_caller` | Caller or guest |
| `flexkit.auth.caller.Caller` | Caller identity |
| `flexkit.auth.jwt_handler.create_token` | Issue a JWT |
| `flexkit.auth.jwt_handler.decode_token` | Verify a JWT |
| `flexkit.auth.jwt_handler.get_secret` | Signing secret (validated) |
| `flexkit.config.settings.AppConfig` | Settings class |
| `flexkit.contracts.base.ActionRequest` | Request contract |
| `flexkit.contracts.base.ActionResult` | Result contract |
| `flexkit.contracts.base.Event` | Event contract |
| `flexkit.contracts.base.PaginatedResult` | Paginated list result |
| `flexkit.repositories.base.AbstractRepository` | Repository base |
| `flexkit.repositories.user_repository.UserRepository` | Users |
| `flexkit.repositories.role_repository.RoleRepository` | Roles |
| `flexkit.repositories.permission_repository.PermissionRepository` | Permissions |
| `flexkit.repositories.session_repository.SessionRepository` | Sessions |
| `flexkit.repositories.api_key_repository.ApiKeyRepository` | API keys |
| `flexkit.repositories.client_repository.ClientRepository` | Clients |
| `flexkit.repositories.product_repository.ProductRepository` | Products |
| `flexkit.repositories.password_reset_token_repository.PasswordResetTokenRepository` | Reset tokens |
| `flexkit.models.user.User` | ORM model |
| `flexkit.models.role.Role` | ORM model |
| `flexkit.models.permission.Permission` | ORM model |
| `flexkit.models.session.UserSession` | ORM model |
| `flexkit.models.api_key.ApiKey` | ORM model |
| `flexkit.models.client.Client` | ORM model |
| `flexkit.models.product.Product` | ORM model |
| `flexkit.security.password.hash_password` | Hash a password |
| `flexkit.security.password.verify_password` | Check a password |
| `flexkit.security.crypto.generate_key` | New encryption key |
| `flexkit.security.crypto.encrypt` | Encrypt a dict |
| `flexkit.security.crypto.decrypt` | Decrypt a blob |
| `flexkit.security.headers.SecurityHeadersMiddleware` | Security headers |
| `flexkit.adapters.users_adapter.IUserAdapter` | User adapter interface |
| `flexkit.adapters.roles_adapter.IRoleAdapter` | Role adapter interface |
| `flexkit.adapters.auth_adapter.IAuthAdapter` | Auth adapter interface |
| `flexkit.adapters.backend_adapter.IBackendAdapter` | Backend adapter interface |
| `flexkit.adapters.scheduler_adapter.ISchedulerAdapter` | Scheduler adapter interface |

## Tier 3 — internal

Everything not listed above: `flexkit.ui`, `flexkit.views`, `flexkit.factory`,
`flexkit.tasks`, `flexkit.email`, `flexkit.middleware`, `flexkit.database.*`
beyond Tier 1, concrete adapters (`Http*`, `Service*`), `flexkit.security.bootstrap`,
`flexkit.api.routes`, `flexkit.api.server`, and any `_private` name. These may
change or move in any release.
