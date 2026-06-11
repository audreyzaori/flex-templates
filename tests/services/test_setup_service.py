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
