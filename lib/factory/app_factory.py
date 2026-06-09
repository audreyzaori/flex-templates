"""
create_app — build a configured FastAPI application from FrameworkConfig.

This is the single entry point for wiring the HTTP layer. It:
- Registers the database connection (if configured)
- Runs bootstrap (secrets check, admin seeding) in non-test environments
- Attaches SecurityHeadersMiddleware unconditionally
- Attaches CORSMiddleware only in html (browser) mode
- Mounts all versioned API routes via router_registry

Usage:
    from lib.factory.config import FrameworkConfig
    from lib.factory.app_factory import create_app

    config = FrameworkConfig()
    app = create_app(config)
    # Pass to uvicorn or BackendServer
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lib.api.router_registry import mount_routes
from lib.database.session import ConnectionRegistry
from lib.security.bootstrap import run as bootstrap_run
from lib.security.headers import SecurityHeadersMiddleware
from lib.factory.config import FrameworkConfig


def create_app(config: FrameworkConfig) -> FastAPI:
    """Build a FastAPI app fully configured from *config*.

    Registers the Postgres connection (if database_postgres is set), runs
    bootstrap in non-test environments, then wires middlewares and routes.
    Returns the app ready to hand to Uvicorn or TestClient.
    """
    # ── Database registration ──────────────────────────────────────────────
    if config.database_postgres:
        ConnectionRegistry.register(config.database_postgres, name="postgres")

    # ── Bootstrap (secrets, seeding) — skipped in test env ────────────────
    if config.app_env != "test" and config.database_postgres:
        factory = ConnectionRegistry.get("postgres")
        bootstrap_run(config, factory)

    # ── FastAPI app ────────────────────────────────────────────────────────
    app = FastAPI(
        title=config.app_title,
        version=config.app_version,
        docs_url="/docs" if config.frontend == "html" else None,
        redoc_url="/redoc" if config.frontend == "html" else None,
    )

    # ── Middlewares ────────────────────────────────────────────────────────
    # SecurityHeadersMiddleware always applies — CORS only in html/browser mode.
    app.add_middleware(SecurityHeadersMiddleware)

    if config.frontend == "html":
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # ── Routes ────────────────────────────────────────────────────────────
    mount_routes(app, config)
    return app
