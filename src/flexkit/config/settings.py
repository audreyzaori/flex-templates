"""
AppConfig — single source of truth for app configuration.

Replaces scattered os.getenv() calls. Priority: env vars > .env file > defaults.

Usage:
    from flexkit.config.settings import AppConfig
    config = AppConfig()
    server.start(host=config.api_host, port=config.api_port)

    # Database URLs follow the DATABASE_<NAME> convention:
    #   DATABASE_POSTGRES=postgresql://localhost/app   → registered as "postgres"
    #   DATABASE_ANALYTICS=postgresql://localhost/bi   → registered as "analytics"
    #
    # PRIMARY_DATABASE names which registered DB the backend adapter targets.
    # Defaults to "postgres"; change to "main" or any other registered name.
"""
import logging
import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class AppConfig(BaseSettings):
    # ── HTTP server (Phase 4) ──────────────────────────────────────────────
    api_host: str = "127.0.0.1"
    api_port: int = 8080

    # ── Database ───────────────────────────────────────────────────────────
    database_url: str = "sqlite:///./dev.db"  # SQLite dev fallback (no DATABASE_* set)
    primary_database: str = "postgres"         # which registered DB the backend adapter uses
    databases: dict[str, str] = {}

    # ── Vault / secrets ────────────────────────────────────────────────────
    vault_master_key: str = ""
    vault_confirm_key: str = ""
    vault_path: str = ".secrets/vault.json"
    vault_env_path: str = ".secrets/.env"

    # ── Email transport ────────────────────────────────────────────────────────
    email_sender: str = "console"              # "console" | "smtp"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""                    # set in .secrets/.env for prod
    smtp_from: str = "noreply@example.com"

    # ── Redis ──────────────────────────────────────────────────────────────
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_password: str = ""
    redis_db: int = 0

    # ── UI ─────────────────────────────────────────────────────────────────
    app_title: str = "FlexTemplates"
    app_view: str = "desktop"  # "desktop" | "web" | "headless"
    flet_port: int = 8550      # port used when app_view="web"
    debug: bool = False
    dev_nav: bool = False   # orange dev-navigation FAB; never on in production
    app_env: str = "development"  # APP_ENV; "production" makes dev fallbacks fatal

    # ── Deployment ─────────────────────────────────────────────────────────
    api_only: bool = False  # Set API_ONLY=true in Docker to skip Flet UI

    # ── Security ─────────────────────────────────────────────────────────────
    jwt_secret_key: str = ""      # read from env or .secrets/.env; empty = not configured
    allow_dev_secret: bool = False  # dev only: permit the public dev JWT secret
    cors_origins: str = "http://localhost:3000,http://localhost:8080"
    rate_limit_per_minute: int = 60
    rate_limit_login_per_minute: int = 5
    redis_retry_seconds: int = 30  # rate limiter stays in-process this long after a Redis failure
    auto_migrate: bool = False  # AUTO_MIGRATE=true runs `alembic upgrade head` at startup (manual by default)
    trusted_proxy: bool = False  # true only behind a proxy that sets X-Forwarded-For

    model_config = SettingsConfigDict(
        env_file=[".env", ".secrets/.env"],  # same as FrameworkConfig; later file wins
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    def __init__(self, **data):
        """Initialize AppConfig and auto-populate databases from DATABASE_* env vars."""
        super().__init__(**data)
        # Auto-populate databases dict from DATABASE_* environment variables
        self.databases = self._load_databases_from_env()

    def _load_databases_from_env(self) -> dict[str, str]:
        """
        Scan environment for DATABASE_* variables and return as {name: url} dict.

        Merges os.environ (real env) with .env file values so that DATABASE_*
        entries work whether set in the shell or in .env.

        Example:
            DATABASE_MAIN=postgresql://localhost/db → {"main": "postgresql://localhost/db"}
            DATABASE_NORTHWIND=mssql+pyodbc://...  → {"northwind": "..."}
        """
        # pydantic-settings reads .env into model fields but does NOT inject into
        # os.environ — read the .env file directly so DATABASE_* lines work there too.
        env: dict[str, str] = dict(os.environ)
        env_files = self.model_config.get("env_file") or []
        try:
            from dotenv import dotenv_values
        except ImportError:
            logger.warning("python-dotenv not installed; reading DATABASE_* from os.environ only")
        else:
            for env_file in ([env_files] if isinstance(env_files, str) else env_files):
                if Path(env_file).exists():
                    env.update(dotenv_values(env_file))
                else:
                    logger.debug("%s not found; skipping", env_file)

        databases = {}
        prefix = "DATABASE_"
        for key, value in env.items():
            if key.startswith(prefix) and value:
                db_name = key[len(prefix):].lower()
                databases[db_name] = value
        return databases
