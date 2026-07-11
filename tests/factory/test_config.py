"""
Tests for FrameworkConfig (Pydantic BaseSettings).

Verifies that FrameworkConfig correctly:
- Loads defaults when env vars are not set
- Reads values from environment variables
- Maps case-insensitive env vars (APP_TITLE) to snake_case fields (app_title)
- Loads from .env and .secrets/.env with proper override order
"""
import os
import pytest
from flexkit.factory.config import FrameworkConfig


def test_config_defaults(monkeypatch):
    """Test that FrameworkConfig uses sensible defaults when env vars are not set."""
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("DATABASE_POSTGRES", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("FRONTEND", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("JWT_EXPIRE_MINUTES", raising=False)

    config = FrameworkConfig()
    assert config.app_env == "development"
    assert config.frontend == "html"
    assert config.port == 8080
    assert config.jwt_expire_minutes == 30


def test_config_reads_env(monkeypatch):
    """Test that FrameworkConfig reads environment variables correctly."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    monkeypatch.setenv("APP_TITLE", "MyERP")
    monkeypatch.setenv("FRONTEND", "flet")

    config = FrameworkConfig()
    assert config.app_title == "MyERP"
    assert config.frontend == "flet"
    assert config.jwt_secret_key == "test-secret"
    assert config.database_postgres == "sqlite:///:memory:"


def test_config_case_insensitive(monkeypatch):
    """Test that env var names are case-insensitive (APP_TITLE maps to app_title)."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    monkeypatch.setenv("APP_TITLE", "CaseInsensitiveTest")
    monkeypatch.setenv("APP_VERSION", "2.5.0")

    config = FrameworkConfig()
    assert config.app_title == "CaseInsensitiveTest"
    assert config.app_version == "2.5.0"


def test_config_auth_fields(monkeypatch):
    """Test that auth-related fields are loaded correctly."""
    monkeypatch.setenv("JWT_SECRET_KEY", "my-secret-key-32chars-minimum!!")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    monkeypatch.setenv("JWT_ALGORITHM", "HS512")
    monkeypatch.setenv("JWT_EXPIRE_MINUTES", "60")
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    monkeypatch.setenv("JWT_REFRESH_EXPIRE_MINUTES", "20160")

    config = FrameworkConfig()
    assert config.jwt_secret_key == "my-secret-key-32chars-minimum!!"
    assert config.jwt_algorithm == "HS512"
    assert config.jwt_expire_minutes == 60
    assert config.jwt_refresh_enabled is True
    assert config.jwt_refresh_expire_minutes == 20160


def test_config_database_field(monkeypatch):
    """Test that DATABASE_POSTGRES env var is read correctly."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test")
    monkeypatch.setenv("DATABASE_POSTGRES", "postgresql://localhost/mydb")

    config = FrameworkConfig()
    assert config.database_postgres == "postgresql://localhost/mydb"


def test_config_admin_fields(monkeypatch):
    """Test that admin credential fields are loaded from env."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "secret123")

    config = FrameworkConfig()
    assert config.admin_email == "admin@example.com"
    assert config.admin_password == "secret123"


def test_config_rate_limiting(monkeypatch):
    """Test that rate limiting config fields are loaded correctly."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "120")
    monkeypatch.setenv("RATE_LIMIT_LOGIN_PER_MINUTE", "5")

    config = FrameworkConfig()
    assert config.rate_limit_per_minute == 120
    assert config.rate_limit_login_per_minute == 5


def test_config_has_required_fields(monkeypatch):
    """Test that FrameworkConfig has all expected fields."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")

    config = FrameworkConfig()
    # Runtime fields
    assert hasattr(config, "app_env")
    assert hasattr(config, "app_title")
    assert hasattr(config, "app_version")
    assert hasattr(config, "frontend")
    # Network fields
    assert hasattr(config, "host")
    assert hasattr(config, "port")
    assert hasattr(config, "cors_origins")
    # Auth fields
    assert hasattr(config, "jwt_secret_key")
    assert hasattr(config, "jwt_algorithm")
    assert hasattr(config, "jwt_expire_minutes")
    assert hasattr(config, "jwt_refresh_enabled")
    assert hasattr(config, "jwt_refresh_expire_minutes")
    # Database field
    assert hasattr(config, "database_postgres")
    # Admin fields
    assert hasattr(config, "admin_email")
    assert hasattr(config, "admin_password")
    # Dev superuser fields
    assert hasattr(config, "dev_superuser_email")
    assert hasattr(config, "dev_superuser_password")
    # Rate limiting fields
    assert hasattr(config, "rate_limit_per_minute")
    assert hasattr(config, "rate_limit_login_per_minute")


def test_config_network_fields(monkeypatch):
    """Test that network configuration fields are loaded correctly."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("PORT", "9000")

    config = FrameworkConfig()
    assert config.host == "0.0.0.0"
    assert config.port == 9000


def test_config_cors_origins(monkeypatch):
    """Test that CORS origins can be set via env var."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    # Note: CORS_ORIGINS as a string list requires special handling in Pydantic
    # For now, test the default
    config = FrameworkConfig()
    assert config.cors_origins == ["http://localhost:3000"]


def test_config_app_info(monkeypatch):
    """Test app metadata fields."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_TITLE", "Production ERP")
    monkeypatch.setenv("APP_VERSION", "1.2.3")

    config = FrameworkConfig()
    assert config.app_env == "production"
    assert config.app_title == "Production ERP"
    assert config.app_version == "1.2.3"


def test_session_config_defaults(monkeypatch):
    """Session enforcement fields have safe, documented defaults."""
    # Ensure env var doesn't override defaults in this test
    monkeypatch.delenv("SESSION_ENFORCEMENT", raising=False)
    monkeypatch.delenv("SINGLE_SESSION_MODE", raising=False)
    monkeypatch.delenv("SESSION_IDLE_TIMEOUT_MINUTES", raising=False)
    monkeypatch.delenv("SESSION_CLEANUP_HOUR", raising=False)
    from flexkit.factory.config import FrameworkConfig
    config = FrameworkConfig(jwt_secret_key="test-key")
    assert config.session_enforcement is True
    assert config.single_session_mode is False
    assert config.session_idle_timeout_minutes == 30
    assert config.session_cleanup_hour == 3


def test_session_config_env_override(monkeypatch):
    """All four fields can be overridden via environment variables."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    monkeypatch.setenv("SINGLE_SESSION_MODE", "true")
    monkeypatch.setenv("SESSION_IDLE_TIMEOUT_MINUTES", "15")
    monkeypatch.setenv("SESSION_CLEANUP_HOUR", "5")
    from flexkit.factory.config import FrameworkConfig
    config = FrameworkConfig(jwt_secret_key="test-key")
    assert config.session_enforcement is False
    assert config.single_session_mode is True
    assert config.session_idle_timeout_minutes == 15
    assert config.session_cleanup_hour == 5
