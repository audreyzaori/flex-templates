"""
FrameworkConfig — Pydantic BaseSettings configuration class.

Central source of truth for all framework-level settings: runtime, network, auth, database, admin, and rate limiting.
Priority: environment variables > .env files > defaults.

Usage:
    from flexkit.factory.config import FrameworkConfig
    config = FrameworkConfig()
    print(config.app_env, config.jwt_expire_minutes, config.database_postgres)

Environment file search order: .env → .secrets/.env (later files override earlier ones).
case_sensitive=False means APP_TITLE= env var maps to app_title field.
"""
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class FrameworkConfig(BaseSettings):
    """Framework-level configuration — loaded from env vars and .env files."""

    model_config = SettingsConfigDict(
        env_file=[".env", ".secrets/.env"],
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Runtime ────────────────────────────────────────────────────────────
    app_env: Literal["development", "production", "test"] = "development"
    app_title: str = "My App"
    app_version: str = "1.0.0"
    frontend: Literal["html", "flet"] = "html"

    # ── Network ────────────────────────────────────────────────────────────
    host: str = "127.0.0.1"
    port: int = 8080
    cors_origins: list[str] = ["http://localhost:3000"]

    # ── Auth ───────────────────────────────────────────────────────────────
    jwt_expire_minutes: int = 30
    jwt_refresh_enabled: bool = False
    jwt_refresh_expire_minutes: int = 10080

    # ── Database ───────────────────────────────────────────────────────────
    database_postgres: str = ""

    # ── Admin (from .secrets/.env) ─────────────────────────────────────────
    admin_email: str = ""
    admin_password: str = ""

    # ── Dev superuser (from .env — ignored in production) ──────────────────
    dev_superuser_email: str = ""
    dev_superuser_password: str = ""

    # ── Rate limiting ──────────────────────────────────────────────────────
    rate_limit_per_minute: int = 60
    rate_limit_login_per_minute: int = 5
    redis_retry_seconds: int = 30  # limiter stays in-process this long after a Redis failure
    trusted_proxy: bool = False  # true only behind a proxy that sets X-Forwarded-For

    # ── Session ─────────────────────────────────────────────────────────────
    session_enforcement: bool = True
    single_session_mode: bool = False
    session_idle_timeout_minutes: int = 30
    session_absolute_max_hours: int = 24 * 30  # refresh cannot extend a session past this age
    session_cleanup_hour: int = 3
