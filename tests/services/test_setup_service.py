import pytest
from pathlib import Path
from unittest.mock import MagicMock
from lib.contracts.base import ActionRequest, ActionResult


def _make_service(tmp_path, vault_service=None):
    """Build a SetupService backed by a tmp dir."""
    from lib.services.setup_service import SetupService
    env_path = str(tmp_path / ".secrets" / ".env")
    if vault_service is None:
        vault_service = MagicMock()
        vault_service.execute.return_value = ActionResult(success=True, data={})
    return SetupService(env_path=env_path, vault_service=vault_service)


def test_is_complete_false_when_no_file(tmp_path):
    svc = _make_service(tmp_path)
    assert svc.is_complete() is False


def test_is_complete_false_when_marker_absent(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("APP_TITLE=Test\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    assert svc.is_complete() is False


def test_is_complete_true_when_marker_present(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("SETUP_COMPLETE=true\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    assert svc.is_complete() is True


def test_status_all_pending_on_empty_file(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="status", data={}))
    assert result.success is True
    d = result.data
    assert d["complete"] is False
    assert d["required_done"] is False
    assert d["steps"]["app_identity"] == "pending"
    assert d["steps"]["vault"] == "pending"
    assert d["steps"]["database"] == "locked"   # locked until vault done
    assert d["steps"]["admin"] == "pending"
    assert d["steps"]["auth"] == "pending"
    assert d["steps"]["network"] == "pending"
    assert d["steps"]["rate_limits"] == "pending"


def test_status_database_unlocks_when_vault_done(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("_SETUP_VAULT=done\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="status", data={}))
    assert result.data["steps"]["database"] == "pending"   # no longer locked


def test_status_required_done_only_when_all_four_done(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text(
        "_SETUP_APP_IDENTITY=done\n_SETUP_VAULT=done\n_SETUP_DATABASE=done\n_SETUP_ADMIN=done\n",
        encoding="utf-8",
    )
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="status", data={}))
    assert result.data["required_done"] is True


def test_save_app_identity_writes_env(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_app_identity", data={
        "app_title": "MyApp", "app_version": "2.0.0", "app_env": "production",
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "APP_TITLE=MyApp" in env
    assert "APP_VERSION=2.0.0" in env
    assert "APP_ENV=production" in env
    assert "JWT_SECRET_KEY=" in env
    assert "_SETUP_APP_IDENTITY=done" in env


def test_save_app_identity_does_not_overwrite_existing_jwt_key(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("JWT_SECRET_KEY=existing-key\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    svc.execute(ActionRequest(action="save_app_identity", data={
        "app_title": "X", "app_version": "1", "app_env": "development",
    }))
    assert "JWT_SECRET_KEY=existing-key" in env.read_text(encoding="utf-8")


def test_save_admin_writes_credentials(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_admin", data={
        "admin_email": "admin@example.com", "admin_password": "secret123",
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "ADMIN_EMAIL=admin@example.com" in env
    assert "ADMIN_PASSWORD=secret123" in env
    assert "_SETUP_ADMIN=done" in env


def test_save_admin_rejects_missing_fields(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_admin", data={"admin_email": "a@b.com"}))
    assert result.success is False


def test_save_auth_writes_jwt_settings(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_auth", data={
        "jwt_expire_minutes": 60,
        "jwt_refresh_enabled": True,
        "session_idle_timeout_minutes": 15,
        "session_enforcement": True,
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "JWT_EXPIRE_MINUTES=60" in env
    assert "JWT_REFRESH_ENABLED=true" in env
    assert "SESSION_IDLE_TIMEOUT_MINUTES=15" in env
    assert "SESSION_ENFORCEMENT=true" in env
    assert "_SETUP_AUTH=done" in env


def test_save_network_writes_host_port_cors(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_network", data={
        "host": "0.0.0.0", "port": 9090, "cors_origins": "https://myapp.com",
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "HOST=0.0.0.0" in env
    assert "PORT=9090" in env
    assert "CORS_ORIGINS=https://myapp.com" in env
    assert "_SETUP_NETWORK=done" in env


def test_save_rate_limits_writes_values(tmp_path):
    svc = _make_service(tmp_path)
    result = svc.execute(ActionRequest(action="save_rate_limits", data={
        "rate_limit_per_minute": 120, "rate_limit_login_per_minute": 5,
    }))
    assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "RATE_LIMIT_PER_MINUTE=120" in env
    assert "RATE_LIMIT_LOGIN_PER_MINUTE=5" in env
    assert "_SETUP_RATE_LIMITS=done" in env


def test_skip_optional_step_writes_skipped_marker(tmp_path):
    svc = _make_service(tmp_path)
    for action in ("skip_auth", "skip_network", "skip_rate_limits"):
        result = svc.execute(ActionRequest(action=action, data={}))
        assert result.success is True
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "_SETUP_AUTH=skipped" in env
    assert "_SETUP_NETWORK=skipped" in env
    assert "_SETUP_RATE_LIMITS=skipped" in env


def test_write_env_does_not_truncate_existing_keys(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("EXISTING_KEY=keep_me\n", encoding="utf-8")
    svc = _make_service(tmp_path)
    svc.execute(ActionRequest(action="save_admin", data={
        "admin_email": "a@b.com", "admin_password": "pw",
    }))
    assert "EXISTING_KEY=keep_me" in env.read_text(encoding="utf-8")
