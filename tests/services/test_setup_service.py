from unittest.mock import MagicMock

from flexkit.contracts.base import ActionRequest, ActionResult


def _make_service(tmp_path, vault_service=None):
    """Build a SetupService backed by a tmp dir."""
    from flexkit.services.setup_service import SetupService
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


def _make_vault_mock(bootstrap_data=None):
    """Return a MagicMock vault_service whose bootstrap returns known keys."""
    vault = MagicMock()
    bootstrap_result = ActionResult(
        success=True,
        data=bootstrap_data or {"master_key": "mkey-abc", "confirm_key": "ckey-xyz"},
    )
    unlock_result = ActionResult(success=True, data={"unlocked": True})
    status_result = ActionResult(success=True, data={"unlocked": True})
    set_result    = ActionResult(success=True, data={})
    save_result   = ActionResult(success=True, data={"saved": True})
    lock_result   = ActionResult(success=True, data={"locked": True})

    def _dispatch(request):
        match request.action:
            case "bootstrap":
                return bootstrap_result
            case "unlock":
                return unlock_result
            case "status":
                return status_result
            case "set":
                return set_result
            case "save":
                return save_result
            case "lock":
                return lock_result
            case _:
                return ActionResult(success=False, error="unknown")

    vault.execute.side_effect = _dispatch
    return vault


def test_bootstrap_vault_returns_keys(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="bootstrap_vault", data={}))
    assert result.success is True
    assert result.data["master_key"] == "mkey-abc"
    assert result.data["confirm_key"] == "ckey-xyz"
    assert result.data["status"] == "done"


def test_bootstrap_vault_writes_done_marker(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    svc.execute(ActionRequest(action="bootstrap_vault", data={}))
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "_SETUP_VAULT=done" in env


def test_bootstrap_vault_auto_unlocks_vault(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    svc.execute(ActionRequest(action="bootstrap_vault", data={}))
    unlock_calls = [c for c in vault.execute.call_args_list
                    if c.args[0].action == "unlock"]
    assert len(unlock_calls) == 1
    assert unlock_calls[0].args[0].data["key"] == "mkey-abc"


def test_bootstrap_vault_propagates_error(tmp_path):
    vault = MagicMock()
    vault.execute.return_value = ActionResult(success=False, error="disk full")
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="bootstrap_vault", data={}))
    assert result.success is False
    assert "disk full" in result.error


def test_save_database_writes_to_vault(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="save_database", data={
        "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
    }))
    assert result.success is True
    set_calls = [c for c in vault.execute.call_args_list
                 if c.args[0].action == "set"]
    assert len(set_calls) == 1
    assert set_calls[0].args[0].data["key"] == "DATABASE_POSTGRES"
    assert set_calls[0].args[0].data["value"] == "postgresql://user:pw@localhost:5432/mydb"


def test_save_database_saves_vault(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    svc.execute(ActionRequest(action="save_database", data={
        "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
    }))
    save_calls = [c for c in vault.execute.call_args_list
                  if c.args[0].action == "save"]
    assert len(save_calls) == 1


def test_save_database_writes_done_marker(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    svc.execute(ActionRequest(action="save_database", data={
        "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
    }))
    env = (tmp_path / ".secrets" / ".env").read_text(encoding="utf-8")
    assert "_SETUP_DATABASE=done" in env


def test_save_database_rejects_when_vault_locked(tmp_path):
    vault = MagicMock()
    vault.execute.return_value = ActionResult(success=True, data={"unlocked": False})
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="save_database", data={
        "database_postgres": "postgresql://user:pw@localhost:5432/mydb",
    }))
    assert result.success is False
    assert "locked" in result.error.lower()


def test_save_database_rejects_empty_url(tmp_path):
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="save_database", data={"database_postgres": ""}))
    assert result.success is False


def _all_required_done_env():
    return (
        "_SETUP_APP_IDENTITY=done\n"
        "_SETUP_VAULT=done\n"
        "_SETUP_DATABASE=done\n"
        "_SETUP_ADMIN=done\n"
    )


def test_complete_writes_marker_and_locks_vault(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text(_all_required_done_env(), encoding="utf-8")
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="complete", data={}))
    assert result.success is True
    assert result.data["complete"] is True
    assert "SETUP_COMPLETE=true" in env.read_text(encoding="utf-8")
    lock_calls = [c for c in vault.execute.call_args_list
                  if c.args[0].action == "lock"]
    assert len(lock_calls) == 1


def test_complete_emits_event(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text(_all_required_done_env(), encoding="utf-8")
    vault = _make_vault_mock()
    events = MagicMock()
    from flexkit.services.setup_service import SetupService
    svc = SetupService(
        env_path=str(tmp_path / ".secrets" / ".env"),
        vault_service=vault,
        events=events,
    )
    svc.execute(ActionRequest(action="complete", data={}))
    events.emit.assert_called_once_with("setup.complete", {})


def test_complete_fails_when_required_steps_missing(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("_SETUP_APP_IDENTITY=done\n", encoding="utf-8")
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    result = svc.execute(ActionRequest(action="complete", data={}))
    assert result.success is False
    assert "required" in result.error.lower()


def test_complete_updates_is_complete(tmp_path):
    env = tmp_path / ".secrets" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text(_all_required_done_env(), encoding="utf-8")
    vault = _make_vault_mock()
    svc = _make_service(tmp_path, vault_service=vault)
    assert svc.is_complete() is False
    svc.execute(ActionRequest(action="complete", data={}))
    assert svc.is_complete() is True
