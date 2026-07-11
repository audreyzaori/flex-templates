import os
import sys
import uuid
from pathlib import Path
import pytest

from flexkit.factory.config import FrameworkConfig
from flexkit.security import bootstrap


@pytest.fixture
def tmp_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(bootstrap, "_SECRETS_PATH", tmp_path / ".secrets" / ".env")
    return tmp_path / ".secrets" / ".env"


def _dev_config(**kwargs):
    return FrameworkConfig(
        app_env="development",
        jwt_secret_key="test-secret",
        database_postgres="sqlite:///:memory:",
        **kwargs,
    )


def test_check_secrets_creates_file_and_exits(tmp_secrets):
    assert not tmp_secrets.exists()
    with pytest.raises(SystemExit) as exc:
        bootstrap.check_secrets_file()
    assert exc.value.code == 1
    assert tmp_secrets.exists()
    content = tmp_secrets.read_text()
    assert "JWT_SECRET_KEY" in content
    assert "CHANGE_ME" in content


def test_check_secrets_no_exit_when_exists(tmp_secrets):
    tmp_secrets.parent.mkdir(parents=True)
    tmp_secrets.write_text("JWT_SECRET_KEY=abc\nDATABASE_POSTGRES=sqlite://\n")
    bootstrap.check_secrets_file()  # should not raise


def test_warn_placeholders_logs(tmp_secrets, caplog):
    import logging
    tmp_secrets.parent.mkdir(parents=True)
    tmp_secrets.write_text("DATABASE_POSTGRES=postgresql://user:CHANGE_ME@localhost/db\n")
    with caplog.at_level(logging.WARNING, logger="flexkit.security.bootstrap"):
        bootstrap.warn_placeholders()
    assert "CHANGE_ME" in caplog.text or "placeholder" in caplog.text


def test_seed_admin_requires_both_or_neither(db_factory):
    config = _dev_config(admin_email="admin@test.com", admin_password="")
    with pytest.raises(RuntimeError, match="ADMIN_EMAIL and ADMIN_PASSWORD"):
        bootstrap.seed_admin(config, db_factory)


def test_seed_admin_creates_superuser(db_factory, tmp_secrets):
    tmp_secrets.parent.mkdir(parents=True)
    tmp_secrets.write_text("ADMIN_PASSWORD=secret123\n")
    config = _dev_config(admin_email="admin@test.com", admin_password="secret123")
    bootstrap.seed_admin(config, db_factory)
    from flexkit.models.user import User
    with db_factory.session() as s:
        u = s.query(User).filter(User.email == "admin@test.com").first()
        assert u is not None
        assert u.is_superuser is True


def test_seed_admin_clears_plaintext(db_factory, tmp_secrets):
    tmp_secrets.parent.mkdir(parents=True)
    tmp_secrets.write_text("ADMIN_PASSWORD=secret123\n")
    config = _dev_config(admin_email="admin@test.com", admin_password="secret123")
    bootstrap.seed_admin(config, db_factory)
    content = tmp_secrets.read_text()
    assert "secret123" not in content
    assert "# password set" in content


def test_seed_dev_superuser_skipped_in_prod(db_factory):
    config = FrameworkConfig(
        app_env="production",
        jwt_secret_key="test",
        database_postgres="sqlite:///:memory:",
        dev_superuser_email="dev@test.com",
        dev_superuser_password="devpass",
    )
    bootstrap.seed_dev_superuser(config, db_factory)
    from flexkit.models.user import User
    with db_factory.session() as s:
        u = s.query(User).filter(User.email == "dev@test.com").first()
        assert u is None


def test_run_skips_all_in_test_mode(db_factory, tmp_secrets):
    config = FrameworkConfig(
        app_env="test",
        jwt_secret_key="test",
        database_postgres="sqlite:///:memory:",
    )
    bootstrap.run(config, db_factory)  # must not raise or exit
