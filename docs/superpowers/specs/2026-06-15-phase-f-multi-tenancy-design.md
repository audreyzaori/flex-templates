# Phase F: Multi-Tenancy Design

**Goal:** Allow multiple independent apps (tenants) to share one running backend process, each with their own database. No shared data, no row-level filtering — full DB isolation.

## What we're building

Three thin layers on top of the existing `ConnectionRegistry` + vault pattern:

1. **Tenant resolution** — read the tenant name from the JWT `tenant` claim (or `X-Tenant-ID` header at login), attach it to the request via middleware.
2. **Tenant-aware factory dependency** — `get_tenant_factory()` FastAPI dependency that calls `ConnectionRegistry.get(request.state.tenant)`, giving routes the right DB connection for this request.
3. **Provisioning CLI command** — `flex-manage provision_tenant --name acme --db-url postgresql://...` stores the URL in the vault, registers it in `ConnectionRegistry`, and runs Alembic migrations against the new DB.

## Architecture

```
Client request
  │
  ├── X-Tenant-ID: acme  (login only)
  │     or
  └── Bearer JWT { tenant: "acme" }
          │
          ▼
    TenantMiddleware
          │  sets request.state.tenant = "acme"
          ▼
    get_tenant_factory()
          │  ConnectionRegistry.get("acme") → SessionFactory
          ▼
    Route / Service
```

At login, the client sends `X-Tenant-ID: acme` in the header. The auth route validates the tenant exists in `ConnectionRegistry`, queries that DB for the user, and includes `tenant: "acme"` in the JWT. All subsequent requests carry the claim — no repeated header needed.

The vault already stores `DATABASE_ACME=postgresql://...`. On `_on_vault_unlocked`, main.py already registers all `DATABASE_*` keys. Phase F adds no new vault logic — it only adds the request-routing layer.

## Components

- Modify `lib/auth/caller.py` — add `.tenant: str | None` property (reads `payload["tenant"]`)
- Modify `lib/api/routes/auth.py` — read `X-Tenant-ID` header at login, validate tenant exists, include `tenant` claim in JWT
- `lib/middleware/tenant.py` — `TenantMiddleware(BaseHTTPMiddleware)`: extracts tenant from JWT or header, sets `request.state.tenant`
- `lib/api/dependencies/__init__.py` — empty package marker
- `lib/api/dependencies/tenant.py` — `get_tenant_factory(request)` FastAPI dependency
- Modify `main.py` — add `TenantMiddleware` to `api_app`
- Modify `lib/cli/commands.py` — add `provision_tenant` subcommand
- `tests/auth/test_caller_tenant.py` — `Caller.tenant` property tests
- `tests/test_tenant_middleware.py` — middleware extracts tenant from JWT and header
- `tests/test_tenant_factory.py` — `get_tenant_factory` returns correct factory, 400/404 on unknown
- `tests/test_tenant_provisioning.py` — `provision_tenant` CLI stores vault key, runs migrations

## JWT payload with tenant

```json
{
  "sub": "user-uuid",
  "roles": ["admin"],
  "is_superuser": false,
  "jti": "token-uuid",
  "tenant": "acme",
  "exp": 1234567890
}
```

`tenant` is `None` for single-tenant / non-tenant-aware deployments — existing behaviour is unchanged when `X-Tenant-ID` is not sent.

## Provisioning flow

```
flex-manage provision_tenant --name acme --db-url postgresql://user:pw@host/acme_db [--master-key MK]

1. Vault: set DATABASE_ACME = <db-url>, save
2. ConnectionRegistry: register("acme", SessionFactory(db_url))
3. Alembic: upgrade head against the new DB
4. Print: "Provisioned tenant 'acme'"
```

## Design decisions

- No `tenant_id` column on any table — each tenant has its own DB, so all rows in that DB implicitly belong to that tenant.
- `TenantMiddleware` runs before auth — it reads the JWT payload without full verification (just base64 decode to extract the claim). Full JWT verification still happens in `get_caller`. This avoids duplicating token validation in the middleware.
- `get_tenant_factory()` raises `HTTP 400` if `request.state.tenant` is `None` (no tenant context) and `HTTP 404` if the tenant name is not registered. These are distinct errors for better debuggability.
- Routes that don't need tenancy (health checks, single-tenant mode) are unaffected — they still call `ConnectionRegistry.get()` with no name (falls back to primary database).
- `provision_tenant` requires the vault to be unlocked (master key via `--master-key` arg or `VAULT_MASTER_KEY` env). It does not start a server.

## Out of scope

Tenant admin UI, per-tenant config overrides, cross-tenant queries, tenant deprovisioning (use `flex-manage vault_set DATABASE_ACME=""` + manual DB drop).
