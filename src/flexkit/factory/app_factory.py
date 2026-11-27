"""
create_app — build a configured FastAPI application from FrameworkConfig.

This is the single entry point for wiring the HTTP layer. It:
- Registers the database connection (if configured)
- Runs bootstrap (secrets check, admin seeding) in non-test environments
- Attaches SecurityHeadersMiddleware unconditionally
- Attaches CORSMiddleware only in html (browser) mode
- Mounts all versioned API routes via router_registry

Usage:
    from flexkit.factory.config import FrameworkConfig
    from flexkit.factory.app_factory import create_app

    config = FrameworkConfig()
    app = create_app(config)
    # Pass to uvicorn or BackendServer
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from flexkit.api.router_registry import mount_routes
from flexkit.auth.jwt_handler import get_secret
from flexkit.database.session import ConnectionRegistry
from flexkit.factory.config import FrameworkConfig
from flexkit.security.bootstrap import run as bootstrap_run
from flexkit.security.headers import SecurityHeadersMiddleware
from flexkit.tasks.scheduler import TaskScheduler


def _register_cleanup_scheduler(app, config: FrameworkConfig) -> None:
    """Register a nightly UserSession cleanup job if a database is configured.

    Skipped when database_postgres is empty (Flet desktop mode, test environments).
    Uses FastAPI startup/shutdown events to manage the scheduler lifecycle.
    """
    if not config.database_postgres:
        return

    scheduler = TaskScheduler()

    def _cleanup_job():
        from flexkit.database.session import ConnectionRegistry
        from flexkit.repositories.session_repository import SessionRepository
        try:
            repo = SessionRepository(ConnectionRegistry.get())
            repo.cleanup_expired()
        except Exception:
            pass  # non-fatal — will retry on next scheduled run

    scheduler.add_job(_cleanup_job, "cron", hour=config.session_cleanup_hour, minute=0)

    @app.on_event("startup")
    def _start_cleanup_scheduler():
        scheduler.start()

    @app.on_event("shutdown")
    def _stop_cleanup_scheduler():
        scheduler.stop()


def create_app(config: FrameworkConfig) -> FastAPI:
    """Build a FastAPI app fully configured from *config*.

    Registers the Postgres connection (if database_postgres is set), runs
    bootstrap in non-test environments, then wires middlewares and routes.
    Returns the app ready to hand to Uvicorn or TestClient.
    """
    get_secret()  # fail at startup, not on the first login, if the JWT secret is missing/weak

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

    # ── Scheduler ──────────────────────────────────────────────────────────
    _register_cleanup_scheduler(app, config)

    return app
